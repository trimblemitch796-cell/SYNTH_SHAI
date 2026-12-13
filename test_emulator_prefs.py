"""Local unit tests for the emulator smoke script's preferences reader (EMU-04 repair, round 3).

The emulator itself is not available on this computer; these tests run the parsing rules locally.
Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
"""
import importlib.util
import pathlib
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / "android-app" / "tools" / "emulator_local_chat_smoke.py"
spec = importlib.util.spec_from_file_location("emulator_local_chat_smoke", SCRIPT)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

GOOD = "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map>\n    <string name=\"chat_history\">AAAAAQAAAAA=</string>\n</map>"


class PrefsReaderTest(unittest.TestCase):
    def test_missing_at_explicit_fresh_start_is_empty(self):
        self.assertEqual(smoke.parse_prefs(smoke.PREFS_MISSING, fresh_start=True), {})

    def test_missing_after_save_fails_visibly(self):
        with self.assertRaises(smoke.PrefsError) as ctx:
            smoke.parse_prefs(smoke.PREFS_MISSING, fresh_start=False)
        self.assertEqual(ctx.exception.kind, "missing-after-save")

    def test_malformed_fails_visibly_even_at_fresh_start(self):
        for bad in ("", "<map><string name='x'>", "not xml at all", "<other/>"):
            for fresh in (True, False):
                with self.assertRaises(smoke.PrefsError) as ctx:
                    smoke.parse_prefs(bad, fresh_start=fresh)
                self.assertEqual(ctx.exception.kind, "malformed", bad)

    def test_inaccessible_fails_visibly_even_at_fresh_start(self):
        for denied in (smoke.PREFS_DENIED, "run-as: package not debuggable: org.example", "cat: shared_prefs/local_model.xml: Permission denied"):
            for fresh in (True, False):
                with self.assertRaises(smoke.PrefsError) as ctx:
                    smoke.parse_prefs(denied, fresh_start=fresh)
                self.assertEqual(ctx.exception.kind, "inaccessible", denied)

    def test_valid_prefs_parse(self):
        self.assertEqual(smoke.parse_prefs(GOOD, fresh_start=False), {"chat_history": "AAAAAQAAAAA="})

    def test_fresh_start_flag_is_used_only_at_the_one_explicit_check(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(source.count("history(fresh_start=True)"), 1)
        self.assertEqual(source.count("read_prefs(fresh_start=True)"), 0)
        self.assertNotIn('"sh", "-c"', source, "an unquoted sh -c is split by the remote shell")


if __name__ == "__main__":
    unittest.main()
