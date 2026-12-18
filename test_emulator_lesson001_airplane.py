"""EMU-06 follow-up: airplane mode before Lesson 001. Tests that need no emulator.

Finding (base 0d8182c2): emulator_local_chat_smoke.py switched airplane mode on only AFTER the no-model lookup and the
Lesson 001 steps, so the lesson ran on whatever network the emulator had. It now enters airplane mode before the first
launch, checks the setting before and after the lesson, and restores the emulator's original network state when the
script ends. These tests check the script's logic against the shared fake lesson app and a recording adb; they are NOT an
emulator run and do not prove that Android really cuts the network.
Written by Muskegon (Grok Bot) for Mitch. LOCAL ONLY, 144 HOLD.
"""
import contextlib
import io
import unittest

import test_emulator_lesson001 as base

smoke = base.smoke
SETTING = ["shell", "settings", "get", "global", "airplane_mode_on"]


class AirplaneFakeApp(base.FakeLessonApp):
    """The shared fake lesson app plus the airplane_mode_on setting. airplane_off_after_starts=N turns the setting off when
    the app has been started N times (a broken device or a stray toggle in the middle of the lesson)."""

    def __init__(self, airplane="1", airplane_off_after_starts=None, **kw):
        self.airplane, self.airplane_off_after_starts, self.app_starts = airplane, airplane_off_after_starts, 0
        super().__init__(**kw)

    def start(self, barrier=False):
        self.app_starts += 1
        if self.airplane_off_after_starts is not None and self.app_starts > self.airplane_off_after_starts:
            self.airplane = "0"
        super().start(barrier)


class AirplaneLessonStepsTest(base._FakeRunBase):
    def test_lesson_runs_with_airplane_mode_checked_before_and_after(self):
        app = self.run_with(AirplaneFakeApp())
        lines = [l for l in self.output.splitlines() if l.strip()]
        self.assertTrue(all(l.startswith("UI PASS") for l in lines), lines)
        first = next(i for i, l in enumerate(lines) if "airplane mode is on before Lesson 001 starts" in l)
        opened = next(i for i, l in enumerate(lines) if "Lesson 001 opened with no model" in l)
        last = next(i for i, l in enumerate(lines) if "airplane mode was still on after the lesson steps" in l)
        self.assertLess(first, opened, "the airplane check comes before the lesson is opened")
        self.assertEqual(last, len(lines) - 1, "the final airplane check is the last line")
        self.assertEqual(app.saved_progress, "2,1,1")

    def test_airplane_mode_off_before_the_lesson_stops_it_before_any_step(self):
        out = self.assert_stops(AirplaneFakeApp(airplane="0"), "Airplane mode is not on before Lesson 001 starts")
        self.assertNotIn("Lesson 001 opened", out)
        self.assertEqual(out, "", "no UI PASS line may be printed for a lesson that did not start offline")

    def test_an_unreadable_setting_is_not_treated_as_on(self):
        for odd in ("", "null", "off", "10", "1 "):
            with self.subTest(odd=odd):
                app = AirplaneFakeApp(airplane=odd)
                smoke.adb = app.adb
                with self.assertRaises(AssertionError) as ctx:
                    smoke.require_airplane_mode("now")
                self.assertIn("Airplane mode is not on now", str(ctx.exception))
                self.assertIn(repr(odd), str(ctx.exception))
        smoke.adb = AirplaneFakeApp().adb  # restored by tearDown

    def test_airplane_mode_dropping_during_the_lesson_stops_the_smoke(self):
        # Two restarts happen inside the lesson steps; the setting goes off after the second app start.
        out = self.assert_stops(AirplaneFakeApp(airplane_off_after_starts=3), "Airplane mode is not on after the lesson steps")
        self.assertIn("UI PASS: Lesson 001 never entered the chat", out)
        self.assertNotIn("airplane mode was still on after the lesson steps", out)


class NetworkStateHelpersTest(unittest.TestCase):
    def setUp(self):
        self.saved = (smoke.adb, smoke._network_before)
        self.calls, self.settings = [], {"airplane_mode_on": "0", "wifi_on": "1", "mobile_data": "1"}
        self.fail_on = None
        smoke._network_before = None
        smoke.adb = self.adb

    def tearDown(self):
        smoke.adb, smoke._network_before = self.saved

    def adb(self, *args, timeout=35):
        args = tuple(args)
        self.calls.append(args)
        if self.fail_on and self.fail_on in args:
            raise RuntimeError("adb failed")
        if args[:4] == ("shell", "settings", "get", "global"):
            return self.settings[args[4]]
        if args == ("shell", "cmd", "connectivity", "airplane-mode", "enable"):
            self.settings["airplane_mode_on"] = "1"
        if args == ("shell", "cmd", "connectivity", "airplane-mode", "disable"):
            self.settings["airplane_mode_on"] = "0"
        if args == ("shell", "svc", "wifi", "disable"):
            self.settings["wifi_on"] = "0"
        if args == ("shell", "svc", "wifi", "enable"):
            self.settings["wifi_on"] = "1"
        if args == ("shell", "svc", "data", "disable"):
            self.settings["mobile_data"] = "0"
        if args == ("shell", "svc", "data", "enable"):
            self.settings["mobile_data"] = "1"
        return ""

    def test_enter_turns_airplane_mode_wifi_and_data_off_and_verifies_it(self):
        smoke.remember_network_state()
        self.calls.clear()
        smoke.enter_airplane_mode()
        self.assertEqual(self.calls[:3], [("shell", "cmd", "connectivity", "airplane-mode", "enable"),
                                          ("shell", "svc", "wifi", "disable"), ("shell", "svc", "data", "disable")])
        self.assertEqual(self.calls[3], tuple(SETTING), "the setting is read back, not assumed")
        self.assertEqual(self.settings, {"airplane_mode_on": "1", "wifi_on": "0", "mobile_data": "0"})

    def test_enter_fails_when_the_setting_does_not_turn_on(self):
        self.adb = lambda *a, **k: "0" if tuple(a) == tuple(SETTING) else ""
        smoke.adb = self.adb
        with self.assertRaises(AssertionError) as ctx:
            smoke.enter_airplane_mode()
        self.assertIn("Airplane mode is not on after enabling it", str(ctx.exception))

    def test_restore_puts_back_the_original_state(self):
        smoke.remember_network_state()
        smoke.enter_airplane_mode()
        smoke.restore_network_state()
        self.assertEqual(self.settings, {"airplane_mode_on": "0", "wifi_on": "1", "mobile_data": "1"})

    def test_restore_leaves_airplane_mode_on_when_it_was_already_on(self):
        self.settings.update(airplane_mode_on="1", wifi_on="0", mobile_data="0")
        smoke.remember_network_state()
        smoke.enter_airplane_mode()
        self.calls.clear()
        smoke.restore_network_state()
        self.assertEqual(self.calls, [], "nothing to put back")
        self.assertEqual(self.settings["airplane_mode_on"], "1")

    def test_the_first_remembered_state_wins(self):
        smoke.remember_network_state()
        smoke.enter_airplane_mode()
        smoke.remember_network_state()  # a second call must not record the already-changed state
        smoke.restore_network_state()
        self.assertEqual(self.settings["airplane_mode_on"], "0")

    def test_restore_skips_settings_it_could_not_read_and_does_nothing_if_nothing_was_remembered(self):
        smoke.restore_network_state()
        self.assertEqual(self.calls, [])
        self.settings.update(airplane_mode_on="null", wifi_on="null", mobile_data="null")
        smoke.remember_network_state()
        self.calls.clear()
        smoke.restore_network_state()
        self.assertEqual(self.calls, [])

    def test_restore_never_raises(self):
        smoke.remember_network_state()
        smoke.enter_airplane_mode()
        self.fail_on = "airplane-mode"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            smoke.restore_network_state()  # must not raise: it runs in a finally block and must not hide the real failure
        self.assertIn("NOTE: network state restore skipped", out.getvalue())


class MainOrderTest(unittest.TestCase):
    def setUp(self):
        self.source = base.SCRIPT.read_text(encoding="utf-8")
        self.body = self.source[self.source.index("def main():"):]

    def test_airplane_mode_is_entered_before_the_first_launch_and_the_lesson(self):
        remember = self.body.index("remember_network_state()")
        enter = self.body.index("enter_airplane_mode()")
        clear = self.body.index('adb("shell", "pm", "clear", APP)')
        first_launch = self.body.index("root = launch()")
        lesson = self.body.index("lesson001_steps(saved_lookup)")
        model = self.body.index('private_command(f"mkdir -p no_backup/verified-model')
        self.assertTrue(remember < enter < first_launch < lesson < model, (remember, enter, first_launch, lesson, model))
        self.assertLess(enter, clear)
        self.assertEqual(self.body.count("enter_airplane_mode()"), 1)

    def test_model_steps_only_require_airplane_mode_they_do_not_switch_it_on_late(self):
        self.assertNotIn('"airplane-mode", "enable"', self.body, "the enable command lives only in enter_airplane_mode()")
        late = self.body.index('require_airplane_mode("before the model steps")')
        self.assertGreater(late, self.body.index("lesson001_steps(saved_lookup)"))

    def test_original_state_is_restored_on_every_exit(self):
        tail = self.source[self.source.index('if __name__ == "__main__":'):]
        self.assertRegex(tail, r"try:\n\s+main\(\)\n\s+finally:\n\s+restore_network_state\(\)")

    def test_lesson_steps_check_airplane_mode_first_and_last(self):
        steps = self.source[self.source.index("def lesson001_steps"):self.source.index("def lesson_signature")]
        self.assertLess(steps.index('require_airplane_mode("before Lesson 001 starts")'), steps.index("launch_lesson_app(hold_saves=True)"))
        self.assertGreater(steps.index('require_airplane_mode("after the lesson steps")'), steps.index("never entered the chat"))


if __name__ == "__main__":
    unittest.main()
