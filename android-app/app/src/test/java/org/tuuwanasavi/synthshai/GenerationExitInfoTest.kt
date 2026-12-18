package org.tuuwanasavi.synthshai

import android.app.ApplicationExitInfo
import java.io.File
import org.junit.Assert.*
import org.junit.Test

/** Edge-case and privacy-contract tests for GenerationExitInfo. Written by Lil Sibling (Grok Bot) for Mitch. */
class GenerationExitInfoTest {
    @Test fun lowMemoryIsNotConfusedWithNativeCrash() {
        assertTrue(generationExitMessage(ApplicationExitInfo.REASON_LOW_MEMORY).contains("low memory"))
        assertTrue(generationExitMessage(ApplicationExitInfo.REASON_CRASH_NATIVE).contains("native-engine crash"))
        assertFalse(generationExitMessage(ApplicationExitInfo.REASON_CRASH_NATIVE).contains("low memory"))
    }

    @Test fun unknownDoesNotInventCause() {
        assertTrue(generationExitMessage(null).contains("did not provide a specific cause"))
        assertTrue(generationExitMessage(999).contains("did not provide a specific cause"))
    }

    @Test fun userStopDoesNotClaimEngineCrash() {
        assertTrue(generationExitMessage(ApplicationExitInfo.REASON_USER_REQUESTED).contains("app was stopped"))
    }

    @Test fun appCrashIsDistinctFromNativeCrashAndLowMemory() {
        val msg = generationExitMessage(ApplicationExitInfo.REASON_CRASH)
        assertEquals("Android reports an app crash during the previous generation.", msg)
        assertFalse(msg.contains("native-engine"))
        assertFalse(msg.contains("low memory"))
        assertNotEquals(generationExitMessage(ApplicationExitInfo.REASON_CRASH_NATIVE), msg)
    }

    @Test fun anrReportsStoppedRespondingWithoutClaimingCrash() {
        val msg = generationExitMessage(ApplicationExitInfo.REASON_ANR)
        assertEquals("Android reports the app stopped responding during the previous generation.", msg)
        assertFalse(msg.contains("crash"))
        assertFalse(msg.contains("low memory"))
    }

    @Test fun userStoppedMatchesUserRequestedWithoutClaimingCrash() {
        val requested = generationExitMessage(ApplicationExitInfo.REASON_USER_REQUESTED)
        val stopped = generationExitMessage(ApplicationExitInfo.REASON_USER_STOPPED)
        assertEquals(requested, stopped)
        assertEquals("The previous generation was interrupted when the app was stopped.", stopped)
        assertFalse(stopped.contains("crash"))
        assertFalse(stopped.contains("low memory"))
    }

    @Test fun unmappedAndNegativeReasonsFallBackToGenericInterruptionMessage() {
        val expected = "The previous generation was interrupted. Android did not provide a specific cause."
        val fallbackReasons = listOf(
            null,
            -1,
            0,
            ApplicationExitInfo.REASON_UNKNOWN,
            ApplicationExitInfo.REASON_EXIT_SELF,
            ApplicationExitInfo.REASON_SIGNALED,
            ApplicationExitInfo.REASON_INITIALIZATION_FAILURE,
            ApplicationExitInfo.REASON_PERMISSION_CHANGE,
            ApplicationExitInfo.REASON_EXCESSIVE_RESOURCE_USAGE,
            ApplicationExitInfo.REASON_DEPENDENCY_DIED,
            ApplicationExitInfo.REASON_OTHER,
            Int.MAX_VALUE,
            Int.MIN_VALUE
        )
        for (reason in fallbackReasons) {
            assertEquals("reason=$reason should use generic fallback", expected, generationExitMessage(reason))
        }
    }

    @Test fun allMappedCategoriesProduceDistinctNonBlankMessages() {
        val categories = listOf(
            generationExitMessage(ApplicationExitInfo.REASON_LOW_MEMORY),
            generationExitMessage(ApplicationExitInfo.REASON_CRASH_NATIVE),
            generationExitMessage(ApplicationExitInfo.REASON_CRASH),
            generationExitMessage(ApplicationExitInfo.REASON_ANR),
            generationExitMessage(ApplicationExitInfo.REASON_USER_REQUESTED),
            generationExitMessage(null)
        )
        assertTrue(categories.all { it.isNotBlank() })
        assertEquals("every mapped exit category should have a distinct message", categories.size, categories.toSet().size)
    }

    @Test fun exitTrackerStoresOnlyTimingAndPidAndClearsPrefs() {
        val src = File("src/main/java/org/tuuwanasavi/synthshai/GenerationExitInfo.kt").readText()
        assertTrue(src.contains("prefs.getLong(\"generation_started\", 0L)"))
        assertTrue(src.contains("prefs.getInt(\"generation_pid\", 0)"))
        assertTrue(src.contains(".remove(\"generation_started\").remove(\"generation_pid\").apply()"))
        assertFalse("exit tracker must not log to logcat", Regex("android\\.util\\.Log\\.|\\bLog\\.[dwiev]\\(").containsMatchIn(src))
        assertFalse("exit tracker must not read model paths or prompts", src.contains("prompt") || src.contains("gguf") || src.contains("history"))
    }
}
