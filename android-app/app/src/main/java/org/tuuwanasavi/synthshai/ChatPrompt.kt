package org.tuuwanasavi.synthshai

internal data class PreparedChatPrompt(
    val text: String,
    val facts: List<ReviewedFact>,
    val historyLines: Int
)

/** Local reference selection; model weights are never changed. */
internal object ChatPrompt {
    private fun clean(text: String) = text.replace("<|", "< |")

    fun build(question: String, history: List<StoredChatLine>, facts: List<ReviewedFact>): PreparedChatPrompt {
        val typed = question.trim()
        require(typed.isNotEmpty() && typed.length <= 1000) { "Use a message of 1,000 characters or fewer." }
        require(history.size % 2 == 0 && history.withIndex().all { (i, line) -> line.fromHuman == (i % 2 == 0) })
        val selected = ReviewedFacts.relevant(typed, facts)
        val reference = if (selected.isEmpty()) "" else selected.joinToString("\n", "Reviewed facts:\n", "\n\n") {
            "${clean(it.topic)}: ${clean(it.fact)}"
        }
        // Reserve space for the current question and facts first. Keep whole recent pairs.
        // This character allowance is conservative for short English chats, not a token
        // guarantee. The native 928-input-token check remains authoritative and visible.
        val allowance = (2200 - typed.length - reference.length).coerceIn(0, 1200)
        val recent = ArrayList<StoredChatLine>()
        var used = 0
        for (i in history.size - 2 downTo maxOf(0, history.size - 4) step 2) {
            val pair = history.subList(i, i + 2)
            val size = pair.sumOf { it.content.length }
            if (used + size > allowance) break
            recent.addAll(0, pair)
            used += size
        }
        val text = buildString {
            append("<|im_start|>system\n")
            if (selected.isNotEmpty()) {
                append("Answer the question using the supplied reference. If the reference does not answer it, say you do not know.")
            } else {
                append("You are SHAI, an offline text companion. Answer briefly and accurately. Say when you do not know.")
            }
            append("<|im_end|>\n")
            fun turn(role: String, content: String) {
                append("<|im_start|>").append(role).append('\n')
                append(clean(content)).append("<|im_end|>\n")
            }
            recent.forEach { turn(if (it.fromHuman) "user" else "assistant", it.content) }
            turn("user", if (reference.isEmpty()) typed else reference + "Question: " + typed)
            append("<|im_start|>assistant\n")
        }
        return PreparedChatPrompt(text, selected, recent.size)
    }
}
