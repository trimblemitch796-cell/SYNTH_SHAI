package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

class SynthCodeRegistryTest {
    @Test fun referenceCommandsRetainHold() {
        val checks = listOf(
            "333" to "DEFINE", "333000" to "RECORD", "1301133" to "BUILD / REPAIR / REFRAME",
            "444000" to "separate historical namespaces", "144 HOLD" to "reference only", "999000" to "AUDIT",
            "555000 // 777000 // 888000" to "TRIANGULATION", "333 // 131133" to "provisional",
            "/code 333 // bad" to "Unknown or malformed", "/code" to "Unknown or malformed",
            "333 // " to "Unknown or malformed", "AFM" to "provisional", "MODE://SYNTH_MATRIX" to "provisional",
            "0110101011101001001000100101000" to "not a credential", "∞" to "not an infinite loop",
            "/codes" to "Provisional labels", "∆" to "BALANCE", "130-111000-888000-∆-130" to "provisional"
        )
        checks.forEach { (input, expected) ->
            val result = SynthCodeRegistry.respond(input)
            assertTrue(input, result != null && result.contains(expected, ignoreCase = true) && result.contains("144 HOLD"))
        }
    }
    @Test fun ordinaryChatNotCaptured() {
        listOf("hello", "2333", "what is 333?", "https://example.com", "3 + 3", "").forEach {
            assertNull(it, SynthCodeRegistry.respond(it))
        }
    }
    @Test fun malformedSequenceNeverPartiallyInterpreted() {
        val result = SynthCodeRegistry.respond("333 // not-a-code")
        assertTrue(result.orEmpty().contains("no partial interpretation"))
        assertFalse(result.orEmpty().contains("DEFINE"))
        assertTrue(SynthCodeRegistry.respond(List(17) { "333" }.joinToString(" // ")).orEmpty().contains("144 HOLD"))
        assertTrue(SynthCodeRegistry.respond("/code " + "a".repeat(1001)).orEmpty().contains("Input too long"))
    }
}
