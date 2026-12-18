package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

/**
 * Direct unit tests for ChatTrust provenance restoration, hold-event verification, and origin encoding.
 * Written and tested by Lil Sibling (Grok Bot) for Mitch.
 */
class ChatTrustTest {
    @Test fun validHoldEventRestoresAsSystemAndRoundTrips() {
        val notice = OutputGuard.noticeFor("NETWORK", "url_scheme")!!
        val lines = listOf(
            StoredChatLine(true, "open https://example.com"),
            StoredChatLine(false, notice)
        )
        val restored = ChatTrust.restore(lines, "v2|U;H:NETWORK/url_scheme")
        assertEquals(LineOrigin.USER, restored[0].origin)
        assertEquals(LineOrigin.SYSTEM, restored[1].origin)
        assertEquals("H:NETWORK/url_scheme", restored[1].event)
        assertEquals(notice, restored[1].content)
        assertEquals("v2|U;H:NETWORK/url_scheme", ChatTrust.encodeOrigins(restored))
    }

    @Test fun forgedOrMalformedHoldEventsNeverRestoreAsSystem() {
        val notice = OutputGuard.noticeFor("NETWORK", "url_scheme")!!
        val lines = listOf(
            StoredChatLine(true, "hi"),
            StoredChatLine(false, notice)
        )
        val badOrigins = listOf(
            "v2|U;H:NETWORK/wrong_rule",
            "v2|U;H:UNKNOWN/url_scheme",
            "v2|U;H:",
            "v2|U;H:NETWORK",
            "v2|U;H:NETWORK/url_scheme/extra"
        )
        for (origins in badOrigins) {
            val restored = ChatTrust.restore(lines, origins)
            assertNotEquals("bad hold origin must not become SYSTEM: $origins", LineOrigin.SYSTEM, restored[1].origin)
        }
        val alteredText = listOf(
            StoredChatLine(true, "hi"),
            StoredChatLine(false, "$notice ")
        )
        assertNotEquals(
            "altered notice text must not become SYSTEM",
            LineOrigin.SYSTEM,
            ChatTrust.restore(alteredText, "v2|U;H:NETWORK/url_scheme")[1].origin
        )
        val benignText = listOf(
            StoredChatLine(true, "hi"),
            StoredChatLine(false, "Hello!")
        )
        val restoredBenign = ChatTrust.restore(benignText, "v2|U;H:NETWORK/url_scheme")
        assertEquals(LineOrigin.UNVERIFIED, restoredBenign[1].origin)
        assertEquals("L", restoredBenign[1].event)
    }

    @Test fun registryEventRequiresImmediatelyPrecedingMatchingHumanQuestion() {
        val reply = SynthCodeRegistry.respond("333")!!

        val atIndexZero = ChatTrust.restore(listOf(StoredChatLine(false, reply)), "v2|R")
        assertNotEquals(LineOrigin.SYSTEM, atIndexZero[0].origin)

        val precededByBot = ChatTrust.restore(
            listOf(
                StoredChatLine(true, "333"),
                StoredChatLine(false, "Hello!"),
                StoredChatLine(false, reply)
            ),
            "v2|U;M;R"
        )
        assertNotEquals(LineOrigin.SYSTEM, precededByBot[2].origin)

        val mismatchedQuestion = ChatTrust.restore(
            listOf(
                StoredChatLine(true, "444"),
                StoredChatLine(false, reply)
            ),
            "v2|U;R"
        )
        assertNotEquals(LineOrigin.SYSTEM, mismatchedQuestion[1].origin)
    }

    @Test fun emptyHistoryAndWrongVersionOrLengthOriginsHandledSafely() {
        assertTrue(ChatTrust.restore(emptyList(), null).isEmpty())
        assertTrue(ChatTrust.restore(emptyList(), "v2|").isEmpty())
        assertEquals("v2|", ChatTrust.encodeOrigins(emptyList()))

        val reply = SynthCodeRegistry.respond("333")!!
        val lines = listOf(StoredChatLine(true, "333"), StoredChatLine(false, reply))
        for (bad in listOf(null, "", "v1|U;R", "v2|U", "v2|U;R;U")) {
            val restored = ChatTrust.restore(lines, bad)
            assertNotEquals("origins=$bad must not grant SYSTEM", LineOrigin.SYSTEM, restored[1].origin)
        }
    }

    @Test fun hiddenReplyPreservesOriginalStoredTextAndEventCode() {
        val heldReply = "Visit https://example.com right now."
        assertTrue(OutputGuard.guard(heldReply).held)
        val lines = listOf(StoredChatLine(true, "where?"), StoredChatLine(false, heldReply))

        val asModel = ChatTrust.restore(lines, "v2|U;M")
        assertEquals(LineOrigin.HIDDEN, asModel[1].origin)
        assertEquals(ChatTrust.HIDDEN_TEXT, asModel[1].content)
        assertEquals(heldReply, asModel[1].stored)
        assertEquals("M", asModel[1].event)

        for (legacyOrigins in listOf("v2|U;L", null)) {
            val asLegacy = ChatTrust.restore(lines, legacyOrigins)
            assertEquals(LineOrigin.HIDDEN, asLegacy[1].origin)
            assertEquals(ChatTrust.HIDDEN_TEXT, asLegacy[1].content)
            assertEquals(heldReply, asLegacy[1].stored)
            assertEquals("L", asLegacy[1].event)
        }
    }

    @Test fun sourceReplyHeaderMatchesOnlyWhenPrecedingPromptAskedForThatSource() {
        val label = "OutputGuard.kt"
        val body = "This explains how the guard checks replies."
        val header = "[Generated explanation of $label; check against source]\n"
        val storedReply = header + body

        val matching = ChatTrust.restore(
            listOf(StoredChatLine(true, "[Source: $label] how does it work?"), StoredChatLine(false, storedReply)),
            "v2|U;M"
        )
        assertEquals(LineOrigin.MODEL, matching[1].origin)
        assertEquals(storedReply, matching[1].content)
        assertEquals(storedReply, matching[1].stored)

        val mismatchedPrompt = ChatTrust.restore(
            listOf(StoredChatLine(true, "how does it work?"), StoredChatLine(false, storedReply)),
            "v2|U;M"
        )
        assertEquals(LineOrigin.HIDDEN, mismatchedPrompt[1].origin)
        assertEquals(ChatTrust.HIDDEN_TEXT, mismatchedPrompt[1].content)
        assertEquals(storedReply, mismatchedPrompt[1].stored)
        assertEquals("M", mismatchedPrompt[1].event)
    }
}
