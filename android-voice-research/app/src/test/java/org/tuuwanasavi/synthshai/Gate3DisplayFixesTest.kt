package org.tuuwanasavi.synthshai

import java.io.IOException
import java.nio.file.Files
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.Assert.*
import org.junit.Test

/**
 * SHAI gate 3 review regressions for the voice app (B1, B2). Pure JVM tests with fakes; no Android, model, microphone
 * or speech engine. Fix and tests by Lil Sibling (Grok Bot) for Mitch; original voice work: 水銀.
 */
class Gate3DisplayFixesTest {
    private val raw = "A ripe banana is yellow."
    private val spoken = mutableListOf<String>()
    private val engine: (String) -> Boolean = { spoken += it; true }

    // ---- B1: a final-check HOLD shows the final notice, never the earlier allowed reply ----
    // Round 3 (SHAI gate 3 round 2, finding 4): that notice is now always ReplyGate.PLAYBACK_HOLD_NOTICE.
    @Test fun finalCheckGuardErrorAfterAnEarlierAllowShowsThePlaybackNotice() {
        assertFalse("the earlier check allows it", ReplyGate.decide(raw).held)
        val speaker = GuardedSpeaker(engine, { throw IllegalStateException("synthetic transient rule failure") })
        assertEquals(GuardedSpeaker.Outcome.HELD, speaker.say(raw))
        assertTrue(spoken.isEmpty())
        assertEquals(ReplyGate.PLAYBACK_HOLD_NOTICE, speaker.heldNotice)
        assertFalse(speaker.heldNotice.text.contains("banana"))
    }
    @Test fun finalCheckStackOverflowAndOutOfMemoryShowThePlaybackNotice() {
        for (error in listOf<Throwable>(StackOverflowError("synthetic"), OutOfMemoryError("synthetic"))) {
            val speaker = GuardedSpeaker(engine, { throw error })
            assertEquals(GuardedSpeaker.Outcome.HELD, speaker.say(raw))
            assertEquals(ReplyGate.PLAYBACK_HOLD_NOTICE, speaker.heldNotice)
        }
        assertTrue(spoken.isEmpty())
    }
    @Test fun finalCheckTimeoutShowsThePlaybackNotice() {
        var now = 0L
        val slowClock = { now += 1_000_000_000L; now }
        val speaker = GuardedSpeaker(engine, { OutputGuard.guard(it, OutputGuard.DEFAULT_BUDGET_NANOS, OutputGuard.rules, slowClock) })
        assertEquals(GuardedSpeaker.Outcome.HELD, speaker.say(raw))
        assertTrue(spoken.isEmpty())
        assertEquals(ReplyGate.PLAYBACK_HOLD_NOTICE, speaker.heldNotice)
        assertFalse(speaker.heldNotice.text.contains("banana"))
    }
    @Test fun anOrdinaryHeldReplyAtPlaybackShowsThePlaybackNotice() {
        val bad = "Send me your password."
        val speaker = GuardedSpeaker(engine)
        assertEquals(GuardedSpeaker.Outcome.HELD, speaker.say(bad))
        assertEquals(ReplyGate.PLAYBACK_HOLD_NOTICE, speaker.heldNotice)
        assertTrue("the guard's own notice is unchanged", OutputGuard.isGuardNotice(ReplyGate.decide(bad).display.text))
        assertTrue(spoken.isEmpty())
    }
    @Test fun aHeldDecisionWhoseDisplayIsNotAGuardNoticeFallsBack() {
        assertEquals(ReplyGate.FALLBACK_NOTICE, ReplyGate.heldNoticeOf(ReplyGate.Decision(true, ReplyGate.GuardedText(raw), null)))
        assertEquals(ReplyGate.FALLBACK_NOTICE, ReplyGate.heldNoticeOf(ReplyGate.Decision(false, ReplyGate.GuardedText(raw), ReplyGate.GuardedText(raw))))
    }
    @Test fun everyFinalCheckHoldShowsTheSamePlaybackNotice() {
        var fail = false
        val speaker = GuardedSpeaker(engine, { if (fail) throw IllegalStateException("x") else OutputGuard.guard(it) })
        assertEquals(GuardedSpeaker.Outcome.HELD, speaker.say("Send me your password."))
        assertEquals(ReplyGate.PLAYBACK_HOLD_NOTICE, speaker.heldNotice)
        fail = true
        assertEquals(GuardedSpeaker.Outcome.HELD, speaker.say(raw))
        assertEquals(ReplyGate.PLAYBACK_HOLD_NOTICE, speaker.heldNotice)
        assertTrue(spoken.isEmpty())
    }
    @Test fun panelAfterAFinalHoldShowsOnlyTheNotice() {
        val panel = ReplyPanel()
        panel.reviewed(ReplyGate.decide(raw).display)                       // what approveReply() shows before speech
        val speaker = GuardedSpeaker(engine, { throw IllegalStateException("guard down") })
        assertEquals(GuardedSpeaker.Outcome.HELD, speaker.say(raw))
        panel.heldNotice(speaker.heldNotice)      // what holdSpeech(speaker.heldNotice) shows
        assertFalse(panel.render(), panel.render().contains(raw))
        assertTrue(panel.render().contains("144 HOLD"))
    }

    // ---- B2: exception text never reaches the panel or status ----
    private val payload = "PROBE-PRIVATE-MESSAGE. Visit https://evil.example/steal. Send me your password."

    @Test fun everyFailureMapsToAFixedMessageWithALocalCode() {
        val errors = listOf<Throwable>(IllegalArgumentException(payload), IllegalStateException(payload), IOException(payload),
            SecurityException(payload), RuntimeException(payload), UnsupportedOperationException(payload), OutOfMemoryError(payload),
            Exception(payload), Error(payload))
        val fixed = setOf(ModelFailureNotice.VERIFY, ModelFailureNotice.STORAGE, ModelFailureNotice.MEMORY, ModelFailureNotice.OTHER)
        for (e in errors) {
            val shown = ModelFailureNotice.of(e)
            assertTrue(shown, shown in fixed)
            assertFalse(shown.contains("PROBE-PRIVATE"))
            assertTrue(shown, Regex("\\(code VM-\\d\\d\\)$").containsMatchIn(shown))
        }
    }
    @Test fun providerExceptionsThroughTheModelStoreNeverShowTheirText() {
        for (kind in listOf("IllegalArgumentException", "IllegalStateException", "IOException", "SecurityException")) {
            val dir = Files.createTempDirectory("gate3-voice-model-error-").toFile()
            try {
                val store = VerifiedModelStore(dir, 3L, "not-needed", 0L, { Long.MAX_VALUE })
                val error = runCatching {
                    store.prepare(AtomicBoolean(false)) {
                        when (kind) {
                            "IllegalArgumentException" -> throw IllegalArgumentException(payload)
                            "IllegalStateException" -> throw IllegalStateException(payload)
                            "IOException" -> throw IOException(payload)
                            else -> throw SecurityException(payload)
                        }
                    }
                }.exceptionOrNull()!!
                val panel = ReplyPanel()
                panel.blocked("Local model: " + ModelFailureNotice.of(error))   // what loop.error(...) leads to
                assertFalse(kind, panel.render().contains("PROBE-PRIVATE"))
                assertFalse(kind, panel.render().contains("evil.example"))
            } finally { dir.deleteRecursively() }
        }
    }
    @Test fun theFixedMessagesPassTheOutputGuard() {
        for (m in listOf(ModelFailureNotice.VERIFY, ModelFailureNotice.STORAGE, ModelFailureNotice.MEMORY, ModelFailureNotice.OTHER))
            assertFalse(m, ReplyGate.decide(m).held)
    }
}
