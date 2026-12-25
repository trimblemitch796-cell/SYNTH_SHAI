"""Gate 3 round 6 review (Pluto), FAULT 1: Kotlin allows a newline after an infix function name, so in
    if (false) Unit to
    LINE
LINE is the right operand of  Unit to ...  inside the dead if, not a fresh statement. Round 6 counted it (word at the end
of the line that is not a keyword). Same for  fun decoy() = Unit to NL LINE , a getter, until/and/shl/custom or backquoted
infix names, and the preBuild line. Proven end to end: the voice app compiled from a fork while RTE-10 said PASS.
Fix: _ends_in_infix_name (even run of operands and names at the end of the line). Written by Pluto (Grok Bot) for Mitch.
"""
import unittest

import test_voice_shared_guard as wiring

B = "\x60"
SRC = wiring.SRCDIR_LINE
PRE = wiring.PREBUILD_LINE
FORK = 'sourceSets.getByName("main").java.srcDir(file("../../guard-fork"))'
DEAD = ("if (false) Unit to\n    %s", "fun decoy() = Unit to\n    %s", "val decoy get() = Unit to\n    %s",
        "if (false) 1 until\n    %s", "while (false) true and\n    %s", "if (false) Unit zz\n    %s",
        "if (false) Unit " + B + "to" + B + "\n    %s", "if (false) run {} to\n    %s", "if (false) a.b to\n    %s",
        "if (false) Unit to Unit to\n    %s", "val d = false && Unit to\n    %s")
# Round 7: "Unit to Unit" NL LINE (live) is refused now: the round 7 rule cannot tell  Unit to Unit  from  x!! to  without
# counting, and counting was what let x!! to, Foo::class to and a.value to through. Fail closed; see test_voice_gate3_r7_fixes.
LIVE = ("val p = 1 to 2\n    %s", "val r = 1 until 3\n    %s", "val e = if (true) 1 else 2\n    %s",
        "val x = a.b\n    %s", "val n = -1\n    %s", "val f = 1.0f\n    %s", "val s = " + B + "x y" + B + "\n    %s",
        "val y = x as Any\n    %s", "val q = 1 shl 2 shl 3\n    %s")


class InfixNewlineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = wiring.GRADLE.read_text(encoding="utf-8")

    def test_dead_infix_operand_is_refused(self):
        for form in DEAD:
            problems = wiring.check_gradle(self.real.replace(SRC, (form % SRC) + "\n    " + FORK))
            self.assertTrue(any("srcDir" in p for p in problems), (form, problems))
            problems = wiring.check_gradle(self.real.replace(PRE, form.replace("\n    ", "\n") % PRE))
            self.assertTrue(any("preBuild" in p for p in problems), (form, problems))

    def test_complete_infix_calls_still_pass(self):
        for form in LIVE:
            self.assertEqual(wiring.check_gradle(self.real.replace(SRC, form % SRC)), [], form)
            self.assertEqual(wiring.check_gradle(self.real.replace(PRE, form.replace("\n    ", "\n") % PRE)), [], form)

    def test_helper(self):
        self.assertTrue(wiring._ends_in_infix_name("if () Unit to"))
        self.assertFalse(wiring._ends_in_infix_name("val p = 1 to 2"))
        self.assertFalse(wiring._ends_in_infix_name("Unit"))
        self.assertTrue(wiring._ends_in_infix_name(" ".join(["a"] * 200)))


if __name__ == "__main__":
    unittest.main()
