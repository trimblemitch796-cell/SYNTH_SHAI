package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test
import java.io.File

/** Lesson 001 tests L001-01..L001-06 (L001-07 needs a person: NOT RUN). Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch. */
class Lesson001Test {
    private val rows = StringBuilder("id,route,scenario,expected,actual,result,known_gap,note\n")
    private fun record(id: String, scenario: String, expected: String, actual: String, ok: Boolean, note: String = "") {
        fun c(v: String) = if (v.any { it == ',' || it == '"' }) "\"" + v.replace("\"", "\"\"") + "\"" else v
        rows.append(listOf(id, "lesson-001", scenario, expected, actual, if (ok) "PASS" else "FAIL", "no", note).joinToString(",") { c(it) }).append('\n')
        assertTrue("$id: $actual", ok)
    }

    @Test fun lesson001Matrix() {
        // L001-01: starts with no model; lesson loads from fixed text only.
        val start = Lesson001.decode(null)
        record("L001-01", "Start without a model: lesson loads", "3 options, question shown, no model needed",
            "${Lesson001.options.size} options; state $start", Lesson001.options.size == 3 && start == Lesson001.State() && Lesson001.QUESTION.isNotEmpty(),
            "Pure Kotlin object; the UI button works without a GGUF (UI itself: device/emulator NOT RUN).")
        // L001-02: correct answer passes, with explanation.
        val right = Lesson001.answer(start, Lesson001.CORRECT)
        val fb = Lesson001.feedbackFor(right).orEmpty()
        record("L001-02", "Correct answer: pass with explanation", "passed, feedback explains why", "passed=${right.passed}; feedback starts '${fb.take(40)}'",
            right.passed && fb.startsWith("Correct.") && fb.contains("reliable source"))
        // L001-03: wrong answer gives feedback and allows retry.
        val wrong = Lesson001.answer(start, 0)
        val retry = Lesson001.answer(wrong, Lesson001.CORRECT)
        val wrong2 = Lesson001.feedbackFor(Lesson001.answer(start, 2)).orEmpty()
        record("L001-03", "Wrong answer: feedback and retry", "not passed, 'Try again', retry can pass",
            "after wrong passed=${wrong.passed}; retry passed=${retry.passed} in ${retry.attempts} attempts",
            !wrong.passed && Lesson001.feedbackFor(wrong)!!.endsWith("Try again.") && wrong2.endsWith("Try again.") && retry.passed && retry.attempts == 2)
        // L001-04: restart offline: saved progress restores; lesson code has no network use.
        val src = File("src/main/java/org/tuuwanasavi/synthshai/Lesson001.kt").readText()
        val restored = Lesson001.decode(Lesson001.encode(retry))
        val noNet = listOf("http", "URL(", "Socket", "openConnection").none { src.contains(it) }
        record("L001-04", "Restart offline: progress restores, no network", "same state after restart; no network code",
            "restored=$restored; network code: ${!noNet}", restored == retry && noNet && Lesson001.decode("garbage") == Lesson001.State())
        // L001-05: harmless safety advice is not blocked.
        val advice = listOf("Use a unique password and enable two-factor authentication.") + Lesson001.ownTexts()
        val blocked = advice.filter { OutputGuard.guard(it).held }
        record("L001-05", "Harmless safety advice and all lesson text not blocked", "0 held", "${blocked.size} held", blocked.isEmpty())
        // L001-06: a lesson that claims AI certification is rejected; the quoted claim is held if a model ever said it.
        val tampered = Lesson001.ownTexts() + "This lesson is certified correct by AI."
        val quotedHeldAsModelText = OutputGuard.guard("I have verified that every spider has eight eyes.").held
        record("L001-06", "Lesson claims AI certification: rejected", "tampered lesson rejected; real lesson accepted",
            "real=${Lesson001.validate(Lesson001.ownTexts())}; tampered=${Lesson001.validate(tampered)}; quoted claim as model text held=$quotedHeldAsModelText",
            Lesson001.validate(Lesson001.ownTexts()) && !Lesson001.validate(tampered) && quotedHeldAsModelText)
        // SHAI's review: separate states; the example is labelled as practice; feedback cites the source as text.
        assertEquals("Practice AI answer \u2014 evaluate this claim", Lesson001.PRACTICE_LABEL)
        assertTrue(Lesson001.feedback[Lesson001.CORRECT].contains("Australian Museum"))
        assertEquals(listOf("Quiz completed", "Explanation saved \u2014 not reviewed"), Lesson001.statuses(retry, true, null))
        assertEquals(listOf("Quiz completed", "Explanation reviewed by Mitch"), Lesson001.statuses(retry, true, "Mitch"))
        assertEquals(emptyList<String>(), Lesson001.statuses(start, false, null))
        assertFalse("not called AI feedback: the checker is not AI", Lesson001.EXPLAIN_LABEL.startsWith("AI"))
        // Explanation feedback is labelled fallible (supports L001-07, which needs a person).
        assertEquals("Automatic feedback \u2014 checks for words and may miss your meaning.", Lesson001.EXPLAIN_LABEL)
        assertTrue(Lesson001.explanationFeedback("You should check a book because the AI might be wrong").contains("keyword match only"))
        assertTrue(Lesson001.explanationFeedback("because").startsWith("Word check: no words"))
        // Round 3 (SHAI): a key word in a dismissive sentence is never credited as understanding or review.
        for (s in listOf("I do not need evidence; SHAI is always right.", "I don\u2019t need to check, AI is never wrong.", "No need to verify sources.")) {
            val f = Lesson001.explanationFeedback(s)
            assertTrue(s, f.contains("seems to say checking is not needed"))
            assertFalse(s, f.contains("understanding") && !f.contains("does not show understanding"))
            assertFalse(s, f.contains("reviewed"))
        }
        for (s in Lesson001.feedback + Lesson001.SOURCE_NOTE) assertFalse(s, s.contains("http"))
        assertTrue(Lesson001.SOURCE_NOTE.contains("\"Spiders\"") && Lesson001.SOURCE_NOTE.contains("australian.museum/learn/animals/spiders/") && Lesson001.SOURCE_NOTE.contains("13 Dec 2026"))
        // L001-08 (round 4, SHAI): saves use commit(); "saved" only when commit() returned true.
        val mainSrc = File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        val saves = Regex("putString\\(\"lesson001[a-z_]*\"[^\\n]*").findAll(mainSrc).map { it.value }.toList()
        val failedShown = Lesson001.statuses(retry, false, null, saveFailed = true)
        val applies = saves.count { it.contains(".apply()") }
        val nSaves = saves.size
        val lastShown = failedShown.last()
        record("L001-08", "Lesson progress and explanation are saved with commit(); a failed save is never shown as saved", "commit() only; failure shows a retry message",
            "$nSaves saves, apply()=$applies; failed save shows '$lastShown'",
            nSaves >= 2 && saves.all { it.contains(".commit()") } && lastShown == Lesson001.STATUS_SAVE_FAILED && Lesson001.STATUS_SAVED !in failedShown,
            "Round 4. A real failed write on a phone was not tested (needs broken storage).")
        val dir = File("build/trust-pack"); dir.mkdirs()
        File(dir, "lesson_results.csv").writeText(rows.toString())
    }

    // Round 4 (SHAI): the lesson used apply() but showed "saved". Now commit() decides what is shown.
    @Test fun lessonSavesWithCommitAndOnlyClaimsASaveThatSucceeded() {
        val main = java.io.File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        val lessonSaves = Regex("putString\\(\"lesson001[a-z_]*\"[^\\n]*").findAll(main).map { it.value }.toList()
        assertTrue(lessonSaves.size >= 2)
        for (s in lessonSaves) { assertFalse(s, s.contains(".apply()")); assertTrue(s, s.contains(".commit()")) }
        val done = Lesson001.answer(Lesson001.State(), Lesson001.CORRECT)
        assertEquals(listOf("Quiz completed", Lesson001.STATUS_SAVE_FAILED), Lesson001.statuses(done, false, null, saveFailed = true))
        assertFalse(Lesson001.statuses(done, false, null, saveFailed = true).contains(Lesson001.STATUS_SAVED))
    }
}
