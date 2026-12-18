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

    @Test fun allCatalogHasUniqueCodesAndExpectedStatusFormat() {
        val expectedCodes = listOf(
            "ERR-MEMORY-01",
            "ERR-NATIVE-01",
            "ERR-MODEL-ACCESS-01",
            "ERR-MODEL-VERIFY-01",
            "ERR-MODEL-IMPORT-01",
            "ERR-MODEL-LOAD-01",
            "ERR-SOURCE-01",
        )
        assertEquals(expectedCodes, ErrorReport.all.map { it.code })
        assertEquals(expectedCodes.size, ErrorReport.all.map { it.code }.toSet().size)
        for (item in ErrorReport.all) {
            assertTrue("message should not be blank for ${item.code}", item.message.isNotBlank())
            assertEquals("${item.message} (${item.code})", item.status)
        }
    }

    @Test fun forWorkMapsSpecificExceptionTypesRegardlessOfImportingFlag() {
        val cases = listOf(
            OutOfMemoryError("oom") to "ERR-MEMORY-01",
            LinkageError("link") to "ERR-NATIVE-01",
            UnsatisfiedLinkError("jni") to "ERR-NATIVE-01",
            NoClassDefFoundError("missing") to "ERR-NATIVE-01",
            SecurityException("denied") to "ERR-MODEL-ACCESS-01",
            IllegalArgumentException("bad") to "ERR-MODEL-VERIFY-01",
            NumberFormatException("nan") to "ERR-MODEL-VERIFY-01",
        )
        for ((err, expectedCode) in cases) {
            for (importing in listOf(true, false)) {
                val mapped = ErrorReport.forWork(err, importing)
                assertEquals(
                    "${err.javaClass.simpleName} (importing=$importing)",
                    expectedCode,
                    mapped.code,
                )
            }
        }
    }

    @Test fun forWorkFallbackDistinguishesImportingAndLoading() {
        val fallbacks = listOf(
            java.io.IOException("disk full"),
            IllegalStateException("bad state"),
            RuntimeException("boom"),
            Exception("checked"),
        )
        for (err in fallbacks) {
            assertEquals(
                "importing=true should map ${err.javaClass.simpleName} to ERR-MODEL-IMPORT-01",
                "ERR-MODEL-IMPORT-01",
                ErrorReport.forWork(err, importing = true).code,
            )
            assertEquals(
                "importing=false should map ${err.javaClass.simpleName} to ERR-MODEL-LOAD-01",
                "ERR-MODEL-LOAD-01",
                ErrorReport.forWork(err, importing = false).code,
            )
        }
    }

    @Test fun forSourceAlwaysReturnsSourceErrorRegardlessOfThrowableType() {
        val errors = listOf(
            OutOfMemoryError("oom"),
            LinkageError("link"),
            SecurityException("denied"),
            IllegalArgumentException("bad"),
            java.io.IOException("io"),
            RuntimeException("rt"),
        )
        for (err in errors) {
            val mapped = ErrorReport.forSource(err)
            assertEquals("ERR-SOURCE-01", mapped.code)
            assertEquals("Source unavailable; no answer generated. (ERR-SOURCE-01)", mapped.status)
        }
    }

    @Test fun logLineIncludesOnlyDirectCauseClassInDebugAndNeverInRelease() {
        val root = SecurityException("secret-root-token")
        val middle = IllegalStateException("secret-middle-token", root)
        val outer = RuntimeException("secret-outer-token", middle)
        val error = ErrorReport.forWork(outer, importing = false)

        val debugLine = ErrorReport.logLine(error, outer, debug = true)
        assertEquals("ERR-MODEL-LOAD-01 RuntimeException cause=IllegalStateException", debugLine)
        assertFalse("grandchild cause class must not appear", debugLine.contains("SecurityException"))
        assertFalse("no exception message may appear", debugLine.contains("secret-"))

        val releaseLine = ErrorReport.logLine(error, outer, debug = false)
        assertEquals("ERR-MODEL-LOAD-01 RuntimeException", releaseLine)
        assertFalse("release build must not include cause", releaseLine.contains("cause="))
    }

    @Test fun logLineHandlesNullMessageAndNoCauseCleanly() {
        val err = IllegalArgumentException()
        val mapped = ErrorReport.forWork(err, importing = true)
        assertEquals("ERR-MODEL-VERIFY-01 IllegalArgumentException", ErrorReport.logLine(mapped, err, debug = true))
        assertEquals("ERR-MODEL-VERIFY-01 IllegalArgumentException", ErrorReport.logLine(mapped, err, debug = false))
    }
}
