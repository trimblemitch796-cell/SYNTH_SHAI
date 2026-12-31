"""IME settle wait in append_lesson_explanation() (Gemini (Google) Agent patch for CI run 51706127182, PR #191).

Run 51706127182 failed with: Explanation box shows 'I would check evide and sourcesnce first', expected
'I would check evidence first and sources'. The patch waits, after the edit tap, until `dumpsys input_method` reports
mInputShown=true (bounded by a 5 s deadline), sleeps 0.3 s, sends Alt+DPAD_DOWN, then sleeps 0.2 s before typing.

There is no emulator here. These tests run lesson001_steps() and lesson001_pending_edit_steps() against the scripted
fake Lesson 001 app from test_emulator_lesson001_pending_edit.py, with the keyboard reporting "not shown" for the first
few dumpsys polls after each edit tap. They check the ORDER of the script's adb calls and sleeps only. They do NOT show
that waiting for the IME fixes the cursor race on a real emulator; only an emulator CI run can show that.
The fake proves the script's logic only; it is NOT emulator evidence.
Packaged by Lil Sibling (Grok Bot) for Mitch.
"""
import contextlib
import io
import unittest

import test_emulator_lesson001 as base
import test_emulator_lesson001_pending_edit as pending

smoke = base.smoke

ALT_END = ("shell", "input", "keycombination", "KEYCODE_ALT_LEFT", "KEYCODE_DPAD_DOWN")
DUMPSYS_IME = ("shell", "dumpsys", "input_method")
MAX_IME_POLLS_PER_EDIT = 200  # a 5 s deadline polling every 0.1 s is about 50 polls; far more means the loop is unbounded


class RecordingClock(base._Clock):
    """The fake clock from test_emulator_lesson001.py, plus a log of every sleep, merged with the fake app's adb log."""

    def __init__(self, log):
        super().__init__()
        self.log = log

    def sleep(self, s):
        self.log.append(("sleep", round(s, 3)))
        super().sleep(s)


class LateKeyboardFakeLessonApp(pending.EditingFakeLessonApp):
    """After each tap that focuses the explanation box, `dumpsys input_method` reports the keyboard as not shown for
    the next `late_polls` polls (late_polls=None: never shown), then reports the real state."""

    def __init__(self, late_polls=3, late_reply="mInputShown=false", **kwargs):
        self.late_polls = late_polls
        self.late_reply = late_reply
        self.log = []
        self.late_left = 0
        self.edit_field_taps = 0
        self.polls_since_tap = 0
        super().__init__(**kwargs)

    def adb(self, *args, timeout=35):
        a = tuple(args)
        if a[:3] == ("shell", "input", "tap") and self.open:
            row = int(a[4]) // 100
            action = self.targets.get(row, (False, None))[1]
            result = super().adb(*args, timeout=timeout)
            if action == ("lesson-field",) and self.focus == "lesson":
                self.edit_field_taps += 1
                self.late_left = self.late_polls
                self.polls_since_tap = 0
                self.log.append(("tap-field",))
            return result
        if a[:3] == DUMPSYS_IME:
            self.log.append(("dumpsys",))
            if self.late_left is None or self.late_left > 0:
                self.polls_since_tap += 1
                if self.polls_since_tap > MAX_IME_POLLS_PER_EDIT:
                    raise AssertionError("dumpsys input_method polled more than "
                                         f"{MAX_IME_POLLS_PER_EDIT} times after one edit tap: the IME wait is unbounded")
                if self.late_left is not None:
                    self.late_left -= 1
                return self.late_reply
            return super().adb(*args, timeout=timeout)
        if a == ALT_END:
            self.log.append(("alt-end", self.late_left))
            self.late_left = 0  # after the cursor key the keyboard reports its real state again
            return super().adb(*args, timeout=timeout)
        if a[:3] == ("shell", "input", "text"):
            self.log.append(("text",))
        return super().adb(*args, timeout=timeout)


def edit_windows(log):
    """For each edit-field tap, the log entries from that tap up to (not including) the next edit-field tap."""
    starts = [i for i, e in enumerate(log) if e == ("tap-field",)]
    return [log[s:(starts[n + 1] if n + 1 < len(starts) else len(log))] for n, s in enumerate(starts)]


class ImeSettleWaitTest(unittest.TestCase):
    setUp, tearDown = base.FakeRunTest.setUp, base.FakeRunTest.tearDown

    def run_with(self, app):
        clock = RecordingClock(app.log)
        smoke.adb = app.adb
        smoke.hierarchy = app.render
        smoke.read_prefs = lambda **_: app.prefs()
        smoke.history = lambda **_: base.LOOKUP
        smoke.time = clock
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            smoke.lesson001_steps(base.LOOKUP)
            smoke.lesson001_pending_edit_steps(base.LOOKUP)
        self.output = out.getvalue()
        return app

    def windows(self, app):
        wins = edit_windows(app.log)
        # Only windows that contain Alt+DPAD_DOWN are append_lesson_explanation edits (text A, then text B).
        edits = [w for w in wins if any(e[0] == "alt-end" for e in w)]
        self.assertEqual(len(edits), 2, "the pending-edit step edits the explanation box twice (text A, text B)")
        return edits

    def test_alt_dpad_down_waits_until_the_keyboard_reports_shown(self):
        app = self.run_with(LateKeyboardFakeLessonApp(late_polls=3))
        for win in self.windows(app):
            alt = next(i for i, e in enumerate(win) if e[0] == "alt-end")
            before = win[:alt]
            self.assertGreaterEqual(before.count(("dumpsys",)), 4,
                                    "the script must keep polling dumpsys input_method while the keyboard is not shown")
            self.assertEqual(win[alt][1], 0, "Alt+DPAD_DOWN was sent while the keyboard still reported not shown")
            # 0.3 s settle after the keyboard is shown, before Alt+DPAD_DOWN
            self.assertIn(("sleep", 0.3), before, "no 0.3 s settle sleep between the keyboard showing and Alt+DPAD_DOWN")
            last_poll = max(i for i, e in enumerate(before) if e == ("dumpsys",))
            self.assertIn(("sleep", 0.3), before[last_poll:], "the 0.3 s settle must come after the last keyboard poll")
            # 0.2 s after Alt+DPAD_DOWN, before the first typed chunk
            first_text = next(i for i, e in enumerate(win) if e[0] == "text")
            self.assertGreater(first_text, alt)
            self.assertIn(("sleep", 0.2), win[alt + 1:first_text], "no 0.2 s sleep between Alt+DPAD_DOWN and typing")
        self.assertEqual(app.field, smoke.LESSON_EXPLANATION_B)
        self.assertEqual(app.saved_expl, smoke.LESSON_EXPLANATION_B)

    def assert_bounded_when_keyboard_never_reports_shown(self, late_reply):
        app = self.run_with(LateKeyboardFakeLessonApp(late_polls=None, late_reply=late_reply))
        for win in self.windows(app):
            alt = next(i for i, e in enumerate(win) if e[0] == "alt-end")
            polls = win[:alt].count(("dumpsys",))
            self.assertGreater(polls, 1, "the wait must poll at least once")
            self.assertLessEqual(polls, MAX_IME_POLLS_PER_EDIT)
            slept = sum(e[1] for e in win[:alt] if e[0] == "sleep")
            self.assertGreaterEqual(slept, 4.5, "the wait must last about its 5 s deadline (fake clock reads advance it too) when the keyboard never shows")
            self.assertLessEqual(slept, 6.0, "the wait must stop at its 5 s deadline (plus the 0.3 s settle)")
        self.assertEqual(app.saved_expl, smoke.LESSON_EXPLANATION_B, "the edit still completes after the deadline")

    def test_keyboard_never_shown_stops_at_the_deadline_and_continues(self):
        self.assert_bounded_when_keyboard_never_reports_shown("mInputShown=false")

    def test_unexpected_dumpsys_output_stops_at_the_deadline_and_continues(self):
        for reply in ("", "Input method service not ready"):
            with self.subTest(dumpsys_reply=reply):
                self.assert_bounded_when_keyboard_never_reports_shown(reply)


class TimedClock(RecordingClock):
    """RecordingClock plus every monotonic() reading, so the 5 s IME deadline can be checked on the fake clock."""

    def monotonic(self):
        value = super().monotonic()
        self.log.append(("mono", value))
        return value


class ImeSettleTimingPinTest(unittest.TestCase):
    setUp, tearDown = base.FakeRunTest.setUp, base.FakeRunTest.tearDown

    def run_never_shown(self):
        app = LateKeyboardFakeLessonApp(late_polls=None, late_reply="mInputShown=false")
        clock = TimedClock(app.log)
        smoke.adb = app.adb
        smoke.hierarchy = app.render
        smoke.read_prefs = lambda **_: app.prefs()
        smoke.history = lambda **_: base.LOOKUP
        smoke.time = clock
        with contextlib.redirect_stdout(io.StringIO()):
            smoke.lesson001_steps(base.LOOKUP)
            smoke.lesson001_pending_edit_steps(base.LOOKUP)
        wins = edit_windows(app.log)
        edits = [w for w in wins if any(e[0] == "alt-end" for e in w)]
        self.assertEqual(len(edits), 2)
        return edits

    def test_ime_poll_interval_is_exactly_0_1_seconds(self):
        for win in self.run_never_shown():
            alt = next(i for i, e in enumerate(win) if e[0] == "alt-end")
            polls = [i for i, e in enumerate(win[:alt]) if e == ("dumpsys",)]
            self.assertGreater(len(polls), 2)
            for start, end in zip(polls, polls[1:]):
                sleeps = [e[1] for e in win[start + 1:end] if e[0] == "sleep"]
                self.assertEqual(sleeps, [0.1], "each wait between keyboard polls is exactly 0.1 s")

    def test_ime_deadline_is_exactly_5_seconds_on_the_fake_clock(self):
        for win in self.run_never_shown():
            alt = next(i for i, e in enumerate(win) if e[0] == "alt-end")
            before = win[:alt]
            first_poll = next(i for i, e in enumerate(before) if e == ("dumpsys",))
            starts = [e[1] for e in before[:first_poll] if e[0] == "mono"]
            self.assertEqual(len(starts), 1, "the deadline is the monotonic reading just before the first keyboard poll")
            start = starts[0]
            checks = [e[1] for e in before[first_poll:] if e[0] == "mono"]
            self.assertGreaterEqual(len(checks), 2)
            self.assertLess(checks[-2], start + 5, "the wait is still going before 5 s have passed on the fake clock")
            self.assertGreaterEqual(checks[-1], start + 5, "the wait stops once 5 s have passed on the fake clock")
            self.assertLess(checks[-1], start + 5.2, "the stop is the first check at or after the 5 s deadline")


class UnroundedTimedClock(TimedClock):
    """TimedClock, but sleep durations are logged exactly as passed, without rounding to 3 decimals."""

    def sleep(self, s):
        self.log.append(("sleep", s))
        base._Clock.sleep(self, s)


class ImeSettlePrecisionPinTest(unittest.TestCase):
    """Pins the IME poll sleep exactly, and pins the 5 s deadline as tightly as this fake clock allows.

    The fake clock advances 0.01 s on every monotonic() call. With a 0.1 s poll, the check just before the
    wait stops is 4.96 s after the deadline reading, and the check that stops it is 5.07 s after it.
    Any deadline D with 4.96 < D <= 5.07 therefore stops on that same check and cannot be told apart here.
    That includes 5.01 and 5.05. Deadlines at or below 4.96 s, or above 5.07 s, stop on a different check
    and fail these assertions. The poll interval itself is compared exactly, with no rounding.
    """

    setUp, tearDown = base.FakeRunTest.setUp, base.FakeRunTest.tearDown

    def run_never_shown(self):
        app = LateKeyboardFakeLessonApp(late_polls=None, late_reply="mInputShown=false")
        clock = UnroundedTimedClock(app.log)
        smoke.adb = app.adb
        smoke.hierarchy = app.render
        smoke.read_prefs = lambda **_: app.prefs()
        smoke.history = lambda **_: base.LOOKUP
        smoke.time = clock
        with contextlib.redirect_stdout(io.StringIO()):
            smoke.lesson001_steps(base.LOOKUP)
            smoke.lesson001_pending_edit_steps(base.LOOKUP)
        wins = edit_windows(app.log)
        edits = [w for w in wins if any(e[0] == "alt-end" for e in w)]
        self.assertEqual(len(edits), 2)
        return edits

    def test_ime_poll_sleep_is_exactly_0_1_seconds_unrounded(self):
        for win in self.run_never_shown():
            alt = next(i for i, e in enumerate(win) if e[0] == "alt-end")
            polls = [i for i, e in enumerate(win[:alt]) if e == ("dumpsys",)]
            self.assertGreater(len(polls), 2)
            for start, end in zip(polls, polls[1:]):
                sleeps = [e[1] for e in win[start + 1:end] if e[0] == "sleep"]
                self.assertEqual(sleeps, [0.1], "each keyboard poll sleep is exactly 0.1 s, recorded without rounding")

    def test_ime_deadline_stops_on_the_fake_clock_check_that_brackets_5_seconds(self):
        for win in self.run_never_shown():
            alt = next(i for i, e in enumerate(win) if e[0] == "alt-end")
            before = win[:alt]
            first_poll = next(i for i, e in enumerate(before) if e == ("dumpsys",))
            starts = [e[1] for e in before[:first_poll] if e[0] == "mono"]
            self.assertEqual(len(starts), 1)
            start = starts[0]
            checks = [e[1] for e in before[first_poll:] if e[0] == "mono"]
            self.assertGreaterEqual(len(checks), 2)
            self.assertAlmostEqual(checks[-2] - start, 4.96, places=6,
                                   msg="the last check that keeps waiting is 4.96 s after the deadline reading")
            self.assertAlmostEqual(checks[-1] - start, 5.07, places=6,
                                   msg="the check that stops the wait is 5.07 s after the deadline reading")
            self.assertLess(checks[-2] - start, 5)
            self.assertGreaterEqual(checks[-1] - start, 5)


if __name__ == "__main__":
    unittest.main()
