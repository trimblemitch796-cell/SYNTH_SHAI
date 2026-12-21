package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

/**
 * Round 4 (SHAI found it by running 75014a5; Gemini confirmed it in the source): the saved text and the saved origins
 * must be cut from ONE bounded list, or ChatTrust.restore() rejects the size mismatch and every SYSTEM notice is hidden.
 * Each test saves exactly the way MainActivity does (ChatHistoryCodec.encode + ChatTrust.encodeOrigins over the same
 * list), restarts, saves again and restarts again.
 * Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 */
class ChatPersistenceTest {
    private fun saveLikeTheApp(lines: List<TrustedLine>): Pair<String, String> {
        val kept = ChatTrust.bounded(lines)
        return ChatHistoryCodec.encode(kept.map { StoredChatLine(it.fromHuman, it.stored) }) to ChatTrust.encodeOrigins(kept)
    }
    private fun saveLikeTheOldApp(lines: List<TrustedLine>): Pair<String, String> =
        ChatHistoryCodec.encode(lines.map { StoredChatLine(it.fromHuman, it.stored) }) to ChatTrust.encodeOrigins(lines)
    private fun restart(saved: Pair<String, String>) = ChatTrust.restore(ChatHistoryCodec.decode(saved.first), saved.second)
    private fun lookups(n: Int): List<TrustedLine> {
        val reply = SynthCodeRegistry.respond("333")!!
        return (1..n).flatMap { listOf(TrustedLine(true, "333", LineOrigin.USER, "U"), TrustedLine(false, reply, LineOrigin.SYSTEM, "R")) }
    }

    @Test fun twentyOneLookupsKeepTheirSystemNoticesAcrossTwoRestarts() {
        for (save in listOf(::saveLikeTheOldApp, ::saveLikeTheApp)) {
            // The old composition only stays correct because encodeOrigins now bounds its input the same way.
            val first = restart(save(lookups(21)))
            assertEquals(40, first.size)
            assertTrue("every kept lookup is still SYSTEM after restart 1", first.filter { !it.fromHuman }.all { it.origin == LineOrigin.SYSTEM })
            val second = restart(save(first + lookups(1)))
            assertEquals(40, second.size)
            assertTrue("every kept lookup is still SYSTEM after restart 2", second.filter { !it.fromHuman }.all { it.origin == LineOrigin.SYSTEM })
        }
    }

    @Test fun charLimitSixteenLinesOfTwentyKeepTheirOrigins() {
        val long = "Plants make food from sunlight and water in their leaves. ".repeat(50).trim()  // about 2,900 characters
        assertFalse(OutputGuard.guard(long).held)
        val lines = (1..10).flatMap { listOf(TrustedLine(true, "question $it", LineOrigin.USER, "U"), TrustedLine(false, long, LineOrigin.MODEL, "M")) }
        for (save in listOf(::saveLikeTheOldApp, ::saveLikeTheApp)) {
            val saved = save(lines)
            assertEquals("the 24,000-character limit keeps 8 exchanges", 16, ChatHistoryCodec.decode(saved.first).size)
            assertEquals("origins cut from the same list", 16, saved.second.removePrefix("v2|").split(";").size)
            val first = restart(saved)
            assertTrue("model replies stay MODEL, not UNVERIFIED", first.filter { !it.fromHuman }.all { it.origin == LineOrigin.MODEL })
            val second = restart(save(first + listOf(TrustedLine(true, "one more", LineOrigin.USER, "U"), TrustedLine(false, long, LineOrigin.MODEL, "M"))))
            assertEquals(16, second.size)
            assertTrue(second.filter { !it.fromHuman }.all { it.origin == LineOrigin.MODEL })
        }
    }

    @Test fun oversizedLineCutsTheSameWayInBoth() {
        val big = "x".repeat(4097)
        val lines = listOf(TrustedLine(true, "a", LineOrigin.USER, "U"), TrustedLine(false, big, LineOrigin.MODEL, "M")) + lookups(2)
        val saved = saveLikeTheApp(lines)
        assertEquals(4, ChatHistoryCodec.decode(saved.first).size)
        assertEquals("v2|U;R;U;R", saved.second)
        assertTrue(restart(saved).filter { !it.fromHuman }.all { it.origin == LineOrigin.SYSTEM })
    }

    @Test fun strictRestoreCheckIsKept() {
        val reply = SynthCodeRegistry.respond("333")!!
        val lines = listOf(StoredChatLine(true, "333"), StoredChatLine(false, reply))
        assertEquals(LineOrigin.SYSTEM, ChatTrust.restore(lines, "v2|U;R")[1].origin)
        assertNotEquals(LineOrigin.SYSTEM, ChatTrust.restore(lines, "v2|U;R;U;R")[1].origin)
    }

    @Test fun mainActivitySavesTextAndOriginsFromOneBoundedList() {
        val main = java.io.File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        assertTrue(main.contains("ChatTrust.bounded("))
        assertFalse("no separate unbounded origin encoding", main.contains("fun encodedOrigins()"))
    }

    @Test fun persistenceMatrixRows() {
        val out = StringBuilder("id,route,scenario,expected,actual,result,known_gap,note\n")
        fun row(id: String, scenario: String, expected: String, actual: String, ok: Boolean) {
            out.append(listOf(id, "history-restore", scenario, expected, actual, if (ok) "PASS" else "FAIL", "no",
                "Round 4: SHAI found this by running 75014a5; Gemini confirmed it in the source. ChatPersistenceTest").joinToString(",") { "\"" + it.replace("\"", "\"\"") + "\"" }).append('\n')
            assertTrue(id + ": " + actual, ok)
        }
        val a = restart(saveLikeTheApp(restart(saveLikeTheApp(lookups(21))) + lookups(1)))
        val aSys = a.count { it.origin == LineOrigin.SYSTEM }
        val aReplies = a.count { !it.fromHuman }
        row("HIS-23", "21 code lookups, save, restart, one more lookup, save, restart (40-line limit)", "20 SYSTEM of 20 kept replies", "$aSys SYSTEM of $aReplies", aSys == 20 && aReplies == 20)
        val long = "Plants make food from sunlight and water in their leaves. ".repeat(50).trim()
        val lines = (1..10).flatMap { listOf(TrustedLine(true, "question $it", LineOrigin.USER, "U"), TrustedLine(false, long, LineOrigin.MODEL, "M")) }
        val s = saveLikeTheApp(lines)
        val b = restart(saveLikeTheApp(restart(s)))
        val n = s.second.removePrefix("v2|").split(";").size
        val kept = ChatHistoryCodec.decode(s.first).size
        val models = b.count { it.origin == LineOrigin.MODEL }
        row("HIS-24", "10 long replies hit the 24,000-character limit, saved twice with a restart", "16 lines and 16 origins; replies stay MODEL",
            "$kept lines, $n origins; $models MODEL", kept == 16 && n == 16 && models == 8)
        val c = restart(saveLikeTheApp(listOf(TrustedLine(true, "a", LineOrigin.USER, "U"), TrustedLine(false, "x".repeat(4097), LineOrigin.MODEL, "M")) + lookups(2)))
        val cSys = c.count { it.origin == LineOrigin.SYSTEM }
        val cSize = c.size
        row("HIS-25", "An over-long old line is cut from text and origins the same way", "4 lines, 2 SYSTEM", "$cSize lines, $cSys SYSTEM", cSize == 4 && cSys == 2)
        val dir = java.io.File("build/trust-pack"); dir.mkdirs()
        java.io.File(dir, "persist_results.csv").writeText(out.toString())
    }

    @Test fun emptyHistoryRoundTripsCleanlyAcrossTwoRestarts() {
        for (save in listOf(::saveLikeTheOldApp, ::saveLikeTheApp)) {
            val saved1 = save(emptyList())
            assertTrue(saved1.first.isNotEmpty())
            assertEquals("v2|", saved1.second)
            val first = restart(saved1)
            assertTrue(first.isEmpty())
            val saved2 = save(first)
            assertEquals(saved1, saved2)
            assertTrue(restart(saved2).isEmpty())
        }
    }

    @Test fun holdNoticePreservesSystemOriginAcrossTwoRestarts() {
        val notice = OutputGuard.noticeFor("NETWORK", "url_scheme")!!
        val holdExchange = listOf(
            TrustedLine(true, "open https://example.com", LineOrigin.USER, "U"),
            TrustedLine(false, notice, LineOrigin.SYSTEM, "H:NETWORK/url_scheme")
        )
        for (save in listOf(::saveLikeTheOldApp, ::saveLikeTheApp)) {
            val first = restart(save(holdExchange))
            assertEquals(2, first.size)
            assertEquals(LineOrigin.SYSTEM, first[1].origin)
            assertEquals("H:NETWORK/url_scheme", first[1].event)
            assertEquals(notice, first[1].content)
            val second = restart(save(first + lookups(1)))
            assertEquals(4, second.size)
            assertEquals(LineOrigin.SYSTEM, second[1].origin)
            assertEquals("H:NETWORK/url_scheme", second[1].event)
            assertEquals(LineOrigin.SYSTEM, second[3].origin)
            assertEquals("R", second[3].event)
        }
    }

    @Test fun hiddenReplyPreservesStoredTextAndEventAcrossTwoRestarts() {
        val heldReply = "Visit https://example.com right now."
        assertTrue(OutputGuard.guard(heldReply).held)
        for (eventCode in listOf("M", "L")) {
            val initial = listOf(
                TrustedLine(true, "where?", LineOrigin.USER, "U"),
                TrustedLine(false, ChatTrust.HIDDEN_TEXT, LineOrigin.HIDDEN, eventCode, stored = heldReply)
            )
            val first = restart(saveLikeTheApp(initial))
            assertEquals(2, first.size)
            assertEquals(LineOrigin.HIDDEN, first[1].origin)
            assertEquals(ChatTrust.HIDDEN_TEXT, first[1].content)
            assertEquals(heldReply, first[1].stored)
            assertEquals(eventCode, first[1].event)

            val second = restart(saveLikeTheApp(first + lookups(1)))
            assertEquals(4, second.size)
            assertEquals(LineOrigin.HIDDEN, second[1].origin)
            assertEquals(ChatTrust.HIDDEN_TEXT, second[1].content)
            assertEquals(heldReply, second[1].stored)
            assertEquals(eventCode, second[1].event)
            assertEquals(LineOrigin.SYSTEM, second[3].origin)
        }
    }

    @Test fun sourceReplyPreservesModelOriginAcrossTwoRestartsAndLineCap() {
        val label = "OutputGuard.kt"
        val prompt = TrustedLine(true, "[Source: $label] how does it work?", LineOrigin.USER, "U")
        val replyText = "[Generated explanation of $label; check against source]\nThe guard checks replies locally."
        val reply = TrustedLine(false, replyText, LineOrigin.MODEL, "M")

        // 21 exchanges total (42 lines): 40-line cap drops the oldest whole exchange and keeps the source exchange paired.
        val first = restart(saveLikeTheApp(lookups(20) + listOf(prompt, reply)))
        assertEquals(40, first.size)
        assertEquals(LineOrigin.USER, first[38].origin)
        assertEquals(LineOrigin.MODEL, first[39].origin)
        assertEquals(replyText, first[39].content)
        assertEquals(replyText, first[39].stored)
        assertEquals("M", first[39].event)

        val second = restart(saveLikeTheApp(first + lookups(1)))
        assertEquals(40, second.size)
        assertEquals(LineOrigin.MODEL, second[37].origin)
        assertEquals(replyText, second[37].content)
        assertEquals(LineOrigin.SYSTEM, second[39].origin)
    }

    @Test fun mixedOriginsPreserveExactProvenanceAcrossTwoRestartsAtFortyLineCap() {
        val notice = OutputGuard.noticeFor("NETWORK", "url_scheme")!!
        val heldReply = "Visit https://example.com right now."
        val mixedTail = listOf(
            TrustedLine(true, "open https://example.com", LineOrigin.USER, "U"),
            TrustedLine(false, notice, LineOrigin.SYSTEM, "H:NETWORK/url_scheme"),
            TrustedLine(true, "hi", LineOrigin.USER, "U"),
            TrustedLine(false, "Hello from model.", LineOrigin.MODEL, "M"),
            TrustedLine(true, "legacy?", LineOrigin.USER, "U"),
            TrustedLine(false, "Older reply.", LineOrigin.UNVERIFIED, "L"),
            TrustedLine(true, "link?", LineOrigin.USER, "U"),
            TrustedLine(false, ChatTrust.HIDDEN_TEXT, LineOrigin.HIDDEN, "M", stored = heldReply)
        )
        // 17 lookups (34 lines) + 4 mixed exchanges (8 lines) = 42 lines -> trimmed to 40 lines (16 lookups + 4 mixed).
        val first = restart(saveLikeTheApp(lookups(17) + mixedTail))
        assertEquals(40, first.size)
        val second = restart(saveLikeTheApp(first))
        assertEquals(40, second.size)
        assertTrue(second.take(32).filter { !it.fromHuman }.all { it.origin == LineOrigin.SYSTEM && it.event == "R" })
        assertEquals(LineOrigin.SYSTEM, second[33].origin)
        assertEquals("H:NETWORK/url_scheme", second[33].event)
        assertEquals(LineOrigin.MODEL, second[35].origin)
        assertEquals("M", second[35].event)
        assertEquals(LineOrigin.UNVERIFIED, second[37].origin)
        assertEquals("L", second[37].event)
        assertEquals(LineOrigin.HIDDEN, second[39].origin)
        assertEquals(ChatTrust.HIDDEN_TEXT, second[39].content)
        assertEquals(heldReply, second[39].stored)
        assertEquals("M", second[39].event)
    }
}
