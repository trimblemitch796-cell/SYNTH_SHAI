package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test
import java.io.File

/** EMU-06 helper tests (no emulator needed). Written and tested by Pluto (Grok Bot) for Mitch. */
class Lesson001TestHooksTest {
    private val main = File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
    private val script = File("../tools/emulator_local_chat_smoke.py")

    @Test fun releaseBuildsNeverDelayASave() {
        for (requested in listOf(null, -5L, 0L, 1L, 8_000L, Long.MAX_VALUE)) {
            assertEquals("release, requested=$requested", 0L, Lesson001TestHooks.saveDelayMs(false, requested))
        }
    }

    @Test fun debugBuildsDelayOnlyWhenAskedAndWithinTheLimit() {
        assertEquals(0L, Lesson001TestHooks.saveDelayMs(true, null))
        assertEquals(0L, Lesson001TestHooks.saveDelayMs(true, 0L))
        assertEquals(0L, Lesson001TestHooks.saveDelayMs(true, -1L))
        assertEquals(1L, Lesson001TestHooks.saveDelayMs(true, 1L))
        assertEquals(8_000L, Lesson001TestHooks.saveDelayMs(true, 8_000L))
        assertEquals(Lesson001TestHooks.MAX_SAVE_DELAY_MS, Lesson001TestHooks.saveDelayMs(true, Long.MAX_VALUE))
    }

    @Test fun delayIsDebugOnlyAndRunsBeforeEachUnchangedWrite() {
        assertTrue(main.contains("Lesson001TestHooks.saveDelayMs(BuildConfig.DEBUG, requestedDelay)"))
        val delayed = Regex("if \\(lessonSaveDelayMs > 0\\) delay\\(lessonSaveDelayMs\\)[^\\n]*\\n\\s*val ok = withContext\\(Dispatchers\\.IO\\) \\{ writeLesson\\(\"")
        assertEquals("both lesson writes", 2, delayed.findAll(main).count())
        assertEquals("only the two lesson writes are delayed", 2, Regex("delay\\(lessonSaveDelayMs\\)").findAll(main).count())
        assertTrue("the screen's default is no delay", main.contains("private fun ShaiOfflineScreen(lessonSaveDelayMs: Long = 0L)"))
        // Round 6 lock unchanged.
        val optionsBlock = main.substringAfter("Lesson001.options.forEachIndexed").substringBefore("Lesson001.feedbackFor(lesson)")
        assertTrue(optionsBlock.contains("enabled = lessonProgressPending == 0") && optionsBlock.contains("if (progressSave.pending > 0) return@TextButton"))
    }

    @Test fun emulatorScriptUsesTheSameExtraNameAndABoundedDelay() {
        val src = script.readText()
        val name = Regex("LESSON_DELAY_EXTRA = \"([^\"]+)\"").find(src)?.groupValues?.get(1)
        assertEquals(Lesson001TestHooks.EXTRA_SAVE_DELAY_MS, name)
        val ms = Regex("LESSON_SAVE_DELAY_MS = (\\d+)").find(src)?.groupValues?.get(1)?.toLong()
        assertNotNull(ms)
        assertTrue("script delay $ms within the app's limit", ms!! in 1..Lesson001TestHooks.MAX_SAVE_DELAY_MS)
    }

    @Test fun emulatorScriptTextsMatchTheLesson() {
        val src = script.readText()
        fun py(name: String) = Regex("^" + name + " = \"((?:[^\"\\\\]|\\\\.)*)\"", RegexOption.MULTILINE).find(src)?.groupValues?.get(1)?.replace("\\\"", "\"")
        assertEquals(Lesson001.TITLE, py("LESSON_TITLE"))
        assertEquals(Lesson001.QUESTION, py("LESSON_QUESTION"))
        assertEquals(Lesson001.STATUS_SAVING, py("LESSON_SAVING"))
        assertEquals(Lesson001.STATUS_QUIZ_DONE, py("LESSON_QUIZ_DONE"))
        assertEquals(Lesson001.STATUS_SAVED, py("LESSON_EXPLANATION_SAVED"))
        assertEquals(Lesson001.EXPLAIN_PROMPT, py("LESSON_EXPLAIN_PROMPT"))
        assertEquals(Lesson001.EXPLAIN_LABEL, py("LESSON_EXPLAIN_LABEL"))
        assertEquals(Lesson001.feedback[0], py("LESSON_WRONG_FEEDBACK"))
        assertEquals(Lesson001.feedback[Lesson001.CORRECT], py("LESSON_RIGHT_FEEDBACK"))
        Lesson001.options.forEachIndexed { i, o -> assertEquals(o, py("LESSON_OPTION_$i")) }
        assertEquals("1,0,0", Lesson001.encode(Lesson001.answer(Lesson001.State(), 0)))
        assertEquals("2,1,1", Lesson001.encode(Lesson001.answer(Lesson001.answer(Lesson001.State(), 0), Lesson001.CORRECT)))
    }
}
