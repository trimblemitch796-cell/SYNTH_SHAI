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


class OnePixelOverhangTest(unittest.TestCase):
    """Fix 4. PR #139 CI run 49103475159 (job 151046658621, merge revision 2ceec79f7b5025129e9394d826fce6aae3ac62a4): the Save
    button was reported at [183,1480][670,1606] inside a scroll viewport ending at y=1605, so the strict visibility check
    refused to tap a control that was plainly on screen. The unmodified post-failure hierarchy is emu06_save_1px_overhang.xml.
    Allowed: up to LESSON_VISIBLE_TOLERANCE_PX per edge of the control's bounds. Still rejected: any control whose tap point or
    text is outside the viewport, and the old clipped geometry (Save reaching y=1668).
    Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch."""

    FIX = submitted.ROOT / "android-app/tools/trust_fixtures/emu06_save_1px_overhang.xml"

    def load(self, bounds=None, label=None):
        root = ET.parse(self.FIX).getroot()
        dialog = smoke.dialog_root(root)
        button = smoke.control(dialog, smoke.LESSON_SAVE_BUTTON)
        text = next(n for n in button.iter("node") if smoke.label(n) == smoke.LESSON_SAVE_BUTTON)
        if bounds is not None:
            button.set("bounds", bounds)
        if label is not None:
            text.set("bounds", label)
        return root, dialog, button

    def test_the_actual_ci_snapshot_has_the_one_pixel_overhang(self):
        root, dialog, button = self.load()
        self.assertEqual(rect(button), (183, 1480, 670, 1606))
        self.assertEqual(rect(smoke.lesson_view(root)["scroll"]), (183, 336, 897, 1605))
        self.assertEqual(button.get("enabled"), "true")
        self.assertEqual(button.get("clickable"), "true")

    def test_one_pixel_overhang_now_counts_as_visible(self):
        _root, dialog, button = self.load()
        self.assertTrue(smoke.lesson_control_fully_visible(dialog, button))

    def test_tap_lesson_control_taps_the_one_pixel_overhang_save_once_without_swiping(self):
        root, _dialog, _button = self.load()
        calls = []
        saved = {k: getattr(smoke, k) for k in ("adb", "hierarchy")}
        try:
            smoke.hierarchy = lambda: root
            smoke.adb = lambda *args, **_: calls.append(args) or ""
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                smoke.tap_lesson_control(smoke.LESSON_SAVE_BUTTON, "save tapped")
        finally:
            for k, v in saved.items():
                setattr(smoke, k, v)
        self.assertEqual(calls, [("shell", "input", "tap", "426", "1543")], "one tap at the centre, inside the viewport, no swipe")

    def test_up_to_the_tolerance_is_visible_and_one_pixel_more_is_not(self):
        tol = smoke.LESSON_VISIBLE_TOLERANCE_PX
        self.assertEqual(tol, 2)
        for bottom, expected in ((1605, True), (1605 + tol, True), (1605 + tol + 1, False)):
            _root, dialog, button = self.load(bounds=f"[183,1480][670,{bottom}]")
            self.assertEqual(smoke.lesson_control_fully_visible(dialog, button), expected, f"bottom={bottom}")
        for bounds, expected in (("[181,1480][670,1600]", True), ("[180,1480][670,1600]", False),
                                 ("[183,1480][899,1600]", True), ("[183,1480][900,1600]", False),
                                 ("[183,334][670,1600]", True), ("[183,333][670,1600]", False)):
            _root, dialog, button = self.load(bounds=bounds)
            self.assertEqual(smoke.lesson_control_fully_visible(dialog, button), expected, bounds)

    def test_an_eight_pixel_or_larger_overhang_is_rejected(self):
        for bottom in (1608, 1613, 1668):
            _root, dialog, button = self.load(bounds=f"[183,1480][670,{bottom}]")
            self.assertFalse(smoke.lesson_control_fully_visible(dialog, button), f"bottom={bottom}")

    def test_the_old_clipped_ci_geometry_is_still_rejected(self):
        root = ET.parse(FIXTURE).getroot()
        dialog = smoke.dialog_root(root)
        button = smoke.control(dialog, smoke.LESSON_SAVE_BUTTON)
        self.assertEqual(rect(button), (183, 1559, 670, 1668))
        self.assertFalse(smoke.lesson_control_fully_visible(dialog, button))

    def test_a_tap_point_outside_the_viewport_is_rejected_even_within_the_tolerance(self):
        # A 3 px tall control whose bottom edge is only 2 px past the viewport: its centre row (1605) is outside.
        _root, dialog, button = self.load(bounds="[183,1604][670,1607]", label="[215,1604][638,1605]")
        self.assertEqual((1604 + 1607) // 2, 1605)
        self.assertFalse(smoke.lesson_control_fully_visible(dialog, button))

    def test_text_outside_the_viewport_is_rejected_even_when_the_control_is_within_the_tolerance(self):
        _root, dialog, button = self.load(label="[215,1516][638,1606]")
        self.assertFalse(smoke.lesson_control_fully_visible(dialog, button))
        _root, dialog, button = self.load(label="[215,1516][638,1605]")
        self.assertTrue(smoke.lesson_control_fully_visible(dialog, button))

    def test_zero_area_and_missing_bounds_are_still_rejected(self):
        for bounds in ("[183,1480][670,1480]", "[0,0][0,0]", ""):
            _root, dialog, button = self.load(bounds=bounds)
            self.assertFalse(smoke.lesson_control_fully_visible(dialog, button), bounds)

    def test_the_enabled_tap_helper_still_refuses_a_disabled_one_pixel_overhang_save(self):
        root, _dialog, button = self.load()
        button.set("enabled", "false")
        calls = []
        saved = {k: getattr(smoke, k) for k in ("adb", "hierarchy")}
        try:
            smoke.hierarchy = lambda: root
            smoke.adb = lambda *args, **_: calls.append(args) or ""
            with self.assertRaises(AssertionError):
                smoke.tap_lesson_control(smoke.LESSON_SAVE_BUTTON, "save", swipes=0)
        finally:
            for k, v in saved.items():
                setattr(smoke, k, v)
        self.assertEqual(calls, [])


class StandaloneTextTest(unittest.TestCase):
    """Fix 5 (SHAI's review of f5e92bb): lesson_control_fully_visible skipped the checked node's OWN text, so a standalone
    "Saving…" TextView, which pending_answers_on_screen() passes directly, got the 2 px tolerance. Its own text must now lie
    fully inside every viewport. Geometry here is synthetic, built on the real CI layout of emu06_save_1px_overhang.xml
    (viewport [183,336][897,1605]).
    Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch."""

    FIX = submitted.ROOT / "android-app/tools/trust_fixtures/emu06_save_1px_overhang.xml"

    def build(self, text=None, desc=None, bounds=None, children=()):
        root = ET.parse(self.FIX).getroot()
        dialog = smoke.dialog_root(root)
        scroll = smoke.lesson_view(root)["scroll"]
        node = ET.SubElement(scroll, "node", {"package": smoke.APP, "class": "android.widget.TextView",
                                              "text": text or "", "content-desc": desc or "", "bounds": bounds})
        for child_text, child_bounds in children:
            ET.SubElement(node, "node", {"package": smoke.APP, "class": "android.widget.TextView",
                                         "text": child_text, "content-desc": "", "bounds": child_bounds})
        return dialog, node

    def test_saving_overhanging_one_or_two_pixels_fails_and_its_fully_visible_twin_passes(self):
        for bottom in (1606, 1607):
            dialog, node = self.build(text=smoke.LESSON_SAVING, bounds=f"[183,1550][897,{bottom}]")
            self.assertFalse(smoke.lesson_control_fully_visible(dialog, node), f"Saving… bottom={bottom}")
            dialog, twin = self.build(text=smoke.LESSON_SAVING, bounds="[183,1550][897,1605]")
            self.assertTrue(smoke.lesson_control_fully_visible(dialog, twin), "fully visible twin")

    def test_saving_overhanging_on_the_other_edges_also_fails(self):
        for bounds in ("[182,1550][897,1600]", "[183,335][897,1600]", "[183,1550][898,1600]"):
            dialog, node = self.build(text=smoke.LESSON_SAVING, bounds=bounds)
            self.assertFalse(smoke.lesson_control_fully_visible(dialog, node), bounds)

    def test_a_blank_text_does_not_mask_a_nonblank_content_desc(self):
        for text in ("", " ", "\t"):
            dialog, node = self.build(text=text, desc=smoke.LESSON_SAVING, bounds="[183,1550][897,1606]")
            self.assertFalse(smoke.lesson_control_fully_visible(dialog, node), repr(text))
            dialog, node = self.build(text=text, desc=smoke.LESSON_SAVING, bounds="[183,1550][897,1605]")
            self.assertTrue(smoke.lesson_control_fully_visible(dialog, node), repr(text) + " twin")

    def test_the_pending_answer_check_rejects_a_saving_label_that_overhangs(self):
        app = submitted.FakeLessonApp()
        app.open, app.state = True, [1, False, 0]
        app.barrier = True
        app.pending = ("progress", "1,0,0", 0)
        root = app.render()
        self.assertTrue(smoke.pending_answers_on_screen(root), "normal fake pending snapshot")
        dialog = smoke.dialog_root(root)
        saving = next(n for n in dialog.iter("node") if smoke.label(n) == smoke.LESSON_SAVING)
        x1, y1, x2, y2 = rect(saving)
        vp_bottom = rect(dialog)[3]   # the fake has no scroll view: the dialog is the area checked
        saving.set("bounds", f"[{x1},{y1}][{x2},{max(y2, vp_bottom) + 1}]")
        self.assertFalse(smoke.pending_answers_on_screen(root), "Saving… 1 px or more past the viewport")

    def test_the_real_save_fixture_and_the_old_clipped_fixture_keep_their_results(self):
        root = ET.parse(self.FIX).getroot()
        self.assertTrue(smoke.lesson_control_fully_visible(smoke.dialog_root(root),
                        smoke.control(smoke.dialog_root(root), smoke.LESSON_SAVE_BUTTON)), "1 px Save still visible")
        root = ET.parse(FIXTURE).getroot()
        self.assertFalse(smoke.lesson_control_fully_visible(smoke.dialog_root(root),
                         smoke.control(smoke.dialog_root(root), smoke.LESSON_SAVE_BUTTON)), "old clipped Save still rejected")


if __name__ == "__main__":
    unittest.main()
