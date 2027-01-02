import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import install

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL = REPO_ROOT / "install.py"
ROLES = json.loads(
    (REPO_ROOT / "profiles" / "profiles.json").read_text(encoding="utf-8")
)
ROLE_BY_ID = {role["id"]: role for role in ROLES}

BEGIN = "[paseo-agent-flow begin]"
END = "[paseo-agent-flow end]"
CLAUDE_MATCHER = (
    r"^(Read|AskUserQuestion|ExitPlanMode|EnterPlanMode|Bash|Grep|Agent|Task|"
    r"WebFetch|NotebookRead|ReadMcpResourceTool|CronCreate|ScheduleWakeup|"
    r"mcp__paseo__.*|mcp__claude-in-chrome__.*|mcp__computer-use__.*)$"
)


class InstallerTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "paseo-home"
        self.user_home = self.root / "user-home"
        self.backups = self.root / "backups"
        self.home.mkdir()
        self.user_home.mkdir()

    @property
    def config_path(self):
        return self.home / "config.json"

    def write_json(self, path, data):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def read_json(self, path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def run_install(self, command="plan", *extra, check=True):
        cmd = [
            sys.executable,
            str(INSTALL),
            command,
            "--home",
            str(self.home),
            "--user-home",
            str(self.user_home),
            "--backup-dir",
            str(self.backups),
            "--no-reload",
        ] + list(extra)
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        if check:
            self.assertEqual(
                proc.returncode,
                0,
                msg="command failed: %s\nstdout:\n%s\nstderr:\n%s"
                % (cmd, proc.stdout, proc.stderr),
            )
        return proc

    def run_install_home_only(self, command="plan", *extra, env=None, check=True):
        cmd = [
            sys.executable,
            str(INSTALL),
            command,
            "--home",
            str(self.home),
            "--no-reload",
        ] + list(extra)
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        if check:
            self.assertEqual(
                proc.returncode,
                0,
                msg="command failed: %s\nstdout:\n%s\nstderr:\n%s"
                % (cmd, proc.stdout, proc.stderr),
            )
        return proc

    def write_models(self, data, name="models.json"):
        path = self.root / name
        self.write_json(path, data)
        return path

    def installed_prompt(self):
        return self.read_json(self.config_path)["daemon"]["appendSystemPrompt"]

    def block_inner(self, prompt):
        lines = prompt.splitlines(keepends=True)
        start = next(i for i, line in enumerate(lines) if line.strip() == BEGIN)
        end = next(i for i, line in enumerate(lines) if line.strip() == END)
        return "".join(lines[start + 1 : end])

    def snapshot(self):
        entries = {}
        for base in (self.home, self.user_home, self.backups):
            if not base.exists():
                continue
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    entries[str(path)] = path.read_bytes()
        return entries


class PlanAndApplyTests(InstallerTestBase):
    def test_plan_writes_nothing(self):
        self.write_json(
            self.config_path,
            {"daemon": {"appendSystemPrompt": "FOREIGN", "agentProfiles": []}},
        )
        before = self.snapshot()
        proc = self.run_install("plan")
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.backups.exists())
        self.assertIn("daemon.appendSystemPrompt", proc.stdout)
        self.assertIn("status: changes pending", proc.stdout)

        default_proc = subprocess.run(
            [
                sys.executable,
                str(INSTALL),
                "--home",
                str(self.home),
                "--user-home",
                str(self.user_home),
                "--backup-dir",
                str(self.backups),
                "--no-reload",
            ],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        self.assertEqual(default_proc.returncode, 0, msg=default_proc.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_apply_on_foreign_config_and_idempotent_second_apply(self):
        foreign_prompt = "FOREIGN PROMPT\n\n"
        foreign_profile = {
            "id": "foreign",
            "name": "Foreign",
            "provider": "p",
            "model": "m",
        }
        self.write_json(
            self.config_path,
            {
                "daemon": {
                    "appendSystemPrompt": foreign_prompt,
                    "agentProfiles": [foreign_profile],
                    "otherDaemonKey": {"nested": [1, 2]},
                },
                "theme": "dark",
            },
        )
        proc = self.run_install("apply")
        self.assertIn("needs a model", proc.stdout)

        config = self.read_json(self.config_path)
        prompt = config["daemon"]["appendSystemPrompt"]
        self.assertTrue(prompt.startswith(foreign_prompt))
        block_part = prompt[len(foreign_prompt) :]
        self.assertTrue(block_part.startswith(BEGIN + "\n"))
        self.assertTrue(block_part.endswith(END))
        self.assertNotIn("{{", prompt)
        block = self.block_inner(prompt)
        self.assertIn(str(self.home / "flow"), block)
        self.assertIn(str(self.backups), block)
        self.assertIn("120000", block)
        self.assertEqual(config["daemon"]["agentProfiles"], [foreign_profile])
        self.assertEqual(config["theme"], "dark")
        self.assertEqual(config["daemon"]["otherDaemonKey"], {"nested": [1, 2]})

        flow_dir = self.home / "flow"
        self.assertTrue((flow_dir / "lead.md").is_file())
        self.assertTrue((flow_dir / "playbooks" / "feature-map.md").is_file())
        self.assertTrue((flow_dir / "install.json").is_file())
        self.assertFalse((flow_dir / "core.md").exists())
        self.assertNotIn("{{", (flow_dir / "lead.md").read_text(encoding="utf-8"))

        manifest = self.read_json(flow_dir / "install.json")
        backup_root = Path(manifest["backup"])
        self.assertTrue(backup_root.is_dir())
        self.assertTrue((backup_root / str(self.config_path).lstrip("/")).is_file())
        self.assertEqual(
            (backup_root / str(self.config_path).lstrip("/")).read_text(
                encoding="utf-8"
            ),
            json.dumps(
                {
                    "daemon": {
                        "appendSystemPrompt": foreign_prompt,
                        "agentProfiles": [foreign_profile],
                        "otherDaemonKey": {"nested": [1, 2]},
                    },
                    "theme": "dark",
                },
                indent=2,
            )
            + "\n",
        )

        verify = self.run_install("verify")
        self.assertEqual(verify.returncode, 0)
        self.assertIn("prompt block: ok", verify.stdout)
        self.assertIn("token estimate:", verify.stdout)

        snapshot = self.snapshot()
        second = self.run_install("apply")
        self.assertIn("no changes", second.stdout)
        self.assertEqual(self.snapshot(), snapshot)

    def test_replace_prompt_and_uninstall_restore_original(self):
        original_prompt = "ORIGINAL FOREIGN PROMPT\nSECOND LINE"
        existing_profiles = [
            {
                "id": "unrelated",
                "name": "Unrelated",
                "provider": "keep",
                "model": "keep-model",
            },
            {
                "id": "peer",
                "name": "Peer",
                "icon": "hammer",
                "color": "orange",
                "provider": "old-provider",
                "model": "old-model",
                "modeId": "build",
                "thinkingOptionId": "high",
                "options": {"fast_mode": True},
                "notes": "old peer notes",
                "systemPrompt": "old peer prompt",
            },
            {
                "id": "custom-lead",
                "name": "LEAD",
                "provider": "lead-provider",
                "model": "lead-model",
                "notes": "old lead notes",
            },
        ]
        self.write_json(
            self.config_path,
            {
                "daemon": {
                    "appendSystemPrompt": original_prompt,
                    "agentProfiles": existing_profiles,
                },
                "extra": {"keep": True},
            },
        )
        models = self.write_models(
            {
                "scout": {"provider": "scout-provider", "model": "scout-model"},
                "cheap": {"provider": "cheap-provider", "model": "cheap-model"},
                "default": {
                    "provider": "default-provider",
                    "model": "default-model",
                    "modeId": "default-mode",
                },
            }
        )
        self.run_install(
            "apply",
            "--models",
            str(models),
            "--replace-prompt",
            "--drop-profile-prompts",
        )

        config = self.read_json(self.config_path)
        daemon = config["daemon"]
        prompt = daemon["appendSystemPrompt"]
        self.assertTrue(prompt.startswith(BEGIN + "\n"))
        self.assertTrue(prompt.endswith(END))
        self.assertNotIn("ORIGINAL FOREIGN PROMPT", prompt)
        self.assertNotIn(BEGIN, self.block_inner(prompt))

        profiles = {p["id"]: p for p in daemon["agentProfiles"]}
        self.assertEqual(daemon["agentProfiles"][0]["id"], "unrelated")
        self.assertEqual(daemon["agentProfiles"][1]["id"], "peer")
        peer = profiles["peer"]
        self.assertEqual(peer["notes"], ROLE_BY_ID["peer"]["notes"])
        self.assertNotIn("systemPrompt", peer)
        self.assertEqual(peer["provider"], "old-provider")
        self.assertEqual(peer["model"], "old-model")
        self.assertEqual(peer["modeId"], "build")
        self.assertEqual(peer["thinkingOptionId"], "high")
        self.assertEqual(peer["options"], {"fast_mode": True})

        lead_like = profiles["custom-lead"]
        self.assertEqual(lead_like["notes"], ROLE_BY_ID["lead"]["notes"])
        self.assertEqual(lead_like["provider"], "lead-provider")
        self.assertEqual(lead_like["model"], "lead-model")

        scout = profiles["scout"]
        self.assertEqual(scout["provider"], "scout-provider")
        self.assertEqual(scout["model"], "scout-model")
        self.assertEqual(scout["notes"], ROLE_BY_ID["scout"]["notes"])
        self.assertNotIn("tier", scout)
        peer_strong = profiles["peer-strong"]
        self.assertEqual(peer_strong["provider"], "default-provider")
        self.assertEqual(peer_strong["model"], "default-model")
        self.assertEqual(peer_strong["modeId"], "default-mode")
        self.assertNotIn("tier", peer_strong)
        researcher = profiles["researcher"]
        self.assertEqual(researcher["provider"], "cheap-provider")
        self.assertEqual(researcher["model"], "cheap-model")
        self.assertNotIn("tier", researcher)

        manifest = self.read_json(self.home / "flow" / "install.json")
        self.assertEqual(
            manifest["previous_prompt_outside"],
            {"before": original_prompt, "after": ""},
        )
        self.assertEqual(manifest["profile_notes"]["peer"]["value"], "old peer notes")
        self.assertEqual(
            manifest["profile_system_prompts"]["peer"]["value"], "old peer prompt"
        )

        # Edit a matched model after install; uninstall must keep it.
        config = self.read_json(self.config_path)
        for profile in config["daemon"]["agentProfiles"]:
            if profile["id"] == "peer":
                profile["provider"] = "new-provider"
                profile["model"] = "new-model"
        self.write_json(self.config_path, config)

        # A user file in the flow directory must survive uninstall.
        user_file = self.home / "flow" / "user-note.txt"
        user_file.write_text("keep me\n", encoding="utf-8")

        self.run_install("uninstall")
        restored = self.read_json(self.config_path)
        self.assertEqual(restored["daemon"]["appendSystemPrompt"], original_prompt)
        restored_profiles = {p["id"]: p for p in restored["daemon"]["agentProfiles"]}
        self.assertNotIn("scout", restored_profiles)
        self.assertNotIn("peer-strong", restored_profiles)
        self.assertNotIn("researcher", restored_profiles)
        self.assertEqual(restored_profiles["peer"]["notes"], "old peer notes")
        self.assertEqual(restored_profiles["peer"]["systemPrompt"], "old peer prompt")
        self.assertEqual(restored_profiles["peer"]["provider"], "new-provider")
        self.assertEqual(restored_profiles["peer"]["model"], "new-model")
        self.assertEqual(restored_profiles["peer"]["modeId"], "build")
        self.assertEqual(restored_profiles["custom-lead"]["notes"], "old lead notes")
        self.assertEqual(restored_profiles["unrelated"], existing_profiles[0])
        self.assertEqual(
            [p["id"] for p in restored["daemon"]["agentProfiles"]],
            ["unrelated", "peer", "custom-lead"],
        )
        self.assertEqual(restored["extra"], {"keep": True})
        self.assertTrue(user_file.is_file())
        self.assertFalse((self.home / "flow" / "lead.md").exists())
        self.assertFalse((self.home / "flow" / "install.json").exists())
        self.assertFalse((self.home / "flow" / "playbooks").exists())
        verify = self.run_install("verify", check=False)
        self.assertNotEqual(verify.returncode, 0)

    def test_uninstall_restores_absent_keys_and_separator(self):
        original_prompt = "NO TRAILING NEWLINE"
        self.write_json(
            self.config_path,
            {"top": 1, "daemon": {"appendSystemPrompt": original_prompt}},
        )
        self.run_install("apply", "--replace-prompt")
        self.assertEqual(
            self.read_json(self.config_path)["daemon"],
            {"appendSystemPrompt": self.installed_prompt()},
        )
        self.run_install("uninstall")
        config = self.read_json(self.config_path)
        self.assertEqual(
            config, {"top": 1, "daemon": {"appendSystemPrompt": original_prompt}}
        )

        # Normal apply adds a separator newline when the foreign prompt lacks one.
        self.write_json(self.config_path, {"daemon": {"appendSystemPrompt": "FOREIGN"}})
        self.run_install("apply")
        self.assertTrue(self.installed_prompt().startswith("FOREIGN\n" + BEGIN + "\n"))
        self.run_install("uninstall")
        self.assertEqual(
            self.read_json(self.config_path)["daemon"]["appendSystemPrompt"], "FOREIGN"
        )

        # Installed on an empty config object: keys that did not exist are removed.
        self.write_json(self.config_path, {})
        self.run_install("apply", "--replace-prompt")
        self.run_install("uninstall")
        self.assertEqual(self.read_json(self.config_path), {})

    def test_models_selection_created_and_needs_model(self):
        self.write_json(self.config_path, {"daemon": {}})
        models = self.write_models(
            {
                "lead": {"provider": "lead-p", "model": "lead-m"},
                "cheap": {"provider": "cheap-p", "model": "cheap-m"},
                "default": {
                    "provider": "default-p",
                    "model": "default-m",
                    "options": {"a": 1},
                },
            }
        )
        self.run_install("apply", "--models", str(models))
        config = self.read_json(self.config_path)
        profiles = {p["id"]: p for p in config["daemon"]["agentProfiles"]}
        self.assertEqual(len(profiles), 10)
        self.assertEqual(profiles["lead"]["provider"], "lead-p")
        self.assertEqual(profiles["lead"]["model"], "lead-m")
        self.assertEqual(profiles["peer"]["provider"], "cheap-p")
        self.assertEqual(profiles["reviewer"]["provider"], "cheap-p")
        self.assertEqual(profiles["peer-strong"]["provider"], "default-p")
        self.assertEqual(profiles["peer-strong"]["options"], {"a": 1})
        self.assertEqual(profiles["lead"]["name"], "Lead")
        self.assertEqual(profiles["lead"]["icon"], ROLE_BY_ID["lead"]["icon"])
        self.assertEqual(profiles["lead"]["color"], ROLE_BY_ID["lead"]["color"])
        self.assertEqual(profiles["lead"]["notes"], ROLE_BY_ID["lead"]["notes"])
        for profile in profiles.values():
            self.assertNotIn("tier", profile)
        self.assertEqual(
            [p["id"] for p in config["daemon"]["agentProfiles"]],
            [r["id"] for r in ROLES],
        )
        verify = self.run_install("verify")
        self.assertEqual(verify.returncode, 0)

        # Without a models file nothing is created and each role is listed.
        self.home = self.root / "paseo-home-2"
        self.home.mkdir()
        self.write_json(self.config_path, {"daemon": {}})
        proc = self.run_install("apply")
        self.assertNotIn("agentProfiles", self.read_json(self.config_path)["daemon"])
        for role in ROLES:
            self.assertIn("%s: needs a model" % role["id"], proc.stdout)
        verify = self.run_install("verify")
        self.assertEqual(verify.returncode, 0)

    def test_broken_json_missing_config_and_models_fail_without_writes(self):
        self.config_path.write_text("{not json", encoding="utf-8")
        before = self.snapshot()
        for command in ("plan", "apply", "verify", "uninstall"):
            proc = self.run_install(command, check=False)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("not valid JSON", proc.stderr)
            self.assertNotIn("not json", proc.stdout + proc.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.home / "flow").exists())

        self.config_path.unlink()
        before = self.snapshot()
        proc = self.run_install("apply", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not found", proc.stderr)
        self.assertEqual(self.snapshot(), before)

        self.write_json(self.config_path, {"daemon": None})
        before = self.snapshot()
        proc = self.run_install("apply", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("must be an object", proc.stderr)
        self.assertEqual(self.snapshot(), before)

        self.write_json(self.config_path, {"daemon": {}})
        bad_models = self.root / "bad-models.json"
        bad_models.write_text("{broken", encoding="utf-8")
        before = self.snapshot()
        proc = self.run_install("apply", "--models", str(bad_models), check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not valid JSON", proc.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_marker_errors_write_nothing(self):
        cases = [
            "prefix\n" + BEGIN + "\nbody\n",
            BEGIN + "\nbody\n" + END + "\n" + BEGIN + "\nbody\n" + END + "\n",
            END + "\nbody\n",
            END + "\nbody\n" + BEGIN + "\n",
        ]
        for prompt in cases:
            self.write_json(
                self.config_path, {"daemon": {"appendSystemPrompt": prompt}}
            )
            before = self.snapshot()
            proc = self.run_install("apply", check=False)
            self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
            self.assertIn("marker", proc.stderr)
            self.assertEqual(self.snapshot(), before)
            self.assertFalse((self.home / "flow").exists())
            self.assertFalse(self.backups.exists())

    def test_other_keys_order_and_file_mode_preserved(self):
        original = {
            "zFirst": 1,
            "daemon": {
                "appendSystemPrompt": "FOREIGN",
                "theme": "keep",
                "agentProfiles": [
                    {
                        "id": "lead",
                        "name": "Lead",
                        "provider": "p",
                        "model": "m",
                        "notes": "old",
                    }
                ],
                "lastDaemonKey": True,
            },
            "aLast": {"deep": [1, {"x": 2}]},
        }
        self.write_json(self.config_path, original)
        os.chmod(self.config_path, 0o600)
        self.run_install("apply")
        self.assertEqual(stat.S_IMODE(self.config_path.stat().st_mode), 0o600)
        config = self.read_json(self.config_path)
        self.assertEqual(list(config.keys()), ["zFirst", "daemon", "aLast"])
        self.assertEqual(
            list(config["daemon"].keys()),
            ["appendSystemPrompt", "theme", "agentProfiles", "lastDaemonKey"],
        )
        self.assertEqual(config["zFirst"], 1)
        self.assertEqual(config["aLast"], original["aLast"])
        self.assertEqual(config["daemon"]["theme"], "keep")
        self.assertTrue(config["daemon"]["lastDaemonKey"])
        profile = config["daemon"]["agentProfiles"][0]
        self.assertEqual(profile["provider"], "p")
        self.assertEqual(profile["model"], "m")
        self.assertEqual(profile["notes"], ROLE_BY_ID["lead"]["notes"])
        self.assertNotIn("tier", profile)

    def test_backup_includes_existing_flow_dir_and_timestamp(self):
        original_config_text = '{"daemon": {"appendSystemPrompt": "FOREIGN"}}\n'
        self.config_path.write_text(original_config_text, encoding="utf-8")
        old_flow = self.home / "flow" / "playbooks"
        old_flow.mkdir(parents=True)
        (old_flow / "custom.md").write_text("user playbook\n", encoding="utf-8")
        self.run_install("apply")
        backup_dirs = [path for path in self.backups.iterdir() if path.is_dir()]
        self.assertEqual(len(backup_dirs), 1)
        backup_dir = backup_dirs[0]
        self.assertRegex(backup_dir.name, r"^install-\d{8}-\d{6}(-\d+)?$")
        manifest = self.read_json(self.home / "flow" / "install.json")
        self.assertEqual(manifest["backup"], str(backup_dir))
        backed_config = backup_dir / str(self.config_path).lstrip("/")
        self.assertEqual(
            backed_config.read_text(encoding="utf-8"), original_config_text
        )
        backed_flow = backup_dir / str(self.home / "flow").lstrip("/")
        self.assertEqual(
            (backed_flow / "playbooks" / "custom.md").read_text(encoding="utf-8"),
            "user playbook\n",
        )
        self.assertTrue((backed_flow / "install.json").is_file() is False)

    def test_backup_failure_stops_with_nothing_changed(self):
        self.write_json(
            self.config_path,
            {"daemon": {"appendSystemPrompt": "FOREIGN", "agentProfiles": []}},
        )
        self.backups.mkdir()
        (self.backups / ".safe-backup").touch()
        self.backups.chmod(0o500)
        self.addCleanup(self.backups.chmod, 0o700)
        if os.access(self.backups, os.W_OK):
            self.skipTest("root writes everywhere")
        before = self.snapshot()
        proc = self.run_install("apply", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("backup failed", proc.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.home / "flow").exists())

    def test_verify_detects_tampering_and_estimates_tokens(self):
        self.write_json(
            self.config_path, {"daemon": {"appendSystemPrompt": "FOREIGN\n"}}
        )
        models = self.write_models({"default": {"provider": "p", "model": "m"}})
        self.run_install("apply", "--models", str(models))
        verify = self.run_install("verify", "--models", str(models))
        inner = self.block_inner(self.installed_prompt())
        self.assertIn("token estimate: %d" % (len(inner) // 4), verify.stdout)

        config = self.read_json(self.config_path)
        config["daemon"]["agentProfiles"][0]["notes"] = "tampered"
        self.write_json(self.config_path, config)
        verify = self.run_install("verify", "--models", str(models), check=False)
        self.assertEqual(verify.returncode, 1)
        self.assertIn("notes: mismatch", verify.stdout)

        # Restore by re-applying, then tamper with the prompt block.
        self.run_install("apply", "--models", str(models))
        prompt = self.installed_prompt()
        self.write_json(
            self.config_path,
            {
                "daemon": {
                    "appendSystemPrompt": prompt.replace("PASEO AGENT FLOW", "TAMPERED")
                }
            },
        )
        verify = self.run_install("verify", "--models", str(models), check=False)
        self.assertEqual(verify.returncode, 1)
        self.assertIn("prompt block: mismatch", verify.stdout)

        # Re-apply fixes the block, then tamper with an installed flow file.
        self.run_install("apply", "--models", str(models))
        lead = self.home / "flow" / "lead.md"
        lead.write_text(lead.read_text(encoding="utf-8") + "extra\n", encoding="utf-8")
        verify = self.run_install("verify", "--models", str(models), check=False)
        self.assertEqual(verify.returncode, 1)
        self.assertIn("flow file %s: mismatch" % lead, verify.stdout)


class HookTests(InstallerTestBase):
    def test_claude_hooks_added_once_and_removed_on_uninstall(self):
        self.write_json(self.config_path, {"daemon": {}})
        settings_path = self.user_home / ".claude" / "settings.json"
        original_settings = {
            "theme": "dark",
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "^Bash$",
                        "hooks": [{"type": "command", "command": "echo existing"}],
                    }
                ],
                "PostToolUse": [{"matcher": ".*", "hooks": []}],
            },
        }
        self.write_json(settings_path, original_settings)
        original_settings_text = settings_path.read_text(encoding="utf-8")

        self.run_install("apply", "--hooks", "claude,opencode,pi")
        claude_hook = self.user_home / ".claude" / "hooks" / "paseo-lead-read-budget.py"
        opencode_hook = (
            self.user_home
            / ".config"
            / "opencode"
            / "plugins"
            / "paseo-questions-up.js"
        )
        pi_hook = (
            self.user_home / ".pi" / "agent" / "extensions" / "paseo-questions-up.ts"
        )
        self.assertTrue(claude_hook.is_file())
        self.assertTrue(opencode_hook.is_file())
        self.assertTrue(pi_hook.is_file())
        self.assertEqual(stat.S_IMODE(claude_hook.stat().st_mode), 0o755)
        self.assertEqual(
            claude_hook.read_bytes(),
            (REPO_ROOT / "hooks" / "claude" / "paseo-lead-read-budget.py").read_bytes(),
        )
        self.assertEqual(
            opencode_hook.read_bytes(),
            (REPO_ROOT / "hooks" / "opencode" / "paseo-questions-up.js").read_bytes(),
        )
        self.assertEqual(
            pi_hook.read_bytes(),
            (REPO_ROOT / "hooks" / "pi" / "paseo-questions-up.ts").read_bytes(),
        )

        settings = self.read_json(settings_path)
        self.assertEqual(settings["theme"], "dark")
        self.assertEqual(
            settings["hooks"]["PostToolUse"], original_settings["hooks"]["PostToolUse"]
        )
        pre = settings["hooks"]["PreToolUse"]
        self.assertEqual(len(pre), 2)
        self.assertEqual(pre[0], original_settings["hooks"]["PreToolUse"][0])
        self.assertEqual(pre[1]["matcher"], CLAUDE_MATCHER)
        expected_command = (
            "if [ -n \"$PASEO_AGENT_ID\" ]; then python3 '%s'; fi" % claude_hook
        )
        self.assertEqual(
            pre[1]["hooks"],
            [{"type": "command", "command": expected_command}],
        )

        backup_root = Path(
            self.read_json(self.home / "flow" / "install.json")["backup"]
        )
        backed_settings = backup_root / str(settings_path).lstrip("/")
        self.assertEqual(
            backed_settings.read_text(encoding="utf-8"), original_settings_text
        )

        # Second apply is a no-op and does not duplicate the entry.
        before = self.snapshot()
        second = self.run_install("apply", "--hooks", "claude,opencode,pi")
        self.assertIn("no changes", second.stdout)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.read_json(settings_path)["hooks"]["PreToolUse"]), 2)

        self.run_install("uninstall")
        settings = self.read_json(settings_path)
        self.assertEqual(settings, original_settings)
        self.assertFalse(claude_hook.exists())
        self.assertFalse(opencode_hook.exists())
        self.assertFalse(pi_hook.exists())

    def test_hook_entry_added_once_when_user_home_has_a_quote(self):
        self.write_json(self.config_path, {"daemon": {}})
        self.user_home = self.user_home / "O'Brien home"
        self.user_home.mkdir(parents=True)
        settings_path = self.user_home / ".claude" / "settings.json"
        for _ in range(3):
            proc = self.run_install("apply", "--hooks", "claude")
            self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(self.read_json(settings_path)["hooks"]["PreToolUse"]), 1)

    def test_existing_hook_entry_for_other_path_adds_target_entry(self):
        self.write_json(self.config_path, {"daemon": {}})
        settings_path = self.user_home / ".claude" / "settings.json"
        existing_entry = {
            "matcher": "^Custom$",
            "hooks": [
                {
                    "type": "command",
                    "command": "python3 '/opt/custom/paseo-lead-read-budget.py' --custom",
                }
            ],
        }
        self.write_json(
            settings_path,
            {"hooks": {"PreToolUse": [existing_entry]}},
        )
        claude_hook = self.user_home / ".claude" / "hooks" / "paseo-lead-read-budget.py"
        proc = self.run_install("apply", "--hooks", "claude")
        settings = self.read_json(settings_path)
        pre = settings["hooks"]["PreToolUse"]
        self.assertEqual(len(pre), 2)
        self.assertEqual(pre[0], existing_entry)
        self.assertEqual(pre[1]["matcher"], CLAUDE_MATCHER)
        expected_command = (
            "if [ -n \"$PASEO_AGENT_ID\" ]; then python3 '%s'; fi" % claude_hook
        )
        self.assertEqual(
            pre[1]["hooks"],
            [{"type": "command", "command": expected_command}],
        )
        self.assertIn("add PreToolUse entry", proc.stdout)
        self.assertIn("another path", proc.stdout)
        self.assertTrue(claude_hook.is_file())
        self.run_install("uninstall")
        settings = self.read_json(settings_path)
        self.assertEqual(settings["hooks"]["PreToolUse"], [existing_entry])
        self.assertFalse(claude_hook.exists())

    def test_existing_hook_entry_at_target_path_is_reused(self):
        self.write_json(self.config_path, {"daemon": {}})
        settings_path = self.user_home / ".claude" / "settings.json"
        claude_hook = self.user_home / ".claude" / "hooks" / "paseo-lead-read-budget.py"
        existing_entry = {
            "matcher": "^Custom$",
            "hooks": [
                {
                    "type": "command",
                    "command": "python3 '%s' --custom" % claude_hook,
                }
            ],
        }
        self.write_json(
            settings_path,
            {"hooks": {"PreToolUse": [existing_entry]}},
        )
        self.run_install("apply", "--hooks", "claude")
        settings = self.read_json(settings_path)
        self.assertEqual(settings["hooks"]["PreToolUse"], [existing_entry])
        self.assertTrue(claude_hook.is_file())
        self.run_install("uninstall")
        settings = self.read_json(settings_path)
        self.assertEqual(settings["hooks"]["PreToolUse"], [existing_entry])
        self.assertFalse(claude_hook.exists())

    def test_claude_settings_created_when_missing(self):
        self.write_json(self.config_path, {"daemon": {}})
        settings_path = self.user_home / ".claude" / "settings.json"
        self.assertFalse(settings_path.exists())
        self.run_install("apply", "--hooks", "claude")
        settings = self.read_json(settings_path)
        self.assertEqual(len(settings["hooks"]["PreToolUse"]), 1)
        self.assertEqual(settings["hooks"]["PreToolUse"][0]["matcher"], CLAUDE_MATCHER)


class SecretOutputTests(InstallerTestBase):
    def test_config_values_and_old_prompt_never_reach_stdout(self):
        secrets = [
            "sk-test-SECRET-API-KEY-0001",
            "OLD-PROMPT-SECRET-TEXT-0002",
            "OLD-NOTES-SECRET-TEXT-0003",
            "OLD-SYSTEM-PROMPT-SECRET-0004",
        ]
        self.write_json(
            self.config_path,
            {
                "apiKey": secrets[0],
                "daemon": {
                    "appendSystemPrompt": "prefix " + secrets[1] + "\n",
                    "agentProfiles": [
                        {
                            "id": "peer",
                            "name": "Peer",
                            "provider": "p",
                            "model": "m",
                            "notes": secrets[2],
                            "systemPrompt": secrets[3],
                        }
                    ],
                },
            },
        )
        outputs = []
        for command, extra in (
            ("plan", ["--replace-prompt", "--drop-profile-prompts"]),
            ("apply", ["--replace-prompt", "--drop-profile-prompts"]),
            ("verify", []),
            ("plan", []),
            ("apply", []),
            ("uninstall", []),
        ):
            proc = self.run_install(command, *extra)
            outputs.append(proc.stdout + proc.stderr)
        joined = "\n".join(outputs)
        for secret in secrets:
            self.assertNotIn(secret, joined)


class DefectFixTests(InstallerTestBase):
    def test_profile_match_prefers_all_ids_over_name(self):
        original_profile = {
            "id": "reviewer",
            "name": "Peer",
            "provider": "old-provider",
            "model": "old-model",
            "notes": "original reviewer notes",
            "systemPrompt": "original reviewer prompt",
        }
        self.write_json(
            self.config_path,
            {"daemon": {"agentProfiles": [original_profile]}},
        )
        models = self.write_models(
            {"default": {"provider": "default-p", "model": "default-m"}}
        )
        self.run_install("apply", "--models", str(models), "--drop-profile-prompts")
        config = self.read_json(self.config_path)
        profiles = {p["id"]: p for p in config["daemon"]["agentProfiles"]}
        self.assertEqual(profiles["reviewer"]["provider"], "old-provider")
        self.assertEqual(profiles["reviewer"]["notes"], ROLE_BY_ID["reviewer"]["notes"])
        self.assertNotIn("systemPrompt", profiles["reviewer"])
        self.assertIn("peer", profiles)
        self.assertEqual(profiles["peer"]["provider"], "default-p")
        manifest = self.read_json(self.home / "flow" / "install.json")
        self.assertEqual(
            manifest["profile_notes"]["reviewer"]["value"],
            "original reviewer notes",
        )
        self.assertNotIn("peer", manifest["profile_notes"])
        self.assertEqual(
            manifest["profile_system_prompts"]["reviewer"]["value"],
            "original reviewer prompt",
        )
        self.run_install("uninstall")
        restored = {
            p["id"]: p
            for p in self.read_json(self.config_path)["daemon"]["agentProfiles"]
        }
        self.assertEqual(restored["reviewer"]["notes"], "original reviewer notes")
        self.assertEqual(
            restored["reviewer"]["systemPrompt"], "original reviewer prompt"
        )
        self.assertNotIn("peer", restored)

    def test_uninstall_rejects_manifest_hook_file_outside_targets(self):
        self.write_json(self.config_path, {"daemon": {}})
        self.run_install("apply", "--hooks", "claude")
        manifest_path = self.home / "flow" / "install.json"
        manifest = self.read_json(manifest_path)
        canary = self.user_home / "canary.txt"
        canary.write_text("keep me\n", encoding="utf-8")
        manifest["hooks"]["files"].append({"path": str(canary), "hook": "claude"})
        self.write_json(manifest_path, manifest)
        before = self.snapshot()
        proc = self.run_install("uninstall", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("manifest", proc.stderr)
        self.assertIn("hook", proc.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(canary.exists())

    def test_uninstall_rejects_incomplete_or_bad_manifest_without_changes(self):
        self.write_json(self.config_path, {"daemon": {"appendSystemPrompt": "FOREIGN"}})
        self.run_install("apply")
        manifest_path = self.home / "flow" / "install.json"
        full = self.read_json(manifest_path)
        for key in list(full.keys()):
            if key in ("version", "backup_mounts"):  # an earlier install has no backup_mounts
                continue
            broken = {k: v for k, v in full.items() if k != key}
            self.write_json(manifest_path, broken)
            before = self.snapshot()
            proc = self.run_install("uninstall", check=False)
            self.assertEqual(
                proc.returncode,
                1,
                msg="missing %s: %s" % (key, proc.stdout + proc.stderr),
            )
            self.assertIn("manifest", proc.stderr)
            self.assertIn(key, proc.stderr)
            self.assertEqual(self.snapshot(), before)
        broken = dict(full)
        broken["installed_separator"] = "yes"
        self.write_json(manifest_path, broken)
        before = self.snapshot()
        proc = self.run_install("uninstall", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("installed_separator", proc.stderr)
        self.assertEqual(self.snapshot(), before)
        self.write_json(manifest_path, {"version": 1})
        before = self.snapshot()
        proc = self.run_install("uninstall", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("manifest", proc.stderr)
        self.assertIn("context_cap", proc.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue((self.home / "flow" / "lead.md").is_file())
        self.assertIn(BEGIN, self.installed_prompt())

    def test_unused_install_state_keys_removed(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("install_module", str(INSTALL))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        merged = module.merge_profiles([], [], {}, False, {}, {}, [])
        self.assertNotIn("changes", merged)
        self.write_json(self.config_path, {"daemon": {}})
        args = module.build_parser().parse_args(
            [
                "apply",
                "--home",
                str(self.home),
                "--user-home",
                str(self.user_home),
                "--backup-dir",
                str(self.backups),
                "--no-reload",
            ]
        )
        state = module.compute_apply(args, module.resolve_paths(args))
        self.assertNotIn("rendered_core", state)
        self.assertNotIn("profiles_changed", state)

    def test_apply_removes_obsolete_flow_file_from_earlier_install(self):
        self.write_json(self.config_path, {"daemon": {}})
        self.run_install("apply")
        flow_dir = self.home / "flow"
        manifest_path = flow_dir / "install.json"
        legacy_name = "ctx" + ".py"
        legacy_file = flow_dir / legacy_name
        legacy_file.write_text("# old script\n", encoding="utf-8")
        manifest = self.read_json(manifest_path)
        manifest["flow_files"].append(str(legacy_file))
        self.write_json(manifest_path, manifest)
        proc = self.run_install("apply")
        self.assertFalse(legacy_file.exists())
        self.assertIn("removed flow file", proc.stdout)
        self.assertNotIn(legacy_name, self.read_json(manifest_path)["flow_files"])
        self.run_install("uninstall")
        self.assertFalse(legacy_file.exists())

    def test_replace_prompt_reports_newer_dropped_text_backup(self):
        self.write_json(
            self.config_path,
            {"daemon": {"appendSystemPrompt": "OLD OUTSIDE"}},
        )
        self.run_install("apply", "--replace-prompt")
        config = self.read_json(self.config_path)
        block = config["daemon"]["appendSystemPrompt"]
        config["daemon"]["appendSystemPrompt"] = "NEW OUTSIDE\n" + block
        self.write_json(self.config_path, config)
        proc = self.run_install("apply", "--replace-prompt")
        self.assertIn("only in the backup", proc.stdout)
        manifest = self.read_json(self.home / "flow" / "install.json")
        self.assertEqual(
            manifest["previous_prompt_outside"],
            {"before": "OLD OUTSIDE", "after": ""},
        )
        backup_root = Path(manifest["backup"])
        backed_config = backup_root / str(self.config_path).lstrip("/")
        self.assertIn("NEW OUTSIDE", backed_config.read_text(encoding="utf-8"))
        self.run_install("uninstall")
        restored = self.read_json(self.config_path)["daemon"]["appendSystemPrompt"]
        self.assertEqual(restored, "OLD OUTSIDE")


class ManifestDefaultsTests(InstallerTestBase):
    def test_home_only_verify_apply_and_uninstall_use_manifest_options(self):
        original_prompt = "ORIGINAL MIXED PROMPT\nROLE: lead; STYLE: short"
        self.write_json(
            self.config_path,
            {"daemon": {"appendSystemPrompt": original_prompt}},
        )
        self.run_install(
            "apply",
            "--context-cap",
            "54321",
            "--hooks",
            "claude,opencode,pi",
        )
        manifest_path = self.home / "flow" / "install.json"
        manifest = self.read_json(manifest_path)
        self.assertEqual(manifest["context_cap"], 54321)
        self.assertEqual(manifest["backup_dir"], str(self.backups))
        self.assertEqual(manifest["user_home"], str(self.user_home))
        self.assertEqual(manifest["selected_hooks"], ["claude", "opencode", "pi"])

        verify = self.run_install_home_only("verify")
        self.assertIn("prompt block: ok", verify.stdout)

        override = self.run_install_home_only(
            "verify", "--context-cap", "99999", check=False
        )
        self.assertEqual(override.returncode, 1)
        self.assertIn("prompt block: mismatch", override.stdout)

        snapshot = self.snapshot()
        second = self.run_install_home_only("apply")
        self.assertIn("no changes", second.stdout)
        self.assertEqual(self.snapshot(), snapshot)

        opencode_hook = (
            self.user_home
            / ".config"
            / "opencode"
            / "plugins"
            / "paseo-questions-up.js"
        )
        opencode_hook.unlink()
        missing_hook = self.run_install_home_only("verify", check=False)
        self.assertEqual(missing_hook.returncode, 1)
        self.assertIn("hook file", missing_hook.stdout)
        self.assertIn("missing", missing_hook.stdout)
        selected = self.run_install_home_only("verify", "--hooks", "claude,pi")
        self.assertIn("prompt block: ok", selected.stdout)

        self.run_install_home_only("apply", "--context-cap", "60000")
        self.assertTrue(opencode_hook.is_file())
        self.assertIn("60000", self.block_inner(self.installed_prompt()))
        manifest = self.read_json(manifest_path)
        self.assertEqual(manifest["context_cap"], 60000)
        self.assertEqual(manifest["backup_dir"], str(self.backups))
        self.assertEqual(manifest["user_home"], str(self.user_home))
        self.assertEqual(manifest["selected_hooks"], ["claude", "opencode", "pi"])
        verify = self.run_install_home_only("verify")
        self.assertIn("prompt block: ok", verify.stdout)

        uninstall = self.run_install_home_only("uninstall")
        self.assertIn("status: uninstalled", uninstall.stdout)
        self.assertEqual(
            self.read_json(self.config_path),
            {"daemon": {"appendSystemPrompt": original_prompt}},
        )
        self.assertFalse(
            (
                self.user_home / ".claude" / "hooks" / "paseo-lead-read-budget.py"
            ).exists()
        )
        self.assertFalse(opencode_hook.exists())
        self.assertFalse(
            (
                self.user_home
                / ".pi"
                / "agent"
                / "extensions"
                / "paseo-questions-up.ts"
            ).exists()
        )

    def test_legacy_v1_manifest_uses_todays_defaults(self):
        legacy_home = self.root / "legacy-user"
        legacy_home.mkdir()
        env = os.environ.copy()
        env["HOME"] = str(legacy_home)
        env.pop("PASEO_HOME", None)
        original_prompt = "LEGACY ORIGINAL"
        self.write_json(
            self.config_path,
            {"daemon": {"appendSystemPrompt": original_prompt}},
        )
        self.run_install_home_only("apply", env=env)

        manifest_path = self.home / "flow" / "install.json"
        manifest = self.read_json(manifest_path)
        default_backups = (
            legacy_home / ".local" / "share" / "agent-safety-backups"
        ).resolve()
        self.assertEqual(manifest["backup_dir"], str(default_backups))
        self.assertEqual(manifest["user_home"], str(legacy_home.resolve()))
        self.assertEqual(manifest["selected_hooks"], [])

        legacy = {
            key: value
            for key, value in manifest.items()
            if key
            not in ("backup_dir", "user_home", "selected_hooks", "installed_outside")
        }
        legacy["version"] = 1
        self.write_json(manifest_path, legacy)

        verify = self.run_install_home_only("verify", env=env)
        self.assertIn("prompt block: ok", verify.stdout)

        reapplied = self.run_install_home_only("apply", env=env)
        self.assertIn("status: applied", reapplied.stdout)
        migrated = self.read_json(manifest_path)
        self.assertEqual(migrated["version"], 2)
        self.assertEqual(migrated["backup_dir"], str(default_backups))
        self.assertEqual(migrated["user_home"], str(legacy_home.resolve()))
        self.assertEqual(migrated["selected_hooks"], [])
        verify = self.run_install_home_only("verify", env=env)
        self.assertIn("prompt block: ok", verify.stdout)

        uninstall = self.run_install_home_only("uninstall", env=env)
        self.assertIn("status: uninstalled", uninstall.stdout)
        self.assertEqual(
            self.read_json(self.config_path),
            {"daemon": {"appendSystemPrompt": original_prompt}},
        )


class BackupRootTests(InstallerTestBase):
    def installed_root_line(self):
        text = (self.home / "flow" / "bin" / "safe-backup").read_text(encoding="utf-8")
        return next(line for line in text.splitlines() if line.startswith("ROOT = "))

    def test_apply_and_full_write_the_backup_dir_into_the_tool(self):
        for command in ("apply", "full"):
            with self.subTest(command):
                self.write_json(self.config_path, {})
                self.run_install(command)
                self.assertTrue(self.installed_root_line().startswith('ROOT = "%s"' % self.backups))
                self.run_install("uninstall")

    def test_a_quote_or_backslash_in_the_path_stays_part_of_the_path(self):
        self.write_json(self.config_path, {})
        self.backups = self.root / 'a "b" \\n'
        self.run_install("apply")
        env = {k: v for k, v in os.environ.items() if not k.startswith("SAFE_BACKUP_")}
        done = subprocess.run([sys.executable, str(self.home / "flow" / "bin" / "safe-backup"), str(self.config_path)],
                              capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(Path(done.stdout.splitlines()[-1]).parent, self.backups)

    def test_a_missing_root_is_created_private_with_its_parents(self):
        for command in ("apply", "full"):
            with self.subTest(command):
                self.write_json(self.config_path, {})
                self.backups = self.root / command / "a" / "b"
                self.run_install(command)
                self.assertEqual((self.backups / ".safe-backup").read_bytes(), b"")
                for folder in (self.backups, self.backups.parent):
                    self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700, folder)
                self.run_install("uninstall")
                self.assertTrue((self.backups / ".safe-backup").is_file())

    def test_an_empty_root_is_marked(self):
        self.write_json(self.config_path, {})
        self.backups.mkdir()
        self.run_install("apply")
        self.assertTrue((self.backups / ".safe-backup").is_file())

    def test_a_marked_root_keeps_what_it_holds(self):
        self.write_json(self.config_path, {})
        (self.backups / "20000101-000000").mkdir(parents=True)
        (self.backups / "notes").write_text("mine", encoding="utf-8")
        (self.backups / ".safe-backup").write_text("kept", encoding="utf-8")
        self.run_install("apply")
        self.assertEqual((self.backups / ".safe-backup").read_text(encoding="utf-8"), "kept")
        self.assertEqual((self.backups / "notes").read_text(encoding="utf-8"), "mine")
        self.assertTrue((self.backups / "20000101-000000").is_dir())

    def test_a_filled_folder_without_marker_stops_before_any_write(self):
        self.write_json(self.config_path, {})
        self.backups.mkdir()
        (self.backups / "notes").write_text("mine", encoding="utf-8")
        before = self.snapshot()
        for command, extra in (("apply", ()), ("full", ()), ("full", ("--dry-run",))):
            with self.subTest(command=command, extra=extra):
                proc = self.run_install(command, *extra, check=False)
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn("touch %s" % (self.backups / ".safe-backup"), proc.stderr)
                self.assertIn("more than 7 days back will then be removed", proc.stderr)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse((self.home / "flow").exists())

    def test_dry_run_says_what_happens_to_the_root_and_creates_nothing(self):
        self.write_json(self.config_path, {})
        out = self.run_install("full", "--dry-run").stdout
        self.assertIn("backup root %s: create with .safe-backup" % self.backups, out)
        self.assertFalse(self.backups.exists())

    def test_a_root_on_a_volume_that_is_not_mounted_stops(self):
        # in this process with a fake mount table: /Volumes is never touched
        for path in ("/Volumes/gone", "/Volumes/gone/backups"):
            with self.subTest(path), self.assertRaisesRegex(install.InstallError, "/Volumes/gone is not mounted"):
                install.plan_backup_root(Path(path), ismount=lambda volume: False)

    def test_uninstall_makes_an_absent_root_like_apply(self):
        for command in ("apply", "full"):
            with self.subTest(command):
                self.write_json(self.config_path, {})
                self.run_install(command)
                shutil.rmtree(self.backups)
                self.run_install("uninstall")
                self.assertEqual(stat.S_IMODE(self.backups.stat().st_mode), 0o700)
                self.assertTrue((self.backups / ".safe-backup").is_file())
                self.assertTrue(list(self.backups.glob("install-*")))

    def test_uninstall_with_the_root_on_a_volume_that_is_not_mounted_writes_nothing(self):
        self.write_json(self.config_path, {})
        self.run_install("full")
        before = self.snapshot()
        gone = "/Volumes/%s" % self.root.name
        proc = self.run_install("uninstall", "--backup-dir", gone + "/backups", check=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("%s is not mounted" % gone, proc.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_dry_run_with_another_command_than_full_writes_nothing(self):
        self.write_json(self.config_path, {})
        self.run_install("full")
        before = self.snapshot()
        for command in ("uninstall", "apply", "plan", "verify"):
            with self.subTest(command):
                proc = self.run_install(command, "--dry-run", check=False)
                self.assertEqual(proc.returncode, 2, proc.stdout)
                self.assertIn("--dry-run works with full only", proc.stderr)
                self.assertEqual(proc.stdout, "")
                self.assertEqual(self.snapshot(), before)
        self.run_install("full", "--dry-run")
        self.assertEqual(self.snapshot(), before)

    def test_uninstall_takes_the_root_it_finds(self):
        for name, content, marked in (("empty", (), True), ("filled", ("notes",), False),
                                      ("marked", ("notes", ".safe-backup"), True)):
            with self.subTest(name):
                self.backups = self.root / name
                self.write_json(self.config_path, {})
                self.run_install("apply")
                shutil.rmtree(self.backups)
                self.backups.mkdir()
                for entry in content:
                    (self.backups / entry).write_text("mine", encoding="utf-8")
                self.run_install("uninstall")
                self.assertEqual((self.backups / ".safe-backup").is_file(), marked)
                self.assertEqual(len(list(self.backups.glob("install-*"))), 1)
                for entry in content:
                    self.assertEqual((self.backups / entry).read_text(encoding="utf-8"), "mine")

    def test_a_root_that_is_a_file_stops_before_any_write(self):
        self.write_json(self.config_path, {})
        self.run_install("full")
        shutil.rmtree(self.backups)
        self.backups.write_text("mine", encoding="utf-8")
        before = self.snapshot()
        for command, extra in (("apply", ()), ("full", ()), ("full", ("--dry-run",)), ("uninstall", ())):
            with self.subTest(command=command, extra=extra):
                proc = self.run_install(command, *extra, check=False)
                self.assertNotEqual(proc.returncode, 0, proc.stdout)
                self.assertIn("the backup root %s is not a folder" % self.backups, proc.stderr)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.backups.read_text(encoding="utf-8"), "mine")

    def safe_backup_prune(self):
        tool = self.home / "flow" / "bin" / "safe-backup"
        env = {k: v for k, v in os.environ.items() if not k.startswith("SAFE_BACKUP_")}
        done = subprocess.run([sys.executable, str(tool), "--prune"], capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_prune_leaves_the_backup_of_the_installer(self):
        self.write_json(self.config_path, {})
        self.run_install("apply")
        for name in ("install-20200101-000000", "20200101-000000"):
            (self.backups / name).mkdir()
        self.safe_backup_prune()
        self.assertTrue((self.backups / "install-20200101-000000").is_dir())
        self.assertFalse((self.backups / "20200101-000000").exists())

    def installed_before(self, backup):
        """An install whose manifest names this path as its backup, as an earlier version left it."""
        self.write_json(self.config_path, {})
        self.run_install("apply")
        manifest_path = self.home / "flow" / "install.json"
        manifest = self.read_json(manifest_path)
        manifest["backup"] = str(backup)
        self.write_json(manifest_path, manifest)

    def test_the_backup_of_an_earlier_install_is_renamed_and_survives_prune(self):
        for command, extra in (("apply", ()), ("full", ()), ("uninstall", ())):
            for name in ("20200101-100000", "20200101-100000-2"):
                with self.subTest(command=command, name=name):
                    self.backups = self.root / (command + name)
                    self.home = self.root / ("home-" + command + name)
                    self.home.mkdir()
                    old, new = self.backups / name, self.backups / ("install-" + name)
                    self.installed_before(old)
                    old.mkdir()
                    (old / "kept").write_text("mine", encoding="utf-8")
                    if command != "uninstall":
                        for dry in ("plan", "full"):
                            out = self.run_install(dry, *(("--dry-run",) if dry == "full" else ())).stdout
                            self.assertIn("earlier backup %s: rename to %s" % (old, new), out)
                            self.assertTrue(old.is_dir() and not new.exists())
                    tool = (self.home / "flow" / "bin" / "safe-backup").read_text(encoding="utf-8")
                    self.run_install(command, *extra)
                    self.assertFalse(old.exists())
                    self.assertEqual((new / "kept").read_text(encoding="utf-8"), "mine")
                    copy = self.root / "prune-tool"
                    copy.write_text(tool, encoding="utf-8")
                    subprocess.run([sys.executable, str(copy), "--prune"], check=True, capture_output=True, timeout=30,
                                   env={k: v for k, v in os.environ.items() if not k.startswith("SAFE_BACKUP_")})
                    self.assertTrue(new.is_dir())

    def test_other_backup_values_rename_nothing(self):
        outside = self.root / "outside" / "20200101-100000"
        for case in ("outside", "link", "taken", "other shape"):
            with self.subTest(case):
                self.backups = self.root / ("root " + case)
                self.home = self.root / ("home " + case)
                self.home.mkdir()
                old = self.backups / ("20200101-photos" if case == "other shape" else "20200101-100000")
                self.installed_before(outside if case == "outside" else old)
                if case == "outside":
                    outside.mkdir(parents=True)
                elif case == "link":
                    old.symlink_to(self.home)
                else:
                    old.mkdir()
                if case == "taken":
                    (self.backups / "install-20200101-100000").mkdir()
                listing = sorted(p.name for p in self.backups.iterdir())
                (self.home / "flow" / "lead.md").unlink()  # so that apply has work
                out = self.run_install("apply").stdout
                self.assertNotIn("renamed", out)
                self.assertTrue((self.home / "flow" / "lead.md").is_file())
                self.assertEqual(len([p for p in self.backups.iterdir() if p.name not in listing]), 1)
                self.assertTrue(set(listing) <= {p.name for p in self.backups.iterdir()})
                self.assertTrue(outside.is_dir() or case != "outside")


class EarlierBackupTests(InstallerTestBase):
    """Backups of earlier installs that the manifest does not name."""

    def folder(self, name, with_config=True):
        folder = self.backups / name
        target = folder / str(self.config_path if with_config else self.home / "other").lstrip("/")
        target.parent.mkdir(parents=True)
        target.write_text("{}", encoding="utf-8")
        return folder

    def installed(self, manifest_backup=None):
        """An installed flow over an empty root, its manifest naming this folder of the root."""
        self.write_json(self.config_path, {})
        self.run_install("apply")
        shutil.rmtree(self.backups)
        self.backups.mkdir()
        (self.backups / ".safe-backup").touch()
        manifest_path = self.home / "flow" / "install.json"
        manifest = self.read_json(manifest_path)
        manifest["backup"] = str(self.backups / (manifest_backup or "install-19990101-000000"))
        self.write_json(manifest_path, manifest)

    def names(self):
        return sorted(p.name for p in self.backups.iterdir() if p.name != ".safe-backup")

    def check(self, renamed, kept, command="apply"):
        tool = self.root / "prune-tool"
        tool.write_bytes((self.home / "flow" / "bin" / "safe-backup").read_bytes())
        (self.home / "flow" / "lead.md").unlink(missing_ok=True)  # so that apply has work
        self.run_install(command)
        names = self.names()
        for name in renamed:
            self.assertIn("install-" + name, names)
            self.assertNotIn(name, names)
        for name in kept:
            self.assertIn(name, names)
            self.assertNotIn("install-" + name, names)
        subprocess.run([sys.executable, str(tool), "--prune"], check=True, capture_output=True, timeout=30,
                       env={k: v for k, v in os.environ.items() if not k.startswith("SAFE_BACKUP_")})
        for name in renamed:
            self.assertIn("install-" + name, self.names())

    def test_the_second_backup_of_a_run_is_renamed_after_the_first_was(self):
        self.installed("install-20200601-000000")
        (self.backups / "install-20200101-100000").mkdir()
        self.folder("20200101-100000-1")
        self.check(["20200101-100000-1"], [])

    def test_both_backups_of_two_earlier_runs_are_renamed_and_survive_prune(self):
        names = ["20200101-100000", "20200101-100000-1", "20200201-100000", "20200201-100000-1"]
        for command in ("apply", "full", "uninstall"):
            with self.subTest(command):
                self.backups = self.root / ("backups-" + command)
                self.home = self.root / ("home-" + command)
                self.home.mkdir()
                self.installed(names[2])
                for name in names:
                    self.folder(name)
                self.check(names, [], command)

    def test_a_folder_up_to_ten_seconds_after_a_renamed_one_is_renamed(self):
        for anchor in ("named", "install folder"):
            with self.subTest(anchor):
                self.backups = self.root / ("backups " + anchor)
                self.home = self.root / ("home " + anchor)
                self.home.mkdir()
                if anchor == "named":
                    self.installed("20200101-100000")
                    self.folder("20200101-100000")
                else:
                    self.installed()
                    (self.backups / "install-20200101-100000").mkdir()
                inside = ["20200101-100001", "20200101-100010"]
                outside = ["20200101-095959", "20200101-100011"]
                for name in inside + outside:
                    self.folder(name)
                self.check(inside, outside)

    def test_ten_seconds_counts_across_a_day_and_a_name_that_is_no_date_is_kept(self):
        self.installed()
        (self.backups / "install-20200101-235955").mkdir()
        self.folder("20200102-000003")
        self.folder("99999999-999999")
        self.check(["20200102-000003"], ["99999999-999999"])

    def test_folders_that_are_no_backup_of_the_config_keep_their_names(self):
        self.installed()
        self.folder("20200101-100000-1", with_config=False)
        self.folder("20200101-100000")
        self.folder("20200201-100000-2", with_config=False)
        target = self.root / "elsewhere"
        self.folder("20200301-100000-1").rename(target)
        (self.backups / "20200301-100000-1").symlink_to(target)
        before = self.names()
        (self.home / "flow" / "lead.md").unlink()
        self.assertNotIn("renamed", self.run_install("apply").stdout)
        self.assertTrue(set(before) <= set(self.names()))

    def test_a_taken_name_is_left_as_it_is(self):
        self.installed()
        self.folder("20200101-100000-1")
        (self.backups / "install-20200101-100000-1").mkdir()
        before = self.names()
        (self.home / "flow" / "lead.md").unlink()
        self.assertNotIn("renamed", self.run_install("apply").stdout)
        self.assertTrue(set(before) <= set(self.names()))

    def test_a_folder_that_cannot_be_read_keeps_its_name_and_the_install_goes_on(self):
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        self.installed()
        folder = self.folder("20200101-100000-1")
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        (self.home / "flow" / "lead.md").unlink()
        self.assertNotIn("renamed", self.run_install("apply").stdout)
        self.assertIn(folder.name, self.names())

    def test_dry_run_prints_every_rename_and_does_none(self):
        self.installed()
        names = ["20200101-100000", "20200101-100000-1"]
        for name in names:
            self.folder(name)
        before = self.snapshot()
        for command, extra in (("plan", ()), ("full", ("--dry-run",))):
            out = self.run_install(command, *extra).stdout
            for name in names:
                self.assertIn("earlier backup %s: rename to %s"
                              % (self.backups / name, self.backups / ("install-" + name)), out)
        self.assertEqual(self.snapshot(), before)


class BackupRootStopTests(InstallerTestBase):
    def fstab(self, text):
        path = self.root / "fstab"
        path.write_text(text, encoding="utf-8")
        return path

    def plan(self, root, fstab, mounted=()):
        return install.plan_backup_root(Path(root), ismount=lambda p: str(p) in mounted, fstab=fstab)

    def test_media_disks_that_are_not_mounted_stop(self):
        for disk in ("/media/ann/disk", "/run/media/ann/disk"):
            for root in (disk, disk + "/b"):
                with self.subTest(root):
                    with self.assertRaisesRegex(install.InstallError, "%s is not mounted" % disk):
                        self.plan(root, self.root / "none")
                    self.assertEqual(self.plan(root, self.root / "none", mounted=(disk,)), "create")

    def test_a_disk_mounted_right_below_media_goes_on(self):
        self.assertEqual(self.plan("/media/data/backups/x", self.root / "none", mounted=("/media/data",)), "create")

    def test_an_fstab_mount_point_that_is_not_mounted_stops(self):
        point = self.root / "mnt" / "disk"
        table = self.fstab("UUID=x %s ext4 defaults 0 2\n" % point)
        for root in (point, point / "backups"):
            with self.subTest(root):
                with self.assertRaisesRegex(install.InstallError, "%s is not mounted" % point):
                    self.plan(root, table)
                self.assertEqual(self.plan(root, table, mounted=(str(point),)), "create")
        self.assertEqual(self.plan(self.root / "mnt" / "disk-2", table), "create")

    def test_fstab_and_root_are_compared_after_links(self):
        (self.root / "real" / "disk").mkdir(parents=True)
        (self.root / "mnt").symlink_to(self.root / "real")
        table = self.fstab("UUID=x %s ext4 defaults 0 2\n" % (self.root / "mnt" / "disk"))
        with self.assertRaisesRegex(install.InstallError, "is not mounted"):
            self.plan(self.root / "real" / "disk" / "b", table)

    def test_a_blank_written_in_octal_is_read(self):
        table = self.fstab("UUID=x %s/my\\040disk ext4 defaults 0 2\n" % self.root)
        with self.assertRaisesRegex(install.InstallError, "my disk is not mounted"):
            self.plan(self.root / "my disk" / "b", table)

    def test_lines_that_name_no_mount_point_are_skipped(self):
        root = self.root / "b"
        table = self.fstab("# UUID=x %s ext4\n\n%s\n/dev/a none swap sw 0 0\n/dev/b swap swap sw 0 0\n"
                           "UUID=x / ext4 defaults 0 1\n" % (root, root))
        self.assertEqual(self.plan(root, table), "create")

    def test_an_fstab_that_is_absent_or_unreadable_goes_on_silently(self):
        for table in (self.root / "absent", self.root):  # a folder cannot be read as a file
            with self.subTest(table):
                self.assertEqual(self.plan(self.root / "b", table), "create")

    def test_a_mount_the_kernel_lists_counts_as_mounted(self):
        folder = self.root / "bound"
        folder.mkdir()
        table = self.fstab("/srv %s none rw 0 0\n" % folder)
        with mock.patch.object(install, "MOUNTS", str(table)):
            self.assertTrue(install.is_mounted(str(folder)))
        with mock.patch.object(install, "MOUNTS", str(self.root / "absent")):
            self.assertFalse(install.is_mounted(str(folder)))

    def run_with_fstab(self, table, command, *extra):
        code = "import sys, install; install.FSTAB = sys.argv[1]; sys.exit(install.main(sys.argv[2:]))"
        return subprocess.run(
            [sys.executable, "-c", code, str(table), command, "--home", str(self.home), "--user-home",
             str(self.user_home), "--backup-dir", str(self.backups), "--no-reload", *extra],
            cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=30)

    def test_every_command_stops_before_any_write_when_the_disk_is_not_mounted(self):
        self.write_json(self.config_path, {})
        self.run_install("full")
        point = self.root / "mnt" / "disk"
        table = self.fstab("UUID=x %s ext4 defaults 0 2\n" % point)
        self.backups = point / "backups"
        before = self.snapshot()
        for command, extra in (("apply", ()), ("full", ()), ("full", ("--dry-run",)), ("uninstall", ())):
            with self.subTest(command=command, extra=extra):
                proc = self.run_with_fstab(table, command, *extra)
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn("%s is not mounted" % point, proc.stderr)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(point.exists())

    def check_flow_root_stops(self, *roots):
        for root in roots:
            self.backups = root
            before = self.snapshot()
            for command, extra in (("apply", ()), ("full", ()), ("full", ("--dry-run",)), ("uninstall", ())):
                if command == "uninstall" and not (self.home / "flow").exists():
                    continue
                with self.subTest(root=root, command=command, extra=extra):
                    proc = self.run_install(command, *extra, check=False)
                    self.assertEqual(proc.returncode, 1, proc.stdout)
                    self.assertIn("the backup root %s is the flow folder %s or lies inside it"
                                  % (root.resolve(), self.home / "flow"), proc.stderr)
                    self.assertIn("--backup-dir", proc.stderr)
                    self.assertEqual(self.snapshot(), before)

    def test_a_root_in_the_flow_folder_stops_before_any_write(self):
        self.write_json(self.config_path, {})
        flow = self.home / "flow"
        self.check_flow_root_stops(flow, flow / "backups")
        self.assertFalse(flow.exists())
        self.backups = self.root / "backups"
        self.run_install("apply")
        link = self.root / "link"
        link.symlink_to(flow / "bin")
        self.check_flow_root_stops(flow, flow / "backups", link)

    def test_a_sibling_of_the_flow_folder_goes_on(self):
        self.write_json(self.config_path, {})
        self.backups = self.home / "flow-backups"
        self.run_install("full")
        self.run_install("uninstall")

    def test_another_spelling_of_the_flow_folder_stops_on_a_disk_that_ignores_case(self):
        self.write_json(self.config_path, {})
        if not (self.home / "CONFIG.JSON").exists():
            self.skipTest("this disk keeps case apart")
        spelled = self.home / "Flow" / "backups"
        for installed in (False, True):
            if installed:
                self.backups = self.root / "backups"
                self.run_install("apply")
            before = self.snapshot()
            self.backups = spelled
            proc = self.run_install("apply", check=False)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertIn("or lies inside it", proc.stderr)
            if installed:
                self.assertFalse(spelled.exists())
            else:
                self.assertFalse((self.home / "flow").exists())

    def test_a_root_that_was_used_before_and_is_gone_is_created_with_a_note(self):
        note = "this folder was used before and is gone, perhaps a disk that is not mounted"
        for command in ("apply", "full", "uninstall"):
            with self.subTest(command):
                self.write_json(self.config_path, {})
                self.backups = self.root / command
                self.assertNotIn(note, self.run_install("apply").stdout)
                shutil.rmtree(self.backups)
                if command != "uninstall":
                    for dry, extra in (("plan", ()), ("full", ("--dry-run",))):
                        self.assertIn(note, self.run_install(dry, *extra).stdout)
                    self.assertFalse(self.backups.exists())
                self.assertIn(note, self.run_install(command).stdout)
                self.assertTrue((self.backups / ".safe-backup").is_file())
                if command != "uninstall":
                    self.run_install("uninstall")


class MountRecordTests(InstallerTestBase):
    """backup_mounts: the mount points a backup root was on. A mount is what ismount says, never a real one."""

    def setUp(self):
        super().setUp()
        self.disk = self.root / "disk"
        self.disk.mkdir()
        self.write_json(self.config_path, {})

    def run_mounted(self, command, *extra, mounted=()):
        code = ("import os, sys, install; points = sys.argv[1].split(os.pathsep); "
                "os.path.ismount = lambda p: str(p) in points; install.FSTAB = install.MOUNTS = os.devnull; "
                "sys.exit(install.main(sys.argv[2:]))")
        return subprocess.run(
            [sys.executable, "-c", code, os.pathsep.join(map(str, mounted)), command, "--home", str(self.home),
             "--user-home", str(self.user_home), "--backup-dir", str(self.backups), "--no-reload", *extra],
            cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=30)

    def ok(self, command, *extra, mounted=()):
        proc = self.run_mounted(command, *extra, mounted=mounted)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    @property
    def manifest_path(self):
        return self.home / "flow" / "install.json"

    def recorded(self):
        return self.read_json(self.manifest_path)["backup_mounts"]

    def set_recorded(self, value):
        manifest = self.read_json(self.manifest_path)
        manifest.pop("backup_mounts", None)
        if value is not None:
            manifest["backup_mounts"] = value
        self.write_json(self.manifest_path, manifest)

    def check_stops(self):
        before = self.snapshot()
        existed = self.backups.exists()
        for command, extra in (("plan", ()), ("apply", ()), ("full", ()), ("full", ("--dry-run",)), ("uninstall", ())):
            with self.subTest(command=command, extra=extra):
                proc = self.run_mounted(command, *extra)
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn("the backup root %s is not there: %s is not mounted; mount it or choose another "
                              "root with --backup-dir" % (self.backups, self.disk), proc.stderr)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.backups.exists(), existed)

    def test_the_mount_is_recorded_once_and_the_root_stops_when_it_is_gone(self):
        self.backups = self.disk / "b"
        self.ok("full", mounted=(self.disk,))
        self.assertEqual(self.recorded(), [str(self.disk)])
        shutil.rmtree(self.backups)  # what an unmounted disk looks like
        self.check_stops()
        self.backups.mkdir()
        (self.backups / ".safe-backup").touch()
        self.check_stops()
        self.backups = self.root / "other"
        self.ok("apply")
        self.assertEqual(self.recorded(), [str(self.disk)])
        self.backups = self.disk / "b"
        self.check_stops()
        self.ok("apply", mounted=(self.disk,))
        self.assertEqual(self.recorded(), [str(self.disk)])

    def test_a_root_that_is_the_recorded_mount_point_stops(self):
        self.ok("apply")
        self.set_recorded([str(self.disk)])
        self.backups = self.disk
        self.check_stops()

    def test_without_a_recorded_mount_the_root_is_created_with_the_note(self):
        self.backups = self.disk / "b"
        for value in (None, []):
            with self.subTest(value=value):
                self.ok("apply")
                self.set_recorded(value)
                shutil.rmtree(self.backups)
                self.assertIn("used before and is gone", self.ok("apply"))
                self.assertTrue((self.backups / ".safe-backup").is_file())

    def test_a_recorded_mount_that_is_no_list_of_absolute_paths_is_refused(self):
        self.ok("apply")
        for value in ("/x", ["x"], [""], [1], {}):
            with self.subTest(value=value):
                manifest = self.read_json(self.manifest_path)
                manifest["backup_mounts"] = value
                self.write_json(self.manifest_path, manifest)
                before = self.snapshot()
                proc = self.run_mounted("apply")
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn("key 'backup_mounts' must be a list of absolute paths", proc.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_a_manifest_without_the_key_gets_it_once(self):
        self.ok("apply")
        self.set_recorded(None)
        self.ok("apply")
        self.assertEqual(self.recorded(), [])
        self.assertIn("no changes", self.ok("apply"))

    def test_a_mount_found_now_is_added_when_nothing_else_differs(self):
        self.backups = self.disk / "b"
        self.ok("apply")
        self.assertEqual(self.recorded(), [])
        self.assertIn("status: applied", self.ok("apply", mounted=(self.disk,)))
        self.assertEqual(self.recorded(), [str(self.disk)])
        self.assertIn("no changes", self.ok("apply", mounted=(self.disk,)))

    def test_the_nearest_mount_is_added_after_the_ones_recorded_before(self):
        self.backups = self.disk / "inner" / "b"
        self.ok("apply", mounted=(self.disk,))
        self.ok("apply", mounted=(self.disk, self.disk / "inner"))
        self.assertEqual(self.recorded(), [str(self.disk), str(self.disk / "inner")])

    def test_the_backup_root_line_is_printed_once(self):
        for command, extra in (("apply", ()), ("full", ()), ("full", ("--dry-run",)), ("uninstall", ())):
            with self.subTest(command=command, extra=extra):
                if command == "uninstall":
                    self.ok("apply")
                    shutil.rmtree(self.backups)
                else:
                    self.backups = self.root / (command + "".join(extra))
                out = self.ok(command, *extra)
                self.assertEqual(sum(line.startswith("backup root ") for line in out.splitlines()), 1, out)


class LeftBackupTests(InstallerTestBase):
    """The one line about the dated folders that keep their name."""

    LINE = "dated folders with the config file that are not renamed: "

    def setUp(self):
        super().setUp()
        self.write_json(self.config_path, {})

    def folder(self, name, with_config=True):
        target = self.backups / name / str(self.config_path if with_config else self.home / "other").lstrip("/")
        target.parent.mkdir(parents=True)
        target.write_text("{}", encoding="utf-8")

    def installed(self, backup="install-20000301-000000", keep_mounts=False):
        self.run_install("apply")
        shutil.rmtree(self.backups)
        self.backups.mkdir()
        (self.backups / ".safe-backup").touch()
        path = self.home / "flow" / "install.json"
        manifest = self.read_json(path)
        manifest["backup"] = str(self.backups / backup)
        if not keep_mounts:
            del manifest["backup_mounts"]
        self.write_json(path, manifest)

    def told(self, command="plan", *extra):
        lines = [x for x in self.run_install(command, *extra).stdout.splitlines() if x.startswith(self.LINE)]
        self.assertLessEqual(len(lines), 1)
        return lines[0] if lines else None

    def line(self, count, names):
        return ("%s%d (%s); safe-backup removes each 7 days after its date; to keep one: mv %s/<name> "
                "%s/install-<name>" % (self.LINE, count, names, self.backups, self.backups))

    def test_a_lone_folder_of_an_install_is_told_and_kept(self):
        self.installed()
        self.folder("20000101-000000")
        expected = self.line(1, "20000101-000000")
        for command, extra in (("plan", ()), ("full", ("--dry-run",)), ("apply", ())):
            with self.subTest(command):
                self.assertEqual(self.told(command, *extra), expected)
        self.assertTrue((self.backups / "20000101-000000").is_dir())

    def test_the_renamed_folder_is_not_named(self):
        self.installed(backup="20000301-000000")
        self.folder("20000301-000000")
        self.folder("20000101-000000")
        self.assertEqual(self.told("apply"), self.line(1, "20000101-000000"))

    def test_without_a_manifest_the_line_is_printed(self):
        self.backups.mkdir()
        (self.backups / ".safe-backup").touch()
        self.folder("20000101-000000")
        self.assertEqual(self.told(), self.line(1, "20000101-000000"))

    def test_a_folder_whose_new_name_is_taken_is_counted(self):
        self.installed(backup="20000301-000000")
        self.folder("20000301-000000")
        self.folder("install-20000301-000000")
        self.assertEqual(self.told(), self.line(1, "20000301-000000"))

    def test_nothing_left_or_no_config_prints_nothing(self):
        self.installed()
        self.assertIsNone(self.told())
        self.folder("20000101-000000", with_config=False)
        self.assertIsNone(self.told())

    def test_seven_folders_name_the_five_oldest(self):
        self.installed()
        names = ["200001%02d-000000" % day for day in range(1, 8)]
        for name in reversed(names):
            self.folder(name)
        self.assertEqual(self.told(), self.line(7, ", ".join(names[:5]) + " and 2 more"))

    def test_folders_of_one_second_are_ordered_by_number(self):
        self.installed()
        for name in ("20000101-000000-10", "20000101-000000-2"):
            self.folder(name)
        self.assertEqual(self.told(), self.line(2, "20000101-000000-2, 20000101-000000-10"))

    def test_a_manifest_with_the_key_prints_nothing(self):
        self.installed(keep_mounts=True)
        self.folder("20000101-000000")
        for command, extra in (("plan", ()), ("full", ("--dry-run",)), ("apply", ()), ("full", ())):
            with self.subTest(command=command, extra=extra):
                self.assertIsNone(self.told(command, *extra))


class UserHomeTests(InstallerTestBase):
    def test_bad_user_home_is_refused_before_any_write(self):
        self.write_json(self.config_path, {"daemon": {}})
        missing = self.root / "no-such-home"
        cases = (("relative-home", "absolute"), (str(missing), "not a directory"))
        for value, message in cases:
            for command in ("plan", "apply", "verify"):
                with self.subTest(value=value, command=command):
                    before = self.snapshot()
                    proc = self.run_install_home_only(
                        command,
                        "--user-home",
                        value,
                        "--backup-dir",
                        str(self.backups),
                        "--hooks",
                        "claude",
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 1)
                    self.assertIn(message, proc.stderr)
                    self.assertEqual(self.snapshot(), before)
                    self.assertFalse((self.home / "flow").exists())
                    self.assertFalse(missing.exists())

    def test_uninstall_works_after_the_user_home_was_deleted(self):
        original = {"daemon": {"appendSystemPrompt": "OLD"}}
        self.write_json(self.config_path, original)
        self.run_install("apply", "--replace-prompt")
        self.user_home.rmdir()
        self.run_install_home_only("uninstall")
        self.assertEqual(self.read_json(self.config_path), original)


class KeepTextTests(InstallerTestBase):
    def test_keep_text_plan_apply_second_apply_and_uninstall(self):
        original_prompt = "ROLES: lead launches agents.\nSTYLE: short answers."
        self.write_json(
            self.config_path,
            {
                "daemon": {"appendSystemPrompt": original_prompt},
                "theme": "dark",
            },
        )
        keep_file = self.root / "keep.txt"
        kept = "STYLE: short answers.\nLANGUAGE: English"
        keep_file.write_text(kept + "\n\n", encoding="utf-8")

        before = self.snapshot()
        plan = self.run_install("plan", "--keep-text", str(keep_file))
        self.assertIn("status: changes pending", plan.stdout)
        self.assertEqual(self.snapshot(), before)
        for secret in (kept, "LANGUAGE: English", original_prompt, "ROLES: lead"):
            self.assertNotIn(secret, plan.stdout + plan.stderr)

        applied = self.run_install("apply", "--keep-text", str(keep_file))
        prompt = self.installed_prompt()
        self.assertTrue(prompt.startswith(kept + "\n" + BEGIN + "\n"))
        self.assertTrue(prompt.endswith(END))
        self.assertNotIn("ROLES: lead", prompt)
        self.assertNotIn("{{", prompt)
        for secret in (kept, "LANGUAGE: English", original_prompt, "ROLES: lead"):
            self.assertNotIn(secret, applied.stdout + applied.stderr)

        manifest = self.read_json(self.home / "flow" / "install.json")
        self.assertEqual(
            manifest["previous_prompt_outside"],
            {"before": original_prompt, "after": ""},
        )

        snapshot = self.snapshot()
        second = self.run_install("apply")
        self.assertIn("no changes", second.stdout)
        self.assertEqual(self.snapshot(), snapshot)
        self.assertEqual(self.installed_prompt(), prompt)
        plan_again = self.run_install("plan")
        self.assertIn("status: no changes", plan_again.stdout)
        verify = self.run_install_home_only("verify")
        self.assertIn("prompt block: ok", verify.stdout)

        uninstall = self.run_install_home_only("uninstall")
        self.assertIn("status: uninstalled", uninstall.stdout)
        self.assertEqual(
            self.read_json(self.config_path),
            {
                "daemon": {"appendSystemPrompt": original_prompt},
                "theme": "dark",
            },
        )

    def test_keep_text_after_initial_apply_restores_original_mixed_prompt(self):
        original_prompt = "ROLE: lead\nSTYLE: short"
        self.write_json(
            self.config_path,
            {"daemon": {"appendSystemPrompt": original_prompt}},
        )
        self.run_install("apply")
        keep_file = self.root / "keep.txt"
        keep_file.write_text("STYLE: short\n", encoding="utf-8")
        self.run_install("apply", "--keep-text", str(keep_file))
        prompt = self.installed_prompt()
        self.assertTrue(prompt.startswith("STYLE: short\n" + BEGIN + "\n"))
        self.assertNotIn("ROLE: lead", prompt)
        manifest = self.read_json(self.home / "flow" / "install.json")
        self.assertEqual(
            manifest["previous_prompt_outside"],
            {"before": original_prompt, "after": ""},
        )
        verify = self.run_install_home_only("verify")
        self.assertIn("prompt block: ok", verify.stdout)
        self.run_install_home_only("uninstall")
        self.assertEqual(self.installed_prompt(), original_prompt)

    def test_keep_text_on_empty_prompt_repeated_restores_empty_prompt(self):
        self.write_json(self.config_path, {"daemon": {}})
        keep_file = self.root / "keep.txt"
        keep_file.write_text("STYLE ONLY\n", encoding="utf-8")
        self.run_install("apply", "--keep-text", str(keep_file))
        self.assertIn("STYLE ONLY", self.installed_prompt())
        self.run_install("apply", "--keep-text", str(keep_file))
        manifest = self.read_json(self.home / "flow" / "install.json")
        self.assertIsNone(manifest["previous_prompt_outside"])
        self.run_install_home_only("uninstall")
        self.assertEqual(self.read_json(self.config_path), {"daemon": {}})

    def test_keep_text_rejects_bad_input_before_writes(self):
        self.write_json(
            self.config_path,
            {"daemon": {"appendSystemPrompt": "OLD MIXED"}},
        )
        missing = self.root / "missing-keep.txt"
        before = self.snapshot()
        proc = self.run_install("apply", "--keep-text", str(missing), check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not found", proc.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.home / "flow").exists())
        self.assertFalse(self.backups.exists())

        cases = [
            "STYLE\n" + BEGIN + "\nSECRET-KEEP-TEXT\n",
            "STYLE\n" + END + "\n",
        ]
        for index, content in enumerate(cases):
            bad_file = self.root / ("bad-keep-%d.txt" % index)
            bad_file.write_text(content, encoding="utf-8")
            for command in ("plan", "apply"):
                before = self.snapshot()
                proc = self.run_install(
                    command, "--keep-text", str(bad_file), check=False
                )
                self.assertEqual(proc.returncode, 1)
                self.assertIn("marker", proc.stderr)
                self.assertNotIn("SECRET-KEEP-TEXT", proc.stdout + proc.stderr)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse((self.home / "flow").exists())
                self.assertFalse(self.backups.exists())

        valid = self.root / "valid-keep.txt"
        valid.write_text("STYLE\n", encoding="utf-8")
        before = self.snapshot()
        proc = self.run_install(
            "apply",
            "--replace-prompt",
            "--keep-text",
            str(valid),
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("--keep-text", proc.stderr)
        self.assertIn("--replace-prompt", proc.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.home / "flow").exists())
        self.assertFalse(self.backups.exists())

    def test_changed_keep_file_still_restores_the_first_prompt(self):
        original_prompt = "ROLE: lead\nSTYLE: short"
        original = {"daemon": {"appendSystemPrompt": original_prompt}}
        self.write_json(self.config_path, original)
        keep_file = self.root / "keep.txt"
        keep_file.write_text("STYLE: short\n", encoding="utf-8")
        self.run_install("apply", "--keep-text", str(keep_file))
        keep_file.write_text("STYLE: long\n", encoding="utf-8")
        self.run_install("apply", "--keep-text", str(keep_file))
        prompt = self.installed_prompt()
        self.assertTrue(prompt.startswith("STYLE: long\n" + BEGIN + "\n"))
        self.assertNotIn("STYLE: short", prompt)
        self.run_install_home_only("verify")
        self.run_install_home_only("uninstall")
        self.assertEqual(self.read_json(self.config_path), original)

    def test_replace_prompt_after_keep_text_restores_the_first_prompt(self):
        original_prompt = "ROLE: lead\nSTYLE: short"
        original = {"daemon": {"appendSystemPrompt": original_prompt}}
        self.write_json(self.config_path, original)
        keep_file = self.root / "keep.txt"
        keep_file.write_text("STYLE: short\n", encoding="utf-8")
        self.run_install("apply", "--keep-text", str(keep_file))
        self.run_install("apply", "--replace-prompt")
        prompt = self.installed_prompt()
        self.assertTrue(prompt.startswith(BEGIN))
        self.assertNotIn("STYLE: short", prompt)
        self.run_install_home_only("verify")
        self.run_install_home_only("uninstall")
        self.assertEqual(self.read_json(self.config_path), original)

    def test_help_describes_keep_text_and_manifest_options(self):
        proc = subprocess.run(
            [sys.executable, str(INSTALL), "--help"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("--keep-text", proc.stdout)
        self.assertIn("--replace-prompt", proc.stdout)
        self.assertIn("manifest", proc.stdout)


if __name__ == "__main__":
    unittest.main()
