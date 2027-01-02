#!/usr/bin/env python3
"""Cases for flow/bin/packet-lint.py. LINT=<file> tests a copy of the tool.

  python3 -m unittest tests.test_packet_lint
"""
import os
import subprocess
import sys
import tempfile
import unittest

TOOL = os.environ.get("LINT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "flow", "bin", "packet-lint.py")
GOOD = """role: peer
accept: the suite passes. `node --test`
out:
1. the total is rounded half up | 0.125 gives 0.13 | -0.125 gives -0.13
2. an empty cart shows "No items" | cart []
files:
src/total.js | the rounding
test/total.test.js | its cases
review: full
"""


class Lint(unittest.TestCase):
    def run_tool(self, text=None, path=None, stdin=False):
        with tempfile.TemporaryDirectory() as tmp:
            if path is None:
                path = os.path.join(tmp, "packet.txt")
                with open(path, "wb") as f:
                    f.write(text if isinstance(text, bytes) else text.encode())
            if stdin:
                return subprocess.run([sys.executable, TOOL, "-"], input=text, capture_output=True, text=True)
            return subprocess.run([sys.executable, TOOL, path], capture_output=True, text=True)

    def test_a_good_packet_passes_without_a_word(self):
        done = self.run_tool(GOOD)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_the_packet_can_come_on_standard_input_and_with_windows_line_ends(self):
        self.assertEqual(self.run_tool(GOOD, stdin=True).returncode, 0)
        self.assertEqual(self.run_tool(GOOD.replace("\n", "\r\n")).returncode, 0)

    def test_an_absolute_word_without_a_case_is_an_error(self):
        done = self.run_tool(GOOD.replace('2. an empty cart shows "No items" | cart []', "2. the total is never negative"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("`never` without a case", done.stdout)
        self.assertIn("Nothing was launched", done.stdout)

    def test_a_rule_without_a_case_is_a_warning_only(self):
        done = self.run_tool(GOOD.replace(" | cart []", ""))
        self.assertEqual(done.returncode, 0)
        self.assertIn("out 2 | no case", done.stdout)

    def test_a_builder_needs_accept_out_files_and_a_review_level(self):
        done = self.run_tool("role: peer\ngoal: something\n")
        self.assertEqual(done.returncode, 1)
        for code in ("no accept", "no out", "a builder without files", "no review level"):
            self.assertIn(code, done.stdout)

    def test_more_than_twelve_rules_or_ten_files_is_an_error(self):
        rules = "".join(f"{i}. rule {i} | input {i}\n" for i in range(1, 14))
        files = "".join(f"src/f{i}.js | part {i}\n" for i in range(11))
        done = self.run_tool(f"role: peer\naccept: it passes. `node --test`\nout:\n{rules}files:\n{files}review: full\n")
        self.assertEqual(done.returncode, 1)
        self.assertIn("13 rules", done.stdout)
        self.assertIn("11 files", done.stdout)

    def test_a_ui_ticket_needs_run(self):
        done = self.run_tool(GOOD.replace("review: full", "review: full ui"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("a ui ticket without run", done.stdout)
        self.assertEqual(self.run_tool(GOOD.replace("review: full", "run: `npm start`, http://localhost:3000\nreview: full ui")).returncode, 0)

    def test_a_skip_line_lets_everything_through(self):
        self.assertEqual(self.run_tool("role: peer\nlint: skip a one-line fix\n").returncode, 0)

    def test_roles_that_are_not_linted_pass(self):
        self.assertEqual(self.run_tool("role: scout\ngoal: where is the rounding\n").returncode, 0)

    def test_an_empty_packet_is_named_and_not_passed(self):
        for text in ("", " \n\n"):
            done = self.run_tool(text)
            self.assertEqual(done.returncode, 2)
            self.assertIn("empty", done.stderr)

    def test_a_file_that_cannot_be_read_is_named_without_a_traceback(self):
        for done in (self.run_tool(path="/nonexistent/packet.txt"), self.run_tool(b"\xff\xfe\x93 not text")):
            self.assertEqual(done.returncode, 2)
            self.assertIn("cannot be read", done.stderr)
            self.assertNotIn("Traceback", done.stderr)


HEAD = "role: peer\naccept: it passes. `node --test`\nout:\n"
TAIL = "files:\nsrc/total.js | the rounding\nreview: full\n"
NEVER = "the total is never negative"


class Edges(unittest.TestCase):
    """The limits at their edge, the reviewer rules, a fix round, the corpus count and the usage."""
    run_tool = Lint.run_tool

    def clean(self, text):
        done = self.run_tool(text)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_twelve_rules_ten_files_and_four_cases_are_within_the_limits(self):
        rules = "1. rule 1 | a | b | c | d\n" + "".join(f"{i}. rule {i} | input {i}\n" for i in range(2, 13))
        files = "".join(f"src/f{i}.js | part {i}\n" for i in range(10))
        self.clean(f"{HEAD}{rules}files:\n{files}review: full\n")

    def test_five_cases_on_a_rule_is_a_warning(self):
        done = self.run_tool(f"{HEAD}1. rule 1 | a | b | c | d | e\n{TAIL}")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "- out 1 | 5 cases | at most 4; more is a second rule"))

    def test_a_rule_list_counts_each_rule_it_names(self):
        nine = "".join(f"{i}. rule {i} | input {i}\n" for i in range(1, 10))
        self.clean(f"{HEAD}{nine}10. rules 3, 6 and 13 of docs/RULES.md\n{TAIL}")
        done = self.run_tool(f"{HEAD}{nine}10. rule 10 | input\n11. rules 3, 6 and 13 of docs/RULES.md\n{TAIL}")
        self.assertEqual(done.returncode, 1)
        self.assertIn("out | 13 rules | at most 12", done.stdout)

    def test_a_rule_after_one_that_is_passed_over_is_still_judged(self):
        for first, also in (("the total stays right", "a line of out has no number: `the total stays right`"),
                            ("1. all rules of docs/RULES.md", "out 1 | one line pulls in a list of rules"),
                            ("1. rules 3 and 6 of docs/RULES.md", "")):
            done = self.run_tool(f"{HEAD}{first}\n2. {NEVER}\n{TAIL}")
            self.assertEqual(done.returncode, 1, first)
            self.assertIn("out 2 | `never` without a case", done.stdout, first)
            self.assertIn(also, done.stdout, first)

    def test_a_reviewer_reads_rules_kept_in_a_file_and_its_other_rules_are_judged(self):
        packet = "role: reviewer\naccept: it passes. `node --test`\nout:\n1. the rules of the ticket, in docs/tickets/t1.md\n%schanged: src/total.js, commit abc1234\n"
        self.clean(packet % "")
        done = self.run_tool(packet % f"2. {NEVER}\n")
        self.assertEqual(done.returncode, 1)
        self.assertIn("out 2 | `never` without a case", done.stdout)
        done = self.run_tool(packet.replace("role: reviewer", "role: peer") % "" + TAIL)
        self.assertIn("out 1 | no case", done.stdout)

    def test_a_case_on_the_next_line_belongs_to_the_rule_above_it(self):
        self.clean(f"{HEAD}1. rule 1 | input\n2. {NEVER}\n   | -1 gives 0\n{TAIL}")

    def test_a_soft_word_without_a_case_is_a_warning_that_names_it(self):
        done = self.run_tool(f"{HEAD}1. the header is unchanged\n{TAIL}")
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "- out 1 | `unchanged` without a case | name what is compared and with what"))

    def test_a_fix_round_takes_its_rules_from_blockers_only_when_it_has_no_out(self):
        fix = "role: peer\naccept: it passes. `node --test`\nblockers:\n1. src/total.js:10 | rule 2 | -1 gives NaN | clamp\n" + TAIL
        self.clean(fix)
        self.assertIn("out 1 | `never` without a case", self.run_tool(fix.replace("src/total.js:10 | rule 2 | -1 gives NaN | clamp", NEVER)).stdout)
        self.clean(f"{HEAD}1. rule 1 | input\nblockers:\n1. {NEVER}\n{TAIL}")

    def test_a_reviewer_is_asked_for_changed_and_a_screen_reviewer_for_run(self):
        review = "role: reviewer-strict\naccept: it passes. `node --test`\nout:\n1. rule 1 | input\n"
        self.clean(review + "changed: src/total.js, commit abc1234\n")
        done = self.run_tool(review)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "- changed | a reviewer without changed | the files of the diff, with its commit or range"))
        screen = "role: reviewer-ui\naccept: the dialog opens and closes by keyboard\nout:\n1. rule 1 | input\n"
        self.clean(screen + "run: `npm start`, http://localhost:3000\n")
        done = self.run_tool(screen)
        self.assertEqual(done.returncode, 1)
        self.assertIn("run | reviewer-ui without run", done.stdout)
        self.assertNotIn("changed", done.stdout)
        self.assertNotIn("accept", done.stdout.replace("PACKET LINT", ""))
        self.assertIn("accept holds no command", self.run_tool(review.replace(" `node --test`", "") + "changed: x\n").stdout)

    def test_a_call_without_a_packet_prints_the_usage(self):
        for args in ([], ["--help"], ["a", "b"]):
            done = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)
            self.assertEqual(done.returncode, 2, args)
            self.assertIn("packet-lint", done.stdout)
            self.assertNotIn("Traceback", done.stderr)

    def test_the_corpus_count_names_roles_shares_and_one_sample(self):
        import json
        rows = [{"role": "scout", "title": "T zero", "packet": "goal: where"},
                {"role": "peer", "title": "T one", "packet": GOOD},
                {"role": "peer", "title": "T two", "packet": f"accept: ok. `x`\nout:\n1. {NEVER}\n{TAIL}"}]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "corpus.jsonl")
            with open(path, "w") as f:
                f.write("".join(json.dumps(r) + "\n" for r in rows))
            done = subprocess.run([sys.executable, TOOL, "--corpus", path], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines(), [
            "peer             packets    2 | with an error    1 (50%)",
            "    1 | `never` without a case | e.g. T two: out 1 | `never` without a case | add 1 to 4 cases, each an input and what must be seen, after ` | `"])


if __name__ == "__main__":
    unittest.main()
