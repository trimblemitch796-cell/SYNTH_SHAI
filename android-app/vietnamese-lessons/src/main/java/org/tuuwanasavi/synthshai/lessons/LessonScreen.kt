package org.tuuwanasavi.synthshai.lessons

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

/**
 * Insert this into the existing chat controls with enabled = !busy. The full-screen dialog leaves
 * ShaiOfflineScreen mounted, so its chat state and lifecycle are not replaced by lesson navigation.
 */
@Composable
fun VietnameseLessonEntry(enabled: Boolean) {
    var open by remember { mutableStateOf(false) }
    TextButton(enabled = enabled, onClick = { open = true }) {
        Text("Vietnamese lessons · 100 phrases")
    }
    if (open) {
        Dialog(
            onDismissRequest = { open = false },
            properties = DialogProperties(usePlatformDefaultWidth = false)
        ) {
            Surface(Modifier.fillMaxSize().safeDrawingPadding()) {
                val context = LocalContext.current
                val libraryResult = remember(context.assets) { runCatching { LessonAssets.load(context.assets) } }
                val library = libraryResult.getOrNull()
                if (library == null) {
                    Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Text("Vietnamese lessons unavailable", style = MaterialTheme.typography.headlineSmall)
                        Text("144 HOLD · No lesson was loaded.")
                        Text(libraryResult.exceptionOrNull()?.message ?: "The lesson assets could not be read.")
                        Button(onClick = { open = false }) { Text("Close") }
                    }
                } else {
                    VietnameseLessonScreen(library = library, onClose = { open = false })
                }
            }
        }
    }
}

/** Text-only, fixed-content practice. There are no inference, network, microphone, or TTS calls. */
@Composable
fun VietnameseLessonScreen(library: LessonLibrary, onClose: () -> Unit) {
    var selectedId by remember { mutableStateOf<String?>(null) }
    var phraseIndex by remember { mutableStateOf(0) }
    var session by remember { mutableStateOf<LessonQuizSession?>(null) }
    var answer by remember { mutableStateOf("") }
    var showHint by remember { mutableStateOf(false) }
    var beginner by remember { mutableStateOf(false) }
    var showToneGuide by remember { mutableStateOf(false) }
    val lesson = library.lessons.firstOrNull { it.id == selectedId }

    fun resetQuestionUi() {
        answer = ""
        showHint = false
    }

    Column(
        Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text("Vietnamese offline lessons", style = MaterialTheme.typography.headlineSmall)
        Text("144 HOLD · Learning progress does not authorize actions.")
        Text("Northern-oriented guidance · Text practice cannot assess spoken pronunciation.")
        TextButton(onClick = { showToneGuide = !showToneGuide }) {
            Text(if (showToneGuide) "Hide tone guide" else "Show tone guide")
        }
        if (showToneGuide) {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Northern Vietnamese: six written tones", style = MaterialTheme.typography.titleMedium)
                    Text("ma · ngang: level")
                    Text("má · sắc: rising")
                    Text("mà · huyền: low / falling")
                    Text("mả · hỏi: dipping")
                    Text("mã · ngã: broken rising")
                    Text("mạ · nặng: low and clipped")
                    Text("These are approximate reminders. Consonant endings also shape the sound. Text cannot assess your pronunciation.")
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton(onClick = onClose) { Text("Close lessons") }
            if (lesson != null) TextButton(onClick = {
                selectedId = null
                session = null
                resetQuestionUi()
            }) { Text("All lessons") }
        }

        if (lesson == null) {
            Text("Choose one lesson. Study one phrase at a time, then try its quiz.")
            library.lessons.forEach { item ->
                OutlinedButton(modifier = Modifier.fillMaxWidth(), onClick = {
                    selectedId = item.id
                    phraseIndex = 0
                    session = null
                    resetQuestionUi()
                }) { Text("${item.id} · ${item.titleEn}") }
            }
            Text("This session's position and quiz score reset when lessons close. No chat or reviewed facts are edited.")
        } else {
            Text(lesson.titleEn, style = MaterialTheme.typography.titleLarge)
            Text(lesson.goalEn)
            val activeSession = session
            if (activeSession == null) {
                val lessonPhrases = library.phrasesFor(lesson.id)
                val phrase = lessonPhrases[phraseIndex]
                Text("Phrase ${phraseIndex + 1} of ${lessonPhrases.size}")
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text(phrase.vietnamese, style = MaterialTheme.typography.headlineSmall)
                        Text(phrase.english, style = MaterialTheme.typography.titleMedium)
                        Text("Pronunciation guidance", style = MaterialTheme.typography.titleSmall)
                        Text(phrase.pronunciationEn)
                        Text(phrase.usageEn)
                    }
                }
                Text("Read the meaning, say the phrase slowly, then cover it and recall it. Check the written marks.")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(enabled = phraseIndex > 0, onClick = { phraseIndex-- }) { Text("Previous") }
                    Button(enabled = phraseIndex < lessonPhrases.lastIndex, onClick = { phraseIndex++ }) { Text("Next phrase") }
                }
                Button(onClick = {
                    session = LessonQuizSession.start(library.questionsFor(lesson.id))
                    resetQuestionUi()
                }) { Text("Start lesson quiz") }
            } else if (activeSession.finished) {
                Text("Quiz complete", style = MaterialTheme.typography.titleLarge)
                Text("${activeSession.matchedCount} answers matched; ${activeSession.skippedCount} skipped; ${activeSession.questions.size} questions.")
                Text("This score reflects written answer-key checks only. It is not a pronunciation grade or an authorization.")
                Button(onClick = {
                    session = LessonQuizSession.start(library.questionsFor(lesson.id))
                    resetQuestionUi()
                }) { Text("Restart quiz") }
                OutlinedButton(onClick = { session = null }) { Text("Return to phrases") }
            } else {
                val question = requireNotNull(activeSession.current)
                Text("Question ${activeSession.index + 1} of ${activeSession.questions.size}")
                Text(question.promptEn, style = MaterialTheme.typography.titleMedium)
                if (question.type == LessonQuestionType.CORRECTION_VI) {
                    Text("Written-correction exercise: strict marks are required, including every tone and vowel accent.")
                } else if (question.type.expectsVietnamese) {
                    Row {
                        Checkbox(checked = beginner, enabled = !activeSession.canAdvance,
                            onCheckedChange = { beginner = it })
                        Text("Beginner word matching (ignore written accents)", modifier = Modifier.padding(top = 12.dp))
                    }
                    Text(if (beginner) "Beginner mode does not check tone marks or vowel accents."
                        else "Strict mode: include every Vietnamese tone mark and vowel accent.")
                }
                if (question.type == LessonQuestionType.MEANING_EN) {
                    Text("The checker accepts the listed English wording and its aliases. Other translations may also be valid.")
                }
                OutlinedTextField(
                    value = answer,
                    onValueChange = { if (it.length <= 2000) answer = it },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = !activeSession.canAdvance,
                    label = { Text(if (question.type.expectsVietnamese) "Vietnamese answer" else "Answer") },
                    minLines = 2,
                    maxLines = 5
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(enabled = !activeSession.canAdvance, onClick = {
                        session = activeSession.submit(answer,
                            if (beginner) WrittenAnswerMode.BEGINNER_WORDS else WrittenAnswerMode.STRICT_MARKS)
                    }) { Text(if (activeSession.lastCheck == null) "Check answer" else "Retry") }
                    TextButton(onClick = { showHint = !showHint }) { Text("Hint") }
                }
                if (showHint) Text(LessonQuiz.hint(question))
                activeSession.lastCheck?.let { result ->
                    Text(result.feedbackEn)
                    Text("Standard answer: ${result.expectedAnswer}")
                }
                if (activeSession.canAdvance) {
                    Button(onClick = { session = activeSession.next(); resetQuestionUi() }) {
                        Text(if (activeSession.index == activeSession.questions.lastIndex) "Finish quiz" else "Next question")
                    }
                } else {
                    OutlinedButton(onClick = { session = activeSession.revealAndSkip() }) { Text("Reveal and skip") }
                }
                TextButton(onClick = { session = null; resetQuestionUi() }) { Text("Stop quiz") }
            }
        }
    }
}
