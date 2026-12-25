"""Gate 3 round 8: the R7 review faults. Reads the real files; edits only temporary copies.

  CI (voice_ci_assert_problems): every case the reviewers sent is refused, plus the hardening cases from 水銀's review of
      Pluto's patch. SHAI (ChatGPT): -I inside -PciNotes, the verifier through printf, || true, if: false,
      continue-on-error. Hope (Grok Bot): .off suffix, -I only in an echo, ./gradlew. Jupiter (Grok Bot): .bak path.
      Muskegon (Grok Bot): a gradle step split in two, an extra ./gradlew step. Pluto (Grok Bot) wrote the step parser.
  Verifier (verify_shared_guard_build.py): complete, strict records. SHAI (ChatGPT), round 7 F2: a stale file name,
      hashes in comments, wrong rows next to comment hashes, trailing junk, duplicate or conflicting rows. Muskegon's
      mitigation 2: --canonical-from-git.
  Text checks: Jupiter N1 (glued infix names, an annotation glued to a word), Jupiter N3 (RTE-10 row pinning for the
      other-build-file and CI checks), Jupiter N6 / Pluto (gradle.properties values).
  Real Gradle (opt in, SHARED_GUARD_GRADLE_TESTS=1): Muskegon's load-time snapshot of the canonical files.
Prepared by 水銀 (Grok Bot) for Mitch.
"""
import hashlib
import importlib.util
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

import test_voice_shared_guard as wiring

ROOT = pathlib.Path(__file__).resolve().parent
PKG = "org/tuuwanasavi/synthshai"
GUARD = ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")
CANON = ROOT / "android-app/app/src/main/java" / PKG


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


otc = _load("otc_r8", ROOT / "android-app/tools/offline_trust_checks.py")
verify = _load("verify_r8", ROOT / "tools/gradle/verify_shared_guard_build.py")

WF = ".github/workflows/android-voice-confirm.yml"
INIT = "-I ../.trusted-init/shared-guard-assert.init.gradle"
NONCE_ENV = "${{ github.run_id }}-${{ github.run_attempt }}"
_REAL = (ROOT / WF).read_text(encoding="utf-8")
GL = next(l for l in _REAL.splitlines() if l.strip().startswith("run: gradle "))
VL = next(l for l in _REAL.splitlines() if "verify_shared_guard_build.py" in l and "run:" in l)
GUARD_DEX_MARK = '\n\n  # Pluto (Grok Bot), gate 3 round 8, FAULT 1'
UPLOAD = "      - name: Upload diagnostic debug APK for review only"
PACKAGE = "      - name: Package diagnostic APK"


def _step(run, wd=True, env=True, extra=""):
    s = "      - name: extra\n"
    if wd:
        s += "        working-directory: android-voice-research\n"
    if env:
        s += "        env:\n          SHARED_GUARD_NONCE: %s\n" % NONCE_ENV
    return s + extra + "        run: %s\n\n" % run


class CiTree:
    def __init__(self, case):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r8_ci_"))
        case.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / ".github/workflows").mkdir(parents=True)
        shutil.copytree(ROOT / "tools", self.tmp / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        self.wf = self.tmp / WF
        self.wf.write_text(_REAL, encoding="utf-8")

    def edit(self, old, new):
        t = self.wf.read_text(encoding="utf-8")
        assert t.count(old) >= 1, old
        self.wf.write_text(t.replace(old, new, 1), encoding="utf-8")
        return otc.voice_ci_assert_problems(self.tmp)


class CiReviewCasesTest(unittest.TestCase):
    """The named R7 review cases. Each must be refused by RTE-10's CI check."""

    def refused(self, old, new, needle=None):
        found = CiTree(self).edit(old, new)
        self.assertNotEqual(found, [], new)
        if needle:
            self.assertTrue(any(needle in p for p in found), found)
        return found

    def test_the_real_workflow_passes(self):
        self.assertEqual(otc.voice_ci_assert_problems(ROOT), [])
        self.assertIn("--canonical-from-git HEAD", VL)

    # SHAI (ChatGPT)
    def test_shai_init_flag_inside_ci_notes(self):
        self.refused(GL, GL.replace(" " + INIT, ' -PciNotes="' + INIT + '"'), "without -I")
        self.refused(GL, GL.replace(" " + INIT, " -PciNotes=" + INIT.replace(" ", "")), "without -I")

    def test_shai_verifier_through_printf(self):
        self.refused(VL, VL.replace("run: ", "run: printf '%s\\n' "), "verifier step must run exactly")

    def test_shai_or_true_if_false_continue_on_error(self):
        self.refused(VL, VL + " || true", "verifier step must run exactly")
        self.refused(GL, GL + " || true", "shell syntax")
        self.refused(VL, VL.replace("run:", "if: false\n        run:"), "has if:")
        self.refused(VL, VL.replace("run:", "continue-on-error: true\n        run:"), "has continue-on-error:")
        self.refused(GL, GL.replace("run:", "continue-on-error: true\n        run:"), "has continue-on-error:")

    # Hope (Grok Bot)
    def test_hope_off_suffix(self):
        self.refused(GL, GL.replace(".init.gradle", ".init.gradle.off"), "without -I")

    def test_hope_init_flag_only_in_an_echo(self):
        self.refused(GL, '        run: echo "%s" && %s' % (INIT, GL.strip()[5:].replace(" " + INIT, "")), "without -I")
        self.refused(PACKAGE, _step("echo %s" % INIT) + PACKAGE)

    def test_hope_gradlew(self):
        self.refused(GL, GL.replace("run: gradle ", "run: ./gradlew "), "plain  gradle")

    # Jupiter (Grok Bot)
    def test_jupiter_bak_path(self):
        self.refused(GL, GL.replace(".init.gradle", ".init.gradle.bak"), "without -I")
        self.refused(GL, GL.replace("../.trusted-init/", "../.trusted-init.bak/"), "without -I")

    # Muskegon (Grok Bot)
    def test_muskegon_gradle_step_split_in_two(self):
        self.refused(PACKAGE, _step("|\n          gradle --no-daemon \\\n            :app:assembleRelease") + PACKAGE, "without -I")
        body = GL.strip()[5:]
        head, tail = body.split(" :app:", 1)
        self.refused(GL, "        run: |\n          %s \\\n            :app:%s" % (head, tail), "one-line run")

    def test_muskegon_extra_gradlew_step(self):
        self.refused(PACKAGE, _step("./gradlew :app:assembleDebug") + PACKAGE, "without -I")


class CiHardeningTest(unittest.TestCase):
    """Routes around Pluto's R7 step parser found while reviewing it (水銀)."""

    def refused(self, old, new, needle=None):
        found = CiTree(self).edit(old, new)
        self.assertNotEqual(found, [], new)
        if needle:
            self.assertTrue(any(needle in p for p in found), found)

    def test_shell_syntax_in_the_gradle_command(self):
        for extra in ("; gradle :app:assembleRelease", " && true", " $(true)", " \x60true\x60", " > /dev/null", " &",
                      " -PciNotes='x'", " ${HOME}"):
            self.refused(GL, GL + extra, "shell syntax")

    def test_arguments_outside_the_allow_list(self):
        for extra in (" --init-script ../x.gradle", " -Dorg.gradle.jvmargs=-javaagent:x", " -PciNotes=x", " assembleRelease",
                      " --offline", " -c ../settings2.gradle.kts", " -p ../other", " --configuration-cache"):
            self.refused(GL, GL + extra, "outside the allowed list")

    def test_a_second_init_flag_or_nonce(self):
        self.refused(GL, GL + " " + INIT, "without -I")
        self.refused(GL, GL + ' -DsharedGuardAssert.nonce="$SHARED_GUARD_NONCE"', "")

    def test_wrapper_and_disguised_gradle(self):
        for prog in ("gradlew", "../gradlew", "/usr/bin/gradle", "sh -c gradle", 'gra""dle', "gra\\dle", "env gradle", "nice gradle"):
            self.refused(GL, GL.replace("run: gradle ", "run: %s " % prog))
            self.refused(PACKAGE, _step(prog + " :app:assembleRelease") + PACKAGE, "")   # as an extra step, without -I

    def test_step_layout_tricks(self):
        self.refused(PACKAGE, "      - {name: x, run: gradle :app:assembleRelease}\n\n" + PACKAGE, "not written as")
        self.refused(GL, '        run: "%s"' % GL.strip()[5:].replace('"', ""), "")
        self.refused(GL, GL.replace("run:", "shell: bash --noprofile {0}\n        run:"), "has shell:")
        self.refused("        working-directory: android-voice-research\n        env:\n          SHARED_GUARD_NONCE",
                     "        working-directory: android-voice-research/app\n        env:\n          SHARED_GUARD_NONCE", "working-directory")

    def test_env_and_workflow_level_settings(self):
        self.refused("permissions:", "env:\n  BASH_ENV: x\n\npermissions:", "outside a step")
        self.refused("permissions:", "defaults:\n  run:\n    shell: bash\n\npermissions:", "outside a step")
        self.refused("    timeout-minutes: 30\n", "    timeout-minutes: 30\n    env:\n      JAVA_TOOL_OPTIONS: -javaagent:x\n", "outside a step")
        self.refused("        env:\n          SHARED_GUARD_NONCE: %s\n        run: gradle" % NONCE_ENV,
                     "        env:\n          SHARED_GUARD_NONCE: %s\n          JAVA_TOOL_OPTIONS: x\n        run: gradle" % NONCE_ENV, "sets env")
        self.refused(PACKAGE, _step("echo X=1 >> \"$GITHUB_ENV\"", wd=False, env=False) + PACKAGE, "GITHUB_ENV")

    def test_actions_jobs_and_yaml_features(self):
        self.refused(PACKAGE, "      - uses: gradle/gradle-build-action@v2\n        with:\n          arguments: :app:assembleRelease\n\n" + PACKAGE,
                     "outside the allowed list")
        self.refused(PACKAGE, "      - uses: gradle/actions/setup-gradle@v4\n        with:\n          arguments: :app:assembleRelease\n\n" + PACKAGE,
                     "Gradle arguments")
        self.refused("permissions:", "x: &a\n  b: 1\n\npermissions:", "anchor")
        self.refused("          retention-days: 7\n", "          retention-days: 7\n\n  second:\n    runs-on: ubuntu-latest\n    steps:\n      - run: true\n",
                     "exactly one job")

    def test_order(self):
        t = CiTree(self)
        text = t.wf.read_text(encoding="utf-8")
        up_at, gd_at = text.index(UPLOAD), text.index(GUARD_DEX_MARK)   # the guard-dex job stays last (Pluto, round 8)
        upload = text[up_at:gd_at]
        t.wf.write_text(text[:up_at].rstrip("\n") + "\n" + text[gd_at:], encoding="utf-8")
        found = t.edit(PACKAGE, upload.rstrip("\n") + "\n\n" + PACKAGE)   # upload moved before the verifier? no: after gradle,
        self.assertEqual(found, [])                                       # but still after the verifier: fine
        t = CiTree(self)
        vstart = text.index("      - name: Verify the shared-guard assertion ran")
        vstep = text[vstart:text.index(PACKAGE)]
        moved = text.replace(vstep, "")
        t.wf.write_text(moved.replace(GUARD_DEX_MARK, "\n\n" + vstep.rstrip("\n") + GUARD_DEX_MARK, 1), encoding="utf-8")
        self.assertTrue(any("before the verifier" in p for p in otc.voice_ci_assert_problems(t.tmp)))
        t.wf.write_text(text, encoding="utf-8")
        self.assertTrue(any("after the verifier" in p for p in t.edit(PACKAGE, _step(GL.strip()[5:]) + PACKAGE)))
        self.assertTrue(any("exactly once" in p for p in t.edit(PACKAGE, vstep + PACKAGE)))

    def test_eval_and_substitution_in_other_steps(self):
        for cmd in ("eval x", "sh -c x", "bash -c x", "echo $(id)", "exec true"):
            self.refused(PACKAGE, _step(cmd, wd=False, env=False) + PACKAGE, "eval, exec")


def _fake(root, nonce):
    voice = root / "android-voice-research"
    canon = root / "android-app/app/src/main/java" / PKG
    gen = voice / "app/build/generated/shared-guard/kotlin" / PKG
    rep = voice / "app/build/shared-guard-assert"
    for d in (canon, gen, rep, voice / "app/src/main/java"):
        d.mkdir(parents=True, exist_ok=True)
    rows = []
    for f in GUARD:
        data = (CANON / f).read_bytes()
        (canon / f).write_bytes(data)
        (gen / f).write_bytes(data)
        rows.append("%s %s" % (f, hashlib.sha256(data).hexdigest()))
    gen_root = (voice / "app/build/generated/shared-guard/kotlin").resolve()
    src = (voice / "app/src/main/java").resolve()
    (rep / "configuration.ok").write_text("%s\n%s\n%s\n" % (nonce, src, gen_root), encoding="utf-8")
    for t in ("sharedGuardAssert", "compileDebugKotlin"):
        (rep / (t + ".ok")).write_text(nonce + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return voice, rows


class StrictRecordTest(unittest.TestCase):
    """SHAI (ChatGPT), round 7 F2: the verifier must parse complete records strictly."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r8_verify_"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.voice, self.rows = _fake(self.tmp, "run-8")
        self.ok = self.voice / "app/build/shared-guard-assert/compileDebugKotlin.ok"

    def write(self, *lines, end="\n"):
        self.ok.write_text("\n".join(lines) + end, encoding="utf-8")
        return verify.problems(self.voice, "run-8")

    def test_good_run_passes(self):
        self.assertEqual(verify.problems(self.voice, "run-8"), [])

    def test_shai_1_stale_file_name(self):
        stale = self.rows[0].replace("OutputGuard.kt", "stale_OutputGuard.kt")
        self.assertTrue(any("not a guard record" in p for p in self.write("run-8", stale, *self.rows[1:])))
        self.assertTrue(any("no record of OutputGuard.kt" in p for p in self.write("run-8", stale, *self.rows[1:])))

    def test_shai_2_hashes_in_comments(self):
        found = self.write("run-8", *["# " + r for r in self.rows])
        self.assertTrue(any("not a guard record" in p for p in found))
        self.assertTrue(any("no record of" in p for p in found))

    def test_shai_3_wrong_rows_plus_comment_hashes(self):
        wrong = [r.split(" ")[0] + " " + "0" * 64 for r in self.rows]
        found = self.write("run-8", *(wrong + ["# " + r for r in self.rows]))
        self.assertTrue(any("not the canonical one" in p for p in found))
        self.assertTrue(any("not a guard record" in p for p in found))

    def test_shai_4_trailing_junk(self):
        self.assertTrue(any("not a guard record" in p for p in self.write("run-8", *self.rows, "junk")))
        self.assertTrue(any("not a guard record" in p for p in self.write("run-8", self.rows[0] + " junk", *self.rows[1:])))
        self.assertTrue(any("exactly one newline" in p for p in self.write("run-8", *self.rows, end="\n\n")))
        self.assertTrue(any("exactly one newline" in p for p in self.write("run-8", *self.rows, end="")))
        self.assertTrue(any("not a guard record" in p for p in self.write("run-8", *[r + "\r" for r in self.rows])))

    def test_shai_5_duplicate_or_conflicting_rows(self):
        self.assertTrue(any("more than once" in p for p in self.write("run-8", *self.rows, self.rows[0])))
        conflict = self.rows[0].split(" ")[0] + " " + "f" * 64
        found = self.write("run-8", *self.rows, conflict)
        self.assertTrue(any("more than once" in p for p in found))
        found = self.write("run-8", conflict, *self.rows)
        self.assertTrue(any("not the canonical one" in p for p in found))

    def test_nonce_line_is_exact(self):
        self.assertTrue(any("another run" in p for p in self.write("run-8 ", *self.rows)))
        self.assertTrue(any("another run" in p for p in self.write("#run-8", *self.rows)))
        self.assertTrue(any("not usable" in p for p in verify.problems(self.voice, "run-8\nOutputGuard.kt")))

    def test_configuration_record_is_strict(self):
        conf = self.voice / "app/build/shared-guard-assert/configuration.ok"
        good = conf.read_text(encoding="utf-8")
        conf.write_text(good + "/tmp/elsewhere\n", encoding="utf-8")
        self.assertTrue(any("not an allowed source folder" in p for p in verify.problems(self.voice, "run-8")))
        conf.write_text(good.splitlines()[0] + "\n" + good.splitlines()[1] + "\n", encoding="utf-8")
        self.assertTrue(any("shared-guard folder is not recorded" in p for p in verify.problems(self.voice, "run-8")))
        conf.write_text(good + good.splitlines()[2] + "\n", encoding="utf-8")
        self.assertTrue(any("recorded twice" in p for p in verify.problems(self.voice, "run-8")))

    def test_sharedguardassert_record_is_strict_too(self):
        ok = self.voice / "app/build/shared-guard-assert/sharedGuardAssert.ok"
        ok.write_text("run-8\n" + "\n".join(self.rows[:2]) + "\n", encoding="utf-8")
        self.assertTrue(any("sharedGuardAssert: no record of SynthCodeRegistry.kt" in p for p in verify.problems(self.voice, "run-8")))


GIT = shutil.which("git")


@unittest.skipUnless(GIT, "git not installed")
class CanonicalFromGitTest(unittest.TestCase):
    """Muskegon (Grok Bot), round 7 mitigation 2: in CI the canonical files must also be the committed ones."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r8_git_"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.voice, _ = _fake(self.tmp, "run-g")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.invalid")
        for cmd in (["init", "-q"], ["add", "android-app"], ["commit", "-q", "-m", "c"]):
            subprocess.run([GIT, "-C", str(self.tmp)] + cmd, check=True, env=env, capture_output=True)

    def test_committed_tree_passes(self):
        self.assertEqual(verify.problems(self.voice, "run-g", canonical_rev="HEAD"), [])
        self.assertEqual(verify.main([str(self.voice), "--nonce", "run-g", "--canonical-from-git", "HEAD"]), 0)

    def test_canonical_rewritten_on_disk_with_matching_records(self):
        # An L1-style build: android-app's copy, the generated copy and every record agree, but none is the committed file.
        bad = (CANON / "OutputGuard.kt").read_bytes().replace(b"HOLD", b"ALLOW", 1)
        (self.tmp / "android-app/app/src/main/java" / PKG / "OutputGuard.kt").write_bytes(bad)
        (self.voice / "app/build/generated/shared-guard/kotlin" / PKG / "OutputGuard.kt").write_bytes(bad)
        h = hashlib.sha256(bad).hexdigest()
        for name in ("sharedGuardAssert", "compileDebugKotlin"):
            ok = self.voice / "app/build/shared-guard-assert" / (name + ".ok")
            lines = ok.read_text(encoding="utf-8").splitlines()
            ok.write_text("\n".join(["OutputGuard.kt " + h if l.startswith("OutputGuard.kt ") else l for l in lines]) + "\n", encoding="utf-8")
        self.assertEqual(verify.problems(self.voice, "run-g"), [])   # local mode cannot see it (documented)
        self.assertTrue(any("not the committed one" in p for p in verify.problems(self.voice, "run-g", canonical_rev="HEAD")))

    def test_unreadable_revision_fails_closed(self):
        self.assertTrue(any("cannot read" in p for p in verify.problems(self.voice, "run-g", canonical_rev="no-such-rev")))


class GluedInfixAndAnnotationTest(unittest.TestCase):
    """Jupiter (Grok Bot), round 7 N1: text-only misses (the assertion already held them in real Gradle)."""

    def test_glued_forms_are_refused(self):
        real = wiring.GRADLE.read_text(encoding="utf-8")
        for form in ("if (false) (Unit)to\n    %s", "fun d() = (1)to\n    %s", "val x: Int? = 1\n    if (false) x!!to\n    %s",
                     'if (true) Unit else@[Suppress("x")]\n    %s', 'if (true) Unit else@Suppress("x")\n    %s'):
            self.assertNotEqual(wiring.check_gradle(real.replace(wiring.SRCDIR_LINE, form % wiring.SRCDIR_LINE)), [], form)
            self.assertNotEqual(wiring.check_gradle(real.replace(wiring.PREBUILD_LINE, form.replace("\n    ", "\n") % wiring.PREBUILD_LINE)), [], form)

    def test_ordinary_forms_still_pass(self):
        real = wiring.GRADLE.read_text(encoding="utf-8")
        for form in ("val p = (1) to 2\n    %s", 'val s = listOf("a")\n    %s', "val q = listOf(1).map { it }\n    %s"):
            self.assertEqual(wiring.check_gradle(real.replace(wiring.SRCDIR_LINE, form % wiring.SRCDIR_LINE)), [], form)


class VoiceTree:
    def __init__(self, case):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r8_rte10_"))
        case.addCleanup(shutil.rmtree, self.tmp)
        ignore = shutil.ignore_patterns("build", ".gradle", ".cxx", "__pycache__")
        for d in ("android-app", "android-voice-research", ".github", "tools"):
            shutil.copytree(ROOT / d, self.tmp / d, ignore=ignore)
        shutil.copy2(ROOT / "test_voice_shared_guard.py", self.tmp / "test_voice_shared_guard.py")

    def write(self, rel, text):
        p = self.tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def edit(self, rel, old, new):
        p = self.tmp / rel
        t = p.read_text(encoding="utf-8")
        assert t.count(old) == 1, old
        p.write_text(t.replace(old, new), encoding="utf-8")

    def row(self):
        return otc.rte10_row(self.tmp)


class Rte10RowPinningTest(unittest.TestCase):
    """Jupiter (Grok Bot), round 7 N3: the RTE-10 ROW (not just the helper) fails for the other-build-file, vocabulary,
    properties and CI checks."""

    def test_real_tree_passes(self):
        self.assertEqual(VoiceTree(self).row()["result"], "PASS")

    def assertRowFails(self, tree, needle):
        r = tree.row()
        self.assertEqual(r["result"], "FAIL", r["actual"])
        self.assertIn(needle, r["actual"])

    def test_buildsrc_fails_the_row(self):
        t = VoiceTree(self)
        t.write("android-voice-research/buildSrc/build.gradle.kts", "plugins { }\n")
        self.assertRowFails(t, "buildSrc")

    def test_ci_change_fails_the_row(self):
        t = VoiceTree(self)
        t.edit(WF, GL, GL.replace("run: gradle ", "run: ./gradlew "))
        self.assertRowFails(t, "plain  gradle")

    def test_properties_fail_the_row(self):
        t = VoiceTree(self)
        t.edit("android-voice-research/gradle.properties", "-Xmx2048m", "-Xmx2048m -\\u006aavaagent:/tmp/a.jar")
        self.assertRowFails(t, "plain key=value")
        t = VoiceTree(self)
        t.edit("android-voice-research/gradle.properties", "-Xmx2048m", "-Xmx2048m -XX:+UnlockDiagnosticVMOptions")
        self.assertRowFails(t, "outside the allow-list")
        t = VoiceTree(self)
        t.write("android-voice-research/app/gradle.properties", "android.useAndroidX=true\n")
        self.assertRowFails(t, "only the root gradle.properties")
        for old, new in (("android.useAndroidX=true", "android.useAndroidX=false"), ("kotlin.code.style=official", "kotlin.code.style=obsolete"),
                         ("org.gradle.caching=true", "org.gradle.caching=maybe")):
            t = VoiceTree(self)
            t.edit("android-voice-research/gradle.properties", old, new)
            self.assertRowFails(t, "not an allowed value")
        for line in ("org.gradle.configuration-cache=true", "kotlin.code.style=official", "android.useAndroidX=false",
                     "org.gradle.jvmargs:-Xmx1g", "org.gradle.jvmargs = -Xmx1g"):
            t = VoiceTree(self)
            t.edit("android-voice-research/gradle.properties", "org.gradle.caching=true", "org.gradle.caching=true\n" + line)
            self.assertEqual(t.row()["result"], "FAIL", line)

    def test_vocabulary_fails_the_row(self):
        t = VoiceTree(self)
        t.edit("android-voice-research/app/build.gradle.kts", wiring.SRCDIR_LINE, wiring.SRCDIR_LINE + '\n    Thread { }.start()')
        self.assertRowFails(t, "vocabulary")


# ---------------------------------------------------------------------------------------------------- real Gradle
GRADLE = shutil.which("gradle")
RUN = os.environ.get("SHARED_GUARD_GRADLE_TESTS") == "1" and GRADLE and os.environ.get("JAVA_HOME") and (
    os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT"))


@unittest.skipUnless(RUN, "real Gradle runs: set SHARED_GUARD_GRADLE_TESTS=1 (needs gradle, JAVA_HOME, ANDROID_HOME)")
class SnapshotGradleTest(unittest.TestCase):
    """Muskegon's mitigation (round 7 review): the init script snapshots android-app's guard files when it loads, so a
    build script that rewrites them (and so the copy) is held. It does NOT stop a thread that swaps the generated file
    after sharedGuardAssert (Jupiter's variant) or a doFirst/doLast swap around compile; those are documented limits."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r8_gradle_"))
        ignore = shutil.ignore_patterns("build", ".gradle", ".cxx", "__pycache__")
        shutil.copytree(ROOT / "android-voice-research", cls.tmp / "android-voice-research", ignore=ignore)
        shutil.copytree(ROOT / "tools", cls.tmp / "tools", ignore=ignore)
        cls.canon = cls.tmp / "android-app/app/src/main/java" / PKG
        cls.canon.mkdir(parents=True)
        for f in GUARD:
            shutil.copy2(CANON / f, cls.canon / f)
        cls.voice = cls.tmp / "android-voice-research"
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        before = {f: (self.canon / f).read_bytes() for f in GUARD}
        gradle_file = self.voice / "app/build.gradle.kts"
        text = gradle_file.read_text(encoding="utf-8")

        def restore():
            for f, b in before.items():
                (self.canon / f).write_bytes(b)
            gradle_file.write_text(text, encoding="utf-8")
        self.addCleanup(restore)
        self.gradle_file, self.text = gradle_file, text

    def gradle(self, dry=False):
        type(self).n += 1
        nonce = "r8-test-%d" % self.n
        cmd = ["nice", "-n", "19", GRADLE, "--no-daemon", "--max-workers=2", "-q", "-I",
               str(self.tmp / "tools/gradle/shared-guard-assert.init.gradle"), "-DsharedGuardAssert.nonce=" + nonce]
        if os.environ.get("SHARED_GUARD_GRADLE_OFFLINE") == "1":
            cmd.append("--offline")
        if dry:
            cmd.append("-m")
        cmd.append(":app:compileDebugKotlin")
        p = subprocess.run(cmd, cwd=self.voice, capture_output=True, text=True, timeout=1800)
        return p.returncode, p.stdout + p.stderr, nonce

    def test_0_real_tree_passes(self):
        rc, out, nonce = self.gradle()
        self.assertEqual(rc, 0, out[-3000:])
        self.assertEqual(verify.problems(self.voice, nonce), [])

    def test_canonical_rewritten_during_configuration_is_held(self):   # Pluto's R7 L1 attack, minus the restore hook
        self.gradle_file.write_text(self.text + '\nval canonGuard = file("../../android-app/app/src/main/java/' + PKG +
                                    '/OutputGuard.kt")\ncanonGuard.writeText(canonGuard.readText() + "// x")\n', encoding="utf-8")
        rc, out, _ = self.gradle(dry=True)
        self.assertNotEqual(rc, 0, out[-3000:])
        self.assertIn("SHARED-GUARD ASSERT FAILED", out, out[-3000:])
        self.assertIn("changed during configuration", out, out[-3000:])

    def test_canonical_rewritten_before_the_copy_is_held(self):   # the same edit, at execution time, before syncSharedGuard
        self.gradle_file.write_text(self.text + '\ntasks.named("syncSharedGuard") { doFirst { file("../../android-app/app/src/main/java/' +
                                    PKG + '/OutputGuard.kt").appendText("// x") } }\n', encoding="utf-8")
        rc, out, _ = self.gradle()
        self.assertNotEqual(rc, 0, out[-3000:])
        self.assertIn("SHARED-GUARD ASSERT FAILED", out, out[-3000:])
        self.assertIn("changed during this build", out, out[-3000:])


if __name__ == "__main__":
    unittest.main()
