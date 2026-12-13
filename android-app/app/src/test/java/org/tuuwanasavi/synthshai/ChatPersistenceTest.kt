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
}
