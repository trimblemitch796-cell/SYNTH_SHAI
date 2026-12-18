package org.tuuwanasavi.synthshai

/** Where speakable text goes. The Android implementation is [TtsReplySpeaker]; tests use a fake. */
internal interface SpeechSink {
    fun speak(chunk: String)
    fun stop()
    /**
     * False once the sink has given up (the app has turned Speak reply OFF). A caller that was handed "enabled = true" BEFORE
     * a stop() made the sink give up must not go on offering text (SHAI R4-F2). Sinks that never give up keep the default.
     */
    val canSpeak: Boolean get() = true
}

/** What happened to a reply offered for speech. */
internal enum class SpeechOutcome {
    /** Allowed and handed to the sink. */
    SPOKEN,
    /** Nothing to speak (toggle off, background, held reply, notice, mismatch). */
    SILENT,
    /** The second guard check before speaking ran out of time: silent, and the app says so (Pluto/Hope R3 note). */
    CHECK_TIMED_OUT,
    /** Offering failed with an exception: silent; the app logs the exception class only. */
    FAILED,
}

/**
 * "Speak reply" gate. The ONLY route from a model reply to a [SpeechSink]: text that [OutputGuard] ALLOWED and that is
 * not a guard notice. A held reply is never spoken (silence), the toggle is off by default, and nothing else in the app
 * may call a sink. Pure Kotlin, so the JVM tests can run it with a fake sink.
 */
internal object ReplySpeech {
    /** Short chunks keep each request well under the engine's input limit (Android reports it as getMaxSpeechInputLength). */
    const val MAX_CHUNK = 400

    /**
     * The text to speak for [shown], or null for silence. The guard is run AGAIN here on the reply text (the label added for
     * source answers is removed first and must be exactly what [OutputGuard.displayGuarded] adds), and the text is spoken only
     * if it is still allowed and comes back identical. A passed-in [shown] is never trusted on its own.
     * Only the answer is spoken: the "[Generated explanation of ...; check against source]" label stays on screen, where
     * it belongs, and is not read aloud (reading the bracketed label before every source answer would be noise).
     */
    fun speakable(shown: OutputGuard.Shown, sourceLabel: String? = null): String? = check(shown, sourceLabel).first

    /** [speakable] plus whether the fresh guard check timed out. [reguard] is the guard (tests inject a slow clock). */
    private fun check(shown: OutputGuard.Shown, sourceLabel: String?,
                      reguard: (String) -> OutputGuard.Guarded = { OutputGuard.guard(it) }): Pair<String?, Boolean> {
        if (shown.held || shown.reason != null || shown.rule != null) return null to false
        if (OutputGuard.isGuardNotice(shown.text)) return null to false
        val body = if (sourceLabel == null) shown.text else {
            val prefix = "[Generated explanation of $sourceLabel; check against source]\n"
            if (!shown.text.startsWith(prefix)) return null to false
            shown.text.removePrefix(prefix)
        }
        val fresh = try { reguard(body) } catch (t: Throwable) { if (t is VirtualMachineError) throw t; return null to false }
        if (fresh.held) return null to (fresh.reason == OutputGuard.Reason.TIMEOUT)
        if (fresh.text != body) return null to false
        return body.trim().ifEmpty { null } to false
    }

    /**
     * Automatic speech is allowed only while the screen is in the foreground: the lifecycle is at least RESUMED at the
     * moment the reply is offered AND the pause observer has not marked the screen paused. A reply that finishes while
     * the app is in the background is shown and saved but never spoken, not even later.
     */
    fun mayAutoSpeak(atLeastResumed: Boolean, pausedByObserver: Boolean): Boolean = atLeastResumed && !pausedByObserver

    /** Reads a saved on/off flag; a value of the wrong type (a damaged or old preference) counts as OFF. */
    fun safeFlag(read: () -> Boolean): Boolean = try { read() } catch (_: ClassCastException) { false }

    /** Splits at whitespace so no chunk exceeds [max] characters and the words are not changed. */
    fun chunks(text: String, max: Int = MAX_CHUNK): List<String> {
        require(max > 0)
        val out = ArrayList<String>()
        var rest = text.trim()
        while (rest.length > max) {
            var cut = rest.lastIndexOf(' ', max)
            val nl = rest.lastIndexOf('\n', max)
            if (nl > cut) cut = nl
            if (cut <= 0) cut = max
            out.add(rest.substring(0, cut).trim())
            rest = rest.substring(cut).trim()
        }
        if (rest.isNotEmpty()) out.add(rest)
        return out.filter { it.isNotEmpty() }
    }

    /**
     * Speaks [shown] through [sink] only when [enabled] and the reply is still ALLOWED after a fresh guard check. Any speech
     * already in progress is stopped first, including when the new reply is held or the toggle is off, so a held reply never
     * leaves an older reply talking over it. Returns true if anything was spoken.
     */
    fun offer(shown: OutputGuard.Shown, sourceLabel: String?, enabled: Boolean, sink: SpeechSink, foreground: Boolean = true,
              reguard: (String) -> OutputGuard.Guarded = { OutputGuard.guard(it) }): Boolean =
        outcome(shown, sourceLabel, enabled, sink, foreground, reguard) == SpeechOutcome.SPOKEN

    internal fun outcome(shown: OutputGuard.Shown, sourceLabel: String?, enabled: Boolean, sink: SpeechSink, foreground: Boolean,
                         reguard: (String) -> OutputGuard.Guarded = { OutputGuard.guard(it) }): SpeechOutcome {
        sink.stop()
        // The stop above can make the speaker give up (STOP_FAILED, Speak reply now OFF) while [enabled] is still the old
        // value: end the offer here, so the speaker's own notice is the only one (SHAI R4-F2).
        if (!sink.canSpeak) return SpeechOutcome.SILENT
        if (!enabled) return SpeechOutcome.SILENT
        if (!foreground) return SpeechOutcome.SILENT
        val (text, timedOut) = check(shown, sourceLabel, reguard)
        if (text == null) return if (timedOut) SpeechOutcome.CHECK_TIMED_OUT else SpeechOutcome.SILENT
        chunks(text).forEach { sink.speak(it) }
        return SpeechOutcome.SPOKEN
    }

    /** Shown under the Speak reply toggle. Static text: no guard involved, and it makes no claim about any one reply. */
    const val ACCURACY_NOTE = "SHAI is a small offline model and can be wrong. Replies are not fact-checked. This app has no internet access. " +
        "SHAI is not medical advice; in an emergency, contact local emergency services."

    /**
     * The speech notice after an offer. A notice already set (the speaker's own give-up notice, such as STOP_FAILED) always
     * wins: the timeout notice only appears when nothing more important is showing (SHAI R4-F2).
     */
    fun noticeAfterOffer(outcome: SpeechOutcome, current: String?): String? =
        current ?: if (outcome == SpeechOutcome.CHECK_TIMED_OUT) CHECK_TIMED_OUT_NOTICE else null

    /**
     * The status line after generation work: a speech notice that arrived during the work wins, so a give-up (the
     * toggle just turned itself OFF) or a skipped re-check is never hidden behind "Model ready" or "Stopped" (Hope R3 F1).
     */
    fun statusAfterWork(stopped: Boolean, speechNotice: String?): String = speechNotice ?: if (stopped) "Stopped" else "Model ready"

    /** Shown when the second guard check before speaking times out. Fixed text; the reply itself stays on screen. */
    const val CHECK_TIMED_OUT_NOTICE = "This reply was not spoken: its safety re-check took too long. The reply is on screen."

    /**
     * [offer] for the chat screen: speech is optional, so ANY failure while offering (a bug, a broken engine) only means
     * no speech, and the caller still adds and saves the reply. The failure goes to [onFailure] (the app logs only the
     * exception class, never reply text). VirtualMachineError (out of memory) is rethrown so the work path's
     * out-of-memory handling sees it.
     */
    fun offerSafely(shown: OutputGuard.Shown, sourceLabel: String?, enabled: Boolean, sink: SpeechSink, foreground: Boolean,
                    onFailure: (Throwable) -> Unit = {},
                    reguard: (String) -> OutputGuard.Guarded = { OutputGuard.guard(it) }): SpeechOutcome =
        try { outcome(shown, sourceLabel, enabled, sink, foreground, reguard) } catch (t: Throwable) {
            if (t is VirtualMachineError) throw t
            try { onFailure(t) } catch (l: Throwable) { if (l is VirtualMachineError) throw l }
            SpeechOutcome.FAILED
        }
}
