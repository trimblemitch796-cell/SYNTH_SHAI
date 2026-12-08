package org.tuuwanasavi.synthshai

import android.content.Context
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
internal fun LearningLab(canPrepareQuestion: Boolean, onBack: () -> Unit, onAskShai: (String) -> Unit) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("learning_lab_v1", Context.MODE_PRIVATE) }
    val scope = rememberCoroutineScope()
    var index by remember { mutableStateOf(prefs.getInt("index", 0).coerceIn(0, LearningLoop.lessons.lastIndex)) }
    val lesson = LearningLoop.lessons[index]
    var human by remember(lesson.id) { mutableStateOf(prefs.getString(lesson.id + ".human", "").orEmpty()) }
    var shai by remember(lesson.id) { mutableStateOf(prefs.getString(lesson.id + ".shai", "").orEmpty()) }
    var note by remember(lesson.id) { mutableStateOf(prefs.getString(lesson.id + ".note", "").orEmpty()) }
    var checked by remember(lesson.id) { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var exporting by remember { mutableStateOf(false) }
    fun save(): Boolean {
        val ok = prefs.edit().putInt("index", index)
            .putString(lesson.id + ".human", human)
            .putString(lesson.id + ".shai", shai)
            .putString(lesson.id + ".note", note).commit()
        message = if (ok) "Saved on this device" else "Save failed — 144 HOLD"
        return ok
    }
    fun moveTo(next: Int) {
        if (save()) {
            if (prefs.edit().putInt("index", next).commit()) {
                index = next
            } else message = "Navigation save failed — 144 HOLD"
        }
    }
    BackHandler { if (!exporting && save()) onBack() }
    val export = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/plain")) { uri ->
        if (uri != null) {
            exporting = true
            val record = buildString {
                appendLine("SYNTH_SHAI Learning Lab v0.1 — 144 HOLD")
                appendLine("Self-reported answers; exact-output checks only; not a certificate.")
                for (item in LearningLoop.lessons) {
                    val h = prefs.getString(item.id + ".human", "").orEmpty()
                    val s = prefs.getString(item.id + ".shai", "").orEmpty()
                    appendLine("\n" + item.id + " — " + item.title)
                    appendLine(item.code)
                    appendLine("Human: " + h + " [" + LearningLoop.verdict(h, item) + "]")
                    appendLine("SHAI (manually recorded): " + s + " [" + LearningLoop.verdict(s, item) + "]")
                    appendLine("Learner explanation / teaching note: " + prefs.getString(item.id + ".note", "").orEmpty())
                }
            }
            scope.launch {
                message = try {
                    withContext(Dispatchers.IO) {
                        val stream = context.contentResolver.openOutputStream(uri, "wt")
                            ?: error("No output stream")
                        stream.bufferedWriter(Charsets.UTF_8).use { it.write(record) }
                    }
                    "Export saved to selected destination"
                } catch (e: kotlinx.coroutines.CancellationException) {
                    throw e
                } catch (e: Exception) {
                    "Export failed — check destination"
                } finally { exporting = false }
            }
        }
    }
    Surface(modifier = Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().imePadding().navigationBarsPadding()
            .verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("Learning Lab v0.1", style = MaterialTheme.typography.headlineSmall)
            Text("111000 LEARN · 888000 VERIFY · 144 HOLD")
            Text("Lesson " + (index + 1) + "/" + LearningLoop.lessons.size + " — " + lesson.title)
            Text(lesson.teaching)
            Text(lesson.code, style = MaterialTheme.typography.bodyLarge)
            OutlinedTextField(human, { human = it.take(200); checked = false }, label = { Text("Your exact output") }, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(note, { note = it.take(1000) }, label = { Text("Explain or teach SHAI in your words") }, modifier = Modifier.fillMaxWidth())
            Button(enabled = !exporting && canPrepareQuestion && human.isNotBlank() && note.isNotBlank(), onClick = {
                if (save()) onAskShai(lesson.prompt(note))
            }) { Text("Prepare SHAI question in chat") }
            if (!canPrepareQuestion) Text("Return to chat and finish or clear your existing draft first.")
            Text("Send it yourself in chat, then return and record SHAI's exact predicted output, not her explanation. Your teaching note may give SHAI hints.")
            OutlinedTextField(shai, { shai = it.take(200); checked = false }, label = { Text("SHAI output (manual record)") }, modifier = Modifier.fillMaxWidth())
            Button(enabled = !exporting && human.isNotBlank() && shai.isNotBlank(), onClick = {
                if (save()) checked = true
            }) { Text("Save and compare both answers") }
            if (checked) {
                Text("Human: " + LearningLoop.verdict(human, lesson))
                Text("SHAI: " + LearningLoop.verdict(shai, lesson))
                Text("Expected output: " + lesson.expected)
                Text("A match is not proof of understanding. Try an unfamiliar exercise without hints.")
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(enabled = !exporting && index > 0, onClick = { moveTo(index - 1) }) { Text("Previous") }
                TextButton(enabled = !exporting && index < LearningLoop.lessons.lastIndex, onClick = { moveTo(index + 1) }) { Text("Next") }
            }
            Button(enabled = !exporting, onClick = { if (save()) export.launch("SHAI-learning-log.txt") }) { Text("Export study log") }
            Text("Choose a private local destination for offline use. No automatic upload.")
            TextButton(enabled = !exporting, onClick = { if (save()) onBack() }) { Text("Save and return to chat") }
            Text(message)
            Text("Latest saved answers only. No code execution, model retraining, or new authority. Logs are local, self-reported research evidence.")
        }
    }
}
