package org.tuuwanasavi.synthshai.lessons

import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets
import java.text.Normalizer
import java.util.Locale

data class VietnameseLesson(val id: String, val titleEn: String, val goalEn: String)

data class VietnamesePhrase(
    val id: String,
    val lessonId: String,
    val position: Int,
    val vietnamese: String,
    val english: String,
    val pronunciationEn: String,
    val usageEn: String,
    val origin: String
)

enum class LessonQuestionType(val wireName: String, val expectsVietnamese: Boolean) {
    RECALL_VI("recall_vi", true),
    MEANING_EN("meaning_en", false),
    CORRECTION_VI("correction_vi", true),
    DIALOGUE_VI("dialogue_vi", true),
    TONE_NAME("tone_name", false);

    companion object {
        fun parse(value: String): LessonQuestionType = entries.firstOrNull { it.wireName == value }
            ?: throw IllegalArgumentException("Unknown lesson question type: $value")
    }
}

data class LessonQuizQuestion(
    val id: String,
    val lessonId: String,
    val type: LessonQuestionType,
    val promptEn: String,
    val answerPhraseId: String,
    val answerText: String,
    val acceptedAnswers: List<String>,
    val explanationEn: String
)

/** Read-only teaching content. This object has no connection to an approval or action service. */
class LessonLibrary private constructor(
    val lessons: List<VietnameseLesson>,
    val phrases: List<VietnamesePhrase>,
    val questions: List<LessonQuizQuestion>
) {
    private val phraseById = phrases.associateBy { it.id }

    fun phrasesFor(lessonId: String): List<VietnamesePhrase> =
        phrases.filter { it.lessonId == lessonId }.sortedBy { it.position }

    fun questionsFor(lessonId: String): List<LessonQuizQuestion> =
        questions.filter { it.lessonId == lessonId }

    fun phrase(id: String): VietnamesePhrase = phraseById[id]
        ?: throw IllegalArgumentException("Unknown phrase ID: $id")

    /** Accent-tolerant FIND only; matching quiz answers is a separate, explicit operation. */
    fun search(query: String): List<VietnamesePhrase> {
        require(query.length <= 256) { "Search is too long." }
        val needle = LessonText.foldAccents(query)
        if (needle.isBlank()) return emptyList()
        return phrases.filter {
            LessonText.foldAccents(it.vietnamese).contains(needle) ||
                LessonText.foldAccents(it.english).contains(needle)
        }
    }

    companion object {
        const val ASSET_DIRECTORY = "lessons/vi_beginner_v1"
        const val SAFETY_LABEL = "144 HOLD"
        const val MAX_ASSET_BYTES = 512_000
        private val idPattern = Regex("[A-Za-z0-9_-]{1,64}")
        private val lessonHeader = listOf("lesson_id", "title_en", "goal_en")
        private val phraseHeader = listOf(
            "phrase_id", "lesson_id", "position", "vi", "en", "pronunciation_en", "usage_en", "origin"
        )
        private val questionHeader = listOf(
            "quiz_id", "lesson_id", "type", "prompt_en", "answer_phrase_id", "answer_text",
            "accepted_answers", "explanation_en"
        )

        /** The caller owns and closes each stream. No writes, downloads, or silent fallback. */
        fun readBounded(stream: InputStream): ByteArray {
            val result = java.io.ByteArrayOutputStream()
            val chunk = ByteArray(4096)
            while (true) {
                val count = stream.read(chunk)
                if (count == -1) break
                if (count == 0) continue
                require(result.size() + count <= MAX_ASSET_BYTES) { "Lesson asset exceeds the size limit." }
                result.write(chunk, 0, count)
            }
            return result.toByteArray()
        }

        fun fromUtf8(lessonBytes: ByteArray, phraseBytes: ByteArray, questionBytes: ByteArray): LessonLibrary {
            val lessons = rows(lessonBytes, lessonHeader, "lessons.tsv").map { row ->
                VietnameseLesson(row[0], row[1], row[2])
            }
            val phrases = rows(phraseBytes, phraseHeader, "phrases.tsv").map { row ->
                val position = row[2].toIntOrNull()
                    ?: throw IllegalArgumentException("Invalid phrase position: ${row[0]}")
                VietnamesePhrase(row[0], row[1], position, row[3], row[4], row[5], row[6], row[7])
            }
            val questions = rows(questionBytes, questionHeader, "quizzes.tsv", setOf(6)).map { row ->
                val aliases = if (row[6].isBlank()) emptyList() else row[6].split(" | ")
                require(aliases.none { it.isBlank() || '|' in it }) { "Invalid answer alias: ${row[0]}" }
                LessonQuizQuestion(row[0], row[1], LessonQuestionType.parse(row[2]), row[3],
                    row[4], row[5], aliases, row[7])
            }
            validate(lessons, phrases, questions)
            return LessonLibrary(lessons.toList(), phrases.toList(), questions.toList())
        }

        private fun rows(bytes: ByteArray, header: List<String>, filename: String,
                         allowEmpty: Set<Int> = emptySet()): List<List<String>> {
            require(bytes.size in 1..MAX_ASSET_BYTES) { "$filename is empty or too large." }
            val decoded = try {
                StandardCharsets.UTF_8.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT)
                    .decode(ByteBuffer.wrap(bytes)).toString()
            } catch (error: java.nio.charset.CharacterCodingException) {
                throw IllegalArgumentException("$filename is not valid UTF-8.", error)
            }
            val text = Normalizer.normalize(decoded.removePrefix("\uFEFF"), Normalizer.Form.NFC)
                .replace("\r\n", "\n")
            require('\uFEFF' !in text && '\r' !in text) { "$filename contains an embedded BOM or invalid line ending." }
            require(text.none { (it.code < 32 && it != '\n' && it != '\t') || it.code == 127 }) {
                "$filename contains an unsupported control character."
            }
            val lines = text.removeSuffix("\n").split('\n')
            require(lines.size in 2..2001 && lines.none { it.isBlank() }) { "$filename has empty or excessive rows." }
            require(lines.first().split('\t') == header) { "$filename has an unsupported TSV header." }
            return lines.drop(1).mapIndexed { index, line ->
                require(line.length <= 8192) { "$filename row ${index + 2} is too long." }
                val fields = line.split('\t')
                require(fields.size == header.size) { "$filename row ${index + 2} has the wrong column count." }
                fields.forEachIndexed { column, value ->
                    require(value == value.trim()) { "$filename row ${index + 2} contains padded fields." }
                    require(column in allowEmpty || value.isNotBlank()) { "$filename row ${index + 2} has an empty required field." }
                }
                fields
            }
        }

        private fun validate(lessons: List<VietnameseLesson>, phrases: List<VietnamesePhrase>,
                             questions: List<LessonQuizQuestion>) {
            require(lessons.size == 10) { "This pack requires exactly ten lessons." }
            require(phrases.size == 100) { "This pack requires exactly 100 phrases." }
            require(questions.size in 50..1000) { "This pack requires 50–1000 quiz questions." }
            fun uniqueIds(values: List<String>, label: String) {
                require(values.all { idPattern.matches(it) }) { "Invalid $label ID." }
                require(values.distinct().size == values.size) { "Duplicate $label ID." }
            }
            uniqueIds(lessons.map { it.id }, "lesson")
            uniqueIds(phrases.map { it.id }, "phrase")
            uniqueIds(questions.map { it.id }, "question")
            val lessonIds = lessons.map { it.id }.toSet()
            val byId = phrases.associateBy { it.id }
            require(phrases.all { it.lessonId in lessonIds }) { "A phrase refers to a missing lesson." }
            require(phrases.map { LessonText.written(it.vietnamese) }.distinct().size == phrases.size) {
                "Duplicate primary Vietnamese phrase."
            }
            lessons.forEach { lesson ->
                val positions = phrases.filter { it.lessonId == lesson.id }.map { it.position }.sorted()
                require(positions == (1..10).toList()) { "Each lesson needs phrase positions 1–10: ${lesson.id}" }
                require(questions.count { it.lessonId == lesson.id } >= 5) { "Each lesson needs at least five quiz questions." }
            }
            questions.forEach { question ->
                require(question.lessonId in lessonIds) { "A question refers to a missing lesson." }
                val phrase = byId[question.answerPhraseId]
                    ?: throw IllegalArgumentException("Question refers to missing phrase: ${question.id}")
                require(phrase.lessonId == question.lessonId) { "Question and answer must belong to the same lesson." }
                if (question.type.expectsVietnamese) {
                    require(LessonText.written(question.answerText) == LessonText.written(phrase.vietnamese)) {
                        "Vietnamese answer does not match its referenced phrase: ${question.id}"
                    }
                }
                require('|' !in question.answerText) { "Answer text may not contain the alias delimiter." }
            }
        }
    }
}

/** Matching helpers only; canonical display text and the dataset are never rewritten. */
object LessonText {
    private val whitespace = Regex("[\\s\\p{Z}]+")
    private val marks = Regex("\\p{M}+")

    fun written(value: String): String = Normalizer.normalize(value, Normalizer.Form.NFC)
        .lowercase(Locale.ROOT).replace('\u2019', '\'').replace('\u2018', '\'')
        .replace(whitespace, " ").trim()
        .trimEnd { it == '.' || it == '?' || it == '!' || it == '…' || it == ' ' }

    fun foldAccents(value: String): String = Normalizer.normalize(written(value), Normalizer.Form.NFD)
        .replace(marks, "").replace('đ', 'd')
}
