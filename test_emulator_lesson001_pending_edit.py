"""EMU-06 follow-up (explanation A/B pending edits): local tests for lesson001_pending_edit_steps() in the smoke script.

There is no emulator on this computer. These tests run lesson001_steps() and then lesson001_pending_edit_steps() end to
end against the scripted FAKE Lesson 001 app from test_emulator_lesson001.py (extended here with the cursor-to-end key
and with the app's rule that an edit clears the old automatic feedback), plus broken variants that must stop the smoke.
The fake proves the script's logic only; it is NOT emulator evidence.
Written and tested by Lil Sibling (Grok Bot) for Mitch.
"""
import contextlib
import re
import xml.etree.ElementTree as ET
import io
import unittest

import test_emulator_lesson001 as base

smoke = base.smoke
SCRIPT = base.SCRIPT
MAIN_ACTIVITY = base.LESSON_KT.with_name("MainActivity.kt")
LOOKUP = base.LOOKUP
APP = base.APP


class EditingFakeLessonApp(base.FakeLessonApp):
    """The base fake plus what the A/B step needs: KEYCODE_MOVE_END (typing then appends, as in the base fake) and, as in
    MainActivity.kt's onValueChange, an edit clears the automatic-feedback text. The box stays editable while a save is
    pending (the app's OutlinedTextField has no enabled flag), and a finished save writes the text from the Save tap."""

    def __init__(self, *args, **kwargs):
        self.move_end_presses = 0
        self.cursor_to_text_end_presses = 0
        super().__init__(*args, **kwargs)

    def adb(self, *args, timeout=35):
        a = list(args)
        if a[:4] == ["shell", "input", "keyevent", "KEYCODE_MOVE_END"]:
            self.move_end_presses += 1
            return ""
        if a[:3] == ["shell", "input", "keycombination"] and a[3:] == ["KEYCODE_ALT_LEFT", "KEYCODE_DPAD_DOWN"]:
            self.cursor_to_text_end_presses += 1  # Alt+DPAD_DOWN = Compose KeyCommand.END: end of the whole text
            return ""
        if a[:3] == ["shell", "input", "text"] and self.focus == "lesson":
            self.feedback_box = False
        return super().adb(*args, timeout=timeout)


class ClippedBoxFakeLessonApp(EditingFakeLessonApp):
    """Models the CI layout of run 50239553243: once an explanation is saved, the reopened lesson leaves the explanation
    box clipped by the bottom of the scroll viewport (box [183,1575][897,1668], viewport ending at y=1605), until the lesson
    is scrolled to the end. A tap whose centre is outside the viewport does not focus the box, so typing is lost."""

    def __init__(self, *args, **kwargs):
        self.scrolled_to_end = False
        self.clipped_taps = 0
        super().__init__(*args, **kwargs)

    def clipped(self):
        return self.saved_expl is not None and not self.scrolled_to_end

    def render(self):
        hier = super().render()
        parents = {c: p for p in hier.iter() for c in p}
        for node in list(hier.iter("node")):
            if node.get("class") == "android.widget.EditText" and parents[node].get("bounds") == "[50,300][1030,1700]":
                dialog = parents[node]
                scroll = ET.SubElement(dialog, "node", {"package": APP, "class": "android.widget.ScrollView",
                                                        "scrollable": "true", "bounds": "[50,336][1030,1605]"})
                for child in list(dialog):
                    if child is not scroll and child.get("text") != smoke.LESSON_CLOSE:
                        dialog.remove(child)
                        scroll.append(child)
                if self.clipped():
                    node.set("bounds", "[50,1575][1030,1668]")
                else:
                    node.set("bounds", "[50,1400][1030,1493]")
                self.field_bounds = node.get("bounds")
        return hier

    def adb(self, *args, timeout=35):
        a = list(args)
        if a[:3] == ["shell", "input", "swipe"]:
            # swipe args: shell input swipe x1 y1 x2 y2 duration
            y_start, y_end = int(a[4]), int(a[6])
            self.scrolled_to_end = y_start > y_end  # scrolling towards the end moves content up
            return ""
        if a[:3] == ["shell", "input", "tap"] and self.open:
            x, y = int(a[3]), int(a[4])
            b = [int(v) for v in re.findall(r"-?\d+", getattr(self, "field_bounds", ""))]
            if len(b) == 4 and b[0] <= x < b[2] and b[1] <= y < b[3]:
                if y >= 1605:
                    self.clipped_taps += 1  # outside the scroll viewport: the tap misses the box
                    return ""
                self.act(("lesson-field",))
                return ""
        if a[:3] == ["shell", "input", "text"] and self.focus != "lesson":
            return ""  # typing into an unfocused box is lost, as on the emulator
        if a[:3] == ["shell", "am", "force-stop"]:
            self.scrolled_to_end = False
        return super().adb(*args, timeout=timeout)


class WrappedLineFakeLessonApp(EditingFakeLessonApp):
    """Models the CI layout of run 50397886872 (PR #163): the explanation box wraps text A over two visual lines,
    "I would check evidence first and" / "sources". Tapping the centre of the box puts the cursor on line 1, and
    KEYCODE_MOVE_END moves the cursor only to the end of the CURRENT visual line (Compose KeyCommand.LINE_END), so on
    line 1 it stops after "and". Only Alt+DPAD_DOWN (Compose KeyCommand.END) moves the cursor to the end of the whole
    text. Typed text is inserted at the cursor."""

    FIRST_LINE = "I would check evidence first and"

    def __init__(self, *args, **kwargs):
        self.cursor = 0
        self.centre_taps = 0
        super().__init__(*args, **kwargs)

    def wraps(self):
        return len(self.field) > len(self.FIRST_LINE) and self.field.startswith(self.FIRST_LINE)

    def line_end(self):
        if self.wraps() and self.cursor <= len(self.FIRST_LINE):
            return len(self.FIRST_LINE)  # end of visual line 1, just after "and"
        return len(self.field)

    def adb(self, *args, timeout=35):
        a = list(args)
        if a[:3] == ["shell", "input", "tap"] and self.open:
            row = int(a[4]) // 100
            action = self.targets.get(row, (False, None))[1]
            result = super().adb(*args, timeout=timeout)
            if action == ("lesson-field",) and self.focus == "lesson":
                self.centre_taps += 1
                # Centre tap: on line 1 when the text wraps (as on the CI emulator), else inside the single line.
                self.cursor = len(self.FIRST_LINE) // 2 if self.wraps() else len(self.field) // 2
            elif action and action[0] != "lesson-field":
                self.cursor = 0
            return result
        if a[:4] == ["shell", "input", "keyevent", "KEYCODE_MOVE_END"] and self.focus == "lesson":
            self.move_end_presses += 1
            self.cursor = self.line_end()
            return ""
        if a[:3] == ["shell", "input", "keycombination"] and self.focus == "lesson":
            if a[3:] == ["KEYCODE_ALT_LEFT", "KEYCODE_DPAD_DOWN"]:
                self.cursor_to_text_end_presses += 1
                self.cursor = len(self.field)  # end of the whole text; focus stays in the box
            return ""
        if a[:3] == ["shell", "input", "text"] and self.focus == "lesson":
            text = a[3].replace("%s", " ")
            if self.drop_chars:
                text, self.drop_chars = text[1:], self.drop_chars - 1
            self.feedback_box = False
            self.field = self.field[:self.cursor] + text + self.field[self.cursor:]
            self.cursor += len(text)
            return ""
        return super().adb(*args, timeout=timeout)


class FeedbackBelowFoldFakeLessonApp(EditingFakeLessonApp):
    """Models the CI layout of PR #163 v3 (4dfeb6c): once text B is saved, 'Explanation saved — not reviewed', text B and
    Save are on screen, but Save ends flush with the bottom of the scroll viewport ([215,1574][638,1605], viewport
    [183,336][897,1605]), so the automatic-feedback label rendered directly below Save (MainActivity.kt) is below the
    fold and missing from the hierarchy until the lesson is scrolled down. (The fake draws the viewport across its own
    [50,…][1030,…] horizontal span, as ClippedBoxFakeLessonApp does.) Step 5's shorter text leaves the label on
    screen, as in that CI run. The lesson is a ScrollView, as on the emulator."""

    def __init__(self, *args, **kwargs):
        self.scrolled_down = False
        self.swipes_down = 0
        self.label_hidden_dumps = 0
        super().__init__(*args, **kwargs)

    def label_below_fold(self):
        return (self.feedback_box and self.field == smoke.LESSON_EXPLANATION_B
                and self.saved_expl == smoke.LESSON_EXPLANATION_B and not self.scrolled_down)

    def render(self):
        hier = super().render()
        parents = {c: p for p in hier.iter() for c in p}
        hidden = self.label_below_fold()
        for node in list(hier.iter("node")):
            if node.get("class") == "android.widget.EditText" and parents[node].get("bounds") == "[50,300][1030,1700]":
                dialog = parents[node]
                scroll = ET.SubElement(dialog, "node", {"package": APP, "class": "android.widget.ScrollView",
                                                        "scrollable": "true", "bounds": "[50,336][1030,1605]"})
                for child in list(dialog):
                    if child is not scroll and child.get("text") != smoke.LESSON_CLOSE:
                        dialog.remove(child)
                        scroll.append(child)
            if hidden and node.get("text") == smoke.LESSON_EXPLAIN_LABEL:
                next(p for p in hier.iter() if node in list(p)).remove(node)  # below the fold: not dumped, as in CI
                self.label_hidden_dumps += 1
        return hier

    def adb(self, *args, timeout=35):
        a = list(args)
        if a[:3] == ["shell", "input", "swipe"]:
            # swipe args: shell input swipe x1 y1 x2 y2 duration
            y_start, y_end = int(a[4]), int(a[6])
            if y_start > y_end:  # scrolling towards the end moves content up and reveals what is below
                self.scrolled_down = True
                self.swipes_down += 1
            else:
                self.scrolled_down = False
            return ""
        if a[:3] == ["shell", "am", "force-stop"]:
            self.scrolled_down = False
        return super().adb(*args, timeout=timeout)


class PendingEditRunTest(unittest.TestCase):
    setUp, tearDown = base.FakeRunTest.setUp, base.FakeRunTest.tearDown

    def run_with(self, app):
        smoke.adb = app.adb
        smoke.hierarchy = app.render
        smoke.read_prefs = lambda **_: app.prefs()
        smoke.history = lambda **_: LOOKUP
        smoke.time = base._Clock()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                smoke.lesson001_steps(LOOKUP)
                self.before_edit_step = out.getvalue()
                smoke.lesson001_pending_edit_steps(LOOKUP)
            finally:
                self.output = out.getvalue()
        return app

    def assert_stops_in_edit_step(self, app, message):
        self.before_edit_step = None
        with self.assertRaises(AssertionError) as ctx:
            self.run_with(app)
        self.assertIsNotNone(self.before_edit_step, "the original lesson steps must still pass; the A/B step must fail")
        self.assertIn(message, str(ctx.exception))
        return self.output

    def test_correct_app_passes_every_pending_edit_step(self):
        app = self.run_with(EditingFakeLessonApp())
        lines = [l for l in self.output.splitlines() if l.strip()]
        self.assertTrue(all(l.startswith("UI PASS") for l in lines), lines)
        for needle in ("saved explanation shown before the edit", "clears 'Explanation saved'; nothing written",
                       "save of text A pending", "box edited to text B while A's save is held",
                       "save of text A released by the test", "stored exactly A, box still B, 'Explanation saved' NOT shown",
                       "save of text B released by the test", "text B saved: stored exactly B",
                       "text B and its saved state restored after restart", "pending-edit step left the saved chat unchanged"):
            self.assertTrue(any(needle in l for l in lines), needle)
        self.assertEqual(app.saved_expl, smoke.LESSON_EXPLANATION_B)
        self.assertEqual(app.saved_progress, "2,1,1")
        self.assertEqual(app.releases, 5, "three saves in lesson001_steps, then the saves of A and B")
        self.assertEqual(app.starts, 2, "two explanation saves started since the pending-edit barrier launch")
        self.assertFalse(app.token, "no release token left behind")
        self.assertEqual(app.cursor_to_text_end_presses, 2,
                         "the cursor is moved to the end of the whole text (Alt+DPAD_DOWN) before each edit")
        self.assertEqual(app.move_end_presses, 0, "KEYCODE_MOVE_END alone stops at the end of the current visual line")


    def test_a_box_clipped_by_the_scroll_viewport_is_scrolled_into_view_before_the_edit(self):
        app = self.run_with(ClippedBoxFakeLessonApp())
        self.assertEqual(app.clipped_taps, 0, "the edit tap must not be sent to the clipped box")
        self.assertEqual(app.saved_expl, smoke.LESSON_EXPLANATION_B)

    def test_the_clipped_box_fake_unclips_only_when_the_swipe_scrolls_toward_the_end(self):
        """Direction control for ClippedBoxFakeLessonApp: a swipe toward the end (scroll_lesson(True)) must unclip the
        box, and a swipe toward the start (scroll_lesson(False)) must NOT."""
        app = ClippedBoxFakeLessonApp()
        app.saved_expl = smoke.LESSON_EXPLANATION_B
        self.assertTrue(app.clipped(), "a saved explanation starts clipped in this fake")
        saved_adb, saved_time = smoke.adb, smoke.time
        smoke.adb, smoke.time = app.adb, base._Clock()
        try:
            view = {"scroll": {"bounds": "[50,336][1030,1605]"}}
            self.assertTrue(smoke.scroll_lesson(False, view))
            self.assertFalse(app.scrolled_to_end, "scrolling toward the start must not count as scrolled to the end")
            self.assertTrue(app.clipped(), "the box stays clipped after a swipe toward the start")
            self.assertTrue(smoke.scroll_lesson(True, view))
            self.assertTrue(app.scrolled_to_end, "scrolling toward the end must count as scrolled to the end")
            self.assertFalse(app.clipped(), "the box is unclipped after a swipe toward the end")
        finally:
            smoke.adb, smoke.time = saved_adb, saved_time

    def test_a_wrapped_explanation_is_edited_at_the_end_of_the_whole_text(self):
        app = self.run_with(WrappedLineFakeLessonApp())
        self.assertEqual(app.field, smoke.LESSON_EXPLANATION_B)
        self.assertEqual(app.saved_expl, smoke.LESSON_EXPLANATION_B)
        self.assertEqual(app.cursor_to_text_end_presses, 2, "Alt+DPAD_DOWN before each edit")
        self.assertGreaterEqual(app.centre_taps, 2)

    def run_script_variant_with(self, app, old, new):
        """Run lesson001_steps() + lesson001_pending_edit_steps() from a copy of the smoke script with `old` replaced by
        `new`, against the fake app. The copy gets its own globals, so the fake is installed there."""
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(source.count(old), 1)
        variant = dict(smoke.__dict__)
        exec(compile(source.replace(old, new), str(SCRIPT), "exec"), variant)
        variant.update(adb=app.adb, hierarchy=app.render, read_prefs=lambda **_: app.prefs(), history=lambda **_: LOOKUP,
                       time=base._Clock())
        out = io.StringIO()
        self.before_edit_step = None
        with contextlib.redirect_stdout(out):
            try:
                variant["lesson001_steps"](LOOKUP)
                self.before_edit_step = out.getvalue()
                variant["lesson001_pending_edit_steps"](LOOKUP)
            finally:
                self.output = out.getvalue()
        return app

    def test_the_wrapped_line_fake_reproduces_the_ci_failure_with_move_end_alone(self):
        """Control: with the 9fd036b cursor step (KEYCODE_MOVE_END) the wrapped fake must fail exactly as CI did
        (run 50397886872)."""
        with self.assertRaises(AssertionError) as ctx:
            self.run_script_variant_with(
                WrappedLineFakeLessonApp(),
                'adb("shell", "input", "keycombination", "KEYCODE_ALT_LEFT", "KEYCODE_DPAD_DOWN")',
                'adb("shell", "input", "keyevent", "KEYCODE_MOVE_END")')
        self.assertIsNotNone(self.before_edit_step, "the original lesson steps must still pass")
        self.assertEqual(str(ctx.exception), "Explanation box shows 'I would check evidence first and too sources', "
                                            "expected 'I would check evidence first and sources too' (edit not shown exactly)")

    def test_the_feedback_label_below_the_fold_after_b_is_saved_is_scrolled_into_view(self):
        app = self.run_with(FeedbackBelowFoldFakeLessonApp())
        lines = [l for l in self.output.splitlines() if l.strip()]
        self.assertTrue(any("text B saved: 'Explanation saved — not reviewed' shown with text B in the box" in l
                            for l in lines), lines)
        self.assertTrue(any("text B saved: the automatic-feedback label shown" in l for l in lines), lines)
        self.assertGreater(app.label_hidden_dumps, 0, "the fake must really hide the label below the fold")
        self.assertGreaterEqual(app.swipes_down, 1, "the label below the fold must be reached by scrolling down")
        self.assertEqual(app.saved_expl, smoke.LESSON_EXPLANATION_B)
        self.assertEqual(app.field, smoke.LESSON_EXPLANATION_B)
        self.assertIn("pending-edit step left the saved chat unchanged", self.output)

    def test_the_below_fold_fake_reveals_the_label_only_when_the_swipe_scrolls_down(self):
        """Direction control: a swipe down the lesson (scroll_lesson(True)) reveals the label; a swipe up does not."""
        app = FeedbackBelowFoldFakeLessonApp()
        app.open, app.state, app.field = True, [2, True, 1], smoke.LESSON_EXPLANATION_B
        app.saved_expl, app.feedback_box = smoke.LESSON_EXPLANATION_B, True
        saved_adb, saved_time = smoke.adb, smoke.time
        smoke.adb, smoke.time = app.adb, base._Clock()

        def label_shown():
            return smoke.LESSON_EXPLAIN_LABEL in {n.get("text") for n in app.render().iter("node")}

        try:
            self.assertFalse(label_shown(), "text B saved: the label starts below the fold")
            view = {"scroll": {"bounds": "[183,336][897,1605]"}}
            self.assertTrue(smoke.scroll_lesson(False, view))
            self.assertFalse(label_shown(), "scrolling up must not reveal the label below the fold")
            self.assertTrue(smoke.scroll_lesson(True, view))
            self.assertTrue(label_shown(), "scrolling down must reveal the label below the fold")
        finally:
            smoke.adb, smoke.time = saved_adb, saved_time

    CI_B_SAVED_TIMEOUT = ("Timed out: text B saved: 'Explanation saved — not reviewed' and the automatic-feedback label "
                          "shown; visible=")

    def test_the_below_fold_fake_reproduces_the_ci_timeout_on_the_unfixed_4dfeb6c_code(self):
        """Negative control: the 4dfeb6c code (wait for 'Explanation saved' AND the label together, no scroll) must fail
        on this layout with the same timeout CI reported."""
        with self.assertRaises(AssertionError) as ctx:
            self.run_script_variant_with(FeedbackBelowFoldFakeLessonApp(),
                                         NEW_B_SAVED_WAIT + NEW_B_SAVED_SCROLL, OLD_B_SAVED_WAIT)
        self.assertIsNotNone(self.before_edit_step, "the original lesson steps must still pass")
        message = str(ctx.exception)
        self.assertTrue(message.startswith(self.CI_B_SAVED_TIMEOUT), message)
        visible = message[len(self.CI_B_SAVED_TIMEOUT):]
        self.assertIn("'Explanation saved — not reviewed'", visible)
        self.assertIn(repr(smoke.LESSON_EXPLANATION_B), visible)
        self.assertNotIn(smoke.LESSON_EXPLAIN_LABEL, visible, "as in CI, the label is not among the visible texts")

    def test_removing_the_scroll_step_fails_the_below_fold_regression(self):
        """Mutation check: keeping the label requirement but checking it WITHOUT scrolling down must still fail."""
        with self.assertRaises(AssertionError) as ctx:
            self.run_script_variant_with(
                FeedbackBelowFoldFakeLessonApp(),
                '    find_in_lesson(lambda v: v["explain_label"],\n',
                '    wait_ui(lambda r: lesson_view(r).get("open") and lesson_view(r)["explain_label"],\n')
        self.assertIsNotNone(self.before_edit_step, "the original lesson steps must still pass")
        self.assertTrue(str(ctx.exception).startswith(
            "Timed out: text B saved: the automatic-feedback label shown"), str(ctx.exception))
        self.assertNotIn(smoke.LESSON_EXPLAIN_LABEL, str(ctx.exception).split("visible=", 1)[1])

    def test_fixture_texts_extend_each_other(self):
        self.assertTrue(smoke.LESSON_EXPLANATION_A.startswith(smoke.LESSON_EXPLANATION + " "))
        self.assertTrue(smoke.LESSON_EXPLANATION_B.startswith(smoke.LESSON_EXPLANATION_A + " "))
        for text in (smoke.LESSON_EXPLANATION_A, smoke.LESSON_EXPLANATION_B):
            self.assertLessEqual(len(text), 500, "the app keeps at most 500 characters")

    def test_saved_shown_for_the_finished_save_instead_of_the_screen_stops_the_smoke(self):
        class SavedFollowsTheWrite(EditingFakeLessonApp):
            # Broken: an edit clears "saved", but any finished write sets it again, whatever text is on screen now.
            def start(self, barrier=False):
                super().start(barrier)
                self.saved_flag = self.saved_expl is not None and self.saved_expl == self.field

            def commit(self, kind, value):
                super().commit(kind, value)
                if kind == "explanation":
                    self.saved_flag = True

            def adb(self, *args, timeout=35):
                if list(args[:3]) == ["shell", "input", "text"] and self.focus == "lesson":
                    self.saved_flag = False
                return super().adb(*args, timeout=timeout)

            def statuses(self):
                s = [x for x in super().statuses() if x != smoke.LESSON_EXPLANATION_SAVED]
                return s + [smoke.LESSON_EXPLANATION_SAVED] if self.saved_flag else s

        out = self.assert_stops_in_edit_step(SavedFollowsTheWrite(), "differs from the saved text (A)")
        self.assertIn("box edited to text B while A's save is held", out)
        self.assertNotIn("text B saved", out, "must stop at the first failure")

    def test_saved_label_kept_after_an_edit_stops_the_smoke(self):
        class SavedSticks(EditingFakeLessonApp):
            # Broken: once saved, the label stays even when the text on screen changes.
            def statuses(self):
                s = super().statuses()
                if self.saved_expl is not None and smoke.LESSON_EXPLANATION_SAVED not in s and not self.pending:
                    s.append(smoke.LESSON_EXPLANATION_SAVED)
                return s

        self.assert_stops_in_edit_step(SavedSticks(), "still shown after the text on screen was edited")

    def test_a_save_that_writes_the_screen_text_instead_of_the_tapped_text_stops_the_smoke(self):
        class WritesScreenText(EditingFakeLessonApp):
            def commit(self, kind, value):
                super().commit(kind, self.field if kind == "explanation" else value)

        self.assert_stops_in_edit_step(WritesScreenText(), "expected text A")

    def test_a_box_locked_while_saving_stops_the_smoke(self):
        class LockedBox(EditingFakeLessonApp):
            def adb(self, *args, timeout=35):
                if list(args[:3]) == ["shell", "input", "text"] and self.pending:
                    return ""  # the edit is lost while the save is pending
                return super().adb(*args, timeout=timeout)

        out = self.assert_stops_in_edit_step(LockedBox(), "edit not shown exactly")
        self.assertIn("save of text A pending", out)

    def test_old_feedback_kept_after_an_edit_stops_the_smoke(self):
        class FeedbackSticks(EditingFakeLessonApp):
            def adb(self, *args, timeout=35):
                keep = self.feedback_box
                result = super().adb(*args, timeout=timeout)
                if list(args[:3]) == ["shell", "input", "text"]:
                    self.feedback_box = keep
                return result

        self.assert_stops_in_edit_step(FeedbackSticks(), "old automatic feedback")

    def test_an_edit_that_starts_a_save_stops_the_smoke(self):
        class EditStartsSave(EditingFakeLessonApp):
            def adb(self, *args, timeout=35):
                result = super().adb(*args, timeout=timeout)
                if list(args[:3]) == ["shell", "input", "text"] and self.pending and self.pending[0] == "explanation":
                    self.starts += 1
                return result

        self.assert_stops_in_edit_step(EditStartsSave(), "edit during the pending save of text A")

    def test_save_left_disabled_after_the_save_of_a_stops_the_smoke(self):
        class SaveStaysDisabled(EditingFakeLessonApp):
            def render(self):
                hier = super().render()
                if self.saved_expl == smoke.LESSON_EXPLANATION_A:
                    for node in hier.iter("node"):
                        if node.get("text") == smoke.LESSON_SAVE_BUTTON:
                            node.set("enabled", "false")
                return hier

        self.assert_stops_in_edit_step(SaveStaysDisabled(), "save of text A finished")

    def test_the_edit_step_needs_the_saved_explanation_from_step_five(self):
        app = EditingFakeLessonApp()
        smoke.read_prefs = lambda **_: app.prefs()
        with self.assertRaises(AssertionError) as ctx:
            smoke.lesson001_pending_edit_steps(LOOKUP)
        self.assertIn("needs the saved explanation", str(ctx.exception))


# Source snippets for the v4 negative control and mutation check (below-fold feedback label after B is saved).
OLD_B_SAVED_WAIT = '    wait_ui(lambda r: (lambda v: v.get("open") and not v["saving"] and v["explanation_saved"] and v["explain_label"]\n                       and v["field"] == b)(lesson_view(r)),\n            "text B saved: \'Explanation saved — not reviewed\' and the automatic-feedback label shown")\n'
NEW_B_SAVED_WAIT = '    wait_ui(lambda r: (lambda v: v.get("open") and not v["saving"] and v["explanation_saved"]\n                       and v["field"] == b)(lesson_view(r)),\n            "text B saved: \'Explanation saved — not reviewed\' shown with text B in the box")\n'
NEW_B_SAVED_SCROLL = '    # The automatic-feedback label is rendered directly below Save (MainActivity.kt). On the CI emulator after text B was\n    # saved (PR #163 v3, run of 4dfeb6c) Save sat at [215,1574][638,1605], flush with the bottom of the scroll viewport\n    # [183,336][897,1605], so the label was below the fold and missing from the hierarchy, although \'Explanation saved —\n    # not reviewed\' and text B were shown. Scroll down (bounded) until the label is on screen, then it is still required.\n    find_in_lesson(lambda v: v["explain_label"],\n                   "text B saved: the automatic-feedback label shown (scrolled into view if needed)")\n'


class PendingEditStaticTest(unittest.TestCase):
    def test_order_inside_main(self):
        source = SCRIPT.read_text(encoding="utf-8")
        body = source[source.index("def main():"):]
        lesson = body.index("lesson001_steps(saved_lookup)")
        edit = body.index("lesson001_pending_edit_steps(saved_lookup)")
        overwrite = body.index('private_command(f"cat > {PREFS}"')
        self.assertLess(lesson, edit)
        self.assertRegex(body, r"try:\n\s+lesson001_pending_edit_steps\(saved_lookup\)\n\s+finally:\n\s+end_lesson_save_hold\(\)",
                         "the A/B step runs inside its own try whose finally releases any held save")
        self.assertLess(edit, overwrite, "the A/B step must finish before the model fixture overwrites the preferences")
        self.assertEqual(source.count("lesson001_pending_edit_steps("), 2)  # definition + one call

    def test_app_facts_the_step_relies_on(self):
        source = MAIN_ACTIVITY.read_text(encoding="utf-8")
        line = next(l for l in source.splitlines() if "OutlinedTextField(value = lessonExplain" in l)
        self.assertIn("lessonExplainFeedback = null", line, "an edit clears the old automatic feedback")
        self.assertIn("explSave.edited(", line, "an edit updates the text the saved state is compared with")
        self.assertNotIn("enabled", line, "the explanation box stays editable while a save is pending")
        self.assertIn("explSave.finished(toWrite, ok)", source, "a finished save records the text from the Save tap")


if __name__ == "__main__":
    unittest.main()
