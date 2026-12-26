"""Gate 3 round 7: the BUILD-TIME shared-guard assertion (it catches drift and the known text tricks; code in the voice
build files can still defeat it, see android-voice-research/VOICE_OUTPUT_GUARD.md); RTE-10's text checks are best-effort.

tools/gradle/shared-guard-assert.init.gradle runs inside Gradle (passed with -I; its integrity depends on the reviewed build environment, because
code in the same CI job can edit it) and checks what Gradle resolved: the main source set holds only app/src/main/{java,kotlin} and the shared-guard folder,
syncSharedGuard is a real, enabled Sync that ran in this build, the copied files are byte for byte android-app's, and the
compile tasks read nothing from outside app/src and that folder. tools/gradle/verify_shared_guard_build.py then checks
from outside Gradle that the assertion really ran in this build and re-checks the bytes.

Always run (fast): the verifier on fake build folders, RTE-10's check that voice CI runs the assertion, and the init
script's own text. Opt-in (slow, real Gradle on a temporary copy of the voice app):
    SHARED_GUARD_GRADLE_TESTS=1 [SHARED_GUARD_GRADLE_OFFLINE=1] python3 -m unittest test_voice_gate3_r7_assert
needs gradle on PATH, JAVA_HOME and ANDROID_HOME. Every run uses nice -n 19 --no-daemon --max-workers=2. It shows the
assertion passing on the real tree and failing for Pluto's and Jupiter's bypasses (shadowing, a later setSrcDirs,
enabled = false, onlyIf { false }, a buildFileName fork, apply(from = ...)), plus a copy filter, an unwired preBuild and
an androidComponents source folder. Written by 水銀 (Grok Bot) for Mitch; bypass list from Pluto and Jupiter (Grok Bot).
"""
import importlib.util
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
INIT = ROOT / "tools/gradle/shared-guard-assert.init.gradle"
VERIFY = ROOT / "tools/gradle/verify_shared_guard_build.py"
PKG = "org/tuuwanasavi/synthshai"
CANON = ROOT / "android-app/app/src/main/java" / PKG
GUARD = ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")
SRC = 'sourceSets.getByName("main").java.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))'
PRE = 'tasks.named("preBuild") { dependsOn(syncSharedGuard) }'
FROM_INTO = '        into("org/tuuwanasavi/synthshai")\n'


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


verify = _load("r7_verify_shared_guard", VERIFY)
checks = _load("r7_offline_trust_checks", ROOT / "android-app/tools/offline_trust_checks.py")


def _fake_build(root, nonce, tasks=("compileDebugKotlin",)):
    """A voice folder whose build output looks like a run of the assertion with this nonce."""
    voice = root / "android-voice-research"
    canon = root / "android-app/app/src/main/java" / PKG
    gen = voice / "app/build/generated/shared-guard/kotlin" / PKG
    rep = voice / "app/build/shared-guard-assert"
    for d in (canon, gen, rep):
        d.mkdir(parents=True, exist_ok=True)
    import hashlib
    lines = []
    for f in GUARD:
        data = (CANON / f).read_bytes()
        (canon / f).write_bytes(data)
        (gen / f).write_bytes(data)
        lines.append("%s %s" % (f, hashlib.sha256(data).hexdigest()))
    gen_root = (voice / "app/build/generated/shared-guard/kotlin").resolve()
    (rep / "configuration.ok").write_text(nonce + "\n" + str(gen_root) + "\n", encoding="utf-8")
    for t in ("sharedGuardAssert",) + tuple(tasks):
        (rep / (t + ".ok")).write_text(nonce + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return voice


GUARD_DEX_MARK = '\n\n  # Pluto (Grok Bot), gate 3 round 8, FAULT 1'


class VerifierTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r7_verify_"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.voice = _fake_build(self.tmp, "run-1")

    def test_a_good_run_passes(self):
        self.assertEqual(verify.problems(self.voice, "run-1"), [])
        self.assertEqual(verify.main([str(self.voice), "--nonce", "run-1"]), 0)

    def test_an_old_or_missing_report_fails(self):
        self.assertTrue(any("another run" in p for p in verify.problems(self.voice, "run-2")))
        self.assertTrue(any("no nonce" in p for p in verify.problems(self.voice, "none")))
        (self.voice / "app/build/shared-guard-assert/compileDebugKotlin.ok").unlink()
        self.assertTrue(any("did not record a pass" in p for p in verify.problems(self.voice, "run-1")))
        self.assertTrue(any("did not record a pass" in p for p in verify.problems(self.voice, "run-1", ("compileReleaseKotlin",))))

    def test_a_changed_missing_or_extra_copied_file_fails(self):
        gen = self.voice / "app/build/generated/shared-guard/kotlin" / PKG
        (gen / "OutputGuard.kt").write_bytes((gen / "OutputGuard.kt").read_bytes().replace(b"HOLD", b"ALLOW", 1))
        self.assertTrue(any("not byte for byte" in p for p in verify.problems(self.voice, "run-1")))
        (gen / "OutputGuard.kt").unlink()
        self.assertTrue(any("not exactly" in p for p in verify.problems(self.voice, "run-1")))
        self.voice = _fake_build(self.tmp, "run-1")
        (gen / "Extra.kt").write_text("package x\n", encoding="utf-8")
        self.assertTrue(any("not exactly" in p for p in verify.problems(self.voice, "run-1")))

    def test_a_recorded_hash_that_is_not_canonical_fails(self):
        ok = self.voice / "app/build/shared-guard-assert/compileDebugKotlin.ok"
        text = ok.read_text(encoding="utf-8")
        row = next(l for l in text.splitlines() if l.startswith("OutputGuard.kt "))
        ok.write_text(text.replace(row, "OutputGuard.kt " + "0" * 64), encoding="utf-8")   # well-formed, not canonical
        self.assertTrue(any("recorded sha256" in p for p in verify.problems(self.voice, "run-1")))


class CiRunsTheAssertionTest(unittest.TestCase):
    """RTE-10 (offline_trust_checks.voice_ci_assert_problems): voice CI must pass the init script to every gradle :app:
    command and run the verifier. Removing either is an RTE-10 FAIL."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r7_ci_"))
        self.addCleanup(shutil.rmtree, self.tmp)
        shutil.copytree(ROOT / ".github", self.tmp / ".github")
        shutil.copytree(ROOT / "tools", self.tmp / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        self.wf = self.tmp / checks.VOICE_WORKFLOW

    def test_the_real_workflow_runs_it(self):
        self.assertEqual(checks.voice_ci_assert_problems(ROOT), [])
        self.assertEqual(checks.voice_ci_assert_problems(self.tmp), [])

    def test_removing_the_init_script_from_a_gradle_command_fails(self):
        text = self.wf.read_text(encoding="utf-8")
        self.wf.write_text(text.replace(" -I ../.trusted-init/shared-guard-assert.init.gradle", ""), encoding="utf-8")
        self.assertTrue(any("without -I" in p for p in checks.voice_ci_assert_problems(self.tmp)))

    def test_a_second_gradle_command_without_it_fails(self):
        text = self.wf.read_text(encoding="utf-8")   # into the debug-apk job, before the guard-dex job (Pluto, round 8)
        self.wf.write_text(text.replace(GUARD_DEX_MARK, "\n      - run: cd android-voice-research && gradle :app:assembleRelease" + GUARD_DEX_MARK, 1),
                           encoding="utf-8")
        self.assertTrue(any("without -I" in p for p in checks.voice_ci_assert_problems(self.tmp)))

    def test_removing_the_verifier_or_the_scripts_fails(self):
        text = self.wf.read_text(encoding="utf-8")
        self.wf.write_text(text.replace("python3 tools/gradle/verify_shared_guard_build.py", "true"), encoding="utf-8")
        self.assertTrue(any("does not run" in p for p in checks.voice_ci_assert_problems(self.tmp)))
        self.wf.write_text(text, encoding="utf-8")
        (self.tmp / "tools/gradle/shared-guard-assert.init.gradle").unlink()
        self.assertTrue(any("is missing" in p for p in checks.voice_ci_assert_problems(self.tmp)))

    def test_a_commented_out_init_flag_does_not_count(self):
        text = self.wf.read_text(encoding="utf-8")
        self.wf.write_text(text.replace(" -I ../.trusted-init/shared-guard-assert.init.gradle", " # -I ../.trusted-init/shared-guard-assert.init.gradle"),
                           encoding="utf-8")
        self.assertNotEqual(checks.voice_ci_assert_problems(self.tmp), [])

    def test_the_paths_filter_covers_the_assertion(self):
        text = self.wf.read_text(encoding="utf-8")
        self.assertEqual(text.count("      - 'tools/gradle/**'\n"), 2)


class InitScriptTextTest(unittest.TestCase):
    def test_it_checks_each_condition(self):
        text = INIT.read_text(encoding="utf-8")
        for needle in ("taskGraph.whenReady", "buildFileName", "main.java.srcDirs", "main.kotlin.srcDirs", "Sync",
                       "sync.enabled", "graph.hasTask(sync)", "st.executed", "st.skipped", "noSource", "sharedGuardAssert", "dependsOn(assertTask)",
                       "Arrays.equals", "sources.files", "SHARED-GUARD ASSERT FAILED"):
            self.assertIn(needle, text)

    def test_it_lives_outside_the_voice_build(self):
        self.assertFalse(str(INIT.resolve()).startswith(str((ROOT / "android-voice-research").resolve())))


# ---------------------------------------------------------------------------------------------------- real Gradle
GRADLE = shutil.which("gradle")
RUN = os.environ.get("SHARED_GUARD_GRADLE_TESTS") == "1" and GRADLE and os.environ.get("JAVA_HOME") and (
    os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT"))


@unittest.skipUnless(RUN, "real Gradle runs: set SHARED_GUARD_GRADLE_TESTS=1 (needs gradle, JAVA_HOME, ANDROID_HOME)")
class GradleAssertionTest(unittest.TestCase):
    """One temporary copy of the voice app (plus the three canonical guard files and tools/gradle). Each test edits it,
    runs Gradle once with the assertion, and puts the files back. Config-time bypasses use a dry run (-m)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r7_gradle_"))
        ignore = shutil.ignore_patterns("build", ".gradle", ".cxx", "__pycache__")
        shutil.copytree(ROOT / "android-voice-research", cls.tmp / "android-voice-research", ignore=ignore)
        shutil.copytree(ROOT / "tools", cls.tmp / "tools", ignore=ignore)
        (cls.tmp / "android-app/app/src/main/java" / PKG).mkdir(parents=True)
        for f in GUARD:
            shutil.copy2(CANON / f, cls.tmp / "android-app/app/src/main/java" / PKG / f)
        fork = cls.tmp / "guard-fork" / PKG
        fork.mkdir(parents=True)
        for f in GUARD:
            shutil.copy2(CANON / f, fork / f)
        extra = cls.tmp / "extra-src/org/example"
        extra.mkdir(parents=True)
        (extra / "Extra.kt").write_text("package org.example\n\nval extraMarker = 1\n", encoding="utf-8")
        cls.voice = cls.tmp / "android-voice-research"
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def gradle(self, dry=False, task=":app:compileDebugKotlin"):
        type(self).n += 1
        nonce = "r7-test-%d" % self.n
        cmd = ["nice", "-n", "19", GRADLE, "--no-daemon", "--max-workers=2", "-q", "-I", str(self.tmp / "tools/gradle/shared-guard-assert.init.gradle"),
               "-DsharedGuardAssert.nonce=" + nonce]
        if os.environ.get("SHARED_GUARD_GRADLE_OFFLINE") == "1":
            cmd.append("--offline")
        if dry:
            cmd.append("-m")
        cmd.append(task)
        p = subprocess.run(cmd, cwd=self.voice, capture_output=True, text=True, timeout=1800)
        return p.returncode, p.stdout + p.stderr, nonce

    def edited(self, rel, old, new):
        """Context: rel with old replaced by new (old None: new appended); restored afterwards."""
        path = self.voice / rel
        before = path.read_text(encoding="utf-8") if path.exists() else None
        if old is None:
            path.write_text((before or "") + new, encoding="utf-8")
        else:
            self.assertEqual(before.count(old), 1, old)
            path.write_text(before.replace(old, new), encoding="utf-8")
        self.addCleanup(lambda: path.write_text(before, encoding="utf-8") if before is not None else path.unlink())

    def assertHeld(self, needle, dry):
        rc, out, _ = self.gradle(dry=dry)
        self.assertNotEqual(rc, 0, out[-3000:])
        self.assertIn("SHARED-GUARD ASSERT FAILED", out, out[-3000:])
        self.assertIn(needle, out, out[-3000:])

    def test_0_the_real_tree_passes_and_verifies(self):
        rc, out, nonce = self.gradle()
        self.assertEqual(rc, 0, out[-3000:])
        self.assertEqual(verify.problems(self.voice, nonce), [])

    # configuration-time bypasses (dry run)
    def test_shadowing_layout_is_held(self):   # Jupiter, round 6 note; Pluto FAULT 2a (shadowing)
        self.edited("app/build.gradle.kts", "    " + SRC, "    val layout = object { val buildDirectory = object { "
                    'fun dir(s: String) = file("../../guard-fork") } }\n    ' + SRC)
        self.assertHeld("main source set has", dry=True)

    def test_a_later_set_src_dirs_is_held(self):   # Pluto FAULT 2b
        self.edited("app/build.gradle.kts", SRC, SRC + '\n    sourceSets.getByName("main").java.setSrcDirs(listOf("src/main/java", "../../guard-fork"))')
        self.assertHeld("main source set has", dry=True)

    def test_a_disabled_sync_is_held(self):   # Pluto FAULT 2, SHAI F2
        self.edited("app/build.gradle.kts", None, "\nsyncSharedGuard.configure { enabled = false }\n")
        self.assertHeld("disabled", dry=True)

    def test_a_build_file_name_fork_is_held(self):   # Pluto FAULT 2c
        shutil.copy2(self.voice / "app/build.gradle.kts", self.voice / "app/fork.gradle.kts")
        self.addCleanup((self.voice / "app/fork.gradle.kts").unlink)
        self.edited("settings.gradle.kts", None, '\nproject(":app").buildFileName = "fork.gradle.kts"\n')
        self.assertHeld("buildFileName fork", dry=True)

    def test_apply_from_another_script_is_held(self):   # Pluto FAULT 2 (apply(from = ...))
        (self.voice / "app/fork.gradle").write_text('android.sourceSets.main.java.srcDir("../../guard-fork")\n', encoding="utf-8")
        self.addCleanup((self.voice / "app/fork.gradle").unlink)
        self.edited("app/build.gradle.kts", None, '\napply(from = "fork.gradle")\n')
        self.assertHeld("main source set has", dry=True)

    def test_an_unwired_prebuild_is_held(self):
        self.edited("app/build.gradle.kts", PRE, "")
        self.assertHeld("not in the task graph", dry=True)

    def test_disabling_the_assertion_task_is_held(self):
        self.edited("app/build.gradle.kts", None, '\ntasks.matching { it.name == "sharedGuardAssert" }.configureEach { enabled = false }\n')
        self.assertHeld("sharedGuardAssert will not run", dry=True)

    def test_skipping_the_assertion_task_is_caught_by_the_verifier(self):
        # onlyIf cannot be read before the task runs; a skipped assertion writes no record, so the verifier fails the build
        self.edited("app/build.gradle.kts", None, '\ntasks.matching { it.name == "sharedGuardAssert" }.configureEach { onlyIf { false } }\n')
        rc, out, nonce = self.gradle()
        self.assertEqual(rc, 0, out[-3000:])
        self.assertTrue(any("sharedGuardAssert: the assertion did not record a pass" in p for p in verify.problems(self.voice, nonce)))

    # execution-time bypasses (real run up to the compile task)
    def test_only_if_false_is_held(self):   # Pluto FAULT 2 (onlyIf { false })
        self.edited("app/build.gradle.kts", None, "\nsyncSharedGuard.configure { onlyIf { false } }\n")
        self.assertHeld("was skipped", dry=False)

    def test_a_copy_filter_is_held(self):
        self.edited("app/build.gradle.kts", FROM_INTO, FROM_INTO + '        filter { it.replace("HOLD", "ALLOW") }\n')
        # Gradle does not track a filter as a task input, so an earlier copy would stay UP-TO-DATE (and canonical); start clean
        # as CI does, so the filter really rewrites the copied files
        shutil.rmtree(self.voice / "app/build/generated/shared-guard", ignore_errors=True)
        # and afterwards: the filtered copy would stay UP-TO-DATE (and be held) in the next test
        self.addCleanup(shutil.rmtree, self.voice / "app/build/generated/shared-guard", True)
        self.assertHeld("differs from android-app", dry=False)

    def test_an_extra_variant_source_folder_is_held(self):
        self.edited("app/build.gradle.kts", None,
                    '\nandroidComponents { onVariants { v -> v.sources.java?.addStaticSourceDirectory("../../extra-src") } }\n')
        self.assertHeld("outside app/src", dry=False)


if __name__ == "__main__":
    unittest.main()
