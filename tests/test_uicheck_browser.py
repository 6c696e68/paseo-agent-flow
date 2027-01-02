#!/usr/bin/env python3
"""Tests of flow/bin/ui-check.py in a real browser, on tests/fixtures/uicheck-page.

Skipped unless UI_BROWSER=1. Run: UI_BROWSER=1 python3 -m unittest tests.test_uicheck_browser

A case named NOT-... must fail at its last step, every other case must pass (a `script` result is a failure of the test).
A case with a key `says` must print that text as what it saw. UI_CHECK=<copy> tests a copy.
"""

import base64
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
TOOL = os.environ.get("UI_CHECK") or str(HERE.parent / "flow" / "bin" / "ui-check.py")
PAGE = HERE / "fixtures" / "uicheck-page"
PICTURE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def run_tool(*arguments):
    return subprocess.run(
        [sys.executable, TOOL, *arguments], capture_output=True, text=True, timeout=540
    )


@unittest.skipUnless(
    os.environ.get("UI_BROWSER") == "1", "browser suite: set UI_BROWSER=1 to run"
)
class Browser(unittest.TestCase):
    def test_cases_report_57_cases_and_no_wrong(self):
        with tempfile.TemporaryDirectory() as out:
            run = run_tool(
                "--serve",
                str(PAGE),
                "--routes",
                "/index.html",
                "--widths",
                "800",
                "--case-widths",
                "800",
                "--cases",
                str(PAGE / "cases.json"),
                "--out",
                out,
            )
            results = pathlib.Path(out, "results.txt")
            if not results.exists():
                self.fail(
                    f"no results: exit {run.returncode}\n{run.stdout[-600:]}\n{run.stderr[-600:]}"
                )
            verdicts = {}
            for line in results.read_text().splitlines():
                name, _, check, verdict, seen = (line.split(" | ", 4) + [""])[:5]
                if check[:1].isdigit():
                    verdicts[name] = (verdict, seen)
            failures = []
            for case in json.loads((PAGE / "cases.json").read_text()):
                name = case["name"]
                want = "fail" if name.startswith("NOT-") else "pass"
                verdict, seen = verdicts.get(name, ("missing", ""))
                ok = verdict == want and case.get("says", "") in seen
                if not ok:
                    failures.append(f"WRONG  {name:40} {verdict:7} {seen[:150]}")
            print(f"{len(verdicts)} cases, {len(failures)} wrong")
            self.assertEqual(failures, [])
            self.assertEqual(len(verdicts), 57)

    def test_a_sweep_of_two_pages_makes_one_sheet(self):
        with (
            tempfile.TemporaryDirectory() as out
        ):  # a sweep of two pages also saves them side by side as one picture
            run = run_tool(
                "--serve",
                str(PAGE),
                "--routes",
                "/index.html",
                "--widths",
                "390,800",
                "--out",
                out,
            )
            sheet = pathlib.Path(out, "sheet.jpg")
            ok = (
                sheet.exists()
                and 2000 < sheet.stat().st_size < 400000
                and f"all 2 pages side by side: {sheet}" in run.stdout
                and not list(pathlib.Path(out).glob("sheet*.html"))
            )
            self.assertTrue(
                ok,
                f"{sheet.stat().st_size if sheet.exists() else 'no sheet.jpg'} exit {run.returncode} {run.stdout[-300:]}",
            )

    def test_a_page_made_of_shadow_roots_renders(self):
        with (
            tempfile.TemporaryDirectory() as out
        ):  # a page whose whole content sits in shadow roots renders
            run_tool(
                "--serve",
                str(PAGE),
                "--routes",
                "/shadow.html",
                "--widths",
                "800",
                "--out",
                out,
            )
            rows = (
                [
                    line
                    for line in pathlib.Path(out, "results.txt")
                    .read_text()
                    .splitlines()
                    if " | page renders | " in line
                ]
                if pathlib.Path(out, "results.txt").exists()
                else []
            )
            ok = len(rows) == 1 and " | pass | Card Inside" in rows[0]
            self.assertTrue(ok, rows[0][:110] if rows else "no row")

    def test_a_folder_of_21_pictures_makes_two_sheets(self):
        with (
            tempfile.TemporaryDirectory() as pictures,
            tempfile.TemporaryDirectory() as out,
        ):
            for number in range(21):
                pathlib.Path(pictures, f"page-{number:02}.png").write_bytes(
                    PICTURE
                )  # twenty one pictures, no fixture folder needed
            run = run_tool("--sheet", pictures, "--out", out)
            made = sorted(path.name for path in pathlib.Path(out).iterdir())
            ok = (
                run.returncode == 0
                and made == ["sheet-1.jpg", "sheet-2.jpg"]
                and "all 21 pictures side by side: " in run.stdout
                and "did not load" not in run.stdout
            )
            self.assertTrue(ok, f"{made} exit {run.returncode} {run.stdout[-300:]}")
        with tempfile.TemporaryDirectory() as out:  # only old sheets there
            run = run_tool("--sheet", out, "--out", out)
            ok = run.returncode == 2 and "fewer than two pictures" in run.stdout
            self.assertTrue(ok, f"exit {run.returncode} {run.stdout.strip()[:80]}")


if __name__ == "__main__":
    unittest.main()
