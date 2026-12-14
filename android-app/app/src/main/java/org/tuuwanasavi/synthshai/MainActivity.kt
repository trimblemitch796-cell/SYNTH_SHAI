package org.tuuwanasavi.synthshai

import android.os.Bundle
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.TextButton
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp

private val background = Color(0xFF0D1526)
private val readableText = Color(0xFFF3F7FF)
private val secondaryText = Color(0xFFCEDCF0)
private const val maxChatLines = 120
/** Shown near the input while no model is loaded (normal chat mode only). */
private const val noModelHint = "No model loaded yet. You can look up codes like /codes or 333 now; select a GGUF to chat."

private data class ChatLine(val id: Int, val content: String, val fromHuman: Boolean, val origin: LineOrigin, val event: String, val stored: String = content)

class MainActivity : ComponentActivity() {
    // EMU-06 (Pluto): the debug-only Lesson 001 save barrier. Null (no barrier, zero delay) in release builds and on normal
    // launches without the debug extra.
    private var lessonSaveBarrier: Lesson001SaveBarrier? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (BuildConfig.DEBUG) {
            // The extra is read and parsed only here; release builds never look at it.
            val requested = intent?.takeIf { it.hasExtra(Lesson001TestHooks.EXTRA_SAVE_BARRIER_MS) }
                ?.getLongExtra(Lesson001TestHooks.EXTRA_SAVE_BARRIER_MS, 0L)
            lessonSaveBarrier = Lesson001TestHooks.saveBarrier(requested, filesDir)
        }
        val barrier = lessonSaveBarrier
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    onSurface = readableText,
                    onSurfaceVariant = secondaryText
                )
            ) {
                ShaiOfflineScreen(barrier)
            }
        }
    }

    override fun onDestroy() {
        lessonSaveBarrier?.close()  // EMU-06: never leave a held save behind
        lessonSaveBarrier = null
        super.onDestroy()
    }
}

/**
 * [lessonSaveBarrier] is the EMU-06 test hook (Pluto): null (no wait) in release builds and on normal launches without the
 * debug extra. When a debug build is started with [Lesson001TestHooks.EXTRA_SAVE_BARRIER_MS], each Lesson 001 save is held
 * BEFORE its write until the emulator test releases it (bounded by the barrier's cap), so the test can check the pending
 * state (Saving…, controls disabled) at its own pace. The write itself is unchanged.
 */
@Composable
private fun ShaiOfflineScreen(lessonSaveBarrier: Lesson001SaveBarrier? = null) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("local_model", 0) }
    // Restored lines are re-checked and labelled by origin (ChatTrust); older unlabelled history shows as UNVERIFIED.
    val restored = remember { ChatTrust.restore(ChatHistoryCodec.decode(prefs.getString("chat_history", null)), prefs.getString("chat_origins", null)) }
    var nextId by remember { mutableStateOf(restored.size + 1) }
    val messages = remember { mutableStateListOf<ChatLine>().apply {
        restored.forEachIndexed { i, line -> add(ChatLine(i + 1, line.content, line.fromHuman, line.origin, line.event, line.stored)) }
    } }
    var model by remember { mutableStateOf(prefs.getString("uri", null)?.let(Uri::parse)) }
    var sourceMode by remember { mutableStateOf(false) }
    var sourceIndex by remember { mutableStateOf(0) }
    var sourcePage by remember { mutableStateOf(0) }
    var sourcePreview by remember { mutableStateOf(false) }
    // Lesson 001 is fixed offline text: it works with no model and never enters the chat or the model.
    var lessonOpen by remember { mutableStateOf(false) }
    var progressSave by remember { mutableStateOf(ProgressSave(Lesson001.decode(prefs.getString("lesson001", null)))) }
    val lesson = progressSave.state
    var explSave by remember { mutableStateOf(ExplanationSave.fromSaved(prefs.getString("lesson001_explanation", null))) }
    var lessonExplain by remember { mutableStateOf(explSave.current) }
    val lessonProgressPending = progressSave.pending  // round 6: at most one progress write in flight
    var lessonExplainFeedback by remember { mutableStateOf<String?>(null) }
    // Rounds 4-5: lesson saves use commit() on a background thread; "saved" is shown only when commit() returned true
    // and the text on screen is still the text that was saved.
    var lessonSaveFailed by remember { mutableStateOf(false) }
    fun writeLesson(key: String, value: String): Boolean = prefs.edit().putString(key, value).commit()
    fun readSource(): String {
        val name = SourceReader.files[sourceIndex]
        val bytes = context.assets.open("source_reader/$name").use { it.readBytes() }
        val hash = context.assets.open("source_reader/$name.sha256").bufferedReader().use { it.readText() }
        return SourceReader.verify(name, bytes, hash)
    }
    // Shared SHAI persona (shai_persona/SHAI_PERSONA.txt, copied into the assets at build time). Read on demand, like source.
    fun readPersona(): String =
        ShaiPersona.render(context.assets.open(ShaiPersona.ASSET_PATH).use { it.readBytes() }.decodeToString(throwOnInvalidSequence = true))
    // "Speak reply": off by default. Android's built-in text-to-speech reads only replies OutputGuard ALLOWED (ReplySpeech).
    var speakOn by remember { mutableStateOf(ReplySpeech.safeFlag { prefs.getBoolean("speak_reply", false) }) }
    val ready = model != null
    var status by remember { mutableStateOf(previousGenerationExit(context, prefs) ?: if (ready) "Model ready" else "Select the Qwen2.5-0.5B-Instruct Q4_K_M file") }
    var busy by remember { mutableStateOf(false) }
    val stop = remember { AtomicBoolean(false) }
    val scope = rememberCoroutineScope()
    DisposableEffect(Unit) { onDispose { stop.set(true) } }
    // A speech notice means the speaker gave up: show it, and show the toggle as OFF (its real state). Turning it on
    // again is the retry (a fresh engine, nothing old queued).
    // speechNotice keeps a speech notice that arrives during work, so "Model ready" or "Chat cleared" cannot hide it (Hope R3).
    var speechNotice by remember { mutableStateOf<String?>(null) }
    val speaker = remember { TtsReplySpeaker(context) { message -> speechNotice = message; status = message; speakOn = false; prefs.edit().putBoolean("speak_reply", false).apply() } }
    // Speech stops and pending playback is dropped when the app leaves the screen (pause or stop); replies that finish
    // while paused are never spoken (ReplySpeech.mayAutoSpeak). The engine is shut down when the screen is disposed.
    val lifecycleOwner = LocalLifecycleOwner.current
    val screenPaused = remember { AtomicBoolean(false) }
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_PAUSE, Lifecycle.Event.ON_STOP -> { screenPaused.set(true); speaker.stop() }
                Lifecycle.Event.ON_RESUME -> screenPaused.set(false)
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer); speaker.shutdown() }
    }
    var draft by remember { mutableStateOf(prefs.getString("chat_draft", "").orEmpty().take(1000)) }
    val view = LocalView.current
    // Android honors this only while this view is visible. No wake-lock permission,
    // background execution or prevention of an explicit power-button lock.
    DisposableEffect(view, busy) {
        view.keepScreenOn = busy
        onDispose { view.keepScreenOn = false }
    }
    val listState = rememberLazyListState()
    // Errors: a fixed friendly message plus a local error code on screen; the detail goes to the local log only.
    // The app's ONE logcat call. Callers pass only a local code and exception class names, never a message or text.
    fun logLocal(line: String) { android.util.Log.w("SYNTH_SHAI", line) }
    fun showError(error: UserError, e: Throwable) {
        status = error.status
        // Logcat only (no app log file exists). Every build logs only the error code and exception class (debug builds
        // also the cause's class). No exception message, prompt or model text is ever logged (round 4).
        logLocal(ErrorReport.logLine(error, e, BuildConfig.DEBUG))
    }
    fun runWork(label: String, work: suspend () -> Unit) {
        if (busy) return
        busy = true
        stop.set(false)
        speechNotice = null
        status = label
        scope.launch {
            try {
                work()
                status = ReplySpeech.statusAfterWork(stop.get(), speechNotice)
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: OutOfMemoryError) {
                showError(ErrorReport.forWork(e, false), e)
            } catch (e: Exception) {
                if (stop.get()) status = "Stopped" else showError(ErrorReport.forWork(e, label.startsWith("Preparing")), e)
            } catch (e: LinkageError) {
                showError(ErrorReport.forWork(e, false), e)
            } finally {
                busy = false
            }
        }
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) runWork("Preparing private model copy…") {
            withContext(Dispatchers.IO) {
                withVerifiedModel(context, uri, stop) { }
                context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            val previous = model
            prefs.edit().putString("uri", uri.toString()).apply()
            model = uri
            if (previous != null && previous != uri) runCatching {
                context.contentResolver.releasePersistableUriPermission(previous, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
        }
    }

    // Saves the visible chat and clears the saved draft. Used by both the model reply path and code lookups.
    // Round 4 fix: text and origins are cut from ONE bounded list, so restore() never sees a size mismatch.
    fun encodedChatAndOrigins(): Pair<String, String> {
        val kept = ChatTrust.bounded(messages.map { TrustedLine(it.fromHuman, it.content, it.origin, it.event, it.stored) })
        return ChatHistoryCodec.encode(kept.map { StoredChatLine(it.fromHuman, it.stored) }) to ChatTrust.encodeOrigins(kept)  // original text, even when hidden
    }
    fun writeChatHistory(saved: Pair<String, String>) {
        prefs.edit().putString("chat_history", saved.first).putString("chat_origins", saved.second).remove("chat_draft").commit()
    }

    fun sendMessage() {
        val typed = draft.trim()
        if (typed.isEmpty() || busy) return
        if (typed.length > 16384) { status = "Message is too long. Shorten it before generating."; return }
        // Local reference commands never enter the model or action pipeline.
        if (!sourceMode) {
            val reference = SynthCodeRegistry.respond(typed)
            if (reference != null) {
                messages.add(ChatLine(nextId++, typed, true, LineOrigin.USER, "U"))
                messages.add(ChatLine(nextId++, reference, false, LineOrigin.SYSTEM, "R"))
                while (messages.size > maxChatLines) messages.removeAt(0)
                draft = ""
                // Saved like a model reply (commit, so it survives an immediate close), but right away on this thread:
                // a lookup is quick and must not show "Generating" or touch the model state.
                writeChatHistory(encodedChatAndOrigins())
                status = "Local code reference — 144 HOLD"
                return
            }
        }
        // No model yet: ordinary text cannot be answered. Say so instead of silently doing nothing.
        if (!ready) { if (!sourceMode) status = noModelHint; return }
        val selected = model ?: return
        val sourceLabel = if (sourceMode) "${SourceReader.files[sourceIndex]} section ${sourcePage + 1}" else null
        val persona = try {
            readPersona()
        } catch (e: Exception) {
            // Fail closed: never fall back to an unreviewed prompt.
            status = "Persona unavailable; no answer generated."
            return
        }
        val prompt = if (sourceMode) {
            try {
                SourceReader.prompt(SourceReader.files[sourceIndex], sourcePage, readSource(), typed, persona)
            } catch (e: SourceReader.QuestionTooLong) {
                status = "This question is too long for the phone model with source. Please shorten it."
                return
            } catch (e: Exception) {
                showError(ErrorReport.forSource(e), e)
                return
            }
        } else buildString {
            append("<|im_start|>system\n").append(persona).append("<|im_end|>\n")
            fun turn(role: String, text: String) {
                append("<|im_start|>").append(role).append('\n')
                append(text.replace("<|", "< |")).append("<|im_end|>\n")
            }
            // Keep only complete recent exchanges. Native code enforces the token limit.
            // Registry lookups are fixed reference text, not conversation: keep them out of the model's context.
            SynthCodeRegistry.withoutReferenceExchanges(messages.map { StoredChatLine(it.fromHuman, it.content) })
                .takeLast(4).forEach { turn(if (it.fromHuman) "user" else "assistant", it.content) }
            turn("user", typed)
            append("<|im_start|>assistant\n")
        }
        if (prompt.length > 32768) { status = "Conversation is too long. Clear chat or shorten the message."; return }
        runWork("Generating on this phone…") {
            prefs.edit().putLong("generation_started", System.currentTimeMillis())
                .putInt("generation_pid", android.os.Process.myPid()).commit()
            try {
            val response = withContext(Dispatchers.Default) {
                withVerifiedModel(context, selected, stop) { modelPath ->
                    LocalEngine.generate(modelPath, prompt.encodeToByteArray(), stop).decodeToString().trim()
                }
            }
            if (!stop.get()) {
                // Every generated reply passes the fail-closed output guard before display or storage.
                // A held reply is replaced by a 144 HOLD notice; the raw text is never shown or saved.
                val shown = OutputGuard.displayGuarded(response, sourceLabel)
                // Re-guards, then speaks only an ALLOWED reply, only in the foreground; a held reply stays silent. Speech is
                // optional: offerSafely turns any failure into "no speech", so the reply below is still added and saved.
                val foreground = ReplySpeech.mayAutoSpeak(lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED), screenPaused.get())
                val spoken = ReplySpeech.offerSafely(shown, sourceLabel, speakOn, speaker, foreground,
                    onFailure = { e -> logLocal("SPEECH-OFFER-01 " + e.javaClass.simpleName) })
                if (spoken == SpeechOutcome.CHECK_TIMED_OUT) speechNotice = ReplySpeech.CHECK_TIMED_OUT_NOTICE
                messages.add(ChatLine(nextId++, if (sourceLabel == null) typed else "[Source: $sourceLabel] $typed", true, LineOrigin.USER, "U"))
                messages.add(ChatLine(nextId++, shown.text, false, if (shown.held) LineOrigin.SYSTEM else LineOrigin.MODEL,
                    if (shown.held) "H:${shown.reason}/${shown.rule}" else "M"))
                while (messages.size > maxChatLines) messages.removeAt(0)
                draft = ""
                val saved = encodedChatAndOrigins()
                withContext(Dispatchers.IO) { writeChatHistory(saved) }
            }
            } finally {
                prefs.edit().remove("generation_started").remove("generation_pid").apply()
            }
        }
    }

    LaunchedEffect(messages.size, messages.lastOrNull()?.id) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.lastIndex)
    }

    Surface(modifier = Modifier.fillMaxSize(), color = background, contentColor = readableText) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .imePadding()
                .navigationBarsPadding()
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text(
                "SYNTH_SHAI",
                style = MaterialTheme.typography.headlineMedium,
                color = readableText
            )
            Text(
                "ON-DEVICE AI  •  144 HOLD  •  Recent chat saved locally",
                style = MaterialTheme.typography.labelMedium,
                color = Color(0xFFB8D6FF)
            )
            Text(
                status,
                style = MaterialTheme.typography.bodySmall,
                color = secondaryText
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (!busy) Button(onClick = { picker.launch(arrayOf("*/*")) }) { Text("Select GGUF") }
                if (busy) Button(onClick = { stop.set(true); speaker.stop() }) { Text("Stop") }
                if (!busy && messages.isNotEmpty()) Button(onClick = { speechNotice = null; speaker.stop(); messages.clear(); draft = ""; prefs.edit().remove("chat_history").remove("chat_origins").remove("chat_draft").commit(); status = speechNotice ?: "Chat cleared" }) { Text("Clear chat") }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(enabled = !busy, onClick = { sourceMode = !sourceMode }) {
                    Text(if (sourceMode) "Read my code: ON" else "Read my code: OFF")
                }
                if (!sourceMode) TextButton(enabled = !busy, onClick = { lessonOpen = true }) { Text("Lesson 001") }
                if (sourceMode) TextButton(enabled = !busy, onClick = {
                    try { readSource(); sourcePreview = true }
                    catch (e: Exception) { status = "Source unavailable; no answer generated." }
                }) { Text("Choose section") }
            }
            TextButton(onClick = {
                speakOn = !speakOn
                prefs.edit().putBoolean("speak_reply", speakOn).apply()
                if (!speakOn) speaker.stop() else speaker.retry()
            }) { Text(if (speakOn) "Speak reply: ON" else "Speak reply: OFF") }
            Text(ReplySpeech.ACCURACY_NOTE, style = MaterialTheme.typography.labelSmall, color = secondaryText)
            if (sourceMode) Text(
                "${SourceReader.files[sourceIndex]} · section ${sourcePage + 1} · read-only · question ≤300 characters. Previous chat is excluded.",
                style = MaterialTheme.typography.labelSmall
            )
            if (lessonOpen) AlertDialog(
                onDismissRequest = { lessonOpen = false },
                title = { Text(Lesson001.TITLE) },
                text = { Column(modifier = Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(Lesson001.PRACTICE_LABEL, style = MaterialTheme.typography.labelSmall, color = Color(0xFFFFD27A))
                    Text(Lesson001.QUOTED_CLAIM, style = MaterialTheme.typography.bodyMedium)
                    Text(Lesson001.QUESTION, style = MaterialTheme.typography.bodyMedium)
                    Lesson001.options.forEachIndexed { i, option ->
                        // Round 6 (SHAI): disabled while a save is pending, and the click re-checks the live state, so two
                        // saves can never finish out of order and the stored answer always matches the screen.
                        TextButton(enabled = lessonProgressPending == 0, onClick = {
                            if (progressSave.pending > 0) return@TextButton
                            val (next, toWrite) = progressSave.tap(i)
                            progressSave = next
                            if (toWrite != null) scope.launch {
                                lessonSaveBarrier?.let { withContext(Dispatchers.IO) { it.await() } }  // EMU-06 debug-only barrier; zero in release builds and on normal launches without the debug extra
                                val ok = withContext(Dispatchers.IO) { writeLesson("lesson001", toWrite) }
                                progressSave = progressSave.finished(ok)
                                lessonSaveFailed = !ok
                            }
                        }) { Text(option) }
                    }
                    Lesson001.feedbackFor(lesson)?.let {
                        Text(Lesson001.STATUS_FEEDBACK_HEADING, style = MaterialTheme.typography.labelSmall)
                        Text(it, style = MaterialTheme.typography.bodySmall)
                        if (lesson.lastChoice == Lesson001.CORRECT) Text(Lesson001.SOURCE_NOTE, style = MaterialTheme.typography.labelSmall, color = secondaryText)
                    }
                    Lesson001.statuses(lesson, explSave.status == SaveStatus.SAVED, null,
                        saveFailed = lessonSaveFailed || explSave.status == SaveStatus.FAILED,
                        saving = lessonProgressPending > 0 || explSave.status == SaveStatus.PENDING).forEach {
                        Text(it, style = MaterialTheme.typography.labelSmall, color = secondaryText)
                    }
                    if (lesson.passed) {
                        OutlinedTextField(value = lessonExplain, onValueChange = { lessonExplain = it.take(500); lessonExplainFeedback = null; explSave = explSave.edited(lessonExplain) },
                            label = { Text(Lesson001.EXPLAIN_PROMPT) }, maxLines = 4)
                        TextButton(enabled = explSave.status != SaveStatus.PENDING, onClick = {
                            lessonExplainFeedback = Lesson001.explanationFeedback(lessonExplain)
                            val (next, toWrite) = explSave.edited(lessonExplain).begin()
                            explSave = next
                            if (toWrite != null) scope.launch {
                                lessonSaveBarrier?.let { withContext(Dispatchers.IO) { it.await() } }  // EMU-06 debug-only barrier; zero in release builds and on normal launches without the debug extra
                                val ok = withContext(Dispatchers.IO) { writeLesson("lesson001_explanation", toWrite) }
                                explSave = explSave.finished(toWrite, ok)
                            }
                        }) { Text("Save and check my words") }
                        lessonExplainFeedback?.let {
                            Text(Lesson001.EXPLAIN_LABEL, style = MaterialTheme.typography.labelSmall, color = Color(0xFFFFD27A))
                            Text(it, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                } },
                confirmButton = { TextButton(onClick = { lessonOpen = false }) { Text("Close") } }
            )
            if (sourcePreview) {
                val source = runCatching { readSource() }.getOrDefault("")
                val pages = SourceReader.pages(source)
                AlertDialog(
                    onDismissRequest = { sourcePreview = false },
                    title = { Text("${SourceReader.files[sourceIndex]} ${sourcePage + 1}/${pages.size}") },
                    text = { Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                        Text(pages.getOrElse(sourcePage) { "Source unavailable" }, style = MaterialTheme.typography.bodySmall)
                        Row {
                            TextButton(onClick = { sourceIndex = (sourceIndex + 1) % SourceReader.files.size; sourcePage = 0 }) { Text("Next file") }
                            TextButton(enabled = sourcePage > 0, onClick = { sourcePage-- }) { Text("Back") }
                            TextButton(enabled = sourcePage + 1 < pages.size, onClick = { sourcePage++ }) { Text("Next") }
                        }
                    } },
                    confirmButton = { TextButton(onClick = { sourcePreview = false }) { Text("Use section") } }
                )
            }
            LazyColumn(
                state = listState,
                modifier = Modifier.weight(1f).fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                items(messages, key = { it.id }) { line ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = if (line.fromHuman) Arrangement.End else Arrangement.Start
                    ) {
                        // Style and header come from the line's origin, never from its text (model text cannot pose as a notice).
                        val header = when (line.origin) {
                            LineOrigin.SYSTEM -> ChatTrust.SYSTEM_LABEL
                            LineOrigin.MODEL -> ChatTrust.MODEL_LABEL
                            LineOrigin.UNVERIFIED -> ChatTrust.UNVERIFIED_LABEL
                            LineOrigin.HIDDEN -> ChatTrust.HIDDEN_LABEL
                            LineOrigin.USER -> null
                        }
                        Card(
                            modifier = Modifier.fillMaxWidth(0.88f),
                            shape = RoundedCornerShape(14.dp),
                            colors = CardDefaults.cardColors(
                                containerColor = when (line.origin) {
                                    LineOrigin.USER -> Color(0xFF264D75)
                                    LineOrigin.SYSTEM -> Color(0xFF4A3B12)
                                    LineOrigin.UNVERIFIED -> Color(0xFF3A2F3F)
                                    LineOrigin.HIDDEN -> Color(0xFF33363B)
                                    LineOrigin.MODEL -> Color(0xFF253044)
                                },
                                contentColor = readableText
                            )
                        ) {
                            if (header != null) Text(
                                header,
                                modifier = Modifier.padding(start = 12.dp, end = 12.dp, top = 8.dp),
                                style = MaterialTheme.typography.labelSmall,
                                color = if (line.origin == LineOrigin.SYSTEM) Color(0xFFFFD27A) else secondaryText
                            )
                            Text(
                                line.content,
                                modifier = Modifier.padding(12.dp),
                                color = readableText
                            )
                        }
                    }
                }
            }
            if (!ready && !sourceMode) Text(
                noModelHint,
                style = MaterialTheme.typography.bodySmall,
                color = secondaryText
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.Bottom
            ) {
                OutlinedTextField(
                    value = draft,
                    enabled = !busy && (ready || !sourceMode),
                    onValueChange = { draft = it.take(1000); prefs.edit().putString("chat_draft", draft).apply() },
                    label = { Text("Message SHAI (offline)") },
                    modifier = Modifier.weight(1f),
                    maxLines = 3,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { sendMessage() }),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = readableText,
                        unfocusedTextColor = readableText,
                        focusedLabelColor = secondaryText,
                        unfocusedLabelColor = secondaryText,
                        focusedBorderColor = Color(0xFFB9A2FF),
                        unfocusedBorderColor = secondaryText
                    )
                )
                Spacer(modifier = Modifier.width(8.dp))
                Button(
                    enabled = !busy && draft.isNotBlank() && (ready || (!sourceMode && SynthCodeRegistry.respond(draft) != null)),
                    onClick = { sendMessage() }
                ) { Text("Send") }
            }
        }
    }
}
