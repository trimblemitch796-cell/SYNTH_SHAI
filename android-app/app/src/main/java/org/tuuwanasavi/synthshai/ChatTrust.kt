package org.tuuwanasavi.synthshai

/**
 * Where a chat line came from. The screen styles a line by this origin, never by its text, so model output can never
 * look like a trusted system notice. Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 */
internal enum class LineOrigin(val code: Char) {
    /** What the user typed. */
    USER('U'),
    /** AI-generated text that passed OutputGuard. */
    MODEL('M'),
    /** Fixed app text: a 144 HOLD guard notice or a registry reply. Never model text. */
    SYSTEM('S'),
    /** Saved by an older build without origin labels; re-checked by the guard on display, not verified by a person. */
    UNVERIFIED('L');

    companion object {
        fun of(code: Char): LineOrigin? = values().firstOrNull { it.code == code }
    }
}

internal data class TrustedLine(val fromHuman: Boolean, val content: String, val origin: LineOrigin)

internal object ChatTrust {
    const val UNVERIFIED_LABEL = "Older message — saved before trust labels. Re-checked by the on-device guard, not by a person."
    const val SYSTEM_LABEL = "SYSTEM NOTICE · fixed app text, not AI"
    const val MODEL_LABEL = "SHAI · AI-generated · can be wrong"

    private val SOURCE_REPLY = Regex("^\\[Generated explanation of (.+?); check against source]\\n([\\s\\S]*)$")

    /** One letter per line, saved next to the chat history. */
    fun encodeOrigins(lines: List<TrustedLine>): String = lines.joinToString("") { it.origin.code.toString() }

    /**
     * Rebuilds the chat for display. Nothing restored is trusted just because it was saved:
     *  - a SYSTEM line is kept only if it is exactly the registry reply for the line before it, or exactly a guard notice
     *    that was saved as SYSTEM; anything else is treated as model text;
     *  - every model or unlabelled line goes through OutputGuard again; a hold becomes a fresh SYSTEM notice;
     *  - lines without a saved origin (older builds, or a missing/mismatched label string) are marked UNVERIFIED.
     */
    fun restore(lines: List<StoredChatLine>, savedOrigins: String?): List<TrustedLine> {
        val codes = if (savedOrigins != null && savedOrigins.length >= lines.size) savedOrigins.takeLast(lines.size) else null
        return lines.mapIndexed { i, line ->
            if (line.fromHuman) return@mapIndexed TrustedLine(true, line.content, LineOrigin.USER)
            val stored = codes?.let { LineOrigin.of(it[i]) }
            val asked = lines.getOrNull(i - 1)?.takeIf { it.fromHuman }?.content
            if (asked != null && SynthCodeRegistry.respond(asked) == line.content) return@mapIndexed TrustedLine(false, line.content, LineOrigin.SYSTEM)
            if (stored == LineOrigin.SYSTEM && OutputGuard.isGuardNotice(line.content)) return@mapIndexed TrustedLine(false, line.content, LineOrigin.SYSTEM)
            val source = SOURCE_REPLY.find(line.content)
            val label = source?.groupValues?.get(1)?.takeIf { asked?.startsWith("[Source: $it] ") == true }
            val (held, shown) = OutputGuard.displayResult(if (label != null) source.groupValues[2] else line.content, label)
            when {
                held -> TrustedLine(false, shown, LineOrigin.SYSTEM)
                stored == LineOrigin.MODEL -> TrustedLine(false, shown, LineOrigin.MODEL)
                else -> TrustedLine(false, shown, LineOrigin.UNVERIFIED)
            }
        }
    }
}
