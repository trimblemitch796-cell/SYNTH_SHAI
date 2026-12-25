"""Gate 3 round 7: the text-check fixes for the round 6 reviews (the build-time assertion, a drift check rather than a security boundary, is tested in
test_voice_gate3_r7_assert.py).

- Jupiter F1 / Pluto FAULT 1: a newline after an infix name ( if (false) Unit to NL LINE ) makes LINE the dead operand.
  Pluto's even/odd count is replaced: x!! to, x++ to, Foo::class to and a.value to got through it.
- Jupiter F2/F3, SHAI F1: @[A B], @A ("x"), @A NL ("x") and @\x60A\x60 before the line: ANY annotation start in the statement refuses it.
- SHAI F2: enabled = false (or filter, rename, eachFile, ...) inside syncSharedGuard: the Sync body may hold only from { }
  and into( ), and from { } only include( ) and into( ).
- SHAI F3: include("OutputGuard.kt".drop(1), ...): exact-value positions take only complete plain string literals.
- Pluto FAULT 2 (his tested _neutraliser_problems, kept) read backquoted names as masked text, so a backquoted second
  srcDir or  val \x60layout\x60  passed; generic  fun <T> android  and  tasks.withType<Sync> { }  passed too.
The Jupiter and SHAI repros are also in DEAD/PRE_DEAD of test_voice_gate3_r6_fixes.py. Written by 水銀 (Grok Bot) for Mitch.
"""
import tempfile
import unittest

import test_voice_gate3_r3_fixes as r3
import test_voice_shared_guard as wiring

B = "\x60"
SRC = wiring.SRCDIR_LINE
PRE = wiring.PREBUILD_LINE
FORK = 'sourceSets.getByName("main").java.srcDir(file("../../guard-fork"))'
INC = 'include("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")'
FROM_INTO = '        into("org/tuuwanasavi/synthshai")\n'
SYNC_INTO = '    into(layout.buildDirectory.dir("generated/shared-guard/kotlin"))\n'

DEAD_HEADS = ("if (false) Unit to", "fun neverCalled() = Unit to", 'if (false) @[Suppress("x")]', 'if (false) @Suppress ("x")',
              'if (false) @Suppress\n("x")', 'if (false) @[Suppress("UNUSED_EXPRESSION")]', "if (false) @" + B + "Suppress" + B,
              "if (false) x!! to", "if (false) x++ to", "if (false) x-- to", "if (false) Foo::class to", "if (false) a.value to",
              "if (false) a.data to", "if (false) x as List<Int> to", "if (false) x as Int? to", "if (false) 1 to",
              "if (false) (x) to", "if (false) x[0] to", 'if (false) "a" to', "if (false) Unit " + B + "to" + B,
              "val d get() = Unit to", "if (false) @A @B(1)", '@Suppress("x") if (false)')
LIVE_BEFORE = ("val p = 1 to 2", "val c = a > b", "val e = x ?: y", "val n = !b", "val y = x as Any",
               "val z = x in y", 'val s = "a"', "val q = 1 shl 2 shl 3", "val r = if (c) a else b", "foo()", "val v = x[0]",
               "this@android.compileSdk = 35", "val w = a.b", "val m = -x", 'println("x") ; val t = 1')
OVER_REFUSED = ("Unit to Unit", "val k = Foo::class", 'val x = a to "b"', '@Suppress("x") val a = 1', "val i = j!! to k")


class InfixAndAnnotationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")

    def test_dead_heads_refuse_src_dir_and_prebuild(self):
        for head in DEAD_HEADS:
            src = self.real.replace(SRC, head.replace("\n", "\n    ") + "\n    " + SRC + "\n    " + FORK)
            self.assertTrue(any(p.startswith("srcDir:") and "exactly" not in p for p in wiring.check_gradle(src)), head)
            pre = self.real.replace(PRE, head + "\n" + PRE)
            self.assertTrue(any(p.startswith("preBuild") for p in wiring.check_gradle(pre)), head)

    def test_a_comment_between_does_not_help(self):
        for c in ("// note", "/* note */", "/* a /* nested */ b */"):
            self.assertNotEqual(wiring.check_gradle(self.real.replace(PRE, "if (false) Unit to\n" + c + "\n" + PRE)), [], c)

    def test_live_lines_before_still_pass(self):
        for before in LIVE_BEFORE:
            self.assertEqual(wiring.check_gradle(self.real.replace(SRC, before + "\n    " + SRC)), [], before)
            self.assertEqual(wiring.check_gradle(self.real.replace(PRE, before.replace("this@android.", "") + "\n" + PRE)), [], before)

    def test_documented_over_refusals_fail_closed(self):
        # Live code this syntax rule cannot tell from a dead infix operand or an annotated body. Fail closed, by design.
        for before in OVER_REFUSED:
            self.assertNotEqual(wiring.check_gradle(self.real.replace(PRE, before + "\n" + PRE)), [], before)

    def test_helpers(self):
        t, f = self.assertTrue, self.assertFalse
        for line in ("if () Unit to", "x!! to", "x++ to", "Foo::class to", "a.value to", "x as List<Int> to", "x as Int? to", "1 to", "() to"):
            t(wiring._ends_in_infix_name(line), line)
        for line in ("Unit", "val p = 1 to 2", "a > b", "x ?: y", "x as Any", "x in y", "a else b", "Foo::class", "!b", "1.0f", "a.b"):
            f(wiring._ends_in_infix_name(line), line)
        for tail in ("@[]", "@A ()", "@A\n()", "@" + "_____", "@A @B", "@file:A"):
            self.assertIsNotNone(wiring._ANNOTATION_START.search(tail), tail)
        for tail in ("lbl@", "this@android", "return@android", "a @b"[:3]):
            self.assertIsNone(wiring._ANNOTATION_START.search(tail), tail)


class SyncBodyAndLiteralsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")
        assert cls.real.count(INC) == 1 and cls.real.count(FROM_INTO) == 1 and cls.real.count(SYNC_INTO) == 1

    def refused(self, text, label):
        self.assertTrue(any(p.startswith("Sync") for p in wiring.check_gradle(text)), (label, wiring.check_gradle(text)))

    def test_shai_f2_a_disabled_or_changed_copy_is_refused(self):
        for extra in ("enabled = false", "isEnabled = false", "onlyIf { false }", 'exclude("**")', "duplicatesStrategy = DuplicatesStrategy.EXCLUDE",
                      "if (false) Unit", 'println("x")', "eachFile { exclude() }", "val x = 1"):
            self.refused(self.real.replace(SYNC_INTO, SYNC_INTO + "    " + extra + "\n"), extra)
        for extra in ('filter { it.replace("HOLD", "ALLOW") }', 'rename { "x.kt" }', 'include("**")', 'into("other")',
                      'exclude("OutputGuard.kt")', "eachFile { }", "expand(mapOf())"):
            self.refused(self.real.replace(FROM_INTO, FROM_INTO + "        " + extra + "\n"), extra)

    def test_shai_f3_only_plain_literals_count(self):
        for inc in ('include("OutputGuard.kt".drop(1), "VietnameseRules.kt", "SynthCodeRegistry.kt")',
                    'include("OutputGuard.kt".drop(1), "OutputGuard.kt" + "", "VietnameseRules.kt", "SynthCodeRegistry.kt")',
                    'include(("OutputGuard.kt"), "VietnameseRules.kt", "SynthCodeRegistry.kt")',
                    'include("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt", "Fork.kt")',
                    'include("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt".also { })',
                    'include("Output" + "Guard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")'):
            self.refused(self.real.replace(INC, inc), inc)
        self.assertNotEqual(wiring.check_gradle(self.real.replace(PRE, PRE.replace('"preBuild"', '"preBuild".trim()'))), [])
        self.assertNotEqual(wiring.check_gradle(self.real.replace(SRC, SRC.replace('getByName("main")', 'getByName("main".lowercase())'))), [])
        self.refused(self.real.replace('tasks.register<Sync>("syncSharedGuard")', 'tasks.register<Sync>("syncSharedGuard".trim())'), "name")

    def test_the_genuine_forms_still_pass(self):
        for inc in ('include(\n            "OutputGuard.kt",\n            "VietnameseRules.kt",\n            "SynthCodeRegistry.kt",\n        )',
                    'include("SynthCodeRegistry.kt", "OutputGuard.kt", "VietnameseRules.kt")'):
            self.assertEqual(wiring.check_gradle(self.real.replace(INC, inc)), [], inc)
        self.assertEqual(wiring.check_gradle(self.real.replace(FROM_INTO, FROM_INTO.replace(")", ");"))), [])

    def test_exact_literals(self):
        N = wiring.NOT_A_LITERAL
        self.assertEqual(wiring._exact_literals('"a", "b",'), ["a", "b"])
        self.assertEqual(wiring._exact_literals(""), [])
        self.assertEqual(wiring._exact_literals('"ma\\u0069n"'), ["main"])
        self.assertEqual(wiring._exact_literals('"a".drop(1)'), [N])
        self.assertEqual(wiring._exact_literals('f("a", "b"), "c"'), [N, "c"])
        self.assertEqual(wiring._exact_literals('"a" + "b"'), [N])
        self.assertEqual(wiring._exact_literals('"a",,"b"'), ["a", N, "b"])


class NeutraliserRound7Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")

    def test_backquoted_and_generic_forms_are_refused(self):
        for label, text in (
                ("backquoted fork srcDir", self.real.replace(SRC, SRC + '\n    sourceSets.getByName("main").java.' + B + "srcDir" + B + '(file("../../guard-fork"))')),
                ("backquoted val layout", self.real.replace(SRC, "val " + B + "layout" + B + " = 1\n    " + SRC)),
                ("backquoted enabled", self.real.replace(PRE, PRE + "\nsyncSharedGuard.configure { " + B + "enabled" + B + " = false }")),
                ("fun <T> android", self.real.replace(PRE, "fun <T> android(x: Any.() -> Unit) {}\n" + PRE)),
                ("lambda parameter", self.real.replace(PRE, 'tasks.named("preBuild") { tasks -> dependsOn(syncSharedGuard) }')),
                ("withType", self.real.replace(PRE, PRE + '\ntasks.withType<Sync> { exclude("**") }')),
                ("tasks.matching", self.real.replace(PRE, PRE + "\ntasks.matching { true }.all { }")),
                ("tasks block", self.real.replace(PRE, PRE + "\ntasks { }")),
                ("androidComponents", self.real.replace(PRE, PRE + '\nandroidComponents { onVariants { it.sources.java?.addStaticSourceDirectory("x") } }')),
                ("project(...)", self.real.replace(PRE, PRE + '\nproject(":app") { }')),
                ("gradle.", self.real.replace(PRE, PRE + "\ngradle.taskGraph.whenReady { }")),
                ("doFirst", self.real.replace(PRE, PRE + '\ntasks.named("preBuild") { doFirst { } }'))):
            self.assertNotEqual(wiring.check_gradle(text), [], label)

    def test_hope_backquoted_decoy_names_stay_names(self):
        self.assertEqual(wiring.check_gradle(self.real.replace(SRC, SRC + "\n    val " + B + "x " + SRC + B + " = 1")), [])


class Rte10EndToEndTest(unittest.TestCase):
    """RTE-10 on a temporary copy of the tree: FAIL for each round 6 review repro, PASS for the real tree."""

    def test_rte10(self):
        real = wiring.GRADLE.read_text(encoding="utf-8")
        cases = (real.replace(SRC, "if (false) Unit to\n    " + SRC + "\n    " + FORK),
                 real.replace(PRE, 'if (false) @[Suppress("UNUSED_EXPRESSION")]\n' + PRE),
                 real.replace(PRE, 'if (false) @Suppress\n("x")\n' + PRE),
                 real.replace(SYNC_INTO, SYNC_INTO + "    enabled = false\n"),
                 real.replace(INC, 'include("OutputGuard.kt".drop(1), "VietnameseRules.kt", "SynthCodeRegistry.kt")'))
        with tempfile.TemporaryDirectory(prefix="r7_rte10_") as tmp:
            root = r3._voice_copy(tmp)
            gradle = root / "android-voice-research/app/build.gradle.kts"
            self.assertEqual(r3.checks.rte10_row(root)["result"], "PASS")
            for text in cases:
                gradle.write_text(text, encoding="utf-8")
                self.assertEqual(r3.checks.rte10_row(root)["result"], "FAIL", text[:0])


if __name__ == "__main__":
    unittest.main()
