import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SOURCE = Path(__file__).resolve().parent.parent / "flow" / "bin" / "flow-report.py"
spec = importlib.util.spec_from_file_location("flow_report", SOURCE)
flow_report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flow_report)


class RecheckTest(unittest.TestCase):
    def judged(self, title, packet):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s.jsonl"
            path.write_text(json.dumps({"type": "user", "message": {"content": packet}}) + "\n")
            with mock.patch.object(flow_report, "transcript", return_value=str(path)):
                return flow_report.recheck({"title": title})

    def test_first_review_is_counted(self):
        self.assertFalse(self.judged("Reviewer: orders", "role: reviewer\ngoal: judge the orders screen"))

    def test_title_names_the_fix_round(self):
        self.assertTrue(self.judged("Reviewer: orders fix 1", "role: reviewer\ngoal: orders"))

    def test_only_the_packet_names_the_fix_round(self):
        packet = "role: reviewer-strict\ngoal: fix round 1 of orders: judge only these old blockers and the new diff"
        self.assertTrue(self.judged("Reviewer-strict: orders, shared", packet))


class TranscriptTest(unittest.TestCase):
    def test_running_agent_is_found_by_its_persisted_session(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / ".claude" / "projects" / "p" / "abc.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text("")
            agent = {"provider": "claude", "runtimeInfo": {"sessionId": None}, "persistence": {"sessionId": "abc"}}
            with mock.patch.object(flow_report, "HOME", home):
                self.assertEqual(flow_report.transcript(agent), str(path))


if __name__ == "__main__":
    unittest.main()
