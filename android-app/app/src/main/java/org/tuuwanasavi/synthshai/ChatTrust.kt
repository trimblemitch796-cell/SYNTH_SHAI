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
    UNVERIFIED
}

/**
 * [event] is the provenance record saved next to the chat: "U" user, "M" guarded model reply, "R" registry lookup,
 * "H:REASON/rule" guard hold, "X" hidden on restore by the current checks, "L" older unlabelled reply.
 */
internal data class TrustedLine(val fromHuman: Boolean, val content: String, val origin: LineOrigin, val event: String)

internal object ChatTrust {
    const val UNVERIFIED_LABEL = "Older message — saved before trust labels. Re-checked by the on-device guard, not by a person."
    const val SYSTEM_LABEL = "SYSTEM NOTICE · fixed app text, not AI"
    const val MODEL_LABEL = "SHAI · AI-generated · can be wrong"
    const val HIDDEN_TEXT = "This saved reply is hidden by the current checks."
    private const val VERSION = "v2|"

    private val SOURCE_REPLY = Regex("^\\[Generated explanation of (.+?); check against source]\\n([\\s\\S]*)$")

    fun encodeOrigins(lines: List<TrustedLine>): String = VERSION + lines.joinToString(";") { it.event }

    private fun system(text: String, event: String) = TrustedLine(false, text, LineOrigin.SYSTEM, event)

    /**
     * Rebuilds the chat for display. A SYSTEM line is only ever REBUILT from its saved event: a registry lookup is
     * answered again by SynthCodeRegistry for the saved question, and a hold event is turned back into the guard's notice.
     * Saved text that merely looks like a notice is never trusted. Every other line goes through OutputGuard again;
     * if the current checks hold it, it is replaced by [HIDDEN_TEXT]. Lines without provenance are UNVERIFIED.
     */
    fun restore(lines: List<StoredChatLine>, savedOrigins: String?): List<TrustedLine> {
        val events = savedOrigins?.takeIf { it.startsWith(VERSION) }?.removePrefix(VERSION)?.split(";")
            ?.takeIf { it.size >= lines.size }?.takeLast(lines.size)
        return lines.mapIndexed { i, line ->
            if (line.fromHuman) return@mapIndexed TrustedLine(true, line.content, LineOrigin.USER, "U")
            val event = events?.get(i)
            val asked = lines.getOrNull(i - 1)?.takeIf { it.fromHuman }?.content
            if (event == "R" && asked != null) SynthCodeRegistry.respond(asked)?.let { return@mapIndexed system(it, "R") }
            if (event != null && event.startsWith("H:")) {
                val parts = event.removePrefix("H:").split("/")
                if (parts.size == 2) OutputGuard.noticeFor(parts[0], parts[1])?.let { return@mapIndexed system(it, event) }
            }
            if (event == "X") return@mapIndexed system(HIDDEN_TEXT, "X")
            val source = SOURCE_REPLY.find(line.content)
            val label = source?.groupValues?.get(1)?.takeIf { asked?.startsWith("[Source: $it] ") == true }
            val shown = OutputGuard.displayGuarded(if (label != null) source.groupValues[2] else line.content, label)
            when {
                shown.held -> system(HIDDEN_TEXT, "X")
                event == "M" -> TrustedLine(false, shown.text, LineOrigin.MODEL, "M")
                else -> TrustedLine(false, shown.text, LineOrigin.UNVERIFIED, "L")
            }
        }
    }
}
