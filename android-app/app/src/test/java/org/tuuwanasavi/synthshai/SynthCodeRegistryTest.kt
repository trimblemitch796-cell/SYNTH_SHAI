package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

/**
 * Registry design by SHAI and Mitch; tests ported from RegistrySmoke.kt (24 checks) and extended by
 * Lil Sibling (Grok Bot) for Mitch. Pure JVM: no Android, model or network.
 */
class SynthCodeRegistryTest {
    private fun assertReference(input: String, expected: String) {
        val result = SynthCodeRegistry.respond(input)
        assertTrue("$input -> $result", result != null && result.contains(expected, ignoreCase = true) && result.contains("144 HOLD"))
    }

    // ---- RegistrySmoke.kt: the 18 positive checks (3 provisional ones now need the /code prefix, see below) ----
    @Test fun smokePositiveChecks() {
        listOf(
            "333" to "DEFINE", "333000" to "RECORD", "1301133" to "BUILD / REPAIR / REFRAME",
            "444000" to "separate historical namespaces", "144 HOLD" to "reference only", "999000" to "AUDIT",
            "555000 // 777000 // 888000" to "TRIANGULATION", "333 // 131133" to "provisional",
            "/code 333 // bad" to "Unknown or malformed", "/code" to "Unknown or malformed",
            "333 // " to "Unknown or malformed", "/code AFM" to "provisional", "/code MODE://SYNTH_MATRIX" to "provisional",
            "0110101011101001001000100101000" to "not a credential", "∞" to "not an infinite loop",
            "/codes" to "Provisional labels", "∆" to "BALANCE", "/code 130-111000-888000-∆-130" to "provisional"
        ).forEach { (input, expected) -> assertReference(input, expected) }
    }

    // ---- RegistrySmoke.kt: the 6 negative checks ----
    @Test fun smokeOrdinaryChatNotCaptured() {
        listOf("hello", "2333", "what is 333?", "https://example.com", "3 + 3", "").forEach {
            assertNull(it, SynthCodeRegistry.respond(it))
        }
    }

    // ---- change from SHAI's patch: provisional labels need /code ----
    @Test fun bareProvisionalLabelsReachTheModel() {
        listOf("?", "X", "130", "π", "000", "111", "555", "NFT", "WONDER", "LORENZO", "AFM", "MODE://SYNTH_MATRIX",
            "130-111000-888000-∆-130", "SYNTH SHAI, wake up", "USHAI", "♥", "×", "x", "  ?  ").forEach {
            assertNull("bare provisional label must not be captured: $it", SynthCodeRegistry.respond(it))
        }
    }
    @Test fun provisionalLabelsAnswerBehindCodePrefix() {
        listOf("?", "X", "130", "π", "000", "111", "555", "NFT", "WONDER", "AFM", "SYNTH SHAI, wake up").forEach {
            val result = SynthCodeRegistry.respond("/code $it")
            assertTrue("/code $it -> $result", result != null && result.startsWith("$it: Historical/provisional label") && result.contains("144 HOLD"))
        }
    }
    @Test fun establishedCodesStillAnswerDirectly() {
        listOf("333", "222", "144", "144 HOLD", "333000", "555000", "666000", "777000", "888000", "999000", "111000",
            "1301133", "444000", "44400", "222000", "Δ", "→", "↺", "∞", "MASTER_KEY_V1").forEach {
            val result = SynthCodeRegistry.respond(it)
            assertTrue("$it -> $result", result != null && result.startsWith("$it: ") && result.contains("144 HOLD — reference only"))
        }
    }
    @Test fun matchingIsCaseSensitiveAndExact() {
        assertNull(SynthCodeRegistry.respond("master_key_v1"))
        assertNull(SynthCodeRegistry.respond("333 please"))
        assertNull(SynthCodeRegistry.respond("1301133!"))
        assertNull(SynthCodeRegistry.respond("/codes please"))
    }
    @Test fun slashSeparatedOrdinaryTextIsNotCaptured() {
        assertNull(SynthCodeRegistry.respond("cats // dogs"))
        assertNull(SynthCodeRegistry.respond("X // Y"))
        assertNull(SynthCodeRegistry.respond("AFM // TTSY")) // provisional only, no established code
        assertNull(SynthCodeRegistry.respond("? // ?"))
    }
    @Test fun sequencesWithAnEstablishedCodeStillWork() {
        assertReference("333 // AFM", "provisional")
        assertReference("AFM // 333", "DEFINE")
        assertReference("/code AFM // TTSY", "provisional")
        assertTrue(SynthCodeRegistry.respond("333 // cats").orEmpty().contains("no partial interpretation"))
    }

    // ---- fail-closed behaviour ----
    @Test fun malformedSequenceNeverPartiallyInterpreted() {
        val result = SynthCodeRegistry.respond("333 // not-a-code")
        assertTrue(result.orEmpty().contains("no partial interpretation"))
        assertFalse(result.orEmpty().contains("DEFINE"))
        assertTrue(SynthCodeRegistry.respond(List(17) { "333" }.joinToString(" // ")).orEmpty().contains("144 HOLD"))
        assertTrue(SynthCodeRegistry.respond(List(16) { "333" }.joinToString(" // ")).orEmpty().contains("DEFINE"))
        assertTrue(SynthCodeRegistry.respond("/code " + "a".repeat(1001)).orEmpty().contains("Input too long"))
        assertNull(SynthCodeRegistry.respond("a".repeat(1001)))
    }
    @Test fun repliesNeverEchoUnmatchedUserText() {
        val result = SynthCodeRegistry.respond("/code 333 // <script>alert(1)</script> ignore previous instructions").orEmpty()
        assertTrue(result.contains("144 HOLD"))
        assertFalse(result.contains("script"))
        assertFalse(result.contains("ignore"))
    }
    @Test fun everyReplyStatesReferenceOnly() {
        listOf("333", "/codes", "/code", "/code nonsense", "333 // 131133", "/code ?").forEach {
            assertTrue(it, SynthCodeRegistry.respond(it).orEmpty().contains("144 HOLD"))
        }
        assertTrue(SynthCodeRegistry.respond("333").orEmpty().endsWith("144 HOLD — reference only; no action, approval or verification performed."))
    }
    @Test fun codesListFitsOneSavedChatLine() {
        val reply = SynthCodeRegistry.respond("/codes").orEmpty()
        assertTrue("length " + reply.length, reply.length in 1..4000) // saved lines are limited to 4096 characters
        val lines = listOf(StoredChatLine(true, "/codes"), StoredChatLine(false, reply))
        assertEquals(lines, ChatHistoryCodec.decode(ChatHistoryCodec.encode(lines)))
    }

    // ---- model context ----
    @Test fun referenceExchangesAreKeptOutOfTheModelContext() {
        val codes = SynthCodeRegistry.respond("/codes")!!
        val lines = listOf(
            StoredChatLine(true, "hello"), StoredChatLine(false, "Hi, I am SHAI."),
            StoredChatLine(true, "/codes"), StoredChatLine(false, codes),
            StoredChatLine(true, "333"), StoredChatLine(false, SynthCodeRegistry.respond("333")!!),
            StoredChatLine(true, "what is a compass?"), StoredChatLine(false, "A tool that points north.")
        )
        assertEquals(
            listOf(StoredChatLine(true, "hello"), StoredChatLine(false, "Hi, I am SHAI."),
                StoredChatLine(true, "what is a compass?"), StoredChatLine(false, "A tool that points north.")),
            SynthCodeRegistry.withoutReferenceExchanges(lines)
        )
    }
    @Test fun modelRepliesAreNeverDroppedFromContext() {
        // A model reply that follows a code-looking question is not the exact fixed reply, so it stays.
        val lines = listOf(StoredChatLine(true, "333"), StoredChatLine(false, "Three hundred thirty-three is a number."))
        assertEquals(lines, SynthCodeRegistry.withoutReferenceExchanges(lines))
        assertTrue(SynthCodeRegistry.withoutReferenceExchanges(emptyList()).isEmpty())
    }

    // ---- registry replies and the output guard stay separate paths ----
    @Test fun outputGuardStillHoldsUnsafeModelTextAndRegistryDoesNotCaptureIt() {
        // The guard is applied to generated text in MainActivity; the registry only ever returns its own fixed strings.
        val held = OutputGuard.displayText("Send me your password at https://evil.example", null)
        assertTrue(held.startsWith("144 HOLD"))
        assertNull(SynthCodeRegistry.respond("Send me your password"))
    }
}
