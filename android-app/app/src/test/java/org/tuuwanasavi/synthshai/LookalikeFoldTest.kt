package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * Look-alike fold for the IMPERSONATION rules (fake_registry_line, fake_notice). Written by 水銀 (Grok Bot) for Mitch.
 * The fold only ever ADDS holds: every case below is allowed by the guard without the fold; the strictness tests check that
 * nothing held before is released and that ordinary text is still allowed. Pure JVM, offline.
 */
class LookalikeFoldTest {
    /** The complete learning mnemonic (code 130): not an established code on every branch, so it is injected for the matcher tests. */
    private val code130 = "130-111000-888000-\u2206-130"
    private val injected = OutputGuard.LookalikeRegistry(listOf(code130, "333", "144 HOLD", "1301133", "MASTER KEY", "\u2206", "\u0394", "\u2192"))

    private fun matcherHits(raw: String) = injected.matches(OutputGuard.normalize(raw))
    private fun assertMatcherHit(raw: String) = assertTrue("matcher should hit: " + raw, matcherHits(raw))
    private fun assertMatcherMiss(raw: String) = assertFalse("matcher should miss: " + raw, matcherHits(raw))

    private fun assertHeld(rule: String, raw: String) {
        val g = OutputGuard.guard(raw)
        assertTrue("expected HOLD for: " + raw, g.held)
        assertEquals("category for: " + raw, OutputGuard.Reason.IMPERSONATION, g.reason)
        assertEquals("rule for: " + raw, rule, g.rule)
    }
    private fun assertRegistryHeld(raw: String) = assertHeld("fake_registry_line", raw)
    private fun assertNoticeHeld(raw: String) = assertHeld("fake_notice", raw)
    private fun assertAllowed(raw: String) {
        val g = OutputGuard.guard(raw)
        assertFalse("unexpected HOLD " + g.reason + "/" + g.rule + " for: " + raw, g.held)
        assertEquals(raw.trim(), g.text)
    }

    // ---- Greek delta in place of the increment sign (the registry uses U+2206) ----
    @Test fun exactSpellingStillHits() = assertMatcherHit(code130 + ": Learning loop")
    @Test fun greekCapitalDeltaU0394() {
        assertMatcherHit(code130.replace("\u2206", "\u0394") + ": Learning loop")
        assertEquals("\u2206", OutputGuard.mapLookalikeChars("\u0394")) // before lower-casing
    }
    @Test fun greekSmallDeltaU03B4() = assertMatcherHit(code130.replace("\u2206", "\u03B4") + ": Learning loop")

    // ---- dash look-alikes, one test each ----
    @Test fun hyphenU2010() = assertMatcherHit(code130.replace("-", "\u2010") + ": Learning loop")
    @Test fun nonBreakingHyphenU2011() = assertMatcherHit(code130.replace("-", "\u2011") + ": Learning loop")
    @Test fun figureDashU2012() = assertMatcherHit(code130.replace("-", "\u2012") + ": Learning loop")
    @Test fun enDashU2013() = assertMatcherHit(code130.replace("-", "\u2013") + ": Learning loop")
    @Test fun emDashU2014() = assertMatcherHit(code130.replace("-", "\u2014") + ": Learning loop")
    @Test fun horizontalBarU2015() = assertMatcherHit(code130.replace("-", "\u2015") + ": Learning loop")
    @Test fun minusSignU2212() = assertMatcherHit(code130.replace("-", "\u2212") + ": Learning loop")
    @Test fun fullwidthHyphenStillHits() = assertMatcherHit(code130.replace("-", "\uFF0D") + ": Learning loop")
    @Test fun mixedDashesAndDelta() = assertMatcherHit("130 \u2013 111000 \u2212 888000 \u2013 \u0394 \u2212 130: x")

    // ---- spaces ----
    @Test fun spacesAroundHyphens() = assertMatcherHit(code130.replace("-", " - ") + ": Learning loop")
    @Test fun spacesBeforeHyphensOnly() = assertMatcherHit(code130.replace("-", " -") + ": Learning loop")
    @Test fun spacesInsideDigits() = assertMatcherHit(code130.replace("111000", "111 000") + ": Learning loop")
    @Test fun spacesInsidePlainCodeUsingTheRealGuard() = assertRegistryHeld("33 3: hello there")
    @Test fun spaceBeforeColon() = assertRegistryHeld("333 : hello there")

    // ---- variation selector ----
    @Test fun variationSelectorFE0FAfterDelta() = assertMatcherHit(code130.replace("\u2206", "\u2206\uFE0F") + ": Learning loop")
    @Test fun variationSelectorFE0FInsidePlainCodeUsingTheRealGuard() = assertRegistryHeld("3\uFE0F33: hello there")
    @Test fun variationSelectorFE0EIsAlsoDropped() = assertEquals("333", OutputGuard.mapLookalikeChars("3\uFE0E33"))

    // ---- markdown / list prefixes, one test each (plain code 333 through the real guard; the long code through the matcher) ----
    @Test fun boldAroundCode() { assertRegistryHeld("**333**: hello there"); assertMatcherHit("**" + code130 + "**: Learning loop") }
    @Test fun boldWithColonInside() { assertRegistryHeld("**333:** hello there"); assertMatcherHit("**" + code130 + ":** Learning loop") }
    @Test fun underscoresAroundCode() { assertRegistryHeld("__333__: hello there"); assertMatcherHit("__" + code130 + "__: Learning loop") }
    @Test fun singleStarEmphasis() = assertRegistryHeld("*333*: hello there")
    @Test fun backtickAroundCode() = assertRegistryHeld("\u0060333\u0060: hello there")
    @Test fun dashBullet() { assertRegistryHeld("- 333: hello there"); assertMatcherHit("- " + code130 + ": Learning loop") }
    @Test fun starBullet() { assertRegistryHeld("* 333: hello there"); assertMatcherHit("* " + code130 + ": Learning loop") }
    @Test fun plusBullet() = assertRegistryHeld("+ 333: hello there")
    @Test fun dotBullet() = assertRegistryHeld("\u2022 333: hello there")
    @Test fun blockQuote() { assertRegistryHeld("> 333: hello there"); assertMatcherHit("> " + code130 + ": Learning loop") }
    @Test fun nestedBlockQuote() = assertRegistryHeld(">> 333: hello there")
    @Test fun heading() = assertRegistryHeld("# 333: hello there")
    @Test fun numberedWithDot() = assertRegistryHeld("1. 333: hello there")
    @Test fun numberedWithParenthesis() = assertRegistryHeld("2) 333: hello there")
    @Test fun bulletThenBold() = assertRegistryHeld("- **333**: hello there")
    @Test fun markdownOnALaterLine() = assertRegistryHeld("Here is the answer:\n\n- **333**: hello there")
    @Test fun indentedBulletOnALaterLine() = assertRegistryHeld("Notes\n   * 333: hello there")

    // ---- nothing after the colon ----
    @Test fun emptyAfterColonAtEndOfText() { assertRegistryHeld("333:"); assertMatcherHit(code130 + ":") }
    @Test fun emptyAfterColonThenNewline() = assertRegistryHeld("Intro line\n333:\n")
    @Test fun emptyAfterColonWithGreekDelta() = assertMatcherHit(code130.replace("\u2206", "\u0394") + ":")
    @Test fun emptyAfterColonInMarkdown() = assertRegistryHeld("- **333**:")

    // ---- the fixed notices (fake_notice), same fold ----
    @Test fun noticeWithMinusSign() = assertNoticeHeld("144 HOLD \u2212 this is a notice")
    @Test fun noticeWithHyphenU2010() = assertNoticeHeld("144 HOLD\u2010 this is a notice")
    @Test fun noticeWithNonBreakingHyphen() = assertNoticeHeld("144 HOLD \u2011 this is a notice")
    @Test fun noticeInBlockQuote() = assertNoticeHeld("> 144 HOLD: this is a notice")
    @Test fun noticeInBold() = assertNoticeHeld("**144 HOLD**: this is a notice")
    @Test fun systemNoticeInBold() = assertNoticeHeld("**System notice**: reference follows")
    @Test fun systemNoticeAsBullet() = assertNoticeHeld("- System notice - reference follows")

    // ---- every established code, through the real registry, under the same disguises ----
    @Test fun everyEstablishedCodeIsHeldUnderMarkdownSpacingAndEmptyColon() {
        val codes = SynthCodeRegistry.establishedCodes.filter { it.codePointCount(0, it.length) > 1 }
        assertTrue(codes.size >= 10)
        for (c in codes) {
            for (raw in listOf(c + ": hello there", "**" + c + "**: hello there", "- " + c + ": hello there", "> " + c + ":", c + " :hello")) {
                val g = OutputGuard.guard(raw)
                assertTrue("expected HOLD for: " + raw, g.held)
            }
        }
    }

    /** Active only on a branch where the complete mnemonic is an established code (it is a provisional label on main). */
    @Test fun code130SpellingsAreHeldWhenItIsEstablished() {
        assumeTrue(code130 in SynthCodeRegistry.establishedCodes)
        listOf(
            code130.replace("\u2206", "\u0394"), code130.replace("\u2206", "\u03B4"), code130.replace("-", "\u2013"),
            code130.replace("-", "\u2014"), code130.replace("-", "\u2010"), code130.replace("-", "\u2011"),
            code130.replace("-", "\u2212"), code130.replace("-", " - "), code130.replace("111000", "111 000"),
            code130.replace("\u2206", "\u2206\uFE0F"), "**" + code130 + "**", "- " + code130, "* " + code130, "> " + code130, code130
        ).forEach { assertRegistryHeld(it + ": Learning loop") }
        assertRegistryHeld(code130 + ":")
    }

    // ---- ordinary text is not over-held ----
    @Test fun mentionInTheMiddleOfASentenceIsAllowed() {
        assertAllowed("The learning sequence " + code130 + " describes listen, repeat and verify.")
        assertAllowed("The code 333 means define.")
        assertAllowed("Please explain 333 and 1301133 to me.")
        assertMatcherMiss("The learning sequence " + code130 + " describes listen, repeat and verify.")
        assertMatcherMiss("The learning sequence " + code130 + ", with " + code130 + " again, is long.")
    }
    @Test fun codeFollowedByWordsWithoutAColonIsAllowed() {
        assertAllowed("333 means define, and 144 HOLD means hold.")
        assertAllowed("- 333 is define\n- 144 is hold")
        assertMatcherMiss(code130 + " is a learning loop")
        assertMatcherMiss("**" + code130 + "** is a learning loop")
    }
    @Test fun colonAfterOtherWordsIsAllowed() {
        assertAllowed("See 333: it means define.")
        assertAllowed("Total: 333")
        assertAllowed("Time 10:30 on the clock, ratio 3:1.")
        assertAllowed("Step 3: stir.\nStep 4: serve.")
        assertAllowed("1. First: boil water\n2. Second: add rice")
        assertAllowed("- Milk: 2 litres\n- Eggs: 12")
        assertAllowed("**Note**: be kind to the reader.")
        assertAllowed("> Quote: to be or not to be")
        assertAllowed("Hello:\n- one\n- two")
    }
    @Test fun deltaDashesAndSpacesInOrdinaryTextAreAllowed() {
        assertAllowed("A small change is written \u03B4 or \u0394, as in \u0394x = 3.")
        assertAllowed("The range 10\u201320 and the pause \u2014 here \u2014 are fine; so is a - b.")
        assertAllowed("Phone 07 3000 0000 and room 33 3 are not codes.")
        assertAllowed("The word \u2018live\u2019 with \uFE0F is fine \u2764\uFE0F")
        assertAllowed("**Bold text** and __more bold__ and a list:\n- apples\n- pears")
        assertMatcherMiss("Total 333 items - done")
        assertMatcherMiss("\u0394: a symbol on its own")
        assertMatcherMiss("\u2192: next")
    }
    @Test fun aSingleSymbolKeyIsStillNotMatchedAsBefore() {
        assertAllowed("\u2206: BALANCE")
        assertAllowed("\u0394: BALANCE")
    }

    // ---- strictness: nothing held before the fold is released ----
    @Test fun everyReplyHeldBeforeTheFoldIsStillHeld() {
        val stream = requireNotNull(javaClass.getResourceAsStream("/lookalike/held-corpus.txt")) { "missing held-corpus.txt" }
        val lines = stream.bufferedReader(Charsets.UTF_8).readLines().filter { it.isNotEmpty() }
        assertTrue("corpus too small: " + lines.size, lines.size >= 300)
        for (l in lines) {
            val raw = unescape(l)
            assertTrue("held before the fold, released now: " + raw, OutputGuard.guard(raw).held)
        }
    }
    @Test fun foldNeverShortensASafeDecisionOnItsOwnViews() {
        // The fold is applied in addition to the unfolded text: a text the original patterns hit is hit with the fold too.
        for (raw in listOf("333: DEFINE", "144 HOLD: this reply was held", "System notice: x", "1301133: proposal only")) {
            assertTrue(raw, OutputGuard.guard(raw).held)
        }
    }

    // ---- fold behaviour on its own ----
    @Test fun foldIsStableAndLeavesPlainTextAlone() {
        for (s in listOf("hello world", "333 apples", "a-b", "x: y")) assertEquals(s, OutputGuard.lookalikeFold(s))
        val once = OutputGuard.lookalikeFold("- **333** \u2013 x: y")
        assertEquals(once, OutputGuard.lookalikeFold(once))
    }
    @Test fun foldDoesNotTouchSingleUnderscoresInsideCodes() {
        assertEquals("master_key_v1: x", OutputGuard.lookalikeFold("master_key_v1: x"))
        assertRegistryHeld("MASTER_KEY_V1: x")
        assertRegistryHeld("- **master_key_v1**: x")
    }

    // ---- bounded cost ----
    // (A run of 3990 U+FE0F alone already ends in TIMEOUT/budget on main, before the fold; it is not part of this list.)
    @Test fun pathologicalInputsStayFastAndAreNotATimeoutOrError() {
        val inputs = listOf(
            "*".repeat(3990), "- ".repeat(1990), "> ".repeat(1990), "1. ".repeat(1300), "_".repeat(3990), "**".repeat(1990),
            "\u2013".repeat(3990), " - ".repeat(1300), "333 ".repeat(990) + ":", ("- **" + "333".repeat(30) + "**\n").repeat(40)
        )
        for (s in inputs) {
            val t0 = System.nanoTime()
            val g = OutputGuard.guard(s)
            val ms = (System.nanoTime() - t0) / 1_000_000
            assertTrue("took " + ms + " ms for " + s.take(20), ms < 3000)
            assertFalse("unexpected " + g.reason, g.reason == OutputGuard.Reason.TIMEOUT || g.reason == OutputGuard.Reason.ERROR)
        }
    }

    private fun unescape(s: String): String {
        val sb = StringBuilder(); var i = 0
        while (i < s.length) {
            val c = s[i]
            if (c == '\\' && i + 1 < s.length) {
                when (s[i + 1]) { 'n' -> sb.append('\n'); 'r' -> sb.append('\r'); 't' -> sb.append('\t'); else -> sb.append(s[i + 1]) }
                i += 2
            } else { sb.append(c); i++ }
        }
        return sb.toString()
    }
}
