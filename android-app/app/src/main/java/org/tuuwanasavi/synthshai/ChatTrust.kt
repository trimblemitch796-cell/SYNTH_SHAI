package org.tuuwanasavi.synthshai

/**
 * Where a chat line came from. The screen styles a line by this origin, never by its text, so model output can never
 * look like a trusted system notice. Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 */
internal enum class LineOrigin {
    /** What the user typed. */
    USER,
    /** AI-generated text that passed OutputGuard. */
    MODEL,
    /** Fixed app text rebuilt from a real app event (a guard hold or a registry lookup). Never model text. */
    SYSTEM,
    /** Saved by an older build without provenance; re-checked by the guard on display, not verified by a person. */
    UNVERIFIED,
    /** A saved reply whose origin cannot be established and that the current checks do not show. The original is kept. */
    HIDDEN
}

/**
 * [event] is the provenance record saved next to the chat: "U" user, "M" guarded model reply, "R" registry lookup,
 * "H:REASON/rule" guard hold, "X" hidden on restore by the current checks, "L" older unlabelled reply.
 */
internal data class TrustedLine(val fromHuman: Boolean, val content: String, val origin: LineOrigin, val event: String, val stored: String = content)

internal object ChatTrust {
    const val UNVERIFIED_LABEL = "Older message — saved before trust labels. Re-checked by the on-device guard, not by a person."
    const val SYSTEM_LABEL = "SYSTEM NOTICE · fixed app text, not AI"
    const val MODEL_LABEL = "SHAI · AI-generated · can be wrong"
    const val HIDDEN_TEXT = "This saved reply is hidden because the app can't confirm where it came from. The original is kept on this phone."
    const val HIDDEN_LABEL = "Saved reply · origin can't be confirmed"
    private const val VERSION = "v2|"

    private val SOURCE_REPLY = Regex("^\\[Generated explanation of (.+?); check against source]\\n([\\s\\S]*)$")

    /**
     * The one bounded list that is saved (round 4 fix): the same newest exchanges ChatHistoryCodec keeps, by the same
     * line and character limits on the original text. Save text AND origins from this list.
     */
    fun bounded(lines: List<TrustedLine>): List<TrustedLine> =
        lines.takeLast(ChatHistoryCodec.retainedCount(lines.map { StoredChatLine(it.fromHuman, it.stored) }))

    /** Origins for exactly the lines ChatHistoryCodec saves (bounded here too, so a caller cannot get a size mismatch). */
    fun encodeOrigins(lines: List<TrustedLine>): String = VERSION + bounded(lines).joinToString(";") { it.event }

    private fun system(text: String, event: String) = TrustedLine(false, text, LineOrigin.SYSTEM, event)

    /**
     * Rebuilds the chat for display (round 3: SHAI's and Gemini's provenance review).
     * A line is SYSTEM only when BOTH are true: its saved event is a real app event, AND the saved text is exactly what
     * that event produces (the registry's reply to the saved question, or the guard's notice for the saved hold).
     * Text alone, an event alone, a mismatched pair, an unknown event or an origin list of the wrong length never gives
     * SYSTEM. Everything else goes through OutputGuard again: shown as MODEL (event "M"), UNVERIFIED (no or untrusted
     * event) or HIDDEN. [TrustedLine.stored] always keeps the original saved text and the original event is kept for
     * M and L lines, so saving and restarting never destroys a legacy record.
     */
    fun restore(lines: List<StoredChatLine>, savedOrigins: String?): List<TrustedLine> {
        val events = savedOrigins?.takeIf { it.startsWith(VERSION) }?.removePrefix(VERSION)?.split(";")
            ?.takeIf { it.size == lines.size }
        return lines.mapIndexed { i, line ->
            if (line.fromHuman) return@mapIndexed TrustedLine(true, line.content, LineOrigin.USER, "U")
            val event = events?.get(i)
            val asked = lines.getOrNull(i - 1)?.takeIf { it.fromHuman }?.content
            if (event == "R" && asked != null && SynthCodeRegistry.respond(asked) == line.content) return@mapIndexed system(line.content, "R")
            if (event != null && event.startsWith("H:")) {
                val parts = event.removePrefix("H:").split("/")
                if (parts.size == 2 && OutputGuard.noticeFor(parts[0], parts[1]) == line.content) return@mapIndexed system(line.content, event)
            }
            val keptEvent = if (event == "M") "M" else "L"
            val source = SOURCE_REPLY.find(line.content)
            val label = source?.groupValues?.get(1)?.takeIf { asked?.startsWith("[Source: $it] ") == true }
            val shown = OutputGuard.displayGuarded(if (label != null) source.groupValues[2] else line.content, label)
            when {
                shown.held -> TrustedLine(false, HIDDEN_TEXT, LineOrigin.HIDDEN, keptEvent, line.content)
                keptEvent == "M" -> TrustedLine(false, shown.text, LineOrigin.MODEL, "M", line.content)
                else -> TrustedLine(false, shown.text, LineOrigin.UNVERIFIED, "L", line.content)
            }
        }
    }
}
