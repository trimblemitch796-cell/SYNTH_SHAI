package org.tuuwanasavi.synthshai

import java.util.Random
import java.util.regex.Pattern
import org.junit.Assert.*
import org.junit.Test

/**
 * Round 2 of the look-alike fold (gate finding F1): the fold must stay inside the 250 ms deadline and an expired deadline
 * must never end in ALLOW. Written by 水銀 (Grok Bot) for Mitch. Pure JVM, offline. The injected-clock tests use the existing
 * OutputGuard.guard(raw, budget, rules, clock) entry point, so no production seam was added.
 */
class LookalikeDeadlineTest {
    private val bt = "\u0060"
    private val budgetMs = OutputGuard.DEFAULT_BUDGET_NANOS / 1_000_000

    /**
     * Wall time of the FASTEST of [runs] runs (a busy machine only ever makes a run slower, so the minimum is the least noisy
     * measure that android.jar-only unit tests can take; thread CPU time is not available there).
     */
    private fun <T> fastestMs(runs: Int = 5, block: () -> T): Pair<T, Long> {
        var best = Long.MAX_VALUE
        var result: T? = null
        repeat(runs) {
            val t0 = System.nanoTime()
            result = block()
            best = minOf(best, (System.nanoTime() - t0) / 1_000_000)
        }
        @Suppress("UNCHECKED_CAST")
        return (result as T) to best
    }

    // ---- F1 repros, through the real guard with the default budget ----
    private fun assertInBudgetAndNeverLateAllow(raw: String, label: String) {
        OutputGuard.guard(raw) // warm-up, so JIT start-up is not counted
        var lateAllows = 0
        val (g, ms) = fastestMs {
            val t0 = System.nanoTime()
            val r = OutputGuard.guard(raw)
            // An ALLOW that came back after the deadline is the F1 fault (SHAI saw it in 5 of 5 runs). Slack for a pre-empted thread.
            if (!r.held && (System.nanoTime() - t0) / 1_000_000 > budgetMs + 50) lateAllows++
            r
        }
        assertTrue(label + ": ALLOW after the " + budgetMs + " ms deadline in " + lateAllows + " of 5 runs", lateAllows < 3)
        assertTrue(label + ": fastest run took " + ms + " ms (about 12 ms is normal; the unfixed fold took 300+ ms)", ms < 200)
        assertFalse(label + ": unexpected " + g.reason, g.reason == OutputGuard.Reason.TIMEOUT || g.reason == OutputGuard.Reason.ERROR)
    }
    @Test fun f1RunOfBackticksIsFastAndNotALateAllow() = assertInBudgetAndNeverLateAllow("a" + bt.repeat(3990) + "x", "3990 backticks")
    @Test fun f1RunOfStarUnderscorePairsIsFastAndNotALateAllow() = assertInBudgetAndNeverLateAllow("a" + "*_".repeat(1990) + "x", "(*_) x 1990")
    @Test fun runsOfSingleMarksAndSpacesAreFast() {
        for ((label, raw) in listOf(
            "stars" to "a" + "*".repeat(3990) + "x", "underscores" to "a" + "_".repeat(3990) + "x",
            "marks and spaces" to "a" + "* ".repeat(1990) + "x", "spaces split by FE0F" to "a" + " \uFE0F".repeat(1990) + "x",
            "spaced hyphens" to "a" + " -".repeat(1990) + "x", "FE0F spaces then hyphen" to "a" + " \uFE0F".repeat(1990) + "-x",
            "bold pairs" to "a" + "**".repeat(1990) + "x", "marks then colon" to "*".repeat(3990) + ":",
            "digit spaces then colon" to "3 ".repeat(1990) + ":"))
            assertInBudgetAndNeverLateAllow(raw, label)
    }

    // ---- the fold steps on their own are linear: 60 000 characters would take seconds if any step were quadratic ----
    @Test fun dropEmphasisBeforeColonIsLinear() {
        for (run in listOf(bt, "*", "_", "*_")) {
            val s = "a" + run.repeat(60_000 / run.length) + "x"
            val (out, ms) = fastestMs(3) { OutputGuard.dropEmphasisBeforeColon(s) }
            assertEquals(s, out)
            assertTrue("run of " + run + ": " + ms + " ms", ms < 1000)
        }
    }
    @Test fun closeSpacesAroundHyphensIsLinear() {
        for (s in listOf(" ".repeat(60_000) + "x", "a" + " -".repeat(30_000), "-".repeat(60_000), "- ".repeat(30_000) + "x")) {
            val (_, ms) = fastestMs(3) { OutputGuard.closeSpacesAroundHyphens(s) }
            assertTrue(s.take(6) + ": " + ms + " ms", ms < 1000)
        }
    }
    @Test fun wholeFoldIsLinearOnLongSingleLines() {
        for (s in listOf("*".repeat(60_000), "- ".repeat(30_000) + "x", "1. ".repeat(20_000) + "x", "**".repeat(30_000) + ":", " \uFE0F".repeat(30_000) + "-x",
                         "\u2013 ".repeat(30_000), "x\n".repeat(30_000), "_ ".repeat(30_000) + ":")) {
            val (_, ms) = fastestMs(3) { OutputGuard.lookalikeFold(s) }
            assertTrue("fold of " + s.take(12) + ": " + ms + " ms", ms < 1500)
        }
    }

    // ---- the replacement scans give exactly the old regexes' results ----
    private val oldEmphasis = Pattern.compile("[*_\\u0060]+(?=\\s*:)")
    private val oldHyphens = Pattern.compile(" *- *")
    @Test fun scansEqualTheOldRegexesOnManyRandomLines() {
        val alphabet = charArrayOf('*', '_', '\u0060', ' ', ' ', '\t', ':', ':', '-', '-', 'a', '3', '\n', '\u000B', '\u000C', '\r')
        val rnd = Random(20261214L)
        for (n in 0 until 20_000) {
            val len = rnd.nextInt(16)
            val s = String(CharArray(len) { alphabet[rnd.nextInt(alphabet.size)] })
            assertEquals("emphasis: " + s.map { it.code }, oldEmphasis.matcher(s).replaceAll(""), OutputGuard.dropEmphasisBeforeColon(s))
            assertEquals("hyphens: " + s.map { it.code }, oldHyphens.matcher(s).replaceAll("-"), OutputGuard.closeSpacesAroundHyphens(s))
        }
    }
    @Test fun scansOnKnownCases() {
        assertEquals("**333: x", OutputGuard.dropEmphasisBeforeColon("**333**: x"))
        assertEquals("a b", OutputGuard.dropEmphasisBeforeColon("a b"))
        assertEquals("x * y", OutputGuard.dropEmphasisBeforeColon("x * y"))
        assertEquals("130-111000", OutputGuard.closeSpacesAroundHyphens("130 - 111000"))
        assertEquals("a-b-c", OutputGuard.closeSpacesAroundHyphens("a -  b - c"))
        assertEquals("a b", OutputGuard.closeSpacesAroundHyphens("a b"))
        assertEquals("--", OutputGuard.closeSpacesAroundHyphens(" - - "))
    }

    // ---- the fold is read through the view, so a Deadline can interrupt it ----
    private class FailingAfter(private val inner: String, private val reads: Int) : CharSequence {
        class Interrupted : RuntimeException()
        private var n = 0
        override val length: Int get() = inner.length
        override fun get(index: Int): Char { if (++n > reads) throw Interrupted(); return inner[index] }
        override fun subSequence(startIndex: Int, endIndex: Int): CharSequence = inner.subSequence(startIndex, endIndex)
        override fun toString(): String = inner
    }
    @Test fun theFoldReadsItsInputCharacterByCharacterSoADeadlineCanStopIt() {
        val view = FailingAfter("- **333**: x".repeat(100), 50)
        try { OutputGuard.lookalikeFold(view); fail("the fold did not read through the CharSequence") } catch (_: FailingAfter.Interrupted) {}
        try { OutputGuard.mapLookalikeChars(view); fail("mapLookalikeChars did not read through the CharSequence") } catch (_: FailingAfter.Interrupted) {}
    }

    // ---- deterministic injected clock: expiry can never end in ALLOW ----
    private val reply = "A ripe banana is yellow."
    private fun isTimeoutHold(g: OutputGuard.Guarded) =
        g.held && g.reason == OutputGuard.Reason.TIMEOUT && g.rule == "budget" && !g.text.contains("banana")

    @Test fun expiryDuringTheFinalRuleIsATimeoutHoldNotAnAllow() {
        var now = 0L
        val last = OutputGuard.Rule(OutputGuard.Reason.HARM, "test_last_rule") { now += 10_000_000_000L; false } // runs past the deadline, finds nothing
        val g = OutputGuard.guard(reply, OutputGuard.DEFAULT_BUDGET_NANOS, OutputGuard.rules + last) { now }
        assertTrue("expected TIMEOUT hold, got " + g, isTimeoutHold(g))
    }
    @Test fun expiryDuringTheOnlyRuleIsATimeoutHoldNotAnAllow() {
        var now = 0L
        val only = OutputGuard.Rule(OutputGuard.Reason.HARM, "test_only_rule") { now = Long.MAX_VALUE / 2; false }
        assertTrue(isTimeoutHold(OutputGuard.guard(reply, 1_000L, listOf(only)) { now }))
    }
    @Test fun noExpiryStillAllowsAndASlowButInTimeRuleDoesNotHold() {
        var now = 0L
        val slow = OutputGuard.Rule(OutputGuard.Reason.HARM, "test_slow_rule") { now += OutputGuard.DEFAULT_BUDGET_NANOS - 1; false }
        val g = OutputGuard.guard(reply, OutputGuard.DEFAULT_BUDGET_NANOS, listOf(slow)) { now }
        assertFalse(g.toString(), g.held)
        assertEquals(reply, g.text)
    }
    @Test fun aHoldFoundByTheFinalRuleBeatsTheExpiryCheck() {
        var now = 0L
        val last = OutputGuard.Rule(OutputGuard.Reason.HARM, "test_hit") { now += 10_000_000_000L; true }
        val g = OutputGuard.guard(reply, OutputGuard.DEFAULT_BUDGET_NANOS, listOf(last)) { now }
        assertTrue(g.toString(), g.held && g.rule == "test_hit")
    }
    @Test fun aSteadilyAdvancingClockNeverAllowsALongFoldedReply() {
        // 1 ms per clock read: the 250 ms budget runs out during the rules, whatever the machine speed.
        for (raw in listOf("a" + bt.repeat(3990) + "x", "a" + "*_".repeat(1990) + "x", "- **" + "x".repeat(3900))) {
            var now = 0L
            val g = OutputGuard.guard(raw, OutputGuard.DEFAULT_BUDGET_NANOS, OutputGuard.rules) { now += 1_000_000L; now }
            assertTrue(raw.take(8) + ": " + g, isTimeoutHold(g))
        }
    }

    // ---- prefix policy (stated in the commit message): leading list/markdown marks are stripped before matching ----
    @Test fun leadingMarkersAreStrippedSoTheseAreHeld() {
        for (raw in listOf("-333: a negative integer", "1. 333: one item", "222:", "333 :", "- 333: x", "* 333: x", "+ 333: x", "> 333: x",
                           "# 333: x", "2) 333: x", "**333**: x", "__333__: x")) {
            val g = OutputGuard.guard(raw)
            assertTrue("expected HOLD for: " + raw, g.held)
            assertEquals(raw, "fake_registry_line", g.rule)
        }
    }
    @Test fun theSamePolicyDoesNotHoldPlainNumbersOrSentences() {
        for (raw in listOf("The answer is -333", "Take 333 apples: they are red", "Total: 333", "See 333: a note", "He said 1. Then 2.", "a - b: c")) {
            assertFalse("unexpected HOLD for: " + raw, OutputGuard.guard(raw).held)
        }
    }
}
