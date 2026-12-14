package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test
import java.io.File

/**
 * SHAI R2-F4: source prompts must fit the phone model's 928 prompt tokens, in every script. The fixed system message
 * uses the count measured with the real Qwen2.5 tokenizer (pinned by hash); the rest uses the conservative estimate.
 * This test also writes the prompts to build/token-budget/ so android-app/tools/token_budget_check.py can count them
 * with the real tokenizer (that tool needs the model file, so it is not part of CI).
 */
class TokenBudgetTest {
    companion object {
        private val raw = File("../../shai_persona/SHAI_PERSONA.txt").readText(Charsets.UTF_8)
        val persona = ShaiPersona.render(raw)
        val localEngine = File("src/main/java/org/tuuwanasavi/synthshai/LocalEngine.kt").readText(Charsets.UTF_8)
        val questions: List<Pair<String, String>> = File("src/test/resources/token_budget_questions.tsv").readLines(Charsets.UTF_8)
            .filter { it.isNotBlank() && !it.startsWith("#") }.map { it.substringBefore('\t') to it.substringAfter('\t') }

        /** The app's own accounting of a built source prompt: pinned frame tokens + estimate for the user message. */
        fun budgetOf(prompt: String, persona: String): Int {
            val user = prompt.substringAfter("<|im_start|>user\n").substringBefore("<|im_end|>\n<|im_start|>assistant\n")
            assertEquals(prompt, SourceReader.frame(persona).replace("<|im_start|>user\n<|im_end|>", "<|im_start|>user\n$user<|im_end|>"))
            return SourceReader.budget(SourceReader.frame(persona), user)
        }
        fun excerptOf(prompt: String) = prompt.substringAfter("SOURCE EXCERPT:\n").substringBefore("\nEND EXCERPT")
    }

    @Test fun estimateWeightsPerCodePoint() {
        assertEquals(0, TokenBudget.estimate(""))
        assertEquals(6, TokenBudget.estimate("abcdefghij"))       // ASCII letters 0.6
        assertEquals(3, TokenBudget.estimate("          "))       // spaces 0.3
        assertEquals(10, TokenBudget.estimate("0123456789"))      // digits 1
        assertEquals(10, TokenBudget.estimate("{}();<>|\n\t"))  // symbols and newlines 1
        assertEquals(4, TokenBudget.estimate("ಕನ"))               // 3-byte UTF-8 (Kannada) 2
        assertEquals(4, TokenBudget.estimate("đạ"))               // 2-byte and 3-byte UTF-8 2
        assertEquals(4, TokenBudget.estimate("\uD83E\uDE99"))      // one 4-byte code point (a surrogate pair) 4
        assertEquals(2, TokenBudget.estimate("ไท"))               // Thai 1
        assertEquals(3, TokenBudget.estimate("代码"))              // CJK 1.5
    }

    @Test fun shippedFrameMatchesThePinnedRealTokenizerMeasurement() {
        val frame = SourceReader.frame(persona)
        assertEquals("The persona or source rules changed: re-measure with android-app/tools/token_budget_check.py and " +
            "update TokenBudget.FRAME_TOKENS and FRAME_SHA256.", TokenBudget.FRAME_SHA256, TokenBudget.sha256(frame))
        assertTrue(TokenBudget.FRAME_TOKENS in 50..400)
        assertTrue("sanity: English is never below 1 token per 6 characters", TokenBudget.FRAME_TOKENS >= frame.length / 6)
        assertTrue(SourceReader.budget("not the pinned text", "") > TokenBudget.BOUNDARY_MARGIN)  // other text is estimated
    }

    @Test fun kannadaQuestionWithTheRealLocalEngineSection1FitsAndKeepsAnExcerpt() {
        val q = questions.first { it.first == "kannada" }.second
        assertEquals(296, q.length)
        val prompt = SourceReader.prompt("LocalEngine.kt", 0, localEngine, q, persona)
        assertTrue(prompt.contains("Question: $q<|im_end|>"))
        val excerpt = excerptOf(prompt)
        assertTrue("excerpt kept: " + excerpt.length, excerpt.length >= 100)
        assertTrue(SourceReader.pages(localEngine)[0].startsWith(excerpt))
        assertTrue(prompt.contains("(Excerpt shortened to fit the phone model: first ${excerpt.length} of 700 characters.)"))
        assertTrue(budgetOf(prompt, persona) <= TokenBudget.PROMPT_LIMIT)
    }

    @Test fun shortEnglishQuestionKeepsTheWholePage() {
        val prompt = SourceReader.prompt("LocalEngine.kt", 0, localEngine, "What does this section do?", persona)
        assertEquals(SourceReader.pages(localEngine)[0].replace("<|", "< |"), excerptOf(prompt))
        assertFalse(prompt.contains("Excerpt shortened"))
    }

    @Test fun everyRealSourcePageAndEverySampleQuestionFitsAndDumpsForTheRealTokenizerCheck() {
        val root = File("src/main")
        val sources = mapOf(
            "LocalEngine.kt" to localEngine,
            "ChatHistoryCodec.kt" to File(root, "java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt").readText(Charsets.UTF_8),
            "MainActivity.kt" to File(root, "java/org/tuuwanasavi/synthshai/MainActivity.kt").readText(Charsets.UTF_8),
            "chat.cpp" to File(root, "cpp/chat.cpp").readText(Charsets.UTF_8),
        )
        val out = File("build/token-budget").apply { deleteRecursively(); mkdirs() }
        File(out, "frame.txt").writeText(SourceReader.frame(persona), Charsets.UTF_8)
        val tsv = StringBuilder("kind\tname\testimate\tfile\n")
        var n = 0
        fun dump(kind: String, name: String, estimate: Int, text: String) {
            val f = "%03d.txt".format(n++)
            File(out, f).writeText(text, Charsets.UTF_8)
            tsv.append(kind).append('\t').append(name).append('\t').append(estimate).append('\t').append(f).append('\n')
        }
        for ((file, src) in sources) SourceReader.pages(src).forEachIndexed { i, page ->
            val cleaned = page.replace("<|", "< |")
            dump("page", "$file#${i + 1}", TokenBudget.estimate(cleaned), cleaned)
        }
        for ((name, q) in questions) {
            dump("question", name, TokenBudget.estimate(q), q)
            for (file in listOf("LocalEngine.kt", "chat.cpp")) {
                val prompt = try { SourceReader.prompt(file, 0, sources.getValue(file), q, persona) } catch (e: SourceReader.QuestionTooLong) {
                    assertTrue("only adversarial samples may be refused: $name", name.startsWith("rand_") || name == "rare_cjk_ext")
                    continue
                }
                val budget = budgetOf(prompt, persona)
                assertTrue("$name $file budget=$budget", budget <= TokenBudget.PROMPT_LIMIT)
                assertTrue("$name $file keeps an excerpt", excerptOf(prompt).isNotEmpty())
                dump("prompt", "$name@$file", budget, prompt)
            }
        }
        File(out, "index.tsv").writeText(tsv.toString(), Charsets.UTF_8)
    }

    @Test fun questionThatCannotFitIsRefusedBeforeGeneration() {
        val heavy = "1".repeat(900)   // not the pinned text, so it is estimated: 900 tokens leaves no room
        assertThrows(SourceReader.QuestionTooLong::class.java) { SourceReader.prompt("LocalEngine.kt", 0, localEngine, "why?", heavy) }
    }

    @Test fun shorteningNeverSplitsASurrogatePair() {
        val emoji = "\uD83E\uDE99".repeat(350)  // 700 UTF-16 units of 4-byte code points
        var shortened = 0
        for (len in 200..300) {  // many budgets, so the cut lands on both sides of a pair
            val prompt = SourceReader.prompt("chat.cpp", 0, emoji, "q".repeat(len), persona)
            val excerpt = excerptOf(prompt)
            assertTrue(excerpt.isNotEmpty() && excerpt.length <= 700)
            if (excerpt.length < 700) shortened++
            assertEquals("len $len", 0, excerpt.length % 2)
            assertFalse(Character.isHighSurrogate(excerpt.last()))
        }
        assertTrue(shortened > 50)
    }
}
