import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK = REPO_ROOT / "hooks" / "claude" / "paseo-lead-read-budget.py"


class HookCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.paseo = self.root / "paseo"
        self.home.mkdir()
        (self.paseo / "agents" / "box").mkdir(parents=True)
        self.transcript = self.root / "transcript.jsonl"
        self.write_agent("lead-agent", None)
        self.write_agent("child-agent", "lead-agent")

    def tearDown(self):
        self._tmp.cleanup()

    def write_agent(self, agent_id, parent):
        labels = {} if parent is None else {"paseo.parent-agent-id": parent}
        path = self.paseo / "agents" / "box" / (agent_id + ".json")
        path.write_text(
            json.dumps({"id": agent_id, "labels": labels}), encoding="utf-8"
        )

    def write_transcript(self, text):
        line = {"type": "user", "message": {"content": text}}
        self.transcript.write_text(json.dumps(line) + "\n", encoding="utf-8")

    def run_hook(self, tool, tool_input, agent="lead-agent", user_text=None):
        if user_text is not None:
            self.write_transcript(user_text)
        payload = {
            "tool_name": tool,
            "tool_input": tool_input,
            "transcript_path": str(self.transcript),
        }
        env = dict(os.environ)
        env["HOME"] = str(self.home)
        env["PASEO_HOME"] = str(self.paseo)
        if agent is None:
            env.pop("PASEO_AGENT_ID", None)
        else:
            env["PASEO_AGENT_ID"] = agent
        return subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            env=env,
            timeout=20,
        )

    def read(
        self, offset=1, limit=10, file_path="/repo/x.py", agent="lead-agent", text=None
    ):
        tool_input = {"file_path": file_path, "offset": offset}
        if limit is not None:
            tool_input["limit"] = limit
        return self.run_hook(
            "Read",
            tool_input,
            agent=agent,
            user_text="fix the bug" if text is None else text,
        )

    def create_agent(self, title, prompt, agent="lead-agent", user_text="fix the bug"):
        return self.run_hook(
            "mcp__paseo__create_agent",
            {"title": title, "initialPrompt": prompt, "subscribe": True},
            agent=agent,
            user_text=user_text,
        )


class TestLeadReadBudget(HookCase):
    def test_no_agent_id_passes(self):
        result = self.run_hook("Agent", {}, agent=None, user_text="fix the bug")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_read_without_limit_refused(self):
        result = self.read(limit=None)
        self.assertEqual(result.returncode, 2)
        self.assertIn("limit", result.stderr)

    def test_read_limit_81_refused(self):
        result = self.read(limit=81)
        self.assertEqual(result.returncode, 2)
        self.assertIn("limit <= 80", result.stderr)

    def test_read_limit_80_allowed(self):
        result = self.read(limit=80)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")

    def test_ninth_read_refused(self):
        for i in range(8):
            result = self.read(offset=1 + i * 10, limit=10)
            self.assertEqual(result.returncode, 0, result.stderr)
        ninth = self.read(offset=1 + 8 * 10, limit=10)
        self.assertEqual(ninth.returncode, 2)
        self.assertIn("8/8 read calls", ninth.stderr)

    def test_analysis_wording_allows_150_lines(self):
        allowed = self.read(limit=150, text="analyze this module")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        refused = self.read(offset=200, limit=151, text="analyze this module")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("limit <= 150", refused.stderr)

    def test_repeated_range_refused(self):
        first = self.read(offset=5, limit=20)
        self.assertEqual(first.returncode, 0, first.stderr)
        second = self.read(offset=5, limit=20)
        self.assertEqual(second.returncode, 2)
        self.assertIn("already read", second.stderr)

    def test_read_after_create_agent_refused(self):
        created = self.run_hook(
            "mcp__paseo__create_agent",
            {
                "title": "Peer: do the work",
                "initialPrompt": "accept: x\n\npacket",
                "subscribe": True,
            },
            user_text="fix the bug",
        )
        self.assertEqual(created.returncode, 0, created.stderr)
        updated = json.loads(created.stdout)["hookSpecificOutput"]["updatedInput"]
        self.assertTrue(updated["initialPrompt"].startswith("role: peer\n"))
        after = self.read(offset=1, limit=10)
        self.assertEqual(after.returncode, 2)
        self.assertIn("end the turn", after.stderr)

    def test_agent_and_heartbeat_tools_refused_for_all(self):
        tools = [
            "Agent",
            "Task",
            "mcp__paseo__create_heartbeat",
            "CronCreate",
            "ScheduleWakeup",
        ]
        for agent in ("lead-agent", "child-agent"):
            for tool in tools:
                with self.subTest(agent=agent, tool=tool):
                    result = self.run_hook(
                        tool, {}, agent=agent, user_text="fix the bug"
                    )
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("PASEO CHAIN:", result.stderr)

    def test_browser_tools_refused_for_lead_and_allowed_for_child(self):
        tools = [
            "mcp__paseo__browser_new_tab",
            "mcp__claude-in-chrome__navigate",
            "mcp__computer-use__screenshot",
        ]
        for tool in tools:
            with self.subTest(tool=tool):
                lead = self.run_hook(
                    tool, {}, agent="lead-agent", user_text="fix the bug"
                )
                self.assertEqual(lead.returncode, 2)
                self.assertIn("browser", lead.stderr)
                child = self.run_hook(
                    tool, {}, agent="child-agent", user_text="fix the bug"
                )
                self.assertEqual(child.returncode, 0, child.stderr)

    def test_child_ask_and_send_tools_refused(self):
        for tool in ("AskUserQuestion", "ExitPlanMode", "EnterPlanMode"):
            with self.subTest(tool=tool):
                result = self.run_hook(
                    tool, {}, agent="child-agent", user_text="fix the bug"
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("QUESTIONS UP", result.stderr)
        sent = self.run_hook(
            "mcp__paseo__send_agent_prompt",
            {"agentId": "lead-agent", "prompt": "hello"},
            agent="child-agent",
            user_text="fix the bug",
        )
        self.assertEqual(sent.returncode, 2)
        self.assertIn("children never call send_agent_prompt", sent.stderr)

    def test_bash_paseo_run_refused_and_quoted_rg_allowed(self):
        refused = self.run_hook(
            "Bash", {"command": "paseo run child-1"}, user_text="fix the bug"
        )
        self.assertEqual(refused.returncode, 2)
        self.assertIn("LAUNCH", refused.stderr)
        allowed = self.run_hook(
            "Bash",
            {"command": 'rg "paseo run" x'},
            user_text="fix the bug",
        )
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        child_refused = self.run_hook(
            "Bash",
            {"command": "cd /repo && paseo send x"},
            agent="child-agent",
            user_text="fix the bug",
        )
        self.assertEqual(child_refused.returncode, 2)
        self.assertIn("REPORT", child_refused.stderr)

    def test_role_line_added_from_longest_title_prefix(self):
        cases = [
            ("Scout-analyze: why", "scout-analyze"),
            ("Scout: map", "scout"),
            ("Peer-strong: review", "peer-strong"),
            ("Peer: build", "peer"),
            ("Reviewer-strict: audit", "reviewer-strict"),
            ("Reviewer-ui: screen", "reviewer-ui"),
            ("Reviewer: diff", "reviewer"),
            ("Researcher: docs", "researcher"),
            ("Secretary: map", "secretary"),
            ("SCOUT-ANALYZE: caps", "scout-analyze"),
            ("Peer", "peer"),
        ]
        for title, role in cases:
            with self.subTest(title=title):
                result = self.create_agent(title, "accept: x\n\npacket")
                self.assertEqual(result.returncode, 0, result.stderr)
                updated = json.loads(result.stdout)["hookSpecificOutput"][
                    "updatedInput"
                ]
                self.assertEqual(
                    updated["initialPrompt"], "role: %s\naccept: x\n\npacket" % role
                )
                self.assertNotIn("report-to-lead", updated["initialPrompt"])

    def test_existing_role_line_kept(self):
        result = self.create_agent("Scout: map", "role: peer\naccept: x\n\npacket")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        with_notify = self.run_hook(
            "mcp__paseo__create_agent",
            {
                "title": "Scout: map",
                "initialPrompt": "role: peer\naccept: x\n\npacket",
                "notifyOnFinish": True,
                "subscribe": False,
            },
            user_text="fix the bug",
        )
        self.assertEqual(with_notify.returncode, 0, with_notify.stderr)
        updated = json.loads(with_notify.stdout)["hookSpecificOutput"]["updatedInput"]
        self.assertEqual(updated["initialPrompt"], "role: peer\naccept: x\n\npacket")
        self.assertNotIn("notifyOnFinish", updated)
        self.assertIs(updated["subscribe"], True)

    def test_title_without_known_role_left_alone(self):
        for title in ("Lead: dispatch", "Something else", "", "Peer review of X", "Reviewers list"):
            with self.subTest(title=title):
                result = self.create_agent(title, "accept: x\n\npacket")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_send_agent_prompt_no_report_line_and_no_output_when_unchanged(self):
        changed = self.run_hook(
            "mcp__paseo__send_agent_prompt",
            {
                "agentId": "child-agent",
                "prompt": "hello",
                "subscribe": False,
                "notifyOnFinish": True,
            },
            user_text="fix the bug",
        )
        self.assertEqual(changed.returncode, 0, changed.stderr)
        updated = json.loads(changed.stdout)["hookSpecificOutput"]["updatedInput"]
        self.assertEqual(updated, {"agentId": "child-agent", "prompt": "hello"})
        unchanged = self.run_hook(
            "mcp__paseo__send_agent_prompt",
            {"agentId": "child-agent", "prompt": "role: peer\nhello"},
            user_text="fix the bug",
        )
        self.assertEqual(unchanged.returncode, 0, unchanged.stderr)
        self.assertEqual(unchanged.stdout, "")

    def test_hint_without_config_uses_list_profiles(self):
        config = self.paseo / "config.json"
        self.assertFalse(config.exists())
        result = self.read(limit=81)
        self.assertEqual(result.returncode, 2)
        self.assertIn("list_profiles", result.stderr)
        self.assertIn("role: scout-analyze", result.stderr)
        self.assertIn("role: scout", result.stderr)
        self.assertNotIn("provider=", result.stderr)
        self.assertNotIn("settings=", result.stderr)

    def test_hint_uses_profiles_from_config(self):
        config = self.paseo / "config.json"
        config.write_text(
            json.dumps(
                {
                    "daemon": {
                        "agentProfiles": [
                            {
                                "id": "scout",
                                "provider": "acme",
                                "model": "cheap-one",
                                "modeId": "plan",
                            },
                            {
                                "id": "scout-analyze",
                                "provider": "acme",
                                "model": "strong-one",
                                "modeId": "plan",
                            },
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        result = self.read(limit=81)
        self.assertEqual(result.returncode, 2)
        self.assertIn("acme/strong-one", result.stderr)
        self.assertIn("acme/cheap-one", result.stderr)
        self.assertIn("role: scout-analyze", result.stderr)
        self.assertIn("role: scout", result.stderr)
        self.assertIn('"modeId": "plan"', result.stderr)


if __name__ == "__main__":
    unittest.main()
