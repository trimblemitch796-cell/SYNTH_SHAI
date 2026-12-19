"""Gate 3 round 3 holds (SHAI F1, Jupiter, Hope, Muskegon): regressions for the round 4 fixes.

1. Kotlin lexer: inside a string, a dollar sign followed by a backquoted name is a short template, and the name may hold a
   double quote. The lexer used to end the string at that quote, so text inside the string was read as code (a decoy
   guard call or a decoy Gradle registration passed RTE-10 and the Gradle checker). Ordinary and raw strings are both
   covered, with genuine-call and genuine-registration twins that must still pass.
2. The tags / tags-ignore pair (and branches / branches-ignore) is rejected like paths / paths-ignore.
3. Input that nests too deeply (RecursionError) is a parse failure that fails closed. The lexer is now iterative.
4. Exclusion patterns with leading or trailing whitespace (or a non-breaking space) fail closed.
5. A backquoted name that spells a guard call (a label, an import alias or an enum entry, all of which kotlinc 2.0.21 accepts)
   is not a call: code_only() replaces every backquoted identifier by a placeholder (Pluto).
6. The top-level on: key is found after YAML escapes are decoded, and a bare key YAML 1.1 reads as true fails closed (Pluto N3).
Self-audit of other template and identifier forms: nested backquotes in a template expression, a dollar followed by a
non-identifier, an escaped dollar, a raw-string dollar template, and a label or annotation after a string.
Reads source files only; mutations happen in memory or in a temporary copy.
Written by 水銀 (Grok Bot) for Mitch, SHAI gate 3 round 4.
"""
import pathlib
import tempfile
import unittest
from unittest import mock

import test_voice_gate3_r3_fixes as r3
import test_voice_shared_guard as wiring

ROOT = pathlib.Path(__file__).resolve().parent
klex = wiring.klex
checks = r3.checks
CALL = "OutputGuard.guard(it)"
REAL = "private val g = { r: String? -> OutputGuard.guard(r) }\n"   # a genuine executable call


def K(text):
    """Write dollar signs as § and backquotes as ¤ in this file's own source, so no template opener or backquote has to be
    spelled out here."""
    return text.replace("§", "$").replace("¤", "\x60")


def deep(n, inner):
    """A string with n nested template expressions (each holding a string), with inner at the deepest level."""
    return K('"' + '§{"' * n + inner + '"}' * n + '"')


# ---------------------------------------------------------------- finding 1: backquoted-name templates, guard-call evidence
NOT_A_CALL = {
    "SHAI F1, ordinary string": K('val ¤q"¤ = 123\nprivate val a = "§¤q"¤ CALL CALL §¤q"¤"\n'),
    "SHAI F1, raw string": K('val ¤q"¤ = 123\nprivate val a = """§¤q"¤ CALL CALL §¤q"¤"""\n'),
    "Hope: escaped quote inside the name": K('private val a = "§¤a\\"b¤ CALL"\n'),
    "name with spaces and braces": K('private val a = "§¤a b{c}¤ CALL"\n'),
    "two templates in a row": K('private val a = "§¤x¤§¤y"¤ CALL"\n'),
    "template inside a template expression": K('private val a = "§{"§¤q"¤ CALL"}"\n'),
    "backquoted name inside a template expression": K('private val a = "§{¤q"¤} CALL §{¤q"¤}"\n'),
    "raw string, dollar from a template expression is not a name template": K('private val a = """§{\'§\'}¤q" CALL"""\n'),
    "raw string with extra closing quotes": K('private val a = """§¤q"¤ CALL""""\n'),
}
NOT_A_CALL = {k: v.replace("CALL", CALL) for k, v in NOT_A_CALL.items()}
IS_A_CALL = {
    "after the SHAI string": K('private val a = "§¤q"¤ x §¤q"¤"\n') + REAL,
    "after the SHAI raw string": K('private val a = """§¤q"¤ x §¤q"¤"""\n') + REAL,
    "after Hope's string": K('private val a = "§¤a\\"b¤"\n') + REAL,
    "an escaped dollar is not a template": K('private val a = "\\§¤a"\n') + REAL,
    "lonely dollars": K('private val a = "§ x §1 §§ §"\n') + REAL,
    "raw string with a dollar template expression": K('private val a = """§{\'§\'}"""\n') + REAL,
    "label and annotation after a string": K('private val a = "x§name@"\n@Suppress("U") private val b = "y"@Suppress("Z")\n') + REAL,
    "backquoted name in code": K('private val ¤q"¤ = "x"\n') + REAL,
    "backquoted name template then real code": K('private val a = "§¤q"¤"; private val ¤z¤ = 1\n') + REAL,
}


class BackquotedTemplateGuardCallTest(unittest.TestCase):
    def test_text_inside_a_backquote_template_string_is_not_a_guard_call(self):
        base = r3._unchecked_gate()
        self.assertFalse(r3._calls_guard(base))
        for name, decoy in NOT_A_CALL.items():
            self.assertFalse(r3._calls_guard(base + decoy), name)

    def test_genuine_calls_next_to_the_same_forms_still_count(self):
        base = r3._unchecked_gate()
        for name, real in IS_A_CALL.items():
            self.assertTrue(r3._calls_guard(base + real), name)
        self.assertTrue(checks.reply_gate_calls_guard(r3.VOICE))

    def test_rte10_fails_with_only_a_backquote_template_decoy_left(self):
        with tempfile.TemporaryDirectory(prefix="r4_rte10_") as tmp:
            root = r3._voice_copy(tmp)
            gate = root / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
            for name in ("SHAI F1, ordinary string", "SHAI F1, raw string", "Hope: escaped quote inside the name"):
                gate.write_text(r3._unchecked_gate() + NOT_A_CALL[name], encoding="utf-8")
                result = checks.rte10_row(root)
                self.assertEqual(result["result"], "FAIL", name)
                self.assertIn("ReplyGate.kt calls OutputGuard.guard: False", result["actual"], name)

    def test_rte10_passes_with_the_real_calls_next_to_the_same_forms(self):
        with tempfile.TemporaryDirectory(prefix="r4_rte10_twin_") as tmp:
            root = r3._voice_copy(tmp)
            gate = root / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
            real = r3._gate_text()
            for name in ("SHAI F1, ordinary string", "SHAI F1, raw string", "Hope: escaped quote inside the name"):
                gate.write_text(real + NOT_A_CALL[name], encoding="utf-8")
                self.assertEqual(checks.rte10_row(root)["result"], "PASS", name)
            gate.write_text(real, encoding="utf-8")
            self.assertEqual(checks.rte10_row(root)["result"], "PASS")


class LexerBackquoteTest(unittest.TestCase):
    def test_a_backquote_template_is_one_token_inside_a_string(self):
        text = K('val ¤q"¤ = 1; return "§¤q"¤ x §¤q"¤"')
        kinds = [k for k, a, b in klex.segments(text)]
        self.assertEqual(kinds, ["code", "ident", "code", "string"])
        a, b = [(a, b) for k, a, b in klex.segments(text) if k == "string"][0]
        self.assertEqual(text[a:b], K('"§¤q"¤ x §¤q"¤"'))
        self.assertEqual(klex.code_only(K('a "§¤q"¤ x" b')), 'a "" b')
        self.assertEqual(klex.code_only(K('a """§¤q"¤ x""" b')), 'a "" b')
        self.assertEqual(klex.code_only(K('a "§¤a\\"b¤" b')), 'a "" b')

    def test_backquoted_names_in_code_and_in_template_expressions(self):
        self.assertEqual(klex.code_only(K('val ¤a b¤ = "§{¤x"y¤}" + ¤z¤')), K('val ¤_¤ = "" + ¤_¤'))

    def test_a_template_name_that_cannot_be_read_exactly_fails_closed(self):
        for bad in ('"§¤q"', '"§¤¤"', K('"§¤a\nb¤"'), K('"§¤a\rb¤"'), K('"""§¤a"""'), K('x = "§¤"\n¤"')):
            with self.assertRaises(klex.LexError, msg=repr(bad)):
                klex.segments(K(bad))
        with self.assertRaises(klex.LexError):
            klex.segments(K("val ¤¤ = 1"))               # empty backquoted name in code
        with self.assertRaises(klex.LexError):
            klex.segments(K('val a = ¤never closed\n'))   # backquoted name with a line break

    def test_dollar_forms_that_are_not_templates(self):
        self.assertEqual(klex.code_only(K('a "§" b "§§" c "§1" d "§ x" e "\\§¤" f')), 'a "" b "" c "" d "" e "" f')
        self.assertEqual(klex.code_only(K('a "\\§¤q" b')), 'a "" b')            # an escaped dollar ends the template form
        self.assertEqual(klex.code_only(K('a """§""" b """§§""" c')), 'a "" b "" c')
        self.assertEqual(klex.code_only(K('a """§{\'§\'}""" b')), 'a "" b')

    def test_a_multi_dollar_string_is_refused(self):
        for bad in ('§"x"', '§§"""x"""', 'val s = §"a"', '"§{§"x"}"'):
            with self.assertRaises(klex.LexError, msg=bad):
                klex.segments(K(bad))
        self.assertEqual(klex.code_only(K('"§" "x"')), '"" ""')

    def test_label_and_annotation_after_a_string(self):
        self.assertEqual(klex.code_only(K('a "x§name@"@Foo b')), 'a ""@Foo b')
        self.assertEqual(klex.code_only('a "x" @Suppress("Z") b'), 'a "" @Suppress("") b')

    def test_plain_string_value_treats_a_backquote_template_as_a_template(self):
        for literal in ('"§¤a¤"', '"x§¤a¤y"', '"a§¤b\\"c¤"', '"""§¤a¤"""', '"§¤q"¤"'):
            self.assertIsNone(klex.plain_string_value(K(literal)), literal)
        self.assertEqual(klex.plain_string_value(K('"\\§¤a¤"')), K("§¤a¤"))   # escaped: a known value
        self.assertEqual(klex.plain_string_value('"a\\u0021b"'), "a!b")
        self.assertIsNone(klex.plain_string_value('"$name"'))
        self.assertIs(wiring._literals(K('"§¤q"¤"'))[0], wiring.NOT_A_LITERAL)


# ---------------------------------------------------------------- finding 1: Gradle registration evidence
def _decoy(line, raw=False, name=None):
    """The Gradle line written inside a string that holds a backquote template whose name has double quotes. In a raw string
    the name holds a full triple quote, which the old lexer took for the end of the string (so the line became code)."""
    name = name or ('q"""' if raw else 'q"')
    body = line if raw else line.replace('"', '\\"')
    q = '"""' if raw else '"'
    return K('val ¤%s¤ = ""\nval registrationDoc = %s§¤%s¤ %s §¤%s¤%s' % (name, q, name, body, name, q))


class BackquoteTemplateGradleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")
        for line in (wiring.SRCDIR_LINE, wiring.PREBUILD_LINE, wiring.INCLUDE_LINE):
            assert cls.real.count(line) == 1, line

    def assertFails(self, mutated, needle):
        problems = wiring.check_gradle(mutated)
        self.assertTrue(any(needle in p for p in problems), problems)

    def test_a_registration_inside_a_backquote_template_string_is_not_a_registration(self):
        for raw in (False, True):
            self.assertFails(self.real.replace(wiring.SRCDIR_LINE, _decoy(wiring.SRCDIR_LINE, raw)), "srcDir")
            self.assertFails(self.real.replace(wiring.PREBUILD_LINE, _decoy(wiring.PREBUILD_LINE, raw)), "preBuild")
            self.assertFails(self.real.replace(wiring.INCLUDE_LINE, _decoy(wiring.INCLUDE_LINE, raw)), "include")

    def test_hope_form_fails_closed_or_is_a_template(self):
        decoy = K('val registrationDoc = "§¤a\\"b¤ %s"' % wiring.SRCDIR_LINE.replace('"', '\\"'))
        self.assertFails(self.real.replace(wiring.SRCDIR_LINE, decoy), "srcDir")

    def test_the_real_registration_next_to_the_same_decoys_still_passes(self):
        for raw in (False, True):
            for line in (wiring.SRCDIR_LINE, wiring.PREBUILD_LINE, wiring.INCLUDE_LINE):
                both = self.real.replace(line, line + "\n" + _decoy(line, raw))
                if line == wiring.INCLUDE_LINE:   # round 7: from { } may hold only include and into, so any extra is refused
                    self.assertEqual(wiring.check_gradle(both),
                                     ["Sync: from(...) { } must hold only  include(...)  and  into(...) , once each"], raw)
                    continue
                self.assertEqual(wiring.check_gradle(both), [], (raw, line))
        self.assertEqual(wiring.check_gradle(self.real), [])

    def test_unreadable_backquote_template_in_gradle_fails_closed(self):
        problems = wiring.check_gradle(self.real + K('\nval s = "§¤unclosed"\n'))
        self.assertTrue(any("cannot parse" in p for p in problems), problems)

    def test_rte10_fails_for_a_decoy_registration_in_the_real_tree_copy(self):
        with tempfile.TemporaryDirectory(prefix="r4_rte10_gradle_") as tmp:
            root = r3._voice_copy(tmp)
            gradle = root / "android-voice-research/app/build.gradle.kts"
            self.assertEqual(checks.rte10_row(root)["result"], "PASS")
            gradle.write_text(self.real.replace(wiring.SRCDIR_LINE, _decoy(wiring.SRCDIR_LINE, True)), encoding="utf-8")
            result = checks.rte10_row(root)
            self.assertEqual(result["result"], "FAIL", result)
            self.assertTrue("srcDir" in result["actual"] or "vocabulary" in result["actual"], result)   # Pluto r7: or the vocabulary allow-list (L1) refuses it first


# ---------------------------------------------------------------- finding 3: deep nesting fails closed
class DeepNestingTest(unittest.TestCase):
    def test_the_lexer_reads_very_deep_templates_without_recursion(self):
        for n in (400, 5000):
            text = deep(n, "x")
            self.assertEqual(klex.string_end(text, 0), len(text), n)
            self.assertEqual(klex.code_only("a " + text + " b"), 'a "" b', n)

    def test_unterminated_deep_nesting_is_a_lex_error_not_a_recursion_error(self):
        text = K('"' + '§{"' * 5000 + 'x')
        with self.assertRaises(klex.LexError):
            klex.segments(text)

    def test_deep_decoy_is_not_a_call_and_a_real_call_after_it_still_counts(self):
        base = r3._unchecked_gate()
        self.assertFalse(r3._calls_guard(base + "private val d = " + deep(400, CALL) + "\n"))
        self.assertFalse(r3._calls_guard(base + "private val d = " + deep(3000, CALL) + "\n"))
        self.assertTrue(r3._calls_guard(base + "private val d = " + deep(3000, "x") + "\n" + REAL))

    def test_rte10_with_deep_nesting(self):
        with tempfile.TemporaryDirectory(prefix="r4_rte10_deep_") as tmp:
            root = r3._voice_copy(tmp)
            gate = root / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
            gate.write_text(r3._unchecked_gate() + "private val d = " + deep(3000, CALL) + "\n", encoding="utf-8")
            self.assertEqual(checks.rte10_row(root)["result"], "FAIL")
            gate.write_text(r3._gate_text() + "private val d = " + deep(3000, "x") + "\n", encoding="utf-8")
            self.assertEqual(checks.rte10_row(root)["result"], "PASS")

    def test_a_recursion_error_inside_the_lexer_is_reported_as_a_lex_error(self):
        with mock.patch.object(klex, "_segments", side_effect=RecursionError):
            with self.assertRaises(klex.LexError):
                klex.segments("val a = 1")
            with self.assertRaises(klex.LexError):
                klex.code_only("val a = 1")

    def test_callers_fail_closed_on_a_recursion_error(self):
        real = wiring.GRADLE.read_text(encoding="utf-8")
        with mock.patch.object(wiring, "statements", side_effect=RecursionError):
            problems = wiring.check_gradle(real)
        self.assertTrue(any("cannot parse" in p for p in problems), problems)
        with mock.patch.object(wiring, "parse_on_section", side_effect=RecursionError):
            problems = wiring.check_workflow(wiring.WORKFLOW.read_text(encoding="utf-8"))
        self.assertTrue(any("cannot parse" in p for p in problems), problems)
        with mock.patch.object(checks, "_kotlin_code_only", side_effect=RecursionError):
            self.assertFalse(checks.reply_gate_calls_guard(r3.VOICE))
            self.assertEqual(checks.rte10_row(ROOT)["result"], "FAIL")

    def test_a_deeply_indented_workflow_is_a_problem_not_a_crash(self):
        lines = ["on:", " push:"] + [" " * (i + 2) + "k%d:" % i for i in range(3000)]
        problems = wiring.check_workflow("\n".join(lines) + "\n")
        self.assertTrue(any("cannot parse" in p for p in problems), problems[:1])


# ---------------------------------------------------------------- finding 2: every filter pair
class FilterPairTest(unittest.TestCase):
    def test_the_pairs_checked_are_exactly_these(self):
        self.assertEqual(tuple(wiring.FILTER_PAIRS), ("paths", "branches", "tags"))

    def test_an_event_with_both_forms_is_rejected_for_every_pair(self):
        for key in ("branches", "tags"):
            for order in ("filter first", "ignore first"):
                pair = ("    %s: [one]" % key, "    %s-ignore: [two]" % key)
                keys = pair if order == "filter first" else pair[::-1]
                for kw in ({"push_keys": keys}, {"pr_keys": keys}):
                    problems = wiring.check_workflow(_wf(**kw))
                    self.assertTrue(any("both %s and %s-ignore" % (key, key) in p for p in problems), (key, order, kw, problems))

    def test_tags_pair_is_rejected_in_block_and_flow_form_and_with_an_escaped_key(self):
        for keys in (("    tags:", "      - v1", "    tags-ignore:", "      - v2"),
                     ("    tags: ['v*']", "    tags-ignore: ['v1']"),
                     ('    "tags": [v1]', '    "tags\\x2dignore": [v2]')):
            problems = wiring.check_workflow(_wf(push_keys=keys))
            self.assertTrue(any("both tags and tags-ignore" in p for p in problems), (keys, problems))

    def test_each_form_alone_is_fine(self):
        for keys in (("    tags: [v1]",), ("    tags-ignore: [v2]",), ("    branches: [main]",), ("    branches-ignore: [dev]",),
                     ("    tags: [v1]", "    branches-ignore: [dev]")):
            self.assertEqual(wiring.check_workflow(_wf(push_keys=keys)), [], keys)


def _wf(push_keys=(), pr_keys=()):
    return r3._workflow(push_keys=push_keys, pr_keys=pr_keys)


# ---------------------------------------------------------------- finding 5: whitespace around exclusion patterns
class WhitespacePatternTest(unittest.TestCase):
    def test_a_quoted_pattern_with_leading_or_trailing_whitespace_fails_closed(self):
        for pat in ('" !android-app/**"', '"!android-app/** "', '"\\_!android-app/**"', '"!android-app/**\\_"',
                    "'\u00a0!android-app/**'", '"\\t!android-app/**"', '" android-app/**"'):
            for kw in ("push_extra", "pr_extra"):
                problems = wiring.check_workflow(r3._workflow(**{kw: (pat,)}))
                trig = "push" if kw == "push_extra" else "pull_request"
                self.assertTrue(any(p.startswith(trig) and "whitespace" in p for p in problems), (pat, kw, problems))

    def test_a_paths_ignore_pattern_with_whitespace_fails_closed(self):
        keys = ("    paths-ignore:", "      - 'docs/** '")
        problems = wiring.check_workflow(r3._workflow(push_keys=keys))
        self.assertTrue(any("whitespace" in p for p in problems), problems)

    def test_plain_patterns_and_the_real_workflow_are_unchanged(self):
        self.assertEqual(wiring.check_workflow(r3._workflow(pr_extra=("'docs/**'",))), [])
        self.assertEqual(wiring.check_workflow(r3._workflow(pr_extra=("docs/**   ",))), [])   # a plain scalar is trimmed by YAML
        self.assertEqual(wiring.check_workflow(wiring.WORKFLOW.read_text(encoding="utf-8")), [])

# ---------------------------------------------------------------- Pluto: backquoted names that spell the call
# kotlinc 2.0.21 accepts each of these (Pluto compiled them); none of them is a call.
SPELLS_THE_CALL = {
    "label and break label (Pluto's end-to-end decoy)": K("private fun decoy() { ¤CALL¤@ for (i in 1..2) { break@¤CALL¤ } }\n"),
    "import alias": K("import kotlin.math.abs as ¤CALL¤\n"),
    "enum entry": K("enum class E { ¤CALL¤ }\n"),
    "label only": K("private fun decoy2() { ¤CALL¤@ while (false) { } }\n"),
    "plain name in code": K("val ¤CALL¤ = 1\n"),
}
SPELLS_THE_CALL = {k: v.replace("CALL", CALL) for k, v in SPELLS_THE_CALL.items()}
# Genuine-call twins: the same forms with an innocent name, next to a real executable call.
TWINS = {
    "label with an ordinary name": K("private fun t1() { ¤outer¤@ for (i in 1..2) { break@¤outer¤ } }\n") + REAL,
    "import alias with an ordinary name": K("import kotlin.math.abs as ¤absolute¤\n") + REAL,
    "enum entry with an ordinary name": K("enum class E2 { ¤first one¤ }\n") + REAL,
    "real call after a decoy label": SPELLS_THE_CALL["label and break label (Pluto's end-to-end decoy)"] + REAL,
}


class BackquotedNameSpellingTheCallTest(unittest.TestCase):
    def test_code_only_replaces_every_backquoted_name_by_a_placeholder(self):
        self.assertEqual(klex.code_only(K("a ¤OutputGuard.guard(it)¤ b ¤x y¤ c")), K("a ¤_¤ b ¤_¤ c"))
        self.assertEqual(klex.code_only(K("OutputGuard.¤guard¤(x)")), K("OutputGuard.¤_¤(x)"))   # fail closed, see below

    def test_a_backquoted_name_that_spells_the_call_is_not_a_call(self):
        base = r3._unchecked_gate()
        for name, decoy in SPELLS_THE_CALL.items():
            self.assertFalse(r3._calls_guard(base + decoy), name)

    def test_genuine_calls_next_to_those_forms_still_count(self):
        base = r3._unchecked_gate()
        for name, twin in TWINS.items():
            self.assertTrue(r3._calls_guard(base + twin), name)

    def test_a_call_whose_method_name_is_backquoted_fails_closed(self):
        base = r3._unchecked_gate()
        self.assertFalse(r3._calls_guard(base + K("private val h = { r: String? -> OutputGuard.¤guard¤(r) }\n")))

    def test_rte10_fails_on_pluto_s_decoy_and_passes_for_the_twins(self):
        with tempfile.TemporaryDirectory(prefix="r4_rte10_pluto_") as tmp:
            root = r3._voice_copy(tmp)
            gate = root / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
            for name, decoy in SPELLS_THE_CALL.items():
                gate.write_text(r3._unchecked_gate() + decoy, encoding="utf-8")
                result = checks.rte10_row(root)
                self.assertEqual(result["result"], "FAIL", name)
                self.assertIn("ReplyGate.kt calls OutputGuard.guard: False", result["actual"], name)
            for name, decoy in SPELLS_THE_CALL.items():
                gate.write_text(r3._gate_text() + decoy, encoding="utf-8")
                self.assertEqual(checks.rte10_row(root)["result"], "PASS", name)

    def test_the_real_reply_gate_still_counts(self):
        self.assertTrue(checks.reply_gate_calls_guard(r3.VOICE))


# ---------------------------------------------------------------- Pluto N3: the top-level on: key
def _on_text(first_key, second_key=None, second_body="    paths: ['x']"):
    """The real-shaped workflow text (all shared paths listed) with its on: key spelled first_key, and optionally a second
    top-level key with a narrowed paths filter."""
    text = r3._workflow()
    assert text.startswith("on:\n")
    text = first_key + text[3:]
    if second_key is not None:
        text = text.replace("jobs: {}\n", second_key + "\n  push:\n" + second_body + "\njobs: {}\n")
    return "name: x\n" + text


class TopLevelOnKeyTest(unittest.TestCase):
    def test_on_written_in_any_quoting_or_with_escapes_is_found(self):
        for key in ("on:", '"on":', "'on':", '"o\\x6e":', '"\\u006fn":', '"\\x6f\\x6e":', "on :"):
            on = wiring.parse_on_section(_on_text(key))
            self.assertEqual(sorted(on), ["pull_request", "push"], key)
            self.assertEqual(wiring.check_workflow(_on_text(key)), [], key)

    def test_a_second_escaped_on_key_is_refused(self):
        for second in ('"o\\x6e":', "'on':", '"on":', "on:", '"\\u006fn":'):
            problems = wiring.check_workflow(_on_text("on:", second))
            self.assertTrue(any("exactly one top-level on" in p for p in problems), (second, problems))

    def test_a_bare_key_that_yaml_1_1_reads_as_true_is_refused(self):
        for bare in ("On:", "ON:", "yes:", "Yes:", "true:", "True:", "y:"):
            for first in ("on:", '"on":'):
                problems = wiring.check_workflow(_on_text(first, bare))
                self.assertTrue(any("YAML 1.1" in p for p in problems), (first, bare, problems))
            problems = wiring.check_workflow(_on_text(bare))   # on its own, not an on: key at all
            self.assertTrue(problems, bare)

    def test_quoted_look_alikes_are_plain_strings_and_do_not_count(self):
        for other in ('"true":', "'yes':", '"On":'):
            self.assertEqual(wiring.check_workflow(_on_text("on:", other)), [], other)

    def test_the_real_workflow_is_unchanged(self):
        self.assertEqual(wiring.check_workflow(wiring.WORKFLOW.read_text(encoding="utf-8")), [])
        on = wiring.parse_on_section(wiring.WORKFLOW.read_text(encoding="utf-8"))
        self.assertIn("push", on)


if __name__ == "__main__":
    unittest.main()
