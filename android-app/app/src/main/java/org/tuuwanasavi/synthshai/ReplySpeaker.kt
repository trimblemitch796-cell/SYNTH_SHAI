package org.tuuwanasavi.synthshai

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.Voice
import java.util.Locale

/**
 * Android's built-in text-to-speech, used only through [ReplySpeech.offer]. No INTERNET permission is needed or added.
 * The engine is a separate app, so the app also refuses any voice that needs a network or is not installed: if no offline
 * voice exists it stays silent and says so. The engine starts only when the first reply is to be spoken.
 */
internal class TtsReplySpeaker(context: Context, private val report: (String) -> Unit) : SpeechSink {
    private val appContext = context.applicationContext
    private var tts: TextToSpeech? = null
    private var ready = false
    private var unavailable = false
    private val waiting = ArrayDeque<String>()
    private var counter = 0

    override fun speak(chunk: String) {
        if (unavailable) return
        if (tts == null) start()
        if (ready) say(chunk) else waiting.addLast(chunk)
    }

    override fun stop() {
        waiting.clear()
        tts?.stop()
    }

    fun shutdown() {
        waiting.clear()
        tts?.shutdown()
        tts = null
        ready = false
    }

    private fun start() {
        // The callback runs on the main thread after the constructor returns, so the field is set by then.
        tts = TextToSpeech(appContext) { status -> onInit(status) }
    }

    private fun onInit(status: Int) {
        val engine = tts
        if (status != TextToSpeech.SUCCESS || engine == null) { giveUp("Speech is unavailable on this phone."); return }
        val voice = offlineVoice(engine)
        if (voice == null) { giveUp("No offline voice is installed for speech. Install one in Android settings, or turn Speak reply off."); return }
        engine.setVoice(voice)
        engine.setSpeechRate(0.95f)  // steady, slightly slower than default
        ready = true
        while (waiting.isNotEmpty()) say(waiting.removeFirst())
    }

    private fun say(chunk: String) {
        tts?.speak(chunk, TextToSpeech.QUEUE_ADD, null, "shai-reply-" + (counter++))
    }

    private fun giveUp(message: String) {
        unavailable = true
        waiting.clear()
        tts?.shutdown()
        tts = null
        ready = false
        report(message)
    }

    private fun offlineVoice(engine: TextToSpeech): Voice? {
        val usable = engine.voices.orEmpty().filter {
            !it.isNetworkConnectionRequired && !it.features.orEmpty().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)
        }
        val language = Locale.getDefault().language
        return usable.firstOrNull { it.locale.language == language } ?: usable.firstOrNull { it.locale.language == "en" }
    }
}
