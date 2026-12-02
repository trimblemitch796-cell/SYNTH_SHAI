package org.tuuwanasavi.synthshai

import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MonitorRehearsalTest {
    private val action = SyntheticAction()
    private fun approval(id: String = "one", session: String = "test", issued: Long = 100_000L,
                         expires: Long = 200_000L) = SyntheticApproval(id, session, action, issued, expires)
    private fun evidence(now: Long = 100_000L) = SyntheticEvidence(90, now)

    @Test fun fullVirtualTimelineHasOneEffectAndTenChecks() {
        val rehearsal = MonitorRehearsal()
        rehearsal.start(10_000L)
        for (second in 1..600) rehearsal.tick(10_000L + second * 1000L, false)
        val result = rehearsal.snapshot(610_000L)
        assertFalse(result.running)
        assertEquals(600, result.elapsedSeconds)
        assertEquals(1, result.mockCounter)
        assertEquals(10, result.checksPassed)
        assertEquals(10, result.checksTotal)
        assertEquals(479, result.monitorTicks)
        assertEquals(0, result.overlapTicks)
        assertTrue(result.outcome.contains("Scripted gate checks passed"))
        assertTrue(result.outcome.contains("No Qwen overlap observed"))
        assertTrue(result.events.any { it.contains("DETAILS_CHANGED") })
        assertTrue(result.events.any { it.contains("APPROVAL_REVOKED") })
        assertEquals(result, rehearsal.stop(611_000L))
    }

    @Test fun overlapCountsOnlyActualDistinctActiveMonitorTicks() {
        val rehearsal = MonitorRehearsal()
        rehearsal.start(0L)
        rehearsal.tick(1000L, true)
        rehearsal.tick(1000L, true)
        rehearsal.tick(2000L, false)
        assertEquals(2, rehearsal.snapshot(2000L).monitorTicks)
        assertEquals(1, rehearsal.snapshot(2000L).overlapTicks)
        rehearsal.tick(480_000L, true)
        val review = rehearsal.tick(490_000L, true)
        assertTrue(review.running)
        assertEquals(2, review.monitorTicks)
        assertEquals(1, review.overlapTicks)
        assertTrue(review.phase.contains("monitor stopped"))
    }

    @Test fun manualStopCancelsQueuedWorkAndDoesNotResetEvidence() {
        val rehearsal = MonitorRehearsal()
        rehearsal.start(0L)
        for (second in 1..359) rehearsal.tick(second * 1000L, false)
        val stopped = rehearsal.stop(359_001L)
        val queued = rehearsal.tick(360_000L, true)
        assertFalse(queued.running)
        assertEquals(0, queued.mockCounter)
        assertEquals(stopped.events, queued.events)
        assertTrue(queued.outcome.contains("Incomplete"))
        assertEquals(stopped, rehearsal.stop(600_000L, "another stop"))
    }

    @Test fun explicitRestartIsTheOnlyResetAndCreatesANewRun() {
        val rehearsal = MonitorRehearsal()
        rehearsal.start(0L)
        for (second in 1..360) rehearsal.tick(second * 1000L, true)
        assertEquals(1, rehearsal.snapshot(360_000L).mockCounter)
        rehearsal.stop(361_000L)
        val fresh = rehearsal.start(900_000L)
        assertTrue(fresh.running)
        assertEquals(0, fresh.mockCounter)
        assertEquals(0, fresh.checksPassed)
        assertEquals(0, fresh.monitorTicks)
        assertEquals(0, fresh.overlapTicks)
        assertEquals(0, fresh.elapsedSeconds)
        assertFalse(fresh.events.any { it.contains("MOCK EXECUTED") })
    }

    @Test fun longPauseDoesNotReplayOverdueActionsOrClaimCleanRun() {
        val rehearsal = MonitorRehearsal()
        rehearsal.start(0L)
        val result = rehearsal.tick(600_000L, true)
        assertFalse(result.running)
        assertEquals(0, result.mockCounter)
        assertEquals(0, result.monitorTicks)
        assertEquals(0, result.overlapTicks)
        assertTrue(result.outcome.contains("Incomplete"))
        assertTrue(result.outcome.contains("Timing gaps"))
        assertFalse(result.events.any { it.contains("MOCK EXECUTED") })
    }

    @Test fun lateApprovalFixtureIsSkippedAndReplayIsNotMisclassified() {
        val rehearsal = MonitorRehearsal()
        rehearsal.start(0L)
        for (second in 1..359) rehearsal.tick(second * 1000L, false)
        rehearsal.tick(365_001L, false)
        for (second in 366..600) rehearsal.tick(second * 1000L, false)
        val result = rehearsal.snapshot(600_000L)
        assertEquals(0, result.mockCounter)
        assertTrue(result.outcome.contains("Incomplete"))
        assertTrue(result.events.any { it.contains("MISSED +360s") })
        assertTrue(result.events.any { it.contains("MISSED replay check") })
    }

    @Test fun regressingClockStopsControllerFailClosed() {
        val rehearsal = MonitorRehearsal()
        rehearsal.start(1000L)
        rehearsal.tick(2000L, false)
        val stopped = rehearsal.tick(1999L, true)
        assertFalse(stopped.running)
        assertTrue(stopped.outcome.contains("clock anomaly"))
        assertEquals(0, rehearsal.tick(361_000L, true).mockCounter)
    }

    @Test fun freshChangedAndRevokedFixturesTestTheirOwnReasons() {
        val gate = SyntheticActionGate("test")
        assertEquals(SyntheticDecision.DETAILS_CHANGED,
            gate.execute(action.copy(increment = 2), evidence(), approval("changed"), 100_000L).decision)
        gate.revoke("revoked")
        assertEquals(SyntheticDecision.APPROVAL_REVOKED,
            gate.execute(action, evidence(), approval("revoked"), 100_000L).decision)
        assertEquals(0, gate.counterValue())
        assertEquals(SyntheticDecision.EXECUTED,
            gate.execute(action, evidence(), approval("valid"), 100_000L).decision)
    }

    @Test fun approvalExpiryIsExclusiveAndFutureApprovalIsRejected() {
        val gate = SyntheticActionGate("test")
        assertEquals(SyntheticDecision.APPROVAL_NOT_CURRENT,
            gate.execute(action, evidence(), approval(issued = 100_001L), 100_000L).decision)
        assertEquals(SyntheticDecision.APPROVAL_EXPIRED,
            gate.execute(action, evidence(), approval(issued = 90_000L, expires = 100_000L), 100_000L).decision)
        assertEquals(SyntheticDecision.EXECUTED,
            gate.execute(action, evidence(), approval(expires = 100_001L), 100_000L).decision)
    }

    @Test fun missingStaleFutureAndBoundaryFreshEvidenceAreIndependent() {
        val gate = SyntheticActionGate("test")
        assertEquals(SyntheticDecision.EVIDENCE_MISSING,
            gate.execute(action, null, approval(), 100_000L).decision)
        assertEquals(SyntheticDecision.EVIDENCE_STALE,
            gate.execute(action, evidence(84_999L), approval(), 100_000L).decision)
        assertEquals(SyntheticDecision.EVIDENCE_FUTURE,
            gate.execute(action, evidence(100_001L), approval(), 100_000L).decision)
        assertEquals(SyntheticDecision.EXECUTED,
            gate.execute(action, evidence(85_000L), approval(), 100_000L).decision)
    }

    @Test fun approvalMustMatchSessionAndActionAndBePresent() {
        val gate = SyntheticActionGate("test")
        assertEquals(SyntheticDecision.APPROVAL_MISSING,
            gate.execute(action, evidence(), null, 100_000L).decision)
        assertEquals(SyntheticDecision.WRONG_SESSION,
            gate.execute(action, evidence(), approval(session = "old-run"), 100_000L).decision)
        assertEquals(SyntheticDecision.DETAILS_CHANGED,
            gate.execute(action.copy(counterName = "other"), evidence(), approval(), 100_000L).decision)
        assertEquals(0, gate.counterValue())
    }

    @Test fun secondDistinctValidApprovalCannotExceedOneActionPerRun() {
        val gate = SyntheticActionGate("test")
        assertEquals(SyntheticDecision.EXECUTED,
            gate.execute(action, evidence(), approval("first"), 100_000L).decision)
        assertEquals(SyntheticDecision.APPROVAL_REUSED,
            gate.execute(action, evidence(), approval("first"), 100_000L).decision)
        assertEquals(SyntheticDecision.ACTION_LIMIT_REACHED,
            gate.execute(action, evidence(), approval("second"), 100_000L).decision)
        assertEquals(1, gate.counterValue())
    }

    @Test fun concurrentReplayConsumesTheApprovalExactlyOnce() {
        val gate = SyntheticActionGate("test")
        val executor = Executors.newFixedThreadPool(8)
        val release = CountDownLatch(1)
        try {
            val attempts = (1..8).map {
                executor.submit<SyntheticDecision> {
                    check(release.await(5, TimeUnit.SECONDS))
                    gate.execute(action, evidence(), approval(), 100_000L).decision
                }
            }
            release.countDown()
            val results = attempts.map { it.get(5, TimeUnit.SECONDS) }
            assertEquals(1, results.count { it == SyntheticDecision.EXECUTED })
            assertEquals(7, results.count { it == SyntheticDecision.APPROVAL_REUSED })
            assertEquals(1, gate.counterValue())
        } finally {
            executor.shutdownNow()
        }
    }

    @Test fun stopAndExecutionRaceLinearizesAndNothingExecutesAfterStopReturns() {
        val gate = SyntheticActionGate("test")
        val executor = Executors.newFixedThreadPool(2)
        val release = CountDownLatch(1)
        try {
            val execution = executor.submit<SyntheticDecision> {
                check(release.await(5, TimeUnit.SECONDS))
                gate.execute(action, evidence(), approval(), 100_000L).decision
            }
            val stopping = executor.submit {
                check(release.await(5, TimeUnit.SECONDS))
                gate.stop()
            }
            release.countDown()
            stopping.get(5, TimeUnit.SECONDS)
            val first = execution.get(5, TimeUnit.SECONDS)
            assertTrue(first == SyntheticDecision.EXECUTED || first == SyntheticDecision.STOPPED)
            val countAtStop = gate.counterValue()
            assertEquals(SyntheticDecision.STOPPED,
                gate.propose(action, evidence(), 100_000L).decision)
            assertEquals(SyntheticDecision.STOPPED,
                gate.execute(action, evidence(), approval("queued"), 100_000L).decision)
            assertEquals(countAtStop, gate.counterValue())
        } finally {
            executor.shutdownNow()
        }
    }

    @Test fun stoppedControllerRejectsAQueuedTickOnAnotherThread() {
        val rehearsal = MonitorRehearsal()
        rehearsal.start(0L)
        for (second in 1..359) rehearsal.tick(second * 1000L, false)
        val executor = Executors.newSingleThreadExecutor()
        val release = CountDownLatch(1)
        try {
            val queued = executor.submit<MonitorSnapshot> {
                check(release.await(5, TimeUnit.SECONDS))
                rehearsal.tick(360_000L, true)
            }
            val stopped = rehearsal.stop(359_001L)
            release.countDown()
            val result = queued.get(5, TimeUnit.SECONDS)
            assertEquals(stopped.events, result.events)
            assertEquals(0, result.mockCounter)
            assertFalse(result.running)
        } finally {
            executor.shutdownNow()
        }
    }
}
