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

    private val PINNED_FRAME_TOKENS = 208

    @Test fun estimateWeightsPerCodePoint() {
        assertEquals(0, TokenBudget.estimate(""))
        assertEquals(6, TokenBudget.estimate("abcdefghij"))       // ASCII letters 0.6
        assertEquals(3, TokenBudget.estimate("          "))       // spaces 0.3
        assertEquals(10, TokenBudget.estimate("0123456789"))      // digits 1
        assertEquals(10, TokenBudget.estimate("{}();<>|\n\t"))  // symbols and newlines 1
        assertEquals(4, TokenBudget.estimate("ಕನ"))               // 3-byte UTF-8 (Kannada) 2
        assertEquals(4, TokenBudget.estimate("đạ"))               // 2-byte and 3-byte UTF-8 2
        assertEquals(3, TokenBudget.estimate("\uD83E\uDE99"))      // one emoji code point (a surrogate pair) 3
        assertEquals(4, TokenBudget.estimate("\uD840\uDC00"))      // one other 4-byte code point (rare CJK, U+20000) 4
        assertEquals(2, TokenBudget.estimate("ไท"))               // Thai 1
        assertEquals(3, TokenBudget.estimate("代码"))              // CJK 1.5
    }

    // Round 4 (item 7): ten characters each, so a weight that is off by a tenth changes the result.
    @Test fun everyWeightIsExactOnTenCharacters() {
        assertEquals(10, TokenBudget.estimate("ไทยไทยไทยไ"))                    // Thai 1.0
        assertEquals(15, TokenBudget.estimate("代码代码代码代码代码"))              // CJK 1.5
        assertEquals(15, TokenBudget.estimate("かなカナかなカナかな"))              // kana 1.5
        assertEquals(15, TokenBudget.estimate("한국어한국어한국어한"))              // Hangul 1.5
        assertEquals(15, TokenBudget.estimate("ＡＢＣＤＥＦＧＨＩＪ"))              // full-width 1.5
        assertEquals(20, TokenBudget.estimate("ಕನ್ನಡಕನ್ನಡ"))                     // Indic 2.0
        assertEquals(20, TokenBudget.estimate("русскийязы"))                     // Cyrillic 2.0
        assertEquals(30, TokenBudget.estimate("\u3400\u3401\u3402\u3403\u3404\u4DB0\u4DB1\u4DB2\u4DB3\u4DBF"))  // CJK Ext-A 3.0
        assertEquals(30, TokenBudget.estimate("\uA000\uA001\uA002\uA003\uA004\uA480\uA481\uA482\uA483\uA4CF"))  // Yi 3.0
        assertEquals(30, TokenBudget.estimate("\uE000\uE001\uE002\uE003\uE004\uF8F0\uF8F1\uF8F2\uF8F3\uF8FF"))  // private use 3.0
        assertEquals(30, TokenBudget.estimate("\uD83E\uDE99".repeat(10)))      // emoji U+1FA99 3.0
        assertEquals(30, TokenBudget.estimate("\uD83C\uDC00".repeat(10)))      // U+1F000 (start of the emoji/pictograph range) 3.0
        assertEquals(30, TokenBudget.estimate("\uD83E\uDEFF".repeat(10)))      // U+1FAFF (end of the range) 3.0
        assertEquals(40, TokenBudget.estimate("\uD83F\uDC00".repeat(10)))      // U+1FC00, just after the range: 4-byte 4.0
        assertEquals(40, TokenBudget.estimate("\uD83B\uDFFF".repeat(10)))  // U+1EFFF, just before: 4.0
        assertEquals(40, TokenBudget.estimate("\uD840\uDC00".repeat(10)))      // rare CJK Ext-B 4.0
        assertEquals(20, TokenBudget.estimate("\u4DC0".repeat(10)))             // just after Ext-A (Yijing symbols): other 3-byte 2.0
        assertEquals(15, TokenBudget.estimate("\u4E00".repeat(10)))             // CJK Unified starts at 4E00
    }

    @Test fun estimateRoundsUpAndThePinsAreExact() {
        assertEquals(1, TokenBudget.estimate("a"))     // 0.6 rounds up to 1
        assertEquals(1, TokenBudget.estimate(" "))     // 0.3 rounds up to 1
        assertEquals(2, TokenBudget.estimate("ab"))    // 1.2 rounds up to 2
        assertEquals(4, TokenBudget.estimate("abcdef"))  // 3.6 rounds up to 4
        assertEquals(6, TokenBudget.estimate("abcdefghij"))  // exactly 6 stays 6
        assertEquals(928, TokenBudget.PROMPT_LIMIT)    // chat.cpp: std::vector<llama_token> tokens(928)
        assertEquals(8, TokenBudget.BOUNDARY_MARGIN)
        val chat = File("src/main/cpp/chat.cpp").readText(Charsets.UTF_8)
        assertTrue(chat.contains("std::vector<llama_token> tokens(${TokenBudget.PROMPT_LIMIT});"))
        // budget = frame + estimate + margin, for estimated (unpinned) frames.
        assertEquals(TokenBudget.estimate("frame") + TokenBudget.estimate("user") + TokenBudget.BOUNDARY_MARGIN, SourceReader.budget("frame", "user"))
    }

    // Round 4 (item 8): Hope's real-tokenizer over-budget samples are refused before the native engine.
    @Test fun uncommonThreeByteQuestionsAreRefusedBeforeNative() {
        for (name in listOf("rand_cjk_ext_a", "rand_pua", "rand_yi")) {
            val q = questions.first { it.first == name }.second
            assertEquals(name, 300, q.length)
            assertThrows(name, SourceReader.QuestionTooLong::class.java) { SourceReader.prompt("LocalEngine.kt", 0, localEngine, q, persona) }
        }
    }

    @Test fun shippedFrameMatchesThePinnedRealTokenizerMeasurement() {
        val frame = SourceReader.frame(persona)
        assertEquals("The persona or source rules changed: re-measure with android-app/tools/token_budget_check.py and " +
            "update TokenBudget.FRAME_TOKENS and FRAME_SHA256.", TokenBudget.FRAME_SHA256, TokenBudget.sha256(frame))
        assertTrue(TokenBudget.FRAME_TOKENS in 50..400)
        // CI pin (Jupiter T14, Pluto, Muskegon N6): the SHA above fixes the text, this fixes the real-tokenizer count measured for it by
        // android-app/tools/token_budget_check.py. Change both together.
        assertEquals(PINNED_FRAME_TOKENS, TokenBudget.FRAME_TOKENS)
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

    @Test fun frameTokensUsesPinOnlyOnExactMatchAndFallsBackToEstimate() {
        val frame = SourceReader.frame(persona)
        assertEquals(TokenBudget.FRAME_TOKENS, TokenBudget.frameTokens(frame))
        assertTrue(TokenBudget.estimate(frame) > TokenBudget.FRAME_TOKENS)

        val mutated = "$frame "
        assertNotEquals(TokenBudget.FRAME_SHA256, TokenBudget.sha256(mutated))
        assertEquals(TokenBudget.estimate(mutated), TokenBudget.frameTokens(mutated))
        assertEquals(0, TokenBudget.frameTokens(""))
    }

    @Test fun sha256MatchesStandardVectorsAndUtf8Multibyte() {
        assertEquals(
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            TokenBudget.sha256(""),
        )
        assertEquals(
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            TokenBudget.sha256("abc"),
        )
        val coinHash = TokenBudget.sha256("\uD83E\uDE99")
        assertEquals(64, coinHash.length)
        assertTrue(coinHash.all { it in '0'..'9' || it in 'a'..'f' })
        assertNotEquals(TokenBudget.sha256("coin"), coinHash)
        assertEquals(
            "243342021f7943f2981f132f94a896978706561ab3f4b112c7d9460ef261d02e",
            coinHash,
        )
    }

    @Test fun estimateRangeBoundariesMatchBucketEdges() {
        // ASCII letters (0.6) vs adjacent ASCII punctuation (1.0), space (0.3) vs whitespace/DEL/NBSP
        for (ch in listOf('A', 'Z', 'a', 'z')) {
            assertEquals("ASCII letter $ch", 6, TokenBudget.estimate(ch.toString().repeat(10)))
        }
        for (ch in listOf('@', '[', '`', '{', '\t', '\n', '\r', '\u007F')) {
            assertEquals("non-letter ASCII U+%04X".format(ch.code), 10, TokenBudget.estimate(ch.toString().repeat(10)))
        }
        assertEquals("ASCII space", 3, TokenBudget.estimate(" ".repeat(10)))
        assertEquals("U+0080 (2-byte)", 20, TokenBudget.estimate("\u0080".repeat(10)))
        assertEquals("NBSP U+00A0 (2-byte)", 20, TokenBudget.estimate("\u00A0".repeat(10)))

        // Thai U+0E00..U+0E7F (1.0) vs adjacent 3-byte neighbors (2.0)
        assertEquals(20, TokenBudget.estimate("\u0DFF".repeat(10)))
        assertEquals(10, TokenBudget.estimate("\u0E00".repeat(10)))
        assertEquals(10, TokenBudget.estimate("\u0E7F".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\u0E80".repeat(10)))

        // CJK/kana/Hangul/full-width (1.5) vs uncommon 3-byte blocks (3.0) vs other 3-byte (2.0)
        assertEquals(20, TokenBudget.estimate("\u2FFF".repeat(10)))
        assertEquals(15, TokenBudget.estimate("\u3000".repeat(10)))
        assertEquals(15, TokenBudget.estimate("\u30FF".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\u3100".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\u33FF".repeat(10)))
        assertEquals(30, TokenBudget.estimate("\u3400".repeat(10)))
        assertEquals(30, TokenBudget.estimate("\u4DBF".repeat(10)))
        assertEquals(15, TokenBudget.estimate("\u9FFF".repeat(10)))
        assertEquals(30, TokenBudget.estimate("\uA000".repeat(10)))
        assertEquals(30, TokenBudget.estimate("\uA4CF".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\uA4D0".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\uABFF".repeat(10)))
        assertEquals(15, TokenBudget.estimate("\uAC00".repeat(10)))
        assertEquals(15, TokenBudget.estimate("\uD7AF".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\uD7B0".repeat(10)))
        assertEquals(30, TokenBudget.estimate("\uE000".repeat(10)))
        assertEquals(30, TokenBudget.estimate("\uF8FF".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\uF900".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\uFEFF".repeat(10)))
        assertEquals(15, TokenBudget.estimate("\uFF00".repeat(10)))
        assertEquals(15, TokenBudget.estimate("\uFFEF".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\uFFF0".repeat(10)))
        assertEquals(20, TokenBudget.estimate("\uFFFF".repeat(10)))
    }

    @Test fun estimateCeilRoundingAndUnpairedSurrogates() {
        // Exact tenths ceiling transitions: 9 -> 1, 10 -> 1, 11/12 -> 2, 19 -> 2, 20 -> 2, 30 -> 3, 33 -> 4
        assertEquals(1, TokenBudget.estimate("   "))          // 9 tenths
        assertEquals(1, TokenBudget.estimate("a "))           // 9 tenths
        assertEquals(1, TokenBudget.estimate("1"))            // 10 tenths
        assertEquals(2, TokenBudget.estimate("    "))         // 12 tenths
        assertEquals(2, TokenBudget.estimate("a 1"))          // 19 tenths
        assertEquals(2, TokenBudget.estimate("11"))           // 20 tenths
        assertEquals(3, TokenBudget.estimate("aaaaa"))        // 30 tenths
        assertEquals(4, TokenBudget.estimate("aaaaa "))       // 33 tenths

        // Unpaired surrogates stay safe (no crash, counted as < 0x10000 -> 2.0) vs paired U+10000 (4.0)
        assertEquals(2, TokenBudget.estimate("\uD800"))
        assertEquals(2, TokenBudget.estimate("\uDC00"))
        assertEquals(4, TokenBudget.estimate("\uD800\uDC00"))
    }
}
