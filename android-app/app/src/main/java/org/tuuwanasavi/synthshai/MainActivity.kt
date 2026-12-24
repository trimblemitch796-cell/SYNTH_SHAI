package org.tuuwanasavi.synthshai

import android.os.Bundle
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.rememberCoroutineScope
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.LifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CoroutineScope
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CoroutineDispatcher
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

internal data class ChatLine(val id: Int, val content: String, val fromHuman: Boolean, val origin: LineOrigin, val event: String, val stored: String = content)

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
    val appContext = context.applicationContext
    val prefs = remember { context.getSharedPreferences("local_model", 0) }
    // Restored lines are re-checked and labelled by origin (ChatTrust); older unlabelled history shows as UNVERIFIED.
    val restored = remember { ChatTrust.restore(ChatHistoryCodec.decode(prefs.getString("chat_history", null)), prefs.getString("chat_origins", null)) }
    // Generation state lives in a ViewModel, which survives rotation and screen recreation (see ChatGenerationViewModel).
    val vm = remember {
        ViewModelProvider(
            context as ComponentActivity,
            ChatGenerationViewModelFactory(prefs.getString("uri", null)?.let(Uri::parse)),
        )[ChatGenerationViewModel::class.java].also { fresh ->
            if (fresh.nextId == 1 && fresh.messages.isEmpty()) {
                restored.forEachIndexed { i, line -> fresh.messages.add(ChatLine(i + 1, line.content, line.fromHuman, line.origin, line.event, line.stored)) }
                fresh.nextId = restored.size + 1
            }
        }
    }
    val messages = vm.messages
    remember { vm.prefs = prefs }  // the ViewModel saves chat history with the app's private preferences
    var model by vm::model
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
    val ready = model != null
    // Start-up status, the "Speak reply" toggle and the saved draft are read once per ViewModel (first screen only). A screen
    // recreated by rotation never re-reads them, so it always shows the ViewModel's own state (e.g. "Generating…", a draft a
    // finished reply already cleared). Seeding runs in remember{} (once per screen), never as a write during composition.
    remember {
        if (!vm.screenStateSeeded) {
            vm.status = previousGenerationExit(context, prefs) ?: if (ready) "Model ready" else "Select the Qwen2.5-0.5B-Instruct Q4_K_M file"
            vm.speakReply = ReplySpeech.safeFlag { prefs.getBoolean("speak_reply", false) }
            vm.draft = prefs.getString("chat_draft", "").orEmpty().take(1000)
            vm.screenStateSeeded = true
        }
    }
    // Single source of truth: the status line, the speech notice, the "Speak reply" toggle and the input draft all live in
    // the ViewModel, so the screen and the ViewModel can never disagree and nothing is synced during composition.
    var status by vm::status
    var speakOn by vm::speakReply
    var draft by vm::draft
    // speechNotice keeps a speech notice that arrives during work, so "Model ready" or "Chat cleared" cannot hide it (Hope R3).
    var speechNotice by vm::speechNotice
    val busy = vm.busy
    val stop = vm.stop
    // Lesson 001 saves keep the screen's own scope (unchanged). Model copy and generation run on the ViewModel's scope.
    val scope = rememberCoroutineScope()
    // A speech notice means the speaker gave up: show it, and show the toggle as OFF (its real state). Turning it on
    // again is the retry (a fresh engine, nothing old queued).
    // The speaker's give-up callback writes straight into the ViewModel (the single source of truth), so it is kept even if
    // this screen was disposed by a rotation before the callback ran.
    val speaker = remember {
        TtsReplySpeaker(context) { message -> speechNotice = message; status = message; speakOn = false; prefs.edit().putBoolean("speak_reply", false).apply() }
    }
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
    // Attach this screen's speech objects to the ViewModel while it is composed; detach on dispose WITHOUT stopping
    // generation (rotation disposes and recreates the screen while a reply may still be generating).
    DisposableEffect(vm, speaker) {
        vm.attach(
            speaker = speaker,
            lifecycle = lifecycleOwner,
            screenPaused = screenPaused,
        )
        onDispose { vm.detach(speaker) }
    }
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
    SideEffect { vm.logLocalFn = { line -> logLocal(line) } }
    fun showError(error: UserError, e: Throwable) {
        status = error.status
        // Logcat only (no app log file exists). Every build logs only the error code and exception class (debug builds
        // also the cause's class). No exception message, prompt or model text is ever logged (round 4).
        logLocal(ErrorReport.logLine(error, e, BuildConfig.DEBUG))
    }
    // Model copy and generation run on the ViewModel's scope, so leaving or recreating the screen does not cancel them.
    // Errors during model copy or generation are handled by the ViewModel itself (vm.fail), never by a screen closure.
    fun runWork(label: String, work: suspend () -> Unit) = vm.runWork(label, work)
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) runWork("Preparing private model copy…") {
            withContext(Dispatchers.IO) {
                withVerifiedModel(appContext, uri, stop) { }
                appContext.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            val previous = model
            prefs.edit().putString("uri", uri.toString()).apply()
            model = uri
            if (previous != null && previous != uri) runCatching {
                appContext.contentResolver.releasePersistableUriPermission(previous, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
        }
    }

    // Saves the visible chat and clears the saved draft. Used by both the model reply path and code lookups.
    // Round 4 fix: text and origins are cut from ONE bounded list, so restore() never sees a size mismatch.
    fun encodedChatAndOrigins(): Pair<String, String> = vm.encodedChatAndOrigins()
    fun writeChatHistory(saved: Pair<String, String>) = vm.writeChatHistory(saved)

    fun sendMessage() {
        val typed = draft.trim()
        if (typed.isEmpty() || busy) return
        if (typed.length > 16384) { status = "Message is too long. Shorten it before generating."; return }
        // Local reference commands never enter the model or action pipeline.
        if (!sourceMode) {
            val reference = SynthCodeRegistry.respond(typed)
            if (reference != null) {
                // Lookups share the ViewModel's id counter with generated turns, so chat line ids stay unique after rotation.
                messages.add(ChatLine(vm.nextId++, typed, true, LineOrigin.USER, "U"))
                messages.add(ChatLine(vm.nextId++, reference, false, LineOrigin.SYSTEM, "R"))
                while (messages.size > maxChatLines) messages.removeAt(0)
                // Saved like a model reply (commit, so it survives an immediate close), but right away on this thread:
                // a lookup is quick and must not show "Generating" or touch the model state. The input is cleared only
                // after the history is saved.
                when (vm.saveHistory(encodedChatAndOrigins(), true)) {
                    HistorySaveResult.SAVED -> {
                        draft = ""
                        status = "Local code reference — 144 HOLD"
                    }
                    HistorySaveResult.SAVED_DRAFT_NOT_CLEARED -> {
                        draft = ""
                        status = "Reply saved, but could not clear saved draft"
                    }
                    HistorySaveResult.FAILED -> status = "Reply shown, but local save failed"
                }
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
        val app = appContext
        runWork("Generating on this phone…") {
            vm.generateReply(app, selected, prompt, sourceLabel, typed)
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
                if (!busy && messages.isNotEmpty()) Button(onClick = { vm.clearChat() }) { Text("Clear chat") }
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
                    onValueChange = { vm.updateDraft(it) },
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

/**
 * Holds the chat screen's generation state outside the screen itself, so rotating the phone (which destroys and recreates
 * MainActivity) or the screen otherwise leaving composition does NOT stop a reply that is being generated, and does not
 * lose the finished turn: the reply is still guarded, added to [messages] and saved. No permission is added; this does not
 * keep working after the app is swiped away or Android ends the process.
 *
 * Single source of truth (round 2): [messages], [nextId], [model], [busy], [status], [speechNotice], [speakReply], [draft],
 * [stop], and the work started by [runWork] (model copy and reply generation), which runs on [scope] (viewModelScope in the
 * app; a test scope can be injected). The screen reads and writes these directly (e.g. `var status by vm::status`), so there
 * is no duplicated screen state and no sync during composition. Lesson 001, Read my code and the speech objects stay in
 * the screen.
 *
 * Speech stays tied to the screen: the screen [attach]es its speaker and lifecycle while it is composed and detaches on
 * dispose. A reply that finishes while no screen is attached is shown and saved but never spoken (same rule as a reply that
 * finishes in the background). No Activity or screen object is kept after detach. No log call here (the app's ONE logcat
 * call stays in the screen).
 *
 * Test seams (JVM tests only; the app uses the defaults): [engine] replaces the native model call, [persistHistory]
 * replaces the SharedPreferences write, and [ioDispatcher] / [generationDispatcher] replace the background dispatchers, so
 * ChatGenerationViewModelTest runs this exact production [generateReply].
 */
internal class ChatGenerationViewModel(
    internal val injectedScope: CoroutineScope? = null,
    initialModel: Uri? = null,
    /** Runs the model on a verified copy and returns the raw reply. Default: the real on-device engine. */
    private val engine: (context: android.content.Context?, selected: Uri?, prompt: String, stop: AtomicBoolean) -> String =
        { context, selected, prompt, stop ->
            withVerifiedModel(checkNotNull(context), checkNotNull(selected), stop) { modelPath ->
                LocalEngine.generate(modelPath, prompt.encodeToByteArray(), stop).decodeToString().trim()
            }
        },
    /**
     * Saves the encoded chat; the second argument says whether the saved "chat_draft" may be removed. Returns true only if
     * the save was committed. Default: [writeChatHistory] on the app's preferences.
     */
    private val persistHistory: ((Pair<String, String>, Boolean) -> HistorySaveResult)? = null,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
    private val generationDispatcher: CoroutineDispatcher = Dispatchers.Default,
) : ViewModel() {
    /** Work scope: viewModelScope (main thread, cancelled in onCleared) unless a test injects one. */
    val scope: CoroutineScope by lazy { injectedScope ?: viewModelScope }

    var nextId = 1
    val messages = mutableStateListOf<ChatLine>()
    var model by mutableStateOf(initialModel)
    var status by mutableStateOf("")
    var busy by mutableStateOf(false)
    val stop = AtomicBoolean(false)

    /** Speech notice (speaker gave up, or the safety re-check timed out). Kept here so it survives rotation (Hope R3). */
    var speechNotice by mutableStateOf<String?>(null)
    /** "Speak reply" toggle. Read live when a reply is offered, so turning it off just before completion keeps it silent. */
    var speakReply by mutableStateOf(false)
    /** The input box text. Owned here so a finished reply clears it atomically and a rotated screen never reloads it. */
    var draft by mutableStateOf("")
    /** True once the first screen seeded [status], [speakReply] and [draft] from the saved preferences. */
    var screenStateSeeded = false

    // The attached screen's speech objects (null while no screen is composed, e.g. during a rotation).
    private var uiSpeaker: OfflineSpeaker? = null
    private var uiLifecycle: LifecycleOwner? = null
    private var uiScreenPaused: AtomicBoolean? = null

    /** Counts finished replies that cleared the input (diagnostics for tests). */
    var repliesThatClearedDraft = 0
        private set

    /** `Speak reply` as it is set right now (also while no screen is attached: the toggle lives here, not on the screen). */
    val speakOn: Boolean get() = speakReply

    /** The attached screen's speaker, or a silent sink while no screen is attached. */
    val speaker: SpeechSink = object : SpeechSink {
        override fun speak(chunk: String) { uiSpeaker?.let { speakOnSink(it, chunk) } }
        override fun stop() { uiSpeaker?.stop() }
        override val canSpeak: Boolean get() = uiSpeaker?.canSpeak ?: false
    }

    private val pausedFlag = ScreenPausedFlag { uiScreenPaused?.get() ?: true }  // no screen attached: treat as paused, never speak
    val screenPaused get() = pausedFlag

    private val detachedLifecycle = object : Lifecycle() {
        override val currentState: State get() = State.DESTROYED
        override fun addObserver(observer: LifecycleObserver) = Unit
        override fun removeObserver(observer: LifecycleObserver) = Unit
    }
    private val attachedLifecycle = object : Lifecycle() {
        override val currentState: State get() = uiLifecycle?.lifecycle?.currentState ?: State.DESTROYED
        override fun addObserver(observer: LifecycleObserver) = Unit
        override fun removeObserver(observer: LifecycleObserver) = Unit
    }
    /** The attached screen's lifecycle owner, or a DESTROYED stand-in while no screen is attached. */
    val lifecycleOwner: LifecycleOwner = object : LifecycleOwner {
        override val lifecycle: Lifecycle get() = if (uiLifecycle != null) attachedLifecycle else detachedLifecycle
    }

    /** Called by the screen while it is composed. Holds only the screen's speech objects. */
    fun attach(
        speaker: OfflineSpeaker,
        lifecycle: LifecycleOwner,
        screenPaused: AtomicBoolean,
    ) {
        uiSpeaker = speaker
        uiLifecycle = lifecycle
        uiScreenPaused = screenPaused
    }

    /** Called when the screen leaves composition (rotation, recreation). Generation is NOT stopped here. */
    fun detach(speaker: OfflineSpeaker) {
        if (uiSpeaker !== speaker) return  // a newer screen already attached
        uiSpeaker = null
        uiLifecycle = null
        uiScreenPaused = null
    }

    /**
     * Model copy or reply generation. Errors are handled here ([fail]), never by a screen closure, so an error after a
     * rotation updates this ViewModel's status and is logged through the current screen's logger.
     */
    fun runWork(label: String, work: suspend () -> Unit) {
        if (busy) return
        busy = true
        stop.set(false)
        speechNotice = null
        saveFailed = false
        draftNotCleared = false
        status = label
        scope.launch {
            try {
                work()
                status = ReplySpeech.statusAfterWork(stop.get(), speechNotice)
                // A speech notice still wins; otherwise a failed local save stays visible instead of "Model ready".
                if (saveFailed && speechNotice == null && !stop.get()) status = "Reply shown, but local save failed"
                if (draftNotCleared && speechNotice == null && !stop.get()) status = "Reply saved, but could not clear saved draft"
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: OutOfMemoryError) {
                fail(ErrorReport.forWork(e, false), e)
            } catch (e: Exception) {
                if (stop.get()) status = "Stopped" else fail(ErrorReport.forWork(e, label.startsWith("Preparing")), e)
            } catch (e: LinkageError) {
                fail(ErrorReport.forWork(e, false), e)
            } finally {
                busy = false
            }
        }
    }

    internal var logLocalFn: (String) -> Unit = {}
    /** Forwards to the screen's ONE logcat call (ErrorReport lines only); does nothing that logs by itself. */
    fun logLocal(line: String) { logLocalFn(line) }

    // Saves the visible chat and clears the saved draft. Used by both the model reply path and code lookups.
    // Round 4 fix: text and origins are cut from ONE bounded list, so restore() never sees a size mismatch.
    fun encodedChatAndOrigins(): Pair<String, String> {
        val kept = ChatTrust.bounded(messages.map { TrustedLine(it.fromHuman, it.content, it.origin, it.event, it.stored) })
        return ChatHistoryCodec.encode(kept.map { StoredChatLine(it.fromHuman, it.stored) }) to ChatTrust.encodeOrigins(kept)  // original text, even when hidden
    }
    internal var prefs: android.content.SharedPreferences? = null
    /** Test seam (JVM tests only): replaces the stored-chat removal in [clearChat]; returns false if it was not committed. */
    internal var clearHistory: (() -> Boolean)? = null
    /** Test seam (JVM tests only): replaces saving the draft as the user types. */
    internal var saveDraft: ((String) -> Unit)? = null
    /**
     * Returns commit()'s result: false means the chat was NOT saved. A failed commit() still changes the in-memory
     * preferences, so "chat_draft" is never part of that write: it is removed afterwards, in its own edit, only if the
     * history commit succeeded and [clearDraft] is true. A failed save therefore always leaves the saved draft intact.
     */
    fun writeChatHistory(saved: Pair<String, String>, clearDraft: Boolean = true): HistorySaveResult {
        val prefs = checkNotNull(prefs)
        // Step 1: history + origins only. A failed commit() still changes the in-memory preferences, so "chat_draft"
        // is never part of this write.
        val historySaved = prefs.edit().putString("chat_history", saved.first).putString("chat_origins", saved.second).commit()
        if (!historySaved) return HistorySaveResult.FAILED
        if (!clearDraft) return HistorySaveResult.SAVED
        // Step 2: remove the saved draft in its own commit, only after the history is safely stored.
        val draftCleared = prefs.edit().remove("chat_draft").commit()
        return if (draftCleared) HistorySaveResult.SAVED else HistorySaveResult.SAVED_DRAFT_NOT_CLEARED
    }

    /** Saves like [writeChatHistory], through the test seam when one is injected. */
    fun saveHistory(saved: Pair<String, String>, clearDraft: Boolean): HistorySaveResult =
        persistHistory?.invoke(saved, clearDraft) ?: writeChatHistory(saved, clearDraft)

    /**
     * The input field changed. Ignored while work is running (the field is disabled then anyway), so no draft change can
     * race with the decision to clear the sent draft or with the save itself. Otherwise the draft is kept here and saved.
     */
    fun updateDraft(newText: String, persistDraft: (String) -> Unit = saveDraft ?: { text -> prefs?.edit()?.putString("chat_draft", text)?.apply() }) {
        if (busy) return
        draft = newText.take(1000)
        persistDraft(draft)
    }

    /** "Clear chat" (same order as before the ViewModel move), refused while work is running so a reply still being
     * generated can never be lost or reappear after the clear. The old notice is cleared, the speaker stopped (a stop
     * failure may raise a NEW notice), chat and draft cleared, and the status keeps any notice raised by that stop. */
    fun clearChat() {
        if (busy) return
        speechNotice = null
        speaker.stop()
        messages.clear()
        draft = ""
        val clearedOk = clearHistory?.invoke()
            ?: prefs?.edit()?.remove("chat_history")?.remove("chat_origins")?.remove("chat_draft")?.commit()
            ?: true
        // A speech notice raised by stop() still wins; otherwise a failed clear is reported instead of "Chat cleared".
        status = speechNotice ?: if (clearedOk) "Chat cleared" else "Could not clear saved chat"
    }

    /** Set when the last reply was shown but its local save failed (commit() returned false); reset when new work starts. */
    private var saveFailed = false
    /** Set when the last reply's history was saved but removing the saved draft failed; reset when new work starts. */
    private var draftNotCleared = false

    /**
     * Generates one reply on this phone and, unless stopped, guards it, offers it for speech (only while a screen is
     * attached and in the foreground), adds the turn and saves it. Runs on [scope], so it finishes even if the screen is
     * rotated or recreated meanwhile. [context] is the application context (only the default [engine] uses it).
     *
     * Draft: the input is disabled while busy, so [draft] still holds the sent text. Before saving, [draft] is compared with
     * the sent text ([typed], trimmed): only if it still matches may the saved "chat_draft" be removed. After a successful
     * save, the in-memory draft is cleared only if it still matches too, so text typed after that is never erased, in
     * memory or in storage. If the save fails (commit() returned false), the draft is kept and [status] reports it.
     * Because the draft lives here, a rotation before, during or after the save never brings the sent draft back.
     */
    suspend fun generateReply(
        context: android.content.Context?,
        selected: Uri?,
        prompt: String,
        sourceLabel: String?,
        typed: String,
        saveHistory: (Pair<String, String>, Boolean) -> HistorySaveResult = { saved, clearDraft ->
            this.saveHistory(saved, clearDraft)
        },
    ) {
        prefs?.edit()?.putLong("generation_started", System.currentTimeMillis())
            ?.putInt("generation_pid", android.os.Process.myPid())?.commit()
        try {
        val response = withContext(generationDispatcher) { engine(context, selected, prompt, stop) }
        if (!stop.get()) {
            // Every generated reply passes the fail-closed output guard before display or storage.
            // A held reply is replaced by a 144 HOLD notice; the raw text is never shown or saved.
            val shown = OutputGuard.displayGuarded(response, sourceLabel)
            // Re-guards, then speaks only an ALLOWED reply, only in the foreground; a held reply stays silent. Speech is
            // optional: offerSafely turns any failure into "no speech", so the reply below is still added and saved.
            val foreground = ReplySpeech.mayAutoSpeak(lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED), screenPaused.get())
            val spoken = ReplySpeech.offerSafely(shown, sourceLabel, speakOn, speaker, foreground,
                onFailure = { e -> logLocal("SPEECH-OFFER-01 " + e.javaClass.simpleName) })
            speechNotice = ReplySpeech.noticeAfterOffer(spoken, speechNotice)
            messages.add(ChatLine(nextId++, if (sourceLabel == null) typed else "[Source: $sourceLabel] $typed", true, LineOrigin.USER, "U"))
            messages.add(ChatLine(nextId++, shown.text, false, if (shown.held) LineOrigin.SYSTEM else LineOrigin.MODEL,
                if (shown.held) "H:${shown.reason}/${shown.rule}" else "M"))
            while (messages.size > maxChatLines) messages.removeAt(0)
            val saved = encodedChatAndOrigins()
            val shouldClearDraft = draft.trim() == typed
            val saveResult = withContext(ioDispatcher) { saveHistory(saved, shouldClearDraft) }
            when (saveResult) {
                HistorySaveResult.FAILED -> {
                    // Not saved: keep the draft in memory and in storage, and say so (runWork keeps this status at the end).
                    saveFailed = true
                    status = "Reply shown, but local save failed"
                }
                HistorySaveResult.SAVED, HistorySaveResult.SAVED_DRAFT_NOT_CLEARED -> {
                    // The reply is saved. Clear the input only if it still holds the sent text.
                    if (shouldClearDraft && draft.trim() == typed) {
                        draft = ""
                        repliesThatClearedDraft++
                    }
                    if (saveResult == HistorySaveResult.SAVED_DRAFT_NOT_CLEARED) {
                        draftNotCleared = true
                        status = "Reply saved, but could not clear saved draft"
                    }
                }
            }
        }
        } finally {
            prefs?.edit()?.remove("generation_started")?.remove("generation_pid")?.apply()
        }
    }

    /** Shows the fixed error status here (kept even if the screen was recreated) and logs the code via the screen's logger. */
    private fun fail(error: UserError, e: Throwable) {
        status = error.status
        // Logcat only (no app log file exists). Every build logs only the error code and exception class (debug builds
        // also the cause's class). No exception message, prompt or model text is ever logged (round 4).
        logLocal(ErrorReport.logLine(error, e, BuildConfig.DEBUG))
    }

    /** The ViewModel is destroyed only when the screen is really finished (not on rotation): stop native work. */
    public override fun onCleared() {
        stop.set(true)
        detachAll()
        super.onCleared()
    }

    private fun detachAll() {
        uiSpeaker = null
        uiLifecycle = null
        uiScreenPaused = null
        logLocalFn = {}
    }
}

/** Outcome of saving the chat: history saved (and saved draft removed if asked), saved but draft removal failed, or not saved. */
internal enum class HistorySaveResult { SAVED, SAVED_DRAFT_NOT_CLEARED, FAILED }

/** Creates [ChatGenerationViewModel] with the model chosen earlier (saved URI), without capturing an Activity. */
internal class ChatGenerationViewModelFactory(private val initialModel: Uri?) : ViewModelProvider.Factory {
    override fun <T : ViewModel> create(modelClass: Class<T>): T {
        @Suppress("UNCHECKED_CAST")
        return ChatGenerationViewModel(initialModel = initialModel) as T
    }
}

/** Reads the attached screen's paused flag; reports paused while no screen is attached, so a reply is never spoken then. */
internal class ScreenPausedFlag(private val read: () -> Boolean) {
    fun get(): Boolean = read()
}
