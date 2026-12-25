"""v18 (水銀 HOLD on v17): the reviewed APK is assembled with the committed init script,
materialized and hash-checked, and unit tests and lint run only after that APK is uploaded.
RTE-10 must require the materialized init path, and the trusted baseline must pin the init script.
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "android-app/tools"))
import offline_trust_checks as otc

WF = ROOT / ".github/workflows/android-voice-confirm.yml"
OLD = "-I ../tools/gradle/shared-guard-assert.init.gradle"
NEW = "-I ../.trusted-init/shared-guard-assert.init.gradle"


class V18InitPinTest(unittest.TestCase):
    def test_workflow_assembles_before_tests_with_materialized_init(self):
        text = WF.read_text(encoding="utf-8")
        self.assertNotIn(OLD, text)
        assemble = text.index(":app:assembleDebug")
        upload = text.index("      - name: Upload diagnostic debug APK for review only")
        tests = text.index(":app:testDebugUnitTest")
        self.assertLess(assemble, upload)
        self.assertLess(upload, tests)
        self.assertIn(NEW, text)
        self.assertEqual(otc.voice_ci_assert_problems(ROOT), [])

    def test_rte10_rejects_the_pr_tree_init_path(self):
        text = WF.read_text(encoding="utf-8")
        reverted = text.replace(NEW, OLD)
        self.assertNotEqual(reverted, text)
        import tempfile, shutil
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="v18_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / ".github/workflows").mkdir(parents=True)
        shutil.copytree(ROOT / "tools", tmp / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        (tmp / otc.VOICE_WORKFLOW).write_text(reverted, encoding="utf-8")
        found = otc.voice_ci_assert_problems(tmp)
        self.assertTrue(any("without -I" in p for p in found), found)

    def test_baseline_pins_the_init_script(self):
        sys.path.insert(0, str(ROOT / "tools/gradle"))
        import verify_guard_baseline as vgb
        self.assertIn("tools/gradle/shared-guard-assert.init.gradle", vgb.REQUIRED)
        manifest = (ROOT / "tools/gradle/guard-baseline.sha256").read_text(encoding="utf-8")
        self.assertIn("tools/gradle/shared-guard-assert.init.gradle", manifest)


if __name__ == "__main__":
    unittest.main()
