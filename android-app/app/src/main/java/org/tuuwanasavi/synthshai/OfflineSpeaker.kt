package org.tuuwanasavi.synthshai

/** What the app needs to know about one text-to-speech voice. Built from Android's Voice by [AndroidSpeechEngine]. */
internal data class VoiceInfo(val name: String, val language: String, val needsNetwork: Boolean, val installed: Boolean)

/** The few engine calls the speaker uses. The Android implementation is [AndroidSpeechEngine]; tests use a fake. */
internal interface SpeechEngine {
    /** Every voice the engine offers. May throw. */
    fun voices(): Collection<VoiceInfo>
    /** True only if the engine accepted the named voice. */
    fun setVoice(name: String): Boolean
    /** The voice the engine will actually use now, re-read after [setVoice]. */
    fun currentVoice(): VoiceInfo?
    fun setRate(rate: Float)
    /** True only if the engine accepted the text for speaking (an ERROR return is false). */
    fun speak(chunk: String, id: String): Boolean
    fun stop()
    fun shutdown()
}

/** Pure voice rules: only an installed voice that needs no network may be used, and the engine must confirm it. */
internal object VoiceChoice {
    fun pick(voices: Collection<VoiceInfo>, language: String): VoiceInfo? {
        val usable = voices.filter { !it.needsNetwork && it.installed }
        return usable.firstOrNull { it.language == language } ?: usable.firstOrNull { it.language == "en" }
    }

    /** After setVoice: the engine's current voice must be exactly the chosen one, still offline and installed. */
    fun confirmed(chosen: VoiceInfo, current: VoiceInfo?): Boolean =
        current != null && current.name == chosen.name && !current.needsNetwork && current.installed
}

/**
 * Speaks chunks through an offline voice, failing SAFE: on any problem (init failure, no offline voice, the engine not
 * confirming the voice, an exception, a speak() error) it shuts the engine down, reports one status line and stays silent
 * until the app is reopened. It never falls back to the engine's default voice. The engine starts only on the first chunk.
 * Pure Kotlin (no Android imports) so the JVM tests run it with a fake engine; [create] receives the init callback.
 */
internal class OfflineSpeaker(
    private val language: String,
    private val report: (String) -> Unit,
    private val create: (onInit: (Boolean) -> Unit) -> SpeechEngine,
) : SpeechSink {
    companion object {
        const val NO_VOICE = "No offline voice is installed for speech. Install one in Android settings, or turn Speak reply off."
        const val UNAVAILABLE = "Speech is unavailable on this phone."
        const val SPEAK_FAILED = "Speech failed, so it stays off until the app is reopened."
    }

    private var engine: SpeechEngine? = null
    private var ready = false
    private var unavailable = false
    private var epoch = 0          // bumped on shutdown / give-up, so a late init callback from an old engine is ignored
    private var earlyInit: Boolean? = null  // init callback that arrived before create() returned
    private val waiting = ArrayDeque<String>()
    private var counter = 0

    override fun speak(chunk: String) {
        if (unavailable) return
        if (engine == null) start()
        if (unavailable) return  // the engine failed while it was being created
        if (ready) say(chunk) else waiting.addLast(chunk)
    }

    /** Stops speech and forgets anything still waiting for the engine, so a late init cannot speak it. */
    override fun stop() {
        waiting.clear()
        try { engine?.stop() } catch (_: Exception) { /* stopping must never crash the app */ }
    }

    fun shutdown() {
        epoch++
        waiting.clear()
        val e = engine
        engine = null
        ready = false
        try { e?.shutdown() } catch (_: Exception) { }
    }

    private fun start() {
        val mine = ++epoch
        earlyInit = null
        val created = try {
            create { ok -> onInitCallback(mine, ok) }
        } catch (_: Exception) {
            giveUp(UNAVAILABLE)
            return
        }
        engine = created
        val early = earlyInit
        earlyInit = null
        if (early != null && mine == epoch) handleInit(early)
    }

    private fun onInitCallback(mine: Int, ok: Boolean) {
        if (mine != epoch) return                 // the speaker was shut down or gave up since: say nothing
        if (engine == null) { earlyInit = ok; return }  // create() has not returned yet; start() will handle it
        handleInit(ok)
    }

    private fun handleInit(ok: Boolean) {
        val e = engine ?: return
        try {
            if (!ok) { giveUp(UNAVAILABLE); return }
            val voice = VoiceChoice.pick(e.voices(), language)
            if (voice == null) { giveUp(NO_VOICE); return }
            if (!e.setVoice(voice.name) || !VoiceChoice.confirmed(voice, e.currentVoice())) { giveUp(NO_VOICE); return }
            e.setRate(0.95f)  // steady, slightly slower than default
            ready = true
            while (waiting.isNotEmpty() && ready) say(waiting.removeFirst())
        } catch (_: Exception) {  // a misbehaving engine must not crash the app or speak
            giveUp(UNAVAILABLE)
        }
    }

    private fun say(chunk: String) {
        val ok = try { engine?.speak(chunk, "shai-reply-" + (counter++)) == true } catch (_: Exception) { false }
        if (!ok) giveUp(SPEAK_FAILED)
    }

    private fun giveUp(message: String) {
        val first = !unavailable
        unavailable = true
        shutdown()
        if (first) report(message)
    }
}
