"""Gate 3 round 7 review (Pluto): FAULT 1 (infix names starting with a non-ASCII letter, and "by" as a value), FAULT 2
(the line-based CI check), and the L1 mitigation (a vocabulary allow-list for the voice Gradle files, fixed plugin ids and
gradle.properties keys). Reads the real files; edits only temporary copies. Written by Pluto (Grok Bot) for Mitch.
"""
import importlib.util
import pathlib
import shutil
import tempfile
import unittest

import test_voice_shared_guard as wiring

ROOT = pathlib.Path(__file__).resolve().parent
SRC = wiring.SRCDIR_LINE
PRE = wiring.PREBUILD_LINE
_spec = importlib.util.spec_from_file_location("otc_pluto_r7", ROOT / "android-app/tools/offline_trust_checks.py")
otc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(otc)

L1 = '''
val canonGuard = file("../../android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt")
val origText = canonGuard.readText()
canonGuard.writeText(origText + "x")
Runtime.getRuntime().addShutdownHook(Thread { canonGuard.writeText(origText) })
'''


class InfixUnicodeAndByTest(unittest.TestCase):
    def test_dead_forms_are_refused(self):
        real = wiring.GRADLE.read_text(encoding="utf-8")
        for form in ("if (false) Unit \u03c8\n    %s", "if (false) Unit \u00e9to\n    %s", "val by = 1\n    if (false) by to\n    %s"):
            self.assertNotEqual(wiring.check_gradle(real.replace(SRC, form % SRC)), [], form)
            self.assertNotEqual(wiring.check_gradle(real.replace(PRE, form.replace("\n    ", "\n") % PRE)), [], form)

    def test_live_forms_still_pass(self):
        real = wiring.GRADLE.read_text(encoding="utf-8")
        for form in ("val p = 1 to 2\n    %s", "val lz by lazy { 1 }\n    %s", "val \u03c8 = 1\n    %s"):
            self.assertEqual(wiring.check_gradle(real.replace(SRC, form % SRC)), [], form)


class Tree:
    def __init__(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        for rel in (".github/workflows/android-voice-confirm.yml", "tools/gradle/shared-guard-assert.init.gradle",
                    "tools/gradle/verify_shared_guard_build.py", "android-voice-research/build.gradle.kts",
                    "android-voice-research/settings.gradle.kts", "android-voice-research/app/build.gradle.kts",
                    "android-voice-research/linux-cli/build.gradle.kts", "android-voice-research/gradle.properties"):
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, self.tmp / rel)

    def edit(self, rel, old, new):
        p = self.tmp / rel
        t = p.read_text(encoding="utf-8")
        assert old is None or t.count(old) == 1, old
        p.write_text(t + new if old is None else t.replace(old, new), encoding="utf-8")


class CiCheckTest(unittest.TestCase):
    WF = ".github/workflows/android-voice-confirm.yml"
    ANCHOR = "      - name: Package diagnostic APK"

    def ci(self, old, new):
        t = Tree()
        self.addCleanup(shutil.rmtree, t.tmp)
        if old is not None:
            t.edit(self.WF, old, new)
        return otc.voice_ci_assert_problems(t.tmp)

    def test_real_workflow_passes(self):
        self.assertEqual(self.ci(None, None), [])

    def test_weakened_workflows_fail(self):
        wf = (ROOT / self.WF).read_text(encoding="utf-8")
        vl = [l for l in wf.splitlines() if "verify_shared_guard_build.py" in l and "run:" in l][0]
        gl = [l for l in wf.splitlines() if "gradle --no-daemon" in l][0]
        step = "      - name: x\n        working-directory: android-voice-research\n        run: %s\n\n" + self.ANCHOR
        for old, new in ((self.ANCHOR, step % "gradle --no-daemon assembleDebug"),
                         (self.ANCHOR, step % "./gradlew :app:assembleDebug"),
                         (self.ANCHOR, step % "|\n          gradle --no-daemon \\\n            :app:assembleDebug"),
                         (gl, gl.replace(".init.gradle", ".init.gradle.off")),
                         (vl, vl + " || true"), (vl, vl.replace("python3 tools", "echo python3 tools")),
                         (vl, vl.replace("run:", "continue-on-error: true\n        run:")),
                         (vl, vl.replace("run:", "if: false\n        run:"))):
            self.assertNotEqual(self.ci(old, new), [], new)


class VocabularyTest(unittest.TestCase):
    def problems(self, rel=None, old=None, new=None):
        t = Tree()
        self.addCleanup(shutil.rmtree, t.tmp)
        if rel:
            t.edit(rel, old, new)
        return otc._voice_vocabulary_problems(t.tmp / "android-voice-research")

    def test_real_files_pass(self):
        self.assertEqual(self.problems(), [])

    def test_side_effects_and_code_loading_are_refused(self):
        app = "android-voice-research/app/build.gradle.kts"
        for rel, old, new in ((app, PRE, PRE + L1),
                              (app, PRE, PRE + "\nRuntime.getRuntime().exec(\"true\")\n"),
                              (app, PRE, PRE + "\nval " + "\x60" + "Runtime" + "\x60" + " = 1\n"),
                              (app, PRE, PRE + '\nval s = "1"\n'),
                              (app, 'id("org.jetbrains.kotlin.android")', 'id("org.jetbrains.kotlin.android")\n    id("com.example.evil")'),
                              ("android-voice-research/settings.gradle.kts", None, '\njava.io.File("x").writeText("y")\n'),
                              ("android-voice-research/build.gradle.kts", None, "\nThread { }.start()\n"),
                              ("android-voice-research/gradle.properties", None, "\norg.gradle.jvmargs=-javaagent:x.jar\n"),
                              ("android-voice-research/gradle.properties", None, "\nsystemProp.x=y\n")):
            self.assertNotEqual(self.problems(rel, old, new), [], new)

    def test_ordinary_dsl_edits_pass(self):
        app = "android-voice-research/app/build.gradle.kts"
        for new in ("\n    lint { abortOnError = false }", '\n    buildTypes { getByName("debug") { isDebuggable = true } }'):
            self.assertEqual(self.problems(app, "    compileSdk = 35", "    compileSdk = 35" + new), [], new)


if __name__ == "__main__":
    unittest.main()
