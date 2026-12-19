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
        // L001-08 (rounds 4-5, SHAI): saves use commit() off the screen thread; "saved" only when commit() returned true
        // and the text is unchanged since; failure and pending have their own states (injected writer, no phone storage).
        val mainSrc = File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        val calls = Regex("writeLesson\\(\"").findAll(mainSrc).count()
        val onIo = Regex("withContext\\(Dispatchers\\.IO\\) \\{ writeLesson\\(\"").findAll(mainSrc).count()
        val applies = Regex("putString\\(\"lesson001[^\\n]*\\.apply\\(\\)").findAll(mainSrc).count()
        val commitInHelper = mainSrc.substringAfter("fun writeLesson(").substringBefore("\n").contains(".commit()")
        val failedTry = ExplanationSave.fromSaved(null).edited("check a book").saveWith { false }
        val okTry = failedTry.edited("check a book").saveWith { true }
        val editedAfter = okTry.edited("check a book, or ask an expert")
        val shown = Lesson001.statuses(retry, okTry.status == SaveStatus.SAVED, null, saveFailed = failedTry.status == SaveStatus.FAILED)
        val staleShown = Lesson001.statuses(retry, editedAfter.status == SaveStatus.SAVED, null)
        record("L001-08", "Lesson saves: commit() on a background thread; failed write shows a retry message; editing after a save clears 'saved'",
            "calls on IO thread only; fail=FAILED; ok=SAVED; edit=NONE",
            "calls=$calls, on IO=$onIo, apply()=$applies; fail=${failedTry.status}; ok=${okTry.status}; edited=${editedAfter.status}",
            commitInHelper && calls >= 2 && calls == onIo && applies == 0 &&
                failedTry.status == SaveStatus.FAILED && okTry.status == SaveStatus.SAVED && editedAfter.status == SaveStatus.NONE &&
                Lesson001.STATUS_SAVED in shown && Lesson001.STATUS_SAVED !in staleShown,
            "Rounds 4-5. A real failed write on a phone was not tested (injected writer only).")
        // L001-09 (round 6, SHAI): quiz-progress saves cannot finish out of order (injected writer schedule, no phone storage).
        val bug = lessonProgressScheduleOld()
        val fixed = lessonProgressScheduleFixed()
        val mainSrc6 = File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        val optionsBlock = mainSrc6.substringAfter("Lesson001.options.forEachIndexed").substringBefore("Lesson001.feedbackFor(lesson)")
        val uiOk = optionsBlock.contains("enabled = lessonProgressPending == 0") && optionsBlock.contains("if (progressSave.pending > 0) return@TextButton")
        record("L001-09", "Two quick answer taps while a save is pending: stored answer must equal the screen",
            "old unordered model ends with disk != screen; new model refuses the 2nd tap, disk == screen in 2000 random schedules; buttons disabled while pending",
            "old: disk=${bug.first} screen=${bug.second}; new: mismatches=${fixed}; ui=$uiOk",
            bug.first != bug.second && fixed == 0 && uiOk,
            "Round 6, found by SHAI. Injected writer schedule; a real phone write was not tested.")
        val dir = File("build/trust-pack"); dir.mkdirs()
        File(dir, "lesson_results.csv").writeText(rows.toString())
    }

    /** The OLD behaviour: every tap starts its own write; the writes finish in reverse order. Returns (disk, screen). */
    private fun lessonProgressScheduleOld(): Pair<String, String> {
        var screen = Lesson001.State()
        val inFlight = ArrayDeque<String>()
        screen = Lesson001.answer(screen, 0); inFlight.add(Lesson001.encode(screen))   // tap 1 (wrong answer)
        screen = Lesson001.answer(screen, Lesson001.CORRECT); inFlight.add(Lesson001.encode(screen)) // tap 2 (right answer)
        var disk = ""
        while (inFlight.isNotEmpty()) disk = inFlight.removeLast()   // the second write finishes first, the first one last
        return disk to Lesson001.encode(screen)
    }
    /** The NEW behaviour under many random tap/finish schedules. Returns how many times disk != screen once idle, or more than one write ran. */
    private fun lessonProgressScheduleFixed(): Int {
        val rnd = java.util.Random(6)
        var mismatches = 0
        repeat(2000) {
            var p = ProgressSave()
            var disk = Lesson001.encode(Lesson001.State())
            var inFlight: String? = null
            var writes = 0
            repeat(12) {
                if (rnd.nextBoolean()) {
                    val (next, toWrite) = p.tap(rnd.nextInt(Lesson001.options.size))
                    if (inFlight != null && toWrite != null) mismatches++      // two writes at once
                    if (toWrite != null) { inFlight = toWrite; writes++ }
                    p = next
                } else if (inFlight != null) { disk = inFlight!!; inFlight = null; p = p.finished(true) }
                if (p.pending == 0 && disk != Lesson001.encode(p.state)) mismatches++
            }
        }
        return mismatches
    }

    @Test fun progressSavesFinishInOrderAndAnswerButtonsWaitForThePendingSave() {
        val (disk, screen) = lessonProgressScheduleOld()
        assertNotEquals("the old model really loses the last answer", screen, disk)
        assertEquals(0, lessonProgressScheduleFixed())
        var p = ProgressSave()
        val (p1, w1) = p.tap(0); assertEquals("1,0,0", w1)
        val (p2, w2) = p1.tap(Lesson001.CORRECT); assertNull("second tap while pending does nothing", w2); assertEquals(p1, p2)
        val done = p1.finished(true); assertEquals(0, done.pending)
        val (p3, w3) = done.tap(Lesson001.CORRECT); assertEquals("2,1,1", w3); assertTrue(p3.state.passed)
        assertTrue("a failed write shows the retry message", p3.finished(false).failed)
    }

    // Rounds 4-5 (SHAI): commit() decides what is shown, the write is off the screen thread, edits clear "saved".
    @Test fun lessonSavesWithCommitOffTheUiThreadAndOnlyClaimsASaveThatSucceeded() {
        val main = java.io.File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        assertFalse("no apply() for lesson keys", Regex("putString\\(\"lesson001[^\\n]*\\.apply\\(\\)").containsMatchIn(main))
        assertTrue(main.substringAfter("fun writeLesson(").substringBefore("\n").contains(".commit()"))
        val calls = Regex("writeLesson\\(\"").findAll(main).count()
        assertTrue(calls >= 2)
        assertEquals("every writeLesson call runs inside withContext(Dispatchers.IO)", calls, Regex("withContext\\(Dispatchers\\.IO\\) \\{ writeLesson\\(\"").findAll(main).count())
        val done = Lesson001.answer(Lesson001.State(), Lesson001.CORRECT)
        assertEquals(listOf("Quiz completed", Lesson001.STATUS_SAVE_FAILED), Lesson001.statuses(done, false, null, saveFailed = true))
        assertEquals(listOf("Quiz completed", Lesson001.STATUS_SAVING), Lesson001.statuses(done, false, null, saving = true))
    }

    @Test fun explanationSaveStatusFollowsTheRealWriteAndTheTextOnScreen() {
        var writes = 0
        var s = ExplanationSave.fromSaved(null)
        assertEquals(SaveStatus.NONE, s.status)
        assertEquals("blank text is never written", SaveStatus.NONE, s.edited("   ").saveWith { writes++; true }.status)
        assertEquals(0, writes)
        // Injected write failure: never shown as saved.
        s = s.edited("I would check a book").saveWith { writes++; false }
        assertEquals(SaveStatus.FAILED, s.status)
        assertFalse(Lesson001.statuses(Lesson001.State(1, true, 1), s.status == SaveStatus.SAVED, null, saveFailed = s.status == SaveStatus.FAILED).contains(Lesson001.STATUS_SAVED))
        // Editing clears the failure; a later success shows saved.
        s = s.edited("I would check a book and ask an expert")
        assertEquals(SaveStatus.NONE, s.status)
        s = s.saveWith { writes++; true }
        assertEquals(SaveStatus.SAVED, s.status)
        // Editing AFTER a successful save clears "saved"; typing the saved text back restores it.
        val edited = s.edited(s.current + "!")
        assertEquals(SaveStatus.NONE, edited.status)
        assertEquals(SaveStatus.SAVED, edited.edited(s.current).status)
        // Pending: shown while the write runs; an edit during the write is not credited as saved.
        val (pendingState, text) = edited.begin()
        assertEquals(SaveStatus.PENDING, pendingState.status)
        assertNull("a second save while one is running does nothing", pendingState.begin().second)
        assertEquals(SaveStatus.NONE, pendingState.edited("changed while saving").finished(text!!, true).status)
        assertEquals(SaveStatus.SAVED, pendingState.finished(text, true).status)
        assertEquals("a failed write of OLD text does not flag the new text", SaveStatus.NONE, pendingState.edited("newer").finished(text, false).status)
        // Starting from disk: previously saved text counts as saved until it is edited.
        assertEquals(SaveStatus.SAVED, ExplanationSave.fromSaved("earlier text").status)
        assertEquals(SaveStatus.NONE, ExplanationSave.fromSaved("earlier text").edited("earlier text2").status)
    }

    @Test fun decodeEnforcesBoundsAndMalformedFallbacks() {
        assertEquals(Lesson001.State(0, false, -1), Lesson001.decode("0,0,-1"))
        // v2 (SHAI F2): lower bounds whose decoded state differs from the fallback State(), so a fallback cannot pass.
        assertEquals(Lesson001.State(0, false, 1), Lesson001.decode("0,0,1"))
        assertEquals(Lesson001.State(1, false, -1), Lesson001.decode("1,0,-1"))
        assertEquals(Lesson001.State(1000, true, 2), Lesson001.decode("1000,1,2"))
        for (bad in listOf(null, "", "1,1", "1,1,1,1", "x,0,0", "-1,0,0", "1001,0,0", "1,-1,0", "1,2,0", "1,0,-2", "1,0,3")) {
            assertEquals("bad=$bad", Lesson001.State(), Lesson001.decode(bad))
        }
    }

    @Test fun answerBoundsStickyPassAndNullInitialFeedback() {
        assertNull(Lesson001.feedbackFor(Lesson001.State()))
        assertThrows(IllegalArgumentException::class.java) { Lesson001.answer(Lesson001.State(), -1) }
        assertThrows(IllegalArgumentException::class.java) { Lesson001.answer(Lesson001.State(), Lesson001.options.size) }
        val passed = Lesson001.answer(Lesson001.State(), Lesson001.CORRECT)
        assertTrue(passed.passed)
        val afterWrong = Lesson001.answer(passed, 0)
        assertTrue("passed stays true after a later wrong retry", afterWrong.passed)
        assertEquals(2, afterWrong.attempts)
        assertEquals(0, afterWrong.lastChoice)
        assertEquals(Lesson001.feedback[0], Lesson001.feedbackFor(afterWrong))
    }

    @Test fun statusesTrimReviewerAndGateOnExplanationSaved() {
        val passed = Lesson001.State(1, true, Lesson001.CORRECT)
        assertEquals(
            listOf(Lesson001.STATUS_QUIZ_DONE, Lesson001.STATUS_SAVED),
            Lesson001.statuses(passed, explanationSaved = true, reviewer = "   ")
        )
        assertEquals(
            listOf(Lesson001.STATUS_QUIZ_DONE, "Explanation reviewed by Mitch"),
            Lesson001.statuses(passed, explanationSaved = true, reviewer = "  Mitch  ")
        )
        assertEquals(
            listOf(Lesson001.STATUS_QUIZ_DONE),
            Lesson001.statuses(passed, explanationSaved = false, reviewer = "Mitch")
        )
        assertEquals(
            listOf(Lesson001.STATUS_SAVING, Lesson001.STATUS_SAVE_FAILED),
            Lesson001.statuses(Lesson001.State(), explanationSaved = false, reviewer = null, saveFailed = true, saving = true)
        )
    }

    @Test fun explanationFeedbackCoversBlankAndDismissiveVariants() {
        for (blank in listOf("", "   ", "\n\t ")) {
            assertEquals("Write a sentence or two first.", Lesson001.explanationFeedback(blank))
        }
        for (s in listOf(
            "You should never check an AI answer.",
            "Don't verify it, it is always correct.",
            // v2 (SHAI F1): the curly apostrophe (U+2019) alone, not masked by "cannot be wrong".
            "SHAI can’t be wrong.",
            "SHAI cannot be wrong.",
            "It doesn't need any proof or sources."
        )) {
            assertTrue(s, Lesson001.explanationFeedback(s).contains("seems to say checking is not needed"))
        }
    }

    @Test fun explanationSaveFromSavedTruncationAndProgressSaveFailureRecovery() {
        assertEquals(SaveStatus.NONE, ExplanationSave.fromSaved(null).status)
        assertEquals(SaveStatus.NONE, ExplanationSave.fromSaved("   ").status)
        val longText = "a".repeat(550)
        val restored = ExplanationSave.fromSaved(longText)
        assertEquals(500, restored.current.length)
        assertEquals(SaveStatus.SAVED, restored.status)

        val (p1, enc1) = ProgressSave().tap(0)
        assertNotNull(enc1)
        assertEquals(1, p1.pending)
        assertNull("second tap while pending is refused", p1.tap(1).second)
        val failed = p1.finished(false)
        assertEquals(0, failed.pending)
        assertTrue(failed.failed)
        val (p2, enc2) = failed.tap(Lesson001.CORRECT)
        assertNotNull(enc2)
        assertFalse("new tap clears prior failure flag", p2.failed)
        assertTrue(p2.state.passed)
        assertEquals(2, p2.state.attempts)
    }
}
