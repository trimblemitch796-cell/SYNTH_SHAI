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
        assertTrue("detail stays available for the local log", ErrorReport.logLine(ErrorReport.forSource(RuntimeException("x1")), RuntimeException("x1")).contains("x1"))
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
