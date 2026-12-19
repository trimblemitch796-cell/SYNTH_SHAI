"""Gate 3 round 4 hold (Hope): check_gradle accepted a srcDir registration hidden in a backquoted name.

_string_spans listed only string, char and comment segments, so _code_matches let the srcDir patterns match inside
backquotes: replacing the real line by  val <backquote>LINE<backquote> = 1  or  <backquote>LINE<backquote>@ run { }
left check_gradle with no problems, and a wrong srcDir next to a correct one hidden in backquotes was clean too.
Hope's fix adds "ident" to the kinds that are treated as non-code.

Also here: the same decoys for the nested sourceSets form and the other spellings of the registration, the other
Gradle elements (which statements() already skips), RTE-10 end to end, and genuine twins that must still pass.
Reads source files only; mutations happen in memory or in a temporary copy.
Written by 水銀 (Grok Bot) for Mitch, SHAI gate 3 round 5.
"""
import pathlib
import tempfile
import unittest

import test_voice_gate3_r3_fixes as r3
import test_voice_shared_guard as wiring

ROOT = pathlib.Path(__file__).resolve().parent
B = "\x60"
SRC = wiring.SRCDIR_LINE
INNER = 'java.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))'
NESTED = ("    sourceSets {\n        getByName(\"main\") {\n            " + INNER + "\n        }\n    }")


def wrap(form, text):
    return {
        "val": "val " + B + text + B + " = 1",
        "label": B + text + B + "@ run { }",
        "import alias": "import x.y as " + B + text + B,
        "enum entry": "enum class E { " + B + text + B + " }",
    }[form]


FORMS = ("val", "label", "import alias", "enum entry")


class BackquotedSrcDirDecoyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")
        assert cls.real.count(SRC) == 1

    def assertSrcDirProblem(self, mutated):
        problems = wiring.check_gradle(mutated)
        self.assertTrue(any("srcDir" in p for p in problems), problems)

    def test_baseline_is_clean(self):
        self.assertEqual(wiring.check_gradle(self.real), [])

    def test_a_src_dir_line_spelled_as_a_backquoted_name_is_not_a_registration(self):
        for form in FORMS:
            self.assertSrcDirProblem(self.real.replace(SRC, wrap(form, SRC)))

    def test_a_wrong_src_dir_plus_a_correct_one_hidden_in_backquotes_fails(self):
        wrong = 'sourceSets.getByName("main").java.srcDir(layout.buildDirectory.dir("generated/other"))'
        for form in FORMS:
            self.assertSrcDirProblem(self.real.replace(SRC, wrong + "\n    " + wrap(form, SRC)))

    def test_the_nested_and_other_spellings_of_the_registration_are_covered(self):
        nested = self.real.replace("    " + SRC, NESTED)
        self.assertEqual(wiring.check_gradle(nested), [])
        for form in FORMS:
            self.assertSrcDirProblem(nested.replace("            " + INNER, "            " + wrap(form, INNER)))
        for head in ('sourceSets.named("main").java.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))',
                     'sourceSets["main"].kotlin.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))'):
            other = self.real.replace(SRC, head)
            self.assertEqual(wiring.check_gradle(other), [], head)
            for form in FORMS:
                self.assertSrcDirProblem(other.replace(head, wrap(form, head)))

    def test_a_backquoted_name_holding_braces_does_not_hide_a_registration(self):
        self.assertSrcDirProblem(self.real.replace(SRC, "val " + B + "x { " + SRC + " } y" + B + " = 1"))

    def test_genuine_twins_still_pass(self):
        for form in FORMS:
            self.assertEqual(wiring.check_gradle(self.real.replace(SRC, SRC + "\n    " + wrap(form, SRC))), [], form)
        nested = self.real.replace("    " + SRC, NESTED)
        self.assertEqual(wiring.check_gradle(nested + "\n"), [])
        self.assertEqual(wiring.check_gradle(nested.replace(NESTED, NESTED + "\n    val " + B + INNER + B + " = 1")), [])
        # an ordinary backquoted name in the file is harmless
        self.assertEqual(wiring.check_gradle(self.real + "\nval " + B + "some name" + B + " = 1\n"), [])

    def test_other_gradle_elements_spelled_as_backquoted_names_fail(self):
        for line in (wiring.PREBUILD_LINE, wiring.INCLUDE_LINE):
            self.assertEqual(self.real.count(line), 1)
            for form in FORMS:
                self.assertTrue(wiring.check_gradle(self.real.replace(line, wrap(form, line))), (line, form))

    def test_backquoted_spans_are_treated_as_non_code(self):
        code = "a " + B + SRC + B + " b"
        spans = wiring._string_spans(code)
        self.assertEqual(len(spans), 1)
        self.assertEqual(code[spans[0][0]:spans[0][1]], B + SRC + B)
        self.assertEqual(wiring._code_matches(wiring._SRCDIR, code), [])
        self.assertEqual(len(wiring._code_matches(wiring._SRCDIR, "x " + SRC)), 1)

    def test_rte10_fails_for_the_decoys_and_passes_for_the_twins(self):
        with tempfile.TemporaryDirectory(prefix="r5_rte10_") as tmp:
            root = r3._voice_copy(tmp)
            gradle = root / "android-voice-research/app/build.gradle.kts"
            self.assertEqual(r3.checks.rte10_row(root)["result"], "PASS")
            wrong = 'sourceSets.getByName("main").java.srcDir(layout.buildDirectory.dir("generated/other"))'
            for form in ("val", "label"):
                gradle.write_text(self.real.replace(SRC, wrap(form, SRC)), encoding="utf-8")
                result = r3.checks.rte10_row(root)
                self.assertEqual(result["result"], "FAIL", (form, result))
                self.assertTrue("srcDir" in result["actual"] or "vocabulary" in result["actual"], result)   # Pluto r7: or the vocabulary allow-list (L1) refuses it first
                gradle.write_text(self.real.replace(SRC, wrong + "\n    " + wrap(form, SRC)), encoding="utf-8")
                self.assertEqual(r3.checks.rte10_row(root)["result"], "FAIL", form)
                gradle.write_text(self.real.replace(SRC, SRC + "\n    " + wrap(form, SRC)), encoding="utf-8")
                twin = r3.checks.rte10_row(root)   # Pluto r7: the twin is live; only the vocabulary rule (a backquoted name) refuses it
                self.assertTrue(twin["result"] == "PASS" or ("vocabulary" in twin["actual"] and "srcDir:" not in twin["actual"]), (form, twin))


if __name__ == "__main__":
    unittest.main()
