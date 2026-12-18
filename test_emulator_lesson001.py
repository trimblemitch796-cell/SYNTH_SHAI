"""EMU-06 (Lesson 001 emulator steps): local tests for the smoke script's lesson helpers.

There is no emulator on this computer. These tests check the parsing helpers, that the script's texts equal the app's
Lesson001.kt, the step order inside main(), and run lesson001_steps() end to end against a small FAKE app (a scripted
model of the Lesson 001 dialog), including broken variants that must stop the smoke at the first failure.
The fake proves the script's logic only; it is NOT emulator evidence.
Written and tested by Pluto (Grok Bot) for Mitch.
"""
import importlib.util
import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent
SCRIPT = ROOT / "android-app" / "tools" / "emulator_local_chat_smoke.py"
LESSON_KT = ROOT / "android-app" / "app" / "src" / "main" / "java" / "org" / "tuuwanasavi" / "synthshai" / "Lesson001.kt"
HOOKS_KT = LESSON_KT.with_name("Lesson001TestHooks.kt")
spec = importlib.util.spec_from_file_location("emulator_local_chat_smoke_emu06", SCRIPT)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)
APP = smoke.APP
LOOKUP = [(True, "333"), (False, "DEFINE ... 144 HOLD")]


class FakeLessonApp:
    """Scripted model of the app's Lesson 001 dialog as MainActivity.kt builds it. Started with the barrier extra, a save
    stays pending (for any number of UI dumps) until the release token appears in app-private storage; the app then
    deletes the token and commits on the next dump. Flags model broken apps the smoke must catch:
    auto_release_after=N ends a held save by itself after N dumps (cap hit), takes_token=False never takes the token."""

    def __init__(self, buttons_lock=True, honour_barrier=True, auto_release_after=None, takes_token=True,
                 write_early=False, drop_chars=0):
        self.buttons_lock, self.honour_barrier = buttons_lock, honour_barrier
        self.auto_release_after, self.takes_token = auto_release_after, takes_token
        self.write_early, self.drop_chars = write_early, drop_chars
        self.saved_progress = None      # "a,p,c" as Lesson001.encode
        self.saved_expl = None
        self.barrier = False
        self.token = False              # files/shai_test_lesson_save_release exists
        self.releases = 0               # saves released by the test's token
        self.accepted = {"progress": 0, "explanation": 0}  # saves the app accepted (begin), counted independently
        self.writes = {"progress": 0, "explanation": 0}    # writes that completed (commit)
        self.starts = 0                 # files/shai_test_lesson_save_starts: saves started since the barrier launch
        self.publish_fails_from = None  # start number from which the app cannot publish its count (round 3)
        self.starts_file = None         # None: the count file holds self.starts; otherwise a fixed text (tests: "absent", "x1")
        self.starts_marker = False      # files/shai_test_lesson_save_starts.error exists
        self.lines = []
        self.start()

    # --- app lifecycle
    def start(self, barrier=False):
        self.barrier = barrier and self.honour_barrier
        if self.barrier:
            self.token = False          # Lesson001TestHooks.saveBarrier removes a stale token
            self.starts, self.starts_marker, self.starts_file = 0, False, None   # ... resets the count, clears the marker
        self.open = False
        self.pending = None             # (kind, value, dumps left)
        self.keyboard = False
        self.focus = None
        a, p, c = (0, 0, -1) if self.saved_progress is None else map(int, self.saved_progress.split(","))
        self.state = [a, p == 1, c]
        self.field = self.saved_expl or ""
        self.feedback_box = False

    def commit(self, kind, value):
        self.writes[kind] += 1
        if kind == "progress":
            self.saved_progress = value
        else:
            self.saved_expl = value

    def begin(self, kind, value):
        self.accepted[kind] += 1
        if self.barrier:
            self.starts += 1            # Lesson001SaveBarrier.await records each started save
            if self.publish_fails_from is not None and kind == "explanation" and self.starts >= self.publish_fails_from:
                self.starts_file, self.starts_marker = "absent", True   # round 3: failed write -> file removed + marker
            if self.write_early:
                self.commit(kind, value)
            self.pending = (kind, value, 0)
        else:
            self.commit(kind, value)

    def prefs(self):
        out = {"chat_history": "lookup", "chat_origins": "v2|U;R"}
        if self.saved_progress is not None:
            out["lesson001"] = self.saved_progress
        if self.saved_expl is not None:
            out["lesson001_explanation"] = self.saved_expl
        return out

    def poll(self, dumped=False):
        """One look by a held save at the barrier (Lesson001SaveBarrier.check). A UI dump also counts towards auto-release."""
        if not self.pending:
            return
        kind, value, dumps = self.pending
        released = self.token and self.takes_token
        if released:
            self.token, self.releases = False, self.releases + 1
        if released or (dumped and self.auto_release_after is not None and dumps >= self.auto_release_after):
            self.pending = None
            if not self.write_early:
                self.commit(kind, value)
        elif dumped:
            self.pending = (kind, value, dumps + 1)

    # --- screen
    def statuses(self):
        s = []
        if self.state[1]:
            s.append(smoke.LESSON_QUIZ_DONE)
        if self.pending:
            s.append(smoke.LESSON_SAVING)
        if self.saved_expl is not None and self.saved_expl == self.field and self.saved_expl.strip():
            s.append(smoke.LESSON_EXPLANATION_SAVED)
        return s

    def render(self):
        self.poll(dumped=True)
        self.targets = {}
        hier = ET.Element("hierarchy")
        rows = [0]

        def add(parent, text, cls="android.widget.TextView", enabled=True, action=None):
            y = rows[0] = rows[0] + 1
            node = ET.SubElement(parent, "node", {"package": APP, "text": text, "class": cls,
                                                  "enabled": "true" if enabled else "false", "clickable": "true" if action else "false",
                                                  # Unclipped controls must fit the dialog's horizontal bounds.
                                                  "bounds": f"[50,{y * 100}][1030,{y * 100 + 90}]"})
            if action:
                self.targets[y] = (enabled, action)
            return node

        main = ET.SubElement(hier, "node", {"package": APP, "class": "android.widget.FrameLayout", "bounds": "[0,0][1080,1920]"})
        add(main, "SYNTH_SHAI")
        add(main, smoke.LESSON_BUTTON, "android.widget.Button", action=("open",))
        add(main, "", "android.widget.EditText", action=("main-field",))
        if self.open:
            dlg = ET.SubElement(hier, "node", {"package": APP, "class": "android.view.View", "bounds": "[50,300][1030,1700]"})
            add(dlg, smoke.LESSON_TITLE)
            add(dlg, smoke.LESSON_QUESTION)
            locked = self.pending is not None and self.pending[0] == "progress"
            for i, o in enumerate(smoke.LESSON_OPTIONS):
                add(dlg, o, "android.widget.Button", enabled=not (locked and self.buttons_lock), action=("answer", i))
            if self.state[2] >= 0:
                add(dlg, smoke.LESSON_WRONG_FEEDBACK if self.state[2] != 1 else smoke.LESSON_RIGHT_FEEDBACK)
            for s in self.statuses():
                add(dlg, s)
            if self.state[1]:
                add(dlg, self.field, "android.widget.EditText", action=("lesson-field",))
                expl_pending = self.pending is not None and self.pending[0] == "explanation"
                add(dlg, smoke.LESSON_SAVE_BUTTON, "android.widget.Button", enabled=not expl_pending, action=("save",))
                if self.feedback_box:
                    add(dlg, smoke.LESSON_EXPLAIN_LABEL)
            add(dlg, smoke.LESSON_CLOSE, "android.widget.Button", action=("close",))
        return hier

    # --- adb
    airplane = "1"  # global airplane_mode_on as the smoke reads it (EMU-06 follow-up: the lesson must start in airplane mode)

    def adb(self, *args, timeout=35):
        a = list(args)
        if a == ["shell", "settings", "get", "global", "airplane_mode_on"]:
            return self.airplane
        if a[:3] == ["shell", "am", "force-stop"]:
            self.start()
            return ""
        if a[:3] == ["shell", "am", "start"]:
            if "--el" in a:
                assert a[a.index("--el") + 1] == smoke.LESSON_BARRIER_EXTRA
                assert int(a[a.index("--el") + 2]) == smoke.LESSON_BARRIER_MAX_MS
            self.start("--el" in a)
            return "Status: ok"
        if len(a) == 2 and a[0] == "shell" and a[1].startswith(f"run-as {APP} sh -c '"):
            cmd = a[1]
            if smoke.LESSON_STARTS_FILE in cmd:
                if self.starts_marker:
                    return "error-marker"
                return str(self.starts) if self.starts_file is None else self.starts_file
            assert smoke.LESSON_RELEASE_FILE in cmd, cmd
            if ": > " in cmd:
                self.token = True
                return ""
            if "rm -f " in cmd:
                self.token = False
                return ""
            if "if [ -e " in cmd:
                self.poll()  # the real app polls on its own (every 100 ms), not only when the UI is dumped
                return "present" if self.token else "absent"
        if a[:3] == ["shell", "input", "tap"]:
            row = int(a[4]) // 100
            enabled, action = self.targets.get(row, (False, None))
            if action and (enabled or not self.buttons_lock):
                self.act(action)
            return ""
        if a[:3] == ["shell", "input", "text"] and self.focus == "lesson":
            text = a[3].replace("%s", " ")
            if self.drop_chars:
                text, self.drop_chars = text[1:], self.drop_chars - 1
            self.field += text
            return ""
        if a[:3] == ["shell", "input", "keyevent"] and a[3] == "KEYCODE_BACK":
            if self.keyboard:
                self.keyboard = False
            else:
                self.open = False
            return ""
        if a[:3] == ["shell", "dumpsys", "input_method"]:
            return "mInputShown=true" if self.keyboard else "mInputShown=false"
        if a[:3] == ["shell", "input", "swipe"]:
            return ""
        raise AssertionError(f"unexpected adb call {a}")

    def act(self, action):
        kind = action[0]
        if kind == "open":
            self.open = True
        elif kind == "close":
            self.open = False
        elif kind == "answer":
            if self.pending is not None and self.buttons_lock:
                return  # the click handler's own pending re-check
            i = action[1]
            self.state = [self.state[0] + 1, self.state[1] or i == 1, i]
            self.begin("progress", f"{self.state[0]},{1 if self.state[1] else 0},{self.state[2]}")
        elif kind == "lesson-field":
            self.focus, self.keyboard = "lesson", True
        elif kind == "save":
            self.feedback_box = True
            self.begin("explanation", self.field)


class _Clock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, s):
        self.now += s

    def monotonic(self):
        self.now += 0.01
        return self.now


class FakeRunTest(unittest.TestCase):
    def setUp(self):
        self.saved = {k: getattr(smoke, k) for k in ("adb", "hierarchy", "read_prefs", "history", "time")}

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(smoke, k, v)

    def run_with(self, app):
        smoke.adb = app.adb
        smoke.hierarchy = app.render
        smoke.read_prefs = lambda **_: app.prefs()
        smoke.history = lambda **_: LOOKUP
        smoke.time = _Clock()
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                smoke.lesson001_steps(LOOKUP)
            finally:
                self.output = out.getvalue()
        return app

    def test_correct_app_passes_every_step(self):
        app = self.run_with(FakeLessonApp())
        lines = [l for l in self.output.splitlines() if l.strip()]
        self.assertTrue(all(l.startswith("UI PASS") for l in lines), lines)
        for needle in ("Lesson 001 opened with no model", "all three disabled answer buttons on screen together",
                       "the locked-answer tap started no second save", "stored progress is exactly 1,0,0",
                       "wrong answer shows", "explanation box stays hidden after a wrong answer", "stored progress is exactly 2,1,1",
                       "explanation box unlocked", "Lesson 001 reopened after an app restart", "progress restored after restart",
                       "explanation save pending", "explanation saved:", "explanation and its saved state restored after restart",
                       "never entered the chat"):
            self.assertTrue(any(needle in l for l in lines), needle)
        self.assertEqual(app.saved_progress, "2,1,1")
        self.assertEqual(app.saved_expl, smoke.LESSON_EXPLANATION)

    def assert_stops(self, app, message):
        with self.assertRaises(AssertionError) as ctx:
            self.run_with(app)
        self.assertIn(message, str(ctx.exception))
        return self.output

    def test_buttons_that_do_not_lock_stop_the_smoke(self):
        out = self.assert_stops(FakeLessonApp(buttons_lock=False), "not seen locked")
        self.assertIn("UI PASS: Lesson 001 opened with no model", out)
        self.assertNotIn("stored progress", out, "must stop at the first failure")

    def test_a_barrier_that_does_not_hold_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(auto_release_after=0), "not seen locked")

    def test_pending_that_ends_before_the_locked_tap_is_checked_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(auto_release_after=1), "save finished before the tap on a locked answer could be checked")

    def test_a_save_that_ended_before_the_release_stops_the_smoke(self):
        # Held through the locked-answer checks, then ends by itself (cap) just before the test releases it: the token stays.
        class CapHitBeforeRelease(FakeLessonApp):
            def adb(self, *args, timeout=35):
                if len(args) == 2 and ": > " in args[1] and self.pending:
                    self.pending = None
                    self.commit("progress", "1,0,0")
                return super().adb(*args, timeout=timeout)

        out = self.assert_stops(CapHitBeforeRelease(), "did not take the release token for the answer 0 save")
        self.assertIn("the locked-answer tap started no second save", out)

    def test_an_app_that_never_takes_the_release_token_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(takes_token=False), "did not take the release token")

    def test_release_like_app_ignoring_the_barrier_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(honour_barrier=False), "not seen locked")

    def test_the_test_releases_each_held_save_exactly_once(self):
        app = self.run_with(FakeLessonApp())
        self.assertEqual(app.releases, 3, "two answer saves and one explanation save")
        self.assertFalse(app.token, "no release token left behind")
        self.assertIn("UI PASS: the second Save tap started no second save", self.output)
        self.assertEqual(app.starts, 1, "one explanation save started since the last barrier launch")

    def test_a_second_save_tap_that_is_accepted_stops_the_smoke(self):
        class SecondSaveWins(FakeLessonApp):
            def act(self, action):
                if action[0] == "save" and self.pending is not None:
                    self.pending = None
                    self.commit("explanation", self.field)  # a second save that skips the barrier
                    return
                super().act(action)

        app = SecondSaveWins()
        app.buttons_lock = True
        smoke_tap = smoke.tap
        try:
            # Let taps reach the handler even on a disabled Save, as a broken app would.
            def tap(node):
                row = int(re.findall(r"-?\d+", node.get("bounds"))[1]) // 100
                enabled, action = app.targets.get(row, (False, None))
                if action and action[0] == "save":
                    app.act(action)
                    return
                smoke_tap(node)
            smoke.tap = tap
            self.assert_stops(app, "second Save tap during the held explanation save was not rejected")
        finally:
            smoke.tap = smoke_tap

    def test_cleanup_releases_any_held_save_and_removes_the_token(self):
        app = FakeLessonApp()
        clock = _Clock()
        clock.sleep = lambda _s: app.poll()  # the real app polls the token while the script sleeps
        smoke.adb, smoke.time = app.adb, clock
        app.start(True)
        app.open, app.state = True, [1, False, 0]
        app.begin("progress", "1,0,0")
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            smoke.end_lesson_save_hold()
        self.assertIsNone(app.pending, "the held save was released")
        self.assertEqual(app.saved_progress, "1,0,0")
        self.assertEqual(app.releases, 1)
        self.assertFalse(app.token, "no token left to release a later save")

        def broken(*_a, **_k):
            raise smoke.subprocess.CalledProcessError(1, "adb")
        smoke.adb = broken
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            smoke.end_lesson_save_hold()  # must not raise over the original failure
        self.assertIn("cleanup skipped", out.getvalue())

    def test_saving_shown_after_the_write_already_happened_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(write_early=True), "Progress was written while 'Saving…' was still shown")

    def test_lost_input_characters_stop_the_smoke(self):
        out = self.assert_stops(FakeLessonApp(drop_chars=1), "emulator input lost characters")
        self.assertIn("progress restored after restart", out)


class _FakeRunBase(unittest.TestCase):
    setUp, tearDown = FakeRunTest.setUp, FakeRunTest.tearDown
    run_with, assert_stops = FakeRunTest.run_with, FakeRunTest.assert_stops


class ShaiProbeRegressionTest(_FakeRunBase):
    """SHAI's review of 97f7361 (probes_script/probe_claims.py): three fake-app variants that the 97f7361 script passed with
    all 34 UI PASS lines. Each must now stop the smoke. Synthetic geometry and handler behaviour, not Android evidence.
    Round 2 by Lil Sibling (Grok Bot) for Mitch, from SHAI's probes."""

    def test_clipped_second_save_is_not_tapped_and_stops_the_smoke(self):
        class ClippedSecondSave(FakeLessonApp):
            def __init__(self):
                self.missed_second_taps = []
                super().__init__()

            def render(self):
                root = super().render()
                if self.pending and self.pending[0] == "explanation":
                    smoke.control(smoke.dialog_root(root), smoke.LESSON_SAVE_BUTTON).set("bounds", "[50,1800][1030,1890]")
                return root

            def adb(self, *args, timeout=35):
                if self.pending and self.pending[0] == "explanation" and args[:3] == ("shell", "input", "tap"):
                    if int(args[4]) >= 1700:
                        self.missed_second_taps.append(list(map(int, args[3:5])))
                        return ""
                return super().adb(*args, timeout=timeout)

        app = ClippedSecondSave()
        out = self.assert_stops(app, "could not reach disabled, fully visible control")
        self.assertEqual(app.missed_second_taps, [], "no tap is sent to a clipped target")
        self.assertNotIn("second Save tap started no second save", out)

    def test_pending_answers_and_saving_off_screen_stop_the_smoke(self):
        class InvisibleAnswers(FakeLessonApp):
            def render(self):
                root = super().render()
                if self.pending and self.pending[0] == "progress":
                    dialog = smoke.dialog_root(root)
                    for text in smoke.LESSON_OPTIONS:
                        smoke.control(dialog, text).set("bounds", "[50,2000][1030,2090]")
                    for node in dialog.iter("node"):
                        if smoke.label(node) == smoke.LESSON_SAVING:
                            node.set("bounds", "[0,0][0,0]")
                    assert smoke.answers_locked(smoke.lesson_view(root)), "the old tree-only check would still pass"
                return root

        out = self.assert_stops(InvisibleAnswers(), "not seen locked with 'Saving…' on screen")
        self.assertNotIn("locked-answer tap", out)

    def test_saving_visible_but_one_answer_off_screen_stops_the_smoke(self):
        class OneAnswerOffScreen(FakeLessonApp):
            def render(self):
                root = super().render()
                if self.pending and self.pending[0] == "progress":
                    smoke.control(smoke.dialog_root(root), smoke.LESSON_OPTIONS[2]).set("bounds", "[50,1650][1030,1760]")
                return root

        self.assert_stops(OneAnswerOffScreen(), "not seen locked with 'Saving…' on screen")

    def test_a_second_save_accepted_with_the_same_content_stops_the_smoke(self):
        class AcceptedSameContentSecondSave(FakeLessonApp):
            def __init__(self):
                self.accepted_second_saves = 0
                super().__init__()

            def adb(self, *args, timeout=35):
                if self.pending and self.pending[0] == "explanation" and args[:3] == ("shell", "input", "tap"):
                    _, action = self.targets.get(int(args[4]) // 100, (False, None))
                    if action and action[0] == "save":
                        # Broken handler: accepts a second save of the same text; still pending, nothing written yet.
                        self.accepted_second_saves += 1
                        self.act(action)
                        return ""
                return super().adb(*args, timeout=timeout)

        app = AcceptedSameContentSecondSave()
        out = self.assert_stops(app, "save starts=2")
        self.assertEqual(app.accepted_second_saves, 1)
        self.assertNotIn("second Save tap started no second save", out)

    def test_an_answer_tap_that_starts_two_saves_stops_the_smoke(self):
        class DoubleStart(FakeLessonApp):
            def begin(self, kind, value):
                super().begin(kind, value)
                if kind == "progress" and self.barrier:
                    self.starts += 1   # a second save launched for one tap

        self.assert_stops(DoubleStart(), "answer 0 tap: the app started 2 lesson save(s)")

    def test_an_accepted_second_save_with_a_failed_count_write_stops_the_smoke(self):
        """SHAI's review of 189c303: the 97f7361-era script completed all 39 UI PASS lines when a second same-content save
        was accepted AND the count could not be published (an old '1' stayed readable). The app now removes the count and
        writes an error marker; the smoke must stop on it, never read it as 'no new starts'."""
        class SecondSaveAndFailedPublish(FakeLessonApp):
            def __init__(self):
                self.accepted_second_saves = 0
                super().__init__()
                self.publish_fails_from = 2     # the second explanation-barrier start cannot be published

            def adb(self, *args, timeout=35):
                if self.pending and self.pending[0] == "explanation" and args[:3] == ("shell", "input", "tap"):
                    _, action = self.targets.get(int(args[4]) // 100, (False, None))
                    if action and action[0] == "save":
                        self.accepted_second_saves += 1
                        self.act(action)
                        return ""
                return super().adb(*args, timeout=timeout)

        app = SecondSaveAndFailedPublish()
        out = self.assert_stops(app, "start count (error marker present)")
        self.assertEqual(app.accepted_second_saves, 1)
        self.assertNotIn("second Save tap started no second save", out)

    def test_a_missing_or_invalid_count_is_a_failure_not_zero(self):
        app = FakeLessonApp()
        smoke.adb = app.adb
        for value in ("absent", "", "x1", "-1"):
            app.starts_file, app.starts_marker = value, False
            with self.assertRaises(AssertionError, msg=repr(value)) as ctx:
                smoke.expect_save_starts(0, "check")
            self.assertIn("missing or invalid", str(ctx.exception))
        app.starts_marker = True
        with self.assertRaises(AssertionError) as ctx:
            smoke.lesson_save_starts()
        self.assertIn("error marker present", str(ctx.exception))
        app.starts_file, app.starts_marker = None, False
        app.starts = 3
        self.assertEqual(smoke.lesson_save_starts(), 3)

    def test_a_locked_answer_tap_that_starts_a_save_stops_the_smoke(self):
        class LockedTapStarts(FakeLessonApp):
            def adb(self, *args, timeout=35):
                if self.pending and self.pending[0] == "progress" and args[:3] == ("shell", "input", "tap"):
                    self.starts += 1   # handler launched a save despite the disabled button
                    return ""
                return super().adb(*args, timeout=timeout)

        self.assert_stops(LockedTapStarts(), "tap on a locked answer during the pending save: the app started 2")

    def test_negative_tap_helper_refuses_an_enabled_target_and_does_not_need_clickable(self):
        app = FakeLessonApp()
        smoke.adb, smoke.hierarchy, smoke.time = app.adb, app.render, _Clock()
        app.open = True
        taps = []
        saved_tap = smoke.tap
        smoke.tap = lambda node: taps.append(node.get("bounds"))
        try:
            with self.assertRaises(AssertionError) as ctx:
                smoke.tap_disabled_lesson_control(smoke.LESSON_OPTIONS[0], "enabled target")
            self.assertIn("is enabled; this negative tap needs it disabled", str(ctx.exception))
            root = app.render()
            node = smoke.control(smoke.dialog_root(root), smoke.LESSON_OPTIONS[0])
            node.set("enabled", "false")
            node.set("clickable", "false")
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                used = smoke.tap_disabled_lesson_control(smoke.LESSON_OPTIONS[0], "disabled, not clickable", root=root, swipes=0)
            self.assertIs(used, root, "taps the snapshot it checked")
            self.assertEqual(taps, [node.get("bounds")])
        finally:
            smoke.tap = saved_tap

    def test_enabled_tap_helper_is_unchanged_and_still_refuses_disabled_targets(self):
        source = SCRIPT.read_text(encoding="utf-8")
        body = source[source.index("def tap_lesson_control("):source.index("def tap_answer_and_check_lock(")]
        enabled_helper = body[:body.index("def tap_disabled_lesson_control(")]
        self.assertIn('node.get("enabled") == "true" and node.get("clickable") == "true"', enabled_helper)
        self.assertNotIn("allow_disabled", source)


def kotlin_const(name):
    m = re.search(r'const val ' + name + r' = "((?:[^"\\]|\\.)*)"', LESSON_KT.read_text(encoding="utf-8"))
    return m.group(1).replace('\\"', '"')


def kotlin_list(name):
    block = re.search(r"val " + name + r" = listOf\((.*?)\n    \)", LESSON_KT.read_text(encoding="utf-8"), re.S).group(1)
    return [s.replace('\\"', '"') for s in re.findall(r'"((?:[^"\\]|\\.)*)"', block)]


class StaticTest(unittest.TestCase):
    def test_texts_equal_the_app(self):
        self.assertEqual(smoke.LESSON_TITLE, kotlin_const("TITLE"))
        self.assertEqual(smoke.LESSON_QUESTION, kotlin_const("QUESTION"))
        self.assertEqual(smoke.LESSON_SAVING, kotlin_const("STATUS_SAVING"))
        self.assertEqual(smoke.LESSON_QUIZ_DONE, kotlin_const("STATUS_QUIZ_DONE"))
        self.assertEqual(smoke.LESSON_EXPLANATION_SAVED, kotlin_const("STATUS_SAVED"))
        self.assertEqual(smoke.LESSON_EXPLAIN_PROMPT, kotlin_const("EXPLAIN_PROMPT"))
        self.assertEqual(smoke.LESSON_EXPLAIN_LABEL, kotlin_const("EXPLAIN_LABEL"))
        self.assertEqual(list(smoke.LESSON_OPTIONS), kotlin_list("options"))
        fb = kotlin_list("feedback")
        self.assertEqual((smoke.LESSON_WRONG_FEEDBACK, smoke.LESSON_RIGHT_FEEDBACK), (fb[0], fb[1]))
        main = (LESSON_KT.parent / "MainActivity.kt").read_text(encoding="utf-8")
        for button in (smoke.LESSON_BUTTON, smoke.LESSON_SAVE_BUTTON, smoke.LESSON_CLOSE):
            self.assertIn('Text("%s")' % button, main)

    def test_barrier_extra_token_and_cap_match_the_app(self):
        hooks = HOOKS_KT.read_text(encoding="utf-8")
        self.assertIn('const val EXTRA_SAVE_BARRIER_MS = "%s"' % smoke.LESSON_BARRIER_EXTRA, hooks)
        self.assertIn('const val RELEASE_FILE_NAME = "%s"' % smoke.LESSON_RELEASE_FILE.removeprefix("files/"), hooks)
        self.assertTrue(smoke.LESSON_RELEASE_FILE.startswith("files/"), "the app looks in Context.filesDir")
        limit = int(re.search(r"MAX_SAVE_BARRIER_MS = ([\d_]+)L", hooks).group(1).replace("_", ""))
        self.assertTrue(0 < smoke.LESSON_BARRIER_MAX_MS <= limit)
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("shai_test_lesson_save_delay_ms", source)
        self.assertNotIn("LESSON_SAVE_DELAY_MS", source)

    def test_main_always_cleans_up_the_barrier(self):
        source = SCRIPT.read_text(encoding="utf-8")
        body = source[source.index("def main():"):]
        self.assertRegex(body, r"try:\n\s+lesson001_steps\(saved_lookup\)\n\s+finally:\n\s+end_lesson_save_hold\(\)")

    def test_lesson_progress_parsing(self):
        self.assertIsNone(smoke.lesson_progress(None))
        self.assertEqual(smoke.lesson_progress("1,0,0"), (1, False, 0))
        self.assertEqual(smoke.lesson_progress("2,1,1"), (2, True, 1))
        self.assertEqual(smoke.lesson_progress("0,0,-1"), (0, False, -1))
        for bad in ("", "1,0", "1,0,0,0", "a,b,c", "1,2,0", "1,0,3", "-1,0,0", "1001,0,0", "1, 0,0"):
            with self.assertRaises(AssertionError, msg=bad):
                smoke.lesson_progress(bad)

    def test_lesson_progress_requires_the_exact_encoded_string(self):
        # EMU-06 reviewer follow-up "exact progress strings": a stored value that decodes to the right tuple but is not
        # what Lesson001.encode writes must fail, not pass as equal.
        for bad in ("02,1,1", "2,01,1", "2,1,01", "0,0,-0", "-0,0,0", "00,0,0", "2,1,1 ", " 2,1,1", "2,1,1\n"):
            with self.assertRaises(AssertionError, msg=repr(bad)):
                smoke.lesson_progress(bad)
        for good, expected in (("0,0,-1", (0, False, -1)), ("1,0,0", (1, False, 0)), ("2,1,1", (2, True, 1)),
                               ("1000,1,2", (1000, True, 2))):
            self.assertEqual(smoke.lesson_progress(good), expected)

    def test_lesson_progress_matches_the_kotlin_encoder(self):
        # The canonical form above is only right while Lesson001.encode keeps this exact format.
        kotlin = pathlib.Path(__file__).resolve().parent / "android-app/app/src/main/java/org/tuuwanasavi/synthshai/Lesson001.kt"
        self.assertIn('fun encode(state: State): String = "$' + '{state.attempts},$' + '{if (state.passed) 1 else 0},$' + '{state.lastChoice}"',
                      kotlin.read_text(encoding="utf-8"))

    def test_lesson_view_reads_only_the_dialog_window(self):
        app = FakeLessonApp()
        self.assertEqual(smoke.lesson_view(app.render()), {"open": False})
        app.open = True
        view = smoke.lesson_view(app.render())
        self.assertTrue(view["open"] and view["question"])
        self.assertIsNone(view["field"], "the chat screen's message field is not the lesson's explanation box")
        self.assertEqual(view["options"], [True, True, True])
        self.assertTrue(smoke.answers_open(view) and not smoke.answers_locked(view))

    def test_order_inside_main(self):
        source = SCRIPT.read_text(encoding="utf-8")
        body = source[source.index("def main():"):]
        restored = body.index("code lookup restored after restart as a SYSTEM NOTICE")
        lesson = body.index("lesson001_steps(saved_lookup)")
        overwrite = body.index('private_command(f"cat > {PREFS}"')
        self.assertLess(restored, lesson)
        self.assertLess(lesson, overwrite, "lesson checks must finish before the model fixture overwrites the preferences")
        self.assertEqual(source.count("history(fresh_start=True)"), 1)
        self.assertEqual(source.count("lesson001_steps("), 2)  # definition + one call


if __name__ == "__main__":
    unittest.main()
