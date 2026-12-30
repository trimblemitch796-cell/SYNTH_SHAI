"""Pin the trusted JNI export check and the baseline dirty-tree refusal.

Existing tests only build ELF magic bytes, so these tests embed tiny AArch64 shared
libraries compiled with Android NDK 27.2.12479018 clang (--target=aarch64-linux-android24
-shared -fPIC -nostdlib -s -Wl,--build-id=none). They are read as data, never loaded.
Embedding them means the tests run without a compiler or the NDK.
Standard library only; no Gradle and no network.
"""
import base64
import contextlib
import importlib.util
import io
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent
VOICE_FILE = "android-voice-research/app/src/main/cpp/chat.cpp"
NATIVE_ENTRY = "lib/arm64-v8a/libshai_local.so"
EXPECTED = "Java_org_tuuwanasavi_synthshai_LocalEngine_generate"
EXTRA = "Java_org_tuuwanasavi_synthshai_LocalEngine_extra"
DIRTY = "PR working tree has uncommitted changes; baseline reads HEAD only"


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


calls = load("calls_mutation_pins", "tools/gradle/verify_guard_calls.py")
baseline = load("baseline_mutation_pins", "tools/gradle/verify_guard_baseline.py")

# zlib-compressed libshai_local.so fixtures.
ELF_FIXTURES = {
    "honest": (
        "eNqtVM1u00AQ3sQtCm0PEemholVrCQ4pFMdxkiYpF0AtrVAOtCfExWy8G9tg70brTSAIiT4Cj9EHQOLa"
        "B+DACXHkgngABBckyrrZbWxD+JE6kv1lPs+3OzuzmZc7nbv5XA4o08AbMPEAuCXxw0ySa4GCeM+DOXBB"
        "+DOJuCwe59JYkHxO6qbZopZGUJzoZpPfS2kspsNTujjXstSVr6TxUJ1zIa3L/6NOoTrfwSeOZv5jP1Xz"
        "+1L3Oj/2s7gC0qhquC90F8D5WZzPJXFyVVd1robkV0q/9lM9l2Ni7jSzYuwXPje/lJxXBrgHh9CmzLX5"
        "YPAUEhjBoW9HI8K9yIO+3aEODHaI6xNsu5hgBjkGlCGfQDayewPicJ8SsceydnNJ9uaR6JMp0BO4neh7"
        "7vkByL1YzS0vrJ1ycXy5OMl3UTwbcR0TnLKP2tq1Y81+r4PDgxhjbjXT3+8nJzTZt7Payz7NS3dJ4qzE"
        "QH6fk/6uxK8/xuvt5ac0pOOTJ5ht6Z3Otl5tGaZRA7cJYtRHerlq1Ztmu9ne0K/3XSreXRpwAQGPnTCI"
        "uS6MMNIp0VnDslrVprOuOwEkrj7ELBJllYvqZY/zfrRVqcDx6oZLqRvgiA6Ygw2HhhVOaeCIfpFKEAzD"
        "G31GH2OH66hlmjVYb2yiah3WEO62zEbdQRA2rHav1+2ZFmp3rU1rHQADjUg0CoHhkoHhwcgbM5wBA3t2"
        "j8EQ2x5KeMDg+Bk/jYKh7wCD4YBRuw+RuBwuiNMKMREBkSdW4bB7Lvd/ftLOyQ+Je2fzchxbyPT7oni+"
        "iTuiZKqvCq+C9P8+ewdLcu185t4o3P1NvklblpzST5sjIDNHlK1n9O/yadzOxGfzryVmbmpOa5n5PGX/"
        "ttSq8X82P7X0/NQy+6t170hOfT+S+iNJPFj4c/32JWdmeKV/O6X+Ch8m9k4alwdFf+nfT0dZuyw="
    ),
    "extra": (
        "eNqtVUFv0zAUdpoNlW2Hie0wMbRFgsMGI03Tdm0HB0AbqlAPbEcuwY3dJJDYVeIWhpDYj4DfAsdJXHbg"
        "hBBnLogrEgIhITGc1V4TQ4FJe1L69b28z35+n/v6bKt9u6BpQJoOXoKRB8ANgd8nsrEGKPLPaTAFznB/"
        "IpOn4r6Wx6KIa4I3zqp6HsHsiDeZfT+Xx9l8eo6X1toSvNbFPO6J9FczeV7hP3kS5fl2PjI0cYL9ZM/v"
        "Ct67wtBX8QLIo+zhNuedAadnaT3n+MllX+W5aiJ+fe53PeVzPq2L12vwLqZ+8VP9y+u38y/AHTiADo09"
        "h/X7jyCBCRwETrJLmJ/4MHDa1IXhFvECgh0PExxDhk/CwY9ZDNMaFvVrC0K7+1xHi6PPcTNzL7QnO0B7"
        "uqQtziwfxdL8ldnReeb5s5b2OROT9kFfvryvO+8NsLeTYhpbUvT/cXhIs7oeayN0nBbugsBJgaF4PyX8"
        "rsCvP4frtQpjBGsH5CGON4x2e9MoN0zLrICbBMU0QMZK2a7WrWa9uWZc6XmUf3ZoyDiELHWiMI11YIKR"
        "QYkR12y7Ua67q4YbQuIZAxwnAY8PFzVWfMZ6yUapBIermx6lXogT2o9dbLo0KjFKQ5drQ0phOIiu9mL6"
        "ALvMQA3LqsBqbR2Vq7CCcKdh1aougrBmN7vdTteyUbNjr9urAJholyS7ETA90jd9mPjDCIuBiX2nG8MI"
        "Oz7KeMBkXPyjLBgFLjBjHMbU6UGEAuKBtKwIE56Q+HwVBjun8vuYHsk5+iKwdTxPh7lFRe+z/PnG74ik"
        "SV0lXgL5uaDewTmxdkG5NxK7f6g3a4siJvnj5gxQ5oy0VYX/uZDHTSVfrb+Smcm5Oa4r83vM/k3BlX8P"
        "x/NVz89XXdlfrntLxOT7A8E/EIHGzN/7ty1ilhKX/Ddj+i/xXmbvrD0XB0X/0O8XwybMnA=="
    ),
    "zero": (
        "eNqtVM1u00AQHttpFZoiVQ2HikitBZcEiuM4SZOUS0HAKYe2Ry5h7XVsg+2NbKdqEBJ9BB6CB+iNax+A"
        "AyfOXHgEuIAo62Q3sVcNP1JHsj/P7Hw762929+3T/jNZkoCbAh9g4QEcMHxRyMa6UKTvEqzBKvULmTwR"
        "L6Q8FllcYrxl9l7OI2wseCvZ8c088vk5ZnnpWs8Z7/xOHs9Y+uHNPE/+R96ZUPf4a4IL/1GPa37IeJjx"
        "RLwFeeQaHlHeKlyfpevZpH8u6iplntvTgcI8XrbeaUAi7IUomgyG49BKPBLSsYrycIPlHNCP6kJekF4f"
        "g/RmW6qs70xjW+nYRqZ/1L4oO/culMHn9Htb0PnH5SXJ6jfXgOlVYu4WwxWuMxtfY36Z4bdfs/l0eYkw"
        "fS98ZUf7ar//RG10NV1rwqMQR8TDarVhtDp6r9PbVe+PHELfJvETCn6SOoGfxkwU21gloRq1DaPb6Fg1"
        "1fJR6KgndhRTudikatVNklG8X6+j2eyaQ4jj2zEZR5atWSSoJ4T4lou8sO77J8GDUURe2lai4q6uN1Gr"
        "vYcbLdTEttnV2y0LI9Q2esOhOdQN3DONPaMGoOFJGE8C0JxwrLkodmeRJALNdgfDCAX2wMUZD7TEPk2m"
        "WSjwLNAi24/IYIQwbboD6bICO6QJsUtnSZB5LfuwtGjn4oOhPr+3ZrlFod836POd7hFO433lqEL+/BWF"
        "+mU2tyzsG47lK9abtQqLcf6y8wzCeeZWE/inch53hXxx/c3M3Ze7L+Wr88X6PcZVQLjH5Pw9pgj1+fl+"
        "zGJ8XL/LkAU+rf9ZvyMW04U4539coj/H55naWfvJgvgv/fsNcZ6kBA=="
    ),
}


def identity_env():
    env = os.environ.copy()
    for role in ("AUTHOR", "COMMITTER"):
        env["GIT_%s_NAME" % role] = "Mitchell"
        env["GIT_%s_EMAIL" % role] = "279121610+trimblemitch796-cell@users.noreply.github.com"
    return env


DEX_CHECKS = (
    "problems_from_dump",
    "sink_type_problems",
    "generation_result_problems",
    "generate_to_decode_problems",
    "generation_method_return_and_handler_problems",
    "strict_worker_sequence_problems",
    "native_generate_problems",
    "same_lambda_problems",
    "guarded_ctor_problems",
    "reflection_problems",
)


class JniExportPins(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="jni-pins-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def apk(self, fixture):
        apk = self.tmp / (fixture + ".apk")
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr("classes.dex", b"dex\n035\0")
            z.writestr(NATIVE_ENTRY, zlib.decompress(base64.b64decode(ELF_FIXTURES[fixture])))
        return apk

    def run_main(self, apk):
        # Isolate the real native checks from the unrelated DEX dump and its checks.
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(calls, "trusted_dexdump", return_value=("unused", None)))
            stack.enter_context(mock.patch.object(calls, "dexdump_text", return_value=""))
            for name in DEX_CHECKS:
                stack.enter_context(mock.patch.object(calls, name, return_value=[]))
            stack.enter_context(contextlib.redirect_stdout(output))
            code = calls.main(["--apk", str(apk)])
        return code, output.getvalue()

    def test_only_expected_jni_export_passes(self):
        apk = self.apk("honest")
        self.assertEqual(calls.native_jni_export_problems(apk), [])
        self.assertEqual(self.run_main(apk), (0, "GUARD-CALLS VERIFY OK\n"))

    def assert_rejected(self, fixture, symbols):
        apk = self.apk(fixture)
        expected = ["%s exports Java_ symbols %s, expected only LocalEngine.generate" % (NATIVE_ENTRY, symbols)]
        self.assertEqual(calls.native_jni_export_problems(apk), expected)
        self.assertEqual(self.run_main(apk), (1, "GUARD-CALLS VERIFY FAIL: " + expected[0] + "\n"))

    def test_extra_jni_export_fails(self):
        self.assert_rejected("extra", [EXPECTED, EXTRA])

    def test_zero_jni_exports_fails(self):
        self.assert_rejected("zero", [])


class BaselineDirtyTreePins(unittest.TestCase):
    def git(self, repo, *args):
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True, capture_output=True, text=True, env=identity_env(),
        ).stdout

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="baseline-dirty-pins-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.trusted = self.tmp / "trusted"
        self.pr = self.tmp / "pr"
        self.trusted.mkdir()
        self.git(self.trusted, "init", "-q")
        manifest = "tools/gradle/guard-baseline.sha256"
        for rel in (manifest,) + tuple(baseline.REQUIRED):
            src = ROOT / rel
            if not src.is_file():
                src = ROOT / "tools/gradle/guard-baseline-fixtures" / pathlib.Path(rel).name
            dest = self.trusted / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        shutil.copyfile(ROOT / "tools/gradle/verify_guard_baseline.py",
                        self.trusted / "tools/gradle/verify_guard_baseline.py")
        self.git(self.trusted, "add", "-A")
        self.git(self.trusted, "-c", "commit.gpgsign=false", "commit", "-qm", "scratch")
        shutil.copytree(self.trusted, self.pr)
        self.assertEqual(self.git(self.pr, "status", "--porcelain"), "")
        self.assertEqual(baseline.problems(self.pr, self.trusted), [])
        clean = self.run_baseline()
        self.assertEqual((clean.returncode, clean.stdout), (0, "GUARD-BASELINE VERIFY OK\n"), clean.stderr)

    def run_baseline(self):
        return subprocess.run(
            [sys.executable, "-B", str(self.trusted / "tools/gradle/verify_guard_baseline.py"),
             "--pr", str(self.pr), "--trusted", str(self.trusted)],
            capture_output=True, text=True, timeout=60,
        )

    def assert_dirty_rejected(self, status):
        self.assertEqual(self.git(self.pr, "status", "--porcelain"), status)
        self.assertEqual(baseline.problems(self.pr, self.trusted), [DIRTY])
        result = self.run_baseline()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "GUARD-BASELINE VERIFY FAIL: " + DIRTY + "\n")

    def test_modified_tracked_voice_file_fails(self):
        path = self.pr / VOICE_FILE
        path.write_bytes(path.read_bytes() + b"\n// uncommitted change\n")
        self.assert_dirty_rejected(" M " + VOICE_FILE + "\n")

    def test_untracked_voice_file_fails(self):
        rel = "android-voice-research/app/src/main/cpp/untracked_input.cpp"
        (self.pr / rel).write_text("// untracked input\n", encoding="utf-8")
        self.assert_dirty_rejected("?? " + rel + "\n")


if __name__ == "__main__":
    unittest.main()
