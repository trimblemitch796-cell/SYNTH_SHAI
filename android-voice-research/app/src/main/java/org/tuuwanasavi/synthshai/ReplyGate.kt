package org.tuuwanasavi.synthshai

/**
 * One checkpoint for every reply that could be SHOWN or SPOKEN. Written by Lil Sibling (Grok Bot) for Mitch.
 *
 * It wraps [OutputGuard], which is a byte-for-byte copy of android-app's OutputGuard.kt (0.3.6), so the voice
 * app and the text-chat app use the same rules. Do not edit the copy here; change android-app's file and copy it again.
 *
 * Rules of this gate:
 *  - A held reply is shown as a short fixed notice only. The raw generated text is dropped.
 *  - A held reply is never spoken. Nothing is spoken at all in that case (not even the notice): silence is the
 *    simplest fail-closed choice, and the notice is already on screen.
 *  - If the guard itself fails in any way, the reply counts as held.
 */
object ReplyGate {
    /** [speakable] is non-null only when the reply passed. [display] is always safe to put on screen. */
    data class Decision(val held: Boolean, val display: String, val speakable: String?)

    internal const val FALLBACK_NOTICE =
        "144 HOLD: this reply was held by the on-device output guard (ERROR/gate_error). The generated text was not shown or spoken."

    fun decide(raw: String?): Decision = decide(raw) { OutputGuard.guard(it) }

    /** [guard] is a parameter only so tests can prove that a failing guard holds the reply. */
    internal fun decide(raw: String?, guard: (String?) -> OutputGuard.Guarded): Decision = try {
        val g = guard(raw)
        if (g.held) Decision(true, g.text, null) else Decision(false, g.text, g.text)
    } catch (_: Throwable) {
        Decision(true, FALLBACK_NOTICE, null)
    }
}

/**
 * The only thing allowed to hand text to text-to-speech. [engine] does the real speaking (returns true on success);
 * it is called ONLY with text that passed [ReplyGate]. A held reply never reaches [engine].
 */
internal class GuardedSpeaker(private val engine: (String) -> Boolean, private val guard: (String?) -> OutputGuard.Guarded = { OutputGuard.guard(it) }) {
    enum class Outcome { SPOKEN, HELD, ENGINE_FAILED }

    fun say(raw: String?): Outcome {
        val speakable = ReplyGate.decide(raw, guard).speakable ?: return Outcome.HELD
        return try {
            if (engine(speakable)) Outcome.SPOKEN else Outcome.ENGINE_FAILED
        } catch (_: Throwable) {
            Outcome.ENGINE_FAILED
        }
    }
}
