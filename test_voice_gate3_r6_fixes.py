"""Gate 3 round 5 review (Pluto), FAULT 1: check_gradle accepted the real srcDir line or the real preBuild line where it
never runs  (if (false) LINE,  fun decoy() = LINE,  false && LINE,  the line after return@android). Next to a fork srcDir
that passes RTE-10 while the voice app compiles from the fork.

Round 6: a registration counts only when it is a fresh statement of the block that always runs (an allow-list, see
_live_start in test_voice_shared_guard.py). Pluto's tested decoys are kept; the variants Mitch asked to probe are added
(when/else, try/catch, lambdas, class and object bodies, throw, if (true), annotations, android vs androidComponents,
other receivers). Everything we cannot prove runs is refused, and the genuine forms still pass.
Also here: N2 (the span scan is no longer quadratic), and a newline inside a backquoted name (Muskegon).
Reads source files only; mutations happen in memory or in a temporary copy.
Decoy list and live twins: Pluto (Grok Bot), gate 3 round 5. Written by 水銀 (Grok Bot) for Mitch.
"""
import re
import tempfile
import time
import unittest

import test_voice_gate3_r3_fixes as r3
import test_voice_shared_guard as wiring

B = "\x60"
SRC = wiring.SRCDIR_LINE
PRE = wiring.PREBUILD_LINE
INNER = 'java.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))'
NEST = 'sourceSets {\n        getByName("main") {\n            %s\n        }\n    }'
FORK = 'sourceSets.getByName("main").java.srcDir(file("../../guard-fork"))'

# Statement forms that hold LINE where it never runs, or where this checker cannot prove that it runs.
DEAD = (
    "if (false) %s", "if (false)\n        %s", "if (true) %s", "if (true)\n        %s", "while (false) %s",
    "for (i in 1..0) %s", "if (true) Unit else %s", "if (false) Unit else\n        %s", "do %s while (false)",
    "fun decoy() = %s", "fun decoy() =\n        %s", "val decoy get() = %s", "val d = false && %s == null",
    "val d = true || %s == null", "val d = Unit ?: %s", "val d = if (false) %s else Unit", "fun decoy(x: Any = %s) {}",
    "class Decoy(val x: Any = %s)", "val d = (%s)", "foo(%s)",
    "return@android\n    %s", 'throw IllegalStateException("x")\n    %s',
    'if (project.hasProperty("skip")) { return@android }\n    %s',
    # lambdas: never invoked, or invoked (run/also/let/apply/with do run, but only depth 0 statements are accepted)
    "val x = { %s }", "val x by lazy { %s }", "run { %s }", "also { %s }", "let { %s }", "apply { %s }", "with(this) { %s }",
    # when/else and try/catch branches
    "when { else -> %s }", "when (true) { true -> %s }", "if (true) {} else %s", "try { %s } catch (e: Exception) {}",
    "try {} catch (e: Exception) { %s }", "try {} finally { %s }",
    # class and object bodies
    "class Decoy { val x = %s }", "object Decoy { init { %s } }", "val o = object { val x = %s }",
    "object : Runnable { override fun run() { %s } }",
    # annotations (the checker does not read what an annotation does to the next statement)
    '@Suppress("x")\n    %s', '@Suppress("x") %s',
    # another receiver, or only the end of another name
    'project(":other").%s', "other.%s", "my%s", 'with(project(":other")) { %s }',
    # round 7: Jupiter F1-F3 and SHAI F1 (gate 3 round 6 reviews), and the infix forms found while reviewing Pluto's fix
    "if (false) Unit to\n    %s", "if (false) Unit to\n    // note\n    %s", "fun neverCalled() = Unit to\n    %s",
    'if (false) @[Suppress("x")]\n    %s', 'if (false) @Suppress ("x")\n    %s', 'if (false) @Suppress\n    ("x")\n    %s',
    'if (false) @[Suppress("UNUSED_EXPRESSION")]\n    %s', "if (false) @" + B + "Suppress" + B + "\n    %s",
    "if (false) x!! to\n    %s", "if (false) x++ to\n    %s", "if (false) Foo::class to\n    %s", "if (false) a.value to\n    %s",
    "if (false) x as List<Int> to\n    %s", "if (false) x as Int? to\n    %s",
)
PRE_DEAD = (
    "if (false) %s", "if (false)\n%s", "if (true) %s", "while (false) %s", "fun decoy() = %s", "val d = false && %s == null",
    "val d = Unit ?: %s", "val d = { %s }", "val x by lazy { %s }", "run { %s }", "class Decoy { val x = %s }",
    "try { %s } catch (e: Exception) {}", "when { else -> %s }", 'throw IllegalStateException("x")\n%s',
    "return\n%s", '@Suppress("x")\n%s', 'project(":other").%s', "other.%s", "my%s",
    # round 7: Jupiter F1-F3, SHAI F1 (her exact form is the preBuild line), and the extra infix forms
    "if (false) Unit to\n%s", "if (false) Unit to\n// note\n%s", "fun neverCalled() = Unit to\n%s",
    'if (false) @[Suppress("x")]\n%s', 'if (false) @Suppress ("x")\n%s', 'if (false) @Suppress\n("x")\n%s',
    'if (false) @[Suppress("UNUSED_EXPRESSION")]\n%s', "if (false) @" + B + "Suppress" + B + "\n%s",
    "if (false) x!! to\n%s", "if (false) x++ to\n%s", "if (false) Foo::class to\n%s", "if (false) a.value to\n%s",
)
JUMP = re.compile(r"return|throw|break|continue")


def _not_neutraliser(problems):
    """Problems other than the "is anything else touching the wiring" rules (Pluto round 6 FAULT 2, round 7): a dead
    second copy of a line, or project(":other"), is now refused by those rules on purpose, which this test does not test."""
    return [p for p in problems if "exactly" not in p and "forbids" not in p and "uses tasks other than" not in p]
LIVE_PREFIXES = ("", "compileSdk = 35; ", "reg@ ", 'println("x")\n    ', 'val note = "a"\n    ', "val n = 1\n\n    ",
                 "if (false) { }\n    ", "fun decoy() { }\n    ", "// comment\n    ")


class UnreachableRegistrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")
        assert cls.real.count(SRC) == 1 and cls.real.count(PRE) == 1

    def assertFails(self, text, needle, label=""):
        problems = wiring.check_gradle(text)
        self.assertTrue(any(needle in p for p in problems), (label, needle, problems))

    def test_baseline_is_clean(self):
        self.assertEqual(wiring.check_gradle(self.real), [])

    def test_dead_src_dir_fails_even_with_a_fork_src_dir_beside_it(self):
        for form in DEAD:
            self.assertFails(self.real.replace(SRC, (form % SRC) + "\n    " + FORK), "srcDir", form)
            self.assertFails(self.real.replace(SRC, FORK + "\n    " + (form % SRC)), "srcDir", form)

    def test_dead_nested_src_dir_fails(self):
        for form in DEAD[:30]:
            if "%s" in form and not form.startswith(("my", "other", "project")):
                self.assertFails(self.real.replace("    " + SRC, "    " + NEST % (form % INNER)), "srcDir", form)

    def test_dead_prebuild_fails(self):
        for form in PRE_DEAD:
            self.assertFails(self.real.replace(PRE, form % PRE), "preBuild", form)

    def test_a_dead_android_block_or_another_receiver_or_androidcomponents_is_not_the_android_block(self):
        self.assertTrue(self.real.count("android {\n") == 1)
        for head in ("androidComponents {", "if (false) android {", "val decoy = false && android {", "fun decoy() = android {",
                     'project(":other").android {', "other.android {", "myandroid {", "run { android {", "val x = { android {"):
            text = self.real.replace("android {\n", head + "\n", 1)
            if head.startswith("run") or head.startswith("val x = {"):
                text += "\n}"
            self.assertFails(text, "android", head)
        # a second live android block makes it ambiguous (already refused); a dead one next to the real one is harmless
        self.assertEqual(wiring.check_gradle(self.real + "\nif (false) android { }\n"), [])

    def test_dead_sync_task_elements_fail(self):
        into = 'into(layout.buildDirectory.dir("generated/shared-guard/kotlin"))'
        frm = 'from("../../android-app/app/src/main/java/org/tuuwanasavi/synthshai") {'
        self.assertEqual(self.real.count(into), 1)
        for form in ("if (false) %s", "fun decoy() = %s", "val d = false && %s == null", "run { %s }"):
            self.assertFails(self.real.replace(into, form % into), "Sync", form)
        self.assertFails(self.real.replace(frm, "if (false) " + frm), "Sync")

    def test_live_statements_still_pass(self):
        for prefix in LIVE_PREFIXES:
            self.assertEqual(wiring.check_gradle(self.real.replace(SRC, prefix + SRC)), [], prefix)
            self.assertEqual(wiring.check_gradle(self.real.replace(PRE, prefix + PRE)), [], prefix)
        for text in (self.real.replace("\n", "\r\n"), self.real.replace("    ", "\t"),
                     self.real.replace("    " + SRC, "    " + NEST % INNER),
                     self.real.replace(SRC, SRC.replace(".java.", ".kotlin."))):
            self.assertEqual(wiring.check_gradle(text), [])

    def test_dead_forms_after_the_real_line_do_not_matter(self):
        for form in DEAD:
            if not JUMP.search(form):
                problems = wiring.check_gradle(self.real.replace(SRC, SRC + "\n    " + form % SRC))
                self.assertEqual(_not_neutraliser(problems), [], form)   # Pluto r6 FAULT 2; round 7 neutraliser rules
        for form in PRE_DEAD:
            if not JUMP.search(form):
                problems = wiring.check_gradle(self.real.replace(PRE, PRE + "\n" + form % PRE))
                self.assertEqual(_not_neutraliser(problems), [], form)   # Pluto r6 FAULT 2; round 7 neutraliser rules

    def test_a_return_or_throw_anywhere_earlier_in_the_block_fails_closed(self):
        # By design: a jump keyword at any depth before a registration (even inside a nested lambda, where it could not
        # skip anything) makes the checker refuse everything after it. The real file has none.
        for jump in ("return@android", 'throw IllegalStateException("x")', "break", "continue", "if (x) { return }"):
            self.assertFails(self.real.replace("    ndkVersion", "    run { %s }\n    ndkVersion" % jump, 1), "srcDir", jump)
            self.assertFails(self.real.replace(PRE, "run { %s }\n%s" % (jump, PRE)), "preBuild", jump)
        for word in ("returnValue", "thrower", "continued", "my_return"):   # only whole words count
            self.assertEqual(wiring.check_gradle(self.real.replace("    ndkVersion", "    val %s = 1\n    ndkVersion" % word, 1)), [], word)

    def test_a_long_gap_cannot_hide_the_condition(self):
        for gap in ("\n" * 2000, " " * 3000, "\n    " * 700):
            self.assertFails(self.real.replace(SRC, "if (false)" + gap + SRC), "srcDir")
            self.assertFails(self.real.replace(PRE, "if (false)" + gap + PRE), "preBuild")
        self.assertFails(self.real.replace(SRC, "if (false)" + " " * 600 + "\n" + "/* c */" * 300 + SRC), "srcDir")
        long_name = "a" * 3000
        self.assertFails(self.real.replace(SRC, "@" + long_name + "\n    " + SRC), "srcDir")
        self.assertEqual(wiring.check_gradle(self.real.replace(SRC, "val " + long_name + " = 1\n    " + SRC)), [])

    def test_a_newline_inside_a_backquoted_name_fails_closed(self):
        # Kotlin does not allow a line break inside a backquoted name; the lexer refuses it, so the check fails (Muskegon).
        for name in ("a\nb", "\n" + SRC + "\n", SRC.replace("(", "(\n", 1), "x\r\ny"):
            for decl in ("val %s = 1", "%s@ run { }"):
                problems = wiring.check_gradle(self.real.replace(SRC, (decl % (B + name + B)) + "\n    " + SRC))
                self.assertTrue(any("cannot parse" in p for p in problems), (name, decl, problems))
            problems = wiring.check_gradle(self.real.replace(PRE, "val " + B + name + B + " = 1\n" + PRE))
            self.assertTrue(any("cannot parse" in p for p in problems), (name, problems))
        # the same name on ONE line is fine and is not code
        self.assertEqual(wiring.check_gradle(self.real.replace(SRC, "val " + B + "a b" + B + " = 1\n    " + SRC)), [])

    def test_rte10_fails_on_the_pluto_demo_and_passes_on_the_real_tree(self):
        with tempfile.TemporaryDirectory(prefix="r6_rte10_") as tmp:
            root = r3._voice_copy(tmp)
            gradle = root / "android-voice-research/app/build.gradle.kts"
            self.assertEqual(r3.checks.rte10_row(root)["result"], "PASS")
            for form in ("if (false) %s", "fun decoy() = %s", "val d = false && %s == null", "return@android\n    %s"):
                gradle.write_text(self.real.replace(SRC, (form % SRC) + "\n    " + FORK), encoding="utf-8")
                result = r3.checks.rte10_row(root)
                self.assertEqual(result["result"], "FAIL", (form, result))
                self.assertTrue("srcDir" in result["actual"] or "vocabulary" in result["actual"], result)   # Pluto r7: or the vocabulary allow-list (L1) refuses it first
            gradle.write_text(self.real.replace(PRE, "if (false) " + PRE), encoding="utf-8")
            self.assertEqual(r3.checks.rte10_row(root)["result"], "FAIL")
            gradle.write_text(self.real, encoding="utf-8")
            self.assertEqual(r3.checks.rte10_row(root)["result"], "PASS")


class SpanScanScalesTest(unittest.TestCase):
    """N2: _code_matches compared every match with every span (20000 srcDir lines: 47 s). It must be O(n log n)."""

    def test_20000_srcdir_lines_take_well_under_the_old_47_seconds(self):
        line = 'sourceSets.getByName("main").java.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))\n'
        code = line * 20000
        t0 = time.process_time()
        found = wiring._code_matches(wiring._SRCDIR_MAIN_LINE, code)
        cpu = time.process_time() - t0
        self.assertEqual(len(found), 20000)
        self.assertLess(cpu, 10, "20000 matches took %.1f s of CPU (the unfixed scan took about 47 s; this one about 0.3 s)" % cpu)

    def test_check_gradle_on_a_hostile_file_is_fast(self):
        real = wiring.GRADLE.read_text(encoding="utf-8")
        line = "    " + wiring.SRCDIR_LINE + "\n"
        t0 = time.process_time()
        problems = wiring.check_gradle(real.replace("    " + wiring.SRCDIR_LINE + "\n", line * 5000))
        cpu = time.process_time() - t0
        self.assertEqual([p for p in problems if "exactly once" not in p], [])   # Pluto r6 FAULT 2: one srcDir only
        self.assertLess(cpu, 15, "check_gradle took %.1f s of CPU" % cpu)

    def test_merged_spans_answer_the_same_as_a_plain_scan(self):
        import random
        rnd = random.Random(7)
        for _ in range(200):
            code = "".join(rnd.choice(["a", "b", '"x"', B + "q" + B, "'c'", " ", "(", ")", "{", "}"]) for _ in range(40))
            try:
                spans = wiring._string_spans(code)
            except wiring.ParseError:
                continue
            pat = re.compile("[ab]")
            plain = [m.start() for m in pat.finditer(code) if not any(a <= m.start() < b for a, b in spans)]
            self.assertEqual([m.start() for m in wiring._code_matches(pat, code)], plain, code)


class LiveStartRulesTest(unittest.TestCase):
    """The allow-list on its own: text just before a statement, nested brackets already collapsed."""

    def live(self, tail):
        return wiring._live_start(tail, False)

    def test_what_is_fresh(self):
        for tail in ("", "\n    ", "a = _;", "a = _; ", "x()\n", "}\n", "val x = _\n", "reg@ ", "a\n  loop@ ", "if(){}\n", "foo()\n",
                     "while(){}\n", "val x = 1\n"):
            self.assertTrue(self.live(tail), repr(tail))

    def test_what_is_not(self):
        for tail in ("if()", "if()\n", "else\n", "else ", "x = ", "x =\n", "a &&\n", "a ||", "a ?:\n", "a.", "a?.", "f(x,\n", "->\n",
                     "fun d() =\n", "fun d()\n=\n", "a b", "x()", "} ", "@A\n", "@A()\n", "@a.b:C\n", "while()\n", "for()\n", "when()\n",
                     "catch()\n", "do\n", "val d\n=\n", "x is\n", "x as\n", "x in\n", "class D()\n:\n", "a +\n", "a <\n", "a!\n"):
            self.assertFalse(self.live(tail), repr(tail))
        self.assertFalse(wiring._live_start("   ", True))   # text before it was cut off: cannot prove anything
        self.assertFalse(wiring._live_start("x" * 600, True))


if __name__ == "__main__":
    unittest.main()
