package org.tuuwanasavi.synthshai

import java.text.Normalizer
import java.util.Locale

/**
 * Offline, deterministic port of Mitch's six-lesson Python recall loop.
 * This is a pure state machine: it does not invoke the model, access storage,
 * use the network, alter the chat prompt, or authorize real-world actions.
 * Not wired to an Android screen until human review (144 HOLD).
 */
internal object VietnameseRecallLoop {
    const val HOLD_144 = true
    const val LOOP_CODE = "130-111000-888000-∆-130"
    private const val MAX_ATTEMPTS = 3

    data class Lesson(val vietnamese: String, val english: String)

    val lessons: List<Lesson> = listOf(
        Lesson("Chúc bạn một ngày tốt lành", "Have a good day"),
        Lesson("Chúc bạn ngủ ngon", "Sleep well"),
        Lesson("Chúc các bạn ngủ ngon", "Sleep well, everyone"),
        Lesson("Con mèo biết nói không", "Can the cat talk?"),
        Lesson("Con mèo nói meo meo", "The cat says meow meow"),
        Lesson("Hẹn gặp lại", "See you again")
    )

    enum class Phase { LEARN, RECALL, RESULT, COMPLETE }

    data class State internal constructor(
        val lessonIndex: Int,
        val phase: Phase,
        val attempts: Int,
        val score: Int,
        val feedback: String? = null
    )

    fun start(): State = State(0, Phase.LEARN, 0, 0)

    /** Never reveal the Vietnamese answer during RECALL (except progressive hints). */
    fun prompt(state: State): String = when (state.phase) {
        Phase.LEARN -> {
            val lesson = lessons[state.lessonIndex]
            "130 — BEGIN\n111000 — LEARN\n${lesson.vietnamese} = ${lesson.english}\nPractise, then start recall."
        }
        Phase.RECALL -> {
            val lesson = lessons[state.lessonIndex]
            "888000 — RECALL\n${lesson.english}" +
                (state.feedback?.let { "\n$it" } ?: "")
        }
        Phase.RESULT -> "Δ — CORRECTION\n${state.feedback.orEmpty()}\nNext lesson when ready."
        Phase.COMPLETE -> "Score: ${state.score}/${lessons.size}\n144 HOLD — Offline only"
    }

    fun beginRecall(state: State): State {
        require(state.phase == Phase.LEARN) { "Recall can only begin from LEARN" }
        return state.copy(phase = Phase.RECALL, feedback = null)
    }

    fun submit(state: State, answer: String): State {
        require(state.phase == Phase.RECALL) { "Answer accepted only during RECALL" }
        val expected = lessons[state.lessonIndex].vietnamese
        val attempt = state.attempts + 1
        if (normalize(answer) == normalize(expected)) {
            return state.copy(phase = Phase.RESULT, attempts = attempt,
                score = state.score + 1, feedback = "Correct!")
        }
        if (attempt == MAX_ATTEMPTS) {
            return state.copy(phase = Phase.RESULT, attempts = attempt,
                feedback = "Answer: $expected")
        }
        // Python V1: first wrong guess -> first word; second -> first two words.
        val hint = expected.split(' ').take(attempt).joinToString(" ")
        return state.copy(attempts = attempt, feedback = "Hint: $hint")
    }

    fun nextLesson(state: State): State {
        require(state.phase == Phase.RESULT) { "Next lesson requires a completed recall" }
        val nextIndex = state.lessonIndex + 1
        return if (nextIndex == lessons.size) {
            State(nextIndex, Phase.COMPLETE, 0, state.score)
        } else {
            State(nextIndex, Phase.LEARN, 0, state.score)
        }
    }

    /** Match the Python lesson's NFC + case-insensitive + trailing punctuation comparison. */
    internal fun normalize(text: String): String =
        Normalizer.normalize(text.trim(), Normalizer.Form.NFC)
            .lowercase(Locale.ROOT)
            .trimEnd { it == '.' || it == '?' || it == '!' }
}
