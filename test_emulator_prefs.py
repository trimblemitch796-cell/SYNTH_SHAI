"""Local unit tests for the emulator smoke script's preferences reader (EMU-04 repair, rounds 3 and 4).

The emulator itself is not available on this computer; these tests run the parsing rules locally, and run the real
device-side shell script against a temporary folder with /bin/sh.
Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
"""
import importlib.util
import os
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / "android-app" / "tools" / "emulator_local_chat_smoke.py"
spec = importlib.util.spec_from_file_location("emulator_local_chat_smoke", SCRIPT)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)
S = smoke.STATUS

GOOD_XML = "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map>\n    <string name=\"chat_history\">AAAAAQAAAAA=</string>\n</map>"
TRICKY_XML = ("<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map>\n"
              "    <string name=\"chat_draft\">Permission denied is a phrase; run-as: not debuggable</string>\n</map>")


def content(xml, rc=0):
    return f"{S}content\n{xml}\n{S}cat-exit={rc}\n"


class PrefsReaderTest(unittest.TestCase):
    def test_missing_at_explicit_fresh_start_is_empty(self):
        self.assertEqual(smoke.parse_prefs(f"{S}missing\n", fresh_start=True), {})

    def test_missing_after_save_fails_visibly(self):
        with self.assertRaises(smoke.PrefsError) as ctx:
            smoke.parse_prefs(f"{S}missing\n", fresh_start=False)
        self.assertEqual(ctx.exception.kind, "missing-after-save")

    def test_malformed_fails_visibly_even_at_fresh_start(self):
        for bad in (content(""), content("<map><string name='x'>"), content("not xml at all"), content("<other/>"),
                    f"{S}content\n{GOOD_XML}\n"):  # last one: output ended before the final status line
            for fresh in (True, False):
                with self.assertRaises(smoke.PrefsError) as ctx:
                    smoke.parse_prefs(bad, fresh_start=fresh)
                self.assertEqual(ctx.exception.kind, "malformed", bad)

    def test_inaccessible_fails_visibly_even_at_fresh_start(self):
        cases = [(f"{S}inaccessible-dir\n", 0), (f"{S}inaccessible-file\n", 0), ("run-as: package not debuggable: org.example\n", 0),
                 ("", 1), (content(GOOD_XML), 255), (content(GOOD_XML, rc=1), 0)]
        for out, code in cases:
            for fresh in (True, False):
                with self.assertRaises(smoke.PrefsError) as ctx:
                    smoke.parse_prefs(out, fresh_start=fresh, exit_code=code)
                self.assertEqual(ctx.exception.kind, "inaccessible", (out, code))

    def test_valid_xml_mentioning_permission_denied_is_content_not_an_error(self):
        # Round 4 (SHAI and Gemini): text inside a valid file must not count as an access failure.
        self.assertEqual(smoke.parse_prefs(content(TRICKY_XML), fresh_start=False),
                         {"chat_draft": "Permission denied is a phrase; run-as: not debuggable"})

    def test_valid_prefs_parse(self):
        self.assertEqual(smoke.parse_prefs(content(GOOD_XML), fresh_start=False), {"chat_history": "AAAAAQAAAAA="})

    def run_script(self, setup):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "shared_prefs"))
            setup(tmp)
            try:
                result = subprocess.run(["sh", "-c", smoke.prefs_script()], cwd=tmp, capture_output=True, text=True, timeout=10)
            finally:
                os.chmod(os.path.join(tmp, "shared_prefs"), 0o700)
            return result.stdout, result.returncode

    def test_real_shell_script_against_a_temporary_folder(self):
        path = "shared_prefs/local_model.xml"
        def write(tmp):
            with open(os.path.join(tmp, path), "w", encoding="utf-8") as f:
                f.write(TRICKY_XML)
        out, code = self.run_script(write)
        self.assertEqual(smoke.parse_prefs(out, fresh_start=False, exit_code=code)["chat_draft"], "Permission denied is a phrase; run-as: not debuggable")
        out, code = self.run_script(lambda tmp: None)
        self.assertEqual(smoke.parse_prefs(out, fresh_start=True, exit_code=code), {})
        if os.geteuid() != 0:  # root ignores folder permissions, so this case only means something for a normal user
            def lock(tmp):
                write(tmp)
                os.chmod(os.path.join(tmp, "shared_prefs"), 0o000)
            out, code = self.run_script(lock)
            with self.assertRaises(smoke.PrefsError) as ctx:
                smoke.parse_prefs(out, fresh_start=True, exit_code=code)
            self.assertEqual(ctx.exception.kind, "inaccessible", "an unreadable folder must not be treated as missing")

    def test_lookup_restoration_is_checked_before_the_model_fixture_overwrites_the_prefs(self):
        # Round 5 (SHAI): the later private_command(f"cat > {PREFS}") replaces the preferences, so restoration must come first.
        source = SCRIPT.read_text(encoding="utf-8")
        overwrite = source.index('private_command(f"cat > {PREFS}"')
        before = source[:overwrite]
        for needle in ('no-model code lookup restored after restart', 'read_prefs().get("chat_origins") == "v2|U;R"',
                       "history() == saved_lookup", "SYSTEM NOTICE", "launch()"):
            self.assertIn(needle, before, needle)
        self.assertLess(before.index("saved_lookup = history()"), before.index("no-model code lookup restored after restart"))

    def test_fresh_start_flag_is_used_only_at_the_one_explicit_check(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(source.count("history(fresh_start=True)"), 1)
        self.assertEqual(source.count("read_prefs(fresh_start=True)"), 0)
        self.assertNotIn('"sh", "-c"', source, "an unquoted sh -c is split by the remote shell")


if __name__ == "__main__":
    unittest.main()
