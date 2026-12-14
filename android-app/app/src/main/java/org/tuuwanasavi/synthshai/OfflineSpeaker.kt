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
    /** True only if the engine confirmed it stopped (an ERROR return is false). */
    fun stop(): Boolean
    fun shutdown()
}

/**
 * How an engine's int result code becomes a Boolean (Jupiter R28). Android's speech engine returns SUCCESS (0) or ERROR
 * (-1) from speak(), stop() and setVoice(); only SUCCESS counts as accepted. Kept pure so the JVM tests pin it.
 */
internal object EngineResult {
    const val SUCCESS = 0
    fun accepted(code: Int): Boolean = code == SUCCESS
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
 * confirming the voice, an exception, a speak() error, or a stop() that is not confirmed) it attempts to shut the engine down,
 * reports one status line and stays silent until [retry] (the app calls it when the user turns Speak reply on again).
 * It never falls back to the engine's default voice. The engine starts only on the first chunk.
 * Pure Kotlin (no Android imports) so the JVM tests run it with a fake engine; [create] receives the init callback.
 *
 * Exceptions: every engine call catches Throwable, so a LinkageError or other Error from the separate speech app also
 * means "no speech". Only VirtualMachineError (out of memory, stack overflow) is rethrown on purpose: the app is not
 * healthy then, and the work path's own out-of-memory handling must see it.
 */
internal class OfflineSpeaker(
    private val language: String,
    private val report: (String) -> Unit,
    private val create: (onInit: (Boolean) -> Unit) -> SpeechEngine,
) : SpeechSink {
    companion object {
        // Each notice says what happened and the real way back: the app turns Speak reply OFF when it shows one, and
        // turning it on again calls retry(), which starts a fresh engine with nothing queued.
        const val NO_VOICE = "No offline voice is installed, so Speak reply is now off. Install an offline voice in Android settings, then turn Speak reply on to try again."
        const val UNAVAILABLE = "Speech could not start, so Speak reply is now off. Turn Speak reply on to try again."
        const val SPEAK_FAILED = "Speech failed, so Speak reply is now off. Turn Speak reply on to try again."
        const val STOP_FAILED = "Speech did not confirm it stopped. Speak reply is now off, and the app attempted to shut the voice down. Turn Speak reply on to try again."

        private fun rethrowIfFatal(t: Throwable) { if (t is VirtualMachineError) throw t }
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

    /** True after a give-up, until [retry]. The app shows Speak reply as OFF then. */
    val gaveUp: Boolean get() = unavailable

    /** [SpeechSink.canSpeak]: false after a give-up, until [retry]. */
    override val canSpeak: Boolean get() = !unavailable

    /**
     * Stops speech and forgets anything still waiting for the engine, so a late init cannot speak it. Never throws. If the
     * engine does not CONFIRM the stop (an ERROR return or an exception), speech may still be playing, so the engine is
     * invalidated (nothing more is sent to it), the pending work is dropped, the app ATTEMPTS to shut it down and
     * STOP_FAILED is reported once. Android's shutdown() returns nothing and may throw, so the shutdown is never claimed
     * as confirmed.
     */
    override fun stop() {
        waiting.clear()
        val e = engine ?: return
        if (!ready) return  // nothing was handed to the engine yet; the queue above was all there was
        val ok = try { e.stop() } catch (t: Throwable) { rethrowIfFatal(t); false }
        if (!ok) giveUp(STOP_FAILED)
    }

    /** Releases the engine. Best effort: Android's shutdown() returns nothing, and a throw is swallowed (never confirmed). */
    fun shutdown() {
        epoch++
        waiting.clear()
        val e = engine
        engine = null
        ready = false
        try { e?.shutdown() } catch (t: Throwable) { rethrowIfFatal(t) }
    }

    /**
     * A deliberate retry after a give-up (the user turned Speak reply on again): forget the old engine and anything
     * queued, and let the next reply start a fresh engine. Late callbacks from the old engine are ignored (epoch).
     */
    fun retry() {
        shutdown()
        unavailable = false
    }

    private fun start() {
        val mine = ++epoch
        earlyInit = null
        val created = try {
            create { ok -> onInitCallback(mine, ok) }
        } catch (t: Throwable) {
            rethrowIfFatal(t)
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
        } catch (t: Throwable) {  // a misbehaving engine must not crash the app or speak
            rethrowIfFatal(t)
            giveUp(UNAVAILABLE)
        }
    }

    private fun say(chunk: String) {
        val ok = try { engine?.speak(chunk, "shai-reply-" + (counter++)) == true } catch (t: Throwable) { rethrowIfFatal(t); false }
        if (!ok) giveUp(SPEAK_FAILED)
    }

    private fun giveUp(message: String) {
        val first = !unavailable
        unavailable = true
        shutdown()
        if (first) report(message)
    }
}
