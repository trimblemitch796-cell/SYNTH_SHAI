package org.tuuwanasavi.synthshai.lessons

import java.io.ByteArrayInputStream
import java.nio.file.Files
import java.nio.file.Path
import java.text.Normalizer

/** Dependency-free JVM contract tests. Pass an asset directory to also validate the delivered pack. */
object LessonLibraryTest {
    private var passed = 0
    private fun test(name: String, action: () -> Unit) {
        action()
        passed++
        println("PASS $name")
    }
    private fun rejects(action: () -> Unit) {
        var rejected = false
        try { action() } catch (_: IllegalArgumentException) { rejected = true }
        check(rejected) { "Expected invalid content to be rejected." }
    }
    private fun blocked(action: () -> Unit) {
        var rejected = false
        try { action() } catch (_: IllegalStateException) { rejected = true }
        check(rejected) { "Expected invalid session transition to be blocked." }
    }

    @JvmStatic
    fun main(args: Array<String>) {
        val lessonText = "lesson_id\ttitle_en\tgoal_en\n" + (1..10).joinToString("\n") {
            "L%02d\tLesson %d\tPractise phrases.".format(it, it)
        } + "\n"
        val originals = listOf("Xin chào", "Cảm ơn", "Tôi không hiểu", "Bạn có thể nói chậm hơn không?")
        val phraseText = "phrase_id\tlesson_id\tposition\tvi\ten\tpronunciation_en\tusage_en\torigin\n" +
            (1..100).joinToString("\n") { index ->
                "P%03d\tL%02d\t%d\t%s\tMeaning %d\tTone guidance.\tUsage note.\tTest fixture".format(
                    index, (index - 1) / 10 + 1, (index - 1) % 10 + 1,
                    originals.getOrNull(index - 1) ?: "Câu $index", index)
            } + "\n"
        val questionText = "quiz_id\tlesson_id\ttype\tprompt_en\tanswer_phrase_id\tanswer_text\taccepted_answers\texplanation_en\n" +
            (1..10).flatMap { lesson ->
                (1..5).map { number ->
                    val index = (lesson - 1) * 10 + number
                    val phrase = originals.getOrNull(index - 1) ?: "Câu $index"
                    "Q%03d\tL%02d\trecall_vi\tRecall phrase %d.\tP%03d\t%s\t\tCheck the written form.".format(
                        (lesson - 1) * 5 + number, lesson, index, index, phrase)
                }
            }.joinToString("\n") + "\n"
        fun load(l: String = lessonText, p: String = phraseText, q: String = questionText) =
            LessonLibrary.fromUtf8(l.toByteArray(Charsets.UTF_8), p.toByteArray(Charsets.UTF_8), q.toByteArray(Charsets.UTF_8))
        val pack = load()
        val greeting = pack.questions.first()
        test("100 phrases, ten ordered lessons, 50 questions") {
            check(pack.phrases.size == 100 && pack.lessons.size == 10 && pack.questions.size == 50)
            check(pack.phrasesFor("L01").map { it.position } == (1..10).toList())
        }
        test("all four PR85 phrases retained") { check(originals.all { vi -> pack.phrases.any { it.vietnamese == vi } }) }
        test("canonical NFC plus leading BOM and CRLF accepted") {
            val loaded = load("\uFEFF" + lessonText.replace("\n", "\r\n"), Normalizer.normalize(phraseText, Normalizer.Form.NFD))
            check(loaded.phrase("P001").vietnamese == "Xin chào")
        }
        test("malformed UTF-8 rejected instead of replacement characters") {
            rejects { LessonLibrary.fromUtf8(byteArrayOf(0xC3.toByte(), 0x28), phraseText.toByteArray(), questionText.toByteArray()) }
        }
        test("oversized bytes and streams rejected") {
            rejects { LessonLibrary.fromUtf8(ByteArray(LessonLibrary.MAX_ASSET_BYTES + 1), byteArrayOf(), byteArrayOf()) }
            rejects { LessonLibrary.readBounded(ByteArrayInputStream(ByteArray(LessonLibrary.MAX_ASSET_BYTES + 1))) }
        }
        test("wrong header rejected") { rejects { load(p = phraseText.replaceFirst("phrase_id", "id")) } }
        test("missing phrase rejected instead of truncation") { rejects { load(p = phraseText.lineSequence().filterNot { it.startsWith("P100\t") }.joinToString("\n")) } }
        test("duplicate phrase IDs rejected") { rejects { load(p = phraseText.replace("P100\t", "P099\t")) } }
        test("duplicate Vietnamese text rejected") { rejects { load(p = phraseText.replace("\tCâu 100\t", "\tXin chào!\t")) } }
        test("orphan lesson reference rejected") { rejects { load(p = phraseText.replaceFirst("\tL01\t", "\tL99\t")) } }
        test("duplicate lesson position rejected") { rejects { load(p = phraseText.replace("P002\tL01\t2\t", "P002\tL01\t1\t")) } }
        test("orphan answer reference rejected") { rejects { load(q = questionText.replaceFirst("\tP001\t", "\tP999\t")) } }
        test("answer reference from another lesson rejected") { rejects { load(q = questionText.replaceFirst("\tP001\t", "\tP011\t")) } }
        test("Vietnamese key mismatched to referenced phrase rejected") { rejects { load(q = questionText.replaceFirst("\tXin chào\t", "\tSai rồi\t")) } }
        test("unknown quiz type rejected") { rejects { load(q = questionText.replaceFirst("recall_vi", "execute")) } }
        test("embedded BOM and control bytes rejected") {
            rejects { load(p = phraseText.replaceFirst("Usage", "\uFEFFUsage")) }
            rejects { load(p = phraseText.replaceFirst("Usage", "\u0000Usage")) }
        }
        test("strict marks reject missing marks and beginner mode accepts words") {
            check(LessonQuiz.check(greeting, "xin chao").status == LessonCheckStatus.INCORRECT)
            check(LessonQuiz.check(greeting, "xin chao", WrittenAnswerMode.BEGINNER_WORDS).status == LessonCheckStatus.CORRECT)
        }
        test("strict mode distinguishes wrong tone and vowel marks") {
            check(LessonQuiz.check(greeting, "Xin cháo").status == LessonCheckStatus.INCORRECT)
            check(LessonQuiz.check(pack.questions[1], "Câm ơn").status == LessonCheckStatus.INCORRECT)
        }
        test("correction exercises require marks even in beginner mode") {
            val correction = greeting.copy(type = LessonQuestionType.CORRECTION_VI)
            check(LessonQuiz.check(correction, "xin chao", WrittenAnswerMode.BEGINNER_WORDS).status == LessonCheckStatus.INCORRECT)
            check(LessonQuiz.check(correction, "Xin chào", WrittenAnswerMode.BEGINNER_WORDS).status == LessonCheckStatus.CORRECT)
        }
        test("NFD, case, repeated whitespace and terminal punctuation accepted") {
            check(LessonQuiz.check(greeting, Normalizer.normalize(" XIN  CHÀO!!! ", Normalizer.Form.NFD)).status == LessonCheckStatus.CORRECT)
        }
        test("internal punctuation not silently discarded") {
            check(LessonQuiz.check(greeting, "Xin, chào").status == LessonCheckStatus.INCORRECT)
        }
        test("blank answer cannot match and excessive answers rejected") {
            check(LessonQuiz.check(greeting, "   ").status == LessonCheckStatus.INCORRECT)
            rejects { LessonQuiz.check(greeting, "a".repeat(2001)) }
        }
        test("English aliases accepted without pretending semantic grading") {
            val q = greeting.copy(type = LessonQuestionType.MEANING_EN, answerText = "Hello", acceptedAnswers = listOf("Hi"))
            check(LessonQuiz.check(q, "hi!").status == LessonCheckStatus.CORRECT)
            val other = LessonQuiz.check(q, "Greetings")
            check(other.status == LessonCheckStatus.INCORRECT && other.feedbackEn.contains("may still be"))
        }
        test("tone aliases tolerate diacritics but reject a different tone") {
            val q = greeting.copy(type = LessonQuestionType.TONE_NAME, answerText = "ngã", acceptedAnswers = listOf("broken rising"))
            check(LessonQuiz.check(q, "nga").status == LessonCheckStatus.CORRECT)
            check(LessonQuiz.check(q, "hỏi").status == LessonCheckStatus.INCORRECT)
        }
        test("wrong answer stays, repeated check counted once, explicit Next required") {
            val initial = LessonQuizSession.start(listOf(greeting, pack.questions[1]))
            blocked { initial.next() }
            val wrong = initial.submit("xin chao")
            check(wrong.index == 0 && wrong.matchedCount == 0 && !wrong.canAdvance)
            blocked { wrong.next() }
            val correct = wrong.submit("Xin chào")
            check(correct.index == 0 && correct.matchedCount == 1 && correct.canAdvance)
            check(correct.submit("Xin chào").matchedCount == 1)
            check(correct.next().index == 1)
        }
        test("skip reveals, counts once, then finishes explicitly") {
            val initial = LessonQuizSession.start(listOf(greeting))
            val skipped = initial.revealAndSkip()
            check(skipped.index == 0 && skipped.skippedCount == 1 && skipped.canAdvance)
            check(skipped.revealAndSkip().skippedCount == 1)
            check(skipped.next().finished)
        }
        test("search is accent tolerant without altering displayed phrase") {
            check(pack.search("xin chao").single().vietnamese == "Xin chào")
            check(pack.search(" ").isEmpty())
        }
        if (args.isNotEmpty()) {
            val dir = Path.of(args[0])
            val actual = LessonLibrary.fromUtf8(
                Files.readAllBytes(dir.resolve("lessons.tsv")),
                Files.readAllBytes(dir.resolve("phrases.tsv")),
                Files.readAllBytes(dir.resolve("quizzes.tsv")))
            test("DELIVERED UTF-8 assets parse with all 100 phrases and four original phrases") {
                check(actual.lessons.size == 10 && actual.phrases.size == 100)
                check(originals.all { vi -> actual.phrases.any { LessonText.written(it.vietnamese) == LessonText.written(vi) } })
            }
            test("DELIVERED all answer keys accepted in strict mode") {
                actual.questions.forEach { question ->
                    check(LessonQuiz.check(question, question.answerText).status == LessonCheckStatus.CORRECT) { question.id }
                    question.acceptedAnswers.forEach { alias ->
                        check(LessonQuiz.check(question, alias).status == LessonCheckStatus.CORRECT) { question.id }
                    }
                }
            }
            test("DELIVERED all 100 phrases retrievable and searchable") {
                actual.phrases.forEach { phrase ->
                    check(actual.phrase(phrase.id) == phrase)
                    check(actual.search(phrase.vietnamese).any { it.id == phrase.id })
                }
            }
            println("Delivered pack: ${actual.lessons.size} lessons / ${actual.phrases.size} phrases / ${actual.questions.size} questions")
        }
        println("PASS TOTAL: $passed")
    }
}
