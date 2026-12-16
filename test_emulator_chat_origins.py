"""EMU-06 follow-up (chat origins/draft comparisons): local tests for the smoke script's exact origins/draft checks.

There is no emulator on this computer; these tests run the pure helpers and check that main() calls them at the
restart and Clear chat steps. They are NOT emulator evidence.
Written and tested by Lil Sibling (Grok Bot) for Mitch.
"""
import importlib.util
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
SCRIPT = ROOT / "android-app" / "tools" / "emulator_local_chat_smoke.py"
TRUST_KT = ROOT / "android-app" / "app" / "src" / "main" / "java" / "org" / "tuuwanasavi" / "synthshai" / "ChatTrust.kt"
spec = importlib.util.spec_from_file_location("emulator_local_chat_smoke_origins", SCRIPT)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)
TWO = [(True, "first"), (False, "peach"), (True, "second"), (False, "compass")]


class ExpectedOriginsTest(unittest.TestCase):
    def test_two_model_exchanges(self):
        self.assertEqual(smoke.expected_origins(TWO), "v2|U;M;U;M")

    def test_version_prefix_matches_app(self):
        self.assertIn('VERSION = "v2|"', TRUST_KT.read_text(encoding="utf-8"))

    def test_rejects_odd_or_misordered_turns(self):
        for bad in ([], TWO[:3], [TWO[1], TWO[0]], [(True, "a"), (True, "b")]):
            with self.assertRaises(AssertionError):
                smoke.expected_origins(bad)


class CheckChatPrefsTest(unittest.TestCase):
    def test_exact_values_pass(self):
        smoke.check_chat_prefs({"chat_origins": "v2|U;M;U;M", "chat_draft": "Unsent draft"},
                               origins="v2|U;M;U;M", draft="Unsent draft")

    def test_near_misses_fail(self):
        good = {"chat_origins": "v2|U;M;U;M", "chat_draft": "Unsent draft"}
        variants = [
            {**good, "chat_origins": "v2|U;M;U;M;"}, {**good, "chat_origins": "v2|U;L;U;M"},
            {**good, "chat_origins": "v1|U;M;U;M"}, {**good, "chat_origins": " v2|U;M;U;M"},
            {**good, "chat_draft": "Unsent draft "}, {**good, "chat_draft": "unsent draft"},
            {"chat_draft": "Unsent draft"}, {"chat_origins": "v2|U;M;U;M"},
        ]
        for prefs in variants:
            with self.subTest(prefs=prefs), self.assertRaises(AssertionError):
                smoke.check_chat_prefs(prefs, origins="v2|U;M;U;M", draft="Unsent draft")

    def test_absent_means_absent_not_empty(self):
        smoke.check_chat_prefs({"uri": "content://x"}, origins=None, draft=None)
        for prefs in ({"chat_draft": ""}, {"chat_origins": ""}, {"chat_origins": "v2|"}):
            with self.subTest(prefs=prefs), self.assertRaises(AssertionError):
                smoke.check_chat_prefs(prefs, origins=None, draft=None)

    def test_expected_empty_string_does_not_accept_missing(self):
        with self.assertRaises(AssertionError):
            smoke.check_chat_prefs({"chat_origins": "v2|U;M"}, origins="v2|U;M", draft="")


class MainWiringTest(unittest.TestCase):
    def setUp(self):
        self.src = SCRIPT.read_text(encoding="utf-8")
        self.main = self.src[self.src.index("def main("):]

    def test_checked_before_and_after_restart(self):
        calls = re.findall(re.escape("check_chat_prefs(read_prefs(), origins=expected_origins(completed), draft=DRAFT)"), self.main)
        self.assertEqual(len(calls), 2)
        before, after = (m.start() for m in re.finditer(re.escape("check_chat_prefs(read_prefs(), origins=expected_origins"), self.main))
        stop = self.main.index('adb("shell", "am", "force-stop", APP)', self.main.index("type_draft(DRAFT)"))
        self.assertLess(before, stop)
        self.assertGreater(after, self.main.index('"Saved conversation changed during relaunch"'))

    def test_clear_chat_checks_absence_twice(self):
        tail = self.main[self.main.index('tap(control(root, "Clear chat"))'):]
        self.assertEqual(tail.count("check_chat_prefs(read_prefs(), origins=None, draft=None)"), 2)


if __name__ == "__main__":
    unittest.main()
