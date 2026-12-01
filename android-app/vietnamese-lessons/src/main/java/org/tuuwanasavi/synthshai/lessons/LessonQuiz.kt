package org.tuuwanasavi.synthshai.lessons

enum class WrittenAnswerMode { STRICT_MARKS, BEGINNER_WORDS }
enum class LessonCheckStatus { CORRECT, INCORRECT, REVEALED }

data class LessonAnswerCheck(
    val status: LessonCheckStatus,
    val feedbackEn: String,
    val expectedAnswer: String
)

/** Fixed answer-key checking. It does not assess speech, grammar, or general translation validity. */
object LessonQuiz {
    fun check(question: LessonQuizQuestion, input: String,
              mode: WrittenAnswerMode = WrittenAnswerMode.STRICT_MARKS): LessonAnswerCheck {
        require(input.length <= 2000) { "Answer is too long." }
        // A correction exercise explicitly tests written marks, even if the learner enabled
        // beginner word matching for ordinary recall questions earlier in this session.
        val effectiveMode = if (question.type == LessonQuestionType.CORRECTION_VI)
            WrittenAnswerMode.STRICT_MARKS else mode
        val answers = listOf(question.answerText) + question.acceptedAnswers
        val exact = LessonText.written(input)
        val matches = when {
            question.type == LessonQuestionType.TONE_NAME ->
                answers.any { LessonText.foldAccents(it) == LessonText.foldAccents(input) }
            question.type.expectsVietnamese && effectiveMode == WrittenAnswerMode.BEGINNER_WORDS ->
                answers.any { LessonText.foldAccents(it) == LessonText.foldAccents(input) }
            else -> answers.any { LessonText.written(it) == exact }
        }
        if (exact.isNotBlank() && matches) {
            val feedback = when {
                question.type == LessonQuestionType.TONE_NAME ->
                    "Tone name matches the answer key. Spoken tones were not assessed."
                question.type.expectsVietnamese && effectiveMode == WrittenAnswerMode.BEGINNER_WORDS ->
                    "Words match in beginner mode. Written accents and pronunciation were not assessed."
                question.type.expectsVietnamese ->
                    "Written words and marks match the answer key. Pronunciation was not assessed."
                else -> "Your wording matches a listed English answer. Other translations may also be valid."
            }
            return LessonAnswerCheck(LessonCheckStatus.CORRECT,
                "$feedback ${question.explanationEn}", question.answerText)
        }
        val feedback = when {
            exact.isBlank() -> "Type an answer or choose Reveal and skip."
            question.type.expectsVietnamese && effectiveMode == WrittenAnswerMode.STRICT_MARKS &&
                answers.any { LessonText.foldAccents(it) == LessonText.foldAccents(input) } ->
                "The written marks differ. Check every tone mark and vowel letter, then retry."
            question.type == LessonQuestionType.MEANING_EN ->
                "This wording is not in the fixed answer key; it may still be a valid translation. Retry using the lesson wording or reveal the answer."
            else -> "Not a match to this question's answer key. Check the hint and retry."
        }
        return LessonAnswerCheck(LessonCheckStatus.INCORRECT, feedback, question.answerText)
    }

    fun hint(question: LessonQuizQuestion): String = when (question.type) {
        LessonQuestionType.TONE_NAME -> "Choose one tone name: ngang, sắc, huyền, hỏi, ngã, or nặng."
        LessonQuestionType.MEANING_EN -> "The listed English answer starts with '${question.answerText.substringBefore(' ')}'."
        else -> "The standard Vietnamese answer starts with '${question.answerText.substringBefore(' ')}'."
    }
}

/**
 * An immutable local quiz state. A wrong answer stays on the question. Correct answers and revealed
 * answers wait for an explicit next() call. No progress value is an approval or authorization token.
 */
@ConsistentCopyVisibility
data class LessonQuizSession private constructor(
    val questions: List<LessonQuizQuestion>,
    val index: Int,
    val matchedCount: Int,
    val skippedCount: Int,
    val attemptsOnQuestion: Int,
    val lastCheck: LessonAnswerCheck?
) {
    val finished: Boolean get() = index == questions.size
    val current: LessonQuizQuestion? get() = questions.getOrNull(index)
    val canAdvance: Boolean get() = !finished && lastCheck?.status in
        setOf(LessonCheckStatus.CORRECT, LessonCheckStatus.REVEALED)

    fun submit(input: String, mode: WrittenAnswerMode = WrittenAnswerMode.STRICT_MARKS): LessonQuizSession {
        check(!finished) { "Quiz has finished." }
        if (canAdvance) return this // Never count repeated taps twice.
        val result = LessonQuiz.check(requireNotNull(current), input, mode)
        return copy(
            matchedCount = matchedCount + if (result.status == LessonCheckStatus.CORRECT) 1 else 0,
            attemptsOnQuestion = attemptsOnQuestion + 1,
            lastCheck = result
        )
    }

    fun revealAndSkip(): LessonQuizSession {
        check(!finished) { "Quiz has finished." }
        if (canAdvance) return this
        val question = requireNotNull(current)
        return copy(skippedCount = skippedCount + 1,
            lastCheck = LessonAnswerCheck(LessonCheckStatus.REVEALED,
                "Revealed and marked as skipped. ${question.explanationEn}", question.answerText))
    }

    fun next(): LessonQuizSession {
        check(canAdvance) { "Retry, answer correctly, or reveal and skip before moving on." }
        return copy(index = index + 1, attemptsOnQuestion = 0, lastCheck = null)
    }

    companion object {
        fun start(questions: List<LessonQuizQuestion>): LessonQuizSession {
            require(questions.isNotEmpty()) { "Choose a lesson with questions." }
            return LessonQuizSession(questions.toList(), 0, 0, 0, 0, null)
        }
    }
}
