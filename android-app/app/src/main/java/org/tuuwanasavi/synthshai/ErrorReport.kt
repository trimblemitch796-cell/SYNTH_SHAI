package org.tuuwanasavi.synthshai

/**
 * Turns an exception into a fixed, friendly status message plus a local error code. The exception's own text is never
 * shown on screen. MainActivity writes one line to logcat (no file, no network): error code and exception class only.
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

    /**
     * One line for logcat. Never shown on screen. Round 4 fix (SHAI found the debug scrubber leaked secrets): NO exception
     * message is logged in ANY build. Only explicitly chosen safe fields: the error code, the exception class and, in
     * debug builds, the class of its cause. Prompts and model text are never passed here.
     */
    fun logLine(error: UserError, e: Throwable, debug: Boolean): String {
        val base = error.code + " " + e.javaClass.simpleName
        val cause = e.cause?.javaClass?.simpleName
        return if (debug && cause != null) "$base cause=$cause" else base
    }
}
