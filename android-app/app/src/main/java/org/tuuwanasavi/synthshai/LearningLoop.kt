package org.tuuwanasavi.synthshai

internal data class LearningLesson(val id: String, val title: String, val teaching: String,
    val code: String, val expected: String) {
    // Withhold the answer key from the model's prompt. The learner's teaching is optional.
    fun prompt(teachingNote: String): String =
        ("Python practice. " + teachingNote.take(250) +
            "\nPredict the exact output of this Python code, then explain briefly:\n" + code).take(900)
}

internal object LearningLoop {
    val lessons = listOf(
        LearningLesson("variables-1", "Variables", "A variable refers to a value. print displays that value.",
            "status = \"HOLD\"\nprint(status)", "HOLD"),
        LearningLesson("integers-1", "Integers", "Arithmetic on integers produces a number.",
            "score = 20\nscore = score + 10\nscore = score - 5\nprint(score)", "25"),
        LearningLesson("strings-1", "Strings", "The plus operator joins strings instead of adding numbers.",
            "a = \"SHAI\"\nb = \"AI\"\nprint(a + b)", "SHAIAI"),
        LearningLesson("transfer-1", "Transfer exercise", "Apply what you learned to unfamiliar values.",
            "a = \"7\"\nb = \"3\"\nprint(a + b)", "73")
    )
    // Exact predicted output only. This is not proof of understanding or model retraining.
    fun verdict(answer: String, lesson: LearningLesson): String = when {
        answer.isBlank() -> "NOT ATTEMPTED"
        answer.trim() == lesson.expected -> "MATCH"
        else -> "NO MATCH"
    }
}
