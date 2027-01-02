import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest

import full
from tests.test_hooks import HOOK, HookCase
from tests.test_install import REPO_ROOT, InstallerTestBase

TOOLS = ("heavy", "ui-check.py", "flow-report.py", "claude-codemode", "claude-lean", "packet-lint.py", "safe-backup")


class FullTests(InstallerTestBase):
    def start(self, config):
        self.write_json(self.config_path, config)

    def test_full_on_an_empty_host_gives_the_whole_flow(self):
        self.start({})
        out = self.run_install("full").stdout
        self.assertIn("full flow installed", out)
        config = self.read_json(self.config_path)
        models = self.read_json(REPO_ROOT / "profiles" / "models.full.json")
        profiles = {p["id"]: p for p in config["daemon"]["agentProfiles"]}
        self.assertEqual(set(profiles), set(models))
        for role, entry in models.items():
            for key, value in entry.items():
                self.assertEqual(profiles[role][key], value)
        self.assertEqual(config["daemon"]["mcp"], {"enabled": True, "injectIntoAgents": True})
        providers = config["agents"]["providers"]
        self.assertEqual(providers["claude"]["env"]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"], "250000")
        self.assertTrue(os.access(providers["claude-codemode"]["command"][0], os.X_OK))
        for tool in TOOLS:
            self.assertTrue(os.access(self.home / "flow" / "bin" / tool, os.X_OK), tool)
        flow_bin = self.home / "flow" / "bin"
        lean = providers["claude-lean"]
        self.assertEqual(lean["command"], [str(flow_bin / "claude-lean")])
        self.assertEqual(lean["extends"], "claude")
        for key in ("env", "paseoTools"):
            self.assertEqual(lean[key], providers["claude-codemode"][key])
        self.assertTrue(lean["label"] and lean["description"])
        for role in ("peer-strong", "reviewer", "reviewer-strict"):
            self.assertEqual(profiles[role]["provider"], "claude-lean")
        wanted = json.loads((REPO_ROOT / "profiles" / "models.full.json").read_text(encoding="utf-8"))
        for role in ("peer-strong", "reviewer", "reviewer-strict"):
            self.assertEqual(profiles[role]["model"], wanted[role]["model"])
        for path in (".claude/CLAUDE.md", ".config/opencode/AGENTS.md", ".pi/agent/AGENTS.md", ".claude/hooks/paseo_agent.py",
                     ".claude/hooks/paseo-goal-notice.py", ".config/agent-hooks/paseo-agent.mjs", ".config/opencode/agents/scout.md"):
            self.assertTrue((self.user_home / path).is_file(), path)
        self.assertIn("full: ok", self.run_install("verify").stdout)

    def test_uninstall_removes_the_tools_and_the_provider_but_not_the_backups(self):
        self.start({})
        self.run_install("full")
        old = self.backups / "20000101-000000"
        old.mkdir()
        self.run_install("uninstall")
        for tool in TOOLS:
            self.assertFalse((self.home / "flow" / "bin" / tool).exists(), tool)
        self.assertNotIn("claude-lean", json.dumps(self.read_json(self.config_path)))
        self.assertTrue(old.is_dir())
        self.assertTrue((self.backups / ".safe-backup").is_file())

    def test_a_provider_of_that_name_is_kept_and_said(self):
        mine = {"extends": "claude", "label": "Mine"}
        self.start({"agents": {"providers": {"claude-lean": mine}}})
        self.assertIn("config agents.providers.claude-lean: kept", self.run_install("full").stdout)
        self.assertEqual(self.read_json(self.config_path)["agents"]["providers"]["claude-lean"], mine)
        self.run_install("uninstall")
        self.assertEqual(self.read_json(self.config_path)["agents"]["providers"]["claude-lean"], mine)

    def test_second_run_changes_nothing_and_uninstall_restores(self):
        self.start({"daemon": {"listen": "x"}, "agents": {"providers": {"claude": {"enabled": True}}}})
        rules = self.user_home / ".claude" / "CLAUDE.md"
        rules.parent.mkdir(parents=True)
        rules.write_text("# Mine\n\nkeep this\n", encoding="utf-8")
        before = self.read_json(self.config_path)
        self.run_install("full")
        first = {k: v for k, v in self.snapshot().items() if not k.startswith(str(self.backups))}
        self.run_install("full")
        second = {k: v for k, v in self.snapshot().items() if not k.startswith(str(self.backups))}
        self.assertEqual(first, second)
        self.run_install("uninstall")
        self.assertEqual(self.read_json(self.config_path), before)
        self.assertEqual(rules.read_text(encoding="utf-8"), "# Mine\n\nkeep this\n")
        left = [str(p.relative_to(self.user_home)) for p in self.user_home.rglob("*") if p.is_file()]
        self.assertEqual(sorted(left), [".claude/CLAUDE.md", ".claude/settings.json"])

    def test_uninstall_goes_through_when_the_profiles_are_gone(self):
        for gone in ("agentProfiles", "daemon"):
            with self.subTest(gone):
                self.write_json(self.config_path, {"keep": 1})
                self.run_install("full")
                record = self.read_json(self.home / "flow" / full.MANIFEST)
                written = [*record["files"], *record["rules"]]
                self.assertTrue(written)
                config = self.read_json(self.config_path)
                del (config if gone == "daemon" else config["daemon"])[gone]
                self.write_json(self.config_path, config)
                self.run_install("uninstall")
                self.assertEqual(self.read_json(self.config_path), {"keep": 1})
                self.assertEqual([path for path in written if os.path.exists(path)], [])
                self.assertFalse((self.home / "flow").exists())
                settings = self.user_home / ".claude" / "settings.json"
                self.assertNotIn("paseo", settings.read_text(encoding="utf-8") if settings.exists() else "")

    def test_existing_models_rules_and_files_are_kept_unless_asked(self):
        mine = {"id": "peer", "name": "Peer", "provider": "p", "model": "m"}
        self.start({"daemon": {"agentProfiles": [mine]}})
        agent = self.user_home / ".config" / "opencode" / "agents" / "reviewer.md"
        agent.parent.mkdir(parents=True)
        agent.write_text("mine", encoding="utf-8")
        rules = self.user_home / ".pi" / "agent" / "AGENTS.md"
        rules.parent.mkdir(parents=True)
        rules.write_text("# UI design decisions log\n\nmine\n", encoding="utf-8")
        out = self.run_install("full").stdout
        self.assertIn("profile peer: keeps p/m", out)
        self.assertEqual(agent.read_text(), "mine")
        self.assertEqual(rules.read_text(), "# UI design decisions log\n\nmine\n")
        self.run_install("full", "--replace-models")
        peer = self.read_json(self.config_path)["daemon"]["agentProfiles"][0]
        self.assertEqual(peer["model"], self.read_json(REPO_ROOT / "profiles" / "models.full.json")["peer"]["model"])
        self.run_install("uninstall")
        self.assertEqual(self.read_json(self.config_path)["daemon"]["agentProfiles"], [mine])
        self.assertEqual(agent.read_text(), "mine")

    def test_full_records_the_mounts_and_tells_a_folder_it_does_not_rename(self):
        self.start({})
        self.backups.mkdir()
        (self.backups / ".safe-backup").touch()
        copy = self.backups / "20000101-000000" / str(self.config_path).lstrip("/")
        copy.parent.mkdir(parents=True)
        copy.write_text("{}", encoding="utf-8")
        line = "not renamed: 1 (20000101-000000)"
        self.assertIn(line, self.run_install("full", "--dry-run").stdout)
        self.assertIn(line, self.run_install("full").stdout)
        self.assertIsInstance(self.read_json(self.home / "flow" / "install.json")["backup_mounts"], list)
        self.assertNotIn(line, self.run_install("full", "--dry-run").stdout)

    def test_dry_run_writes_nothing(self):
        self.start({})
        before = self.snapshot()
        self.run_install("full", "--dry-run")
        self.assertEqual(self.snapshot(), before)


class DatabaseTests(HookCase):
    """Paseo 0.23 keeps its agents in paseo.db."""

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.paseo / "agents")
        con = sqlite3.connect(self.paseo / "paseo.db")
        con.execute("CREATE TABLE agents (id TEXT PRIMARY KEY, record_json TEXT NOT NULL)")
        for agent, parent in (("lead-agent", None), ("child-agent", "lead-agent")):
            labels = {"paseo.parent-agent-id": parent} if parent else {}
            record = {"id": agent, "labels": labels, "runtimeInfo": {"sessionId": "s-" + agent}}
            con.execute("INSERT INTO agents VALUES (?, ?)", (agent, json.dumps(record)))
        con.commit()
        con.close()

    def test_child_is_known_from_the_database(self):
        ask = {"questions": []}
        self.assertEqual(self.run_hook("AskUserQuestion", ask, agent="child-agent", user_text="x").returncode, 2)
        self.assertEqual(self.run_hook("AskUserQuestion", ask, agent="lead-agent", user_text="x").returncode, 0)

    def test_goal_notice_only_for_the_lead(self):
        hook = HOOK.with_name("paseo-goal-notice.py")
        for agent, shown in (("lead-agent", True), ("child-agent", False)):
            env = {**os.environ, "PASEO_HOME": str(self.paseo), "PASEO_AGENT_ID": agent}
            out = subprocess.run([sys.executable, str(hook)], input=json.dumps({"prompt": "/goal ship it"}), text=True, capture_output=True, env=env)
            self.assertEqual("systemMessage" in out.stdout, shown)

    @unittest.skipUnless(shutil.which("node") and shutil.which("sqlite3"), "needs node and sqlite3")
    def test_shared_lookup_of_the_opencode_and_pi_hooks(self):
        module = (REPO_ROOT / "hooks" / "shared" / "paseo-agent.mjs").as_uri()
        code = f"import {{byAgent, bySession}} from '{module}'; console.log(JSON.stringify([byAgent('child-agent'), bySession('s-lead-agent'), byAgent('no')]))"
        out = subprocess.run(["node", "--input-type=module", "-e", code], text=True, capture_output=True, env={**os.environ, "PASEO_HOME": str(self.paseo)})
        self.assertEqual(json.loads(out.stdout), [{"found": True, "parent": "lead-agent"}, {"found": True, "parent": None}, {"found": False, "parent": None}])


del HookCase, InstallerTestBase  # else their own tests run here again
