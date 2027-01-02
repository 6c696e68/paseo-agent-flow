#!/usr/bin/env python3
"""Cases for the first guess of flow/bin/heavy, on a throw-away HEAVY_DIR. HEAVY=<file> tests a copy of the tool.

  python3 -m unittest tests.test_heavy
"""
import fcntl
import glob
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

TOOL = os.environ.get("HEAVY") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "flow", "bin", "heavy")
PY = os.path.basename(sys.executable)  # heavy drops the folders of a path from the name
HUGE = 10 ** 7  # MB: never fits, so a command that is taken for it leaves with 75

loader = importlib.machinery.SourceFileLoader("heavy_tool", TOOL)   # the rules are asked directly too; nothing runs at import
heavy = importlib.util.module_from_spec(importlib.util.spec_from_loader("heavy_tool", loader))
loader.exec_module(heavy)


class Guess(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = os.path.realpath(self.tmp.name)
        self.home = os.path.join(base, "heavy")
        self.proj = os.path.join(base, "proj")
        os.makedirs(self.home)
        os.makedirs(self.proj)
        with open(os.path.join(self.proj, "tool.py"), "w") as f:
            f.write("import sys\nsys.exit(0)\n")
        self.history = {f"other: big {i}": {"mb": [HUGE], "s": [1]} for i in range(12)}

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, *args, history=None):
        with open(os.path.join(self.home, "needs.json"), "w") as f:
            json.dump(self.history if history is None else history, f)
        env = {k: v for k, v in os.environ.items() if not k.startswith("HEAVY")}
        env.update(HEAVY_DIR=self.home, HEAVY_WAIT="1")
        return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=env, cwd=self.proj, timeout=60)

    def test_an_unseen_command_with_nothing_like_it_is_taken_for_a_large_one(self):
        done = self.run_tool(sys.executable, "tool.py", "one")
        self.assertEqual(done.returncode, 75, done.stderr)
        self.assertIn("nothing ran", done.stderr)

    def test_an_unseen_command_is_taken_for_its_relative_with_other_arguments(self):
        self.history[f"proj: {PY} tool.py zero"] = {"mb": [40], "s": [1]}
        done = self.run_tool(sys.executable, "tool.py", "one", "--flag")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_largest_relative_counts(self):
        self.history[f"proj: {PY} tool.py zero"] = {"mb": [40], "s": [1]}
        self.history[f"proj: {PY} tool.py wide"] = {"mb": [30, HUGE], "s": [1, 1]}
        self.assertEqual(self.run_tool(sys.executable, "tool.py", "one").returncode, 75)

    def test_a_relative_of_another_project_does_not_count(self):
        self.history[f"elsewhere: {PY} tool.py zero"] = {"mb": [40], "s": [1]}
        self.assertEqual(self.run_tool(sys.executable, "tool.py", "one").returncode, 75)

    def test_another_script_of_the_same_interpreter_does_not_count(self):
        self.history[f"proj: {PY} other.py zero"] = {"mb": [40], "s": [1]}
        self.history[f"proj: {PY} tool.pyx"] = {"mb": [40], "s": [1]}
        self.assertEqual(self.run_tool(sys.executable, "tool.py", "one").returncode, 75)

    def test_a_line_of_several_commands_has_no_relative(self):
        self.history[f"proj: {PY} tool.py zero"] = {"mb": [40], "s": [1]}
        done = self.run_tool(f"{sys.executable} tool.py one && {sys.executable} tool.py two")
        self.assertEqual(done.returncode, 75, done.stderr)
        self.history[f"proj: {PY} tool.py a; sleep 0"] = {"mb": [40], "s": [1]}
        del self.history[f"proj: {PY} tool.py zero"]
        self.assertEqual(self.run_tool(sys.executable, "tool.py", "one").returncode, 75)

    def test_an_option_as_second_word_has_no_relative(self):
        self.history[f"proj: {PY} -c zero"] = {"mb": [40], "s": [1]}
        self.assertEqual(self.run_tool(sys.executable, "-c", "pass").returncode, 75)

    def test_a_remembered_command_keeps_its_own_peak(self):
        self.history[f"proj: {PY} tool.py zero"] = {"mb": [40], "s": [1]}
        self.history[f"proj: {PY} tool.py one"] = {"mb": [HUGE], "s": [1]}
        self.assertEqual(self.run_tool(sys.executable, "tool.py", "one").returncode, 75)
        self.assertEqual(self.run_tool(sys.executable, "tool.py", "zero").returncode, 0)

    def test_with_hardly_any_history_a_relative_still_counts(self):
        done = self.run_tool(sys.executable, "tool.py", "one", history={f"proj: {PY} tool.py zero": {"mb": [40], "s": [1]}})
        self.assertEqual(done.returncode, 0, done.stderr)


class Rules(unittest.TestCase):
    """The rules of the gate, asked directly: the name of a command, what it is taken to need, and whether it may start."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, value in (("TURNS", os.path.join(self.tmp.name, "turns.json")), ("WAIT", 240), ("critical", lambda: False),
                            ("memory", lambda: (16000, 10000)), ("output", lambda *command: "")):
            patch = mock.patch.object(heavy, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("HEAVY_NAME", None)

    def test_the_name_drops_folders_and_long_numbers(self):
        here = os.path.basename(os.getcwd())
        self.assertEqual(heavy.name_of(["python3", "/a/b/tool.py", "--port", "51234", "--retries", "123"]),
                         here + ": python3 tool.py --port N --retries 123")
        self.assertEqual(len(heavy.name_of(["x" * 500])), len(here) + 2 + 200)

    def test_the_name_starts_with_the_project_of_the_repository(self):
        heavy.output = lambda *command: "/x/myproj/.git\n"
        self.assertEqual(heavy.name_of(["npm", "test"]), "myproj: npm test")
        os.environ["HEAVY_NAME"] = "suite"
        self.assertEqual(heavy.name_of(["npm", "test"]), "myproj: suite")

    def test_a_given_name_outside_a_repository_stands_alone(self):
        os.environ["HEAVY_NAME"] = "suite"
        self.assertEqual(heavy.name_of(["npm", "test"]), "suite")

    def test_a_given_name_remembers_the_largest_run_of_any_project(self):
        history = {"a: suite": {"mb": [10, 30], "s": [1, 2]}, "b: suite": {"mb": [20], "s": [5]}, "suite": {"mb": [5], "s": [9]},
                   "c: other": {"mb": [900], "s": [90]}, "d: presuite": {"mb": [800], "s": [80]}}
        self.assertIsNone(heavy.remembered(history, "z: suite"))
        os.environ["HEAVY_NAME"] = "suite"
        self.assertEqual(heavy.remembered(history, "z: suite"), {"mb": [30], "s": [9]})
        self.assertEqual(heavy.remembered(history, "b: suite"), {"mb": [20], "s": [5]})
        self.assertIsNone(heavy.remembered({"c: other": {"mb": [900], "s": [90]}}, "z: suite"))

    def test_a_relative_starts_with_the_same_two_words_in_the_same_project(self):
        history = {"proj: python3 tool.py zero": {"mb": [40, 50], "s": [1, 1]}, "proj: python3 tool.pyx a": {"mb": [700], "s": [1]},
                   "other: python3 tool.py zero": {"mb": [800], "s": [1]}, "proj: python3 tool.py a | tee log": {"mb": [900], "s": [1]},
                   "proj: python3 -m pytest": {"mb": [300], "s": [1]}}
        self.assertEqual(heavy.related(history, "proj: python3 tool.py one"), 60)
        self.assertEqual(heavy.related(history, "proj: python3 tool.py"), 60)
        self.assertEqual(heavy.related({"proj: python3 tool.py": {"mb": [100], "s": [1]}}, "proj: python3 tool.py one"), 120)
        for name in ("proj: python3", "proj: python3 -m tool", "proj: python3 tool.py one > log", "python3 tool.py one", "none: python3 tool.py one"):
            self.assertIsNone(heavy.related(history, name), name)

    def test_the_guess_is_the_ninth_tenth_of_what_is_remembered_and_needs_ten_commands(self):
        def history(count):
            return {"c%d" % i: {"mb": [1, 100 * i], "s": [1, 1]} for i in range(1, count + 1)}
        self.assertIsNone(heavy.guess(history(9)))
        self.assertEqual(heavy.guess(history(10)), 1200)
        self.assertEqual(heavy.guess(history(11)), 1200)
        self.assertEqual(heavy.guess(history(20)), 2280)

    def test_a_command_starts_when_its_need_fits_in_what_is_free_less_the_reserve(self):
        self.assertIsNone(heavy.room(7600, [], 0))                      # 10000 free - 15% of 16000
        self.assertEqual(heavy.room(7601, [], 0), "needs 7601 MB, 7600 MB can be given")
        heavy.memory = lambda: (16000, 1000)
        self.assertEqual(heavy.room(500, [], 0), "needs 500 MB, 0 MB can be given")

    def test_what_running_commands_will_still_take_is_not_given_twice(self):
        jobs = [{"need": 3000, "used": 1000}, {"need": 1000, "used": 3000}]
        self.assertIsNone(heavy.room(5600, jobs, 0))
        self.assertEqual(heavy.room(5601, jobs, 0), "needs 5601 MB, 5600 MB can be given")

    def test_a_command_never_measured_runs_alone_or_as_the_largest_seen(self):
        self.assertIsNone(heavy.room(None, [], 9000))
        jobs = [{"need": 3000, "used": 1000}]
        self.assertIsNone(heavy.room(None, jobs, 1000))                 # taken for half of what is free: 5000 of 5600
        self.assertEqual(heavy.room(None, jobs, 5000), "needs 6000 MB, 5600 MB can be given")
        self.assertEqual(heavy.room(None, [{"need": 3000, "used": 0}], 1000), "needs 5000 MB, 4600 MB can be given")
        self.assertEqual(heavy.room(100, [{"need": None, "used": 0}], 0), "a command is being measured for the first time")

    def test_nothing_starts_under_critical_pressure(self):
        heavy.critical = lambda: True
        self.assertEqual(heavy.room(1, [], 0), "the system reports critical memory pressure")
        self.assertEqual(heavy.room(None, [], 0), "the system reports critical memory pressure")

    def test_what_a_command_holds_is_written_anew_each_time(self):
        file = os.open(os.path.join(self.tmp.name, "job.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, file)
        heavy.write(file, {"name": "a long name of a command", "need": 12345, "used": 678})
        heavy.write(file, {"need": 1})
        self.assertEqual(os.pread(file, 100, 0), b'{"need": 1}')

    def test_a_place_in_the_queue_is_kept_for_twice_the_wait(self):
        self.assertEqual(heavy.turn("k", 1000), 1000)
        self.assertEqual(heavy.turn("other", 1200), 1200)
        self.assertEqual(heavy.turn("k", 1479), 1000)                   # seen 479 s ago: kept
        self.assertEqual(sorted(heavy.load(heavy.TURNS)), ["k", "other"])
        self.assertEqual(heavy.turn("k", 1959), 1959)                   # seen 480 s ago: a new place
        self.assertEqual(heavy.load(heavy.TURNS), {"k": {"since": 1959, "seen": 1959}})


class Queue(unittest.TestCase):
    """enter(): who may start. Other commands are lock files that this test holds itself."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = self.tmp.name
        self.said = io.StringIO()
        for target, name, value in ((heavy, "HOME", home), (heavy, "HISTORY", os.path.join(home, "needs.json")),
                                    (heavy, "TURNS", os.path.join(home, "turns.json")), (heavy, "WAIT", 0),
                                    (heavy, "critical", lambda: False), (heavy, "memory", lambda: (16000, 10000)),
                                    (sys, "stderr", self.said)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        heavy.save(heavy.HISTORY, {"small": {"mb": [1000], "s": [1]}, "large": {"mb": [10000], "s": [1]}})

    def other(self, kind, number, **row):
        file = os.open(os.path.join(heavy.HOME, "%s-%d.lock" % (kind, number)), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(file, fcntl.LOCK_EX)
        heavy.write(file, dict({"name": "other %d" % number, "used": 0, "pid": number}, **row))
        self.addCleanup(os.close, file)

    def locks(self, kind):
        return sorted(os.path.basename(path) for path in glob.glob(os.path.join(heavy.HOME, kind + "-*.lock")))

    def started(self, name):
        file, job, past = heavy.enter(name, ["x"])
        self.addCleanup(os.close, file)
        return job, past

    def refused(self, name):
        with self.assertRaises(SystemExit) as stop:
            heavy.enter(name, ["x"])
        self.assertEqual(stop.exception.code, 75)
        return self.said.getvalue()

    def test_a_known_command_that_fits_starts_and_leaves_the_queue(self):
        job, past = self.started("small")
        self.assertEqual((job["name"], job["need"], job["guessed"], job["used"]), ("small", 1200, False, 0))
        self.assertEqual(past, {"mb": [1000], "s": [1]})
        self.assertEqual((self.locks("wait"), self.locks("job")), ([], ["job-%d.lock" % os.getpid()]))
        self.assertEqual(heavy.load(heavy.TURNS), {})
        self.assertEqual(self.said.getvalue(), "")

    def test_a_command_never_seen_starts_alone_as_a_guess(self):
        job, past = self.started("new")
        self.assertEqual((job["need"], job["guessed"], past), (None, True, None))

    def test_a_command_never_seen_with_a_relative_is_taken_for_it(self):
        heavy.save(heavy.HISTORY, {"proj: python3 tool.py zero": {"mb": [40, 50], "s": [1, 1]}})
        job, past = self.started("proj: python3 tool.py one")
        self.assertEqual((job["need"], job["guessed"], past), (60, True, None))

    def test_a_command_that_waits_says_so_once(self):
        heavy.WAIT = 1
        text = self.refused("large")
        self.assertEqual(text.count("heavy: waiting: needs 12000 MB, 7600 MB can be given; running: nothing"), 1)
        self.assertEqual(text.count("heavy: "), 2)
        self.assertIn("no room after 1 s, nothing ran", text)

    def test_a_command_that_does_not_fit_leaves_with_75_and_keeps_its_place(self):
        text = self.refused("large")
        self.assertIn("no room after 0 s, nothing ran: needs 12000 MB, 7600 MB can be given; running: nothing", text)
        self.assertEqual((self.locks("wait"), self.locks("job")), ([], []))
        places = list(heavy.load(heavy.TURNS).values())
        self.assertEqual(len(places), 1)
        self.assertEqual(sorted(places[0]), ["seen", "since"])

    def test_whoever_came_first_goes_first_while_something_runs(self):
        self.other("job", 7, need=100, used=100)
        self.other("wait", 8, need=100, since=1)
        self.assertIn("1 came first; running: other 7", self.refused("small"))

    def test_whoever_came_first_and_fits_goes_first_when_nothing_runs(self):
        self.other("wait", 8, need=100, since=1)
        self.assertIn("1 came first; running: nothing", self.refused("small"))

    def test_one_that_came_first_and_cannot_fit_while_nothing_runs_is_passed(self):
        self.other("wait", 8, need=10 ** 7, since=1)
        self.assertEqual(self.started("small")[0]["need"], 1200)

    def test_one_that_came_later_is_not_waited_for(self):
        self.other("wait", 8, need=100, since=time.time() + 1000)
        self.assertEqual(self.started("small")[0]["need"], 1200)

    def test_a_lock_that_nobody_holds_is_a_command_that_is_gone(self):
        for name in ("wait-5.lock", "job-6.lock"):
            with open(os.path.join(heavy.HOME, name), "w") as f:
                f.write('{"name": "gone", "need": null, "used": 0, "since": 1, "pid": 5}')
        self.assertEqual(self.started("small")[0]["need"], 1200)
        self.assertEqual((self.locks("wait"), self.locks("job")), ([], ["job-%d.lock" % os.getpid()]))

    def test_a_running_command_whose_lock_cannot_be_read_counts_as_being_measured(self):
        file = os.open(os.path.join(heavy.HOME, "job-9.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(file, fcntl.LOCK_EX)
        self.addCleanup(os.close, file)
        self.assertIn("a command is being measured for the first time; running: ?", self.refused("small"))


if __name__ == "__main__":
    unittest.main()
