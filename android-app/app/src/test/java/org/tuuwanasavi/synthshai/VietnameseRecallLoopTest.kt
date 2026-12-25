package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

class VietnameseRecallLoopTest {
    @Test fun exactSixLessonsAndOfflineHold() {
        assertTrue(VietnameseRecallLoop.HOLD_144)
        assertEquals("130-111000-888000-∆-130", VietnameseRecallLoop.LOOP_CODE)
        assertEquals(6, VietnameseRecallLoop.lessons.size)
        assertEquals("Chúc bạn một ngày tốt lành", VietnameseRecallLoop.lessons.first().vietnamese)
        assertEquals("Hẹn gặp lại", VietnameseRecallLoop.lessons.last().vietnamese)
    }

    @Test fun promptHidesAnswerUntilExhaustion() {
        val start = VietnameseRecallLoop.start()
        assertTrue(VietnameseRecallLoop.prompt(start).contains("Chúc bạn một ngày tốt lành"))
        val recalling = VietnameseRecallLoop.beginRecall(start)
        assertEquals(VietnameseRecallLoop.Phase.RECALL, recalling.phase)
        assertEquals("888000 — RECALL\nHave a good day", VietnameseRecallLoop.prompt(recalling))
        val once = VietnameseRecallLoop.submit(recalling, "wrong")
        assertTrue(VietnameseRecallLoop.prompt(once).contains("Hint: Chúc"))
        assertFalse(VietnameseRecallLoop.prompt(once).contains("Chúc bạn một"))
        val twice = VietnameseRecallLoop.submit(once, "wrong")
        assertTrue(VietnameseRecallLoop.prompt(twice).contains("Hint: Chúc bạn"))
        val final = VietnameseRecallLoop.submit(twice, "wrong")
        assertEquals(VietnameseRecallLoop.Phase.RESULT, final.phase)
        assertEquals(3, final.attempts)
        assertEquals(0, final.score)
        assertTrue(VietnameseRecallLoop.prompt(final).contains("Answer: Chúc bạn một ngày tốt lành"))
    }

    @Test fun acceptsNfcAndCaseAndTrailingPunctuationButPreservesAccents() {
        val recall = VietnameseRecallLoop.beginRecall(VietnameseRecallLoop.start())
        val composed = "  CHU\u0301C BẠN MỘT NGÀY TỐT LÀNH?!  "
        assertEquals(1, VietnameseRecallLoop.submit(recall, composed).score)
        val unaccented = VietnameseRecallLoop.submit(recall, "Chuc ban mot ngay tot lanh")
        assertEquals(0, unaccented.score)
        assertEquals("Hint: Chúc", unaccented.feedback)
    }

    @Test fun rightAnswerScoresOnceAndCannotBeRepeated() {
        val recall = VietnameseRecallLoop.beginRecall(VietnameseRecallLoop.start())
        val passed = VietnameseRecallLoop.submit(recall, "Chúc bạn một ngày tốt lành")
        assertEquals(1, passed.score)
        assertEquals("Correct!", passed.feedback)
        try { VietnameseRecallLoop.submit(passed, "Chúc bạn một ngày tốt lành"); fail("double answer") }
        catch (_: IllegalArgumentException) { }
        val next = VietnameseRecallLoop.nextLesson(passed)
        assertEquals(1, next.lessonIndex)
        assertEquals(0, next.attempts)
        assertEquals(VietnameseRecallLoop.Phase.LEARN, next.phase)
        assertEquals(1, next.score)
    }

    @Test fun sixSuccessesFinishWithSixPoints() {
        var state = VietnameseRecallLoop.start()
        for (lesson in VietnameseRecallLoop.lessons) {
            state = VietnameseRecallLoop.beginRecall(state)
            state = VietnameseRecallLoop.submit(state, lesson.vietnamese)
            state = VietnameseRecallLoop.nextLesson(state)
        }
        assertEquals(VietnameseRecallLoop.Phase.COMPLETE, state.phase)
        assertEquals(6, state.score)
        assertEquals("Score: 6/6\n144 HOLD — Offline only", VietnameseRecallLoop.prompt(state))
    }

    @Test fun cannotSkipLearningOrAdvanceWithoutRecall() {
        val state = VietnameseRecallLoop.start()
        try { VietnameseRecallLoop.submit(state, "anything"); fail("answered too early") }
        catch (_: IllegalArgumentException) { }
        try { VietnameseRecallLoop.nextLesson(state); fail("skipped lesson") }
        catch (_: IllegalArgumentException) { }
    }
}
