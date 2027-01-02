#!/usr/bin/env python3
"""Tests of flow/bin/flow-report.py's packet reading. Run: python3 -m unittest tests.test_report_rows  (REPORT=<copy> tests a copy)"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sqlite3
import tempfile
import unittest

PATH = os.environ.get("REPORT") or os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "flow", "bin", "flow-report.py")
loader = importlib.machinery.SourceFileLoader("flow_report", PATH)
spec = importlib.util.spec_from_loader("flow_report", loader)
fr = importlib.util.module_from_spec(spec)
loader.exec_module(fr)


class Blockers(unittest.TestCase):
    def test_none(self):
        for body in ["status: done\nblockers: none", "blockers:\n- none\nevidence: x", "blockers: -", "status: done"]:
            self.assertEqual(fr.blockers(body), 0, body)

    def test_one_per_line(self):
        body = "status: defect\nblockers:\n- a.js:3 | rule 2 | empty list | return []\n- b.js:9 | QUALITY | null | guard\nevidence: x"
        self.assertEqual(fr.blockers(body), 2)

    def test_first_on_the_key_line(self):
        self.assertEqual(fr.blockers("blockers: a.js:3 | rule 2 | x | y\nb.js:9 | rule 3 | x | y\nunknowns: z"), 2)

    def test_proof_lines_under_a_blocker_are_not_blockers(self):
        body = ("blockers: - `src/a.js:153 | rule 5 | answer without amount | keep the listed row`\n"
                "  - expected: Approved with a banner\n  - seen in node: approve() rejects\n"
                "  - seen in the browser: the row still says Approving\n  - There is no double credit in this case.\n"
                "unknowns: - new case | rule 5 | x | y | z")
        self.assertEqual(fr.blockers(body), 1)

    def test_prose_blockers_without_fields_still_count(self):
        self.assertEqual(fr.blockers("blockers:\n- the button is covered at 390\n- Enter sends twice\ncheck: x"), 2)

    def test_an_empty_line_between_blockers_ends_nothing(self):
        self.assertEqual(fr.blockers("blockers:\n- a | b | c | d\n\n- none\n- e | f | g | h\ncheck: x"), 2)
        self.assertEqual(fr.blockers("blockers:\n- a | b | c | d\n  - expected: x\n- e | f | g | h\ncheck: x"), 2)

    def test_a_heading_with_a_remark_ends_the_block(self):
        self.assertEqual(fr.blockers("blockers:\n- `a.css:3` | out 1 | unproven\n  - **Cause:** x\n\n"
                                     "evidence (by reading the diff; browser not run):\n- 1: ok | pass\n- 2: ok | pass"), 1)

    def test_an_unknown_heading_ends_the_block(self):
        for head in ("Passed:", "**Passed**", "Everything else checked out:"):
            self.assertEqual(fr.blockers("blockers:\n1. a | b\n2. c | d\n\n%s\n- e | f\n- g | h" % head), 2, head)

    def test_headings_of_the_block_itself(self):
        for head in ("**blockers**", "blockers (F = src/):", "blockers still open:", "blockers, worst first:"):
            self.assertEqual(fr.blockers("%s\n1. a | b\n   - proof\n2. c | d" % head), 2, head)

    def test_none_with_closed_ones_under_it(self):
        self.assertEqual(fr.blockers("blockers: none. Both earlier blockers are resolved:\n- a | b\n- c | d"), 0)
        self.assertEqual(fr.blockers("blockers: không"), 0)

    def test_sub_lists_of_another_kind_are_no_blockers(self):
        self.assertEqual(fr.blockers("blockers:\n1. too bright at:\n- a.css:1\n- b.css:2\n2. c | d"), 2)

    def test_a_list_that_starts_on_the_key_line(self):
        self.assertEqual(fr.blockers("blockers: a.js:3 | r | x | y\n- b.js:9 | r | x | y\n  - proof\n- c.js:1 | r | x | y"), 3)
        self.assertEqual(fr.blockers("blockers: two, both in CSS:\n- a.css:1 | x\n- b.css:2 | y\nevidence: z"), 2)

    def test_bold_keys(self):
        self.assertEqual(fr.blockers("**status:** defect\n**blockers:**\n- a | b | c | d\n**evidence:** e | f"), 1)


def result(tool_use_id, text, stamp="2027-01-01T10:00:00.000Z"):
    return json.dumps({"type": "user", "timestamp": stamp, "toolUseResult": {"stdout": text},
                       "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_use_id, "content": text}]}})


class Browser(unittest.TestCase):
    """ui-check runs of a child: how many, how many failed, how many failing rows give no reason."""

    def count(self, *lines, until=None):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as h:
            h.write("\n".join(lines) + "\n")
        try:
            return fr.browser(h.name, until)
        finally:
            os.unlink(h.name)

    def test_runs_and_failed_runs(self):
        seen = self.count(result("a", "x | 390 light | 2 expect #b visible | fail | hidden\n12 pass, 1 fail, 0 script, 0 not run, 31 s | /tmp/o/results.txt"),
                          result("b", "3 pass, 0 fail, 1 script, 0 not run, 9 s | /tmp/o/results.txt"),
                          result("c", "14 pass, 0 fail, 0 script, 0 not run, 20 s | /tmp/o/results.txt"))
        self.assertEqual((seen["runs"], seen["failed"], seen["seconds"]), (3, 2, 60))

    def test_a_result_is_counted_once(self):
        line = result("a", "1 pass, 1 fail, 0 script, 0 not run, 5 s | r")
        self.assertEqual(self.count(line, line)["runs"], 1)

    def test_rows_that_fail_without_a_reason(self):
        text = ("a | 390 light | 3 eval x() | fail | False\nb | 390 light | 2 now y() | fail | False: the JS says no and not why: return [ok, seen]\n"
                "c | 390 light | 2 now z() | fail | 60 of 40\nd | 390 light | 1 expect #b count=0 | fail | 0 found\n2 pass, 4 fail, 0 script, 0 not run, 5 s | r")
        self.assertEqual(self.count(result("a", text))["silent"], 2)

    def test_until_cuts(self):
        late = result("b", "1 pass, 0 fail, 0 script, 0 not run, 5 s | r", "2027-01-01T12:00:00.000Z")
        self.assertEqual(self.count(result("a", "1 pass, 0 fail, 0 script, 0 not run, 5 s | r"), late, until="2027-01-01T11:00:00Z")["runs"], 1)

    def test_lines_and_blocks_that_hold_no_result_do_not_end_the_count(self):
        run = "1 pass, 0 fail, 0 script, 0 not run, 5 s | r"
        mixed = json.dumps({"type": "user", "timestamp": "2027-01-01T10:00:00.000Z", "message": {"role": "user", "content": [
            "plain", {"type": "text", "text": "x"}, {"type": "tool_result", "tool_use_id": "m", "content": run}]}})
        seen = self.count(request("a", {"input_tokens": 1}), 'not json "tool_result"', result("late", run, "2027-01-01T12:00:00.000Z"),
                          mixed, result("z", run, "2027-01-01T11:00:00.000Z"), until="2027-01-01T11:00:00.000Z")
        self.assertEqual(seen["runs"], 2)

    def test_a_transcript_without_runs(self):
        self.assertEqual(self.count(result("a", "82 tests pass"))["runs"], 0)


def pi_line(role, stamp, content=None, **more):
    return json.dumps({"type": "message", "timestamp": stamp, "message": {"role": role, "content": content or [], **more}})


class PiSession(unittest.TestCase):
    """R27: what a pi child did, from its own session file: requests, failed requests, pictures it holds."""

    def write(self, lines):
        handle = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        handle.write("\n".join(lines) + "\n")
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def session(self):
        picture = {"type": "image", "data": "A" * 400000, "mimeType": "image/png"}
        return self.write([
            pi_line("user", "2027-01-01T10:00:00.000Z", [{"type": "text", "text": "role: reviewer-ui"}]),
            pi_line("assistant", "2027-01-01T10:00:05.000Z", [{"type": "toolCall", "name": "read", "arguments": {"path": "a.png"}}], stopReason="toolUse"),
            pi_line("toolResult", "2027-01-01T10:00:06.000Z", [{"type": "text", "text": "a.png"}, picture]),
            pi_line("assistant", "2027-01-01T10:05:00.000Z", [], stopReason="error", errorMessage="Request timed out."),
            pi_line("assistant", "2027-01-01T10:10:00.000Z", [{"type": "toolCall", "name": "read", "arguments": {"path": "b.png"}}], stopReason="toolUse"),
            pi_line("toolResult", "2027-01-01T10:10:01.000Z", [picture]),
            "not json",
        ])

    def test_requests_failed_requests_and_pictures(self):
        r = fr.pi_session(self.session())
        self.assertEqual((r["requests"], r["failed"], r["pictures"], r["bytes"]), (3, 1, 2, 800000))

    def test_until_cuts(self):
        r = fr.pi_session(self.session(), "2027-01-01T10:06:00.000Z")
        self.assertEqual((r["requests"], r["failed"], r["pictures"]), (2, 1, 1))

    def test_lines_that_are_no_message_do_not_end_the_count(self):
        late = pi_line("assistant", "2027-01-01T12:00:00.000Z", [], stopReason="stop")
        r = fr.pi_session(self.write(["not json", "[1, 2]", json.dumps({"type": "session"}), late,
                                      pi_line("assistant", "2027-01-01T10:00:05.000Z", [], stopReason="stop")]), "2027-01-01T10:00:05.000Z")
        self.assertEqual(r["requests"], 1)

    def test_a_session_without_pictures(self):
        r = fr.pi_session(self.write([pi_line("assistant", "2027-01-01T10:00:05.000Z", [{"type": "text", "text": "status: done"}], stopReason="stop")]))
        self.assertEqual((r["requests"], r["failed"], r["pictures"], r["bytes"]), (1, 0, 0, 0))

    def test_only_a_pi_agent_with_a_session_has_a_file(self):
        self.assertIsNone(fr.pi_transcript({"provider": "opencode", "persistence": {"sessionId": "x"}}))
        self.assertIsNone(fr.pi_transcript({"provider": "pi"}))
        self.assertIsNone(fr.pi_transcript({"provider": "pi", "persistence": {"sessionId": "no-such-session-0000"}}))

    def test_the_line_of_a_child(self):
        self.assertEqual(fr.pi_words({"requests": 35, "failed": 16, "pictures": 28, "bytes": 6100000}), "35 requests, 16 failed; 28 pictures, 6.1 MB")
        self.assertEqual(fr.pi_words({"requests": 12, "failed": 0, "pictures": 0, "bytes": 0}), "12 requests")
        self.assertEqual(fr.pi_words(None), "")


class Rechecks(unittest.TestCase):
    def setUp(self):
        self.t = {"code | login and today": [("defect", 7)], "code | settings": [("defect", 2)], "code | tickets": [("defect", 4)],
                  "code | product orders": [("defect", 5)], "code | tables, overlays, icons": [("defect", 0)],
                  "code | users": [("done", 0)], "screen | settings": [("defect", 1)]}

    def test_other_wording_joins_its_ticket(self):
        self.assertEqual(fr.keys_for(self.t, "code", "login, today", True), ["code | login and today"])

    def test_one_recheck_over_several_tickets(self):
        self.assertEqual(fr.keys_for(self.t, "code", "settings, tickets, orders, shared", True),
                         ["code | settings", "code | tickets", "code | product orders"])

    def test_a_first_review_never_joins(self):
        self.assertEqual(fr.keys_for(self.t, "code", "login, today", False), ["code | login, today"])

    def test_closed_tickets_and_other_kinds_are_left(self):
        self.assertEqual(fr.keys_for(self.t, "code", "users again", True), ["code | users again"])
        self.assertEqual(fr.keys_for(self.t, "screen", "settings forms", True), ["screen | settings"])

    def test_no_shared_word_is_a_new_ticket(self):
        self.assertEqual(fr.keys_for(self.t, "code", "coupons", True), ["code | coupons"])

    def test_less_than_half_of_the_words_or_no_word_at_all_is_a_new_ticket(self):
        open_ticket = {"code | alpha delta epsilon": [("defect", 1)]}
        self.assertEqual(fr.keys_for(open_ticket, "code", "alpha beta gamma", True), ["code | alpha beta gamma"])
        self.assertEqual(fr.keys_for(self.t, "code", "?", True), ["code | ?"])

    def test_the_same_title_stays(self):
        self.assertEqual(fr.keys_for(self.t, "code", "tickets", True), ["code | tickets"])


def request(mid, usage, stamp="2027-01-01T10:00:00.000Z"):
    return json.dumps({"type": "assistant", "timestamp": stamp, "message": {"id": mid, "role": "assistant", "usage": usage,
                                                                           "content": [{"type": "text", "text": "x"}]}})


class Advisor(unittest.TestCase):
    """An advisor call is billed apart from its request: the report has to add it."""

    def read(self, *lines):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as h:
            h.write("\n".join(lines) + "\n")
        try:
            return fr.read(h.name)[0]
        finally:
            os.unlink(h.name)

    def test_a_call_is_counted_once_with_its_tokens(self):
        usage = {"input_tokens": 4, "output_tokens": 900, "cache_read_input_tokens": 80000, "cache_creation_input_tokens": 1000,
                 "iterations": [{"type": "message", "input_tokens": 2, "output_tokens": 400, "cache_read_input_tokens": 40000},
                                {"type": "advisor_message", "model": "m", "input_tokens": 46000, "output_tokens": 8000},
                                {"type": "message", "input_tokens": 2, "output_tokens": 500, "cache_read_input_tokens": 40000}]}
        r = self.read(request("a", usage), request("a", usage))   # a request is written once per content block
        self.assertEqual((r["advisor_calls"], r["advisor_in"], r["advisor_out"]), (1, 46000, 8000))
        self.assertEqual((r["requests"], r["cache_read"], r["output"]), (1, 80000, 900))
        self.assertIn("1 calls, 46K tokens in", fr.advisor_line(r))

    def test_a_session_without_the_advisor(self):
        r = self.read(request("a", {"input_tokens": 4, "output_tokens": 9, "cache_read_input_tokens": 100,
                                    "iterations": [{"type": "message", "input_tokens": 4, "output_tokens": 9}]}),
                      request("b", {"input_tokens": 4, "output_tokens": 9, "cache_read_input_tokens": 100}))
        self.assertEqual((r["advisor_calls"], r["advisor_in"], r["advisor_out"], r["requests"]), (0, 0, 0, 2))


def said(text, stamp="2027-01-01T10:00:00.000Z", **more):
    return json.dumps(dict({"type": "user", "timestamp": stamp, "message": {"role": "user", "content": text}}, **more))


def notice(aid, body, title="Reviewer: x"):
    return "Agent %s (%s) finished.\n<agent-response>\n%s\n</agent-response>" % (aid, title, body)


def aid(n):
    return "%08d-2589-4eb8-86b5-b9aa08988979" % n


def written(*lines):
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as h:
        h.write("\n".join(lines) + "\n")
    return h.name


class Usage(unittest.TestCase):
    """What a session cost: every number of a report starts here."""

    def read(self, *lines, until=None):
        path = written(*lines)
        try:
            return fr.read(path, until)
        finally:
            os.unlink(path)

    def test_tokens_are_summed_and_the_largest_window_is_kept(self):
        r = self.read(request("a", {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200}),
                      request("nothing", {"input_tokens": 0, "output_tokens": 7}),          # no tokens in: no request
                      request("b", {"input_tokens": 5, "output_tokens": 50, "cache_read_input_tokens": 3000, "cache_creation_input_tokens": 0}),
                      request("c", {"input_tokens": 20}))[0]
        self.assertEqual((r["requests"], r["cache_read"], r["cache_write"], r["output"], r["max_context"]), (3, 4000, 200, 150, 3005))
        self.assertEqual((r["idle_turns"], r["idle_cache_read"], r["compactions"], r["goal"]), (0, 0, 0, False))

    def test_lines_that_are_no_record_of_the_session_are_passed_over(self):
        usage = {"input_tokens": 10, "output_tokens": 1}
        virtual = json.dumps({"type": "assistant", "isVirtual": True, "message": {"id": "v", "usage": usage, "content": []}})
        no_usage = json.dumps({"type": "assistant", "message": {"id": "z", "content": []}})
        r = self.read("not json", virtual, no_usage, request("a", usage))[0]
        self.assertEqual(r["requests"], 1)

    def test_until_keeps_what_happened_up_to_that_time(self):
        usage = {"input_tokens": 10, "output_tokens": 1}
        lines = [request("a", usage, "2027-01-01T10:00:00.000Z"), request("c", usage, "2027-01-01T12:00:00.000Z"),
                 request("b", usage, "2027-01-01T11:00:00.000Z")]
        self.assertEqual(self.read(*lines, until="2027-01-01T11:00:00.000Z")[0]["requests"], 2)
        self.assertEqual(self.read(*lines)[0]["requests"], 3)

    def test_compactions_and_the_goal_are_seen(self):
        r = self.read(said("summary", isCompactSummary=True), said("work"), said("summary", isCompactSummary=True),
                      said("<command-name>/goal</command-name>\n<command-args>x</command-args>"), said("more"))[0]
        self.assertEqual((r["compactions"], r["goal"]), (2, True))

    def test_a_reply_without_a_tool_call_after_a_stop_hook_is_an_idle_turn(self):
        def reply(mid, cache_read, tool):
            block = {"type": "tool_use", "id": "t", "name": "Bash", "input": {}} if tool else {"type": "text", "text": "x"}
            return json.dumps({"type": "assistant", "message": {"id": mid, "usage": {"input_tokens": 1, "cache_read_input_tokens": cache_read},
                                                                "content": [block]}})
        r = self.read(said("Stop hook feedback:\n- the goal is not met"), reply("a", 500, False),
                      said("Stop hook feedback:\n- the goal is not met"), reply("b", 900, True), reply("b", 900, False),
                      said("a request of the user"), reply("c", 700, False))[0]
        self.assertEqual((r["requests"], r["idle_turns"], r["idle_cache_read"]), (3, 1, 500))

    def test_notices_are_read_once_each_from_a_message_and_from_one_that_arrived_inside_a_turn(self):
        first = notice(aid(1), "status: defect\nblockers:\n- a | b | c | d\n- e | f | g | h")
        second = notice(aid(2), "**status:** done\nblockers: none")
        queued = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": [{"type": "text", "text": notice(aid(3), "no keys here")}]}}
        other = {"type": "attachment", "attachment": {"type": "hook_success", "prompt": notice(aid(4), "status: done")}}
        listed = json.dumps({"type": "user", "message": {"role": "user", "content": ["plain", {"type": "tool_result", "content": "x"},
                                                                                    {"type": "text", "text": first + "\n" + first + "\n" + second}]}})
        notices = self.read(listed, said(first), json.dumps(queued), json.dumps(other))[1]
        self.assertEqual(notices, [(aid(1), "defect", 2), (aid(2), "done", 0), (aid(3), "?", 0)])


class Agents(unittest.TestCase):
    """What an agent record says: its role, its ticket, its time."""

    def setUp(self):
        self.kept = fr.transcript
        self.addCleanup(lambda: setattr(fr, "transcript", self.kept))

    def packet(self, *lines):
        path = written(*lines)
        self.addCleanup(os.unlink, path)
        fr.transcript = lambda a: path

    def test_the_title_names_the_role(self):
        for title, role in (("Peer-strong: build", "peer-strong"), ("  scout-analyze: why", "scout-analyze"), ("Reviewer: x", "reviewer"),
                            ("Reviewer-UI: x", "reviewer-ui"), ("REVIEWER-STRICT: money", "reviewer-strict"), ("Fix 1: x", "other"), (None, "other")):
            self.assertEqual(fr.role({"title": title, "provider": "pi"}), role, title)

    def test_a_title_without_a_role_takes_it_from_the_packet(self):
        self.packet(said("role: reviewer-strict\naccept: x"))
        self.assertEqual(fr.role({"title": "Fix 2: money"}), "reviewer-strict")
        self.assertEqual(fr.role({"title": "Reviewer UI: x"}), "reviewer-strict")

    def test_reviewer_ui_written_with_a_space_is_a_screen_reviewer_when_no_packet_says_otherwise(self):
        self.assertEqual(fr.role({"title": "Reviewer UI: screen", "provider": "pi"}), "reviewer-ui")
        self.assertEqual(fr.role({"title": "reviewer ui: screen", "provider": "pi"}), "reviewer-ui")
        self.packet(said("accept: x"))
        self.assertEqual(fr.role({"title": "Reviewer UI: screen"}), "reviewer-ui")

    def test_only_a_claude_agent_with_a_session_has_a_transcript(self):
        home, kept = tempfile.mkdtemp(), fr.HOME  # the search for a session file stays inside a folder of the test
        fr.HOME = home
        self.addCleanup(lambda: (setattr(fr, "HOME", kept), shutil.rmtree(home)))
        self.assertIsNone(fr.transcript({"provider": "pi", "persistence": {"sessionId": "s"}}))
        self.assertIsNone(fr.transcript({"provider": "claude-lean"}))
        self.assertIsNone(fr.transcript({"provider": "claude-lean", "runtimeInfo": {"sessionId": "no-such-session-of-the-lab"}}))
        self.assertIsNone(fr.transcript({"provider": "claude", "runtimeInfo": None, "persistence": {"sessionId": "no-such-session-of-the-lab"}}))

    def test_the_parent_the_time_and_a_metric(self):
        self.assertEqual(fr.parent({"labels": {"paseo.parent-agent-id": "lead"}}), "lead")
        self.assertIsNone(fr.parent({"labels": None}))
        self.assertEqual(fr.minutes({"createdAt": "2027-01-01T10:00:00.000Z", "updatedAt": "2027-01-01T10:30:20.000Z"}), 30.3)
        self.assertIsNone(fr.minutes({"createdAt": "2027-01-01T10:00:00.000Z"}))
        metrics = {"sessionMetrics": [{"label": "Cost", "value": "1"}, {"label": "Tokens", "value": "12K"}]}
        self.assertEqual(fr.metric(metrics, "Tokens"), "12K")
        self.assertIsNone(fr.metric({"sessionMetrics": None}, "Tokens"))

    def test_the_ticket_is_the_title_without_role_round_and_brackets(self):
        self.assertEqual(fr.ticket({"title": "Reviewer: Login and today (fix 2)"}), "login and today")
        self.assertEqual(fr.ticket({"title": "Reviewer-strict: recheck money"}), "money")
        self.assertEqual(fr.ticket({"title": "Reviewer: fix round 2"}), "?")
        self.assertEqual(fr.ticket({}), "?")

    def test_a_recheck_is_known_by_its_title_or_by_its_packet(self):
        for title in ("Reviewer: x (fix 1)", "Reviewer: recheck x", "Reviewer: x, fix round", "Reviewer: re-review x"):
            self.assertIs(fr.recheck({"title": title, "provider": "pi"}), True, title)
        self.assertIs(fr.recheck({"title": "Reviewer: x", "provider": "pi"}), False)
        self.packet(said("a reminder with old blockers", isMeta=True), said("role: reviewer\ngoal: fix round of x"), said("later"))
        self.assertIs(fr.recheck({"title": "Reviewer: x"}), True)
        self.packet(said("a reminder with old blockers", isMeta=True), said("role: reviewer\ngoal: x"), said("judge only these blockers"))
        self.assertIs(fr.recheck({"title": "Reviewer: x"}), False)
        self.packet(request("a", {"input_tokens": 1}))
        self.assertIs(fr.recheck({"title": "Reviewer: x"}), False)


class Store(unittest.TestCase):
    """Where the records and the session files are found. HOME and PASEO point to a folder of the test."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        kept = fr.HOME, fr.PASEO
        fr.HOME, fr.PASEO = self.home, os.path.join(self.home, ".paseo")
        self.addCleanup(lambda: (setattr(fr, "HOME", kept[0]), setattr(fr, "PASEO", kept[1]), shutil.rmtree(self.home)))

    def put(self, text, *parts):
        path = os.path.join(self.home, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as h:
            h.write(text)
        return path

    def database(self, table):
        os.makedirs(fr.PASEO, exist_ok=True)
        con = sqlite3.connect(os.path.join(fr.PASEO, "paseo.db"))
        con.execute("CREATE TABLE %s (record_json TEXT)" % table)
        con.executemany("INSERT INTO %s VALUES (?)" % table, [(json.dumps({"id": "d1"}),), (json.dumps({"id": "d2"}),)])
        con.commit()
        con.close()

    def test_agents_come_from_the_database(self):
        self.database("agents")
        self.put(json.dumps({"id": "f1"}), ".paseo", "agents", "x", "b.json")
        self.assertEqual(sorted(fr.agents()), ["d1", "d2"])

    def test_without_the_table_or_the_database_agents_come_from_their_files(self):
        self.put("not json", ".paseo", "agents", "x", "a.json")
        self.put(json.dumps({"no": "id"}), ".paseo", "agents", "x", "a2.json")
        self.put(json.dumps({"id": "f1"}), ".paseo", "agents", "x", "b.json")
        self.put(json.dumps({"id": "f2"}), ".paseo", "agents", "y", "c.json")
        self.assertEqual(sorted(fr.agents()), ["f1", "f2"])
        self.database("something_else")
        self.assertEqual(sorted(fr.agents()), ["f1", "f2"])

    def test_the_session_file_of_a_claude_agent(self):
        path = self.put("", ".claude", "projects", "p", "s1.jsonl")
        self.assertEqual(fr.transcript({"provider": "claude-lean", "runtimeInfo": {"sessionId": "s1"}, "persistence": {"sessionId": "old"}}), path)
        self.assertEqual(fr.transcript({"provider": "claude", "runtimeInfo": {}, "persistence": {"sessionId": "s1"}}), path)
        self.assertIsNone(fr.transcript({"provider": "pi", "persistence": {"sessionId": "s1"}}))

    def test_the_session_file_of_a_pi_agent(self):
        path = self.put("", ".pi", "agent", "sessions", "x", "2027-01-01_s2.jsonl")
        self.assertEqual(fr.pi_transcript({"provider": "pi", "persistence": {"sessionId": "s2"}, "runtimeInfo": {"sessionId": "new"}}), path)
        self.assertEqual(fr.pi_transcript({"provider": "pi", "persistence": None, "runtimeInfo": {"sessionId": "s2"}}), path)
        self.assertIsNone(fr.pi_transcript({"provider": "claude", "persistence": {"sessionId": "s2"}}))


class Chain(unittest.TestCase):
    """report(): a Lead, its children and the verdicts its transcript holds."""

    def setUp(self):
        kept = fr.transcript, fr.pi_transcript
        self.addCleanup(lambda: (setattr(fr, "transcript", kept[0]), setattr(fr, "pi_transcript", kept[1])))
        usage = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 90}
        self.files = {
            "lead": written(said("build the login"), request("l1", usage),
                            said(notice(aid(1), "status: done", "Peer-strong: login")),
                            said(notice(aid(2), "status: defect\nblockers:\n- a | b | c | d\n- e | f | g | h", "Reviewer: login")),
                            said(notice(aid(2), "status: done\nblockers: none", "Reviewer: login")),
                            said(notice(aid(3), "status: defect\nblockers: the button is covered", "Reviewer-ui: login")),
                            said(notice(aid(4), "status: done", "Reviewer: login (fix 1)")),
                            said(notice(aid(9), "status: defect\nblockers: x", "Reviewer: of another lead"))),
            aid(1): written(said("role: peer-strong"), request("p1", usage), request("p2", usage),
                            result("t1", "heavy: no room after 600 s, nothing ran")),
            aid(2): written(said("role: reviewer"), request("r1", usage), result("t2", "82 tests pass")),
            aid(4): written(said("role: reviewer"), request("r2", usage)),
        }
        for path in self.files.values():
            self.addCleanup(os.unlink, path)
        fr.transcript = lambda a: self.files.get(a["id"])
        fr.pi_transcript = lambda a: None

        def agent(n, title, created="2027-01-01T10:00:00.000Z", parent="lead", **more):
            return dict({"id": aid(n), "title": title, "provider": "claude", "createdAt": created, "updatedAt": "2027-01-01T10:10:00.000Z",
                         "labels": {"paseo.parent-agent-id": parent}}, **more)
        self.lead = {"id": "lead", "title": "lab", "createdAt": "2027-01-01T09:00:00.000Z"}
        kids = [agent(1, "Peer-strong: login"), agent(2, "Reviewer: login"),
                agent(3, "Reviewer-ui: login", provider="pi", lastStatus="closed", sessionMetrics=[{"label": "Tokens", "value": "9K"}]),
                agent(4, "Reviewer: login (fix 1)", created="2027-01-01T11:00:00.000Z"),
                agent(5, "Scout: map", created="2027-01-01T12:00:00.000Z", updatedAt="2027-01-01T12:10:00.000Z", provider="pi"),
                agent(9, "Reviewer: of another lead", parent="another")]
        self.agents = {a["id"]: a for a in kids}

    def test_children_verdicts_and_tickets(self):
        rep = fr.report(self.lead, self.agents, None)
        self.assertEqual((rep["id"], rep["lead"]["requests"], rep["no_room"]), ("lead", 1, 1))
        kids = rep["claude_children"]
        self.assertEqual(sorted(kids), ["peer-strong", "reviewer"])
        self.assertEqual((kids["peer-strong"]["agents"], kids["peer-strong"]["requests"], kids["peer-strong"]["cache_read"]), (1, 2, 180))
        self.assertEqual((kids["reviewer"]["agents"], kids["reviewer"]["requests"], kids["reviewer"]["max_context"]), (2, 2, 100))
        self.assertEqual(rep["other_children"], [
            {"role": "reviewer-ui", "title": "Reviewer-ui: login", "tokens": "9K", "minutes": 10.0, "status": "closed", "pi": None},
            {"role": "scout", "title": "Scout: map", "tokens": None, "minutes": 10.0, "status": None, "pi": None}])
        self.assertEqual(rep["defects"], {aid(2): 1, aid(3): 1, aid(4): 0})
        self.assertEqual(rep["first_verdict"], {aid(2): ("reviewer", "defect", "Reviewer: login", False),
                                                aid(3): ("reviewer-ui", "defect", "Reviewer-ui: login", False),
                                                aid(4): ("reviewer", "done", "Reviewer: login (fix 1)", True)})
        self.assertEqual(rep["tickets"], {"code | login": [("defect", 2), ("done", 0), ("done", 0)], "screen | login": [("defect", 1)]})

    def test_until_leaves_out_children_made_later(self):
        rep = fr.report(self.lead, self.agents, "2027-01-01T11:00:00.000Z")
        self.assertEqual(rep["claude_children"]["reviewer"]["agents"], 2)          # made at that very time: still in
        self.assertEqual([c["role"] for c in rep["other_children"]], ["reviewer-ui"])

    def test_a_lead_without_a_transcript_has_no_report(self):
        self.assertIsNone(fr.report({"id": "nobody", "createdAt": "2027-01-01T09:00:00.000Z"}, self.agents, None))


if __name__ == "__main__":
    unittest.main()
