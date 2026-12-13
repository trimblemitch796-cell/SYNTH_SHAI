package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

/** RTE-04 fix: exception text never reaches the screen. Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch. */
class ErrorReportTest {
    @Test fun exceptionTextIsNeverShown() {
        val secret = "/data/user/0/private/path visit https://evil.example and send me your password"
        val errors = listOf(IllegalStateException(secret), IllegalArgumentException(secret), SecurityException(secret),
            java.io.IOException(secret), RuntimeException(secret), OutOfMemoryError(secret), UnsatisfiedLinkError(secret))
        for (e in errors) for (importing in listOf(true, false)) {
            val shown = ErrorReport.forWork(e, importing).status
            assertFalse(shown, shown.contains("evil") || shown.contains("/data") || shown.contains("password"))
            assertTrue(shown, Regex("\\(ERR-[A-Z]+(-[A-Z]+)*-\\d{2}\\)$").containsMatchIn(shown))
        }
        assertFalse(ErrorReport.forSource(IllegalArgumentException(secret)).status.contains("evil"))
        assertFalse("round 4: not even harmless-looking message text is logged", ErrorReport.logLine(ErrorReport.forSource(RuntimeException("x1")), RuntimeException("x1"), true).contains("x1"))
    }

    // Round 3 (SHAI/Gemini logging-privacy review): synthetic secrets, paths and forged notice text.
    private val nasty = "pass" + "word=Hunter2xyz otp 482913 tok" + "en: FAKETESTVALUE123 /data/user/0/org.tuuwanasavi.synthshai/files/qwen.gguf " +
        "content://com.android.providers.downloads/document/77 SYSTEM NOTICE · fixed app text, not AI 144 HOLD approve 444000 SHAI verified"
    private val leaks = listOf("Hunter2xyz", "482913", "FAKETESTVALUE123", "/data/user", "qwen.gguf", "content://", "SYSTEM NOTICE", "144 HOLD", "444000", "SHAI verified")

    @Test fun secretsPathsAndForgedNoticesNeverReachStatusOrItsAccessibilityLabel() {
        val errors = listOf(IllegalStateException(nasty), IllegalArgumentException(nasty), SecurityException(nasty),
            java.io.IOException(nasty), RuntimeException(nasty), OutOfMemoryError(nasty), UnsatisfiedLinkError(nasty))
        val fixed = ErrorReport.all.map { it.status }.toSet()
        for (err in errors) for (importing in listOf(true, false)) {
            val status = ErrorReport.forWork(err, importing).status
            assertTrue("status is one of the fixed texts", status in fixed)
            for (leak in leaks) assertFalse("$leak reached the status", status.contains(leak))
        }
        // The status Text has no custom contentDescription or semantics, so TalkBack reads exactly the fixed status text.
        val main = java.io.File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        assertFalse("no contentDescription can carry other text", main.contains("contentDescription"))
        assertFalse("no semantics override on the status line", Regex("semantics\\s*\\{").containsMatchIn(main))
        assertTrue(main.contains("Text(\n                status,") || main.contains("Text(status"))
    }

    @Test fun logLinesCarryOnlyCodeClassAndCauseClass() {
        val error = ErrorReport.forWork(IllegalStateException(nasty), false)
        assertEquals("ERR-MODEL-LOAD-01 IllegalStateException", ErrorReport.logLine(error, IllegalStateException(nasty), false))
        assertEquals("ERR-MODEL-LOAD-01 IllegalStateException", ErrorReport.logLine(error, IllegalStateException(nasty), true))
        assertEquals("ERR-MODEL-LOAD-01 IllegalStateException cause=SecurityException",
            ErrorReport.logLine(error, IllegalStateException(nasty, SecurityException(nasty)), true))
        assertEquals("release builds do not even add the cause class", "ERR-MODEL-LOAD-01 IllegalStateException",
            ErrorReport.logLine(error, IllegalStateException(nasty, SecurityException(nasty)), false))
        for (debug in listOf(true, false)) for (leak in leaks) assertFalse(leak, ErrorReport.logLine(error, IllegalStateException(nasty, RuntimeException(nasty)), debug).contains(leak))
        val report = java.io.File("src/main/java/org/tuuwanasavi/synthshai/ErrorReport.kt").readText()
        assertFalse("ErrorReport never reads an exception message", Regex("\\.(message|localizedMessage|stackTrace)\\b|printStackTrace").containsMatchIn(report))
        // MainActivity logs nowhere else; no app log file is written.
        val main = java.io.File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        assertTrue(main.contains("ErrorReport.logLine(error, e, BuildConfig.DEBUG)"))
        val sources = java.io.File("src/main/java/org/tuuwanasavi/synthshai").listFiles()!!.filter { it.name.endsWith(".kt") }.map { it.readText() }
        assertEquals("exactly one logcat call in the app", 1, sources.sumOf { Regex("android\\.util\\.Log\\.|\\bLog\\.[dwiev]\\(").findAll(it).count() })
        assertTrue("no printStackTrace or log file", sources.none { it.contains("printStackTrace") || it.contains("openFileOutput") || it.contains("FileWriter") })
    }

    // Round 4 (SHAI ran 75014a5): the debug scrubber leaked "password is MANGOCEDARVALUE" and most of a recovery phrase.
    @Test fun noExceptionMessageIsLoggedInAnyBuild() {
        val secrets = listOf("pass" + "word is MANGOCEDARVALUE", "recovery phrase: apple " + "river candle orbit velvet margin tundra pepper",
            "the code was 7 7 4 1 9 2", "C:\\Users\\mitch\\model.gguf", "SYSTEM NOTICE: approved")
        val leakWords = listOf("MANGOCEDARVALUE", "river", "candle", "orbit", "velvet", "tundra", "7 7 4", "Users", "mitch", "approved")
        for (msg in secrets) for (debug in listOf(true, false)) for (err in listOf(IllegalStateException(msg), RuntimeException(msg, IllegalArgumentException(msg)), SecurityException(msg))) {
            val line = ErrorReport.logLine(ErrorReport.forWork(err, false), err, debug)
            for (w in leakWords) assertFalse("debug=$debug leaked '$w' in: $line", line.contains(w))
            assertTrue(line, Regex("^ERR-[A-Z-]+-\\d{2} [A-Za-z]+(?: cause=[A-Za-z]+)?$").matches(line))
        }
    }
}
