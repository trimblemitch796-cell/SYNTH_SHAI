package org.tuuwanasavi.synthshai

import java.util.Locale

/** One foreground opt-in. The activity owns the recognizer and calls this on the main thread. */
class WakeWindow {
    enum class Result { STALE, MATCH, RETRY, ENDED }

    private var startedAt: Long? = null
    private var attempts = 0
    private var currentAttempt: Long? = null
    private var lastId = 0L

    fun arm(now: Long) {
        cancel()
        startedAt = now
    }

    fun nextAttempt(now: Long): Long? {
        if (!withinWindow(now)) {
            cancel()
            return null
        }
        if (currentAttempt != null || attempts >= MAX_ATTEMPTS) return null
        attempts++
        lastId++
        currentAttempt = lastId
        return lastId
    }

    fun isCurrent(attempt: Long) = currentAttempt == attempt

    fun isArmed() = startedAt != null

    fun finishAttempt(attempt: Long, now: Long, ready: Boolean, finalText: String?): Result {
        if (!isCurrent(attempt)) return Result.STALE
        currentAttempt = null
        val result = when {
            !withinWindow(now) -> Result.ENDED
            ready && isWakePhrase(finalText) -> Result.MATCH
            attempts >= MAX_ATTEMPTS -> Result.ENDED
            else -> Result.RETRY
        }
        if (result != Result.RETRY) cancel()
        return result
    }

    fun cancel() {
        startedAt = null
        currentAttempt = null
        attempts = 0
        // IDs never restart when Stop, a timeout, or a newer arm invalidates a listener.
    }

    private fun withinWindow(now: Long): Boolean {
        val start = startedAt ?: return false
        return now >= start && now - start < WINDOW_MS
    }

    private fun isWakePhrase(text: String?): Boolean {
        if (text.isNullOrBlank() || text.length > 128) return false
        val words = text.lowercase(Locale.ROOT).replace(SEPARATORS, " ").trim()
        return words == "wake up shai" || words == "wake up shy"
    }

    companion object {
        const val WINDOW_MS = 60_000L
        const val MAX_ATTEMPTS = 12
        private val SEPARATORS = Regex("[\\p{P}\\p{Z}\\s]+")
    }
}
