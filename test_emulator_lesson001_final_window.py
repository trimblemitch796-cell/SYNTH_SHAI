"""SHAI gate 3 review (A1) regressions for the Lesson 001 smoke's held-save check.

1. A duplicate save that takes the spare release token during the FINAL sleep of the 2 s window (seen at 1.8 s, taken at
   1.9 s) must FAIL the check: the token is looked at once more after the window, before the 'rm -f' cleanup.
2. The full synthetic lesson run with a second explanation save accepted at 1.9 s into that window must stop.
3. An extra save that starts without touching the token must still stop the run: the start count is read again
   after the window (before the restart).
A scheduled fake clock and a fake device run the real smoke helpers; no ADB, emulator or phone is used.
Based on SHAI's replay probe (A/probe_final_sleep.py). Fix and tests: Lil Sibling (Grok Bot); original work: Muskegon.
"""
import contextlib
import heapq
import io
import unittest
from unittest.mock import patch

import test_emulator_lesson001 as base

smoke = base.smoke


class ScheduledClock:
    """time.monotonic() only moves when the script sleeps; events fire at their scheduled time inside a sleep."""

    def __init__(self):
        self.now = 0.0
        self.events = []
        self.serial = 0

    def monotonic(self):
        return self.now

    def at(self, when, action):
        self.serial += 1
        heapq.heappush(self.events, (round(when, 6), self.serial, action))

    def sleep(self, seconds):
        target = round(self.now + seconds, 6)
        while self.events and self.events[0][0] <= target:
            self.now, _, action = heapq.heappop(self.events)
            action()
        self.now = target


class TokenDevice:
    """Only the spare release token and the published start count. consume_after=None: nothing takes the token."""

    def __init__(self, clock, consume_after, starts=1):
        self.clock, self.consume_after, self.starts = clock, consume_after, starts
        self.token = False
        self.observations = []

    def consume(self):
        self.token = False

    def adb(self, *args, **kwargs):
        cmd = args[1]
        if smoke.LESSON_STARTS_FILE in cmd:
            return str(self.starts)
        if ": > " in cmd:
            self.token = True
            if self.consume_after is not None:
                self.clock.at(self.clock.now + self.consume_after, self.consume)
            return ""
        if "if [ -e " in cmd:
            self.observations.append(self.clock.now)
            return "present" if self.token else "absent"
        if "rm -f " in cmd:
            self.token = False
            return ""
        raise AssertionError(args)


def run_direct(consume_after, starts=1, expected_starts=1):
    clock = ScheduledClock()
    device = TokenDevice(clock, consume_after, starts)
    out = io.StringIO()
    with patch.object(smoke, "time", clock), patch.object(smoke, "adb", device.adb), contextlib.redirect_stdout(out):
        smoke.assert_no_held_save("direct check", expected_starts, seconds=2)
    return device, out.getvalue()


class LateDuplicateApp(base.FakeLessonApp):
    """Correct app, plus ONE extra explanation save that arrives 'delay' seconds into the spare-token window after the
    explanation save. take_token=True: it is held at the barrier and takes the spare token (SHAI's probe).
    take_token=False: it starts (and is counted) but never touches the token, e.g. a save that skipped the barrier."""

    def __init__(self, clock, delay=1.9, take_token=True):
        self.clock, self.delay, self.take_token = clock, delay, take_token
        self.armed = False
        super().__init__()

    def extra_save(self):
        if self.take_token:
            super().begin("explanation", smoke.LESSON_EXPLANATION)
            super().poll()
        else:
            self.accepted["explanation"] += 1
            self.starts += 1
            self.commit("explanation", smoke.LESSON_EXPLANATION)

    def adb(self, *args, **kwargs):
        result = super().adb(*args, **kwargs)
        if (len(args) == 2 and ": > " in args[1] and self.pending is None
                and self.barrier and self.saved_expl is not None and not self.armed):
            self.armed = True
            self.clock.at(self.clock.now + self.delay, self.extra_save)
        return result


def run_lesson(app, clock):
    out = io.StringIO()
    with patch.object(smoke, "time", clock), patch.object(smoke, "adb", app.adb), \
            patch.object(smoke, "hierarchy", app.render), \
            patch.object(smoke, "read_prefs", lambda **kwargs: app.prefs()), \
            patch.object(smoke, "history", lambda **kwargs: base.LOOKUP), contextlib.redirect_stdout(out):
        try:
            smoke.lesson001_steps(base.LOOKUP)
        finally:
            run_lesson.output = out.getvalue()


class FinalWindowTest(unittest.TestCase):
    def test_token_taken_during_the_final_sleep_fails(self):
        with self.assertRaises(AssertionError) as ctx:
            run_direct(1.9)
        self.assertIn("still held", str(ctx.exception))

    def test_token_taken_exactly_at_the_deadline_fails(self):
        with self.assertRaises(AssertionError):
            run_direct(2.0)

    def test_token_taken_earlier_in_the_window_still_fails(self):
        with self.assertRaises(AssertionError):
            run_direct(1.7)

    def test_untaken_token_passes_and_is_looked_at_after_the_deadline(self):
        device, out = run_direct(None)
        self.assertIn("no further lesson save is held", out)
        self.assertGreaterEqual(device.observations[-1], 2.0)
        self.assertFalse(device.token)

    def test_extra_start_without_taking_the_token_fails_the_count_recheck(self):
        with self.assertRaises(AssertionError) as ctx:
            run_direct(None, starts=2, expected_starts=1)
        self.assertIn("started 2 lesson save(s)", str(ctx.exception))

    def test_full_lesson_with_a_late_duplicate_explanation_save_stops(self):
        clock = ScheduledClock()
        app = LateDuplicateApp(clock, delay=1.9, take_token=True)
        with self.assertRaises(AssertionError) as ctx:
            run_lesson(app, clock)
        self.assertIn("explanation save", str(ctx.exception))
        self.assertNotIn("never entered the chat", run_lesson.output)

    def test_full_lesson_with_an_extra_started_save_that_skips_the_token_stops(self):
        clock = ScheduledClock()
        app = LateDuplicateApp(clock, delay=1.0, take_token=False)
        with self.assertRaises(AssertionError) as ctx:
            run_lesson(app, clock)
        self.assertIn("started 2 lesson save(s)", str(ctx.exception))
        self.assertNotIn("never entered the chat", run_lesson.output)

    def test_full_lesson_on_a_correct_app_still_passes_with_the_scheduled_clock(self):
        clock = ScheduledClock()
        app = base.FakeLessonApp()
        run_lesson(app, clock)
        self.assertIn("never entered the chat", run_lesson.output)
        self.assertEqual(app.accepted, {"progress": 2, "explanation": 1})
        self.assertEqual(app.writes, {"progress": 2, "explanation": 1})


if __name__ == "__main__":
    unittest.main()
