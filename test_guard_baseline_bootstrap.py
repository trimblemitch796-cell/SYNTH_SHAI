"""Bootstrap tests for the trusted guard-baseline verifier (G2, SHAI finding on PR #190).

These run on main, which has no android-voice-research/ folder. The two voice guard files are kept
only as test fixtures under tools/gradle/guard-baseline-fixtures/, and copied into scratch PR
repositories at their real paths. Standard library only. No Gradle, no network.
"""
import hashlib
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
VERIFIER = ROOT / "tools/gradle/verify_guard_baseline.py"
MANIFEST = ROOT / "tools/gradle/guard-baseline.sha256"
FIXTURES = ROOT / "tools/gradle/guard-baseline-fixtures"

spec = importlib.util.spec_from_file_location("vgb_bootstrap", VERIFIER)
vgb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vgb)

VOICE_REPLY = "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
VOICE_CODEC = "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt"
GUARD = "android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "scratch")


def manifest_entries():
    found = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        digest, path = line.split("  ", 1)
        found[path] = digest
    return found


class GuardBaselineBootstrapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="g2boot-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.trusted = self.tmp / "trusted"
        self.pr = self.tmp / "pr"
        self.trusted.mkdir()
        git(self.trusted, "init", "-q")
        (self.trusted / "tools/gradle").mkdir(parents=True)
        shutil.copy(VERIFIER, self.trusted / "tools/gradle/verify_guard_baseline.py")
        shutil.copy(MANIFEST, self.trusted / "tools/gradle/guard-baseline.sha256")
        for rel in vgb.REQUIRED:
            src = ROOT / rel
            if not src.is_file():
                src = FIXTURES / pathlib.Path(rel).name
            dest = self.trusted / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, dest)
        commit(self.trusted)
        shutil.copytree(self.trusted, self.pr)

    def check(self):
        return vgb.problems(self.pr, self.trusted)

    def test_manifest_hashes_match_main_guard_files(self):
        entries = manifest_entries()
        self.assertEqual(set(entries), set(vgb.REQUIRED))
        for rel, digest in entries.items():
            src = ROOT / rel
            if not src.is_file():
                src = FIXTURES / pathlib.Path(rel).name
            self.assertTrue(src.is_file(), rel)
            self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), digest, rel)


    def test_loaddiagnostics_header_change_fails(self):
        p = self.pr / "android-voice-research/app/src/main/cpp/LoadDiagnostics.h"
        p.write_text(p.read_text(encoding="utf-8") + "\n// changed\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(any("LoadDiagnostics.h" in x for x in self.check()), self.check())

    def test_modelfilepreflight_header_change_fails(self):
        p = self.pr / "android-voice-research/app/src/main/cpp/ModelFilePreflight.h"
        p.write_text(p.read_text(encoding="utf-8") + "\n// changed\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(any("ModelFilePreflight.h" in x for x in self.check()), self.check())

    def test_init_script_is_pinned_in_the_trusted_baseline(self):
        self.assertIn("tools/gradle/shared-guard-assert.init.gradle", vgb.REQUIRED)
        self.assertIn("tools/gradle/shared-guard-assert.init.gradle", manifest_entries())

    def test_changed_init_script_fails_the_baseline(self):
        rel = "tools/gradle/shared-guard-assert.init.gradle"
        p = self.pr / rel
        p.write_text(p.read_text(encoding="utf-8") + chr(10) + "// changed" + chr(10), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(any("shared-guard-assert.init.gradle" in x for x in self.check()), self.check())

    def test_clean_pr_passes(self):
        self.assertEqual(self.check(), [])

    def test_hold_to_allow_fails(self):
        p = self.pr / GUARD
        text = p.read_text(encoding="utf-8")
        self.assertIn("144 HOLD", text)
        p.write_text(text.replace("144 HOLD", "144 ALLOW"), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(any("OutputGuard.kt" in x for x in self.check()))

    def test_tampered_pr_manifest_is_ignored(self):
        p = self.pr / GUARD
        p.write_text(p.read_text(encoding="utf-8").replace("144 HOLD", "144 ALLOW"), encoding="utf-8")
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        man = self.pr / "tools/gradle/guard-baseline.sha256"
        lines = []
        for line in man.read_text(encoding="utf-8").splitlines():
            if line.endswith(GUARD):
                line = digest + "  " + GUARD
            lines.append(line)
        man.write_text("\n".join(lines) + "\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(any("OutputGuard.kt" in x for x in self.check()))

    def test_deleted_pr_manifest_does_not_skip_a_guard_change(self):
        (self.pr / "tools/gradle/guard-baseline.sha256").unlink()
        p = self.pr / GUARD
        p.write_text(p.read_text(encoding="utf-8").replace("144 HOLD", "144 ALLOW"), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(any("OutputGuard.kt" in x for x in self.check()))

    def test_deleted_trusted_manifest_fails_closed(self):
        (self.trusted / "tools/gradle/guard-baseline.sha256").unlink()
        self.assertTrue(self.check())

    def test_symlink_guard_file_is_not_a_plain_blob(self):
        p = self.pr / GUARD
        data = p.read_bytes()
        p.unlink()
        target = self.pr / "guard-target.kt"
        target.write_bytes(data)
        p.symlink_to(target)
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("not a plain file" in x for x in found), found)

    def test_cli_exit_codes(self):
        ok = subprocess.run([sys.executable, "-B", str(VERIFIER), "--pr", str(self.pr), "--trusted", str(self.trusted)],
                            capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("GUARD-BASELINE VERIFY OK", ok.stdout)
        p = self.pr / GUARD
        p.write_text(p.read_text(encoding="utf-8").replace("144 HOLD", "144 ALLOW"), encoding="utf-8")
        commit(self.pr)
        bad = subprocess.run([sys.executable, "-B", str(VERIFIER), "--pr", str(self.pr), "--trusted", str(self.trusted)],
                             capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)


class OfflineTrustExitTest(unittest.TestCase):
    def test_clean_main_exits_zero(self):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "android-app/tools/offline_trust_checks.py")],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_failing_row_exits_nonzero(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="rteexit-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        repo = tmp / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "build", ".gradle", "__pycache__"))
        manifest = repo / "android-app/app/src/main/AndroidManifest.xml"
        text = manifest.read_text(encoding="utf-8")
        manifest.write_text(text.replace("<manifest", '<manifest xmlns:android="http://schemas.android.com/apk/res/android"', 1)
                            if "uses-permission" in text else text.replace("</manifest>", '<uses-permission android:name="android.permission.INTERNET" /></manifest>'),
                            encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", str(repo / "android-app/tools/offline_trust_checks.py")],
                           cwd=repo, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("FAIL", r.stdout)


if __name__ == "__main__":
    unittest.main()
