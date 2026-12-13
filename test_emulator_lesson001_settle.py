"""EMU-06 settle check for the Lesson 001 emulator steps: tests that need no emulator.

The smoke script must not tap from a UI dump taken while the lesson is still scrolling or laying out. It waits for two
consecutive dumps that agree on every lesson node's label, bounds, enabled and clickable values, and chooses and taps
from that settled snapshot; a layout that never settles stops the smoke WITHOUT a tap. A snapshot the caller hands to
tap_disabled_lesson_control (the negative tap that must share the checker's snapshot) is NOT re-read.

The geometry is the real PR #139 CI capture emu06_save_1px_overhang.xml (Save at [183,1480][670,1606] in a scroll area
ending at y=1605), with the Save button moved by a per-dump shift to model a scroll that is still coming to rest.
These tests check the script's logic against that capture. They are not a fresh emulator run.
Ported from local commit e6f928b; written by Muskegon (Grok Bot) for Mitch. LOCAL ONLY, 144 HOLD.
"""
import contextlib
import io
import re
import unittest
import xml.etree.ElementTree as ET

import test_emulator_lesson001 as submitted

smoke = submitted.smoke
FIXTURE = submitted.ROOT / "android-app/tools/trust_fixtures/emu06_save_1px_overhang.xml"
SAVE_TAP = ("shell", "input", "tap", "426", "1543")  # centre of [183,1480][670,1606], no shift
# A disabled Save is not clickable, so control() returns its label, [215,1516][638,1569]: centre (426, 1542).
DISABLED_SAVE_TAP = ("shell", "input", "tap", "426", "1542")


def shifted(dy, enabled=True):
    """The real capture with the Save button and everything inside it moved down by dy px (negative: up)."""
    root = ET.parse(FIXTURE).getroot()
    dialog = smoke.dialog_root(root)
    button = smoke.control(dialog, smoke.LESSON_SAVE_BUTTON)
    for node in button.iter("node"):
        x1, y1, x2, y2 = map(int, re.findall(r"-?\d+", node.get("bounds")))
        node.set("bounds", f"[{x1},{y1 + dy}][{x2},{y2 + dy}]")
    if not enabled:  # a disabled button reports enabled=false (and here clickable=false) on itself and what it holds
        for node in button.iter("node"):
            node.set("enabled", "false")
            node.set("clickable", "false")
    return root


class _Screen:
    """Serves the given dumps in order (the last one repeats) and records every dump read and every tap."""

    def __init__(self, dumps):
        self.dumps, self.reads, self.taps = dumps, 0, []

    def hierarchy(self):
        root = self.dumps[min(self.reads, len(self.dumps) - 1)]
        self.reads += 1
        return root

    def adb(self, *args, **_):
        if args[:3] == ("shell", "input", "tap"):
            self.taps.append(args)
        return ""


class SettleTest(unittest.TestCase):
    def setUp(self):
        self.saved = {k: getattr(smoke, k) for k in ("adb", "hierarchy", "time")}
        smoke.time = submitted._Clock()

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(smoke, k, v)

    def screen(self, dumps):
        screen = _Screen(dumps)
        smoke.hierarchy, smoke.adb = screen.hierarchy, screen.adb
        return screen

    def quietly(self, call, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return call(*args, **kwargs)

    # --- the signature
    def test_signature_changes_with_bounds_enabled_clickable_and_text(self):
        base = smoke.settle_signature(shifted(0))
        self.assertEqual(base, smoke.settle_signature(shifted(0)))
        self.assertNotEqual(base, smoke.settle_signature(shifted(1)), "bounds")
        self.assertNotEqual(base, smoke.settle_signature(shifted(0, enabled=False)), "enabled and clickable")
        root = shifted(0)
        smoke.control(smoke.dialog_root(root), smoke.LESSON_SAVE_BUTTON).set("clickable", "false")
        self.assertNotEqual(base, smoke.settle_signature(root), "clickable alone")
        root = shifted(0)
        next(n for n in root.iter("node") if smoke.label(n) == smoke.LESSON_SAVE_BUTTON).set("text", "Saving…")
        self.assertNotEqual(base, smoke.settle_signature(root), "label")

    def test_signature_is_none_when_the_lesson_dialog_is_gone(self):
        self.assertIsNone(smoke.settle_signature(ET.Element("hierarchy")))

    # --- the settle wait
    def test_tap_waits_for_two_matching_dumps_and_taps_the_settled_snapshot(self):
        screen = self.screen([shifted(d) for d in (160, 110, 60, 0, 0)])  # still moving up, then at rest
        self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "Save after settling", swipes=0)
        self.assertEqual(screen.taps, [SAVE_TAP])
        self.assertEqual(screen.reads, 5, "no tap until two dumps in a row agreed")

    def test_an_already_still_layout_costs_one_extra_dump(self):
        screen = self.screen([shifted(0)])
        self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "still", swipes=0)
        self.assertEqual((screen.reads, screen.taps), (2, [SAVE_TAP]))

    def test_a_dump_taken_in_motion_is_never_the_one_tapped(self):
        # Old behaviour: the first dump (Save 40 px lower, fully visible at its centre) would be tapped as it is.
        screen = self.screen([shifted(-40), shifted(0), shifted(0)])
        self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "moved", swipes=0)
        self.assertEqual(screen.taps, [SAVE_TAP], "the tap point is the settled position, not the moving one")

    def test_a_layout_that_never_settles_stops_without_tapping(self):
        screen = self.screen([shifted(d) for d in range(0, 400, 7)])
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "never", swipes=0)
        self.assertIn("never settled", str(ctx.exception))
        self.assertEqual(screen.taps, [])
        self.assertEqual(screen.reads, 1 + smoke.LESSON_SETTLE_READS)

    def test_a_state_flip_between_dumps_keeps_the_wait_going(self):
        # Save flips enabled -> disabled (a save started) and then stays disabled: the enabled tap must not use the
        # first dump, and once settled the disabled Save is refused rather than tapped.
        screen = self.screen([shifted(0), shifted(0, enabled=False), shifted(0, enabled=False)])
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "flip", swipes=0)
        self.assertIn("could not reach enabled, fully visible control", str(ctx.exception))
        self.assertEqual(screen.taps, [])

    def test_settled_but_still_clipped_is_not_tapped(self):
        screen = self.screen([shifted(120), shifted(120)])
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "clipped", swipes=0)
        self.assertIn("could not reach enabled, fully visible control", str(ctx.exception))
        self.assertEqual(screen.taps, [])

    # --- the disabled-Save (negative) tap
    def test_negative_tap_settles_a_snapshot_it_takes_itself_then_taps_the_disabled_save_once(self):
        screen = self.screen([shifted(d, enabled=False) for d in (90, 45, 0, 0)])
        self.quietly(smoke.tap_disabled_lesson_control, smoke.LESSON_SAVE_BUTTON, "disabled Save", swipes=0)
        self.assertEqual(screen.taps, [DISABLED_SAVE_TAP])
        self.assertEqual(screen.reads, 4)

    def test_negative_tap_with_a_handed_in_snapshot_reads_no_new_dump(self):
        screen = self.screen([shifted(300)])  # must never be read
        root = shifted(0, enabled=False)
        used = self.quietly(smoke.tap_disabled_lesson_control, smoke.LESSON_SAVE_BUTTON, "same snapshot", root=root, swipes=0)
        self.assertIs(used, root)
        self.assertEqual((screen.reads, screen.taps), (0, [DISABLED_SAVE_TAP]))

    def test_negative_tap_on_an_enabled_save_fails_without_tapping(self):
        screen = self.screen([shifted(0)])
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.tap_disabled_lesson_control, smoke.LESSON_SAVE_BUTTON, "enabled", swipes=0)
        self.assertIn("is enabled; this negative tap needs it disabled", str(ctx.exception))
        self.assertEqual(screen.taps, [])

    def test_negative_tap_on_a_layout_that_never_settles_stops_without_tapping(self):
        screen = self.screen([shifted(d, enabled=False) for d in range(0, 400, 7)])
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.tap_disabled_lesson_control, smoke.LESSON_SAVE_BUTTON, "never", swipes=0)
        self.assertIn("never settled", str(ctx.exception))
        self.assertEqual(screen.taps, [])


if __name__ == "__main__":
    unittest.main()
