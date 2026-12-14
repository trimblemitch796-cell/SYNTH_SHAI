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

    /** The text to speak for [shown], or null for silence (held, notice, blank). */
    fun speakable(shown: OutputGuard.Shown): String? {
        if (shown.held || shown.reason != null || shown.rule != null) return null
        if (OutputGuard.isGuardNotice(shown.text)) return null
        return shown.text.trim().ifEmpty { null }
    }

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

    /** Speaks [shown] through [sink] only when [enabled] and the reply was ALLOWED. Returns true if anything was spoken. */
    fun offer(shown: OutputGuard.Shown, enabled: Boolean, sink: SpeechSink): Boolean {
        if (!enabled) return false
        val text = speakable(shown) ?: return false
        sink.stop()  // a newer reply replaces an older one that is still being read out
        chunks(text).forEach { sink.speak(it) }
        return true
    }
}
