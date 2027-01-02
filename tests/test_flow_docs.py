#!/usr/bin/env python3
"""The rule texts of the flow point only at things that exist. Read-only.

Tests flow/core.md, flow/lead.md and flow/playbooks/*.md against the files of this repo.
Run: python3 -m unittest tests.test_flow_docs
"""

import glob
import os
import re
import unittest

FLOW = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "flow")


def texts():
    found = {}
    for path in [os.path.join(FLOW, "core.md"), os.path.join(FLOW, "lead.md")] + sorted(
        glob.glob(os.path.join(FLOW, "playbooks", "*.md"))
    ):
        with open(path) as f:
            found[os.path.relpath(path, FLOW)] = f.read()
    return found


class Docs(unittest.TestCase):
    def test_every_absolute_path_of_the_flow_exists(self):
        missing = []
        for name, text in texts().items():
            for path in set(re.findall(r"\{\{FLOW_DIR\}\}/([\w./-]+)", text)):
                real = os.path.join(FLOW, path.rstrip("."))
                if not os.path.exists(real):
                    missing.append(f"{name}: {{{{FLOW_DIR}}}}/{path}")
        self.assertEqual(missing, [])

    def test_every_playbook_named_exists(self):
        missing = []
        for name, text in texts().items():
            for book in set(re.findall(r"playbooks/([\w-]+\.md)", text)):
                if not os.path.exists(os.path.join(FLOW, "playbooks", book)):
                    missing.append(f"{name}: playbooks/{book}")
        self.assertEqual(missing, [])

    def test_every_tool_of_the_flow_runs(self):
        for tool in (
            "heavy",
            "ui-check.py",
            "flow-report.py",
            "packet-lint.py",
            "safe-backup",
            "claude-lean",
        ):
            path = os.path.join(FLOW, "bin", tool)
            self.assertTrue(os.path.exists(path), tool)
            self.assertTrue(
                os.access(path, os.X_OK) or tool.endswith(".py"),
                f"{tool} cannot be run",
            )

    def test_sections_of_lead_md_that_the_texts_point_at_exist(self):
        all_texts = texts()
        heads = set(re.findall(r"^## (\d+)\.", all_texts["lead.md"], re.M))
        wrong = []
        for name, text in all_texts.items():
            for number in re.findall(
                r"(?:lead\.md,? |by |of lead\.md )section (\d+)", text
            ):
                if number not in heads:
                    wrong.append(f"{name}: section {number}")
        self.assertEqual(wrong, [])

    def test_the_roles_of_the_shared_prompt_match_the_blocks(self):
        prompt = texts()["core.md"]
        for role in (
            "PEER",
            "REVIEWER",
            "REVIEWER-UI",
            "SCOUT",
            "RESEARCHER",
            "SECRETARY",
            "LEAD",
            "CHILD",
            "EVERY ROLE",
            "QUALITY",
            "PACKET",
        ):
            self.assertRegex(prompt, rf"(?m)^{role}(?:[.,]|$)", role)


if __name__ == "__main__":
    unittest.main()
