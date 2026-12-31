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


class _RecordingClock(submitted._Clock):
    """The fake clock, plus every sleep duration in call order. No real time passes."""

    def __init__(self):
        super().__init__()
        self.sleeps = []

    def sleep(self, s):
        self.sleeps.append(s)
        super().sleep(s)


def enabled_only(enabled):
    """The real capture with only the Save control's own enabled flag changed; clickable and bounds stay as captured."""
    root = shifted(0)
    smoke.control(smoke.dialog_root(root), smoke.LESSON_SAVE_BUTTON).set("enabled", "true" if enabled else "false")
    return root


class _FailingScreen(_Screen):
    """Serves the first dump, then fails every later UI read the way hierarchy() fails: AssertionError."""

    def hierarchy(self):
        if self.reads >= 1:
            self.reads += 1
            raise AssertionError("UI hierarchy unavailable: injected dump failure")
        return super().hierarchy()


class SettleMutationPinTest(unittest.TestCase):
    """Pins settle behaviour that the original settle tests left free: the exact extra-read limit, the 0.3 s pause,
    enabled alone, settling before the explanation box is judged, and a failed UI read during the wait."""

    def setUp(self):
        self.saved = {k: getattr(smoke, k) for k in ("adb", "hierarchy", "time")}
        self.clock = _RecordingClock()
        smoke.time = self.clock

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(smoke, k, v)

    def screen(self, dumps, screen=None):
        screen = _Screen(dumps) if screen is None else screen
        smoke.hierarchy, smoke.adb = screen.hierarchy, screen.adb
        return screen

    def quietly(self, call, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return call(*args, **kwargs)

    def test_never_settling_layout_stops_after_exactly_six_more_dumps(self):
        screen = self.screen([shifted(d) for d in range(0, 400, 7)])
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "never", swipes=0)
        self.assertIn("never settled after 6 more UI dumps", str(ctx.exception))
        self.assertEqual(screen.reads, 7, "one first dump plus exactly 6 more")
        self.assertEqual(screen.taps, [])

    def test_settle_pauses_exactly_0_3_seconds_before_each_extra_dump(self):
        screen = self.screen([shifted(0)])
        self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "still", swipes=0)
        self.assertEqual(self.clock.sleeps, [0.3], "one 0.3 s pause before the confirming dump")
        self.assertEqual(screen.reads, 2)

        self.clock.sleeps.clear()
        screen = self.screen([shifted(d) for d in range(0, 400, 7)])
        with self.assertRaises(AssertionError):
            self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "never", swipes=0)
        self.assertEqual(self.clock.sleeps, [0.3] * 6, "a 0.3 s pause before each of the 6 extra dumps")

    def test_layout_differing_only_in_enabled_is_not_settled(self):
        base = smoke.settle_signature(enabled_only(True))
        self.assertNotEqual(base, smoke.settle_signature(enabled_only(False)), "enabled alone")

        # enabled flips off, then on again and stays on. Ignoring enabled would treat the first two dumps as settled
        # and refuse the disabled Save; honouring enabled waits until the later enabled dumps agree and taps.
        screen = self.screen([enabled_only(True), enabled_only(False), enabled_only(True), enabled_only(True)])
        self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "enabled only", swipes=0)
        self.assertEqual(screen.reads, 4, "the dump that differs only in enabled must not count as settled")
        self.assertEqual(screen.taps, [SAVE_TAP])

    def test_explanation_box_focus_waits_for_two_matching_dumps(self):
        screen = self.screen([shifted(d) for d in (160, 110, 60, 0, 0)])
        view = self.quietly(smoke.focus_lesson_explanation_box)
        self.assertEqual(screen.reads, 5, "focus must not judge the box from a dump taken while the layout moves")
        self.assertEqual(screen.taps, [])
        self.assertIsNotNone(view["field_node"])

    def test_explanation_box_focus_on_a_layout_that_never_settles_stops(self):
        screen = self.screen([shifted(d) for d in range(0, 400, 7)])
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.focus_lesson_explanation_box, swipes=0)
        self.assertIn("never settled", str(ctx.exception))
        self.assertEqual(screen.reads, 7)
        self.assertEqual(screen.taps, [])

    def test_failed_ui_read_during_settling_is_a_failure_not_a_settled_layout(self):
        # hierarchy() itself retries, then raises AssertionError. The settle wait does not catch that: the failure
        # propagates and nothing is tapped. Treating the previous dump as settled would tap it.
        screen = self.screen(None, screen=_FailingScreen([shifted(0)]))
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "failed read", swipes=0)
        self.assertIn("UI hierarchy unavailable", str(ctx.exception))
        self.assertEqual(screen.taps, [])
        self.assertEqual(screen.reads, 2)


def box_shifted(dy):
    """The real capture with the explanation box and everything inside it moved down by dy px."""
    root = shifted(0)
    field = smoke.lesson_view(root)["field_node"]
    for node in field.iter("node"):
        x1, y1, x2, y2 = map(int, re.findall(r"-?\d+", node.get("bounds")))
        node.set("bounds", f"[{x1},{y1 + dy}][{x2},{y2 + dy}]")
    return root


class _OrderedScreen(_Screen):
    """Records each UI read in a shared event log, in the order it happens relative to sleeps."""

    def __init__(self, dumps, events):
        super().__init__(dumps)
        self.events = events

    def hierarchy(self):
        self.events.append(("read",))
        return super().hierarchy()


class _OrderedClock(_RecordingClock):
    """Records each sleep, unrounded, in the same event log as the UI reads."""

    def __init__(self, events):
        super().__init__()
        self.events = events

    def sleep(self, s):
        self.events.append(("sleep", s))
        super().sleep(s)


class SettleReviewPinTest(unittest.TestCase):
    """Review follow-up: the 0.3 s pause happens before each extra read, and the explanation-box snapshot
    returned after settling is the settled one, not an earlier dump."""

    def setUp(self):
        self.saved = {k: getattr(smoke, k) for k in ("adb", "hierarchy", "time")}
        self.events = []
        smoke.time = _OrderedClock(self.events)

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(smoke, k, v)

    def screen(self, dumps):
        screen = _OrderedScreen(dumps, self.events)
        smoke.hierarchy, smoke.adb = screen.hierarchy, screen.adb
        return screen

    def quietly(self, call, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return call(*args, **kwargs)

    def test_each_settle_pause_comes_before_the_next_ui_read(self):
        screen = self.screen([shifted(0)])
        self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "still", swipes=0)
        self.assertEqual(self.events, [("read",), ("sleep", 0.3), ("read",)],
                         "a still layout is read, paused for 0.3 s, then read again")
        self.assertEqual(screen.taps, [SAVE_TAP])

        self.events.clear()
        screen = self.screen([shifted(d) for d in range(0, 400, 7)])
        with self.assertRaises(AssertionError) as ctx:
            self.quietly(smoke.tap_lesson_control, smoke.LESSON_SAVE_BUTTON, "never", swipes=0)
        self.assertIn("never settled", str(ctx.exception))
        self.assertEqual(self.events, [("read",)] + [("sleep", 0.3), ("read",)] * 6,
                         "each of the 6 extra reads is preceded by its own 0.3 s pause")
        self.assertEqual(screen.taps, [])

    def test_explanation_box_focus_returns_the_settled_box_position(self):
        # The box itself moves, then comes to rest. The Save button stays where the capture put it.
        dumps = [box_shifted(dy) for dy in (40, 20, 0, 0)]
        settled_bounds = smoke.lesson_view(box_shifted(0))["field_node"].get("bounds")
        moving_bounds = smoke.lesson_view(box_shifted(40))["field_node"].get("bounds")
        self.assertNotEqual(settled_bounds, moving_bounds)
        screen = self.screen(dumps)
        view = self.quietly(smoke.focus_lesson_explanation_box)
        self.assertEqual(screen.reads, 4, "the box is judged only after two dumps agree")
        self.assertEqual(view["field_node"].get("bounds"), settled_bounds,
                         "the returned explanation box is the one from the settled snapshot, not an earlier dump")
        self.assertEqual(screen.taps, [])


if __name__ == "__main__":
    unittest.main()
