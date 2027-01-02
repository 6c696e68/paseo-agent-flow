"""Where flow/bin/safe-backup writes: the installed root, its marker, and $SAFE_BACKUP_ROOT."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "flow" / "bin" / "safe-backup"


class RootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        (self.base / "x").write_text("data", encoding="utf-8")
        self.root = self.base / "disk" / "backups"

    def installed(self):
        tool = self.base / "safe-backup"
        tool.write_text(TOOL.read_text(encoding="utf-8").replace("{{BACKUP_DIR}}", str(self.root)), encoding="utf-8")
        return tool

    def run_tool(self, tool, *args, root=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("SAFE_BACKUP_")}
        if root:
            env["SAFE_BACKUP_ROOT"] = str(root)
        return subprocess.run([sys.executable, str(tool), *(args or ("x",))],
                              capture_output=True, text=True, env=env, cwd=self.base, timeout=30)

    def tree(self):
        return sorted(str(p.relative_to(self.base)) for p in self.base.rglob("*"))

    def refused(self, tool, message, *args, root=None):
        before = self.tree()
        done = self.run_tool(tool, *args, root=root)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(message, done.stderr)
        self.assertEqual(self.tree(), before)

    def test_the_tool_of_the_repo_is_not_installed(self):
        self.refused(TOOL, "not installed")

    def test_environment_root_wins_and_needs_no_marker(self):
        other = self.base / "other"
        other.mkdir()
        self.root.mkdir(parents=True)
        (self.root / ".safe-backup").touch()
        done = self.run_tool(self.installed(), root=other)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.splitlines()[-1].startswith(str(other) + os.sep))
        self.assertEqual(os.listdir(self.root), [".safe-backup"])

    def test_environment_root_that_is_missing_is_an_error(self):
        self.refused(self.installed(), "does not exist", root=self.base / "nowhere")

    def test_missing_installed_root_is_not_created(self):
        tool = self.installed()
        for args in (("x",), ("--prune",), ("--dedupe",)):
            with self.subTest(args):
                self.refused(tool, "the backup root %s is not there" % self.root, *args)

    def test_root_without_marker_is_left_alone(self):
        (self.root / "20000101-000000").mkdir(parents=True)
        tool = self.installed()
        for args in (("x",), ("--prune",), ("--dedupe",)):
            with self.subTest(args):
                self.refused(tool, ".safe-backup marker", *args)

    def test_marked_root_takes_the_backup_and_prunes(self):
        old = self.root / "20000101-000000"
        old.mkdir(parents=True)
        (self.root / ".safe-backup").touch()
        done = self.run_tool(self.installed())
        self.assertEqual(done.returncode, 0, done.stderr)
        folder = Path(done.stdout.splitlines()[-1])
        self.assertEqual(folder.parent, self.root)
        self.assertEqual(Path(str(folder) + str(self.base / "x")).read_text(encoding="utf-8"), "data")
        self.assertFalse(old.exists())
        self.assertTrue((self.root / ".safe-backup").is_file())
        self.assertEqual(self.run_tool(self.installed(), "--dedupe").returncode, 0)


if __name__ == "__main__":
    unittest.main()
