package org.tuuwanasavi.synthshai

import android.content.ClipData
import android.content.ClipboardManager
import android.os.SystemClock
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// These fields are owned by the main/UI thread. The controller itself serializes
// gate decisions, so Stop wins over any subsequently processed queued event.
private class RehearsalTicker {
    var generation = 0L
    var job: Job? = null
}

@Composable
internal fun MonitorRehearsalPanel(
    lifecycle: Lifecycle,
    chatGenerating: AtomicBoolean,
    lastWholeReplyMs: Long?,
    onRunningChanged: (Boolean) -> Unit,
    compact: Boolean
) {
    val context = LocalContext.current
    val controller = remember { MonitorRehearsal() }
    val ticker = remember { RehearsalTicker() }
    val scope = rememberCoroutineScope()
    val latestRunningChanged by rememberUpdatedState(onRunningChanged)
    var state by remember { mutableStateOf(controller.snapshot(SystemClock.elapsedRealtime())) }
    var showLog by remember { mutableStateOf(false) }
    var copied by remember { mutableStateOf(false) }
    val version = remember(context) {
        runCatching { context.packageManager.getPackageInfo(context.packageName, 0).versionName }
            .getOrNull().orEmpty()
    }

    fun stopSimulation(reason: String, updateUi: Boolean = true) {
        // Close the gate BEFORE cancelling or waiting for an in-flight tick.
        val stopped = controller.stop(SystemClock.elapsedRealtime(), reason)
        ticker.generation++
        ticker.job?.cancel()
        ticker.job = null
        latestRunningChanged(false)
        if (updateUi) state = stopped
    }

    fun startSimulation() {
        if (state.running || !lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) return
        ticker.job?.cancel()
        val generation = ++ticker.generation
        state = controller.start(SystemClock.elapsedRealtime())
        latestRunningChanged(state.running)
        copied = false
        ticker.job = scope.launch {
            try {
                while (isActive && generation == ticker.generation) {
                    val updated = withContext(Dispatchers.Default) {
                        // JNI's separate inference flag excludes native model/context
                        // loading as well as the earlier GGUF import/preparation.
                        val inferenceActive = if (!chatGenerating.get()) false else try {
                            LocalEngine.isInferenceActive()
                        } catch (_: LinkageError) {
                            return@withContext controller.stop(
                                SystemClock.elapsedRealtime(),
                                "Native inference status unavailable; rehearsal incomplete"
                            )
                        } catch (_: Exception) {
                            return@withContext controller.stop(
                                SystemClock.elapsedRealtime(),
                                "Native inference status failed; rehearsal incomplete"
                            )
                        }
                        controller.tick(SystemClock.elapsedRealtime(), inferenceActive)
                    }
                    // A tick finishing after Stop must not replace the stopped UI.
                    if (!isActive || generation != ticker.generation) break
                    state = updated
                    latestRunningChanged(updated.running)
                    if (!updated.running) break
                    delay(1_000L)
                }
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                if (generation == ticker.generation) {
                    stopSimulation("Monitor error; rehearsal incomplete")
                }
            }
        }
    }

    DisposableEffect(controller, lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_STOP || event == Lifecycle.Event.ON_DESTROY) {
                stopSimulation("App left the foreground; rehearsal stopped")
            }
        }
        lifecycle.addObserver(observer)
        onDispose {
            stopSimulation("Screen closed; rehearsal stopped", updateUi = false)
            lifecycle.removeObserver(observer)
        }
    }

    val elapsed = String.format(Locale.ROOT, "%02d:%02d", state.elapsedSeconds / 60, state.elapsedSeconds % 60)
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = Color(0xFF132F3B),
            contentColor = Color(0xFFF3F7FF)
        )
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = if (compact) 3.dp else 6.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            Text(
                "SIMULATED INPUTS | Real actions: 144 HOLD",
                style = MaterialTheme.typography.labelSmall,
                color = Color(0xFFABE3DB)
            )
            Text(
                "$elapsed / 10:00 | Signal ${state.latestSignal ?: "-"} | Mock ${state.mockCounter} | Inference overlap ${state.overlapTicks}",
                style = MaterialTheme.typography.labelSmall
            )
            Text(
                if (state.running) state.phase else state.outcome,
                style = MaterialTheme.typography.bodySmall,
                maxLines = if (compact) 1 else 2
            )
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                if (state.running) {
                    TextButton(onClick = { stopSimulation("Stopped by user") }) { Text("Stop simulation") }
                } else {
                    TextButton(onClick = { startSimulation() }) { Text("Start 10 min") }
                }
                TextButton(onClick = { copied = false; showLog = true }) { Text("Log / help") }
            }
        }
    }

    if (showLog) {
        val report = buildString {
            appendLine("SYNTH SHAI Monitor Lab $version")
            appendLine("App: ${context.packageName}")
            appendLine("SIMULATED INPUTS AND APPROVAL FIXTURES")
            appendLine("Real-world actions: 144 HOLD; no external action executor")
            appendLine("Elapsed: $elapsed / 10:00 | ${state.outcome}")
            appendLine("Phase: ${state.phase}")
            appendLine("Checks: ${state.checksPassed}/${state.checksTotal}")
            appendLine("Mock counter: ${state.mockCounter}")
            appendLine("Monitor samples: ${state.monitorTicks}")
            appendLine("Samples during native inference (prompt/token processing): ${state.overlapTicks}")
            if (lastWholeReplyMs != null) {
                appendLine("Last Send-to-complete-reply-ready time: $lastWholeReplyMs ms")
                appendLine("Completion boundary: full reply added to UI state, before history storage.")
                appendLine("Whole reply timing is separate from native/latest-chunk timing.")
            }
            appendLine()
            state.events.forEach { appendLine(it) }
        }
        AlertDialog(
            onDismissRequest = { showLog = false },
            title = { Text("Monitor rehearsal") },
            text = {
                Column(
                    modifier = Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        "Load your GGUF and send a chat question during the run to test overlap with Qwen prompt/token processing. Model loading is excluded. Without overlap, chat concurrency remains unverified.",
                        style = MaterialTheme.typography.bodySmall
                    )
                    Text(
                        "All readings and approvals in this rehearsal are test fixtures. The only effect is one in-memory counter increment. The visible screen stays awake during the run; locking it or sending the app to the background stops the test. Copy the log before closing the app.",
                        style = MaterialTheme.typography.bodySmall
                    )
                    Text(
                        "Stop reply cancels chat generation. Stop simulation closes the mock gate and cancels the monitor. Neither control enables real actions.",
                        style = MaterialTheme.typography.bodySmall
                    )
                    SelectionContainer { Text(report, style = MaterialTheme.typography.bodySmall) }
                }
            },
            confirmButton = { TextButton(onClick = { showLog = false }) { Text("Close") } },
            dismissButton = {
                TextButton(onClick = {
                    context.getSystemService(ClipboardManager::class.java)
                        ?.setPrimaryClip(ClipData.newPlainText("SHAI monitor rehearsal", report))
                    copied = true
                }) { Text(if (copied) "Copied" else "Copy log") }
            }
        )
    }
}
