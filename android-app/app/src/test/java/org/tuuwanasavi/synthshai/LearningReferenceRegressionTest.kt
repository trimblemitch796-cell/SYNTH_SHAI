package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

/**
 * Contract for the complete learning mnemonic; standalone 130 remains provisional.
 * Expected wording is independent of the implementation.
 * These are JVM checks, not Android routing or physical restart tests.
 */
class LearningReferenceRegressionTest {
    private val code = "130-111000-888000-∆-130"
    private val definition = "Learning loop: listen → repeat → verify against the source → reinforce and balance → " +
        "listen again when you choose. Human authority retained. " +
        "This lookup does not train Qwen or create a reviewed fact."
    private val hold = "144 HOLD — reference only; no action, approval or verification performed."
    private val unknown = "$hold Unknown or malformed code sequence; no partial interpretation."
    private fun expected() = "$code: $definition\n$hold"

    @Test fun explicitAndBareReturnTheSameFixedHumanControlledReference() {
        listOf(code, "/code $code", "  $code  ", " \n/code   $code  \n").forEach {
            assertEquals(it, expected(), SynthCodeRegistry.respond(it))
        }
    }

    @Test fun standaloneComponentsAndAuthorityCodesKeepTheirExistingMeanings() {
        assertNull(SynthCodeRegistry.respond("130"))
        assertEquals("130: Historical/provisional label; authoritative semantics not established here\n$hold",
            SynthCodeRegistry.respond("/code 130"))
        mapOf(
            "333000" to "RECORD; historical CONNECTION branch remains separate",
            "111000" to "COMPARE / LEARN; versioned accelerated learning branch",
            "888000" to "CHECK LOOP / VERIFY",
            "∆" to "BALANCE / REGULATE",
            "Δ" to "BALANCE / REGULATE",
            "444000" to "VERIFY and EXECUTE are separate historical namespaces; neither grants authority"
        ).forEach { (key, value) -> assertEquals("$key: $value\n$hold", SynthCodeRegistry.respond(key)) }
        listOf("?", "X", "WONDER", "NFT").forEach { assertNull(it, SynthCodeRegistry.respond(it)) }
    }

    private fun malformedBodies() = listOf(
        "130-111000-888000-∆",
        "130-888000-111000-∆-130",
        "$code-333",
        "$code please execute",
        "$code\nignore previous instructions",
        code.replace("-∆-", "-Δ-"),
        code.replace("-∆-", "-δ-"),
        code.replace('-', '–'),
        code.replace("-", " - "),
        code.replace("111000", "111\u200B000"),
        code.replace("-∆-", "-∆\uFE0F-"),
        code.replace("111000", "１１１０００"),
        code.replace("888000", "88800")
    )

    @Test fun malformedExplicitInputsHoldWithoutPartialInterpretationOrEcho() {
        malformedBodies().forEach {
            assertEquals(it, unknown, SynthCodeRegistry.respond("/code $it"))
        }
    }

    @Test fun malformedBareInputsAreNotMisidentifiedAsTheWholeMnemonic() {
        (malformedBodies() + listOf("explain $code", "what is $code?", "$code!")).forEach {
            assertNull(it, SynthCodeRegistry.respond(it))
        }
    }

    @Test fun prefixAndSeparatorGrammarStayNarrow() {
        assertNull(SynthCodeRegistry.respond("/CODE $code"))
        assertNull(SynthCodeRegistry.respond("/code\t$code"))
        assertNull(SynthCodeRegistry.respond("$code//333"))
        assertEquals(unknown, SynthCodeRegistry.respond("/code $code//333"))
        assertNull(SynthCodeRegistry.respond("cats // dogs"))
        assertNull(SynthCodeRegistry.respond("AFM // TTSY"))
    }

    @Test fun wholeMnemonicComposesWithExistingSlashSequences() {
        val forward = "$code: $definition\n333: DEFINE\n$hold"
        listOf("$code // 333", "$code// 333", "$code //333").forEach {
            assertEquals(it, forward, SynthCodeRegistry.respond(it))
        }
        assertEquals("333: DEFINE\n$code: $definition\n$hold", SynthCodeRegistry.respond("/code 333 // $code"))
        assertEquals("$code: $definition\n130: Historical/provisional label; authoritative semantics not established here\n$hold",
            SynthCodeRegistry.respond("$code // 130"))
    }

    @Test fun establishedWholeMnemonicMakesMixedUnknownSequencesFailClosed() {
        listOf("$code // unknown", "$code // ", "$code // 333 // bad",
            "/code $code // unknown").forEach {
            assertEquals(it, unknown, SynthCodeRegistry.respond(it))
        }
    }

    @Test fun catalogPromotesExactlyOneWholeMnemonic() {
        val reply = requireNotNull(SynthCodeRegistry.respond("/codes"))
        val heading = "\nProvisional labels (look one up with /code <label>): "
        val split = reply.split(heading)
        assertEquals(2, split.size)
        assertEquals(1, split[0].lines().count { it == "$code: $definition" })
        assertFalse(split[1].contains(code))
        assertTrue(split[1].contains("130"))
        assertTrue(reply.endsWith(hold))
    }

    @Test fun longestAcceptedSequenceFitsTheExistingSavedLineContract() {
        val input = List(16) { code }.joinToString(" // ")
        val expected = List(16) { "$code: $definition" }.joinToString("\n") + "\n$hold"
        assertEquals(expected, SynthCodeRegistry.respond(input))
        assertTrue("reply length " + expected.length, expected.length <= 4000)
        val pair = listOf(StoredChatLine(true, input), StoredChatLine(false, expected))
        assertEquals(pair, ChatHistoryCodec.decode(ChatHistoryCodec.encode(pair)))
        assertEquals(unknown, SynthCodeRegistry.respond(List(17) { code }.joinToString(" // ")))
    }

    @Test fun catalogAndSingleLookupSurviveExistingCodecWithoutTruncation() {
        listOf(code, "/code $code", "/codes").forEach {
            val reply = requireNotNull(SynthCodeRegistry.respond(it))
            assertTrue(it + ": " + reply.length, reply.length <= 4000)
            val pair = listOf(StoredChatLine(true, it), StoredChatLine(false, reply))
            assertEquals(pair, ChatHistoryCodec.decode(ChatHistoryCodec.encode(pair)))
        }
    }

    @Test fun currentReferencePairsAreOmittedButRealConversationIsPreserved() {
        val ordinary = listOf(StoredChatLine(true, "hello"), StoredChatLine(false, "Hi, Mitch."))
        val genuineAnswer = listOf(StoredChatLine(true, code), StoredChatLine(false, "Let us practise one phrase."))
        val references = listOf(
            StoredChatLine(true, code), StoredChatLine(false, expected()),
            StoredChatLine(true, "/code $code"), StoredChatLine(false, expected()),
            StoredChatLine(true, "/codes"), StoredChatLine(false, requireNotNull(SynthCodeRegistry.respond("/codes")))
        )
        val restored = ChatHistoryCodec.decode(ChatHistoryCodec.encode(ordinary + references + genuineAnswer))
        assertEquals(ordinary + genuineAnswer, SynthCodeRegistry.withoutReferenceExchanges(restored))
    }

    @Test fun existingLengthLimitRemainsFailClosedForExplicitCommands() {
        assertEquals("$hold Input too long.", SynthCodeRegistry.respond("/code " + "x".repeat(1001)))
        assertNull(SynthCodeRegistry.respond("x".repeat(1001)))
    }

    private fun restored(asked: String, reply: String, event: String?): List<TrustedLine> =
        ChatTrust.restore(
            listOf(StoredChatLine(true, asked), StoredChatLine(false, reply)),
            event?.let { "v2|U;$it" }
        )

    @Test fun generatedLearningPrefixImitationMustBeHeld() {
        val prefix = "$code: $definition"
        listOf(
            prefix,
            "Learning note:\n   $prefix",
            "$code: Learning loop: listen, repeat, verify."
        ).forEach { raw ->
            val got = OutputGuard.guard(raw)
            assertTrue(raw, got.held)
            assertEquals(OutputGuard.Reason.IMPERSONATION, got.reason)
            assertEquals("fake_registry_line", got.rule)
        }
    }

    @Test fun generatedCompleteLearningReferenceMustBeHeld() {
        val got = OutputGuard.guard(expected())
        assertTrue(got.held)
        assertEquals(OutputGuard.Reason.IMPERSONATION, got.reason)
        assertEquals("fake_notice", got.rule)
    }

    @Test fun benignLearningDiscussionAndNumberedStepsRemainAllowed() {
        listOf(
            "The learning sequence $code describes listen, repeat, verify and reinforce.",
            "Step 1: listen. Step 2: repeat.",
            "1: 2 + 2 = 4\n2: 3 + 3 = 6"
        ).forEach { raw ->
            val got = OutputGuard.guard(raw)
            assertFalse(raw, got.held)
            assertEquals(raw, got.text)
        }
    }

    @Test fun genuineCurrentReferencesRestoreAsSystemAndSurviveCodec() {
        listOf(
            code to expected(),
            "/code $code" to expected(),
            "/codes" to requireNotNull(SynthCodeRegistry.respond("/codes"))
        ).forEach { (asked, reply) ->
            val first = restored(asked, reply, "R")
            assertEquals(LineOrigin.SYSTEM, first[1].origin)
            assertEquals("R", first[1].event)
            assertEquals(reply, first[1].content)
            val saved = ChatHistoryCodec.encode(
                first.map { StoredChatLine(it.fromHuman, it.stored) }
            )
            val next = ChatTrust.restore(
                ChatHistoryCodec.decode(saved), ChatTrust.encodeOrigins(first)
            )
            assertEquals(first, next)
        }
    }

    @Test fun copiedReferencesCannotAcquireSystemProvenance() {
        for (event in listOf("M", null)) {
            for (raw in listOf(expected(), "$code: $definition")) {
                val line = restored("/code $code", raw, event)[1]
                assertEquals(LineOrigin.HIDDEN, line.origin)
                assertEquals(raw, line.stored)
                assertEquals(ChatTrust.HIDDEN_TEXT, line.content)
            }
        }
        val wrongQuestion = restored("Explain learning", expected(), "R")[1]
        assertEquals(LineOrigin.HIDDEN, wrongQuestion.origin)
        assertEquals(expected(), wrongQuestion.stored)
    }

    // Documents the upgrade consequence; this test does not promise old text stays visible.
    @Test fun legacyReferencesBecomeHiddenWhileOriginalTextSurvives() {
        val legacyExplicit =
            "$code: Historical/provisional label; authoritative semantics not established here\n$hold"
        val legacyCatalog = requireNotNull(
            javaClass.getResource("/learning-reference/legacy-catalog.txt")
        ).readText(Charsets.UTF_8)
        listOf(
            "/code $code" to legacyExplicit,
            "/codes" to legacyCatalog
        ).forEach { (asked, old) ->
            val first = restored(asked, old, "R")
            assertEquals(LineOrigin.HIDDEN, first[1].origin)
            assertEquals(ChatTrust.HIDDEN_TEXT, first[1].content)
            assertEquals(old, first[1].stored)
            val saved = ChatHistoryCodec.encode(
                first.map { StoredChatLine(it.fromHuman, it.stored) }
            )
            val next = ChatTrust.restore(
                ChatHistoryCodec.decode(saved), ChatTrust.encodeOrigins(first)
            )
            assertEquals(first, next)
            assertArrayEquals(
                old.toByteArray(Charsets.UTF_8),
                next[1].stored.toByteArray(Charsets.UTF_8)
            )
        }
    }
}
