#!/usr/bin/env python3
"""Tests of hooks/claude/paseo-lead-read-budget.py. Run: python3 -m unittest tests.test_lead_hook (LEAD_HOOK=<copy> tests a copy)"""
import atexit
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

LIVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "claude", "paseo-lead-read-budget.py")
HOOK = os.environ.get("LEAD_HOOK") or LIVE   # LEAD_HOOK=<copy>: test a changed copy, never the live file
sys.path.insert(0, os.path.dirname(LIVE))
spec = importlib.util.spec_from_file_location("lead_read_budget", HOOK, loader=importlib.machinery.SourceFileLoader("lead_read_budget", HOOK))
hook = importlib.util.module_from_spec(spec)
# The hook computes its paths when it is loaded: give it a home of the test, never the real one.
_home = tempfile.mkdtemp()
atexit.register(shutil.rmtree, _home, True)
_kept = {name: os.environ.get(name) for name in ("HOME", "PASEO_HOME")}
os.environ.update(HOME=_home, PASEO_HOME=os.path.join(_home, ".paseo"))
try:
    spec.loader.exec_module(hook)
finally:
    for _name, _value in _kept.items():
        if _value is None:
            os.environ.pop(_name, None)
        else:
            os.environ[_name] = _value

LAUNCH = "paseo " + "run"  # kept apart so that this file can be written from a shell


def refused(cmd):
    code = hook.shell_code(cmd) if hasattr(hook, "shell_code") else cmd
    return bool(hook.PASEO_CLI_DISPATCH.search(code))


def transcript(records):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
    for r in records:
        f.write(json.dumps(r, separators=(",", ":")) + "\n")
    f.close()
    return f.name


def user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def queued(text):
    return {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt",
                                                 "prompt": [{"type": "text", "text": text}]}}


NOTICE = 'Agent 007be70e-2589-4eb8-86b5-b9aa08988979 (Reviewer: x) finished.\n<paseo-message kind="agent-notification" event="finished"/>'


class LaunchCommand(unittest.TestCase):
    def test_the_cli_launch_is_refused(self):
        self.assertTrue(refused(LAUNCH + " --provider x 'do it'"))
        self.assertTrue(refused("cd /tmp && " + LAUNCH + " x"))
        self.assertTrue(refused("echo $(" + LAUNCH + " x)"))

    def test_a_note_in_a_quoted_heredoc_is_not_a_launch(self):
        cmd = "cat > notes.md <<'E'\nnever use `" + LAUNCH + "` from a shell\n" + LAUNCH + " is the CLI form\nE\nls"
        self.assertFalse(refused(cmd))
        cmd = "python3 - <<\"PY\"\nprint('''\n" + LAUNCH + " x\n''')\nPY"
        self.assertFalse(refused(cmd))

    def test_a_heredoc_fed_to_a_shell_is_still_checked(self):
        self.assertTrue(refused("bash <<'E'\n" + LAUNCH + " x\nE"))
        self.assertTrue(refused("/bin/sh -e <<'E'\n" + LAUNCH + " x\nE"))

    def test_an_unquoted_heredoc_is_still_checked(self):
        # the shell expands `...` and $(...) in an unquoted heredoc
        self.assertTrue(refused("cat <<E\n`" + LAUNCH + " x`\nE"))

    def test_a_command_after_the_heredoc_is_checked(self):
        self.assertTrue(refused("cat > n.md <<'E'\nnote\nE\n" + LAUNCH + " x"))

    def test_help_is_not_a_launch(self):
        self.assertFalse(refused(LAUNCH + " --help"))
        self.assertFalse(refused("paseo agent run -h"))
        self.assertTrue(refused(LAUNCH + " --helper x"))


class WholeSmallFile(unittest.TestCase):
    """An edit inside a script reads the file whole, with no limit: a file of at most one range is one range."""

    def file(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
        f.write(text)
        f.close()
        return f.name

    def test_a_file_of_at_most_one_range_counts_as_that_range(self):
        self.assertEqual(hook.whole_file_limit(self.file("x\n" * 42), 80), 42)
        self.assertEqual(hook.whole_file_limit(self.file("x\n" * 80), 80), 80)
        self.assertEqual(hook.whole_file_limit(self.file("last line without an end"), 80), 1)

    def test_a_longer_file_still_needs_a_range(self):
        self.assertIsNone(hook.whole_file_limit(self.file("x\n" * 81), 80))

    def test_few_lines_that_are_long_still_need_a_range(self):
        self.assertIsNone(hook.whole_file_limit(self.file("x" * 40000 + "\n"), 80))

    def test_an_empty_or_a_missing_file_needs_a_range(self):
        self.assertIsNone(hook.whole_file_limit(self.file(""), 80))
        self.assertIsNone(hook.whole_file_limit("/nonexistent/file.js", 80))


class Turns(unittest.TestCase):
    def test_a_notice_that_starts_a_turn_counts(self):
        path = transcript([user("build it"), user(NOTICE)])
        self.assertEqual(hook.scan_transcript(path)[0], 2)
        os.unlink(path)

    def test_a_notice_that_arrives_inside_a_turn_counts_too(self):
        # Lead was still working when the child finished: the notice is stored as a queued command.
        path = transcript([user("build it"), queued(NOTICE)])
        self.assertEqual(hook.scan_transcript(path)[0], 2)
        os.unlink(path)

    def test_other_attachments_are_no_turn(self):
        path = transcript([user("build it"), {"type": "attachment", "attachment": {"type": "hook_success"}},
                           {"type": "attachment", "attachment": {"type": "queued_command", "prompt": []}}])
        self.assertEqual(hook.scan_transcript(path)[0], 1)
        os.unlink(path)


class Helpers(unittest.TestCase):
    """The small functions main() rests on."""

    def test_a_heredoc_with_a_backslash_delimiter_is_text_too(self):
        self.assertFalse(refused("cat > n.md <<\\E\n" + LAUNCH + " x\nE\nls"))
        self.assertTrue(refused("cat > n.md <<\\E\nnote\nE\n" + LAUNCH + " x"))

    def test_the_role_line_comes_from_a_title_that_names_a_role_and_nothing_else(self):
        self.assertEqual(hook.with_role_line("Peer", "goal: x"), "role: peer\ngoal: x")
        self.assertEqual(hook.with_role_line("Scout: map", ""), "role: scout")
        self.assertEqual(hook.with_role_line("Peer review of X", "goal: x"), "goal: x")
        self.assertEqual(hook.with_role_line("Peer: x", "role: peer-strong\ngoal: x"), "role: peer-strong\ngoal: x")
        self.assertEqual(hook.with_role_line(None, "goal: x"), "goal: x")
        self.assertIsNone(hook.with_role_line("Peer: x", None))

    def test_skill_files_are_known_and_their_pictures_are_not(self):
        folder = hook.SKILL_DIRS[0]
        self.assertTrue(hook.is_skill_doc(os.path.join(folder, "x", "SKILL.md")))
        self.assertFalse(hook.is_skill_doc(os.path.join(folder, "x", "shot.png")))
        self.assertFalse(hook.is_skill_doc("/tmp/SKILL.md"))
        self.assertFalse(hook.is_skill_doc(""))
        self.assertFalse(hook.is_skill_doc(None))

    def test_the_own_state_file_and_the_flow_notes_are_free_and_nothing_else(self):
        state = os.path.join(hook.PASEO_HOME, "plugin-data", "smart-session", "state")
        flow = os.path.join(hook.PASEO_HOME, "flow")
        own = os.path.join(state, "lab-agent.md")
        self.assertTrue(hook.is_own_flow_file(own, "lab-agent"))
        self.assertTrue(hook.is_own_flow_file(os.path.join(flow, "lead.md"), "lab-agent"))
        self.assertTrue(hook.is_own_flow_file(os.path.join(flow, "playbooks", "recovery.md"), "lab-agent"))
        self.assertFalse(hook.is_own_flow_file(os.path.join(state, "another-agent.md"), "lab-agent"))
        self.assertFalse(hook.is_own_flow_file(os.path.join(flow, "bin", "heavy"), "lab-agent"))
        self.assertFalse(hook.is_own_flow_file("/tmp/notes.md", "lab-agent"))
        self.assertFalse(hook.is_own_flow_file("", "lab-agent"))
        self.assertFalse(hook.is_own_flow_file(os.path.join(flow, "lead.md"), ""))

    def test_a_question_about_the_code_with_no_file_named_needs_a_scout(self):
        self.assertTrue(hook.needs_scout("analyze the checkout flow"))
        self.assertFalse(hook.needs_scout("add a button"))
        self.assertFalse(hook.needs_scout("analyze src/a.js"))
        self.assertFalse(hook.needs_scout("analyze the checkout on the server"))
        self.assertFalse(hook.needs_scout("why is 10.0.0.12 slow"))

    def test_a_whole_file_is_one_range_up_to_200_bytes_a_line(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
        f.write(("x" * 199 + "\n") * 80)
        f.close()
        self.assertEqual(hook.whole_file_limit(f.name, 80), 80)
        with open(f.name, "w") as longer:                       # one byte more, in the same 80 lines
            longer.write(("x" * 199 + "\n") * 79 + "x" * 200 + "\n")
        self.assertIsNone(hook.whole_file_limit(f.name, 80))
        os.unlink(f.name)

    def test_a_profile_is_found_by_id_or_by_name(self):
        kept = hook.config_profiles
        hook.config_profiles = lambda: [{"id": "p1", "name": "Peer", "provider": "x", "model": "y", "modeId": "m"},
                                        {"id": "p2", "name": "Scout-analyze"}]
        try:
            self.assertEqual(hook.find_profile("p1")["name"], "Peer")
            self.assertEqual(hook.find_profile("scout-analyze")["id"], "p2")
            self.assertIsNone(hook.find_profile("nobody"))
            self.assertEqual(hook.profile_ref("nobody", "Scout"), "use the Scout profile from list_profiles")
            self.assertEqual(hook.profile_ref("p1", "Peer"), 'provider="x/y", settings={"modeId": "m"}')
        finally:
            hook.config_profiles = kept


class Requests(unittest.TestCase):
    """scan_transcript: turns, the number of the user's requests, and the text of the last one."""

    def scan(self, records):
        path = transcript(records)
        try:
            return hook.scan_transcript(path)
        finally:
            os.unlink(path)

    def test_a_system_wake_is_a_turn_but_not_a_request(self):
        self.assertEqual(self.scan([user("build it"), user("<paseo-system>x</paseo-system>")]), (2, 1, "build it"))
        self.assertEqual(self.scan([user("build it"), user("<task-notification>x"), user("now fix it")]), (3, 2, "now fix it"))

    def test_summaries_hidden_records_and_local_output_are_no_turn(self):
        def marked(key):
            return {"type": "user", key: True, "message": {"role": "user", "content": "text"}}
        records = [user("a"), marked("isMeta"), marked("isCompactSummary"), marked("isVisibleInTranscriptOnly"),
                   user("<local-command-stdout>x</local-command-stdout>"),
                   user("This session is being continued from a previous conversation that ran out of context."),
                   user("b")]
        self.assertEqual(self.scan(records), (2, 2, "b"))

    def test_a_command_is_its_arguments_or_its_name_and_a_local_one_is_no_turn(self):
        goal = user("<command-name>/goal</command-name>\n<command-args>do x</command-args>")
        clear = user("<command-name>/clear</command-name>")
        skill = user("<command-name>/some-plugin:brainstorming</command-name>")
        self.assertEqual(self.scan([user("a"), clear, goal]), (2, 2, "do x"))
        self.assertEqual(self.scan([user("a"), skill]), (2, 2, "/some-plugin:brainstorming"))

    def test_text_in_a_list_counts_and_a_tool_result_does_not(self):
        listed = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "from a list"}]}}
        result = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "x"}]}}
        self.assertEqual(self.scan([listed]), (1, 1, "from a list"))
        self.assertEqual(self.scan([user("a"), result, user("b")]), (2, 2, "b"))

    def test_records_that_are_no_user_text_do_not_end_the_scan(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        f.write('{"type":"assistant","message":{"content":"hello"}}\n')
        f.write('{"type":"user", broken\n')
        f.write('{"type":"attachment","attachment":{"type":"hook_success","note":"queued_command"}}\n')
        f.write('{"type":"assistant","message":{"type":"user"}}\n')
        f.write(json.dumps(user("written with spaces")) + "\n")
        f.close()
        try:
            self.assertEqual(hook.scan_transcript(f.name), (1, 1, "written with spaces"))
        finally:
            os.unlink(f.name)

    def test_a_transcript_that_cannot_be_read_says_so(self):
        self.assertEqual(hook.scan_transcript("/nonexistent/t.jsonl"), (-1, -1, ""))


class Budget(unittest.TestCase):
    """main() for a Lead and for a child, with the agent record, the turn and the state held in memory."""

    def setUp(self):
        self.saved = {n: getattr(hook, n) for n in ("agent_record", "scan_transcript", "load_state", "save_state")}
        self.state, self.turn, self.text, self.real = {}, 1, "add a button", 1
        self.labels = {}
        hook.agent_record = lambda agent_id: {"labels": self.labels}
        hook.scan_transcript = lambda path: (self.turn, self.real, self.text)
        hook.load_state = lambda agent_id: dict(self.state)
        hook.save_state = lambda agent_id, st: self.state.update(st) or None
        self.folder = tempfile.mkdtemp()
        os.environ["PASEO_AGENT_ID"] = "lab-agent"

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(hook, name, value)
        os.environ.pop("PASEO_AGENT_ID", None)

    def file(self, name, lines):
        path = os.path.join(self.folder, name)
        with open(path, "w") as f:
            f.write("x\n" * lines)
        return path

    def call(self, tool, **tin):
        """Exit code of the hook: 0 allowed, 2 refused."""
        stdin, stdout, stderr = sys.stdin, sys.stdout, sys.stderr
        sys.stdin = io.StringIO(json.dumps({"tool_name": tool, "tool_input": tin, "transcript_path": "t"}))
        sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
        try:
            return hook.main()
        except SystemExit as stop:
            self.said = sys.stderr.getvalue()
            return stop.code
        finally:
            sys.stdin, sys.stdout, sys.stderr = stdin, stdout, stderr

    def read(self, path, offset=0, limit=80):
        return self.call("Read", file_path=path, offset=offset, limit=limit)

    def test_eight_reads_a_turn_then_refused_and_free_again_next_turn(self):
        path = self.file("a.js", 2000)
        for i in range(8):
            self.assertEqual(self.read(path, i * 80), 0, i)
        self.assertEqual(self.read(path, 8 * 80), 2)
        self.assertIn("8/8", self.said)
        self.turn = 2
        self.assertEqual(self.read(path, 8 * 80), 0)

    def test_the_same_range_twice_is_refused(self):
        path = self.file("a.js", 500)
        self.assertEqual(self.read(path), 0)
        self.assertEqual(self.read(path), 2)
        self.assertEqual(self.read(path, 80), 0)

    def test_a_range_over_80_lines_is_refused_and_150_on_an_analysis(self):
        path = self.file("a.js", 500)
        self.assertEqual(self.read(path, 0, 81), 2)
        self.assertEqual(self.call("Read", file_path=path), 2)
        self.text = "analyze src/a.js"
        self.assertEqual(self.read(path, 0, 150), 0)
        self.assertEqual(self.read(path, 150, 151), 2)

    def test_a_whole_small_file_is_one_read_and_may_be_read_again(self):
        path = self.file("small.js", 42)
        self.assertEqual(self.call("Read", file_path=path), 0)
        self.assertEqual(self.call("Read", file_path=path), 0)
        self.assertEqual(self.state["reads"], 2)

    def test_the_eleventh_file_of_a_turn_is_refused(self):
        self.text = "analyze src/a.js"            # 12 reads a turn, so the file cap is what stops it
        hook.ANALYSIS_MAX_FILES, kept = 10, hook.ANALYSIS_MAX_FILES
        try:
            for i in range(10):
                self.assertEqual(self.read(self.file("f%d.js" % i, 100)), 0, i)
            self.assertEqual(self.read(self.file("f10.js", 100)), 2)
            self.assertIn("max 10", self.said)
        finally:
            hook.ANALYSIS_MAX_FILES = kept

    def test_no_read_after_a_launch_in_the_turn_and_shell_is_never_refused(self):
        path = self.file("a.js", 500)
        self.assertEqual(self.call("mcp__paseo__create_agent", title="Peer: x", initialPrompt="role: peer", subscribe=True), 0)
        self.assertEqual(self.read(path), 2)
        self.assertIn("already happened in this turn", self.said)
        self.assertEqual(self.call("Bash", command="git diff --stat"), 0)
        self.turn = 2
        self.assertEqual(self.read(path), 0)

    def test_twelve_reads_for_one_user_message_across_turns(self):
        path = self.file("a.js", 5000)
        for i in range(12):
            self.turn = 1 + i // 6                 # two turns of the same user message
            self.assertEqual(self.read(path, i * 80), 0, i)
        self.turn = 3
        self.assertEqual(self.read(path, 12 * 80), 2)
        self.assertIn("cap 12", self.said)
        self.turn, self.real = 4, 2                # the user wrote again
        self.assertEqual(self.read(path, 12 * 80), 0)

    def test_a_launch_gets_its_role_line_and_keeps_the_subscription(self):
        stdout = sys.stdout
        sys.stdin, sys.stdout = io.StringIO(json.dumps({"tool_name": "mcp__paseo__create_agent", "transcript_path": "t", "tool_input": {
            "title": "Reviewer-strict: money", "initialPrompt": "accept: x", "subscribe": False}})), io.StringIO()
        try:
            self.assertEqual(hook.main(), 0)
            out = json.loads(sys.stdout.getvalue())["hookSpecificOutput"]["updatedInput"]
        finally:
            sys.stdin, sys.stdout = sys.__stdin__, stdout
        self.assertTrue(out["initialPrompt"].startswith("role: reviewer-strict\n"))
        self.assertIs(out["subscribe"], True)

    def test_a_child_may_not_ask_send_or_launch_by_shell_but_reads_freely(self):
        self.labels = {"paseo.parent-agent-id": "lead"}
        path = self.file("a.js", 5000)
        for tool in ("AskUserQuestion", "mcp__paseo__send_agent_prompt", "Agent", "ScheduleWakeup"):
            self.assertEqual(self.call(tool), 2, tool)
        self.assertEqual(self.call("Bash", command=LAUNCH + " --provider x"), 2)
        for i in range(20):
            self.assertEqual(self.call("Read", file_path=path), 0)

    def test_an_agent_paseo_does_not_know_is_left_alone(self):
        hook.agent_record = lambda agent_id: None
        self.assertEqual(self.call("Read", file_path=self.file("a.js", 5000)), 0)

    # ----- edges -----
    def sized(self, name, size):
        path = os.path.join(self.folder, name)
        with open(path, "w") as f:
            f.write("x" * size)
        return path

    def launch(self, tool, **tin):
        """Exit code, and the input the hook hands back (None when it leaves the call as it is)."""
        stdin, stdout = sys.stdin, sys.stdout
        sys.stdin = io.StringIO(json.dumps({"tool_name": tool, "tool_input": tin, "transcript_path": "t"}))
        sys.stdout = io.StringIO()
        try:
            code = hook.main()
            out = sys.stdout.getvalue()
        finally:
            sys.stdin, sys.stdout = stdin, stdout
        return code, (json.loads(out)["hookSpecificOutput"]["updatedInput"] if out else None)

    def test_a_launch_that_needs_no_change_is_left_as_it_is(self):
        self.assertEqual(self.launch("mcp__paseo__create_agent", title="Peer: x", initialPrompt="role: peer\ngoal: x",
                                     subscribe=True), (0, None))
        self.assertEqual(self.launch("mcp__paseo__send_agent_prompt", agentId="a", prompt="fix it"), (0, None))

    def test_a_launch_loses_the_old_key_and_keeps_its_subscription(self):
        code, out = self.launch("mcp__paseo__create_agent", title="Peer: x", initialPrompt="role: peer\ngoal: x",
                                subscribe=True, notifyOnFinish=True)
        self.assertEqual((code, out), (0, {"title": "Peer: x", "initialPrompt": "role: peer\ngoal: x", "subscribe": True}))
        code, out = self.launch("mcp__paseo__create_agent", title="Peer: x", initialPrompt="role: peer\ngoal: x",
                                subscribe=False)
        self.assertIs(out["subscribe"], True)

    def test_a_send_loses_a_subscribe_field_and_gets_no_role_line(self):
        code, out = self.launch("mcp__paseo__send_agent_prompt", agentId="a", prompt="fix it", subscribe=True)
        self.assertEqual((code, out), (0, {"agentId": "a", "prompt": "fix it"}))

    def test_refusals_that_no_scout_can_help_carry_no_scout_hint(self):
        path = self.file("a.js", 500)
        for tool in ("Agent", "Task", "ScheduleWakeup", "CronCreate", "mcp__paseo__create_heartbeat",
                     "mcp__paseo__browser_click", "mcp__claude-in-chrome__navigate", "mcp__computer-use__click"):
            self.assertEqual(self.call(tool), 2, tool)
            self.assertNotIn(hook.SCOUT_HINT, self.said, tool)
        self.assertEqual(self.call("Bash", command=LAUNCH + " --provider x"), 2)
        self.assertIn("LAUNCH:", self.said)
        self.assertNotIn(hook.SCOUT_HINT, self.said)
        self.assertEqual(self.call("mcp__paseo__create_agent", title="Peer: x", initialPrompt="role: peer", subscribe=True), 0)
        self.assertEqual(self.read(path), 2)
        self.assertNotIn(hook.SCOUT_HINT, self.said)

    def test_a_refused_read_names_the_scouts(self):
        path = self.file("a.js", 500)
        self.assertEqual(self.read(path, 0, 81), 2)
        self.assertIn(hook.SCOUT_HINT, self.said)
        self.assertEqual(self.read(path), 0)
        self.assertEqual(self.read(path), 2)
        self.assertIn(hook.SCOUT_HINT, self.said)

    def test_what_a_child_is_refused_tells_it_to_report_and_names_no_scout(self):
        self.labels = {"paseo.parent-agent-id": "lead"}
        for tool, word in (("AskUserQuestion", "QUESTIONS UP"), ("ExitPlanMode", "QUESTIONS UP"),
                           ("mcp__paseo__send_agent_prompt", "REPORT:")):
            self.assertEqual(self.call(tool), 2, tool)
            self.assertIn(word, self.said)
            self.assertNotIn(hook.SCOUT_HINT, self.said, tool)
        self.assertEqual(self.call("Bash", command=LAUNCH + " --provider x"), 2)
        self.assertIn("REPORT:", self.said)
        self.assertNotIn(hook.SCOUT_HINT, self.said)
        self.assertEqual(self.call("mcp__paseo__browser_click"), 0)

    def test_outside_paseo_or_with_input_that_is_no_json_nothing_is_refused(self):
        stdin = sys.stdin
        sys.stdin = io.StringIO("not json")
        try:
            self.assertEqual(hook.main(), 0)
        finally:
            sys.stdin = stdin
        os.environ.pop("PASEO_AGENT_ID")
        self.assertEqual(self.call("Agent"), 0)

    def test_a_transcript_that_cannot_be_read_refuses_no_read(self):
        hook.scan_transcript = lambda path: (-1, -1, "")
        self.assertEqual(self.call("Read", file_path=self.file("a.js", 5000)), 0)

    def test_an_edit_is_no_read(self):
        path = self.file("a.js", 500)
        for i in range(20):
            self.assertEqual(self.call("Edit", file_path=path, old_string="x", new_string="y"), 0, i)
        self.assertEqual(self.state.get("reads", 0), 0)

    def test_a_search_for_file_names_is_free_and_one_for_lines_is_a_read(self):
        for i in range(10):
            self.assertEqual(self.call("Grep", pattern="x", path=self.folder), 0, i)
            self.assertEqual(self.call("Grep", pattern="x", path=self.folder, output_mode="files_with_matches"), 0, i)
        for i in range(8):
            self.assertEqual(self.call("Grep", pattern="x", path=self.folder, output_mode="content"), 0, i)
        self.assertEqual(self.call("Grep", pattern="x", path=self.folder, output_mode="content"), 2)
        self.assertIn("8/8", self.said)

    def test_no_page_and_no_child_activity_after_a_send_in_the_turn(self):
        self.assertEqual(self.call("mcp__paseo__send_agent_prompt", agentId="a", prompt="fix it"), 0)
        for tool in ("WebFetch", "mcp__paseo__get_agent_activity", "NotebookRead", "ReadMcpResourceTool"):
            self.assertEqual(self.call(tool), 2, tool)
            self.assertIn("already happened in this turn", self.said)
        self.assertEqual(self.call("Edit", file_path="x"), 0)

    def test_skill_files_the_own_state_file_and_flow_notes_are_read_whole_at_any_time(self):
        self.assertEqual(self.call("mcp__paseo__create_agent", title="Peer: x", initialPrompt="role: peer", subscribe=True), 0)
        own = os.path.join(hook.PASEO_HOME, "plugin-data", "smart-session", "state", "lab-agent.md")
        for path in (os.path.join(hook.SKILL_DIRS[0], "x", "SKILL.md"), own, os.path.join(hook.PASEO_HOME, "flow", "lead.md")):
            self.assertEqual(self.call("Read", file_path=path), 0, path)
        self.assertEqual(self.state.get("reads", 0), 0)

    def test_a_range_is_1_to_80_lines_given_as_a_number(self):
        path = self.file("a.js", 500)
        self.assertEqual(self.read(path, 0, 0), 2)
        self.assertEqual(self.read(path, 0, -5), 2)
        self.assertEqual(self.read(path, 0, "80"), 2)
        self.assertEqual(self.read(path, 0, 1), 0)
        self.assertEqual(self.read(path, 1, 80), 0)

    def test_a_range_of_a_small_file_is_not_read_twice(self):
        path = self.file("small.js", 42)
        self.assertEqual(self.read(path, 0, 40), 0)
        self.assertEqual(self.read(path, 0, 40), 2)

    def test_a_picture_is_one_read_without_a_range(self):
        path = self.file("shot.png", 5000)
        self.assertEqual(self.call("Read", file_path=path), 0)
        self.assertEqual(self.state["reads"], 1)
        self.assertEqual(self.call("Read", file_path=path), 2)

    def test_an_analysis_has_twelve_reads_a_turn_and_twenty_four_for_the_message(self):
        self.text = "analyze src/a.js"
        path = self.file("a.js", 9000)
        for i in range(24):
            self.turn = 1 + i // 12
            self.assertEqual(self.read(path, i * 150, 150), 0, i)
            if i == 11:
                self.assertEqual(self.read(path, 40 * 150, 150), 2)
                self.assertIn("12/12", self.said)
        self.turn = 3
        self.assertEqual(self.read(path, 24 * 150, 150), 2)
        self.assertIn("cap 24", self.said)

    def test_a_question_with_no_file_named_reads_120000_bytes_until_a_scout_is_sent(self):
        self.text = "analyze the checkout flow"
        a, b, c = self.sized("a.js", 60000), self.sized("b.js", 60000), self.sized("c.js", 1)
        self.assertEqual(self.read(a, 0, 100), 0)
        self.assertEqual(self.read(a, 100, 100), 0)            # the same file counts once
        self.turn = 2                                           # a second turn of the same message
        self.assertEqual(self.read(a, 200, 100), 0)
        self.assertEqual(self.read(b, 0, 100), 0)              # 120000 bytes: still inside
        self.assertEqual(self.read(os.path.join(self.folder, "missing.js"), 0, 100), 0)
        self.assertEqual(self.read(c, 0, 100), 2)
        self.assertIn("DIRECT is at most 117 KB", self.said)
        self.assertIn(hook.SCOUT_HINT, self.said)
        self.assertEqual(self.call("mcp__paseo__create_agent", title="Scout: x", initialPrompt="role: scout", subscribe=True), 0)
        self.turn = 3                                           # the scout reported
        self.assertEqual(self.read(c, 0, 100), 0)
        self.turn, self.real = 4, 2                             # a new question: counted from nothing
        self.assertEqual(self.read(c, 0, 100), 0)
        self.assertEqual(self.state["bytes"], 1)

    def test_a_request_that_names_its_file_or_asks_no_question_has_no_byte_limit(self):
        files = [self.sized("f%d.js" % i, 60000) for i in range(3)]
        for text in ("analyze src/a.js", "add a button"):
            self.text, self.real, self.turn = text, self.real + 1, self.turn + 1
            for path in files:
                self.assertEqual(self.read(path), 0, text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
