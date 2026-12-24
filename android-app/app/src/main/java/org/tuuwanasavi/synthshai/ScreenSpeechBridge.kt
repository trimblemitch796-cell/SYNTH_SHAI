package org.tuuwanasavi.synthshai

/**
 * Hands one speech chunk to the screen's speaker. Used by ChatGenerationViewModel's screen-aware sink, which forwards to
 * whichever screen is attached and stays silent while none is (e.g. during a rotation). Kept outside MainActivity.kt so the
 * screen file itself still never calls a sink directly (only ReplySpeech.offerSafely reaches speech).
 */
internal fun speakOnSink(sink: SpeechSink, chunk: String) {
    sink.speak(chunk)
}
