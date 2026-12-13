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
    """Scripted model of the app's Lesson 001 dialog as MainActivity.kt builds it. A save started with a delay stays
    pending for pending_dumps UI dumps, then commits. Flags model broken apps the smoke must catch."""

    def __init__(self, pending_dumps=3, buttons_lock=True, honour_delay=True, write_early=False, drop_chars=0):
        self.pending_dumps, self.buttons_lock, self.honour_delay = pending_dumps, buttons_lock, honour_delay
        self.write_early, self.drop_chars = write_early, drop_chars
        self.saved_progress = None      # "a,p,c" as Lesson001.encode
        self.saved_expl = None
        self.delay = 0
        self.lines = []
        self.start()

    # --- app lifecycle
    def start(self, delay=0):
        self.delay = delay if self.honour_delay else 0
        self.open = False
        self.pending = None             # (kind, value, dumps left)
        self.keyboard = False
        self.focus = None
        a, p, c = (0, 0, -1) if self.saved_progress is None else map(int, self.saved_progress.split(","))
        self.state = [a, p == 1, c]
        self.field = self.saved_expl or ""
        self.feedback_box = False

    def commit(self, kind, value):
        if kind == "progress":
            self.saved_progress = value
        else:
            self.saved_expl = value

    def begin(self, kind, value):
        if self.delay:
            if self.write_early:
                self.commit(kind, value)
            self.pending = (kind, value, self.pending_dumps)
        else:
            self.commit(kind, value)

    def prefs(self):
        out = {"chat_history": "lookup", "chat_origins": "v2|U;R"}
        if self.saved_progress is not None:
            out["lesson001"] = self.saved_progress
        if self.saved_expl is not None:
            out["lesson001_explanation"] = self.saved_expl
        return out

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
        if self.pending:
            kind, value, left = self.pending
            if left <= 0:
                self.pending = None
                if not self.write_early:
                    self.commit(kind, value)
            else:
                self.pending = (kind, value, left - 1)
        self.targets = {}
        hier = ET.Element("hierarchy")
        rows = [0]

        def add(parent, text, cls="android.widget.TextView", enabled=True, action=None):
            y = rows[0] = rows[0] + 1
            node = ET.SubElement(parent, "node", {"package": APP, "text": text, "class": cls,
                                                  "enabled": "true" if enabled else "false", "clickable": "true" if action else "false",
                                                  "bounds": f"[0,{y * 100}][1000,{y * 100 + 90}]"})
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
    def adb(self, *args, timeout=35):
        a = list(args)
        if a[:3] == ["shell", "am", "force-stop"]:
            self.start()
            return ""
        if a[:3] == ["shell", "am", "start"]:
            delay = int(a[a.index("--el") + 2]) if "--el" in a else 0
            if "--el" in a:
                assert a[a.index("--el") + 1] == smoke.LESSON_DELAY_EXTRA
            self.start(delay)
            return "Status: ok"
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
        for needle in ("Lesson 001 opened with no model", "all answer buttons disabled while the save is pending",
                       "tapping a locked answer during the pending save did nothing", "stored progress is exactly 1,0,0",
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

    def test_a_save_too_fast_to_observe_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(pending_dumps=0), "not seen locked")

    def test_pending_that_ends_before_the_locked_tap_is_checked_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(pending_dumps=1), "save finished before the tap on a locked answer could be checked")

    def test_release_like_app_ignoring_the_delay_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(honour_delay=False), "not seen locked")

    def test_saving_shown_after_the_write_already_happened_stops_the_smoke(self):
        self.assert_stops(FakeLessonApp(write_early=True), "Progress was written while 'Saving…' was still shown")

    def test_lost_input_characters_stop_the_smoke(self):
        out = self.assert_stops(FakeLessonApp(drop_chars=1), "emulator input lost characters")
        self.assertIn("progress restored after restart", out)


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

    def test_delay_extra_matches_the_app_and_its_limit(self):
        hooks = HOOKS_KT.read_text(encoding="utf-8")
        self.assertIn('const val EXTRA_SAVE_DELAY_MS = "%s"' % smoke.LESSON_DELAY_EXTRA, hooks)
        limit = int(re.search(r"MAX_SAVE_DELAY_MS = ([\d_]+)L", hooks).group(1).replace("_", ""))
        self.assertTrue(0 < smoke.LESSON_SAVE_DELAY_MS <= limit)

    def test_lesson_progress_parsing(self):
        self.assertIsNone(smoke.lesson_progress(None))
        self.assertEqual(smoke.lesson_progress("1,0,0"), (1, False, 0))
        self.assertEqual(smoke.lesson_progress("2,1,1"), (2, True, 1))
        self.assertEqual(smoke.lesson_progress("0,0,-1"), (0, False, -1))
        for bad in ("", "1,0", "1,0,0,0", "a,b,c", "1,2,0", "1,0,3", "-1,0,0", "1001,0,0", "1, 0,0"):
            with self.assertRaises(AssertionError, msg=bad):
                smoke.lesson_progress(bad)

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
