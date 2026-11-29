package org.tuuwanasavi.synthshai

import java.io.File

/** Compile with the production ChatPrompt, ReviewedFacts and ChatHistoryCodec files. */
fun main(args: Array<String>) {
    require(args.size in 2..3) { "repository-root output-directory [actual-primary-reply-file]" }
    val repo = File(args[0])
    val output = File(args[1]).apply { mkdirs() }
    val facts = ReviewedFacts.seed(File(repo, "android-app/app/src/main/assets/reviewed_facts.tsv").readText())
    val wrongHistory = listOf(
        StoredChatLine(true, "cosmic rays"),
        StoredChatLine(false, "Cosmic rays are high-energy particles originating from the interaction of cosmic rays with the Earth's atmosphere, posing a significant threat to human health.")
    )
    val questions = linkedMapOf(
        "atmosphere" to "Do primary cosmic rays originate in Earth's atmosphere?",
        "primary" to "Primary cosmic rays arrive from space or from the atmosphere Reply with one word",
        "secondary" to "Particles created when primary cosmic rays hit the atmosphere are primary or secondary Reply with one word",
        "correction" to "You confused primary cosmic rays with secondary particles produced in the atmosphere. Correct your definition in one short sentence.",
        "fresh" to "cosmic rays",
        "negative" to "Is it false that primary cosmic rays originate in Earth's atmosphere?"
    )
    questions.forEach { (name, question) ->
        File(output, "S-$name.txt").writeText(ChatPrompt.build(question, if (name == "correction") wrongHistory else emptyList(), facts).text)
    }
    File(output, "sequence-primary.txt").writeText(ChatPrompt.build(questions.getValue("primary"), emptyList(), facts).text)
    if (args.size == 3) {
        val actualReply = File(args[2]).readText().trim()
        require(actualReply.isNotEmpty()) { "Actual primary reply is empty." }
        val history = listOf(StoredChatLine(true, questions.getValue("primary")), StoredChatLine(false, actualReply))
        File(output, "sequence-secondary.txt").writeText(ChatPrompt.build(questions.getValue("secondary"), history, facts).text)
    }
}
