"""Gate 3 round 6 review (Pluto), FAULT 2: the srcDir line can RUN and still not register the shared guard. Shown end
to end on round 6 (voice app compiled from a fork, RTE-10 PASS): a local  val sourceSets = object { ... }  that shadows the
real sourceSets, a later  setSrcDirs(...)  that replaces the list, and (by the same logic) a disabled Sync task next to a
fork srcDir. Fix: _neutraliser_problems (fail closed on what the real file never needs). Not complete: a Gradle script is a
program; a build-time check is the real fix. Written by Pluto (Grok Bot) for Mitch.
"""
import unittest

import test_voice_shared_guard as wiring

SRC = wiring.SRCDIR_LINE
PRE = wiring.PREBUILD_LINE
FORK = 'sourceSets.getByName("main").java.srcDir(file("../../guard-fork"))'
FAKE = 'val sourceSets = object { fun getByName(n: String) = this; val java = this; fun srcDir(x: Any) = this }'


class NeutralisedRegistrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")

    def bad(self, text, label):
        self.assertNotEqual(wiring.check_gradle(text), [], label)

    def test_real_file_is_clean(self):
        self.assertEqual(wiring.check_gradle(self.real), [])

    def test_shadowing_is_refused(self):
        self.bad(self.real.replace(SRC, FAKE + "\n    " + SRC + "\n    this." + FORK), "shadow")
        self.bad(self.real.replace(SRC, "val layout = 1\n    " + SRC), "val layout")
        self.bad(self.real.replace(SRC, "val (java, b) = Pair(1, 2)\n    " + SRC), "destructuring")
        self.bad(self.real.replace(PRE, "fun android(x: Any.() -> Unit) {}\n" + PRE), "fun android")
        self.bad(self.real.replace(PRE, 'tasks.named("preBuild") {\n    val syncSharedGuard = 1\n    dependsOn(syncSharedGuard)\n}'), "local sync")

    def test_undo_after_the_line_is_refused(self):
        self.bad(self.real.replace(SRC, SRC + '\n    sourceSets.getByName("main").java.setSrcDirs(listOf("src/main/java", "../../guard-fork"))'), "setSrcDirs")
        self.bad(self.real.replace(SRC, SRC + "\n    " + FORK), "second srcDir")
        self.bad(self.real.replace(PRE, PRE + "\nsyncSharedGuard.configure { enabled = false }"), "sync disabled")
        self.bad(self.real.replace(PRE, PRE + '\ntasks.named("syncSharedGuard") { actions.clear() }'), "actions")
        self.bad(self.real.replace(PRE, PRE + '\napply(from = "fork.gradle.kts")'), "apply from")
        self.bad(self.real.replace(PRE, PRE + "\ntasks.withType<Sync>().configureEach { exclude(\"**\") }"), "configureEach")

    def test_ordinary_edits_still_pass(self):
        for extra in ('val minSdkFromProp = 26', 'println("hello")', 'val v = providers.gradleProperty("x").getOrElse("y")'):
            self.assertEqual(wiring.check_gradle(self.real.replace(PRE, PRE + "\n" + extra)), [], extra)
        self.assertEqual(wiring.check_gradle(self.real.replace(SRC, "lint { abortOnError = false }\n    " + SRC)), [])


class OtherBuildFilesTest(unittest.TestCase):
    """FAULT 2, other files: settings can point :app at another build file (buildFileName; shown end to end), and the root
    or linux-cli build, buildSrc or an extra script can configure :app after app/build.gradle.kts ran."""

    def setUp(self):
        import importlib.util, pathlib, shutil, tempfile
        root = pathlib.Path(__file__).resolve().parent
        spec = importlib.util.spec_from_file_location("otc_r6", root / "android-app/tools/offline_trust_checks.py")
        self.c = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.c)
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        for rel in ("build.gradle.kts", "settings.gradle.kts", "app/build.gradle.kts", "linux-cli/build.gradle.kts"):
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(root / "android-voice-research" / rel, self.tmp / rel)

    def add(self, rel, text):
        p = self.tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text((p.read_text(encoding="utf-8") if p.exists() else "") + text, encoding="utf-8")

    def test_real_files_are_clean(self):
        self.assertEqual(self.c._voice_other_build_file_problems(self.tmp), [])

    def test_reaching_into_app_is_refused(self):
        for rel, text in (("settings.gradle.kts", '\nproject(":app").buildFileName = "fork.gradle.kts"\n'),
                          ("app/fork.gradle.kts", "plugins { }\n"),
                          ("build.gradle.kts", '\nsubprojects { afterEvaluate { } }\n'),
                          ("build.gradle.kts", '\nallprojects { }\n'),
                          ("linux-cli/build.gradle.kts", '\nrootProject.project(":app").afterEvaluate { }\n'),
                          ("buildSrc/build.gradle.kts", "plugins { }\n"),
                          ("settings.gradle.kts", '\ngradle.beforeProject { }\n')):
            self.setUp()
            self.add(rel, text)
            self.assertNotEqual(self.c._voice_other_build_file_problems(self.tmp), [], (rel, text))


if __name__ == "__main__":
    unittest.main()
