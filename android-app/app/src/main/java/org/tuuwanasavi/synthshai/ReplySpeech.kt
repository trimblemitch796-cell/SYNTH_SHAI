package org.tuuwanasavi.synthshai

/** Where speakable text goes. The Android implementation is [TtsReplySpeaker]; tests use a fake. */
internal interface SpeechSink {
    fun speak(chunk: String)
    fun stop()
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
    fun speakable(shown: OutputGuard.Shown, sourceLabel: String? = null): String? {
        if (shown.held || shown.reason != null || shown.rule != null) return null
        if (OutputGuard.isGuardNotice(shown.text)) return null
        val body = if (sourceLabel == null) shown.text else {
            val prefix = "[Generated explanation of $sourceLabel; check against source]\n"
            if (!shown.text.startsWith(prefix)) return null
            shown.text.removePrefix(prefix)
        }
        val fresh = try { OutputGuard.guard(body) } catch (_: Throwable) { return null }
        if (fresh.held || fresh.text != body) return null
        return body.trim().ifEmpty { null }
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
    fun offer(shown: OutputGuard.Shown, sourceLabel: String?, enabled: Boolean, sink: SpeechSink, foreground: Boolean = true): Boolean {
        sink.stop()
        if (!enabled) return false
        if (!foreground) return false
        val text = speakable(shown, sourceLabel) ?: return false
        chunks(text).forEach { sink.speak(it) }
        return true
    }

    /**
     * [offer] for the chat screen: speech is optional, so ANY failure while offering (a bug, a broken engine) only means
     * no speech, and the caller still adds and saves the reply. VirtualMachineError (out of memory) is rethrown so the
     * work path's out-of-memory handling sees it.
     */
    fun offerSafely(shown: OutputGuard.Shown, sourceLabel: String?, enabled: Boolean, sink: SpeechSink, foreground: Boolean): Boolean =
        try { offer(shown, sourceLabel, enabled, sink, foreground) } catch (t: Throwable) { if (t is VirtualMachineError) throw t; false }
}
