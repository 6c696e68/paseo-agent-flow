#!/usr/bin/env python3
"""Tests of flow/bin/ui-check.py that need no browser. Run: python3 -m unittest tests.test_uicheck   (UI_CHECK=<copy> tests a copy)"""

import argparse
import functools
import importlib.util
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

BIN = os.environ.get("UI_CHECK") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "flow", "bin", "ui-check.py"
)
spec = importlib.util.spec_from_file_location("ui_check", BIN)
ui = importlib.util.module_from_spec(spec)
_saved_argv = sys.argv
try:  # ui-check.py re-execs with a python that has Playwright; pass it the command that started us, not unittest's rewritten sys.argv[0]
    sys.argv = sys.orig_argv[1:]
    spec.loader.exec_module(ui)
finally:
    sys.argv = _saved_argv


class Nowhere(unittest.TestCase):
    """Which made-up route a swept route is compared with."""

    def checker(self, serve):
        checker = ui.Checker(
            None,
            "http://127.0.0.1:1",
            argparse.Namespace(serve=serve),
            pathlib.Path("."),
        )
        checker.unknown = {
            "/no-such-page-ui-check": "fallback text",
            "/app#/no-such-page-ui-check": "hash fallback",
        }
        return checker

    def test_a_file_of_the_served_folder_is_not_compared(self):
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "index.html").write_text("<h1>x</h1>")
            checker = self.checker(pathlib.Path(folder))
            self.assertIsNone(checker.nowhere("/index.html"))
            self.assertIsNone(checker.nowhere("/index.html?plan=ok"))

    def test_a_missing_path_of_the_served_folder_is_compared(self):
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "index.html").write_text("<h1>x</h1>")
            self.assertEqual(
                self.checker(pathlib.Path(folder)).nowhere("/orders"), "fallback text"
            )

    def test_a_path_of_a_running_server_is_compared(self):
        self.assertEqual(self.checker(None).nowhere("/index.html"), "fallback text")

    def test_the_root_and_hash_routes_are_as_before(self):
        checker = self.checker(None)
        self.assertIsNone(checker.nowhere("/"))
        self.assertEqual(checker.nowhere("/app#/orders"), "hash fallback")


class Late:
    """A page whose state turns right only after a while: false twice, then true."""

    def __init__(self):
        self.asked = 0

    def evaluate(self, _):
        self.asked += 1
        return self.asked > 2


class Now(unittest.TestCase):
    """`eval` waits for a state, `now` judges this moment."""

    def test_eval_passes_once_the_state_turns_right(self):
        page = Late()
        self.assertEqual(ui.step(page, ["eval", "x"])[0], True)
        self.assertEqual(page.asked, 3)

    def test_now_fails_when_the_state_is_wrong_at_this_moment(self):
        page = Late()
        ok, seen = ui.step(page, ["now", "x"])
        self.assertEqual((ok, page.asked), (False, 1))

    def test_now_passes_when_it_holds(self):
        page = Late()
        page.asked = 5
        self.assertEqual(ui.step(page, ["now", "x"])[0], True)

    def test_a_case_with_only_now_proves_something(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "cases.json"
            path.write_text('[{"name": "a", "route": "/", "steps": [["now", "true"]]}]')
            self.assertEqual(len(ui.load_cases(path)), 1)


class Answers:
    """A page whose JS gives these answers in turn; an exception in the list is thrown."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), 0

    def evaluate(self, _):
        answer = self.answers[min(self.asked, len(self.answers) - 1)]
        self.asked += 1
        if isinstance(answer, Exception):
            raise answer
        return answer


THROWN = 'Page.evaluate: Error: SEEN {"rows":3}\n    at eval (eval at evaluate (:290:30), <anonymous>:6:201)\n    at async <anonymous>:316:30'
BROKEN = "Page.evaluate: TypeError: Cannot read properties of null (reading 'id')\n    at eval (eval at evaluate (:290:30), <anonymous>:1:86)"


class Says(unittest.TestCase):
    """A failing eval or now says what it saw, so the author needs no second run to see the state."""

    def test_a_pair_that_fails_carries_what_was_seen(self):
        self.assertEqual(
            ui.step(Answers([False, "3 of 9"]), ["now", "x"]), (False, "3 of 9")
        )

    def test_a_pair_that_holds_passes_and_prints_too(self):
        self.assertEqual(
            ui.step(Answers([True, "9 of 9"]), ["now", "x"]), (True, "9 of 9")
        )

    def test_a_list_that_is_no_pair_is_a_value_as_before(self):
        self.assertEqual(ui.step(Answers(["a", "b"]), ["now", "x"]), (True, ["a", "b"]))
        self.assertEqual(ui.step(Answers("60 of 40"), ["now", "x"]), (True, "60 of 40"))

    def test_a_bare_no_tells_how_to_say_why(self):
        for value in (False, None, 0, ""):
            ok, seen = ui.step(Answers(value), ["now", "x"])
            self.assertEqual(ok, False)
            self.assertIn("[ok, seen]", str(seen))

    def test_an_error_the_case_throws_is_a_fail_with_its_message(self):
        self.assertEqual(
            ui.step(Answers(ui.Error(THROWN)), ["now", "x"]), (False, 'SEEN {"rows":3}')
        )

    def test_a_broken_script_is_still_a_mistake_of_the_case(self):
        with self.assertRaises(ui.CaseError):
            ui.step(Answers(ui.Error(BROKEN)), ["now", "x"])

    def test_eval_asks_again_after_an_error_of_a_page_that_is_not_ready(self):
        page = Answers(ui.Error(BROKEN), ui.Error(THROWN), True)
        self.assertEqual(ui.step(page, ["eval", "x"])[0], True)
        self.assertEqual(page.asked, 3)

    def test_eval_that_never_stops_throwing_ends_as_before(self):
        with self.assertRaises(ui.CaseError):
            ui.step(Answers(ui.Error(BROKEN)), ["eval", "x"])
        self.assertEqual(
            ui.step(Answers(ui.Error(THROWN)), ["eval", "x"]),
            (False, 'SEEN {"rows":3}'),
        )


LOG = (
    'Locator.{verb}: Timeout 3000ms exceeded.\nCall log:\n  - waiting for locator("#x")\n    - locator resolved to <button id="x" disabled>Save settings</button>\n'
    "  - attempting {verb} action\n    2 × waiting for element to be visible, enabled and stable\n      - element is not {state}\n    - retrying {verb} action\n"
)


class Stuck:
    """A page whose element is there but cannot be acted on: Playwright times out with a call log."""

    def __init__(self, text):
        self.text = text

    def locator(self, _):
        return self

    def count(self):
        return 1

    def act(self, *_, timeout=0):
        raise ui.Error(self.text)

    click = fill = scroll_into_view_if_needed = act


class CannotBeUsed(unittest.TestCase):
    """An element that is there but cannot be used is the page's state: a fail that names the state and the element."""

    def test_a_click_on_a_disabled_button_says_so(self):
        ok, seen = ui.step(
            Stuck(LOG.format(verb="click", state="enabled")), ["click", "#x"]
        )
        self.assertEqual(ok, False)
        self.assertIn("not enabled", str(seen))
        self.assertIn('<button id="x" disabled>', str(seen))

    def test_a_fill_of_a_read_only_field_is_a_fail_not_a_mistake_of_the_case(self):
        ok, seen = ui.step(
            Stuck(LOG.format(verb="fill", state="editable")), ["fill", "#x", "abc"]
        )
        self.assertEqual(ok, False)
        self.assertIn("not editable", str(seen))

    def test_the_last_state_counts(self):
        text = (
            LOG.format(verb="click", state="visible")
            + "      - element is not stable\n"
        )
        self.assertIn("not stable", str(ui.step(Stuck(text), ["click", "#x"])[1]))

    def test_an_action_the_element_can_never_take_is_still_a_mistake_of_the_case(self):
        with self.assertRaises(ui.CaseError):
            ui.step(
                Stuck(
                    'Locator.fill: Error: Input of type "checkbox" cannot be filled\nCall log:\n  - waiting for locator("#x")'
                ),
                ["fill", "#x", "abc"],
            )


class Banner:
    """A page with one element that holds a text."""

    def __init__(self, text):
        self.text = text

    def locator(self, _):
        return self

    def count(self):
        return 1

    def inner_text(self):
        return self.text


class TextOfAnElement(unittest.TestCase):
    """`expect SEL text=...` takes a part of the text, or a /regex/ as a Playwright selector does."""

    def test_a_part_of_the_text_as_before(self):
        self.assertEqual(
            ui.step(Banner("T-1001 approved."), ["expect", "#banner", "text=approved"])[
                0
            ],
            True,
        )
        self.assertEqual(
            ui.step(
                Banner("see /orders/list"), ["expect", "#banner", "text=/orders/list"]
            )[0],
            True,
        )

    def test_a_regex_between_slashes(self):
        self.assertEqual(
            ui.step(
                Banner("The approve of T-1001 did not confirm."),
                ["expect", "#banner", "text=/T-\\d+ did not/"],
            )[0],
            True,
        )
        self.assertEqual(
            ui.step(Banner("DID NOT"), ["expect", "#banner", "text=/did not/i"])[0],
            True,
        )

    def test_a_regex_that_does_not_match_fails_with_the_text_seen(self):
        self.assertEqual(
            ui.step(
                Banner("T-1001 was not credited."),
                ["expect", "#banner", "text=/did not confirm/"],
            ),
            (False, "T-1001 was not credited."),
        )

    def test_a_broken_regex_is_a_mistake_of_the_case(self):
        with self.assertRaises(ui.CaseError):
            ui.step(Banner("x"), ["expect", "#banner", "text=/(/"])


class Box:
    """A page with one <select>: it records what was chosen."""

    def __init__(self, options=("paid", "failed")):
        self.options, self.chosen = options, None

    def locator(self, _):
        return self

    def count(self):
        return 1

    def select_option(self, value, timeout=0):
        if value not in self.options:
            raise ui.Error("Timeout 3000ms exceeded: did not find some options")
        self.chosen = value
        return [value]


class Select(unittest.TestCase):
    """`select` chooses an option as a person does, so the page gets its input and change events."""

    def test_select_chooses_the_option(self):
        page = Box()
        self.assertEqual(ui.step(page, ["select", "#status", "paid"])[0], True)
        self.assertEqual(page.chosen, "paid")

    def test_an_option_that_is_not_there_fails_the_step(self):
        ok, seen = ui.step(Box(), ["select", "#status", "bogus"])
        self.assertEqual(ok, False)
        self.assertIn("bogus", str(seen))

    def test_select_without_a_value_is_a_malformed_step(self):
        with self.assertRaises(ui.CaseError):
            ui.step(Box(), ["select", "#status"])


class Narrowed(unittest.TestCase):
    """What a run says about running a part of the set."""

    rows = [
        ("pass", "a | 1280 light | 1 expect #x visible | pass | "),
        ("fail", "b | 1280 light | 2 expect #y visible | fail | nothing matches #y"),
        ("script", "c | 390 light | 1 clik #z | script | unknown step"),
        ("fail", "b | 390 light | 2 expect #y visible | fail | nothing matches #y"),
    ]

    def test_a_whole_run_with_failures_names_what_to_run_again(self):
        self.assertEqual(
            ui.narrowed(self.rows, [], ["a", "b", "c", "d"], 8),
            ["again, only what failed: --only b,c"],
        )

    def test_a_whole_run_that_passes_says_nothing(self):
        self.assertEqual(ui.narrowed(self.rows[:1], [], ["a", "b"], 2), [])

    def test_nothing_to_narrow_when_every_name_failed(self):
        self.assertEqual(ui.narrowed(self.rows, [], ["b", "c"], 4), [])

    def test_a_name_with_a_comma_cannot_be_given_to_only(self):
        rows = [("fail", "rows, sorted | 1280 light | 1 expect #x visible | fail | ")]
        self.assertEqual(ui.narrowed(rows, [], ["rows, sorted", "a"], 2), [])

    def test_a_run_of_a_part_says_how_much_of_the_set_it_was(self):
        self.assertEqual(
            ui.narrowed(self.rows[:1], ["a"], ["a"], 8),
            ["only 1 of 8 checks ran: this says nothing about the rest"],
        )

    def test_a_part_that_is_the_whole_set_says_nothing(self):
        self.assertEqual(ui.narrowed(self.rows[:1], ["a"], ["a"], 1), [])


class Shows:
    """A page that shows this text and on which these selectors match this many elements."""

    def __init__(self, text="", matches=None, tag="", lists=None):
        self.text, self.matches, self.tag, self.lists, self.asked = (
            text,
            matches or {},
            tag,
            lists or {},
            None,
        )

    def locator(self, selector):
        page = Shows(self.text, self.matches, self.tag, self.lists)
        page.asked = selector
        return page

    first = property(lambda self: self)

    def count(self):
        return self.matches.get(self.asked, 0)

    def inner_text(self):
        return self.text

    def evaluate(self, _):
        return self.tag

    def evaluate_all(self, *_):
        return self.lists.get(self.asked, [])


class Sizes:
    """A page on which a selector matches elements with these measures, one row per element; None is an element without a box."""

    def __init__(self, *rows):
        self.rows = [row if row is None else list(row) for row in rows]

    def locator(self, _):
        return self

    def count(self):
        return len(self.rows)

    def evaluate_all(self, _, names):
        return self.rows


class Same(unittest.TestCase):
    """The step a screen reviewer takes its verdict on size and place from."""

    def setUp(self):
        kept = ui.until
        ui.until = lambda read, seconds=0: (
            read()
        )  # no waiting for an element that never comes
        self.addCleanup(lambda: setattr(ui, "until", kept))

    def test_equal_measures_pass(self):
        self.assertEqual(
            ui.same(Sizes((40, 100), (40, 100)), ".card", "height, top"),
            (True, "height equal; top equal (limit 4 px, 2 elements)"),
        )

    def test_a_difference_below_the_limit_passes_and_is_printed(self):
        self.assertEqual(
            ui.same(Sizes([40], [43.5]), ".card", "height"),
            (True, "height 40 to 43.5, differs by 3.5 px (limit 4 px, 2 elements)"),
        )

    def test_a_difference_of_the_limit_fails(self):
        self.assertEqual(
            ui.same(Sizes([40], [44]), ".card", "height"),
            (False, "height 40 to 44, differs by 4 px (limit 4 px, 2 elements)"),
        )

    def test_the_largest_difference_of_all_elements_and_measures_decides(self):
        self.assertEqual(
            ui.same(Sizes((40, 10), (41, 30), (42, 10)), ".card", "height,top"),
            (
                False,
                "height 40 to 42, differs by 2 px; top 10 to 30, differs by 20 px (limit 4 px, 3 elements)",
            ),
        )
        self.assertEqual(
            ui.same(Sizes((40, 10), (60, 10)), ".card", "height,top")[0], False
        )

    def test_a_case_may_set_its_own_limit(self):
        self.assertEqual(
            ui.same(Sizes([40], [48]), ".card", "height", "10"),
            (True, "height 40 to 48, differs by 8 px (limit 10 px, 2 elements)"),
        )
        self.assertEqual(ui.same(Sizes([40], [40.5]), ".card", "height", 0.5)[0], False)
        self.assertEqual(
            ui.step(Sizes([40], [48]), ["same", ".card", "height", "10"])[0], True
        )
        self.assertEqual(
            ui.step(Sizes([40], [48]), ["same", ".card", "height"])[0], False
        )

    def test_no_measure_one_element_or_none_is_no_verdict(self):
        for measures in ("", " , "):
            with self.assertRaisesRegex(ui.CaseError, "same needs measures"):
                ui.same(Sizes([40], [40]), ".card", measures)
        with self.assertRaisesRegex(
            ui.CaseError, "1 element matches .card; same compares at least 2"
        ):
            ui.same(Sizes([40]), ".card", "height")
        with self.assertRaisesRegex(ui.Missing, "nothing matches .card"):
            ui.same(Sizes(), ".card", "height")

    def test_a_measure_that_is_no_length_is_no_verdict(self):
        for value in (None, float("nan")):
            with self.assertRaisesRegex(ui.CaseError, "color is no length on .card"):
                ui.same(Sizes((40, 12), (40, value)), ".card", "height,color")


class Closest(unittest.TestCase):
    """The words a hint is picked by: half of the words asked for is alike, less is not."""

    def test_the_share_is_the_part_of_the_words_asked_for(self):
        self.assertEqual(ui.share("save", "Save"), 1.0)
        self.assertEqual(ui.share("save order", "the order"), 0.5)
        self.assertEqual(ui.share("", "anything"), 0)

    def test_names_alike_come_closest_first_then_shortest_and_at_most_five(self):
        self.assertEqual(
            ui.alike(
                "save order",
                ["other", "order list", "save", "save order", "old save order"],
            ),
            ["save order", "old save order", "save", "order list"],
        )
        self.assertEqual(
            ui.alike("save order now", ["save", "save order"]), ["save order"]
        )
        self.assertEqual(
            ui.alike("save", ["save %d" % n for n in range(7)]),
            ["save %d" % n for n in range(5)],
        )

    def test_the_closest_line_is_the_shortest_of_those_that_share_the_most(self):
        self.assertEqual(
            ui.near(Shows("Save the order now\nSave order\nCancel"), "Save order"),
            "closest text there: 'Save order'",
        )
        self.assertEqual(
            ui.near(Shows("Save order\nOrder save\nSave the order"), "Save order"),
            "closest text there: 'Save order'",
        )

    def test_half_of_the_words_is_close_and_less_is_not(self):
        self.assertEqual(
            ui.near(Shows("Save"), "Save order"), "closest text there: 'Save'"
        )
        self.assertEqual(
            ui.near(Shows("Save"), "Save order now"), "no text like it there"
        )
        self.assertEqual(ui.near(Shows(""), "Save"), "no text like it there")

    def test_a_long_line_is_cut_at_80_letters(self):
        line = "save order " + "x" * 100
        self.assertEqual(
            ui.near(Shows(line), "Save order"), "closest text there: " + repr(line[:80])
        )


class NothingMatches(unittest.TestCase):
    """What the tool says about a selector that matches nothing."""

    page = "Orders\nStock changed. Only 3 remain\nA note about stock\nPay"

    def test_a_text_gets_the_closest_line_of_the_page(self):
        self.assertEqual(
            ui.reach(Shows(self.page), "text=Stock changed. Only 2 remain"),
            "closest text there: 'Stock changed. Only 3 remain'",
        )

    def test_a_quoted_text_and_a_has_text_too(self):
        self.assertIn(
            "'Stock changed. Only 3 remain'",
            ui.reach(Shows(self.page), 'text="Stock changed. Only 2 remain"'),
        )
        self.assertIn(
            "'Stock changed. Only 3 remain'",
            ui.reach(Shows(self.page), 'p:has-text("Stock changed. Only 2 remain")'),
        )

    def test_a_text_before_nth_keeps_the_chain_hint(self):
        self.assertEqual(
            ui.reach(Shows(self.page), "text=Stock changed. Only 2 remain >> nth=0"),
            "text=Stock changed. Only 2 remain matches nothing; closest text there: 'Stock changed. Only 3 remain'",
        )

    def test_a_text_that_is_nowhere_says_so(self):
        self.assertEqual(
            ui.reach(Shows(self.page), "text=Refund sent"), "no text like it there"
        )

    def test_a_single_letter_in_common_is_not_alike(self):
        self.assertEqual(
            ui.reach(Shows("A note"), "text=A refund"), "no text like it there"
        )

    def test_a_regex_text_gets_no_guess(self):
        self.assertEqual(ui.reach(Shows(self.page), "text=/Only \\d remain/"), "")

    def test_a_text_inside_a_part_that_matches_is_looked_for_there(self):
        page = Shows("Top-up 12\nThe bank has not answered", {"#dialog": 1})
        self.assertEqual(
            ui.reach(page, "#dialog >> text=The bank answered"),
            "#dialog matches 1, text=The bank answered inside it nothing; closest text there: 'The bank has not answered'",
        )

    def test_a_class_that_is_not_set_names_the_element_without_it(self):
        page = Shows(matches={".sheet-foot": 1}, tag='<div class="sheet-foot">')
        self.assertEqual(
            ui.reach(page, ".sheet-foot.is-over"),
            '.sheet-foot is there without .is-over: <div class="sheet-foot">',
        )

    def test_a_descendant_says_how_far_it_gets(self):
        page = Shows(matches={".dock": 2, ".dock .bar": 1})
        self.assertEqual(
            ui.reach(page, ".dock .bar > .action"),
            ".dock .bar matches 1, > .action inside it nothing; no class like .action there",
        )

    def test_a_class_that_is_nowhere_gets_the_classes_like_it(self):
        page = Shows(
            lists={
                "[class]": [
                    "ui-error",
                    "ui-button",
                    "ui-error__text",
                    "block",
                    "ui-block-error",
                ]
            }
        )
        self.assertEqual(
            ui.reach(page, ".ui-error-block"),
            "classes like .ui-error-block there: ui-block-error, ui-error, ui-error__text",
        )
        self.assertEqual(
            ui.reach(page, ".ui-error-block >> nth=0"),
            ".ui-error-block matches nothing; classes like .ui-error-block there: ui-block-error, ui-error, ui-error__text",
        )
        self.assertEqual(
            ui.reach(Shows(lists={"[class]": ["ui-button"]}), ".ui-error-block"),
            "no class like .ui-error-block there",
        )

    def test_the_classes_are_those_inside_the_part_that_matches(self):
        page = Shows(
            matches={".dock": 1},
            lists={
                ".dock [class]": ["dock-action", "bar"],
                "[class]": ["action-sheet"],
            },
        )
        self.assertEqual(
            ui.reach(page, ".dock .action"),
            ".dock matches 1, .action inside it nothing; classes like .action there: dock-action",
        )

    def test_an_attribute_gets_the_values_it_has_there(self):
        page = Shows(
            lists={
                "[data-control]": [
                    "auth_back",
                    "auth_next",
                    "shop_open",
                    "cart",
                    "pay",
                    "help",
                    "menu",
                    "auth_back_shop_2",
                ]
            }
        )
        self.assertEqual(
            ui.reach(page, "[data-control=auth_back_shop]"),
            "data-control there: 'auth_back_shop_2', 'auth_back', 'auth_next', 'shop_open', 'cart', 'pay', 2 more",
        )
        self.assertEqual(
            ui.reach(page, 'button[data-control="x"]'),
            "data-control there: 'auth_back', 'auth_next', 'shop_open', 'cart', 'pay', 'help', 2 more",
        )
        self.assertEqual(
            ui.reach(Shows(), "[data-control=x]"), "nothing there has data-control"
        )

    def test_an_attribute_inside_a_part_that_matches(self):
        page = Shows(
            matches={"#dialog": 1}, lists={"[aria-label]": ["Close", "Order details"]}
        )
        self.assertEqual(
            ui.reach(page, '#dialog >> [aria-label="Top-up details"]'),
            "#dialog matches 1, [aria-label=\"Top-up details\"] inside it nothing; aria-label there: 'Order details', 'Close'",
        )

    def test_a_descendant_whose_class_is_not_set(self):
        page = Shows(
            matches={".dock": 1, ".dock .action": 3}, tag='<button class="action">'
        )
        self.assertEqual(
            ui.reach(page, ".dock .action.is-on"),
            '.dock .action is there without .is-on: <button class="action">',
        )

    def test_a_tag_alone_is_no_hint(self):
        self.assertEqual(
            ui.reach(Shows(matches={"section": 4}), "section.inspector"),
            "no class like .inspector there",
        )

    def test_a_selector_that_is_not_plain_css_gets_no_guess(self):
        self.assertEqual(
            ui.reach(
                Shows(matches={"[data-case=stepper]": 1}), "[data-case=stepper] input"
            ),
            "",
        )


class Sheets(unittest.TestCase):
    """R26: the pages of a sweep as one small picture, so a look at all of them costs one picture."""

    def shots(self, n):
        return [
            (f"/p{i} {w} light", w, pathlib.Path(f"/out/p{i}-{w}-light.png"))
            for i in range(n)
            for w in (390, 1280)
        ][:n]

    def test_one_page_needs_no_sheet(self):
        self.assertEqual(ui.sheets(self.shots(1)), [])
        self.assertEqual(ui.sheets([]), [])

    def test_a_few_pages_are_one_sheet_with_a_label_each(self):
        made = ui.sheets(self.shots(4))
        self.assertEqual([name for name, _ in made], ["sheet.jpg"])
        markup = made[0][1]
        self.assertEqual(markup.count("<img "), 4)
        self.assertIn("/p0 390 light", markup)
        self.assertIn('src="file:///out/p1-1280-light.png"', markup)

    def test_a_phone_page_is_drawn_narrower_than_a_desktop_page(self):
        markup = ui.sheets(self.shots(2))[0][1]
        widths = [int(w) for w in re.findall(r'width="(\d+)"', markup)]
        self.assertLess(widths[0], widths[1])
        self.assertLessEqual(max(widths), 400)

    def test_many_pages_are_split_and_numbered(self):
        made = ui.sheets(self.shots(30), per=12)
        self.assertEqual(
            [name for name, _ in made], ["sheet-1.jpg", "sheet-2.jpg", "sheet-3.jpg"]
        )
        self.assertEqual([markup.count("<img ") for _, markup in made], [12, 12, 6])

    def test_a_picture_of_unknown_width_is_sized_on_the_page(self):
        markup = ui.sheets(
            [
                ("a.png", None, pathlib.Path("/shots/a.png")),
                ("b.png", None, pathlib.Path("/shots/b.png")),
            ]
        )[0][1]
        self.assertEqual(markup.count("<img "), 2)
        self.assertNotIn("width=", markup)

    def test_the_pictures_of_a_folder_in_name_order_without_old_sheets(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in (
                "b.png",
                "a.PNG",
                "c.jpg",
                "notes.txt",
                "sheet.jpg",
                "sheet-2.jpg",
            ):
                pathlib.Path(folder, name).write_bytes(b"x")
            self.assertEqual(
                [label for label, _, _ in ui.pictures(pathlib.Path(folder))],
                ["a.PNG", "b.png", "c.jpg"],
            )

    def test_a_label_is_text_not_markup(self):
        markup = ui.sheets(
            [
                ("/a?x=<b> 390 light", 390, pathlib.Path("/out/a.png")),
                ("/b 390 light", 390, pathlib.Path("/out/b.png")),
            ]
        )[0][1]
        self.assertIn("&lt;b&gt;", markup)
        self.assertNotIn("<b>", markup)


class Served(unittest.TestCase):
    """The server of --serve answers a page that asks for many files at once."""

    def test_no_request_of_a_burst_is_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            pathlib.Path(folder, "index.html").write_text("<h1>x</h1>")
            server = ui.Static(
                ("127.0.0.1", 0), functools.partial(ui.Quiet, directory=folder)
            )
            threading.Thread(target=server.serve_forever, daemon=True).start()
            failed = []

            def get():
                try:
                    with socket.create_connection(
                        ("127.0.0.1", server.server_port), timeout=5
                    ) as client:
                        client.sendall(b"GET /index.html HTTP/1.0\r\n\r\n")
                        answer = b""
                        while chunk := client.recv(4096):
                            answer += chunk
                    if b"200 OK" not in answer:
                        failed.append("short answer")
                except OSError as error:
                    failed.append(type(error).__name__)

            try:
                for _ in range(20):
                    burst = [threading.Thread(target=get) for _ in range(24)]
                    for thread in burst:
                        thread.start()
                    for thread in burst:
                        thread.join()
            finally:
                server.shutdown()
                server.server_close()
            self.assertEqual(failed, [])


class Early(unittest.TestCase):
    """A call that cannot run says so before it waits for memory: the tool stands beside a `heavy` that only leaves a mark."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = pathlib.Path(self.folder.name)
        shutil.copy(BIN, self.root / "ui-check.py")
        (self.root / "heavy").write_text(
            "import pathlib, sys\npathlib.Path(__file__).with_name('waited').write_text('x')\nsys.exit(75)\n"
        )
        (self.root / "site").mkdir()
        (self.root / "site" / "index.html").write_text("<h1>x</h1>")
        (self.root / "empty").mkdir()

    def run_tool(self, *arguments):
        env = {key: value for key, value in os.environ.items() if key != "HEAVY_HELD"}
        done = subprocess.run(
            [sys.executable, str(self.root / "ui-check.py"), *arguments],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        return (
            done.returncode,
            done.stdout + done.stderr,
            (self.root / "waited").exists(),
        )

    def blocked(self, said, *arguments):
        code, text, waited = self.run_tool(*arguments)
        self.assertEqual((code, waited), (2, False), text)
        self.assertIn("blocked | " + said, text)
        self.assertNotIn("Traceback", text)

    def test_a_missing_cases_file(self):
        self.blocked(
            "cases: ",
            "--serve",
            str(self.root / "site"),
            "--cases",
            str(self.root / "none.json"),
        )

    def test_a_case_that_expects_nothing(self):
        (self.root / "cases.json").write_text(
            '[{"name": "a", "route": "/", "steps": [["click", "h1"]]}]'
        )
        self.blocked(
            "cases: a expects nothing",
            "--serve",
            str(self.root / "site"),
            "--cases",
            str(self.root / "cases.json"),
        )

    def test_only_names_nothing(self):
        self.blocked(
            "nothing to check",
            "--serve",
            str(self.root / "site"),
            "--routes",
            "/",
            "--only",
            "/other",
        )

    def test_a_served_folder_without_a_page(self):
        self.blocked(
            "no index.html", "--serve", str(self.root / "empty"), "--routes", "/"
        )

    def test_a_sheet_of_one_picture(self):
        (self.root / "empty" / "a.png").write_bytes(b"x")
        self.blocked("fewer than two pictures", "--sheet", str(self.root / "empty"))

    def test_a_width_that_is_no_number(self):
        self.blocked(
            "--widths",
            "--serve",
            str(self.root / "site"),
            "--routes",
            "/",
            "--widths",
            "phone",
        )

    def test_a_call_that_can_run_waits_for_its_turn(self):
        code, text, waited = self.run_tool(
            "--serve", str(self.root / "site"), "--routes", "/"
        )
        self.assertEqual((code, waited), (75, True), text)


class SameHidden(unittest.TestCase):
    def setUp(self):
        kept = ui.until
        ui.until = lambda read, seconds=0: read()
        self.addCleanup(lambda: setattr(ui, "until", kept))

    def test_an_element_without_a_box_is_left_out_and_counted(self):
        self.assertEqual(
            ui.same(Sizes([40], None, [40]), ".card", "height"),
            (True, "height equal (limit 4 px, 2 elements, 1 more not shown)"),
        )
        self.assertEqual(
            ui.same(Sizes(None, [40], [50], None), ".card", "height"),
            (
                False,
                "height 40 to 50, differs by 10 px (limit 4 px, 2 elements, 2 more not shown)",
            ),
        )

    def test_one_shown_element_is_no_verdict(self):
        with self.assertRaisesRegex(
            ui.CaseError,
            r"1 of the 3 elements that match .card is shown; same compares at least 2",
        ):
            ui.same(Sizes(None, [40], None), ".card", "height")

    def test_nothing_shown_fails(self):
        self.assertEqual(
            ui.same(Sizes(None, None), ".card", "height"),
            (False, "nothing of .card is shown: 2 found, hidden or without a size"),
        )

    def test_both_steps_ask_the_page_the_same_way_what_is_shown(self):
        for script in (ui.SAME_JS, ui.WHOLE_JS):
            self.assertIn(
                "if (!" + ui.SHOWN_JS + ") return null;", script.split("\n")[1]
            )
        for part in (
            "getClientRects().length",
            "checkVisibilityCSS: true",
            "visibilityProperty: true",
        ):
            self.assertIn(part, ui.SHOWN_JS)


class Seen:
    """A page whose elements answer the whole step: None is not shown, '' is whole, a text is what is wrong."""

    def __init__(self, *found):
        self.found = list(found)

    def locator(self, _):
        return self

    def count(self):
        return len(self.found)

    def evaluate_all(self, _):
        return self.found


class WholeVerdict(unittest.TestCase):
    def setUp(self):
        kept = ui.until
        ui.until = lambda read, seconds=0: read()
        self.addCleanup(lambda: setattr(ui, "until", kept))

    def test_all_whole(self):
        self.assertEqual(ui.whole(Seen("", ""), ".card"), (True, "2 seen whole"))

    def test_hidden_ones_are_left_out_and_counted(self):
        self.assertEqual(
            ui.whole(Seen("", None, None), ".card"),
            (True, "1 seen whole, 2 more not shown"),
        )

    def test_nothing_shown_fails(self):
        self.assertEqual(
            ui.whole(Seen(None, None), ".card"),
            (False, "nothing of .card is shown: 2 found, hidden or without a size"),
        )

    def test_a_fault_fails_with_what_is_wrong(self):
        self.assertEqual(
            ui.whole(Seen("", "button.a: cut", None), ".card"), (False, "button.a: cut")
        )

    def test_three_faults_are_printed_and_the_rest_counted(self):
        self.assertEqual(ui.whole(Seen("a", "b", "c"), ".card"), (False, "a | b | c"))
        self.assertEqual(
            ui.whole(Seen("a", "b", "c", "d", "", "e"), ".card"),
            (False, "a | b | c | and 2 more"),
        )
        self.assertEqual(
            ui.whole(Seen("a", "b", "c", "d"), ".card"),
            (False, "a | b | c | and 1 more"),
        )

    def test_nothing_matches(self):
        with self.assertRaisesRegex(
            ui.Missing,
            "nothing matches .card: missing on the page, or a wrong selector",
        ):
            ui.whole(Seen(), ".card")


class Twins:
    """A page on which a selector matches this many elements, some of them shown."""

    def __init__(self, found, shown, breaks=False):
        self.found, self.shown, self.breaks = found, shown, breaks

    def locator(self, _):
        return self

    def count(self):
        return self.found

    def filter(self, visible):
        if self.breaks:
            raise ui.Error("the page is gone")
        return Twins(self.shown if visible else self.found - self.shown, self.shown)


class SeveralMatch(unittest.TestCase):
    """What a step says when its selector matches more than the one element it acts on."""

    def setUp(self):
        kept = ui.until
        ui.until = lambda read, seconds=0: read()
        self.addCleanup(lambda: setattr(ui, "until", kept))

    def says(self, page):
        with self.assertRaises(ui.CaseError) as caught:
            ui.one(page, ".nav a")
        return str(caught.exception)

    def test_all_shown_pick_one_by_place(self):
        self.assertEqual(
            self.says(Twins(2, 2)), "2 elements match .nav a; add ' >> nth=0'"
        )

    def test_one_shown_among_hidden_twins_is_picked_by_being_shown(self):
        self.assertEqual(
            self.says(Twins(2, 1)),
            "2 elements match .nav a, 1 of them shown; add ' >> visible=true'",
        )

    def test_some_shown_pick_among_the_shown(self):
        self.assertEqual(
            self.says(Twins(5, 3)),
            "5 elements match .nav a, 3 of them shown; add ' >> visible=true >> nth=0'",
        )

    def test_none_shown_or_a_page_that_cannot_say_keeps_the_plain_advice(self):
        self.assertEqual(
            self.says(Twins(3, 0)), "3 elements match .nav a; add ' >> nth=0'"
        )
        self.assertEqual(
            self.says(Twins(3, 1, breaks=True)),
            "3 elements match .nav a; add ' >> nth=0'",
        )

    def test_one_match_is_the_element(self):
        page = Twins(1, 1)
        self.assertIs(ui.one(page, ".nav a"), page)

    def test_a_count_says_how_many_of_the_found_are_shown(self):
        self.assertEqual(ui.expect(Twins(3, 3), ".card", "count=3"), (True, "3 found"))
        self.assertEqual(
            ui.expect(Twins(4, 3), ".card", "count=3"),
            (False, "4 found, 3 of them shown"),
        )
        self.assertEqual(
            ui.expect(Twins(4, 3), ".card", "count=4"),
            (True, "4 found, 3 of them shown"),
        )
        self.assertEqual(ui.expect(Twins(0, 0), ".card", "count=0"), (True, "0 found"))
        self.assertEqual(
            ui.expect(Twins(2, 1, breaks=True), ".card", "count=1"), (False, "2 found")
        )


class Under:
    """An element that lies under another one: a plain click is refused, a forced one lands on what is on top."""

    def __init__(self, same_control, on_top='<span class="box"></span>'):
        self.same_control, self.on_top, self.calls = same_control, on_top, []

    def locator(self, _):
        return self

    def count(self):
        return 1

    def evaluate(self, script):
        self.calls.append("asked" if script == ui.THROUGH_JS else "other script")
        return self.same_control

    def act(self, verb, timeout, force=False):
        self.calls.append(f"{verb} forced" if force else verb)
        if not force:
            raise ui.Error(
                f"Timeout 3000ms exceeded.\n  - {self.on_top} intercepts pointer events\n  - retrying"
            )

    click = lambda self, **how: self.act("click", **how)
    tap = lambda self, **how: self.act("tap", **how)
    hover = lambda self, **how: self.act("hover", **how)


class OneControl(unittest.TestCase):
    """A box drawn over its own checkbox, a radio laid over its own text: a person's click works, so the step's must."""

    def setUp(self):
        kept = ui.until
        ui.until = lambda read, seconds=0: read()
        self.addCleanup(lambda: setattr(ui, "until", kept))

    def test_a_click_goes_through_a_part_of_the_same_labelled_control(self):
        for verb in ("click", "tap", "hover"):
            page = Under(True)
            self.assertEqual(
                ui.step(page, [verb, "#agree"]),
                (True, "through a part of its own labelled control"),
            )
            self.assertEqual(page.calls, [verb, "asked", f"{verb} forced"])

    def test_anything_else_on_top_still_fails_and_is_named(self):
        page = Under(False, '<div class="veil"></div>')
        self.assertEqual(
            ui.step(page, ["click", "#veiled"]),
            (False, '<div class="veil"></div> intercepts pointer events'),
        )
        self.assertEqual(page.calls, ["click", "asked"])

    def test_an_action_refused_for_another_reason_is_not_forced(self):
        page = Under(True)
        page.act = lambda verb, timeout, force=False: (_ for _ in ()).throw(
            ui.Error("Timeout 3000ms exceeded.\n  - element is not enabled\n")
        )
        self.assertEqual(
            ui.step(page, ["click", "#agree"]),
            (False, "the element cannot be used, it is not enabled"),
        )
        self.assertEqual(page.calls, [])

    def test_whole_counts_a_layer_that_paints_with_pointer_events_none(self):
        for part in (
            "getComputedStyle(layer).pointerEvents !== 'none'",
            "layer.style.setProperty('pointer-events', 'auto', 'important')",
            "parseFloat(getComputedStyle(up).opacity)",
            "/^(IMG|CANVAS|VIDEO|SVG)$/i.test(layer.tagName)",
            "try {",
            "} finally {",
        ):
            self.assertIn(part, ui.WHOLE_JS)

    def test_help_says_inert_is_counted_and_a_no_click_layer_that_paints_is_seen(self):
        self.assertRegex(ui.__doc__, r"(?m)^.*disabled counts inert.*$")
        self.assertRegex(
            ui.__doc__,
            r"(?m)^.*whole counts a layer that paints even when it takes no clicks.*$",
        )

    def test_the_page_is_asked_about_labels_the_same_way_for_a_click_and_for_whole(
        self,
    ):
        self.assertIn("(" + ui.CONTROL_JS + ")(element, top)", ui.THROUGH_JS)
        self.assertIn("const control = " + ui.CONTROL_JS + ";", ui.WHOLE_JS)
        self.assertIn("!holds(top, element) && !control(element, top)", ui.WHOLE_JS)
        for part in (
            "closest('label')",
            "label(a) === label(b)",
            "labels(a).some(l => l.contains(b))",
            "labels(b).some(l => l.contains(a))",
        ):
            self.assertIn(part, ui.CONTROL_JS)


class Acts:
    """A page with one element: it notes what a step does with it and answers what an expectation asks."""

    def __init__(
        self,
        found=1,
        shown=1,
        visible=True,
        disabled=False,
        text="",
        attrs=None,
        focused=True,
        box=None,
        fails=None,
        inert=False,
    ):
        self.found, self.shown, self.visible, self.disabled, self.text = (
            found,
            shown,
            visible,
            disabled,
            text,
        )
        self.inert = inert
        self.attrs, self.focused, self.box, self.fails, self.did = (
            attrs or {},
            focused,
            box,
            fails,
            [],
        )
        self.keyboard = self.mouse = self

    def locator(self, selector):
        self.did.append(("find", selector))
        return self

    def count(self):
        return self.found

    def filter(self, visible):
        return Acts(found=self.shown if visible else self.found - self.shown)

    def note(self, *what):
        self.did.append(what)
        if self.fails:
            raise ui.Error(self.fails)

    press = lambda self, key: self.note("press", key)
    fill = lambda self, text, timeout: self.note("fill", text, timeout)
    focus = lambda self, timeout: self.note("focus", timeout)
    click = lambda self, timeout: self.note("click", timeout)
    hover = lambda self, timeout: self.note("hover", timeout)
    tap = lambda self, timeout: self.note("tap", timeout)
    select_option = lambda self, option, timeout: self.note("select", option, timeout)
    scroll_into_view_if_needed = lambda self, timeout: self.note("scroll", timeout)
    bounding_box = lambda self: self.box
    move = lambda self, x, y, steps=None: self.note("move", x, y, steps)
    down = lambda self: self.note("down")
    up = lambda self: self.note("up")
    wait_for_timeout = lambda self, ms: self.note("wait", ms)
    set_viewport_size = lambda self, size: self.note("size", size)
    is_visible = lambda self: self.visible
    is_disabled = lambda self: self.disabled
    inner_text = lambda self: self.text
    get_attribute = lambda self, name: self.attrs.get(name)
    evaluate_all = lambda self, script, *more: []
    first = property(lambda self: self)

    def evaluate(self, script):
        if script == "e => e === document.activeElement":
            return self.focused
        if script == ui.INERT_JS:
            return self.inert
        return '<input id="amount">'


class Waits(unittest.TestCase):
    def setUp(self):
        kept = ui.until
        ui.until = lambda read, seconds=0: read()
        self.addCleanup(lambda: setattr(ui, "until", kept))


class EveryVerb(Waits):
    """What each verb of a step does with the page, and what comes back."""

    def test_press_goes_to_the_keyboard(self):
        page = Acts()
        self.assertEqual(ui.step(page, ["press", "Escape"]), (True, ""))
        self.assertEqual(page.did, [("press", "Escape")])

    def test_fill_focus_and_scroll_act_on_the_one_element_within_the_step_time(self):
        for parts, did in (
            (["fill", "#a", "12.50"], ("fill", "12.50", 3000)),
            (["focus", "#a"], ("focus", 3000)),
            (["scroll", "#a"], ("scroll", 3000)),
        ):
            page = Acts()
            self.assertEqual(ui.step(page, parts), (True, ""))
            self.assertEqual(page.did, [("find", "#a"), did])

    def test_click_hover_and_tap_act_on_the_one_element(self):
        for verb in ("click", "hover", "tap"):
            page = Acts()
            self.assertEqual(ui.step(page, [verb, "#a"]), (True, ""))
            self.assertEqual(page.did, [("find", "#a"), (verb, 3000)])
        with self.assertRaisesRegex(ui.CaseError, "tap needs a width below 600"):
            ui.step(
                Acts(
                    fails="Locator.tap: The page does not support tap. Use hasTouch context option"
                ),
                ["tap", "#a"],
            )
        self.assertEqual(
            ui.step(
                Acts(fails="Timeout 3000ms exceeded. " + "z" * 200), ["click", "#a"]
            ),
            (
                False,
                "the element cannot be used: Timeout 3000ms exceeded. " + "z" * 125,
            ),
        )

    def test_select_picks_an_option_and_says_when_there_is_none(self):
        page = Acts()
        self.assertEqual(ui.step(page, ["select", "#colour", "Blue"]), (True, ""))
        self.assertEqual(page.did, [("find", "#colour"), ("select", "Blue", 3000)])
        page = Acts(fails="Timeout 3000ms exceeded. " + "x" * 200)
        ok, seen = ui.step(page, ["select", "#colour", "Blue"])
        self.assertEqual(
            (ok, seen),
            (
                False,
                "#colour has no option Blue, or it is no <select>: Timeout 3000ms exceeded. "
                + "x" * 95,
            ),
        )

    def test_drag_moves_from_the_middle_of_the_element_by_the_asked_distance(self):
        page = Acts(box={"x": 10, "y": 20, "width": 100, "height": 40})
        self.assertEqual(ui.step(page, ["drag", "#knob", "30", "-5"]), (True, ""))
        self.assertEqual(
            page.did,
            [
                ("find", "#knob"),
                ("scroll", 3000),
                ("move", 60.0, 40.0, None),
                ("down",),
                ("move", 90.0, 35.0, 8),
                ("up",),
            ],
        )

    def test_wait_is_capped_and_size_sets_the_viewport(self):
        for asked, waited in (("500", 500), ("2000", 2000), ("9000", 2000)):
            page = Acts()
            self.assertEqual(ui.step(page, ["wait", asked]), (True, ""))
            self.assertEqual(page.did, [("wait", waited)])
        page = Acts()
        self.assertEqual(ui.step(page, ["size", "390", "844"]), (True, ""))
        self.assertEqual(page.did, [("size", {"width": 390, "height": 844})])

    def test_expect_same_and_whole_hand_on_their_parts(self):
        page = Acts()
        self.assertEqual(ui.step(page, ["expect", "#a", "visible"]), (True, "visible"))
        self.assertEqual(page.did, [("find", "#a")])
        self.assertEqual(
            ui.step(Acts(visible=False), ["expect", "#a", "visible"]), (False, "hidden")
        )
        rows = Acts(found=2)
        rows.evaluate_all = lambda script, names=None: (
            [[40], [49]] if names else ["", ""]
        )
        self.assertEqual(
            ui.step(rows, ["same", ".card", "height", "10", "a fifth part"]),
            (True, "height 40 to 49, differs by 9 px (limit 10 px, 2 elements)"),
        )
        self.assertEqual(ui.step(rows, ["whole", ".card"]), (True, "2 seen whole"))

    def test_a_step_that_is_not_one_is_a_mistake_in_the_case(self):
        for parts, says in (
            (["jump", "#a"], "unknown step jump"),
            (["fill", "#a"], "malformed step: "),
            ([], "malformed step: "),
            (["wait", "long"], "malformed step: "),
            (["size", "390"], "malformed step: "),
        ):
            with self.assertRaisesRegex(ui.CaseError, says):
                ui.step(Acts(), parts)

    def test_a_missing_element_fails_and_a_stuck_one_says_its_state(self):
        ok, seen = ui.step(Acts(found=0), ["fill", "#a", "1"])
        self.assertIs(ok, False)
        self.assertIsInstance(seen, ui.Missing)
        self.assertTrue(str(seen).startswith("nothing matches #a: "), seen)
        log = 'Timeout 3000ms exceeded.\n  - locator resolved to <input id="a" hidden>\n  - element is not visible\n  - retrying'
        self.assertEqual(
            ui.step(Acts(fails=log), ["fill", "#a", "1"]),
            (
                False,
                'the element cannot be used, it is not visible: <input id="a" hidden>',
            ),
        )
        with self.assertRaises(ui.CaseError) as caught:
            ui.step(Acts(fails="Protocol error " + "y" * 300), ["fill", "#a", "1"])
        self.assertEqual(str(caught.exception), "Protocol error " + "y" * 185)


class EveryExpectation(Waits):
    """What each expectation asks of the element and what it prints."""

    def test_hidden_counts_the_shown_ones_and_holds_for_nothing(self):
        self.assertEqual(
            ui.expect(Acts(found=2, shown=0), ".toast", "hidden"), (True, "0 visible")
        )
        self.assertEqual(
            ui.expect(Acts(found=2, shown=1), ".toast", "hidden"), (False, "1 visible")
        )
        self.assertEqual(
            ui.expect(Acts(found=0, shown=0), ".toast", "hidden"), (True, "0 visible")
        )

    def test_disabled_and_enabled(self):
        self.assertEqual(
            ui.expect(Acts(disabled=True), "#send", "disabled"), (True, "disabled")
        )
        self.assertEqual(
            ui.expect(Acts(disabled=False), "#send", "disabled"), (False, "enabled")
        )
        self.assertEqual(
            ui.expect(Acts(disabled=False), "#send", "enabled"), (True, "enabled")
        )
        self.assertEqual(
            ui.expect(Acts(disabled=True), "#send", "enabled"), (False, "disabled")
        )

    def test_disabled_counts_inert_on_the_control_or_above_it(self):
        self.assertEqual(
            ui.expect(Acts(disabled=False, inert=True), "#send", "disabled"),
            (True, "disabled"),
        )
        self.assertEqual(
            ui.expect(Acts(disabled=False, inert=True), "#send", "enabled"),
            (False, "disabled"),
        )
        self.assertEqual(
            ui.expect(Acts(disabled=False, inert=False), "#send", "enabled"),
            (True, "enabled"),
        )

    def test_inert_is_looked_for_through_parents_and_shadow_hosts(self):
        self.assertIn("node.parentNode || node.host", ui.INERT_JS)
        self.assertIn("hasAttribute('inert')", ui.INERT_JS)

    def test_focused_prints_the_element_that_has_the_focus(self):
        self.assertEqual(
            ui.expect(Acts(focused=True), "#amount", "focused"),
            (True, '<input id="amount">'),
        )
        self.assertEqual(
            ui.expect(Acts(focused=False), "#send", "focused"),
            (False, '<input id="amount">'),
        )

    def test_text_is_a_part_or_a_regex_and_prints_what_is_there(self):
        page = Acts(text="Balance 50.00")
        self.assertEqual(
            ui.expect(page, "#row", "text=ance 50"), (True, "Balance 50.00")
        )
        self.assertEqual(
            ui.expect(page, "#row", "text=balance"), (False, "Balance 50.00")
        )
        self.assertEqual(
            ui.expect(page, "#row", r"text=/^Balance \d+\.\d\d$/"),
            (True, "Balance 50.00"),
        )
        self.assertEqual(
            ui.expect(page, "#row", "text=/balance/"), (False, "Balance 50.00")
        )
        self.assertEqual(
            ui.expect(page, "#row", "text=/balance/i"), (True, "Balance 50.00")
        )
        self.assertEqual(
            ui.expect(Acts(text="a" * 200), "#row", "text=b"), (False, "a" * 120)
        )
        with self.assertRaisesRegex(ui.CaseError, r"bad regex in text=/\(/: "):
            ui.expect(page, "#row", "text=/(/")

    def test_an_attribute_is_compared_whole_and_may_hold_an_equals_sign(self):
        page = Acts(attrs={"href": "/a?b=c", "aria-busy": "true"})
        self.assertEqual(
            ui.expect(page, "a", "attr:href=/a?b=c"), (True, "href=/a?b=c")
        )
        self.assertEqual(
            ui.expect(page, "a", "attr:aria-busy=false"), (False, "aria-busy=true")
        )
        self.assertEqual(ui.expect(page, "a", "attr:title=x"), (False, "title=None"))

    def test_anything_else_is_a_mistake_in_the_case(self):
        for want in ("shown", "attr:href", "count"):
            with self.assertRaisesRegex(ui.CaseError, f"unknown expectation {want}"):
                ui.expect(Acts(), "#a", want)


class Body:
    """A page that takes an expression, and refuses statements the way a browser does."""

    def __init__(self, value, refuses="Illegal return statement"):
        self.value, self.refuses, self.asked = value, refuses, []

    def evaluate(self, script):
        self.asked.append(script)
        if not script.startswith("(async () => {"):
            raise ui.Error(
                f"Page.evaluate: SyntaxError: {self.refuses}\n    at eval (<anonymous>)"
            )
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class StatementsThatReturn(unittest.TestCase):
    """The help says `return [ok, seen]`, so a case may hold statements that end in a return."""

    def test_they_run_as_the_body_of_a_function(self):
        page = Body([True, "3 rows"])
        self.assertEqual(
            ui.ask(page, "const n = 3; return [n === 3, n + ' rows']"), (True, "3 rows")
        )
        self.assertEqual(
            page.asked,
            [
                "const n = 3; return [n === 3, n + ' rows']",
                "(async () => {\nconst n = 3; return [n === 3, n + ' rows']\n})()",
            ],
        )

    def test_so_does_a_body_that_awaits(self):
        page = Body(
            [False, "status 500"],
            refuses="await is only valid in async functions and the top level bodies of modules",
        )
        self.assertEqual(
            ui.ask(
                page, "const r = await fetch('/x'); return [r.ok, 'status ' + r.status]"
            ),
            (False, "status 500"),
        )

    def test_what_the_body_throws_is_what_was_seen(self):
        page = Body(ui.Error("Page.evaluate: Error: no #nope on the page\n    at eval"))
        self.assertEqual(
            ui.ask(page, "throw new Error('no #nope on the page'); return true"),
            (False, "no #nope on the page"),
        )

    def test_any_other_syntax_error_stays_a_mistake_in_the_case(self):
        page = Body(True, refuses="Unexpected token '}'")
        with self.assertRaisesRegex(ui.Error, "Unexpected token"):
            ui.ask(page, "[1, 2}")
        self.assertEqual(page.asked, ["[1, 2}"])
        broken = Body(ui.Error("Page.evaluate: SyntaxError: Unexpected token '}'"))
        with self.assertRaisesRegex(ui.Error, "Unexpected token"):
            ui.ask(broken, "return [1, 2")
        self.assertEqual(len(broken.asked), 2)


class HowFar(unittest.TestCase):
    """How far a chain that matches nothing gets: the longest part that matches is named, once."""

    def test_the_longest_chain_that_matches_is_named_once(self):
        page = Shows("Pay", {"#dialog": 1, "#dialog >> .row": 2})
        self.assertEqual(
            ui.reach(page, "#dialog >> .row >> text=Refund"),
            "#dialog >> .row matches 2, text=Refund inside it nothing; no text like it there",
        )

    def test_a_chain_whose_first_part_is_missing_says_so(self):
        self.assertEqual(
            ui.reach(Shows("Pay"), "#dialog >> .row >> text=Pay now"),
            "#dialog matches nothing",
        )

    def test_a_role_with_a_name_gets_the_names_that_role_has_there(self):
        page = Shows(lists={"role=button": ["Cancel", "Send"]})
        self.assertEqual(
            ui.reach(page, 'role=button[name="Save"]'),
            "button names there: 'Cancel', 'Send'",
        )

    def test_a_role_nothing_there_has_says_none(self):
        self.assertEqual(
            ui.reach(Shows(), 'role=button[name="Save"]'), "button names there: none"
        )

    def test_the_last_role_of_a_chain_is_the_one_named(self):
        page = Shows(
            matches={'role=dialog[name="Pay"]': 1},
            lists={'role=dialog[name="Pay"] >> role=button': ["Close"]},
        )
        self.assertEqual(
            ui.reach(page, 'role=dialog[name="Pay"] >> role=button[name="Save"]'),
            'role=dialog[name="Pay"] matches 1, role=button[name="Save"] inside it nothing; button names there: \'Close\'',
        )


class PartOfPlainCss(unittest.TestCase):
    """Plain css that matches nothing: the longest head that matches, and the part of a compound that is there."""

    def test_the_longest_head_that_matches_is_named(self):
        page = Shows(matches={".a": 1, ".a .b": 2}, lists={".a .b [class]": ["row"]})
        self.assertEqual(
            ui.reach(page, ".a .b .c"),
            ".a .b matches 2, .c inside it nothing; no class like .c there",
        )

    def test_a_head_that_matches_nothing_is_cut_further(self):
        page = Shows(matches={".a": 1}, lists={".a [class]": ["row"]})
        self.assertEqual(
            ui.reach(page, ".a .b .c"),
            ".a matches 1, .b inside it nothing; no class like .b there",
        )

    def test_a_compound_names_its_longest_part_that_is_there(self):
        page = Shows(
            matches={"button.primary": 1, ".primary": 3}, tag='<button class="primary">'
        )
        self.assertEqual(
            ui.reach(page, "button.primary.big"),
            'button.primary is there without .big: <button class="primary">',
        )

    def test_a_class_alone_is_tried_when_the_tag_is_another(self):
        page = Shows(matches={".primary": 1}, tag='<a class="primary">')
        self.assertEqual(
            ui.reach(page, "button.primary.big"),
            '.primary is there without button.big: <a class="primary">',
        )

    def test_the_first_class_alone_is_tried_too(self):
        page = Shows(matches={".card": 2}, tag='<li class="card">')
        self.assertEqual(
            ui.reach(page, ".card.is-open.big"),
            '.card is there without .is-open.big: <li class="card">',
        )

    def test_a_class_that_is_there_deeper_is_not_called_missing(self):
        page = Shows(matches={".a": 1}, lists={".a [class]": ["big", "row"]})
        self.assertEqual(
            ui.reach(page, ".a > .big"), ".a matches 1, > .big inside it nothing"
        )


class NothingThere(unittest.TestCase):
    def setUp(self):
        kept = ui.until
        ui.until = lambda read, seconds=0: read()
        self.addCleanup(lambda: setattr(ui, "until", kept))

    def test_without_a_hint_the_step_says_missing_or_a_wrong_selector(self):
        with self.assertRaises(ui.Missing) as caught:
            ui.one(Shows(), "#pay")
        self.assertEqual(
            str(caught.exception),
            "nothing matches #pay: missing on the page, or a wrong selector",
        )

    def test_with_a_hint_the_step_says_the_hint(self):
        with self.assertRaises(ui.Missing) as caught:
            ui.one(Shows("Pay now"), "text=Pay later")
        self.assertEqual(
            str(caught.exception),
            "nothing matches text=Pay later: closest text there: 'Pay now'",
        )

    def test_equal_sizes_pass_under_the_smallest_limit(self):
        self.assertEqual(
            ui.same(Sizes([36], [36]), ".b", "height", 1),
            (True, "height equal (limit 1 px, 2 elements)"),
        )

    def test_one_element_alone_can_be_seen_whole(self):
        self.assertEqual(ui.whole(Seen(""), ".card"), (True, "1 seen whole"))


class Broken:
    """A page on which the browser refuses a selector with this text."""

    def __init__(self, says):
        self.says = says

    def locator(self, _):
        return self

    def count(self):
        raise ui.Error(self.says)


class LongTextIsCut(unittest.TestCase):
    """What a result line quotes from the browser stays short: a results file is read by an agent."""

    def setUp(self):
        kept = ui.until
        ui.until = lambda read, seconds=0: read()
        self.addCleanup(lambda: setattr(ui, "until", kept))

    def test_a_bad_selector_keeps_120_characters_of_the_browser_error(self):
        page = Broken("x" * 119 + "YZ")
        for ask in (
            lambda: ui.one(page, "a["),
            lambda: ui.whole(page, "a["),
            lambda: ui.same(page, "a[", "height"),
        ):
            with self.assertRaises(ui.CaseError) as caught:
                ask()
            self.assertEqual(
                str(caught.exception), "bad selector a[: " + "x" * 119 + "Y"
            )

    def test_an_element_that_cannot_be_used_keeps_140_characters_of_its_tag(self):
        tag = "<button " + "x" * 131 + "YZ>"
        error = ui.Error(
            f"Timeout 3000ms exceeded.\n  - locator resolved to {tag}\n  - element is not enabled"
        )
        self.assertEqual(
            ui.stuck(error),
            "the element cannot be used, it is not enabled: <button " + "x" * 131 + "Y",
        )

    def test_what_lies_on_top_keeps_200_characters(self):
        page = Under(False, '<div class="' + "v" * 187 + 'YZ"></div>')
        self.assertEqual(
            ui.step(page, ["click", "#veiled"]),
            (False, '<div class="' + "v" * 187 + "Y"),
        )


class SheetsOfASweep(unittest.TestCase):
    """The pictures of a sweep, 12 to a sheet; each sheet has its own file name."""

    shots = staticmethod(
        lambda count, width=390: [
            (f"/p{n} {width} light", width, pathlib.Path(f"/out/p{n}.png"))
            for n in range(count)
        ]
    )

    def test_twelve_pages_are_one_sheet(self):
        made = ui.sheets(self.shots(12))
        self.assertEqual([name for name, _ in made], ["sheet.jpg"])
        self.assertEqual(made[0][1].count("<figure>"), 12)

    def test_thirteen_pages_are_two_sheets_with_two_names(self):
        made = ui.sheets(self.shots(13))
        self.assertEqual(
            [(name, markup.count("<figure>")) for name, markup in made],
            [("sheet-1.jpg", 12), ("sheet-2.jpg", 1)],
        )

    def test_a_picture_is_drawn_at_a_sixth_of_its_width_plus_160_and_no_wider_than_400(
        self,
    ):
        for width, drawn in ((390, 225), (1280, 373), (1440, 400), (2560, 400)):
            self.assertEqual(
                ui.sheets(self.shots(2, width))[0][1].count(f' width="{drawn}"'),
                2,
                width,
            )


class DragUnder(Waits):
    """A drag starts where the pointer goes down: on the element, not on what lies over it."""

    box = {"x": 10, "y": 20, "width": 100, "height": 40}

    def test_a_drag_asks_the_page_whether_the_middle_of_the_element_is_clear(self):
        page, asked = Acts(box=self.box), []
        page.evaluate = lambda script: asked.append(script) or True
        self.assertEqual(ui.step(page, ["drag", "#knob", "30", "-5"]), (True, ""))
        self.assertEqual(asked, [ui.CLEAR_JS])

    def test_an_element_that_stays_under_something_is_not_dragged(self):
        page = Acts(box=self.box)
        page.evaluate = lambda script: False
        self.assertEqual(
            ui.step(page, ["drag", "#knob", "30", "-5"]),
            (
                False,
                "the middle of the element lies under something else, a drag would take that",
            ),
        )
        self.assertEqual(page.did, [("find", "#knob"), ("scroll", 3000)])


if __name__ == "__main__":
    unittest.main()
