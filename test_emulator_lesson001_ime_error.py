"""IME wait in append_lesson_explanation(): an adb failure while polling the keyboard stops the edit.

Covers the last open item in Muskegon's 1 January 2027 settle-test review ("IME errors raised by adb are also
untested"). append_lesson_explanation() polls `dumpsys input_method` after the edit tap. If that adb call fails
(non-zero exit or timeout), the error must propagate: the script must NOT treat the failure as "keyboard shown" or
"deadline passed" and go on to send Alt+DPAD_DOWN and type into a box it could not check.

Offline tests against the scripted fake Lesson 001 app; no emulator is run. They check the script's logic only and are
NOT emulator evidence. Written by Lil Sibling (Grok Bot) for Mitch from Muskegon's (Grok Bot) coverage-gap report.
LOCAL ONLY, 144 HOLD.
"""
import contextlib
import io
import subprocess
import unittest

import test_emulator_lesson001 as base
import test_emulator_lesson001_ime_settle as ime

smoke = base.smoke


class FailingKeyboardPollApp(ime.LateKeyboardFakeLessonApp):
    """The first `dumpsys input_method` poll that comes straight after an edit-field tap (the IME wait in
    append_lesson_explanation; type_lesson_explanation types before it polls, so its poll does not qualify) raises
    `error`, as the real adb() wrapper's subprocess.check_output would, instead of answering."""

    def __init__(self, error, **kwargs):
        self.error = error
        self.raised = 0
        super().__init__(late_polls=3, **kwargs)

    def adb(self, *args, timeout=35):
        if tuple(args[:3]) == ime.DUMPSYS_IME and self.raised == 0 and self.log and self.log[-1] == ("tap-field",):
            self.raised += 1
            self.log.append(("dumpsys-error",))
            raise self.error
        return super().adb(*args, timeout=timeout)


class ImeAdbErrorTest(unittest.TestCase):
    setUp, tearDown = base.FakeRunTest.setUp, base.FakeRunTest.tearDown

    def run_until_error(self, error):
        app = FailingKeyboardPollApp(error)
        smoke.adb = app.adb
        smoke.hierarchy = app.render
        smoke.read_prefs = lambda **_: app.prefs()
        smoke.history = lambda **_: base.LOOKUP
        smoke.time = ime.RecordingClock(app.log)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(type(error)) as caught:
            smoke.lesson001_steps(base.LOOKUP)
            smoke.lesson001_pending_edit_steps(base.LOOKUP)
        self.assertIs(caught.exception, error, "the adb error itself must reach the caller, not a replacement")
        return app

    def assert_nothing_sent_after_the_failed_poll(self, app):
        self.assertEqual(app.raised, 1, "the fake must have raised exactly once during the IME wait")
        failed = app.log.index(("dumpsys-error",))
        self.assertEqual(app.log[failed - 1], ("tap-field",), "the failing poll must be the IME wait right after the edit tap")
        after = app.log[failed + 1:]
        self.assertFalse(any(e[0] == "alt-end" for e in after), "Alt+DPAD_DOWN was sent after the keyboard poll failed")
        self.assertFalse(any(e[0] == "text" for e in after), "text was typed after the keyboard poll failed")
        self.assertFalse(any(e == ("dumpsys",) for e in after), "the IME wait kept polling after adb failed")
        self.assertNotIn(("sleep", 0.3), after, "the 0.3 s settle ran after the keyboard poll failed")

    def test_failed_keyboard_poll_propagates_and_stops_the_edit(self):
        app = self.run_until_error(subprocess.CalledProcessError(1, ["adb", *ime.DUMPSYS_IME], output="error: device offline"))
        self.assert_nothing_sent_after_the_failed_poll(app)

    def test_timed_out_keyboard_poll_propagates_and_stops_the_edit(self):
        app = self.run_until_error(subprocess.TimeoutExpired(["adb", *ime.DUMPSYS_IME], 35))
        self.assert_nothing_sent_after_the_failed_poll(app)


if __name__ == "__main__":
    unittest.main()
