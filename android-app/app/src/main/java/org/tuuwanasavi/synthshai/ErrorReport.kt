package org.tuuwanasavi.synthshai

/**
 * Turns an exception into a fixed, friendly status message plus a local error code. The exception's own text is never
 * shown on screen. MainActivity writes one line to logcat (no file, no network): release builds log only the code and
 * the exception class; debug builds add a scrubbed message capped at [LOG_MAX] characters.
 * Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 */
internal data class UserError(val code: String, val message: String) {
    val status: String get() = "$message ($code)"
}

internal object ErrorReport {
    val all = listOf(
        UserError("ERR-MEMORY-01", "The app ran out of memory. Close other apps and try a shorter message."),
        UserError("ERR-NATIVE-01", "The on-device engine could not start on this phone."),
        UserError("ERR-MODEL-ACCESS-01", "Access to the model file was denied. Select the downloaded GGUF again."),
        UserError("ERR-MODEL-VERIFY-01", "This file is not the required Qwen2.5-0.5B-Instruct Q4_K_M GGUF, or it was changed."),
        UserError("ERR-MODEL-IMPORT-01", "The model file could not be copied. Check free space and select the downloaded GGUF again."),
        UserError("ERR-MODEL-LOAD-01", "The model could not run. Try again, or select the model file again."),
        UserError("ERR-SOURCE-01", "Source unavailable; no answer generated.")
    )
    private fun byCode(code: String) = all.first { it.code == code }

    /** [importing] is true while a picked model file is being checked and copied. */
    fun forWork(e: Throwable, importing: Boolean): UserError = when {
        e is OutOfMemoryError -> byCode("ERR-MEMORY-01")
        e is LinkageError -> byCode("ERR-NATIVE-01")
        e is SecurityException -> byCode("ERR-MODEL-ACCESS-01")
        e is IllegalArgumentException -> byCode("ERR-MODEL-VERIFY-01")
        importing -> byCode("ERR-MODEL-IMPORT-01")
        else -> byCode("ERR-MODEL-LOAD-01")
    }

    fun forSource(@Suppress("UNUSED_PARAMETER") e: Throwable): UserError = byCode("ERR-SOURCE-01")

    const val LOG_MAX = 160

    private val SCRUB = listOf(
        Regex("(?i)content://\\S+") to "<uri>",
        Regex("(?:[A-Za-z]:)?[/\\\\][^\\s:]+") to "<path>",
        Regex("(?i)(password|passcode|passwd|otp|pin|token|secret|key|seed|phrase|mật khẩu|mat khau)\\s*[:=]?\\s*\\S+") to "$1 <redacted>",
        Regex("\\b\\d{4,}\\b") to "<number>",
        Regex("(?i)144 HOLD|SYSTEM NOTICE|444000|SHAI verified") to "<notice-like>"
    )

    /** Removes paths, URIs, secret-looking values, long numbers and notice-like text, then caps the length. */
    fun scrub(text: String): String = SCRUB.fold(text) { t, (re, to) -> re.replace(t, to) }.replace(Regex("\\s+"), " ").take(LOG_MAX)

    /**
     * One line for logcat. Never shown on screen. [debug] is BuildConfig.DEBUG: release builds get the code and the
     * exception class only; debug builds also get the scrubbed message. Prompts and model text are never passed here.
     */
    fun logLine(error: UserError, e: Throwable, debug: Boolean): String {
        val base = error.code + " " + e.javaClass.simpleName
        return if (debug) base + ": " + scrub(e.message ?: "") else base
    }
}
