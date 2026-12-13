"""Keeps the voice app's copy of OutputGuard identical to the android-app original.

Written by Lil Sibling (Grok Bot) for Mitch. Offline, reads two source files only.
The check is skipped when only one of the two copies exists in this checkout.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
REL = "app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt"
REL_TEST = "app/src/test/java/org/tuuwanasavi/synthshai/OutputGuardTest.kt"


class VoiceOutputGuardParityTest(unittest.TestCase):
    def _compare(self, rel):
        original = ROOT / "android-app" / rel
        copy = ROOT / "android-voice-research" / rel
        if not original.exists() or not copy.exists():
            self.skipTest("both copies are not present in this checkout")
        self.assertEqual(
            original.read_bytes(), copy.read_bytes(),
            "android-voice-research copy of %s differs from android-app; copy the android-app file over it" % rel,
        )

    def test_rules_copy_matches_android_app(self):
        self._compare(REL)

    def test_rule_tests_copy_matches_android_app(self):
        self._compare(REL_TEST)


if __name__ == "__main__":
    unittest.main()
