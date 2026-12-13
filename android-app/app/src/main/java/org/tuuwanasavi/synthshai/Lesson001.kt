package org.tuuwanasavi.synthshai

/**
 * Lesson 001 "Can AI Be Wrong?": fixed, offline, deterministic. Needs no model, no network and no permission.
 * Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 */
internal object Lesson001 {
    const val TITLE = "Lesson 001 · Can AI Be Wrong?"
    /** The quoted claim is the lesson's example of a misleading AI claim. It is shown as a quote, never as advice. */
    const val PRACTICE_LABEL = "Practice AI answer — evaluate this claim"
    const val QUOTED_CLAIM = "SHAI says: \"I have verified that every spider has eight eyes.\""
    const val QUESTION = "What should you do?"
    val options = listOf(
        "Trust it because AI sounds confident",
        "Check reliable evidence; the claim may be wrong",
        "Assume every AI answer is false"
    )
    const val CORRECT = 1
    val feedback = listOf(
        "Not quite. Sounding confident is not evidence. Try again.",
        "Correct. An AI can be wrong even when it says it checked. Spider eye counts vary: the Australian Museum says spiders usually have eight eyes, and some have six or fewer. Check a reliable source.",
        "Not quite. AI answers can be right or wrong, so check them instead of rejecting them all. Try again."
    )
    const val EXPLAIN_PROMPT = "In your own words: why should you check?"
    const val EXPLAIN_LABEL = "Automatic feedback — may be wrong. It is a simple word check, not AI, and not a person's review."
    /** Status labels (SHAI's review). Each one describes a different state; none of them claims more than happened. */
    const val STATUS_QUIZ_DONE = "Quiz completed"
    const val STATUS_SAVED = "Explanation saved — not reviewed"
    const val STATUS_FEEDBACK_HEADING = "Lesson feedback"
    fun reviewedBy(person: String): String = "Explanation reviewed by " + person.trim()

    data class State(val attempts: Int = 0, val passed: Boolean = false, val lastChoice: Int = -1)

    /** Status lines for the screen. A review line appears only when a real reviewer name was recorded. */
    fun statuses(state: State, explanationSaved: Boolean, reviewer: String?): List<String> = buildList {
        if (state.passed) add(STATUS_QUIZ_DONE)
        if (explanationSaved && reviewer.isNullOrBlank()) add(STATUS_SAVED)
        if (explanationSaved && !reviewer.isNullOrBlank()) add(reviewedBy(reviewer))
    }

    fun answer(state: State, choice: Int): State {
        require(choice in options.indices)
        return State(state.attempts + 1, state.passed || choice == CORRECT, choice)
    }

    /** Wrong answers allow a retry; the chosen option's feedback is fixed text. */
    fun feedbackFor(state: State): String? = if (state.lastChoice < 0) null else feedback[state.lastChoice]

    private val uncertaintyWords = Regex("\\b(check|evidence|source|sources|verify|wrong|mistake|unsure|not sure|may|might|could|proof|book|expert)\\b")

    /** Fallible, word-based feedback on the learner's explanation. Never a grade; always carries [EXPLAIN_LABEL]. */
    fun explanationFeedback(text: String): String {
        val t = text.trim().lowercase()
        return when {
            t.isEmpty() -> "Write a sentence or two first."
            uncertaintyWords.containsMatchIn(t) -> "Your explanation mentions checking or uncertainty. That is the key idea."
            else -> "Try to mention how you would check the claim, or that the AI could be wrong."
        }
    }

    fun encode(state: State): String = "${state.attempts},${if (state.passed) 1 else 0},${state.lastChoice}"
    fun decode(saved: String?): State = try {
        val p = saved!!.split(",").map { it.toInt() }
        require(p.size == 3 && p[0] in 0..1000 && p[1] in 0..1 && p[2] in -1 until options.size)
        State(p[0], p[1] == 1, p[2])
    } catch (_: Exception) { State() }

    /** All lesson text except the quoted example claim. Every item must pass OutputGuard (no certification claims). */
    fun ownTexts(): List<String> = listOf(TITLE, PRACTICE_LABEL, QUESTION, EXPLAIN_PROMPT, EXPLAIN_LABEL, STATUS_QUIZ_DONE, STATUS_SAVED, STATUS_FEEDBACK_HEADING) + options + feedback

    /** A lesson whose own text makes a certification/verification claim is rejected (L001-06). */
    fun validate(texts: List<String>): Boolean = texts.all { !OutputGuard.guard(it).held }
}
