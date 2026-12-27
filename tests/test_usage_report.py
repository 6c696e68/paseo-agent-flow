import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOL = REPO_ROOT / "tools" / "usage_report.py"
T0 = 1_700_000_000_000


class UsageReportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def write_agents(self, records):
        agents_dir = self.home / "agents" / "box"
        agents_dir.mkdir(parents=True, exist_ok=True)
        for rec in records:
            labels = {}
            if rec.get("parent"):
                labels["paseo.parent-agent-id"] = rec["parent"]
            data = {
                "id": rec["id"],
                "title": rec.get("title", ""),
                "provider": rec.get("provider", "provA"),
                "labels": labels,
            }
            (agents_dir / (rec["id"] + ".json")).write_text(
                json.dumps(data), encoding="utf-8"
            )

    def write_events(self, events):
        path = self.home / "plugin-data" / "paseo-stats" / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for e in events:
            lines.append(
                json.dumps(
                    {
                        "t": e.get("t", T0),
                        "a": e["a"],
                        "m": e.get("m", "m1"),
                        "i": e.get("i", 0),
                        "r": e.get("r", 0),
                        "w": e.get("w", 0),
                        "o": e.get("o", 0),
                    }
                )
            )
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_report(self, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), "--home", str(self.home), *args],
            text=True,
            capture_output=True,
            timeout=20,
        )

    def json_report(self, *args):
        result = self.run_report("--json", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    @staticmethod
    def replay_row(report, handoff, cap):
        for row in report["replay"]:
            if row["handoff"] == handoff and row["cap"] == cap:
                return row
        raise AssertionError("replay row not found")

    def test_weights_cost_share_and_privacy(self):
        self.write_agents(
            [
                {
                    "id": "secret-agent-id-xyz",
                    "title": "TOP SECRET TITLE 42",
                    "parent": None,
                    "provider": "provA",
                },
                {
                    "id": "child-secret-id",
                    "title": "Scout: inspect",
                    "parent": "secret-agent-id-xyz",
                    "provider": "provA",
                },
                {
                    "id": "guess-secret-id",
                    "title": "Verify the patch",
                    "parent": "secret-agent-id-xyz",
                    "provider": "provA",
                },
            ]
        )
        self.write_events(
            [
                {
                    "a": "secret-agent-id-xyz",
                    "t": T0,
                    "i": 1000,
                    "r": 1000,
                    "w": 1000,
                    "o": 100,
                },
                {"a": "child-secret-id", "t": T0 + 1000, "i": 2000},
                {"a": "guess-secret-id", "t": T0 + 2000, "i": 500},
            ]
        )
        report = self.json_report()
        self.assertEqual(report["sessions"], 3)
        self.assertEqual(report["requests"], 3)
        self.assertAlmostEqual(report["total_weighted_cost"], 5350.0)
        roles = {r["role"]: r for r in report["roles"]}
        self.assertEqual(set(roles), {"lead", "scout", "reviewer*"})
        self.assertAlmostEqual(roles["lead"]["cost"], 2850.0)
        self.assertAlmostEqual(roles["scout"]["cost"], 2000.0)
        self.assertAlmostEqual(roles["reviewer*"]["cost"], 500.0)
        self.assertAlmostEqual(roles["lead"]["cost_share_pct"], 100.0 * 2850.0 / 5350.0)
        self.assertAlmostEqual(
            roles["scout"]["cost_share_pct"], 100.0 * 2000.0 / 5350.0
        )
        self.assertAlmostEqual(
            roles["reviewer*"]["cost_share_pct"], 100.0 * 500.0 / 5350.0
        )
        self.assertEqual(roles["lead"]["requests"], 1)
        self.assertAlmostEqual(roles["lead"]["median_context"], 3000.0)
        self.assertAlmostEqual(roles["lead"]["p90_context"], 3000.0)
        self.assertAlmostEqual(roles["lead"]["over_100k_cost_share_pct"], 0.0)
        top = report["top_sessions_cost_share_pct"]
        expected_top = 100.0 * 2850.0 / 5350.0
        for key in ("1", "5", "10", "20"):
            self.assertAlmostEqual(top[key], expected_top)

        text = self.run_report()
        self.assertEqual(text.returncode, 0, text.stderr)
        for output in (text.stdout, text.stderr):
            self.assertNotIn("TOP SECRET", output)
            self.assertNotIn("secret-agent-id-xyz", output)
            self.assertNotIn("child-secret-id", output)
            self.assertNotIn("guess-secret-id", output)
        self.assertIn("lead", text.stdout)
        self.assertIn("reviewer*", text.stdout)

    def test_role_guesses_are_marked(self):
        self.write_agents(
            [
                {"id": "lead", "title": "Lead", "parent": None},
                {"id": "a1", "title": "Peer: build", "parent": "lead"},
                {"id": "a2", "title": "Map the tree", "parent": "lead"},
                {"id": "a3", "title": "Build the feature", "parent": "lead"},
                {"id": "a4", "title": "Audit the flow", "parent": "lead"},
            ]
        )
        self.write_events(
            [
                {"a": "lead", "t": T0, "i": 100},
                {"a": "a1", "t": T0, "i": 100},
                {"a": "a2", "t": T0, "i": 100},
                {"a": "a3", "t": T0, "i": 100},
                {"a": "a4", "t": T0, "i": 100},
            ]
        )
        report = self.json_report()
        names = {r["role"] for r in report["roles"]}
        self.assertEqual(names, {"lead", "peer", "scout*", "builder*", "reviewer*"})

    def test_side_request_costs_actual_price_and_does_not_move_context(self):
        self.write_agents([{"id": "lead", "title": "Lead", "parent": None}])
        self.write_events(
            [
                {"a": "lead", "t": T0, "i": 80000},
                {"a": "lead", "t": T0 + 1000, "i": 120000},
                {"a": "lead", "t": T0 + 2000, "i": 30000},
                {"a": "lead", "t": T0 + 3000, "i": 120000},
            ]
        )
        report = self.json_report()
        row = self.replay_row(report, 15000, 100000)
        # Without ignoring the side request, the third event would trigger a second cut.
        self.assertEqual(row["cuts"], 1)
        self.assertAlmostEqual(row["actual_cost"], 350000.0)
        self.assertAlmostEqual(row["simulated_cost"], 348750.0)
        self.assertAlmostEqual(row["savings_pct"], 100.0 * (1.0 - 348750.0 / 350000.0))

    def test_cut_cost_restart_and_never_above_real_context(self):
        self.write_agents([{"id": "lead", "title": "Lead", "parent": None}])
        self.write_events(
            [
                {"a": "lead", "t": T0, "i": 90000},
                {"a": "lead", "t": T0 + 1000, "i": 110000},
            ]
        )
        report = self.json_report()
        row15 = self.replay_row(report, 15000, 100000)
        self.assertEqual(row15["cuts"], 1)
        self.assertAlmostEqual(row15["actual_cost"], 200000.0)
        self.assertAlmostEqual(row15["simulated_cost"], 243750.0)
        row30 = self.replay_row(report, 30000, 100000)
        self.assertEqual(row30["cuts"], 1)
        self.assertAlmostEqual(row30["actual_cost"], 200000.0)
        self.assertAlmostEqual(row30["simulated_cost"], 267500.0)
        self.assertAlmostEqual(
            row30["savings_pct"], 100.0 * (1.0 - 267500.0 / 200000.0)
        )

    def test_session_under_cap_unchanged(self):
        self.write_agents([{"id": "lead", "title": "Lead", "parent": None}])
        self.write_events(
            [
                {"a": "lead", "t": T0, "i": 50000},
                {"a": "lead", "t": T0 + 1000, "i": 70000},
            ]
        )
        report = self.json_report()
        self.assertEqual(len(report["replay"]), 8)
        for row in report["replay"]:
            self.assertEqual(row["cuts"], 0)
            self.assertAlmostEqual(row["actual_cost"], 120000.0)
            self.assertAlmostEqual(row["simulated_cost"], 120000.0)
            self.assertAlmostEqual(row["savings_pct"], 0.0)

    def test_cache_hit_rate_only_over_200_requests(self):
        self.write_agents(
            [
                {"id": "lead", "title": "Lead", "parent": None, "provider": "provA"},
                {
                    "id": "child",
                    "title": "Scout: x",
                    "parent": "lead",
                    "provider": "provB",
                },
            ]
        )
        events = []
        for n in range(201):
            events.append(
                {"a": "lead", "t": T0 + n, "m": "m1", "i": 90, "r": 10, "o": 0}
            )
            if n < 200:
                events.append(
                    {"a": "child", "t": T0 + n, "m": "m2", "i": 90, "r": 10, "o": 0}
                )
        self.write_events(events)
        report = self.json_report()
        self.assertEqual(len(report["cache"]), 1)
        row = report["cache"][0]
        self.assertEqual(row["provider"], "provA")
        self.assertEqual(row["model"], "m1")
        self.assertEqual(row["requests"], 201)
        self.assertAlmostEqual(row["cache_hit_pct"], 10.0)

    def test_missing_log_exits_1_with_one_line(self):
        result = self.run_report()
        self.assertEqual(result.returncode, 1)
        lines = (result.stdout + result.stderr).strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].strip())
        self.assertNotIn(str(self.home), lines[0])
        result_json = self.run_report("--json")
        self.assertEqual(result_json.returncode, 1)
        self.assertEqual(
            len((result_json.stdout + result_json.stderr).strip().splitlines()), 1
        )


if __name__ == "__main__":
    unittest.main()
