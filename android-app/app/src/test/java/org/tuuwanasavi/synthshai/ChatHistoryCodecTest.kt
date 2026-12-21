package org.tuuwanasavi.synthshai

import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.util.Base64
import org.junit.Assert.*
import org.junit.Test

class ChatHistoryCodecTest {
    private fun pair(n: Int) = listOf(StoredChatLine(true, "question $n"), StoredChatLine(false, "answer $n"))

    private fun rawEncode(version: Int, count: Int, entries: List<Pair<Boolean, String>>, trailing: ByteArray = ByteArray(0)): String {
        val bytes = ByteArrayOutputStream()
        DataOutputStream(bytes).use { out ->
            out.writeInt(version)
            out.writeInt(count)
            entries.forEach { (human, content) ->
                out.writeBoolean(human)
                out.writeUTF(content)
            }
            if (trailing.isNotEmpty()) out.write(trailing)
        }
        return Base64.getEncoder().encodeToString(bytes.toByteArray())
    }

    @Test fun completedExchangesRestoreExactly() {
        val lines = pair(1) + pair(2) + listOf(StoredChatLine(true,"你好\n∆"),StoredChatLine(false,"Hello 🧬"))
        assertEquals(lines, ChatHistoryCodec.decode(ChatHistoryCodec.encode(lines)))
    }
    @Test fun retainsOnlyLatestTwentyCompleteExchanges() {
        val lines = (1..60).flatMap { pair(it) }
        assertEquals(lines.takeLast(40), ChatHistoryCodec.decode(ChatHistoryCodec.encode(lines)))
    }
    @Test fun boundedByTextBudgetWithoutSplittingPairs() {
        val lines = (1..30).flatMap { listOf(StoredChatLine(true,"x".repeat(1000)),StoredChatLine(false,"y".repeat(1000))) }
        val restored = ChatHistoryCodec.decode(ChatHistoryCodec.encode(lines))
        assertEquals(24, restored.size); assertEquals(24000, restored.sumOf { it.content.length })
    }
    @Test fun malformedOrOversizedStateIsIgnored() {
        for (text in listOf(null, "not base64!", "A".repeat(140001))) assertTrue(ChatHistoryCodec.decode(text).isEmpty())
        val valid = ChatHistoryCodec.encode(pair(1))
        assertTrue(ChatHistoryCodec.decode(valid.dropLast(4)).isEmpty())
    }
    @Test fun emptyStateRemainsEmpty() { assertTrue(ChatHistoryCodec.decode(ChatHistoryCodec.encode(emptyList())).isEmpty()) }
    @Test(expected = IllegalArgumentException::class) fun pendingPromptIsNotSavedAsCompletedExchange() { ChatHistoryCodec.encode(listOf(StoredChatLine(true,"pending"))) }

    @Test fun overlongLineStopsRetentionAtExactBoundary() {
        val maxLine = listOf(StoredChatLine(true, "a".repeat(4096)), StoredChatLine(false, "b".repeat(4096)))
        assertEquals(2, ChatHistoryCodec.retainedCount(maxLine))
        assertEquals(maxLine, ChatHistoryCodec.decode(ChatHistoryCodec.encode(maxLine)))

        val overHuman = pair(1) + listOf(StoredChatLine(true, "h".repeat(4097)), StoredChatLine(false, "ok")) + pair(2)
        assertEquals(2, ChatHistoryCodec.retainedCount(overHuman))
        assertEquals(pair(2), ChatHistoryCodec.decode(ChatHistoryCodec.encode(overHuman)))

        val overReply = pair(1) + listOf(StoredChatLine(true, "ok"), StoredChatLine(false, "r".repeat(4097))) + pair(2)
        assertEquals(2, ChatHistoryCodec.retainedCount(overReply))
        assertEquals(pair(2), ChatHistoryCodec.decode(ChatHistoryCodec.encode(overReply)))
    }

    @Test fun nonAlternatingRolesAreRejected() {
        val badInputs = listOf(
            listOf(StoredChatLine(false, "reply"), StoredChatLine(true, "prompt")),
            listOf(StoredChatLine(true, "p1"), StoredChatLine(true, "p2")),
            listOf(StoredChatLine(false, "r1"), StoredChatLine(false, "r2"))
        )
        for (bad in badInputs) {
            assertThrows(IllegalArgumentException::class.java) { ChatHistoryCodec.retainedCount(bad) }
            assertThrows(IllegalArgumentException::class.java) { ChatHistoryCodec.encode(bad) }
        }
    }

    @Test fun decodeRejectsUnknownFormatVersion() {
        val entries = listOf(true to "hi", false to "hello")
        assertTrue(ChatHistoryCodec.decode(rawEncode(0, 2, entries)).isEmpty())
        assertTrue(ChatHistoryCodec.decode(rawEncode(2, 2, entries)).isEmpty())
    }

    @Test fun decodeRejectsInvalidCounts() {
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, -2, emptyList())).isEmpty())
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 1, listOf(true to "only"))).isEmpty())
        val fortyTwo = (1..21).flatMap { listOf(true to "q$it", false to "a$it") }
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 42, fortyTwo)).isEmpty())
    }

    @Test fun decodeRejectsNonAlternatingRolesInPayload() {
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 2, listOf(false to "a", true to "q"))).isEmpty())
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 2, listOf(true to "q1", true to "q2"))).isEmpty())
    }

    @Test fun decodeRejectsOverlongLineOrOversizedCharBudgetInPayload() {
        val overLine = listOf(true to "x".repeat(4097), false to "ok")
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 2, overLine)).isEmpty())

        // 7 pairs * (2000 + 2000) = 28000 chars > 24000 maxChars, while count=14 <= 40 and each line <= 4096.
        val overBudget = (1..7).flatMap { listOf(true to "q".repeat(2000), false to "a".repeat(2000)) }
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 14, overBudget)).isEmpty())
    }

    @Test fun decodeRejectsTrailingBytes() {
        val entries = listOf(true to "question", false to "answer")
        assertEquals(2, ChatHistoryCodec.decode(rawEncode(1, 2, entries)).size)
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 2, entries, byteArrayOf(0x00))).isEmpty())
    }

    @Test fun newestOverlongPairDropsEntireHistoryToEmpty() {
        val newestOverHuman = pair(1) + pair(2) + listOf(StoredChatLine(true, "h".repeat(4097)), StoredChatLine(false, "ok"))
        assertEquals(0, ChatHistoryCodec.retainedCount(newestOverHuman))
        assertTrue(ChatHistoryCodec.decode(ChatHistoryCodec.encode(newestOverHuman)).isEmpty())

        val newestOverReply = pair(1) + listOf(StoredChatLine(true, "ok"), StoredChatLine(false, "r".repeat(4097)))
        assertEquals(0, ChatHistoryCodec.retainedCount(newestOverReply))
        assertTrue(ChatHistoryCodec.decode(ChatHistoryCodec.encode(newestOverReply)).isEmpty())
    }

    @Test fun charBudgetExactBoundaryAccepts24000AndStopsAt24001() {
        // 6 pairs * (2000 + 2000) = 24000 chars exact -> all 12 lines retained and decoded.
        val exact = (1..6).flatMap { listOf(StoredChatLine(true, "q".repeat(2000)), StoredChatLine(false, "a".repeat(2000))) }
        assertEquals(12, ChatHistoryCodec.retainedCount(exact))
        val exactDecoded = ChatHistoryCodec.decode(ChatHistoryCodec.encode(exact))
        assertEquals(exact, exactDecoded)
        assertEquals(24000, exactDecoded.sumOf { it.content.length })

        // Adding 1 char in the oldest pair pushes total to 24001 -> oldest pair dropped, newest 5 pairs (10 lines) kept.
        val overByOne = listOf(StoredChatLine(true, "q".repeat(2001)), StoredChatLine(false, "a".repeat(2000))) + exact.drop(2)
        assertEquals(10, ChatHistoryCodec.retainedCount(overByOne))
        assertEquals(exact.drop(2), ChatHistoryCodec.decode(ChatHistoryCodec.encode(overByOne)))

        // Raw decode also rejects 24001 total chars while accepting 24000.
        val rawExact = exact.map { it.fromHuman to it.content }
        assertEquals(12, ChatHistoryCodec.decode(rawEncode(1, 12, rawExact)).size)
        val rawOverByOne = overByOne.map { it.fromHuman to it.content }
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 12, rawOverByOne)).isEmpty())
    }

    @Test fun decodeRejectsReplyOverlongLineAndTruncatedOrBlankPayloads() {
        val replyOverlong = listOf(true to "ok", false to "r".repeat(4097))
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 2, replyOverlong)).isEmpty())

        // Header claims 4 entries, payload only contains 2 -> EOFException handled cleanly.
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 4, listOf(true to "q1", false to "a1"))).isEmpty())

        // Blank, whitespace, and zero-count payload with trailing byte all decode to empty.
        assertTrue(ChatHistoryCodec.decode("").isEmpty())
        assertTrue(ChatHistoryCodec.decode("   ").isEmpty())
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 0, emptyList(), byteArrayOf(0x01))).isEmpty())
    }

    @Test fun emptyStringsAndMultibyteUtf8AtMaxLineCharsRoundTrip() {
        val emptyPair = listOf(StoredChatLine(true, ""), StoredChatLine(false, ""))
        assertEquals(emptyPair, ChatHistoryCodec.decode(ChatHistoryCodec.encode(emptyPair)))

        // 4096 3-byte UTF-8 chars (12288 UTF-8 bytes < 65535 writeUTF limit) round-trip cleanly.
        val maxUtf8Pair = listOf(StoredChatLine(true, "你".repeat(4096)), StoredChatLine(false, "好".repeat(4096)))
        assertEquals(2, ChatHistoryCodec.retainedCount(maxUtf8Pair))
        assertEquals(maxUtf8Pair, ChatHistoryCodec.decode(ChatHistoryCodec.encode(maxUtf8Pair)))
    }

    @Test fun decodeAcceptsExactMaxLinesBoundaryAndRejectsFortyTwo() {
        val fortyEntries = (1..20).flatMap { listOf(true to "q$it", false to "a$it") }
        val decoded = ChatHistoryCodec.decode(rawEncode(1, 40, fortyEntries))
        assertEquals(40, decoded.size)
        assertEquals("q1", decoded.first().content)
        assertEquals("a20", decoded.last().content)

        val fortyTwoEntries = fortyEntries + listOf(true to "q21", false to "a21")
        assertTrue(ChatHistoryCodec.decode(rawEncode(1, 42, fortyTwoEntries)).isEmpty())
    }
}
