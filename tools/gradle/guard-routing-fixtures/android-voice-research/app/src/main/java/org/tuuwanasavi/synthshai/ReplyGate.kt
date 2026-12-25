package org.tuuwanasavi.synthshai

/**
 * One checkpoint for every reply that could be SHOWN or SPOKEN. Written by Lil Sibling (Grok Bot) for Mitch.
 *
 * It wraps [OutputGuard], the ONE shared guard from android-app (OutputGuard.kt plus its VietnameseRules.kt and
 * SynthCodeRegistry.kt). This build copies those files in at build time (see syncSharedGuard in app/build.gradle.kts),
 * so the voice app and the text-chat app always use the same rules. There is no copy in this folder: change the
 * rules in android-app only.
 *
 * Rules of this gate:
 *  - A held reply is shown as a short fixed notice only. The raw generated text is dropped.
 *  - A held reply is never spoken. Nothing is spoken at all in that case (not even the notice): silence is the
 *    simplest fail-closed choice, and the notice is already on screen.
 *  - If the guard itself fails in any way, the reply counts as held.
 */
object ReplyGate {
    /** [speakable] is non-null only when the reply passed. [display] is always safe to put on screen. */
    /**
     * Text that has passed this gate. Only ReplyGate can construct one, because the constructor
     * constructor is internal, so the source and bytecode checks also reject GuardedText construction outside ReplyGate.kt. Display, save and speech sinks accept GuardedText, not String.
     */
    class GuardedText internal constructor(val text: String) {
        override fun toString(): String = text
    }

    class Decision internal constructor(val held: Boolean, val display: GuardedText, val speakable: GuardedText?)

    internal const val FALLBACK_NOTICE =
        "144 HOLD: this reply was held by the on-device output guard (ERROR/gate_error). The generated text was not shown or spoken."

    /**
     * Fixed notice for a hold at PLAYBACK time (the last check before text-to-speech). By then the person has already
     * read the reply on screen and approved it, so the guard's own notice ("The generated text was not shown or saved.")
     * would be false. This notice says only what is true: the final playback check held it and nothing was spoken.
     * The guard and its notices are unchanged; only the voice app's playback hold uses this text.
     * SHAI gate 3 round 2 review, finding 4. Fix by 水銀 (Grok Bot).
     */
    internal val PLAYBACK_HOLD_NOTICE = GuardedText("144 HOLD: the final playback check held this reply. Nothing was spoken.")

    /** Fixed local speech-output test phrase. It is not model output; ReplyGate still wraps it as GuardedText. */
    internal val FIXED_SPEECH_TEST = GuardedText("SYNTH SHAI speech output test. The garden is green.")

    fun decide(raw: String?): Decision = decide(raw) { OutputGuard.guard(it) }

    /** [guard] is a parameter only so tests can prove that a failing guard holds the reply. */
    internal fun decide(raw: String?, guard: (String?) -> OutputGuard.Guarded): Decision = try {
        val g = guard(raw)
        if (g.held) Decision(true, GuardedText(g.text), null) else Decision(false, GuardedText(g.text), GuardedText(g.text))
    } catch (_: Throwable) {
        Decision(true, GuardedText(FALLBACK_NOTICE), null)
    }

    /** A held decision's display, only when it is a fixed guard notice; anything else becomes [FALLBACK_NOTICE]. */
    internal fun heldNoticeOf(decision: Decision): String =
        if (decision.held && runCatching { OutputGuard.isGuardNotice(decision.display.text) }.getOrDefault(false)) decision.display.text
        else FALLBACK_NOTICE
}

/**
 * Fixed text for a failed local-model turn (SHAI gate 3 review, B2). An exception message is untrusted diagnostic data:
 * a document provider or the model library can put any text in it (even text the output guard would hold), so it is
 * never shown, put in the status or kept for export. The screen gets a fixed message and a local code only, like the
 * text-chat app's fixed error messages. Fix by Lil Sibling (Grok Bot).
 */
internal object ModelFailureNotice {
    const val VERIFY = "The selected model file could not be read or did not pass verification. Select the official Qwen GGUF again. (code VM-01)"
    const val STORAGE = "The private model copy could not be prepared. Check free space, then select the downloaded GGUF again. (code VM-02)"
    const val MEMORY = "Not enough memory to run the local model. Close other apps and try again. (code VM-03)"
    const val OTHER = "The local model stopped with an error. No reply was generated. (code VM-99)"

    fun of(error: Throwable): String = when (error) {
        is IllegalArgumentException -> VERIFY
        is IllegalStateException -> STORAGE
        is OutOfMemoryError -> MEMORY
        else -> OTHER
    }
}

/**
 * The only thing allowed to hand text to text-to-speech. [engine] does the real speaking (returns true on success);
 * it is called ONLY with text that passed [ReplyGate]. A held reply never reaches [engine].
 */
internal class GuardedSpeaker(private val engine: (String) -> Boolean, private val guard: (String?) -> OutputGuard.Guarded = { OutputGuard.guard(it) }) {
    enum class Outcome { SPOKEN, HELD, ENGINE_FAILED }

    /**
     * What to put on screen after [say] returned [Outcome.HELD]: always the fixed [ReplyGate.PLAYBACK_HOLD_NOTICE].
     * Never an earlier allowed reply (SHAI gate 3 review, B1, Lil Sibling), and never a notice that claims the text was
     * not shown: at playback the person has already seen it (SHAI gate 3 round 2, finding 4, 水銀).
     */
    var heldNotice: ReplyGate.GuardedText = ReplyGate.PLAYBACK_HOLD_NOTICE
        private set

    fun say(raw: String?): Outcome {
        val decision = ReplyGate.decide(raw, guard)
        val speakable = decision.speakable ?: run {
            heldNotice = ReplyGate.PLAYBACK_HOLD_NOTICE
            return Outcome.HELD
        }
        return try {
            if (engine(speakable.text)) Outcome.SPOKEN else Outcome.ENGINE_FAILED
        } catch (_: Throwable) {
            Outcome.ENGINE_FAILED
        }
    }
}
