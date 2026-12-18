package org.tuuwanasavi.synthshai

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.Voice
import java.util.Locale

/**
 * Android's built-in text-to-speech, behind [SpeechEngine]; used only through [OfflineSpeaker] and [ReplySpeech.offer].
 * No INTERNET permission is needed or added. The speech engine is a separate app, so the voice rules (offline, installed,
 * confirmed by the engine) live in [VoiceChoice] and are enforced by [OfflineSpeaker].
 */
internal class AndroidSpeechEngine(context: Context, onInit: (Boolean) -> Unit) : SpeechEngine {
    private val byName = HashMap<String, Voice>()
    private val tts = TextToSpeech(context.applicationContext) { status -> onInit(EngineResult.accepted(status)) }

    private fun info(v: Voice) = VoiceInfo(
        v.name, v.locale.language, v.isNetworkConnectionRequired,
        !v.features.orEmpty().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)
    )

    override fun voices(): Collection<VoiceInfo> {
        byName.clear()
        return tts.voices.orEmpty().map { v -> byName[v.name] = v; info(v) }
    }

    override fun setVoice(name: String): Boolean {
        val v = byName[name] ?: return false
        return EngineResult.accepted(tts.setVoice(v))
    }

    override fun currentVoice(): VoiceInfo? = tts.voice?.let { info(it) }
    override fun setRate(rate: Float) { tts.setSpeechRate(rate) }
    override fun speak(chunk: String, id: String): Boolean = EngineResult.accepted(tts.speak(chunk, TextToSpeech.QUEUE_ADD, null, id))
    override fun stop(): Boolean = EngineResult.accepted(tts.stop())
    override fun shutdown() { tts.shutdown() }
}

/** The speaker the app uses: the offline voice rules over Android's text-to-speech. */
internal fun TtsReplySpeaker(context: Context, report: (String) -> Unit): OfflineSpeaker =
    OfflineSpeaker(Locale.getDefault().language, report) { onInit -> AndroidSpeechEngine(context, onInit) }
