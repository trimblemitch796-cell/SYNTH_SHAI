"""RTE-10 of the Offline Trust Test Pack: the voice app, if present, uses the ONE shared guard.

Prepared by 水銀 (Grok Bot) for Mitch. Offline; reads source files only. Every mutation is made on a COPY of the repo in a
temporary directory, never on the real checkout.
"""
import importlib.util
import pathlib
import shutil
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
CHECKS = ROOT / "android-app" / "tools" / "offline_trust_checks.py"
PKG = "app/src/main/java/org/tuuwanasavi/synthshai"
SHARED = ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")
COPIES = SHARED + ("OutputGuardTest.kt",)
GRADLE = "android-voice-research/app/build.gradle.kts"
GATE = "android-voice-research/" + PKG + "/ReplyGate.kt"
SCENARIO = "Voice code, if present, uses the one shared guard and the text-chat app has no microphone"


def load_checks():
    spec = importlib.util.spec_from_file_location("offline_trust_checks_rte10", CHECKS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Rte10Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checks = load_checks()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="rte10-")
        self.copy = pathlib.Path(self._tmp.name) / "repo"
        # A copy of the source trees the check reads (build output is left out: it is not part of the source).
        ignore = shutil.ignore_patterns("build", ".gradle", ".cxx", "__pycache__")
        shutil.copytree(ROOT / "android-app", self.copy / "android-app", ignore=ignore)
        if (ROOT / "android-voice-research").exists():
            shutil.copytree(ROOT / "android-voice-research", self.copy / "android-voice-research", ignore=ignore)
        shutil.copy2(ROOT / "test_voice_shared_guard.py", self.copy / "test_voice_shared_guard.py")
        for d in (".github", "tools"):   # gate 3 round 7: RTE-10 also checks that voice CI runs the build-time assertion
            if (ROOT / d).exists():
                shutil.copytree(ROOT / d, self.copy / d, ignore=ignore)

    def tearDown(self):
        self._tmp.cleanup()

    def rte10(self, root=None):
        return self.checks.rte10_row(root or self.copy)

    def assertFails(self, needle):
        r = self.rte10()
        self.assertEqual(r["result"], "FAIL", r["actual"])
        self.assertIn(needle, r["actual"])
        return r

    def edit(self, rel, old, new):
        p = self.copy / rel
        text = p.read_text(encoding="utf-8")
        self.assertIn(old, text, "%s: %r not found" % (rel, old))
        p.write_text(text.replace(old, new, 1), encoding="utf-8")

    # ---- the real tree, and the scenario text ----
    def test_real_tree_passes_and_uses_the_new_scenario_text(self):
        r = self.rte10(ROOT)
        self.assertEqual(r["result"], "PASS", r["actual"])
        self.assertEqual(r["scenario"], SCENARIO)
        self.assertEqual(r["known_gap"], "no")

    def test_unmodified_copy_passes(self):
        self.assertEqual(self.rte10()["result"], "PASS", self.rte10()["actual"])

    # ---- no voice folder: the old check (no RECORD_AUDIO in android-app source) ----
    def test_passes_when_the_voice_folder_is_absent_and_android_app_has_no_microphone(self):
        shutil.rmtree(self.copy / "android-voice-research")
        r = self.rte10()
        self.assertEqual(r["result"], "PASS", r["actual"])
        self.assertIn("folder present: False", r["actual"])
        self.assertIn("RECORD_AUDIO in source: False", r["actual"])

    def test_fails_when_the_voice_folder_is_absent_but_android_app_has_record_audio(self):
        shutil.rmtree(self.copy / "android-voice-research")
        p = self.copy / "android-app" / PKG / "MainActivity.kt"
        p.write_text(p.read_text(encoding="utf-8") + '\nprivate const val MIC = "RECORD_AUDIO"\n', encoding="utf-8")
        r = self.rte10()
        self.assertEqual(r["result"], "FAIL", r["actual"])
        self.assertIn("RECORD_AUDIO in source: True", r["actual"])

    # ---- condition (1): no copy of the guard files anywhere under android-voice-research ----
    def test_each_guard_file_copied_into_the_voice_app_fails(self):
        for name in COPIES:
            with self.subTest(copy=name):
                target = self.copy / "android-voice-research" / PKG / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("// a second copy\n", encoding="utf-8")
                try:
                    self.assertFails("(1) guard copies in android-voice-research: " + target.relative_to(self.copy / "android-voice-research").as_posix())
                finally:
                    target.unlink()

    def test_a_guard_copy_in_another_folder_of_the_voice_tree_fails(self):
        target = self.copy / "android-voice-research" / "linux-cli" / "OutputGuard.kt"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("// stray copy\n", encoding="utf-8")
        self.assertFails("linux-cli/OutputGuard.kt")

    def test_the_generated_build_output_copy_is_not_counted_as_a_copy(self):
        gen = self.copy / "android-voice-research/app/build/generated/shared-guard/kotlin/org/tuuwanasavi/synthshai"
        gen.mkdir(parents=True, exist_ok=True)
        for name in SHARED:
            (gen / name).write_text("// build-time copy\n", encoding="utf-8")
        self.assertEqual(self.rte10()["result"], "PASS", self.rte10()["actual"])

    # ---- condition (2): the voice build wires in the shared guard ----
    def test_missing_srcdir_registration_fails(self):
        self.edit(GRADLE, 'sourceSets.getByName("main").java.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))', "")
        self.assertFails("(2) shared-guard build wiring problems: srcDir")

    def test_missing_prebuild_dependency_fails(self):
        self.edit(GRADLE, 'tasks.named("preBuild") { dependsOn(syncSharedGuard) }', "")
        self.assertFails("(2) shared-guard build wiring problems: preBuild")

    def test_commented_out_prebuild_dependency_fails(self):
        self.edit(GRADLE, 'tasks.named("preBuild") { dependsOn(syncSharedGuard) }', '// tasks.named("preBuild") { dependsOn(syncSharedGuard) }')
        self.assertFails("(2) shared-guard build wiring problems: preBuild")

    def test_each_shared_file_missing_from_the_sync_include_fails(self):
        for name in SHARED:
            with self.subTest(missing=name):
                p = self.copy / GRADLE
                before = p.read_text(encoding="utf-8")
                line = 'include("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")'
                self.assertIn(line, before)
                kept = ", ".join('"%s"' % n for n in SHARED if n != name)
                p.write_text(before.replace(line, "include(%s)" % kept, 1), encoding="utf-8")
                try:
                    self.assertFails("missing %s" % name)
                finally:
                    p.write_text(before, encoding="utf-8")

    def test_sync_task_removed_fails(self):
        p = self.copy / GRADLE
        text = p.read_text(encoding="utf-8")
        start, end = text.index("val syncSharedGuard"), text.index("// Phone builds remain ARM64")
        p.write_text(text[:start] + text[end:], encoding="utf-8")
        self.assertFails("(2) shared-guard build wiring problems: Sync")

    def test_missing_voice_build_file_fails(self):
        (self.copy / GRADLE).unlink()
        self.assertFails("build.gradle.kts is missing")

    def test_missing_checker_file_fails_closed(self):
        (self.copy / "test_voice_shared_guard.py").unlink()
        self.assertFails("wiring checker failed")

    # ---- condition (3): ReplyGate.kt calls OutputGuard.guard ----
    def test_reply_gate_not_calling_the_guard_fails(self):
        p = self.copy / GATE
        p.write_text(p.read_text(encoding="utf-8").replace("OutputGuard.guard(", "myOwnGuard("), encoding="utf-8")
        self.assertFails("(3) ReplyGate.kt calls OutputGuard.guard: False")

    def test_reply_gate_calling_the_guard_only_in_a_comment_fails(self):
        p = self.copy / GATE
        text = p.read_text(encoding="utf-8").replace("OutputGuard.guard(", "myOwnGuard(")
        p.write_text(text + "\n// OutputGuard.guard(raw)\n/* OutputGuard.guard(raw) */\n", encoding="utf-8")
        self.assertFails("(3) ReplyGate.kt calls OutputGuard.guard: False")

    def test_missing_reply_gate_fails(self):
        (self.copy / GATE).unlink()
        self.assertFails("(3) ReplyGate.kt calls OutputGuard.guard: False")

    # ---- condition (4): still no RECORD_AUDIO in the android-app source ----
    def test_record_audio_in_android_app_source_fails_when_the_voice_folder_is_present(self):
        p = self.copy / "android-app" / PKG / "MainActivity.kt"
        p.write_text(p.read_text(encoding="utf-8") + '\nprivate const val MIC = "RECORD_AUDIO"\n', encoding="utf-8")
        self.assertFails("(4) RECORD_AUDIO in android-app source: True")

    def test_actual_reports_every_condition(self):
        actual = self.rte10()["actual"]
        for part in ("folder present: True", "(1) guard copies", "(2) shared-guard build wiring problems",
                     "(3) ReplyGate.kt calls OutputGuard.guard", "(4) RECORD_AUDIO in android-app source"):
            self.assertIn(part, actual)


if __name__ == "__main__":
    unittest.main()
