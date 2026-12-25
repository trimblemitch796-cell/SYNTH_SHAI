"""SHAI gate 3 review regressions for the voice candidate (B1 to B4).

B1/B2: source checks that MainActivity shows the FINAL check's notice and never exception text (the behaviour itself is
tested on the JVM in Gate3DisplayFixesTest.kt). B3: SHAI's three counterexamples, kept as tests: a guard call that only
appears inside a string, a srcDir registration inside a triple-quoted string, and a later '!android-app/**' exclusion
in pull_request.paths. B4: RTE-10's build label is the tested candidate, not the round 7 tree.
Reads source files only; mutations happen in memory or in a temporary copy.
Fix and tests by Lil Sibling (Grok Bot) for Mitch; original voice work: 水銀.
"""
import importlib.util
import pathlib
import re
import shutil
import tempfile
import unittest

import test_voice_shared_guard as wiring

ROOT = pathlib.Path(__file__).resolve().parent
VOICE_SRC = ROOT / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai"
_spec = importlib.util.spec_from_file_location("offline_trust_checks_gate3", ROOT / "android-app/tools/offline_trust_checks.py")
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)
TEMPLATE = "$" + "{"


def _main_activity():
    return (VOICE_SRC / "MainActivity.kt").read_text(encoding="utf-8")


class FinalHoldNoticeSourceTest(unittest.TestCase):
    def test_final_check_hold_uses_the_speakers_notice(self):
        code = checks._kotlin_code_only(_main_activity())
        held = re.findall(r"GuardedSpeaker\.Outcome\.HELD\s*->\s*([^\n]+)", code)
        self.assertEqual(len(held), 1, held)
        self.assertRegex(held[0], r"^holdSpeech\(\s*speaker\.heldNotice\s*\)")
        self.assertNotIn("gate.display", held[0])


class ExceptionTextSourceTest(unittest.TestCase):
    def test_main_activity_never_shows_exception_messages(self):
        text = _main_activity()
        for needle in ("error.message", "e.message", "localizedMessage", "stackTrace", "printStackTrace"):
            self.assertNotIn(needle, text)

    def test_model_failure_uses_the_fixed_notice(self):
        self.assertIn('{error->loop.error(t,"Local model: ' + TEMPLATE + 'ModelFailureNotice.of(error)}")}', _main_activity())


GRADLE = ROOT / "android-voice-research/app/build.gradle.kts"
WORKFLOW = ROOT / ".github/workflows/android-voice-confirm.yml"


class QuotedEvidenceTest(unittest.TestCase):
    def test_srcdir_registration_inside_a_triple_quoted_string_fails(self):
        real = GRADLE.read_text(encoding="utf-8")
        self.assertEqual(real.count(wiring.SRCDIR_LINE), 1)
        mutated = real.replace(wiring.SRCDIR_LINE, 'val registrationDocumentation = """' + wiring.SRCDIR_LINE + '"""')
        problems = wiring.check_gradle(mutated)
        self.assertTrue(any("srcDir" in p for p in problems), problems)

    def test_srcdir_registration_inside_a_multi_line_raw_string_fails(self):
        real = GRADLE.read_text(encoding="utf-8")
        doc = 'val registrationDocumentation = """\n    ' + wiring.SRCDIR_LINE + '\n"""'
        problems = wiring.check_gradle(real.replace(wiring.SRCDIR_LINE, doc))
        self.assertTrue(any("srcDir" in p for p in problems), problems)

    def test_real_registration_next_to_a_quoted_copy_still_passes(self):
        real = GRADLE.read_text(encoding="utf-8")
        both = real.replace(wiring.SRCDIR_LINE, wiring.SRCDIR_LINE + '\n    val doc = """' + wiring.SRCDIR_LINE + '"""')
        self.assertEqual(wiring.check_gradle(both), [])

    def test_later_negative_parent_glob_in_pull_request_paths_fails(self):
        real = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(real.count("\npermissions:"), 1)
        mutated = real.replace("\npermissions:", "      - '!android-app/**'\n\npermissions:")
        problems = wiring.check_workflow(mutated)
        for path in wiring.SHARED_PATHS:
            self.assertTrue(any(path in p and "negative" in p for p in problems), (path, problems))

    def test_ordered_patterns_follow_githubs_rules(self):
        p = wiring.SHARED_PATHS[0]
        self.assertTrue(wiring.effectively_included(p, [p]))
        self.assertFalse(wiring.effectively_included(p, [p, "!android-app/**"]))
        self.assertFalse(wiring.effectively_included(p, [p, "!**/OutputGuard.kt"]))
        self.assertFalse(wiring.effectively_included(p, [p, "!android-app/app/src/main/java/org/tuuwanasavi/synthshai/*.kt"]))
        self.assertTrue(wiring.effectively_included(p, ["!android-app/**", p]))   # a later positive pattern re-includes
        self.assertTrue(wiring.effectively_included(p, [p, "!android-app/*"]))     # * does not cross '/'
        self.assertIsNone(wiring.effectively_included(p, [p, "!android-app/[a]pp/**"]))

    def test_paths_ignore_glob_that_covers_a_shared_file_fails(self):
        lines = ["on:"]
        for trig in ("push", "pull_request"):
            lines.append("  %s:" % trig)
            lines.append("    paths:")
            lines += ["      - '%s'" % p for p in wiring.SHARED_PATHS]
            if trig == "push":
                lines.append("    paths-ignore:")
                lines.append("      - 'android-app/**'")
        problems = wiring.check_workflow("\n".join(lines) + "\njobs: {}\n")
        self.assertTrue(any("paths-ignore" in p for p in problems), problems)

    def test_guard_call_only_inside_a_string_fails_rte10(self):
        with tempfile.TemporaryDirectory(prefix="gate3_quoted_guard_") as tmp:
            root = pathlib.Path(tmp)
            ignore = shutil.ignore_patterns("build", ".gradle", ".cxx", "__pycache__")
            for d in ("android-app", "android-voice-research", ".github", "tools"):   # tools: round 7 assertion
                shutil.copytree(ROOT / d, root / d, ignore=ignore)
            shutil.copy2(ROOT / "test_voice_shared_guard.py", root / "test_voice_shared_guard.py")
            gate_path = root / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
            gate = gate_path.read_text(encoding="utf-8")
            self.assertEqual(gate.count("OutputGuard.guard(it)"), 2)
            unchecked = gate.replace("OutputGuard.guard(it)", "uncheckedReply(it)") + (
                "\nprivate fun uncheckedReply(raw: String?): OutputGuard.Guarded =\n"
                "    OutputGuard.Guarded(false, null, null, raw?.trim().orEmpty())\n")
            gate_path.write_text(unchecked + 'private const val GUARD_AUDIT_LABEL = "OutputGuard.guard(raw)"\n', encoding="utf-8")
            self.assertFalse(checks.reply_gate_calls_guard(root / "android-voice-research"))
            r = checks.rte10_row(root)
            self.assertEqual(r["result"], "FAIL", r)
            self.assertIn("ReplyGate.kt calls OutputGuard.guard: False", r["actual"])
            for decoy in ('val s = """OutputGuard.guard(raw)"""\n', "val c = '\"' // OutputGuard.guard(raw)\n",
                          'val t = "a \\" OutputGuard.guard(raw)"\n'):
                gate_path.write_text(unchecked + decoy, encoding="utf-8")
                self.assertFalse(checks.reply_gate_calls_guard(root / "android-voice-research"), decoy)

    def test_the_real_reply_gate_still_counts(self):
        self.assertTrue(checks.reply_gate_calls_guard(ROOT / "android-voice-research"))
        self.assertEqual(checks.rte10_row(ROOT)["result"], "PASS")


class Rte10BuildLabelTest(unittest.TestCase):
    """B4: the RTE-10 row was re-checked for this candidate, so it must not carry the round 7 label fc9604e+wt."""

    def test_csv_and_markdown_rows_carry_the_tested_candidate_label(self):
        import csv
        with open(ROOT / "docs/OFFLINE_TRUST_TEST_PACK.csv", encoding="utf-8", newline="") as fh:
            rows = [r for r in csv.reader(fh) if r and r[0] == "RTE-10"]
        self.assertEqual(len(rows), 1)
        label = rows[0][5]
        self.assertNotEqual(label, "fc9604e+wt")
        self.assertRegex(label, r"^[0-9a-f]{7,40}\+wt$")
        self.assertIn(label, rows[0][8])
        md = (ROOT / "docs/OFFLINE_TRUST_TEST_PACK.md").read_text(encoding="utf-8")
        md_rows = [l for l in md.splitlines() if l.startswith("| RTE-10 |")]
        self.assertEqual(len(md_rows), 1)
        self.assertIn("| %s | PASS |" % label, md_rows[0])
        self.assertIn('RTE-10 is the exception', md)
        self.assertIn('"%s"' % label, md)


if __name__ == "__main__":
    unittest.main()
