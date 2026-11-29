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

private data class ChatLine(val id: Int, val content: String, val fromHuman: Boolean)
private data class ModelInputSnapshot(
    val text: String,
    val sent: Boolean,
    val facts: List<ReviewedFact>,
    val historyLines: Int?
)
private data class ReplyReference(val responseId: Int, val facts: List<ReviewedFact>)

class MainActivity : ComponentActivity() {
    private val generationStop = AtomicBoolean(false)
    override fun onStop() {
        generationStop.set(true)
        // Native release is nonblocking; an active call frees weights after its context.
        try { LocalEngine.releaseModel() } catch (_: LinkageError) { }
        super.onStop()
    }
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        if (level >= android.content.ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW) {
            try { LocalEngine.releaseModel() } catch (_: LinkageError) { }
        }
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    onSurface = readableText,
                    onSurfaceVariant = secondaryText
                )
            ) {
                ShaiOfflineScreen(generationStop)
            }
        }
    }
}

@Composable
private fun ShaiOfflineScreen(stop: AtomicBoolean) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("local_model", 0) }
    val factsPrefs = remember { context.getSharedPreferences("reviewed_facts", 0) }
    val initialFacts = remember {
        runCatching {
            if (factsPrefs.contains("records")) {
                ReviewedFacts.decode(requireNotNull(factsPrefs.getString("records", null)) {
                    "Saved reviewed facts are unavailable."
                })
            } else {
                val seed = context.assets.open("reviewed_facts.tsv").bufferedReader().use { it.readText() }
                val records = ReviewedFacts.seed(seed)
                check(factsPrefs.edit().putString("records", ReviewedFacts.encode(records)).commit()) {
                    "Could not save the initial reviewed facts."
                }
                records
            }
        }
    }
    val reviewedFacts = remember { mutableStateListOf<ReviewedFact>().apply {
        addAll(initialFacts.getOrDefault(emptyList()))
    } }
    var factsWarning by remember { mutableStateOf(initialFacts.exceptionOrNull()?.let {
        "Saved facts unavailable: ${it.message ?: "could not read local records"}"
    }.orEmpty()) }
    var showFacts by remember { mutableStateOf(false) }
    var showInput by remember { mutableStateOf(false) }
    var inputSnapshot by remember { mutableStateOf<ModelInputSnapshot?>(null) }
    var replyReference by remember { mutableStateOf<ReplyReference?>(null) }
    val restored = remember { ChatHistoryCodec.decode(prefs.getString("chat_history", null)) }
    var nextId by remember { mutableStateOf(restored.size + 1) }
    val messages = remember { mutableStateListOf<ChatLine>().apply {
        restored.forEachIndexed { i, line -> add(ChatLine(i + 1, line.content, line.fromHuman)) }
    } }
    var model by remember { mutableStateOf(prefs.getString("uri", null)?.let(Uri::parse)) }
    var sourceMode by remember { mutableStateOf(false) }
    var sourceIndex by remember { mutableStateOf(0) }
    var sourcePage by remember { mutableStateOf(0) }
    var sourcePreview by remember { mutableStateOf(false) }
    fun readSource(): String {
        val name = SourceReader.files[sourceIndex]
        val bytes = context.assets.open("source_reader/$name").use { it.readBytes() }
        val hash = context.assets.open("source_reader/$name.sha256").bufferedReader().use { it.readText() }
        return SourceReader.verify(name, bytes, hash)
    }
    val ready = model != null
    var status by remember { mutableStateOf(previousGenerationExit(context, prefs) ?: if (ready) "Model ready" else "Select the Qwen2.5-0.5B-Instruct Q4_K_M file") }
    var busy by remember { mutableStateOf(false) }
    var lastTiming by remember { mutableStateOf("") }
    var finishNotice by remember { mutableStateOf("") }
    var continuation by remember { mutableStateOf<ContinuedAnswer?>(null) }
    val scope = rememberCoroutineScope()
    DisposableEffect(Unit) { onDispose { stop.set(true) } }
    var draft by remember { mutableStateOf(prefs.getString("chat_draft", "").orEmpty().take(1000)) }
    val view = LocalView.current
    // Android honors this only while this view is visible. No wake-lock permission,
    // background execution or prevention of an explicit power-button lock.
    DisposableEffect(view, busy) {
        view.keepScreenOn = busy
        onDispose { view.keepScreenOn = false }
    }
    val listState = rememberLazyListState()
    fun runWork(label: String, work: suspend () -> Unit) {
        if (busy) return
        busy = true
        stop.set(false)
        status = label
        scope.launch {
            try {
                work()
                status = if (stop.get()) "Stopped" else "Model ready"
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: OutOfMemoryError) {
                status = "The app ran out of memory. Close other apps and try a shorter message."
            } catch (e: Exception) {
                status = if (stop.get()) "Stopped" else e.localizedMessage ?: "Local operation failed"
            } catch (e: LinkageError) {
                status = "The native runtime could not load on this device."
            } finally {
                busy = false
            }
        }
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) runWork("Preparing private model copy…") {
            continuation = null
            finishNotice = ""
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

    fun sendMessage(resume: Boolean = false) {
        val prior = if (resume) continuation else null
        if (resume && (prior == null || draft.isNotBlank())) return
        val typed = if (resume) "Continue" else draft.trim()
        if (typed.isEmpty() || busy || !ready) return
        replyReference = null
        if (typed.length > 16384) { status = "Message is too long. Shorten it before generating."; return }
        val selected = model ?: return
        val sourceLabel = if (prior != null) prior.label else if (sourceMode) "${SourceReader.files[sourceIndex]} section ${sourcePage + 1}" else null
        var prepared: PreparedChatPrompt? = null
        val prompt = try {
            when {
                prior != null -> prior.nextPrompt()
                sourceMode -> SourceReader.prompt(SourceReader.files[sourceIndex], sourcePage, readSource(), typed)
                else -> {
                    val result = ChatPrompt.build(typed,
                        messages.map { StoredChatLine(it.fromHuman, it.content) }, reviewedFacts.toList())
                    prepared = result
                    result.text
                }
            }
        } catch (e: Exception) {
            status = e.message ?: "Input unavailable; no answer generated."
            return
        }
        if (prompt.length > 32768) { status = "Conversation is too long. Clear chat or shorten the message."; return }
        val promptBytes = prompt.encodeToByteArray()
        val snapshot = ModelInputSnapshot(
            promptBytes.decodeToString(), false,
            if (prior != null) inputSnapshot?.facts.orEmpty() else prepared?.facts.orEmpty(),
            if (prior != null) inputSnapshot?.historyLines else prepared?.historyLines
        )
        inputSnapshot = snapshot
        val nativeCalled = AtomicBoolean(false)
        continuation = null
        finishNotice = ""
        runWork("Generating on this phone…") {
            prefs.edit().putLong("generation_started", System.currentTimeMillis())
                .putInt("generation_pid", android.os.Process.myPid()).commit()
            try {
            val started = android.os.SystemClock.elapsedRealtime()
            var verifiedAt = started
            val response = withContext(Dispatchers.Default) {
                withVerifiedModel(context, selected, stop) { modelPath ->
                    verifiedAt = android.os.SystemClock.elapsedRealtime()
                    val generated = try {
                        nativeCalled.set(true)
                        LocalEngine.generate(modelPath, promptBytes, stop)
                    } catch (e: LinkageError) {
                        // Loading the library or resolving the JNI method failed before entry.
                        nativeCalled.set(false)
                        throw e
                    }
                    GenerationResult.parse(generated)
                }
            }
            if (!stop.get()) {
                val ended = android.os.SystemClock.elapsedRealtime()
                lastTiming = "Last chunk (not whole reply): ${(ended - started) / 1000}s · check ${(verifiedAt - started)}ms · load ${response.loadMs}ms (${if (response.reused) "reused" else "cold"}) · setup ${response.setupMs}ms · prompt ${response.promptMs}ms · answer ${response.decodeMs}ms · tokens ${response.inputTokens}/${response.outputTokens}"
                check(response.text.isNotBlank() || (prior != null && response.reason == "end")) { "The model returned no text." }
                val combined = (prior?.text.orEmpty() + response.text)
                val display = if (sourceLabel == null) combined.trim() else "[Generated explanation of $sourceLabel; check against source]\n${combined.trim()}"
                if (prior == null) {
                    messages.add(ChatLine(nextId++, if (sourceLabel == null) typed else "[Source: $sourceLabel] $typed", true))
                    messages.add(ChatLine(nextId++, display, false))
                } else {
                    check(messages.isNotEmpty() && !messages.last().fromHuman)
                    messages[messages.lastIndex] = ChatLine(nextId++, display, false)
                }
                replyReference = ReplyReference(messages.last().id, snapshot.facts.toList())
                val chunks = (prior?.chunks ?: 0) + 1
                if (ReplyRepetition.detected(combined)) {
                    finishNotice = "Repeated text detected. Continuation paused; ask a focused new question. Answer retained for review."
                } else if (response.reason == "limit") {
                    finishNotice = if (chunks < 3) "Reply reached its length limit. Continue uses the same question and source." else "Continuation limit reached. Ask a shorter question."
                    if (chunks < 3) continuation = ContinuedAnswer(prior?.prompt ?: prompt, sourceLabel, combined, chunks)
                }
                while (messages.size > maxChatLines) messages.removeAt(0)
                draft = ""
                val saved = ChatHistoryCodec.encode(messages.map { StoredChatLine(it.fromHuman, it.content) })
                withContext(Dispatchers.IO) {
                    prefs.edit().putString("chat_history", saved).remove("chat_draft").commit()
                }
            }
            } finally {
                inputSnapshot = snapshot.copy(sent = nativeCalled.get())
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
                "${BuildConfig.VERSION_NAME}  •  ON-DEVICE AI  •  144 HOLD  •  Recent chat saved locally",
                style = MaterialTheme.typography.labelMedium,
                color = Color(0xFFB8D6FF)
            )
            Text(
                status,
                style = MaterialTheme.typography.bodySmall,
                color = secondaryText
            )
            if (lastTiming.isNotEmpty()) Text(lastTiming, style = MaterialTheme.typography.labelSmall)
            if (finishNotice.isNotEmpty()) Text(finishNotice, style = MaterialTheme.typography.labelSmall)
            if (continuation != null) TextButton(enabled = !busy && draft.isBlank(), onClick = { sendMessage(true) }) { Text("Continue reply") }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (!busy) Button(onClick = { picker.launch(arrayOf("*/*")) }) { Text("Select GGUF") }
                if (busy) Button(onClick = { stop.set(true) }) { Text("Stop") }
                if (!busy && (messages.isNotEmpty() || inputSnapshot != null)) Button(onClick = {
                    continuation = null
                    finishNotice = ""
                    messages.clear()
                    draft = ""
                    inputSnapshot = null
                    replyReference = null
                    showInput = false
                    prefs.edit().remove("chat_history").remove("chat_draft").commit()
                    status = "Chat cleared"
                }) { Text("Clear chat") }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(enabled = !busy, onClick = { showFacts = true }) {
                    Text("Saved facts (${reviewedFacts.size})")
                }
                TextButton(enabled = !busy && inputSnapshot != null, onClick = { showInput = true }) {
                    Text("Model input")
                }
            }
            if (factsWarning.isNotEmpty()) Text(factsWarning, style = MaterialTheme.typography.labelSmall)
            if (showFacts && !busy) ReviewedFactsDialog(
                facts = reviewedFacts.toList(),
                warning = factsWarning,
                onSave = { records ->
                    try {
                        val encoded = ReviewedFacts.encode(records)
                        check(factsPrefs.edit().putString("records", encoded).commit()) {
                            "Could not save reviewed facts. Try again."
                        }
                        reviewedFacts.clear()
                        reviewedFacts.addAll(records)
                        factsWarning = ""
                        continuation = null
                        finishNotice = ""
                        null
                    } catch (e: Exception) {
                        (e.message ?: "Could not save reviewed facts.").also { factsWarning = it }
                    }
                },
                onDismiss = { showFacts = false }
            )
            val inspectedInput = inputSnapshot
            if (showInput && !busy && inspectedInput != null) ModelInputDialog(
                text = inspectedInput.text,
                sent = inspectedInput.sent,
                facts = inspectedInput.facts,
                historyLines = inspectedInput.historyLines,
                onDismiss = { showInput = false }
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(enabled = !busy, onClick = { continuation = null; finishNotice = ""; sourceMode = !sourceMode }) {
                    Text(if (sourceMode) "Read my code: ON" else "Read my code: OFF")
                }
                if (sourceMode) TextButton(enabled = !busy, onClick = {
                    try { readSource(); sourcePreview = true }
                    catch (e: Exception) { status = "Source unavailable; no answer generated." }
                }) { Text("Choose section") }
            }
            if (sourceMode) Text(
                "${SourceReader.files[sourceIndex]} · section ${sourcePage + 1} · read-only · question ≤300 characters. Previous chat is excluded.",
                style = MaterialTheme.typography.labelSmall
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
                            TextButton(onClick = { continuation = null; finishNotice = ""; sourceIndex = (sourceIndex + 1) % SourceReader.files.size; sourcePage = 0 }) { Text("Next file") }
                            TextButton(enabled = sourcePage > 0, onClick = { continuation = null; finishNotice = ""; sourcePage-- }) { Text("Back") }
                            TextButton(enabled = sourcePage + 1 < pages.size, onClick = { continuation = null; finishNotice = ""; sourcePage++ }) { Text("Next") }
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
                    val reference = replyReference?.takeIf {
                        !line.fromHuman && it.responseId == line.id && it.facts.isNotEmpty()
                    }
                    Column(
                        modifier = Modifier.fillMaxWidth(),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        if (reference != null) Card(
                            modifier = Modifier.fillMaxWidth(0.88f),
                            colors = CardDefaults.cardColors(
                                containerColor = Color(0xFF233C36), contentColor = readableText
                            )
                        ) {
                            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text("Reviewed reference", style = MaterialTheme.typography.labelLarge)
                                reference.facts.forEach { fact ->
                                    Text(fact.fact)
                                    Text("Source: ${fact.source}", style = MaterialTheme.typography.labelSmall)
                                }
                                Text("Supplied for this reply. The model can still make mistakes.",
                                    style = MaterialTheme.typography.labelSmall)
                            }
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = if (line.fromHuman) Arrangement.End else Arrangement.Start
                        ) {
                            Card(
                                modifier = Modifier.fillMaxWidth(0.88f),
                                shape = RoundedCornerShape(14.dp),
                                colors = CardDefaults.cardColors(
                                    containerColor = if (line.fromHuman) Color(0xFF264D75) else Color(0xFF253044),
                                    contentColor = readableText
                                )
                            ) {
                                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    if (reference != null) Text("Model reply", style = MaterialTheme.typography.labelLarge)
                                    Text(line.content, color = readableText)
                                }
                            }
                        }
                    }
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.Bottom
            ) {
                OutlinedTextField(
                    value = draft,
                    enabled = ready && !busy,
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
                    enabled = ready && !busy && draft.isNotBlank(),
                    onClick = { sendMessage() }
                ) { Text("Send") }
            }
        }
    }
}
