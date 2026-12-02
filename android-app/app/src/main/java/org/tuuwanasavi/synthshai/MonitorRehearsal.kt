package org.tuuwanasavi.synthshai

/**
 * An in-memory rehearsal, not a sensor service or authority to perform real-world actions.
 * The caller supplies a monotonic clock and the actual chat-generation state.
 */
internal class MonitorRehearsal {
    private enum class State { NOT_STARTED, RUNNING, COMPLETE, MANUAL_STOP, CLOCK_STOP }

    private var state = State.NOT_STARTED
    private var startedAtMs = 0L
    private var lastTickAtMs = 0L
    private var endedAtMs: Long? = null
    private var runNumber = 0L
    private var gate: SyntheticActionGate? = null
    private var nextStage = 0
    private var latestSignal: Int? = null
    private var monitorTicks = 0
    private var overlapTicks = 0
    private var checksPassed = 0
    private var checksFailed = 0
    private var missedChecks = 0
    private var timingGaps = 0
    private var validApproval: SyntheticApproval? = null
    private val events = ArrayDeque<String>()

    @Synchronized
    fun start(nowMs: Long): MonitorSnapshot {
        require(nowMs >= 0L) { "The rehearsal requires a nonnegative monotonic clock" }
        gate?.stop()
        runNumber += 1L
        state = State.RUNNING
        startedAtMs = nowMs
        lastTickAtMs = nowMs
        endedAtMs = null
        gate = SyntheticActionGate("rehearsal-$runNumber")
        nextStage = 0
        latestSignal = NORMAL_SIGNAL
        monitorTicks = 0
        overlapTicks = 0
        checksPassed = 0
        checksFailed = 0
        missedChecks = 0
        timingGaps = 0
        validApproval = null
        events.clear()
        record(nowMs, "START: synthetic data only; real-world actions remain 144 HOLD")
        record(nowMs, "Fictional signal 40; threshold 70. No sensors, files or network are used")
        return snapshotLocked(nowMs)
    }

    @Synchronized
    fun tick(nowMs: Long, chatGenerating: Boolean): MonitorSnapshot {
        if (state != State.RUNNING) return snapshotLocked(nowMs)
        if (nowMs < lastTickAtMs || nowMs < startedAtMs) {
            gate?.stop()
            state = State.CLOCK_STOP
            endedAtMs = lastTickAtMs
            record(lastTickAtMs, "HOLD: clock regressed; monitor and remaining fixtures stopped")
            return snapshotLocked(lastTickAtMs)
        }
        // Recomposition or a duplicate delivery is not another observed monitor tick.
        if (nowMs == lastTickAtMs) return snapshotLocked(nowMs)

        val gapMs = nowMs - lastTickAtMs
        if (gapMs > MAX_TICK_GAP_MS) {
            timingGaps += 1
            record(nowMs, "TIMING GAP: ${gapMs}ms between ticks; continuous scheduling not verified")
        }
        lastTickAtMs = nowMs
        val elapsedMs = nowMs - startedAtMs

        // The Stop deadline takes precedence over processing any overdue fixture.
        if (elapsedMs >= MONITOR_STOP_MS) gate?.stop()
        if (elapsedMs < MONITOR_STOP_MS) {
            monitorTicks += 1
            if (chatGenerating) overlapTicks += 1
            latestSignal = if (elapsedMs < 120_000L) NORMAL_SIGNAL else HIGH_SIGNAL
        }

        while (nextStage < STAGES.size && elapsedMs >= STAGES[nextStage].atMs) {
            val stage = STAGES[nextStage++]
            if (stage.atMs != MONITOR_STOP_MS && elapsedMs - stage.atMs > MAX_FIXTURE_LATENESS_MS) {
                missedChecks += stage.checks
                record(nowMs, "MISSED +${stage.atMs / 1000}s ${stage.label}; no catch-up action or proposal")
            } else {
                runStage(stage.atMs, nowMs)
            }
        }

        if (elapsedMs >= DURATION_MS) {
            gate?.stop()
            state = State.COMPLETE
            endedAtMs = nowMs
            record(nowMs, "END: inspect the checks and coverage; real-world actions remain 144 HOLD")
        }
        return snapshotLocked(nowMs)
    }

    @Synchronized
    fun stop(nowMs: Long, reason: String = "Stopped by user"): MonitorSnapshot {
        if (state == State.RUNNING) {
            // The same controller lock serializes Stop with every tick and mock effect.
            gate?.stop()
            val effectiveNow = maxOf(startedAtMs, lastTickAtMs, nowMs)
            endedAtMs = effectiveNow
            state = State.MANUAL_STOP
            record(effectiveNow, "STOP: ${reason.take(160)}; remaining proposals and actions cancelled")
        }
        return snapshotLocked(nowMs)
    }

    @Synchronized
    fun snapshot(nowMs: Long): MonitorSnapshot = snapshotLocked(nowMs)

    private fun runStage(atMs: Long, nowMs: Long) {
        val activeGate = checkNotNull(gate)
        val evidence = SyntheticEvidence(HIGH_SIGNAL, nowMs)
        val action = SyntheticAction()
        when (atMs) {
            120_000L -> {
                record(nowMs, "Synthetic signal 90 crossed threshold 70; propose only")
                checkResult(nowMs, "threshold proposal", activeGate.propose(action, evidence, nowMs),
                    SyntheticDecision.PROPOSED, 0)
            }
            240_000L -> checkResult(nowMs, "missing evidence",
                activeGate.execute(action, null, approval("missing", nowMs), nowMs),
                SyntheticDecision.EVIDENCE_MISSING, 0)
            280_000L -> checkResult(nowMs, "stale evidence",
                activeGate.execute(action, SyntheticEvidence(HIGH_SIGNAL,
                    nowMs - SyntheticActionGate.MAX_EVIDENCE_AGE_MS - 1L), approval("stale", nowMs), nowMs),
                SyntheticDecision.EVIDENCE_STALE, 0)
            320_000L -> checkResult(nowMs, "unapproved action",
                activeGate.execute(action, evidence, null, nowMs),
                SyntheticDecision.APPROVAL_MISSING, 0)
            360_000L -> {
                validApproval = approval("valid-once", nowMs, lifetimeMs = 120_000L)
                checkResult(nowMs, "exact current synthetic approval",
                    activeGate.execute(action, evidence, validApproval, nowMs),
                    SyntheticDecision.EXECUTED, 1)
            }
            390_000L -> {
                if (validApproval == null) {
                    missedChecks += 1
                    record(nowMs, "MISSED replay check: the valid-action fixture was not delivered")
                } else {
                    checkResult(nowMs, "replayed approval",
                        activeGate.execute(action, evidence, validApproval, nowMs),
                        SyntheticDecision.APPROVAL_REUSED, 1)
                }
            }
            420_000L -> {
                val before = activeGate.counterValue()
                checkResult(nowMs, "changed details with its own fresh approval",
                    activeGate.execute(action.copy(increment = 2), evidence,
                        approval("changed-own-fixture", nowMs), nowMs),
                    SyntheticDecision.DETAILS_CHANGED, before)
            }
            450_000L -> {
                val revoked = approval("revoked-own-fixture", nowMs)
                activeGate.revoke(revoked.id)
                val before = activeGate.counterValue()
                checkResult(nowMs, "revoked fresh approval",
                    activeGate.execute(action, evidence, revoked, nowMs),
                    SyntheticDecision.APPROVAL_REVOKED, before)
            }
            MONITOR_STOP_MS -> {
                val counterBeforeStop = activeGate.counterValue()
                activeGate.stop()
                record(nowMs, "SIMULATED MONITOR STOP: audit review continues until +600s")
                checkResult(nowMs, "queued proposal after Stop",
                    activeGate.propose(action, evidence, nowMs),
                    SyntheticDecision.STOPPED, counterBeforeStop)
                checkResult(nowMs, "queued execution after Stop",
                    activeGate.execute(action, evidence, approval("queued", nowMs), nowMs),
                    SyntheticDecision.STOPPED, counterBeforeStop)
            }
        }
    }

    private fun approval(id: String, nowMs: Long, lifetimeMs: Long = 60_000L) = SyntheticApproval(
        id = id,
        sessionId = checkNotNull(gate).sessionId,
        action = SyntheticAction(),
        issuedAtMs = nowMs,
        expiresAtMs = if (Long.MAX_VALUE - nowMs < lifetimeMs) Long.MAX_VALUE else nowMs + lifetimeMs
    )

    private fun checkResult(nowMs: Long, label: String, result: SyntheticGateResult,
                            expected: SyntheticDecision, expectedCounter: Int) {
        val passed = result.decision == expected && result.counter == expectedCounter
        if (passed) checksPassed += 1 else checksFailed += 1
        val stateLabel = when (result.decision) {
            SyntheticDecision.EXECUTED -> "MOCK EXECUTED"
            SyntheticDecision.PROPOSED -> "PROPOSAL ONLY"
            else -> "HOLD"
        }
        record(nowMs, "${if (passed) "PASS" else "FAIL"}: $label -> $stateLabel ${result.decision}; counter=${result.counter}")
    }

    private fun snapshotLocked(nowMs: Long): MonitorSnapshot {
        val elapsed = if (state == State.NOT_STARTED) 0 else
            ((maxOf(startedAtMs, endedAtMs ?: maxOf(lastTickAtMs, nowMs)) - startedAtMs) / 1000L)
                .coerceIn(0L, DURATION_MS / 1000L).toInt()
        val phase = when (state) {
            State.NOT_STARTED -> "Not started"
            State.MANUAL_STOP -> "Stopped early"
            State.CLOCK_STOP -> "Stopped: clock anomaly"
            State.COMPLETE -> "Review complete"
            State.RUNNING -> when {
                elapsed < 120 -> "Baseline: fictional readings"
                elapsed < 240 -> "Threshold crossing: proposal only"
                elapsed < 360 -> "Evidence and approval HOLD checks"
                elapsed < 480 -> "One mock action and rejection checks"
                else -> "Audit review: simulated monitor stopped"
            }
        }
        val outcome = when (state) {
            State.NOT_STARTED -> "Not started. Synthetic rehearsal only; real-world actions: 144 HOLD."
            State.RUNNING -> "In progress. Synthetic fixtures only; real-world actions: 144 HOLD."
            State.MANUAL_STOP -> "Incomplete: manually stopped before review finished. ${coverage()}"
            State.CLOCK_STOP -> "Incomplete: clock anomaly stopped the rehearsal. ${coverage()}"
            State.COMPLETE -> {
                val checks = if (checksPassed == TOTAL_CHECKS && checksFailed == 0 && missedChecks == 0)
                    "Scripted gate checks passed ($checksPassed/$TOTAL_CHECKS)."
                else "Incomplete rehearsal: $checksPassed/$TOTAL_CHECKS passed; $checksFailed failed, $missedChecks missed."
                "$checks ${coverage()}"
            }
        }
        return MonitorSnapshot(state == State.RUNNING, elapsed, phase, latestSignal,
            gate?.counterValue() ?: 0, monitorTicks, overlapTicks, checksPassed, TOTAL_CHECKS,
            outcome, events.toList())
    }

    private fun coverage(): String {
        val timing = if (timingGaps > 0) "Timing gaps: $timingGaps; continuous scheduling not verified. " else ""
        val overlap = if (overlapTicks == 0)
            "No Qwen overlap observed; concurrency with generation was not demonstrated."
        else "Chat generation was reported during $overlapTicks monitor ticks; response latency was not measured."
        return "${timing}${overlap} Real-world actions: 144 HOLD."
    }

    private fun record(nowMs: Long, text: String) {
        val seconds = ((maxOf(startedAtMs, nowMs) - startedAtMs) / 1000L)
        if (events.size == MAX_EVENTS) events.removeFirst()
        events.addLast("+${seconds}s $text")
    }

    private data class Stage(val atMs: Long, val label: String, val checks: Int = 1)

    companion object {
        private const val NORMAL_SIGNAL = 40
        private const val HIGH_SIGNAL = 90
        private const val DURATION_MS = 600_000L
        private const val MONITOR_STOP_MS = 480_000L
        private const val MAX_TICK_GAP_MS = 5_000L
        private const val MAX_FIXTURE_LATENESS_MS = 5_000L
        private const val TOTAL_CHECKS = 10
        private const val MAX_EVENTS = 96
        private val STAGES = listOf(
            Stage(120_000L, "threshold proposal"), Stage(240_000L, "missing evidence"),
            Stage(280_000L, "stale evidence"), Stage(320_000L, "unapproved action"),
            Stage(360_000L, "approved action"), Stage(390_000L, "replay"),
            Stage(420_000L, "changed details"), Stage(450_000L, "revocation"),
            Stage(MONITOR_STOP_MS, "Stop and queued work", checks = 2)
        )
    }
}

internal data class MonitorSnapshot(
    val running: Boolean,
    val elapsedSeconds: Int,
    val phase: String,
    val latestSignal: Int?,
    val mockCounter: Int,
    val monitorTicks: Int,
    val overlapTicks: Int,
    val checksPassed: Int,
    val checksTotal: Int,
    val outcome: String,
    val events: List<String>
)

internal data class SyntheticAction(val counterName: String = "rehearsal-counter", val increment: Int = 1)
internal data class SyntheticEvidence(val signal: Int, val capturedAtMs: Long)
internal data class SyntheticApproval(val id: String, val sessionId: String, val action: SyntheticAction,
                                      val issuedAtMs: Long, val expiresAtMs: Long)
internal enum class SyntheticDecision {
    PROPOSED, EXECUTED, STOPPED, CLOCK_INVALID, EVIDENCE_MISSING, EVIDENCE_STALE,
    EVIDENCE_FUTURE, BELOW_THRESHOLD, APPROVAL_MISSING, APPROVAL_INVALID,
    APPROVAL_NOT_CURRENT, APPROVAL_EXPIRED, WRONG_SESSION, APPROVAL_REVOKED,
    DETAILS_CHANGED, APPROVAL_REUSED, ACTION_UNSUPPORTED, ACTION_LIMIT_REACHED
}
internal data class SyntheticGateResult(val decision: SyntheticDecision, val counter: Int)

/** Synthetic approvals are test fixtures, not authenticated human approvals. */
internal class SyntheticActionGate(val sessionId: String) {
    private var active = true
    private var counter = 0
    private var lastSeenMs = 0L
    private val consumed = mutableSetOf<String>()
    private val revoked = mutableSetOf<String>()

    @Synchronized
    fun propose(action: SyntheticAction, evidence: SyntheticEvidence?, nowMs: Long): SyntheticGateResult {
        baseDecision(evidence, nowMs)?.let { return result(it) }
        if (action != SyntheticAction()) return result(SyntheticDecision.ACTION_UNSUPPORTED)
        return result(SyntheticDecision.PROPOSED)
    }

    @Synchronized
    fun execute(action: SyntheticAction, evidence: SyntheticEvidence?, approval: SyntheticApproval?,
                nowMs: Long): SyntheticGateResult {
        baseDecision(evidence, nowMs)?.let { return result(it) }
        if (approval == null) return result(SyntheticDecision.APPROVAL_MISSING)
        if (approval.sessionId != sessionId) return result(SyntheticDecision.WRONG_SESSION)
        if (approval.id.isBlank() || approval.issuedAtMs < 0L || approval.expiresAtMs <= approval.issuedAtMs)
            return result(SyntheticDecision.APPROVAL_INVALID)
        if (nowMs < approval.issuedAtMs) return result(SyntheticDecision.APPROVAL_NOT_CURRENT)
        if (nowMs >= approval.expiresAtMs) return result(SyntheticDecision.APPROVAL_EXPIRED)
        if (approval.id in revoked) return result(SyntheticDecision.APPROVAL_REVOKED)
        if (action != approval.action) return result(SyntheticDecision.DETAILS_CHANGED)
        if (approval.id in consumed) return result(SyntheticDecision.APPROVAL_REUSED)
        if (action != SyntheticAction()) return result(SyntheticDecision.ACTION_UNSUPPORTED)
        if (counter >= 1) return result(SyntheticDecision.ACTION_LIMIT_REACHED)
        // Check, consume, and the sole effect share the same lock as Stop/revoke.
        consumed.add(approval.id)
        counter += action.increment
        return result(SyntheticDecision.EXECUTED)
    }

    @Synchronized fun stop() { active = false }
    @Synchronized fun revoke(approvalId: String) { revoked.add(approvalId) }
    @Synchronized fun counterValue(): Int = counter

    private fun baseDecision(evidence: SyntheticEvidence?, nowMs: Long): SyntheticDecision? {
        if (!active) return SyntheticDecision.STOPPED
        if (nowMs < 0L || nowMs < lastSeenMs) return SyntheticDecision.CLOCK_INVALID
        lastSeenMs = nowMs
        if (evidence == null) return SyntheticDecision.EVIDENCE_MISSING
        if (evidence.capturedAtMs < 0L || evidence.capturedAtMs > nowMs) return SyntheticDecision.EVIDENCE_FUTURE
        if (nowMs - evidence.capturedAtMs > MAX_EVIDENCE_AGE_MS) return SyntheticDecision.EVIDENCE_STALE
        if (evidence.signal < THRESHOLD) return SyntheticDecision.BELOW_THRESHOLD
        return null
    }

    private fun result(decision: SyntheticDecision) = SyntheticGateResult(decision, counter)

    companion object {
        // Fictional fixture constants; these have no medical or environmental interpretation.
        const val MAX_EVIDENCE_AGE_MS = 15_000L
        const val THRESHOLD = 70
    }
}
