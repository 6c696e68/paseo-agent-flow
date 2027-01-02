"""flow/bin/claude-lean against a fake claude on PATH that prints its arguments."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "flow" / "bin" / "claude-lean"


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class LeanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        fake = self.home / "bin" / "claude"
        fake.parent.mkdir()
        fake.write_text('#!/bin/bash\nprintf "%s\\n" "$@"\n', encoding="utf-8")
        fake.chmod(0o755)
        (self.home / ".claude" / "skills" / "my-skill").mkdir(parents=True)
        (self.home / ".claude.json").write_text('{"mcpServers": {"mine": {}}}', encoding="utf-8")

    def run_lean(self, *args, plugins=None):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_LEAN_PLUGINS_OFF"}
        env.update(HOME=str(self.home), PATH="%s%s%s" % (self.home / "bin", os.pathsep, env["PATH"]))
        if plugins is not None:
            env["CLAUDE_LEAN_PLUGINS_OFF"] = plugins
        done = subprocess.run([str(TOOL), *args], capture_output=True, text=True, env=env, cwd=self.home, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def settings(self, out):
        return json.loads(out[out.index("--settings") + 1])

    def test_no_plugin_is_turned_off_by_itself(self):
        for plugins in (None, "", "   "):
            with self.subTest(plugins=plugins):
                self.assertEqual(self.settings(self.run_lean("-p", plugins=plugins))["enabledPlugins"], {})

    def test_only_the_named_plugins_are_off(self):
        settings = self.settings(self.run_lean("-p", plugins="a@x  b@y"))
        self.assertEqual(settings["enabledPlugins"], {"a@x": False, "b@y": False})

    def test_host_settings_win_and_the_rest_stays(self):
        host = '{"enabledPlugins": {"a@x": true}, "model": "m"}'
        out = self.run_lean("--settings", host, "-p", plugins="a@x")
        settings = self.settings(out)
        self.assertEqual(settings["enabledPlugins"], {"a@x": True})
        self.assertEqual(settings["model"], "m")
        self.assertEqual(settings["deniedMcpServers"], [{"serverName": "mine"}])
        self.assertEqual(settings["skillOverrides"]["my-skill"], "off")
        self.assertIn("AskUserQuestion", out[out.index("--disallowedTools") + 1])
        self.assertEqual(out[-1], "-p")

    def test_version_probe_passes_through(self):
        self.assertEqual(self.run_lean("--version"), ["--version"])


if __name__ == "__main__":
    unittest.main()
