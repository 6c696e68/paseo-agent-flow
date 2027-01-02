#!/usr/bin/env python3
"""Cases for flow/bin/safe-backup on a throw-away root. BACKUP=<file> tests a copy of the tool.

  python3 -m unittest tests.test_safe_backup
"""
import datetime
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import unittest

TOOL = os.environ.get("BACKUP") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "flow", "bin", "safe-backup")


def content(path):
    with open(path, "rb") as f:
        return f.read()


PLAIN = """#!/bin/sh
case "$1" in --reflink=always) shift ;; esac
exec /bin/cp "$@"
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir="/tmp")  # short, for the socket's path
        self.base = os.path.realpath(self.tmp.name)
        self.root = os.path.join(self.base, "root")
        self.src = os.path.join(self.base, "src")
        os.makedirs(self.root)
        os.makedirs(os.path.join(self.src, "data", "sub"))
        self.write("data/orders.db", "rows-of-orders")
        self.write("data/sub/x.txt", "x")
        self.write(".env", "KEY=value-that-must-not-be-printed")
        self.tool = TOOL

    def tearDown(self):
        for folder, _, _ in os.walk(self.base):
            os.chmod(folder, stat.S_IRWXU)
        self.tmp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.src, rel)
        with open(path, "w") as f:
            f.write(text)
        return path

    def run_tool(self, *args, env=None, root=None):
        e = dict(os.environ, SAFE_BACKUP_ROOT=root or self.root)
        e.pop("SAFE_BACKUP_KEEP_DAYS", None)
        e.update(env or {})
        return subprocess.run([sys.executable, self.tool, *args], capture_output=True, text=True, env=e, cwd=self.src)

    def patched(self, old, new):
        """Run from now on a copy of the tool with one line changed."""
        with open(self.tool) as f:
            text = f.read()
        self.assertEqual(text.count(old), 1, old)
        self.tool = os.path.join(self.base, "safe-backup")
        with open(self.tool, "w") as f:
            f.write(text.replace(old, new))

    def other_system(self):
        self.patched('MACOS = sys.platform == "darwin"', "MACOS = False")

    def fake_cp(self, script):
        """This script as `cp` first in PATH, and as the cp of macOS that the tool calls by path."""
        folder = os.path.join(self.base, "bin")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "cp")
        with open(path, "w") as f:
            f.write(script)
        os.chmod(path, 0o755)
        self.patched('MAC_CP = "/bin/cp"', "MAC_CP = %r" % path)
        return {"PATH": folder + os.pathsep + os.environ["PATH"]}

    def sharing(self):
        """For the dedupe cases: a temp folder on Linux may have no reflinks, so a plain copy stands in there."""
        return {} if sys.platform == "darwin" else self.fake_cp(PLAIN)

    def folder(self, done):
        return done.stdout.strip().splitlines()[-1]

    def dated(self, days_back, name=""):
        day = datetime.date.today() - datetime.timedelta(days=days_back)
        path = os.path.join(self.root, day.strftime("%Y%m%d") + "-120000" + name)
        os.makedirs(os.path.join(path, "keep"))
        return path


class Backup(Case):
    def test_a_file_and_a_folder_are_copied_under_their_full_path(self):
        os.chmod(os.path.join(self.src, ".env"), 0o600)
        done = self.run_tool(".env", "data")
        self.assertEqual(done.returncode, 0, done.stderr)
        folder = self.folder(done)
        self.assertTrue(folder.startswith(self.root + os.sep))
        copy = folder + os.path.join(self.src, ".env")
        with open(copy) as f:
            self.assertEqual(f.read(), "KEY=value-that-must-not-be-printed")
        self.assertEqual(stat.S_IMODE(os.stat(copy).st_mode), 0o600)
        self.assertEqual(int(os.stat(copy).st_mtime), int(os.stat(os.path.join(self.src, ".env")).st_mtime))
        self.assertTrue(os.path.isfile(folder + os.path.join(self.src, "data", "sub", "x.txt")))
        self.assertEqual(len([l for l in done.stdout.splitlines() if l.startswith("ok | ")]), 2)
        self.assertIn("| 2 files | 15 bytes", done.stdout)

    def test_the_content_of_a_file_is_never_printed(self):
        done = self.run_tool(".env")
        self.assertNotIn("value-that-must-not-be-printed", done.stdout + done.stderr)

    def test_a_missing_path_stops_before_anything_is_written(self):
        done = self.run_tool(".env", "nothing-here")
        self.assertEqual(done.returncode, 1)
        self.assertIn("does not exist", done.stderr)
        self.assertEqual(os.listdir(self.root), [])

    def test_no_path_is_an_error_and_help_is_not(self):
        self.assertEqual(self.run_tool().returncode, 1)
        self.assertEqual(self.run_tool("--help").returncode, 0)

    def test_a_missing_root_stops(self):
        done = self.run_tool(".env", root=os.path.join(self.base, "no-root"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("does not exist", done.stderr)

    def test_two_backups_in_one_second_never_share_a_folder(self):
        folders = {self.folder(self.run_tool(".env")) for _ in range(3)}
        self.assertEqual(len(folders), 3)

    def test_a_tag_is_cut_to_safe_letters(self):
        done = self.run_tool("--tag", "r1/../x y", ".env")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.basename(self.folder(done)).endswith("-r1x" + "y"), self.folder(done))
        self.assertEqual(os.path.dirname(self.folder(done)), self.root)

    def test_a_path_inside_the_root_is_refused(self):
        old = self.dated(1)
        done = self.run_tool(old)
        self.assertEqual(done.returncode, 1)
        self.assertIn("inside the backup root", done.stderr)

    def test_a_path_that_reaches_the_root_through_a_link_is_refused(self):
        old = self.dated(1)
        os.symlink(self.root, os.path.join(self.src, "backups"))
        done = self.run_tool(os.path.join(self.src, "backups", os.path.basename(old)))
        self.assertEqual(done.returncode, 1)
        self.assertIn("inside the backup root", done.stderr)

    def test_a_folder_that_holds_the_root_is_refused(self):
        done = self.run_tool(self.base)
        self.assertEqual(done.returncode, 1)
        self.assertIn("holds the backup root", done.stderr)
        self.assertEqual(os.listdir(self.root), [])

    def test_a_link_inside_a_folder_asked_for_by_itself_gets_its_content(self):
        real = os.path.join(self.base, "real.db")
        with open(real, "w") as f:
            f.write("REAL-ROWS")
        os.symlink(real, os.path.join(self.src, "data", "latest"))
        done = self.run_tool("data", "data/latest")
        self.assertEqual(done.returncode, 0, done.stderr)
        copy = self.folder(done) + os.path.join(self.src, "data", "latest")
        self.assertFalse(os.path.islink(copy))
        with open(copy) as f:
            self.assertEqual(f.read(), "REAL-ROWS")

    def test_a_file_given_before_its_folder_does_not_hide_the_folder(self):
        done = self.run_tool("data/orders.db", "data")
        self.assertEqual(done.returncode, 0, done.stderr)
        folder = self.folder(done)
        self.assertTrue(os.path.isfile(folder + os.path.join(self.src, "data", "sub", "x.txt")), "the folder was skipped")
        self.assertEqual(len([l for l in done.stdout.splitlines() if l.startswith("ok | ")]), 2)

    def test_a_path_given_twice_gets_its_ok_line_twice(self):
        done = self.run_tool("data", "data", "data/orders.db")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len([l for l in done.stdout.splitlines() if l.startswith("ok | ")]), 3)

    def test_a_link_to_a_file_is_backed_up_with_what_it_points_to(self):
        real = os.path.join(self.base, "real.env")
        with open(real, "w") as f:
            f.write("REAL=1")
        os.remove(os.path.join(self.src, ".env"))
        os.symlink(real, os.path.join(self.src, ".env"))
        done = self.run_tool(".env")
        self.assertEqual(done.returncode, 0, done.stderr)
        copy = self.folder(done) + os.path.join(self.src, ".env")
        self.assertFalse(os.path.islink(copy), "only the link was kept")
        with open(copy) as f:
            self.assertEqual(f.read(), "REAL=1")

    def test_a_link_to_a_folder_is_backed_up_with_what_it_points_to(self):
        os.symlink(os.path.join(self.src, "data"), os.path.join(self.src, "current"))
        done = self.run_tool("current")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.isfile(self.folder(done) + os.path.join(self.src, "current", "sub", "x.txt")))
        self.assertIn("| 2 files | 15 bytes", done.stdout)

    def test_a_link_inside_a_folder_stays_a_link(self):
        os.symlink("orders.db", os.path.join(self.src, "data", "latest"))
        done = self.run_tool("data")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.islink(self.folder(done) + os.path.join(self.src, "data", "latest")))

    def test_a_dangling_link_stops(self):
        os.symlink(os.path.join(self.base, "gone"), os.path.join(self.src, "dead"))
        done = self.run_tool("dead")
        self.assertEqual(done.returncode, 1)
        self.assertIn("points to nothing", done.stderr)

    def test_a_socket_in_a_folder_does_not_fail_the_backup(self):
        s = socket.socket(socket.AF_UNIX)
        s.bind(os.path.join(self.src, "data", "live.sock"))
        try:
            done = self.run_tool("data")
        finally:
            s.close()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("| 2 files | 15 bytes", done.stdout)
        self.assertIn("| 1 socket left out\n", done.stdout)
        self.assertTrue(os.path.isfile(self.folder(done) + os.path.join(self.src, "data", "orders.db")))

    def test_a_file_that_cannot_be_read_stops(self):
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        os.chmod(os.path.join(self.src, "data", "orders.db"), 0)
        done = self.run_tool("data")
        os.chmod(os.path.join(self.src, "data", "orders.db"), 0o600)
        self.assertEqual(done.returncode, 1)
        self.assertNotIn("ok | ", done.stdout)


class Prune(Case):
    def test_only_dated_folders_past_the_days_are_removed(self):
        old, edge, fresh = self.dated(8), self.dated(7), self.dated(0, "-x")
        other = os.path.join(self.root, "notes")
        os.makedirs(other)
        dated_file = os.path.join(self.root, "20200101-000000")
        open(dated_file, "w").close()
        link = os.path.join(self.root, "20200102-000000")
        os.symlink(other, link)
        bad = os.path.join(self.root, "20201340-000000")
        os.makedirs(bad)
        done = self.run_tool("--prune")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(old))
        for kept in (edge, fresh, other, dated_file, bad):
            self.assertTrue(os.path.exists(kept), kept)
        self.assertTrue(os.path.islink(link))
        self.assertIn("removed 1 backups", done.stdout)

    def test_a_backup_prunes_too_and_keeps_its_own_folder(self):
        old = self.dated(30)
        done = self.run_tool(".env")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.isdir(self.folder(done)))

    def test_the_days_can_be_changed_and_a_bad_value_removes_nothing_early(self):
        three = self.dated(3)
        self.run_tool("--prune", env={"SAFE_BACKUP_KEEP_DAYS": "x"})
        self.assertTrue(os.path.exists(three))
        done = self.run_tool("--prune", env={"SAFE_BACKUP_KEEP_DAYS": "0"})
        self.assertTrue(os.path.exists(three))
        self.assertEqual(done.returncode, 1)
        self.assertIn("SAFE_BACKUP_KEEP_DAYS below 1: nothing removed", done.stderr)
        self.assertNotIn("removed", done.stdout)
        self.run_tool("--prune", env={"SAFE_BACKUP_KEEP_DAYS": "2"})
        self.assertFalse(os.path.exists(three))

    def test_a_read_only_old_backup_is_removed(self):
        old = self.dated(9)
        with open(os.path.join(old, "keep", "f"), "w") as f:
            f.write("1")
        os.chmod(os.path.join(old, "keep"), 0o500)
        os.chmod(old, 0o500)
        done = self.run_tool("--prune")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(old))


class Dedupe(Case):
    def test_equal_files_keep_bytes_mode_and_time_and_others_are_left(self):
        a, b, c = self.dated(2), self.dated(1), self.dated(0)
        body = os.urandom(70 * 1024)
        paths = [os.path.join(x, "keep", "big.bin") for x in (a, b)]
        for i, p in enumerate(paths):
            with open(p, "wb") as f:
                f.write(body)
            os.chmod(p, 0o640 if i else 0o600)
            os.utime(p, (1700000000 + i, 1700000000 + i))
        other = os.path.join(c, "keep", "big.bin")
        with open(other, "wb") as f:
            f.write(os.urandom(70 * 1024))
        before = content(other)
        done = self.run_tool("--dedupe", env=self.sharing())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 files now share space", done.stdout)
        for i, p in enumerate(paths):
            self.assertEqual(content(p), body)
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o640 if i else 0o600)
            self.assertEqual(int(os.stat(p).st_mtime), 1700000000 + i)
        self.assertEqual(content(other), before)
        self.assertEqual([n for n in os.listdir(os.path.dirname(paths[1])) if "tmp" in n], [])


FAKE_CP = """#!/bin/sh
# stand-in for cp: $FAKE_CP names the fault, anything else is the real cp
for last; do :; done
case "$FAKE_CP" in
  drop) /bin/cp "$@" && rm "$last/sub/x.txt" ;;
  short) /bin/cp "$@" && printf x > "$last/orders.db" ;;
  clone-short) printf short > "$last" ;;
  clone-fail) echo "cp: clone refused" >&2; exit 1 ;;
  *) exec /bin/cp "$@" ;;
esac
"""


class Faults(Case):
    """What the tool says when a step under it goes wrong, and the edges of its numbers."""

    def with_cp(self, fault):
        return dict(self.fake_cp(FAKE_CP), FAKE_CP=fault)

    def test_a_copy_that_lost_a_file_stops_with_both_counts(self):
        done = self.run_tool("data", env=self.with_cp("drop"))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("has 2 files, 15 bytes; the copy has 1 files, 14 bytes", done.stderr)
        self.assertNotIn("ok | ", done.stdout)

    def test_a_copy_that_is_short_stops_with_both_sizes(self):
        done = self.run_tool("data", env=self.with_cp("short"))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("has 2 files, 15 bytes; the copy has 2 files, 2 bytes", done.stderr)
        self.assertNotIn("ok | ", done.stdout)

    def test_the_ok_line_of_a_single_file_counts_one_file_and_its_bytes(self):
        done = self.run_tool(".env")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ok | %s | 1 files | %d bytes" % (os.path.join(self.src, ".env"), len("KEY=value-that-must-not-be-printed")), done.stdout.splitlines())

    def test_a_failed_copy_says_so_in_one_line(self):
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        os.chmod(os.path.join(self.src, "data", "orders.db"), 0)
        done = self.run_tool("data")
        os.chmod(os.path.join(self.src, "data", "orders.db"), 0o600)
        self.assertEqual(done.returncode, 1)
        self.assertIn("safe-backup: copy of %s failed: " % os.path.join(self.src, "data"), done.stderr)
        self.assertIn("orders.db", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertNotRegex(done.stderr, r"(?<![\w.])b'")  # no bytes literal; GNU cp quotes `orders.db'`

    def test_a_tag_is_cut_at_40_letters(self):
        done = self.run_tool("--tag", "a" * 39 + "bc", ".env")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.basename(self.folder(done)).endswith("-" + "a" * 39 + "b"), self.folder(done))

    def test_one_day_is_the_least_and_the_line_names_the_days(self):
        two, one = self.dated(2), self.dated(1)
        done = self.run_tool("--prune", env={"SAFE_BACKUP_KEEP_DAYS": "1"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(two))
        self.assertTrue(os.path.exists(one))
        self.assertIn("removed 1 backups older than 1 days", done.stdout)

    def test_an_old_backup_that_cannot_be_removed_fails_the_prune_but_not_a_backup(self):
        stuck, gone = self.dated(9), self.dated(8)
        held = os.path.join(stuck, "keep", "f")
        open(held, "w").close()
        chflags = shutil.which("chflags")
        if chflags:
            subprocess.run([chflags, "uchg", held], check=True)
        else:  # the owner can always remove elsewhere: make the removal of this one folder fail
            self.patched('if __name__ == "__main__":', "real_rmtree = shutil.rmtree\n\n\ndef held_rmtree(path, **kw):\n"
                         "    if path == %r:\n        raise PermissionError('held')\n    real_rmtree(path, **kw)\n\n\n"
                         "shutil.rmtree = held_rmtree\nif __name__ == \"__main__\":" % stuck)
        try:
            done = self.run_tool("--prune")
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn("safe-backup: not removed: " + stuck, done.stderr)
            self.assertTrue(os.path.exists(held))
            self.assertFalse(os.path.exists(gone))
            self.assertIn("removed 1 backups", done.stdout)
            done = self.run_tool(".env")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("not removed: " + stuck, done.stderr)
            self.assertTrue(os.path.isfile(self.folder(done) + os.path.join(self.src, ".env")))
        finally:
            if chflags:
                subprocess.run([chflags, "nouchg", held])

    def pair(self, size):
        """Two equal files of this size in two backups, and before them one of the same size that differs and a lone larger one."""
        first, a, b = self.dated(3), self.dated(2), self.dated(1)
        with open(os.path.join(first, "keep", "same-size.bin"), "wb") as f:
            f.write(os.urandom(size))
        with open(os.path.join(first, "keep", "lone.bin"), "wb") as f:
            f.write(os.urandom(100 * 1024))
        body = os.urandom(size)
        paths = [os.path.join(x, "keep", "big.bin") for x in (a, b)]
        for p in paths:
            with open(p, "wb") as f:
                f.write(body)
        return body, paths

    def test_files_of_64_kb_share_space_and_smaller_ones_are_left(self):
        body, paths = self.pair(64 * 1024)
        env = self.sharing()
        done = self.run_tool("--dedupe", env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 files now share space, 0.0 GB of equal content; 0 skipped", done.stdout)
        for folder in list(os.listdir(self.root)):
            shutil.rmtree(os.path.join(self.root, folder))
        body, paths = self.pair(64 * 1024 - 1)
        done = self.run_tool("--dedupe", env=env)
        self.assertIn("0 files now share space", done.stdout)

    def test_two_equal_files_alone_share_space(self):
        body = os.urandom(80 * 1024)
        for folder in (self.dated(2), self.dated(1)):
            with open(os.path.join(folder, "keep", "big.bin"), "wb") as f:
                f.write(body)
        done = self.run_tool("--dedupe", env=self.sharing())
        self.assertIn("1 files now share space, 0.0 GB of equal content; 0 skipped", done.stdout)

    def test_a_backup_file_that_cannot_be_read_is_counted_as_skipped(self):
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        body, paths = self.pair(70 * 1024)
        locked = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(paths[0]))), sorted(os.listdir(self.root))[0], "keep", "same-size.bin")
        os.chmod(locked, 0)
        done = self.run_tool("--dedupe", env=self.sharing())
        os.chmod(locked, 0o600)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 files now share space, 0.0 GB of equal content; 1 skipped", done.stdout)

    def test_a_clone_of_the_wrong_size_is_thrown_away(self):
        body, paths = self.pair(70 * 1024)
        done = self.run_tool("--dedupe", env=self.with_cp("clone-short"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("0 files now share space, 0.0 GB of equal content; 1 skipped", done.stdout)
        for p in paths:
            self.assertEqual(content(p), body)
        self.assertEqual([n for n in os.listdir(os.path.dirname(paths[1])) if "tmp" in n], [])

    def test_a_clone_that_fails_leaves_the_file_as_it_was(self):
        body, paths = self.pair(70 * 1024)
        done = self.run_tool("--dedupe", env=self.with_cp("clone-fail"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("0 files now share space, 0.0 GB of equal content; 1 skipped", done.stdout)
        for p in paths:
            self.assertEqual(content(p), body)
        self.assertEqual([n for n in os.listdir(os.path.dirname(paths[1])) if "tmp" in n], [])


# a stand-in for cp that notes each call; {body} is what it does with it
CALLS = """#!/bin/sh
echo "$@" >> "$0.calls"
for last; do :; done
{body}
"""


class Systems(Case):
    """Which cp is called, and what the tool does with its answer."""

    def calls(self):
        with open(os.path.join(self.base, "bin", "cp.calls")) as f:
            return f.read().splitlines()

    def flags(self):
        return [[w for w in line.split() if w.startswith("-")] for line in self.calls()]

    @unittest.skipUnless(sys.platform == "darwin", "needs the macOS clone (/bin/cp -c)")
    def test_macos_calls_its_own_cp_whatever_is_first_in_path(self):
        folder = os.path.join(self.base, "bin")
        os.makedirs(folder)
        with open(os.path.join(folder, "cp"), "w") as f:
            f.write("#!/bin/sh\nexit 64\n")
        os.chmod(os.path.join(folder, "cp"), 0o755)
        done = self.run_tool("data", env={"PATH": folder + os.pathsep + os.environ["PATH"]})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(content(self.folder(done) + os.path.join(self.src, "data", "orders.db")), b"rows-of-orders")
        self.assertIn("| 2 files | 15 bytes", done.stdout)

    def test_gnu_cp_keeps_count_bytes_mode_time_and_links(self):
        gnu = shutil.which("gcp") or (None if sys.platform == "darwin" else shutil.which("cp"))
        if not gnu:
            self.skipTest("needs gcp")
        folder = os.path.join(self.base, "bin")
        os.makedirs(folder)
        os.symlink(gnu, os.path.join(folder, "cp"))
        self.other_system()
        secret = os.path.join(self.src, "data", "orders.db")
        os.chmod(secret, 0o600)
        os.utime(secret, (1500000000, 1500000000))
        os.symlink("orders.db", os.path.join(self.src, "data", "latest"))
        os.symlink(os.path.join(self.src, "data"), os.path.join(self.src, "current"))
        done = self.run_tool("data", "current", env={"PATH": folder + os.pathsep + os.environ["PATH"]})
        self.assertEqual(done.returncode, 0, done.stderr)
        for name in ("data", "current"):
            copy = self.folder(done) + os.path.join(self.src, name)
            self.assertFalse(os.path.islink(copy), name)
            self.assertTrue(os.path.islink(os.path.join(copy, "latest")), name)
            st = os.stat(os.path.join(copy, "orders.db"))
            self.assertEqual((stat.S_IMODE(st.st_mode), int(st.st_mtime)), (0o600, 1500000000))
            self.assertIn("ok | %s | 3 files | %d bytes" % (os.path.join(self.src, name), 15 + len("orders.db")), done.stdout)

    def other(self, body):
        self.other_system()
        return self.run_tool("data", env=self.fake_cp(CALLS.format(body=body)))

    def test_a_cp_without_reflink_is_called_again_without_it(self):
        done = self.other('case "$1" in --reflink*) exit 1 ;; esac\nexec /bin/cp "$@"')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ok | ", done.stdout)
        self.assertEqual(self.flags(), [["--reflink=auto", "-RpH"], ["-RpH"]])

    def test_a_cp_that_fails_both_calls_stops(self):
        done = self.other("exit 1")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("copy of %s failed" % os.path.join(self.src, "data"), done.stderr)
        self.assertNotIn("ok | ", done.stdout)
        self.assertEqual(len(self.calls()), 2)

    def test_half_a_copy_is_not_tried_again(self):
        done = self.other('mkdir "$last"\nexit 1')
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("copy of %s failed" % os.path.join(self.src, "data"), done.stderr)
        self.assertNotIn("ok | ", done.stdout)
        self.assertEqual(len(self.calls()), 1)

    def test_a_cp_that_says_ok_and_copies_nothing_stops_on_every_system(self):
        for other in (False, True):
            with self.subTest(other_system=other):
                self.tool = TOOL
                if other:
                    self.other_system()
                done = self.run_tool("data", env=self.fake_cp(CALLS.format(body='mkdir "$last"')))
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn("has 2 files, 15 bytes; the copy has 0 files, 0 bytes", done.stderr)
                self.assertNotIn("ok | ", done.stdout)

    def equal_files(self):
        body = os.urandom(70 * 1024)
        paths = [os.path.join(self.dated(days), "keep", "big.bin") for days in (2, 1)]
        for i, path in enumerate(paths):
            with open(path, "wb") as f:
                f.write(body)
            os.chmod(path, (0o644, 0o600)[i])
            os.utime(path, (1600000000 + i, 1600000000 + i))
        return body, paths

    def unchanged(self, body, paths):
        for i, path in enumerate(paths):
            self.assertEqual(content(path), body)
            st = os.stat(path)
            self.assertEqual((stat.S_IMODE(st.st_mode), int(st.st_mtime)), ((0o644, 0o600)[i], 1600000000 + i))
            self.assertEqual(os.listdir(os.path.dirname(path)), ["big.bin"])

    def test_dedupe_elsewhere_skips_a_file_it_cannot_share(self):
        body, paths = self.equal_files()
        self.other_system()
        done = self.run_tool("--dedupe", env=self.fake_cp(CALLS.format(body="exit 1")))
        self.assertIn("0 files now share space, 0.0 GB of equal content; 1 skipped", done.stdout)
        self.assertEqual(self.flags(), [["--reflink=always"]])
        self.unchanged(body, paths)

    def test_dedupe_elsewhere_keeps_the_mode_and_time_of_each_file(self):
        body, paths = self.equal_files()
        self.other_system()
        done = self.run_tool("--dedupe", env=self.fake_cp(CALLS.format(body='shift\nexec /bin/cp "$@"')))
        self.assertIn("1 files now share space", done.stdout)
        self.assertEqual(self.flags(), [["--reflink=always"]])
        self.unchanged(body, paths)

    def test_prune_and_dedupe_touch_only_names_of_a_backup(self):
        names = ["20200105-photos", "20200105-000000", "20200105-000000-tag", "2020-01-05", "20200105"]
        body = os.urandom(70 * 1024)
        for name in names:
            os.makedirs(os.path.join(self.root, name))
            with open(os.path.join(self.root, name, "big.bin"), "wb") as f:
                f.write(body)
        done = self.run_tool("--dedupe", env=self.sharing())
        self.assertIn("1 files now share space", done.stdout)  # the two of the backups
        done = self.run_tool("--prune")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(os.listdir(self.root)), ["2020-01-05", "20200105", "20200105-photos"])


if __name__ == "__main__":
    unittest.main()
