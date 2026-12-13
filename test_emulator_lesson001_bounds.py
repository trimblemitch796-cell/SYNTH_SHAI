"""Regression for PR #139's clipped explanation Save button, using actual CI geometry.

Fixture: job 150998430670, run 49088180616, checkout
64ea55e8ffe9a407033ced8b0cb1bf8ed8de0117 (a55ce9a merged into dcc6bbc).
https://github.com/trimblemitch796-cell/SYNTH_SHAI/actions/runs/49088180616/job/150998430670
The unmodified emulator-last.xml is retained as emu06_explanation_clipped.xml.
Its snapshot is post-failure; these tests establish the target-calculation defect,
not a recorded tap-time trace or a fresh Android run.
"""
import re
import unittest
import xml.etree.ElementTree as ET

import test_emulator_lesson001 as submitted


smoke = submitted.smoke
FIXTURE = submitted.ROOT / "android-app/tools/trust_fixtures/emu06_explanation_clipped.xml"


def rect(node):
    return tuple(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))


class ClippedSaveApp(submitted.FakeLessonApp):
    """Use the real failure geometry only at the explanation-save target.

The save becomes fully visible after a swipe. Fake hit-testing rejects taps
outside the scroll viewport, and records all attempts. Other lesson behaviour
comes from the submitted fake; the full submitted scenario still runs.
"""
    def __init__(self, mode="clipped", reachable=True):
        self.mode = mode
        self.reachable = reachable
        self.scrolled = mode == "visible"
        self.swipes = 0
        self.save_taps = []
        self.outside_taps = []
        self.geometry = None
        super().__init__()

    def render(self):
        root = super().render()
        self.geometry = None
        if not (self.open and self.state[1] and self.field == smoke.LESSON_EXPLANATION
                and self.pending is None and self.saved_expl is None):
            return root
        root = ET.parse(FIXTURE).getroot()
        dialog = smoke.dialog_root(root)
        button = smoke.control(dialog, smoke.LESSON_SAVE_BUTTON)
        label = next(n for n in button.iter("node") if smoke.label(n) == smoke.LESSON_SAVE_BUTTON)
        if self.mode == "missing":
            parents = {c: p for p in root.iter() for c in p}
            parents[button].remove(button)
            button = None
        elif self.mode == "disabled":
            button.set("enabled", "false")
            # Fully visible: this negative must fail because it is disabled,
            # independently of the clipped-target check.
            button.set("bounds", "[183,1450][670,1559]")
            label.set("bounds", "[215,1486][638,1539]")
        elif self.mode == "zero-area" and not self.scrolled:
            button.set("bounds", "[183,1559][670,1559]")
            label.set("bounds", "[215,1559][638,1559]")
        elif self.scrolled:
            # Minimal changed geometry after scrolling; this is simulated,
            # while the initial clipped coordinates are the actual CI snapshot.
            button.set("bounds", "[183,1450][670,1559]")
            label.set("bounds", "[215,1486][638,1539]")
        self.geometry = (root, button)
        return root

    def adb(self, *args, timeout=35):
        a = list(args)
        if self.geometry is not None and a[:3] == ["shell", "input", "swipe"]:
            self.swipes += 1
            if self.reachable:
                self.scrolled = True
            return ""
        if self.geometry is not None and a[:3] == ["shell", "input", "tap"]:
            root, button = self.geometry
            point = tuple(map(int, a[3:5]))
            self.save_taps.append(point)
            area = smoke.lesson_view(root)["scroll"]
            sx1, sy1, sx2, sy2 = rect(area)
            if button is not None:
                x1, y1, x2, y2 = rect(button)
                hit = (x1 < x2 and y1 < y2 and x1 <= point[0] < x2 and y1 <= point[1] < y2
                       and sx1 <= point[0] < sx2 and sy1 <= point[1] < sy2
                       and button.get("enabled") == "true")
            else:
                hit = False
            if hit:
                self.act(("save",))
            else:
                self.outside_taps.append(point)
            return ""
        return super().adb(*args, timeout=timeout)


class LessonSaveGeometryTest(unittest.TestCase):
    # Reuse the submitted scenario runner, without inheriting its test methods.
    setUp = submitted.FakeRunTest.setUp
    tearDown = submitted.FakeRunTest.tearDown
    run_with = submitted.FakeRunTest.run_with

    def test_actual_ci_snapshot_places_old_center_below_scroll_viewport(self):
        root = ET.parse(FIXTURE).getroot()
        button = smoke.control(smoke.dialog_root(root), smoke.LESSON_SAVE_BUTTON)
        viewport = smoke.lesson_view(root)["scroll"]
        self.assertEqual(rect(button), (183, 1559, 670, 1668))
        self.assertEqual(rect(viewport), (183, 336, 897, 1605))
        calls = []
        smoke.adb = lambda *args, **_: calls.append(args)
        smoke.tap(button)
        self.assertEqual(calls, [("shell", "input", "tap", "426", "1613")])
        self.assertGreaterEqual(1613, rect(viewport)[3])

    def test_clipped_save_scrolls_then_taps_refreshed_geometry(self):
        app = self.run_with(ClippedSaveApp())
        self.assertEqual(app.swipes, 1)
        self.assertEqual(app.save_taps, [(426, 1504)])
        self.assertEqual(app.outside_taps, [])
        self.assertEqual(app.saved_expl, smoke.LESSON_EXPLANATION)

    def test_already_visible_save_needs_no_swipe(self):
        app = self.run_with(ClippedSaveApp(mode="visible"))
        self.assertEqual(app.swipes, 0)
        self.assertEqual(app.save_taps, [(426, 1504)])
        self.assertEqual(app.outside_taps, [])

    def test_zero_area_save_is_scrolled_into_view_before_tapping(self):
        app = self.run_with(ClippedSaveApp(mode="zero-area"))
        self.assertEqual(app.swipes, 1)
        self.assertEqual(app.save_taps, [(426, 1504)])
        self.assertEqual(app.outside_taps, [])

    def test_unreachable_clipped_save_stops_without_tapping(self):
        app = ClippedSaveApp(reachable=False)
        with self.assertRaises(AssertionError):
            self.run_with(app)
        self.assertEqual(app.save_taps, [])
        self.assertEqual(app.swipes, 6)
        self.assertNotIn("explanation save pending", self.output)

    def test_missing_save_stops_without_tapping(self):
        app = ClippedSaveApp(mode="missing")
        with self.assertRaises(AssertionError):
            self.run_with(app)
        self.assertEqual(app.save_taps, [])
        self.assertEqual(app.swipes, 6)

    def test_disabled_save_stops_without_tapping(self):
        app = ClippedSaveApp(mode="disabled")
        with self.assertRaises(AssertionError):
            self.run_with(app)
        self.assertEqual(app.save_taps, [])
        self.assertEqual(app.swipes, 6)


if __name__ == "__main__":
    unittest.main()
