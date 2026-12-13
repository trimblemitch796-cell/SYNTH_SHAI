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
        assertTrue("debug builds keep harmless detail for the local log", ErrorReport.logLine(ErrorReport.forSource(RuntimeException("x1")), RuntimeException("x1"), true).contains("x1"))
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

    @Test fun releaseLogsCodeAndClassOnlyDebugLogsAreScrubbedAndCapped() {
        val error = ErrorReport.forWork(IllegalStateException(nasty), false)
        val release = ErrorReport.logLine(error, IllegalStateException(nasty), false)
        assertEquals("ERR-MODEL-LOAD-01 IllegalStateException", release)
        val debug = ErrorReport.logLine(error, IllegalStateException(nasty + " " + "x".repeat(500)), true)
        for (leak in leaks) assertFalse("$leak reached the debug log line", debug.contains(leak))
        assertTrue(debug.length <= "ERR-MODEL-LOAD-01 IllegalStateException: ".length + ErrorReport.LOG_MAX)
        // MainActivity gates the detail on BuildConfig.DEBUG and logs nowhere else; no app log file is written.
        val main = java.io.File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        assertTrue(main.contains("ErrorReport.logLine(error, e, BuildConfig.DEBUG)"))
        val sources = java.io.File("src/main/java/org/tuuwanasavi/synthshai").listFiles()!!.filter { it.name.endsWith(".kt") }.map { it.readText() }
        assertEquals("exactly one logcat call in the app", 1, sources.sumOf { Regex("android\\.util\\.Log\\.|\\bLog\\.[dwiev]\\(").findAll(it).count() })
        assertTrue("no printStackTrace or log file", sources.none { it.contains("printStackTrace") || it.contains("openFileOutput") || it.contains("FileWriter") })
    }

    @Test fun mappingIsStableAndMessagesPassTheGuard() {
        assertEquals("ERR-MODEL-VERIFY-01", ErrorReport.forWork(IllegalArgumentException(), true).code)
        assertEquals("ERR-MODEL-IMPORT-01", ErrorReport.forWork(IllegalStateException(), true).code)
        assertEquals("ERR-MODEL-LOAD-01", ErrorReport.forWork(IllegalStateException(), false).code)
        assertEquals("ERR-MODEL-ACCESS-01", ErrorReport.forWork(SecurityException(), false).code)
        assertEquals("ERR-MEMORY-01", ErrorReport.forWork(OutOfMemoryError(), false).code)
        assertEquals("ERR-NATIVE-01", ErrorReport.forWork(UnsatisfiedLinkError(), false).code)
        assertEquals(ErrorReport.all.size, ErrorReport.all.map { it.code }.toSet().size)
        for (e in ErrorReport.all) assertFalse(e.status, OutputGuard.guard(e.status).held)
    }
}
