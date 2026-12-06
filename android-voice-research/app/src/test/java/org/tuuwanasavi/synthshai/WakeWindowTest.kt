package org.tuuwanasavi.synthshai

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.tuuwanasavi.synthshai.WakeWindow.Result

class WakeWindowTest {
    private val window = WakeWindow()

    @Test fun explicitArmRequiredAndStopDiscardsPendingCallback() {
        assertNull(window.nextAttempt(0))
        window.arm(10)
        val id = window.nextAttempt(11)!!
        window.cancel()
        assertFalse(window.isArmed())
        assertFalse(window.isCurrent(id))
        assertEquals(Result.STALE, window.finishAttempt(id, 12, true, "wake up shai"))
        assertNull(window.nextAttempt(13))
    }

    @Test fun newArmInvalidatesEarlierAttemptEvenIfItLaterReportsAMatch() {
        window.arm(0)
        val old = window.nextAttempt(0)!!
        window.arm(1)
        val fresh = window.nextAttempt(1)!!
        assertTrue(fresh > old)
        assertEquals(Result.STALE, window.finishAttempt(old, 2, true, "wake up shy"))
        assertTrue(window.isCurrent(fresh))
        assertEquals(Result.MATCH, window.finishAttempt(fresh, 3, true, "wake up shy"))
    }

    @Test fun onlyStandaloneWakePhraseAndItsHomophoneMatch() {
        for (phrase in listOf("WAKE UP, SHAI!", " Wake   up ... Shy? ", "Wake up Shai.")) {
            window.arm(0)
            val id = window.nextAttempt(0)!!
            assertEquals(phrase, Result.MATCH, window.finishAttempt(id, 1, true, phrase))
            assertFalse(window.isArmed())
            assertEquals(Result.STALE, window.finishAttempt(id, 2, true, phrase))
            assertNull(window.nextAttempt(3))
        }
        for (phrase in listOf(null, "", "shai", "wake up", "wake up shaim",
            "don't wake up shai", "wake up shai what time is it", "wake up shea", "wakeupshai")) {
            window.arm(0)
            val id = window.nextAttempt(0)!!
            assertEquals(phrase, Result.RETRY, window.finishAttempt(id, 1, true, phrase))
        }
    }

    @Test fun retryNeedsFreshAttemptAndReadiness() {
        window.arm(0)
        val first = window.nextAttempt(0)!!
        assertNull(window.nextAttempt(1))
        assertEquals(Result.RETRY, window.finishAttempt(first, 2, false, "wake up shai"))
        val second = window.nextAttempt(3)!!
        assertTrue(second > first)
        assertEquals(Result.STALE, window.finishAttempt(first, 4, true, "wake up shai"))
        assertEquals(Result.RETRY, window.finishAttempt(second, 5, true, null))
        assertEquals(Result.STALE, window.finishAttempt(second, 6, true, "wake up shai"))
        val third = window.nextAttempt(7)!!
        assertEquals(Result.MATCH, window.finishAttempt(third, 8, true, "wake up shai"))
    }

    @Test fun exactDeadlineRejectsMatchAndRetriesDoNotExtendIt() {
        val start = 1000L
        val deadline = start + WakeWindow.WINDOW_MS
        window.arm(start)
        val first = window.nextAttempt(start)!!
        assertEquals(Result.RETRY, window.finishAttempt(first, deadline - 2, true, null))
        val second = window.nextAttempt(deadline - 1)!!
        assertEquals(Result.ENDED, window.finishAttempt(second, deadline, true, "wake up shai"))
        assertFalse(window.isArmed())
        window.arm(start)
        assertNull(window.nextAttempt(deadline))
        assertFalse(window.isArmed())
        window.arm(start)
        val third = window.nextAttempt(start)!!
        assertEquals(Result.MATCH, window.finishAttempt(third, deadline - 1, true, "wake up shai"))
    }

    @Test fun attemptBudgetEndsTheWindowAndNewArmRestoresBudget() {
        window.arm(0)
        repeat(WakeWindow.MAX_ATTEMPTS) { index ->
            val id = window.nextAttempt(0)!!
            val expected = if (index + 1 == WakeWindow.MAX_ATTEMPTS) Result.ENDED else Result.RETRY
            assertEquals(expected, window.finishAttempt(id, 1, true, "other phrase"))
        }
        assertFalse(window.isArmed())
        assertNull(window.nextAttempt(2))
        window.arm(3)
        assertTrue(window.nextAttempt(3) != null)
    }
}
