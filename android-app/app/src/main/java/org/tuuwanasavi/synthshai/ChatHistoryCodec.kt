package org.tuuwanasavi.synthshai

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.util.Base64

internal data class StoredChatLine(val fromHuman: Boolean, val content: String)

/** Bounded, app-private recent completed exchanges; no network or automatic replay. */
internal object ChatHistoryCodec {
    private const val maxLines = 40
    private const val maxChars = 24000
    private const val maxLineChars = 4096
    /**
     * How many of the newest lines are kept: whole exchanges, at most [maxLines] lines and [maxChars] characters, stopping
     * at the first over-long line. ChatTrust.bounded() uses the same count so saved text and saved origins always match.
     */
    fun retainedCount(lines: List<StoredChatLine>): Int {
        require(lines.size % 2 == 0 && lines.withIndex().all { (i, line) -> line.fromHuman == (i % 2 == 0) })
        var kept = 0
        var chars = 0
        for (i in lines.size - 2 downTo 0 step 2) {
            val size = lines[i].content.length + lines[i + 1].content.length
            if (kept + 2 > maxLines || chars + size > maxChars || lines[i].content.length > maxLineChars || lines[i + 1].content.length > maxLineChars) break
            kept += 2; chars += size
        }
        return kept
    }

    fun encode(lines: List<StoredChatLine>): String {
        val saved = lines.takeLast(retainedCount(lines))
        val bytes = ByteArrayOutputStream()
        DataOutputStream(bytes).use { out ->
            out.writeInt(1); out.writeInt(saved.size)
            saved.forEach { out.writeBoolean(it.fromHuman); out.writeUTF(it.content) }
        }
        return Base64.getEncoder().encodeToString(bytes.toByteArray())
    }
    fun decode(encoded: String?): List<StoredChatLine> {
        if (encoded == null || encoded.length > 140000) return emptyList()
        return try {
            DataInputStream(ByteArrayInputStream(Base64.getDecoder().decode(encoded))).use { input ->
                if (input.readInt() != 1) return emptyList()
                val count = input.readInt()
                if (count !in 0..maxLines || count % 2 != 0) return emptyList()
                val result = ArrayList<StoredChatLine>()
                var chars = 0
                repeat(count) { index ->
                    val human = input.readBoolean()
                    val content = input.readUTF()
                    chars += content.length
                    if (human != (index % 2 == 0) || content.length > maxLineChars || chars > maxChars) return emptyList()
                    result.add(StoredChatLine(human, content))
                }
                if (input.read() != -1) return emptyList()
                result
            }
        } catch (_: Exception) { emptyList() }
    }
}
