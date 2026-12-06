package org.tuuwanasavi.synthshai

import android.annotation.TargetApi
import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer

/** One foreground wake window; callers and recognizer callbacks run on the main thread. */
@TargetApi(33)
class ForegroundWakeListener(
    private val activity: Activity,
    private val onStatus: (String) -> Unit,
    private val onMatch: () -> Unit,
    private val onEnd: (String) -> Unit
) {
    private val window = WakeWindow()
    private val handler = Handler(Looper.getMainLooper())
    private var recognizer: SpeechRecognizer? = null
    val armed: Boolean get() = window.isArmed()

    fun start(language: String) {
        stop()
        window.arm(SystemClock.elapsedRealtime())
        handler.postDelayed({ end("Wake listening timed out. Tap to arm again.") }, WakeWindow.WINDOW_MS)
        listen(language)
    }

    fun stop() {
        // Revoke the attempt before cancellation can produce another recognizer callback.
        window.cancel()
        handler.removeCallbacksAndMessages(null)
        releaseRecognizer()
    }

    private fun releaseRecognizer() {
        val old = recognizer ?: return
        recognizer = null
        runCatching { old.cancel() }
        runCatching { old.destroy() }
    }

    private fun end(reason: String) {
        stop()
        onEnd(reason)
    }

    private fun listen(language: String) {
        val attempt = window.nextAttempt(SystemClock.elapsedRealtime())
        if (attempt == null) {
            end("Wake listening ended. Tap to arm again.")
            return
        }
        try {
            val service = SpeechRecognizer.createOnDeviceSpeechRecognizer(activity)
            recognizer = service
            service.setRecognitionListener(listener(attempt, language))
            onStatus("Preparing the microphone for the wake phrase…")
            if (!window.isCurrent(attempt)) return
            service.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, language)
                putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false)
            })
        } catch (error: RuntimeException) {
            if (window.isCurrent(attempt)) end("On-device wake recognition unavailable: ${error.javaClass.simpleName}.")
        }
    }

    private fun listener(attempt: Long, language: String) = object : RecognitionListener {
        private var ready = false

        override fun onReadyForSpeech(params: Bundle?) {
            if (!window.isCurrent(attempt)) return
            ready = true
            onStatus("Wake listening is on. Say “Wake up, SHAI”, then pause.")
        }

        override fun onResults(results: Bundle?) {
            if (!window.isCurrent(attempt)) return
            val finalText = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
            finish(finalText)
        }

        override fun onError(error: Int) {
            if (!window.isCurrent(attempt)) return
            when (error) {
                SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> finish(null)
                else -> end("Wake listening stopped. On-device recognizer error $error.")
            }
        }

        private fun finish(finalText: String?) {
            when (window.finishAttempt(attempt, SystemClock.elapsedRealtime(), ready, finalText)) {
                WakeWindow.Result.STALE -> return
                WakeWindow.Result.MATCH -> {
                    stop()
                    // Allow the speech service to release its audio session. Stop or
                    // foreground exit can still cancel this pending handoff.
                    handler.postDelayed({ onMatch() }, RETRY_DELAY_MS)
                    onStatus("Wake phrase heard. Preparing the question microphone…")
                }
                WakeWindow.Result.ENDED -> end("Wake listening ended. Tap to arm again.")
                WakeWindow.Result.RETRY -> {
                    releaseRecognizer()
                    handler.postDelayed({ if (armed) listen(language) }, RETRY_DELAY_MS)
                    onStatus("Waiting for the microphone to reopen…")
                }
            }
        }

        override fun onBeginningOfSpeech() {}
        override fun onRmsChanged(rmsdB: Float) {}
        override fun onBufferReceived(buffer: ByteArray?) {}
        override fun onEndOfSpeech() {}
        override fun onPartialResults(partialResults: Bundle?) {}
        override fun onEvent(eventType: Int, params: Bundle?) {}
    }

    private companion object {
        const val RETRY_DELAY_MS = 400L
    }
}
