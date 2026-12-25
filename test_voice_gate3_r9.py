"""Gate 3 round 9: the R8 review faults in RTE-10's workflow reader, each repro with canonical, quoted and escaped twins.

SHAI (ChatGPT) F1: quoted or escaped job/workflow keys ("if": false, "i\u0066": false, "continue-on-error": true).
Jupiter (Grok Bot) F1: " #" inside quotes or a run block, double-quote escapes (gra\x64le, gra\u0064le), $'..' and globs,
    and the same tricks hiding a tools/gradle write; Jupiter's test gaps (individual reader checks, the $ template
    refusal, the configuration.ok nonce).
Pluto (Grok Bot) F2: rebuilds after the verifier (matrix, $\x7bG}dle, gra$\x7b{ '' }}dle, $'\x67radle', printf -v, sh, python3, make,
    ./x, a second workflow file); N2 one upload step. Hope (Grok Bot): on: triggers pinned (n1), action inputs and runner
    pinned (N6, N7, N23). Prepared by 水銀 (Grok Bot) for Mitch.
"""
import importlib.util
import pathlib
import shutil
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
WF = ".github/workflows/android-voice-confirm.yml"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


otc = _load("otc_r9", ROOT / "android-app/tools/offline_trust_checks.py")
verify = _load("verify_r9", ROOT / "tools/gradle/verify_shared_guard_build.py")
REAL = (ROOT / WF).read_text(encoding="utf-8")
PACKAGE = "      - name: Package diagnostic APK"
JOB = "    timeout-minutes: 30\n"
TOP = "permissions:"
NONCE = "${{ github.run_id }}-${{ github.run_attempt }}"
GL = next(l for l in REAL.splitlines() if l.strip().startswith("run: gradle "))


def step(run, extra=""):
    return "      - name: extra\n        working-directory: android-voice-research\n%s        run: %s\n\n" % (extra, run)


class Base(unittest.TestCase):
    def check(self, old, new, extra_files=None, replace_all=False):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="r9_ci_"))
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(ROOT / ".github", tmp / ".github")
        shutil.copytree(ROOT / "tools", tmp / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        text = REAL
        if old is not None:
            self.assertGreaterEqual(text.count(old), 1, old)
            text = text.replace(old, new) if replace_all else text.replace(old, new, 1)
        (tmp / WF).write_text(text, encoding="utf-8")
        for rel, body in (extra_files or {}).items():
            (tmp / rel).write_text(body, encoding="utf-8")
        return otc.voice_ci_assert_problems(tmp)

    def refused(self, old, new, needle):
        found = self.check(old, new)
        self.assertTrue(any(needle in p for p in found), (new, found))


class ShaiQuotedKeysTest(Base):
    def test_real_workflow_passes(self):
        self.assertEqual(self.check(None, None), [])

    def test_job_level_if(self):
        for form in ("    if: false\n", '    "if": false\n', "    'if': false\n", '    "i\\u0066": false\n'):
            self.assertNotEqual(self.check(JOB, JOB + form), [], form)
        self.refused(JOB, JOB + '    "if": false\n', "quoted, escaped")
        self.refused(JOB, JOB + '    "i\\u0066": false\n', "quoted, escaped")

    def test_job_level_continue_on_error(self):
        self.refused(JOB, JOB + "    continue-on-error: true\n", "job key not allowed")
        self.refused(JOB, JOB + '    "continue-on-error": true\n', "quoted, escaped")
        self.refused(JOB, JOB + "    'continue-on-error': true\n", "quoted, escaped")

    def test_workflow_level_and_step_level_quoted_keys(self):
        self.refused(TOP, "env:\n  X: 1\n" + TOP, "top-level workflow key not allowed")
        self.refused(TOP, '"env":\n  X: 1\n' + TOP, "quoted, escaped")
        self.refused(TOP, '"\\u0065nv":\n  X: 1\n' + TOP, "quoted, escaped")
        vl = next(l for l in REAL.splitlines() if "verify_shared_guard_build.py" in l and "run:" in l)
        self.refused(vl, vl.replace("run:", '"if": false\n        run:'), "quoted, escaped")
        self.refused(vl, vl.replace("run:", '"continue-on-error": true\n        run:'), "quoted, escaped")
        self.refused(vl, vl.replace("run:", '? if\n        : false\n        run:'), "not understood")


class JupiterYamlTest(Base):
    def test_y1_hash_in_quoted_run(self):
        self.refused(PACKAGE, step("echo x; gradle --no-daemon :app:assembleDebug") + PACKAGE, "without -I")
        self.refused(PACKAGE, step("'echo \" #\"; gradle --no-daemon :app:assembleDebug'") + PACKAGE, "'#' on a line with quotes")
        self.refused(PACKAGE, step("\"echo ' #'; gradle --no-daemon :app:assembleDebug\"") + PACKAGE, "quoted run value")

    def test_y2_hash_in_run_block(self):
        self.refused(PACKAGE, step("|\n          echo x\n          gradle --no-daemon :app:assembleDebug") + PACKAGE, "without -I")
        self.refused(PACKAGE, step("|\n          echo \" #\"; gradle --no-daemon :app:assembleDebug") + PACKAGE, "'#' inside a block scalar")
        self.refused(PACKAGE, step("|\n          echo ' #'; gradle --no-daemon :app:assembleDebug") + PACKAGE, "'#' inside a block scalar")

    def test_y3_y4_double_quote_escapes(self):
        self.refused(PACKAGE, step("gradle --no-daemon :app:assembleDebug") + PACKAGE, "without -I")
        self.refused(PACKAGE, step('"gradle --no-daemon :app:assembleDebug"') + PACKAGE, "quoted run value")
        for esc in ("\\x64", "\\u0064", "\\U00000064"):
            self.refused(PACKAGE, step('"gra%sle --no-daemon :app:assembleDebug"' % esc) + PACKAGE, "backslash escape inside double quotes")

    def test_y3_after_the_verifier(self):
        up = "      - name: Upload diagnostic debug APK for review only"
        self.refused(up, step("gradle --no-daemon :app:assembleDebug") + up, "after the verifier")
        self.refused(up, step('"gra\\x64le --no-daemon :app:assembleDebug"') + up, "backslash escape")

    def test_y6_ansi_c_and_y7_glob(self):
        self.refused(PACKAGE, step("gra$'\\x64'le :app:assembleDebug") + PACKAGE, "ANSI-C")
        self.refused(PACKAGE, step("/opt/*/bin/gr?dle :app:assembleDebug") + PACKAGE, "")
        self.refused(PACKAGE, step("/opt/x/bin/gr?dl? :app:assembleDebug") + PACKAGE, "shell glob")
        self.refused(PACKAGE, step("/opt/x/bin/gr[a]dl[e] :app:assembleDebug") + PACKAGE, "shell glob")

    def test_hidden_tools_gradle_write(self):
        self.refused(PACKAGE, step("cp x tools/gradle/shared-guard-assert.init.gradle") + PACKAGE, "")
        self.refused(PACKAGE, step("echo x; cp x tools/gr*/shared-guard-assert.init.gr*") + PACKAGE, "shell glob")
        self.refused(PACKAGE, step("'echo \" #\"; cp x tools/gradle/shared-guard-assert.init.gradle'") + PACKAGE, "'#' on a line with quotes")
        self.refused(PACKAGE, step("|\n          echo \" #\"; cp x tools/gradle/shared-guard-assert.init.gradle") + PACKAGE, "'#' inside a block scalar")
        self.refused(PACKAGE, step('"cp x tools/gr\\x61dle/shared-guard-assert.init.gradle"') + PACKAGE, "backslash escape")


class PlutoRebuildTest(Base):
    def test_matrix_and_expressions(self):
        self.refused(JOB, JOB + "    strategy:\n      matrix:\n        cmd: [x]\n", "job key not allowed")
        self.refused(PACKAGE, step("${{ matrix.cmd }}") + PACKAGE, "expression")
        self.refused(PACKAGE, step("gra${{ '' }}dle :app:assembleDebug") + PACKAGE, "expression")

    def test_variable_built_and_interpreters(self):
        for cmd, needle in (("G=gra; ${G}dle :app:assembleDebug", "glues a variable"),
                            ("G=gra; H=dle; $G$H :app:assembleDebug", "glues a variable"),
                            ("printf -v G x; $G :app:assembleDebug", "another interpreter"),
                            ("sh native-tests/rebuild.sh", "another interpreter"),
                            ("python3 x.py", "another interpreter"),
                            ("make all", "another interpreter"),
                            ("./x", "another interpreter"),
                            ("env X=1 true", "another interpreter")):
            self.refused(PACKAGE, step(cmd) + PACKAGE, needle)

    def test_second_workflow_file(self):
        found = self.check(None, None, {".github/workflows/other-voice.yml": "on: push\njobs:\n  b:\n    runs-on: ubuntu-latest\n    steps:\n      - run: cd android-voice-research && gradle :app:assembleDebug\n"})
        self.assertTrue(any("another workflow" in p for p in found), found)

    def test_one_reviewed_upload_step(self):
        up = "      - name: Upload diagnostic debug APK for review only"
        i = REAL.index(up)
        block = REAL[i:REAL.index("\n\n", i) + 2]
        self.refused(PACKAGE, block + PACKAGE, "exactly one upload step")
        self.refused("          path: deliverables/android-diagnostics/\n", "          path: android-voice-research/\n", "inputs other than the reviewed")


class HopePinsTest(Base):
    def test_triggers_pinned(self):
        self.refused("  pull_request:\n    paths:\n", "  pull_request:\n    branches: [nothing]\n    paths:\n", "triggers (on:)")
        self.refused("      - research/voice-reviewed-qwen-09\n", "      - other-branch\n", "triggers (on:)")

    def test_action_versions_and_inputs(self):
        self.refused("uses: gradle/actions/setup-gradle@8da46b539cd8fe6ab27ca75128919a18d757604c\n        with:\n          gradle-version: '8.10.2'\n\n      - name: Confirm",
                     "uses: gradle/actions/setup-gradle@v4\n        with:\n          gradle-version: '8.10.2'\n\n      - name: Confirm", "unreviewed version")
        self.refused("        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n\n      - name: Set up Java 17",
                     "        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n        with:\n          ref: other\n\n      - name: Set up Java 17", "inputs other than")
        self.refused("          distribution: temurin\n          java-version: '17'\n\n      - name: Verify",
                     "          distribution: jdkfile\n          java-version: '17'\n\n      - name: Verify", "inputs other than")

    def test_runner_and_container(self):
        self.refused("    runs-on: ubuntu-latest\n    timeout-minutes: 30\n", "    runs-on: self-hosted\n    timeout-minutes: 30\n", "ubuntu-latest")
        self.refused(JOB, JOB + "    container: x\n", "job key not allowed")


class JupiterReaderGapsTest(Base):
    """Jupiter, round 8 section 6: each reader check pinned by its own negative test."""

    def test_individual_reader_checks(self):
        vl = next(l for l in REAL.splitlines() if "verify_shared_guard_build.py" in l and "run:" in l)
        cases = (
            (vl, vl.replace("run:", "foo: bar\n        run:"), "step key 'foo' is not supported"),
            (vl, vl.replace("run:", "name: again\n        run:"), "given twice"),
            (vl, vl.replace("run:", "id: !tag x\n        run:"), "flow value, anchor, alias or tag"),
            (PACKAGE, "    - name: odd\n      run: true\n\n" + PACKAGE, "job key not allowed"),
            (vl, vl.replace("run:", "working-directory: android-voice-research\n        run:"), "extra keys"),
            ("          SHARED_GUARD_NONCE: %s\n        run: python3" % NONCE, "          SHARED_GUARD_NONCE: x\n        run: python3", "verifier step env must be exactly"),
            ("          SHARED_GUARD_NONCE: %s\n        run: gradle" % NONCE, "          SHARED_GUARD_NONCE: x\n        run: gradle", "gradle step env must be exactly"),
            (GL, GL + ' -DsharedGuardAssert.nonce="$SHARED_GUARD_NONCE"', "shell syntax"),   # the nonce-once rule is behind the shell-syntax rule (redundant, kept)
            (GL, GL.replace(" :app:assembleDebug", ""), "runs no :app: task"),
        )
        for old, new, needle in cases:
            self.refused(old, new, needle)
        lines = REAL.splitlines()
        lines = [("        run: true" if l.strip().startswith("run: gradle ") else l) for l in lines]
        found = self.check(None, None)
        import tempfile, shutil, pathlib as pl
        tmp = pl.Path(tempfile.mkdtemp(prefix="r9_nog_")); self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(ROOT / ".github", tmp / ".github"); shutil.copytree(ROOT / "tools", tmp / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        (tmp / WF).write_text("\n".join(lines) + "\n", encoding="utf-8")
        found = otc.voice_ci_assert_problems(tmp)
        self.assertTrue(any("runs no gradle command" in p for p in found), found)

    def test_vocabulary_string_template(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="r9_voc_"))
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(ROOT / "android-voice-research", tmp / "v", ignore=shutil.ignore_patterns("build", ".gradle", ".cxx"))
        self.assertEqual(otc._voice_vocabulary_problems(tmp / "v"), [])
        g = tmp / "v/app/build.gradle.kts"
        t = g.read_text(encoding="utf-8")
        g.write_text(t.replace('namespace = "', 'namespace = "$' + '{1}', 1), encoding="utf-8")
        self.assertTrue(any("string template" in p for p in otc._voice_vocabulary_problems(tmp / "v")))

    def test_configuration_ok_nonce(self):
        import test_voice_gate3_r8 as r8
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="r9_conf_"))
        self.addCleanup(shutil.rmtree, tmp)
        voice, _ = r8._fake(tmp, "run-9")
        self.assertEqual(verify.problems(voice, "run-9"), [])
        conf = voice / "app/build/shared-guard-assert/configuration.ok"
        lines = conf.read_text(encoding="utf-8").split("\n")
        conf.write_text("\n".join(["run-old"] + lines[1:]), encoding="utf-8")
        self.assertTrue(any(p.startswith("configuration: recorded for another run") for p in verify.problems(voice, "run-9")))


if __name__ == "__main__":
    unittest.main()
