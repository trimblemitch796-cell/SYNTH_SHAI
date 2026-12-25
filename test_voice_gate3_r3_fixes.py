"""SHAI gate 3 round 2 review of the voice candidate: regressions for her four findings (round 3 fixes).

1. Kotlin and Gradle checkers: nested block comments and string templates hid text from the old scanners, so a
   commented-out or quoted OutputGuard.guard call, or a commented-out srcDir registration, still counted. Fixed with
   one strict Kotlin lexer (android-app/tools/kotlin_lexer.py); Groovy Gradle scripts fail closed.
2. Workflow YAML: an escaped exclusion such as "\u0021android-app/**" is "!android-app/**" to GitHub. Quoted scalars and
   keys are now decoded with YAML's rules; unknown escapes fail closed.
3. Workflow YAML: an event with both paths and paths-ignore is rejected by GitHub, so the checker rejects it too.
4. Voice playback: a hold at the final playback check shows a fixed playback notice (the person already saw the reply),
   stays silent, clears the review and replaces the reply in the panel. The behaviour is tested on the JVM in
   PlaybackHoldNoticeTest.kt; these are source checks.
Reads source files only; mutations happen in memory or in a temporary copy.
Written by 水銀 (Grok Bot) for Mitch, SHAI gate 3 round 3.
"""
import importlib.util
import pathlib
import re
import shutil
import tempfile
import unittest

import test_voice_shared_guard as wiring

ROOT = pathlib.Path(__file__).resolve().parent
VOICE = ROOT / "android-voice-research"
VOICE_SRC = VOICE / "app/src/main/java/org/tuuwanasavi/synthshai"
_spec = importlib.util.spec_from_file_location("offline_trust_checks_gate3_r3", ROOT / "android-app/tools/offline_trust_checks.py")
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)
klex = wiring.klex
T = "$" + "{"                      # a Kotlin string-template opener, kept out of this file's own literals
CALL = "OutputGuard.guard(it)"
PLAYBACK = "144 HOLD: the final playback check held this reply. Nothing was spoken."


def _voice_copy(tmp):
    """A throwaway copy of what RTE-10 reads."""
    root = pathlib.Path(tmp)
    ignore = shutil.ignore_patterns("build", ".gradle", ".cxx", "__pycache__")
    for d in ("android-app", "android-voice-research", ".github", "tools"):   # tools: round 7 build-time assertion
        shutil.copytree(ROOT / d, root / d, ignore=ignore)
    shutil.copy2(ROOT / "test_voice_shared_guard.py", root / "test_voice_shared_guard.py")
    return root


def _gate_text():
    return (VOICE_SRC / "ReplyGate.kt").read_text(encoding="utf-8")


def _unchecked_gate():
    """ReplyGate.kt with both real guard calls replaced: it no longer calls the guard anywhere."""
    gate = _gate_text()
    assert gate.count(CALL) == 2
    return gate.replace(CALL, "uncheckedReply(it)") + (
        "\nprivate fun uncheckedReply(raw: String?): OutputGuard.Guarded =\n"
        "    OutputGuard.Guarded(false, null, null, raw?.trim().orEmpty())\n")


def _calls_guard(gate_text):
    with tempfile.TemporaryDirectory(prefix="r3_gate_") as tmp:
        voice = pathlib.Path(tmp) / "android-voice-research"
        path = voice / "app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
        path.parent.mkdir(parents=True)
        path.write_text(gate_text, encoding="utf-8")
        return checks.reply_gate_calls_guard(voice)


# ---------------------------------------------------------------- finding 1: Kotlin guard-call evidence
NOT_A_CALL = {
    "nested block comment (SHAI)": "/* outer /* nested */ " + CALL + " */\n",
    "nested comment over lines": "/* outer\n /* nested\n */\n" + CALL + "\n*/\n",
    "triple nesting": "/* a /* b /* c */ */ " + CALL + " */\n",
    "string template (SHAI)": 'private val audit = "' + T + '"OutputGuard.guard(raw)"}"\n',
    "template in a raw string": 'private val audit = """' + T + '"OutputGuard.guard(raw)"}"""\n',
    "template with nested braces": 'private val audit = "' + T + 'listOf(1).map { "OutputGuard.guard(raw)" }}"\n',
    "template holding a comment": 'private val audit = "' + T + '/* } */ "OutputGuard.guard(raw)"}"\n',
    "call inside a template expression (not counted: fail closed)": 'private val audit = "' + T + CALL.replace("it", "null") + '}"\n',
    "raw string ending in extra quotes": 'private val doc = """x""""\nprivate val d2 = """' + CALL + '"""\n',
    "escaped quote": 'private val s = "a \\" ' + CALL + '"\n',
}
IS_A_CALL = {
    "plain call": "private val g = { r: String? -> " + CALL.replace("it", "r") + " }\n",
    "call after a nested comment": "/* a /* b */ c */ private val g = { r: String? -> " + CALL.replace("it", "r") + " }\n",
    "call after a string holding comment marks": 'private val s = "/* // */"\nprivate val g = { r: String? -> ' + CALL.replace("it", "r") + " }\n",
    "call after a char literal quote": "private val q = '\"'\nprivate val g = { r: String? -> " + CALL.replace("it", "r") + " }\n",
    "call after a template with braces": 'private val s = "' + T + 'listOf(1).map { it }}"\nprivate val g = { r: String? -> ' + CALL.replace("it", "r") + " }\n",
    "call after a raw string with a template": 'private val s = """' + T + '"}"}"""\nprivate val g = { r: String? -> ' + CALL.replace("it", "r") + " }\n",
}


class KotlinGuardCallEvidenceTest(unittest.TestCase):
    def test_hidden_copies_are_not_guard_calls(self):
        base = _unchecked_gate()
        self.assertFalse(_calls_guard(base))
        for name, decoy in NOT_A_CALL.items():
            self.assertFalse(_calls_guard(base + decoy), name)

    def test_genuine_executable_calls_still_count(self):
        self.assertTrue(checks.reply_gate_calls_guard(VOICE))
        base = _unchecked_gate()
        for name, real in IS_A_CALL.items():
            self.assertTrue(_calls_guard(base + real), name)

    def test_rte10_fails_with_only_a_nested_commented_copy_left(self):
        with tempfile.TemporaryDirectory(prefix="r3_rte10_") as tmp:
            root = _voice_copy(tmp)
            gate = root / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
            gate.write_text(_unchecked_gate() + NOT_A_CALL["nested block comment (SHAI)"], encoding="utf-8")
            r = checks.rte10_row(root)
            self.assertEqual(r["result"], "FAIL", r)
            self.assertIn("ReplyGate.kt calls OutputGuard.guard: False", r["actual"])
            gate.write_text(_unchecked_gate() + NOT_A_CALL["string template (SHAI)"], encoding="utf-8")
            self.assertEqual(checks.rte10_row(root)["result"], "FAIL")

    def test_text_the_lexer_cannot_read_fails_closed(self):
        base = _gate_text()
        for bad in ("/* open /* nested */ never closed\n", 'private val s = "\\q"\n', "private val c = 'ab'\n",
                    'private val s = "' + T + 'unclosed"\n', 'private val s = "no end\n'):
            self.assertFalse(_calls_guard(base + bad), bad)

    def test_lexer_follows_kotlin_rules(self):
        self.assertEqual(klex.code_only("a /* x /* y */ z */ b"), "a   b")
        self.assertEqual(klex.code_only('a "' + T + '"q"}" b'), 'a "" b')
        self.assertEqual(klex.code_only('a """x""""b'), 'a ""b')
        self.assertEqual(klex.code_only("a '\\'' b '\\u0041' c"), "a ' ' b ' ' c")
        self.assertEqual(klex.without_comments("a // c\nb /* x /* y */ */ c"), "a  \nb   c")
        self.assertEqual(klex.plain_string_value('"a\\u0021b"'), "a!b")
        self.assertIsNone(klex.plain_string_value('"' + T + 'x}"'))
        self.assertIsNone(klex.plain_string_value('"$name"'))
        for path in sorted(ROOT.glob("android-*/**/*.kt")) + sorted(ROOT.glob("android-*/**/*.kts")):
            if not ({"build", ".gradle", ".cxx"} & set(path.relative_to(ROOT).parts)):
                klex.segments(path.read_text(encoding="utf-8"))   # every Kotlin file in the repo lexes exactly


# ---------------------------------------------------------------- finding 1: Gradle wiring evidence
class GradleNestedCommentAndTemplateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")
        assert cls.real.count(wiring.SRCDIR_LINE) == 1 and cls.real.count(wiring.PREBUILD_LINE) == 1

    def assertFails(self, mutated, needle):
        problems = wiring.check_gradle(mutated)
        self.assertTrue(any(needle in p for p in problems), problems)

    def test_srcdir_inside_a_nested_comment_fails(self):
        for wrap in ("/* outer /* nested */ %s */", "/* outer\n/* nested */\n%s\n*/", "/* a /* b /* c */ */ %s */"):
            self.assertFails(self.real.replace(wiring.SRCDIR_LINE, wrap % wiring.SRCDIR_LINE), "srcDir")

    def test_srcdir_inside_a_string_template_fails(self):
        doc = 'val registrationDoc = "' + T + '"' + wiring.SRCDIR_LINE.replace('"', '\\"') + '"}"'
        self.assertFails(self.real.replace(wiring.SRCDIR_LINE, doc), "srcDir")
        raw = 'val registrationDoc = """' + T + '"""' + wiring.SRCDIR_LINE + '"""}"""'
        self.assertFails(self.real.replace(wiring.SRCDIR_LINE, raw), "srcDir")

    def test_prebuild_inside_a_nested_comment_fails(self):
        mutated = self.real.replace(wiring.PREBUILD_LINE, "/* off /* nested */ " + wiring.PREBUILD_LINE + " */")
        self.assertFails(mutated, "preBuild")

    def test_templated_names_are_not_literals(self):
        mutated = self.real.replace('tasks.named("preBuild")', 'tasks.named("' + T + '"preBuild"}")')
        self.assertFails(mutated, "preBuild")
        self.assertIs(wiring._literals('"' + T + '"main"}"')[0], wiring.NOT_A_LITERAL)
        self.assertEqual(wiring._literals('"ma\\u0069n"'), ["main"])

    def test_unreadable_gradle_fails_closed(self):
        for bad in ("/* never closed /* */", 'val s = "\\q"', "val c = 'ab'"):
            problems = wiring.check_gradle(self.real + "\n" + bad + "\n")
            self.assertTrue(any("cannot parse" in p for p in problems), (bad, problems))

    def test_real_wiring_next_to_hidden_copies_still_passes(self):
        both = self.real.replace(wiring.SRCDIR_LINE, wiring.SRCDIR_LINE + "\n    /* old /* nested */ " + wiring.SRCDIR_LINE + " */")
        self.assertEqual(wiring.check_gradle(both), [])
        quoted = self.real.replace(wiring.SRCDIR_LINE, wiring.SRCDIR_LINE + "\n    val q = '\"'\n    val t = \"" + T + "q}\"")
        self.assertEqual(wiring.check_gradle(quoted), [])
        self.assertEqual(wiring.check_gradle(self.real), [])

    def test_a_groovy_build_script_fails_rte10(self):
        with tempfile.TemporaryDirectory(prefix="r3_groovy_") as tmp:
            root = _voice_copy(tmp)
            self.assertEqual(checks.rte10_row(root)["result"], "PASS")
            (root / "android-voice-research/app/build.gradle").write_text("// groovy\n", encoding="utf-8")
            r = checks.rte10_row(root)
            self.assertEqual(r["result"], "FAIL", r)
            self.assertIn("Groovy", r["actual"])


# ---------------------------------------------------------------- findings 2 and 3: workflow path filters
def _workflow(push_extra=(), pr_extra=(), push_keys=(), pr_keys=()):
    lines = ["on:"]
    for trig, extra, keys in (("push", push_extra, push_keys), ("pull_request", pr_extra, pr_keys)):
        lines.append("  %s:" % trig)
        lines.append("    paths:")
        lines += ["      - '%s'" % p for p in wiring.SHARED_PATHS]
        lines += ["      - %s" % e for e in extra]
        lines += list(keys)
    return "\n".join(lines) + "\njobs: {}\n"


class EscapedYamlExclusionTest(unittest.TestCase):
    def test_baseline_is_clean(self):
        self.assertEqual(wiring.check_workflow(_workflow()), [])
        self.assertEqual(wiring.check_workflow(wiring.WORKFLOW.read_text(encoding="utf-8")), [])

    def test_escaped_bang_exclusions_fail(self):
        for esc in ('"\\u0021android-app/**"', '"\\x21android-app/**"', '"\\U00000021android-app/**"',
                    '"\\x21' + wiring.SHARED_PATHS[0] + '"', '"\\u0021**/OutputGuard.kt"'):
            problems = wiring.check_workflow(_workflow(pr_extra=(esc,)))
            self.assertTrue(any(p.startswith("pull_request") and ("negative" in p or "excluded" in p) for p in problems),
                            (esc, problems))
            self.assertFalse(any(p.startswith("push") for p in problems), (esc, problems))

    def test_flow_lists_are_decoded(self):
        paths = ", ".join("'%s'" % p for p in wiring.SHARED_PATHS)
        text = ("on:\n  push:\n    paths: [%s]\n  pull_request:\n    paths: [%s, \"\\u0021android-app/**\"]\njobs: {}\n" % (paths, paths))
        problems = wiring.check_workflow(text)
        self.assertTrue(any(p.startswith("pull_request") and "negative" in p for p in problems), problems)
        self.assertEqual(wiring._flow_list('["a\\"b", \'c\'\'d\']'), ['a"b', "c'd"])

    def test_escaped_positive_path_is_the_same_path(self):
        p = wiring.SHARED_PATHS[0]
        escaped = p.replace(".kt", "\\x2ekt")
        text = _workflow().replace("      - '%s'\n" % p, '      - "%s"\n' % escaped)
        self.assertEqual(wiring.check_workflow(text), [])

    def test_escaped_key_is_decoded(self):
        keys = ('    "paths\\x2dignore":', "      - 'android-app/**'")
        problems = wiring.check_workflow(_workflow(push_keys=keys))
        self.assertTrue(any("paths-ignore" in p for p in problems), problems)

    def test_unknown_or_bad_escapes_fail_closed(self):
        for bad in ('"\\qandroid-app/**"', '"\\x2"', '"\\uD800"', '"\\U00110000"', '"a"b"'):
            problems = wiring.check_workflow(_workflow(pr_extra=(bad,)))
            self.assertTrue(any("cannot parse" in p for p in problems), (bad, problems))

    def test_yaml_escape_table(self):
        self.assertEqual(wiring._scalar('"\\N\\_\\L\\P\\e\\0\\/\\ \\t"'), "\x85\xa0\u2028\u2029\x1b\x00/ \t")
        self.assertEqual(wiring._scalar("'it''s'"), "it's")
        with self.assertRaises(wiring.ParseError):
            wiring._scalar("'it's'")
        self.assertEqual(wiring._strip_yaml_comment('- "a \\" # not a comment" # comment'), '- "a \\" # not a comment"')


class PathsAndPathsIgnoreTogetherTest(unittest.TestCase):
    def test_both_filters_on_one_event_fail(self):
        harmless = ("    paths-ignore:", "      - 'docs/**'")
        for kw in ({"push_keys": harmless}, {"pr_keys": harmless}):
            problems = wiring.check_workflow(_workflow(**kw))
            self.assertTrue(any("both paths and paths-ignore" in p for p in problems), (kw, problems))

    def test_any_event_is_checked(self):
        text = _workflow().replace("jobs: {}", "") + "  pull_request_target:\n    paths: ['a']\n    paths-ignore: ['b']\njobs: {}\n"
        text = text.replace("\n\n  pull_request_target", "\n  pull_request_target")
        problems = wiring.check_workflow(text)
        self.assertTrue(any(p.startswith("pull_request_target") and "both paths" in p for p in problems), problems)

    def test_branches_and_branches_ignore_together_fail(self):
        keys = ("    branches: [main]", "    branches-ignore: [dev]")
        problems = wiring.check_workflow(_workflow(push_keys=keys))
        self.assertTrue(any("both branches and branches-ignore" in p for p in problems), problems)

    def test_paths_alone_and_paths_ignore_alone_are_read_as_before(self):
        self.assertEqual(wiring.check_workflow(_workflow(push_keys=("    branches: [main]",))), [])
        only_ignore = "on:\n  push:\n    paths-ignore: ['docs/**']\n  pull_request:\n    paths-ignore: ['docs/**']\njobs: {}\n"
        problems = wiring.check_workflow(only_ignore)
        self.assertFalse(any("both" in p for p in problems), problems)
        self.assertTrue(any("no paths: filter" in p for p in problems), problems)


# ---------------------------------------------------------------- finding 4: playback notice (source checks)
class PlaybackNoticeSourceTest(unittest.TestCase):
    def test_reply_gate_defines_the_fixed_playback_notice(self):
        code = (VOICE_SRC / "ReplyGate.kt").read_text(encoding="utf-8")
        self.assertIn('internal val PLAYBACK_HOLD_NOTICE = GuardedText("%s")' % PLAYBACK, code)
        only = checks._kotlin_code_only(code)
        self.assertRegex(only, r"heldNotice\s*=\s*ReplyGate\.PLAYBACK_HOLD_NOTICE\s*\n\s*return Outcome\.HELD")
        self.assertNotIn("heldNotice = ReplyGate.heldNoticeOf", only)

    def test_every_playback_hold_shows_the_playback_notice(self):
        main = checks._kotlin_code_only((VOICE_SRC / "MainActivity.kt").read_text(encoding="utf-8"))
        body = main[main.index("private fun prepareTts("):main.index("private fun confirmTranscript(")]
        holds = re.findall(r"holdSpeech\(([^)]*)\)", body)
        self.assertEqual(sorted(holds), sorted(["ReplyGate.PLAYBACK_HOLD_NOTICE", "speaker.heldNotice"]), holds)

    def test_hold_stays_silent_clears_the_review_and_replaces_the_panel(self):
        main = checks._kotlin_code_only((VOICE_SRC / "MainActivity.kt").read_text(encoding="utf-8"))
        hold = main[main.index("private fun holdSpeech("):main.index("private fun prepareTts(")]
        self.assertIn("loop.stop(", hold)                 # loop.stop -> ports.stopAll()
        self.assertIn("panel.heldNotice(notice)", hold)   # the reply text is replaced by the notice
        self.assertNotIn("speak(", hold)
        stop_all = main[main.index("override fun stopAll()"):]
        self.assertTrue(stop_all.lstrip().startswith("override fun stopAll(){\n  review.clear()"), stop_all[:60])
        loop = (VOICE_SRC / "VoiceLoop.kt").read_text(encoding="utf-8")
        self.assertRegex(loop, r"fun stop\([^)]*\)\s*\{[^}]*ports\.stopAll\(\)")

    def test_the_shared_guard_and_its_notice_are_not_changed(self):
        guard = (ROOT / "android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt").read_text(encoding="utf-8")
        self.assertIn("The generated text was not shown or saved.", guard)
        self.assertNotIn("final playback check", guard)


if __name__ == "__main__":
    unittest.main()
