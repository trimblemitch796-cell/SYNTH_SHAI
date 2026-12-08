package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

class LearningLoopTest {
    @Test fun stringsAndIntegersAreDifferent() {
        assertEquals(listOf("HOLD", "25", "SHAIAI", "73"), LearningLoop.lessons.map { it.expected })
    }
    @Test fun exactOutputIsCheckedWithoutInventingCredit() {
        val l = LearningLoop.lessons.first()
        assertEquals("NOT ATTEMPTED", LearningLoop.verdict(" ", l))
        assertEquals("NO MATCH", LearningLoop.verdict("144 HOLD", l))
        assertEquals("NO MATCH", LearningLoop.verdict("hold", l))
        assertEquals("MATCH", LearningLoop.verdict("HOLD", l))
    }
    @Test fun promptIsBoundedAndDoesNotAddAnswerKey() {
        val l = LearningLoop.lessons.last()
        val prompt = l.prompt("x".repeat(5000))
        assertTrue(prompt.length <= 900)
        assertTrue(prompt.contains(l.code))
        assertFalse(prompt.contains(l.expected))
    }
}
