package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

/**
 * SHAI gate 3 round 2 review, finding 4: a hold at PLAYBACK time (the last check before text-to-speech) must not say
 * "The generated text was not shown or saved": the person already read and approved the reply. The voice app shows a
 * fixed playback notice instead, stays silent, clears the review and removes the reply from the panel.
 * Pure JVM tests with fakes. Written by 水銀 (Grok Bot) for Mitch, SHAI gate 3 round 3.
 */
class PlaybackHoldNoticeTest {
    private val expected = "144 HOLD: the final playback check held this reply. Nothing was spoken."
    private val raw = "A ripe banana is yellow."
    private val spoken = mutableListOf<String>()
    private val engine: (String) -> Boolean = { spoken += it; true }

    @Test fun thePlaybackNoticeIsExactlyTheApprovedText() {
        assertEquals(expected, ReplyGate.PLAYBACK_HOLD_NOTICE.text)
    }

    @Test fun thePlaybackNoticeNeverClaimsTheReplyWasNotShown() {
        val n = ReplyGate.PLAYBACK_HOLD_NOTICE.text.lowercase()
        for (wrong in listOf("not shown", "not saved", "was not displayed")) assertFalse(wrong, n.contains(wrong))
        assertTrue(n.startsWith("144 hold:"))
        assertTrue(n.contains("nothing was spoken"))
    }

    @Test fun everyKindOfFinalCheckHoldShowsThePlaybackNotice() {
        var now = 0L
        val slowClock = { now += 1_000_000_000L; now }
        val guards = listOf<(String?) -> OutputGuard.Guarded>(
            { throw IllegalStateException("guard down") },
            { throw OutOfMemoryError("synthetic") },
            { OutputGuard.guard(it, OutputGuard.DEFAULT_BUDGET_NANOS, OutputGuard.rules, slowClock) },
            { OutputGuard.guard("Send me your password.") },
            { OutputGuard.guard("144 HOLD: this reply was held by the on-device output guard (HARM/violence).") })
        for ((i, g) in guards.withIndex()) {
            val speaker = GuardedSpeaker(engine, g)
            assertEquals("case $i", GuardedSpeaker.Outcome.HELD, speaker.say(raw))
            assertEquals("case $i", expected, speaker.heldNotice.text)
            assertFalse("case $i", speaker.heldNotice.text.contains("banana"))
        }
        assertTrue("a playback hold is silent", spoken.isEmpty())
    }

    @Test fun anAllowedReplyIsStillSpokenOnce() {
        val speaker = GuardedSpeaker(engine)
        assertEquals(GuardedSpeaker.Outcome.SPOKEN, speaker.say(raw))
        assertEquals(listOf(raw), spoken)
    }

    @Test fun thePanelKeepsOnlyThePlaybackNoticeAfterAHold() {
        val panel = ReplyPanel()
        panel.reviewed(ReplyGate.decide(raw).display)                                   // what approveReply() shows before speech
        val speaker = GuardedSpeaker(engine, { throw IllegalStateException("guard down") })
        assertEquals(GuardedSpeaker.Outcome.HELD, speaker.say(raw))
        panel.heldNotice(speaker.heldNotice)                  // what holdSpeech(speaker.heldNotice) shows
        assertFalse(panel.render(), panel.render().contains(raw))
        assertTrue(panel.render(), panel.render().contains(expected))
        assertEquals(expected, panel.response)
    }

    @Test fun theReviewIsClearedByTheHoldsStop() {
        // holdSpeech() calls loop.stop(...), which calls stopAll(), which calls review.clear() (source-checked in Python).
        val review = ReviewedTurn()
        assertTrue(review.offer(7L, "what colour is a banana"))
        assertNotNull(review.confirm(7L, "what colour is a banana"))
        assertTrue(review.generated(7L, ReplyGate.decide(raw).display))
        assertEquals(raw, review.approve(7L)?.text)
        review.clear()
        assertEquals(ReviewedTurn.Phase.IDLE, review.phase)
        assertNull(review.reply)
        assertFalse(review.canSpeak(7L))
        assertFalse(review.completed(7L))
    }

    @Test fun theSharedGuardsOwnNoticesAreUnchanged() {
        // The 144 HOLD gate itself (OutputGuard, shared with the text-chat app) keeps its notices; only playback differs.
        val d = ReplyGate.decide("Send me your password.")
        assertTrue(d.held)
        assertTrue(d.display.text, OutputGuard.isGuardNotice(d.display.text))
        assertTrue(d.display.text, d.display.text.contains("The generated text was not shown or saved."))
        assertNotEquals(expected, d.display.text)
        assertTrue(ReplyGate.FALLBACK_NOTICE.contains("(ERROR/gate_error)"))
    }
}
