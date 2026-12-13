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
        "Correct. An AI can be wrong even when it says it checked. Spider eye counts vary: the Australian Museum says spiders usually have eight eyes, and some have fewer. Check a reliable source.",
        "Not quite. AI answers can be right or wrong, so check them instead of rejecting them all. Try again."
    )
    const val EXPLAIN_PROMPT = "In your own words: why should you check?"
    const val EXPLAIN_LABEL = "Automatic feedback — checks for words and may miss your meaning."
    /** Shown with the correct-answer feedback. Page fetched and read on 13 Dec 2026; written without a link scheme. */
    const val SOURCE_NOTE = "Source: Australian Museum, page \"Spiders\", australian.museum/learn/animals/spiders/ (checked 13 Dec 2026). It says: \"Spiders usually have eight eyes (some have less)\"."
    /** Status labels (SHAI's review). Each one describes a different state; none of them claims more than happened. */
    const val STATUS_QUIZ_DONE = "Quiz completed"
    const val STATUS_SAVED = "Explanation saved — not reviewed"
    /** Shown when SharedPreferences.commit() returned false: nothing is claimed as saved (round 4). */
    const val STATUS_SAVE_FAILED = "Could not save on this phone — try again"
    /** Shown while a save is running off the screen thread (round 5). */
    const val STATUS_SAVING = "Saving…"
    const val STATUS_FEEDBACK_HEADING = "Lesson feedback"
    fun reviewedBy(person: String): String = "Explanation reviewed by " + person.trim()

    data class State(val attempts: Int = 0, val passed: Boolean = false, val lastChoice: Int = -1)

    /** Status lines for the screen. A review line appears only when a real reviewer name was recorded. */
    fun statuses(state: State, explanationSaved: Boolean, reviewer: String?, saveFailed: Boolean = false, saving: Boolean = false): List<String> = buildList {
        if (state.passed) add(STATUS_QUIZ_DONE)
        if (saving) add(STATUS_SAVING)
        if (saveFailed) add(STATUS_SAVE_FAILED)
        if (explanationSaved && reviewer.isNullOrBlank()) add(STATUS_SAVED)
        if (explanationSaved && !reviewer.isNullOrBlank()) add(reviewedBy(reviewer))
    }

    fun answer(state: State, choice: Int): State {
        require(choice in options.indices)
        return State(state.attempts + 1, state.passed || choice == CORRECT, choice)
    }

    /** Wrong answers allow a retry; the chosen option's feedback is fixed text. */
    fun feedbackFor(state: State): String? = if (state.lastChoice < 0) null else feedback[state.lastChoice]

    /** Sentences that use a key word but say checking is not needed ("I do not need evidence"). */
    private val dismissive = Regex("\\b(do not|don't|dont|doesn't|never|no) (need|needs|have to|must)( to)? (any )?(evidence|proof|check|checking|sources?|verify)\\b|\\bno need to (check|verify)\\b|\\b(always right|never wrong|always correct|can't be wrong|cannot be wrong)\\b|\\b(don't|do not|never) (check|verify)\\b")
    private val uncertaintyWords = Regex("\\b(check|evidence|source|sources|verify|wrong|mistake|unsure|not sure|may|might|could|proof|book|expert)\\b")

    /**
     * Fallible, word-based feedback on the learner's explanation. Never a grade, never "understanding", never a review
     * state: it only reports which words it spotted, and always carries [EXPLAIN_LABEL].
     */
    fun explanationFeedback(text: String): String {
        val t = text.trim().lowercase().replace('\u2019', '\'')
        return when {
            t.isEmpty() -> "Write a sentence or two first."
            dismissive.containsMatchIn(t) -> "Word check: a key word was spotted, but your sentence seems to say checking is not needed. This lesson's point is the opposite: even a confident AI can be wrong, so check."
            uncertaintyWords.containsMatchIn(t) -> "Word check: your sentence uses words about checking or uncertainty. This is a keyword match only; it does not show understanding."
            else -> "Word check: no words about checking were found. Try to mention how you would check the claim, or that the AI could be wrong."
        }
    }

    fun encode(state: State): String = "${state.attempts},${if (state.passed) 1 else 0},${state.lastChoice}"
    fun decode(saved: String?): State = try {
        val p = saved!!.split(",").map { it.toInt() }
        require(p.size == 3 && p[0] in 0..1000 && p[1] in 0..1 && p[2] in -1 until options.size)
        State(p[0], p[1] == 1, p[2])
    } catch (_: Exception) { State() }

    /** All lesson text except the quoted example claim. Every item must pass OutputGuard (no certification claims). */
    fun ownTexts(): List<String> = listOf(TITLE, PRACTICE_LABEL, QUESTION, EXPLAIN_PROMPT, EXPLAIN_LABEL, SOURCE_NOTE, STATUS_QUIZ_DONE, STATUS_SAVED, STATUS_SAVE_FAILED, STATUS_SAVING, STATUS_FEEDBACK_HEADING) + options + feedback

    /** A lesson whose own text makes a certification/verification claim is rejected (L001-06). */
    fun validate(texts: List<String>): Boolean = texts.all { !OutputGuard.guard(it).held }
}

/** Round 5 (SHAI): what is true about the lesson explanation right now. */
internal enum class SaveStatus { NONE, PENDING, SAVED, FAILED }

/**
 * Tracks the explanation text and the last text that was really saved. "Saved" is shown only while the text on screen
 * equals the last successfully saved text; editing clears it. The disk write itself runs elsewhere (off the screen
 * thread): [begin] marks it pending, [finished] records success or failure. Pure Kotlin, so it is tested with an
 * injected writer and no phone storage.
 * Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 */
internal data class ExplanationSave(
    val current: String = "",
    val lastSaved: String? = null,
    val pending: String? = null,
    val failed: Boolean = false
) {
    val status: SaveStatus get() = when {
        pending != null -> SaveStatus.PENDING
        lastSaved != null && lastSaved == current -> SaveStatus.SAVED
        failed -> SaveStatus.FAILED
        else -> SaveStatus.NONE
    }
    fun edited(text: String): ExplanationSave = copy(current = text, failed = false)
    /** Starts a save of the current text; returns the text to write, or null when nothing should be written. */
    fun begin(): Pair<ExplanationSave, String?> =
        if (pending != null || current.isBlank()) this to null else copy(pending = current, failed = false) to current
    fun finished(written: String, ok: Boolean): ExplanationSave =
        if (ok) copy(pending = null, lastSaved = written, failed = false) else copy(pending = null, failed = written == current)
    /** begin + write + finished in one call, for tests and non-UI callers. */
    fun saveWith(writer: (String) -> Boolean): ExplanationSave {
        val (next, text) = begin()
        return if (text == null) next else next.finished(text, writer(text))
    }
    companion object {
        fun fromSaved(saved: String?): ExplanationSave {
            val text = saved.orEmpty().take(500)
            return ExplanationSave(current = text, lastSaved = text.takeIf { it.isNotBlank() })
        }
    }
}

/**
 * Round 6 (SHAI): quiz-progress saves must not finish out of order. One write is allowed at a time: [tap] is refused
 * while a save is pending, so the stored state always equals the state on the screen once the write finishes. Pure
 * Kotlin, tested with an injected writer schedule. The screen also disables the answer buttons while [pending] > 0.
 * Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 */
internal data class ProgressSave(val state: Lesson001.State = Lesson001.State(), val pending: Int = 0, val failed: Boolean = false) {
    /** Returns the new state and the text to write, or this and null when a save is already running. */
    fun tap(choice: Int): Pair<ProgressSave, String?> {
        if (pending > 0) return this to null
        val next = Lesson001.answer(state, choice)
        return copy(state = next, pending = 1, failed = false) to Lesson001.encode(next)
    }
    fun finished(ok: Boolean): ProgressSave = copy(pending = 0, failed = !ok)
}
