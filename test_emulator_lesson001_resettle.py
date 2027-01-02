"""Lesson 001 emulator smoke: closed dialogs and settling again after a scroll.

Covers remaining test-only gaps reported by Muskegon on 1 January 2027.
Offline tests using the saved UI fixture; no emulator is run. 144 HOLD.
"""
import contextlib
import io
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import test_emulator_lesson001_settle as base

smoke = base.smoke


class _ScrollingScreen(base._Screen):
    def __init__(self, before, after):
        super().__init__(before)
        self.after = after
        self.scrolls = 0
        self.post_scroll_reads = 0

    def hierarchy(self):
        if self.scrolls:
            root = self.after[min(self.post_scroll_reads, len(self.after) - 1)]
            self.post_scroll_reads += 1
            self.reads += 1
            return root
        return super().hierarchy()

    def adb(self, *args, **kwargs):
        if args[:3] == ("shell", "input", "swipe"):
            self.scrolls += 1
            return ""
        return super().adb(*args, **kwargs)


class ResettleTest(unittest.TestCase):
    def setUp(self):
        for patcher in (
            mock.patch.object(smoke, "time", base.submitted._Clock()),
            mock.patch.object(smoke, "hierarchy"),
            mock.patch.object(smoke, "adb"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def screen(self, screen):
        smoke.hierarchy = screen.hierarchy
        smoke.adb = screen.adb
        return screen

    def call(self, kind):
        with contextlib.redirect_stdout(io.StringIO()):
            if kind == "enabled":
                return smoke.tap_lesson_control(smoke.LESSON_SAVE_BUTTON, "Save", swipes=1)
            if kind == "disabled":
                return smoke.tap_disabled_lesson_control(smoke.LESSON_SAVE_BUTTON, "disabled Save", swipes=1)
            return smoke.focus_lesson_explanation_box(swipes=1)

    def frame(self, kind, dy):
        if kind == "box":
            return base.box_shifted(dy)
        return base.shifted(dy, enabled=(kind == "enabled"))

    def clipped(self, kind):
        return self.frame(kind, 200 if kind == "box" else 120)

    def assert_finished(self, kind, screen, result, final):
        self.assertEqual(screen.scrolls, 1)
        self.assertEqual(screen.post_scroll_reads, 3, "after scrolling, two consecutive dumps must agree")
        if kind == "enabled":
            self.assertEqual(screen.taps, [base.SAVE_TAP])
        elif kind == "disabled":
            self.assertEqual(screen.taps, [base.DISABLED_SAVE_TAP])
            self.assertIs(result, final)
        else:
            self.assertEqual(screen.taps, [])
            self.assertIs(result["field_node"], smoke.lesson_view(final)["field_node"])

    def check_moving_after_scroll(self, kind):
        clipped = self.clipped(kind)
        moving = self.frame(kind, -40)
        final = self.frame(kind, 0)
        screen = self.screen(_ScrollingScreen([clipped, clipped], [moving, final, final]))
        result = self.call(kind)
        self.assert_finished(kind, screen, result, final)

    def check_never_settles_after_scroll(self, kind):
        clipped = self.clipped(kind)
        moving = [self.frame(kind, -10 - 10 * (i % 2)) for i in range(7)]
        screen = self.screen(_ScrollingScreen([clipped, clipped], moving))
        with self.assertRaisesRegex(AssertionError, "never settled.*nothing tapped"):
            self.call(kind)
        self.assertEqual(screen.scrolls, 1)
        self.assertEqual(screen.post_scroll_reads, 7)
        self.assertEqual(screen.taps, [])

    def test_enabled_tap_waits_for_layout_to_settle_after_scroll(self):
        self.check_moving_after_scroll("enabled")

    def test_disabled_tap_waits_for_layout_to_settle_after_scroll(self):
        self.check_moving_after_scroll("disabled")

    def test_explanation_box_waits_for_layout_to_settle_after_scroll(self):
        self.check_moving_after_scroll("box")

    def test_enabled_tap_stops_if_layout_never_settles_after_scroll(self):
        self.check_never_settles_after_scroll("enabled")

    def test_disabled_tap_stops_if_layout_never_settles_after_scroll(self):
        self.check_never_settles_after_scroll("disabled")

    def test_explanation_box_stops_if_layout_never_settles_after_scroll(self):
        self.check_never_settles_after_scroll("box")

    def test_two_closed_dialog_dumps_stop_every_caller_without_tapping_or_scrolling(self):
        for kind in ("enabled", "disabled", "box"):
            with self.subTest(caller=kind):
                first, second = ET.Element("hierarchy"), ET.Element("hierarchy")
                screen = self.screen(_ScrollingScreen([first, second], [self.frame(kind, 0)]))
                with self.assertRaisesRegex(AssertionError, "Lesson 001 closed unexpectedly"):
                    self.call(kind)
                self.assertEqual(screen.reads, 2)
                self.assertEqual(screen.scrolls, 0)
                self.assertEqual(screen.taps, [])

    def test_dialog_closed_after_scroll_stops_every_caller_without_tapping(self):
        for kind in ("enabled", "disabled", "box"):
            with self.subTest(caller=kind):
                clipped = self.clipped(kind)
                screen = self.screen(_ScrollingScreen(
                    [clipped, clipped], [ET.Element("hierarchy"), ET.Element("hierarchy")]))
                with self.assertRaisesRegex(AssertionError, "Lesson 001 closed unexpectedly"):
                    self.call(kind)
                self.assertEqual(screen.scrolls, 1)
                self.assertEqual(screen.post_scroll_reads, 2)
                self.assertEqual(screen.taps, [])

    def test_settle_returns_the_second_of_two_closed_dialog_dumps(self):
        first, second = ET.Element("hierarchy"), ET.Element("hierarchy")
        screen = self.screen(base._Screen([first, second]))
        self.assertIs(smoke.settled_lesson_hierarchy(), second)
        self.assertEqual(screen.reads, 2)


if __name__ == "__main__":
    unittest.main()
