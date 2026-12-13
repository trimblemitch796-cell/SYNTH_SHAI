package org.tuuwanasavi.synthshai

import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files

/** EMU-06 save-barrier tests (no emulator needed). Written and tested by Pluto (Grok Bot) for Mitch. */
class Lesson001TestHooksTest {
    private val main = File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
    private val script = File("../tools/emulator_local_chat_smoke.py")

    private fun tempDir(): File = Files.createTempDirectory("emu06-barrier").toFile().also { it.deleteOnExit() }

    @Test fun noBarrierUnlessAPositiveWaitIsRequestedAndNeverAboveTheCap() {
        for (requested in listOf(null, -5L, 0L)) assertEquals("requested=$requested", 0L, Lesson001TestHooks.barrierMaxMs(requested))
        assertEquals(1L, Lesson001TestHooks.barrierMaxMs(1L))
        assertEquals(20_000L, Lesson001TestHooks.barrierMaxMs(20_000L))
        assertEquals(Lesson001TestHooks.MAX_SAVE_BARRIER_MS, Lesson001TestHooks.barrierMaxMs(Long.MAX_VALUE))
        val dir = tempDir()
        for (requested in listOf(null, -1L, 0L)) assertNull(Lesson001TestHooks.saveBarrier(requested, dir))
        assertEquals(Lesson001TestHooks.MAX_SAVE_BARRIER_MS, Lesson001TestHooks.saveBarrier(Long.MAX_VALUE, dir)!!.maxWaitMs)
    }

    @Test fun aNewBarrierRemovesAStaleReleaseToken() {
        val dir = tempDir()
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME).apply { writeText("") }
        val barrier = Lesson001TestHooks.saveBarrier(60_000L, dir)!!
        assertFalse("a token left by an earlier run must not release the first save", token.exists())
        assertNull("held: no token yet", barrier.check(System.currentTimeMillis()))
    }

    @Test fun holdsUntilTheTestReleasesAndOneTokenReleasesExactlyOneSave() {
        val dir = tempDir()
        var now = 1_000L
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME)
        val barrier = Lesson001SaveBarrier(token, 20_000L) { now }
        assertNull(barrier.check(1_000L))
        now += 19_999L
        assertNull("still held just before the cap", barrier.check(1_000L))
        token.writeText("")
        assertEquals(BarrierOutcome.RELEASED, barrier.check(1_000L))
        assertFalse("the token is consumed", token.exists())
        assertNull("the next save is held again", barrier.check(now))
    }

    @Test fun autoReleasesAtTheCapSoNothingHangs() {
        var now = 0L
        val barrier = Lesson001SaveBarrier(File(tempDir(), Lesson001TestHooks.RELEASE_FILE_NAME), 20_000L) { now }
        now = 20_000L
        assertEquals(BarrierOutcome.TIMED_OUT, barrier.check(0L))
    }

    @Test fun closeReleasesHeldSavesAndRemovesTheToken() {
        val token = File(tempDir(), Lesson001TestHooks.RELEASE_FILE_NAME)
        val barrier = Lesson001SaveBarrier(token, 60_000L) { 0L }
        token.writeText("")
        barrier.close()
        assertFalse(token.exists())
        assertEquals(BarrierOutcome.CLOSED, barrier.check(0L))
        assertEquals(BarrierOutcome.CLOSED, runBlocking { barrier.await() })
    }

    @Test fun awaitReturnsWhenTheTokenAppearsAndOtherwiseAtTheCap() {
        val dir = tempDir()
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME)
        val released = Lesson001SaveBarrier(token, 10_000L)
        val writer = Thread { Thread.sleep(150); token.writeText("") }.apply { start() }
        val started = System.currentTimeMillis()
        assertEquals(BarrierOutcome.RELEASED, runBlocking { released.await() })
        writer.join()
        assertTrue("released by the token, long before the cap", System.currentTimeMillis() - started < 5_000L)
        assertEquals(BarrierOutcome.TIMED_OUT, runBlocking { Lesson001SaveBarrier(token, 250L).await() })
    }

    @Test fun barrierIsDebugOnlyAndHoldsBeforeEachUnchangedWrite() {
        val debugBranch = main.substringAfter("if (BuildConfig.DEBUG) {").substringBefore("\n        }")
        assertTrue("extra read inside the DEBUG branch", debugBranch.contains("getLongExtra(Lesson001TestHooks.EXTRA_SAVE_BARRIER_MS"))
        assertTrue(debugBranch.contains("Lesson001TestHooks.saveBarrier(requested, filesDir)"))
        val code = main.lines().filterNot { it.trimStart().startsWith("*") || it.trimStart().startsWith("//") }.joinToString("\n")
        assertEquals("outside comments, the extra is named only inside the DEBUG branch", 2, Regex("EXTRA_SAVE_BARRIER_MS").findAll(code).count())
        assertEquals(2, Regex("EXTRA_SAVE_BARRIER_MS").findAll(debugBranch).count())
        val held = Regex("lessonSaveBarrier\\?\\.let \\{ withContext\\(Dispatchers\\.IO\\) \\{ it\\.await\\(\\) \\} \\}[^\\n]*\\n\\s*val ok = withContext\\(Dispatchers\\.IO\\) \\{ writeLesson\\(\"")
        assertEquals("both lesson writes", 2, held.findAll(main).count())
        assertEquals("only the two lesson writes are held", 2, Regex("\\.await\\(\\)").findAll(main).count())
        assertFalse("the old fixed delay window is gone", main.contains("lessonSaveDelayMs") || main.contains("EXTRA_SAVE_DELAY_MS"))
        assertFalse("no comment claims 'on phones'", main.contains("on phones"))
        assertTrue("the screen's default is no barrier", main.contains("private fun ShaiOfflineScreen(lessonSaveBarrier: Lesson001SaveBarrier? = null)"))
        assertTrue("released when the activity is destroyed", main.substringAfter("override fun onDestroy()").substringBefore("super.onDestroy()").contains("lessonSaveBarrier?.close()"))
        // Round 6 lock unchanged.
        val optionsBlock = main.substringAfter("Lesson001.options.forEachIndexed").substringBefore("Lesson001.feedbackFor(lesson)")
        assertTrue(optionsBlock.contains("enabled = lessonProgressPending == 0") && optionsBlock.contains("if (progressSave.pending > 0) return@TextButton"))
    }

    @Test fun emulatorScriptUsesTheSameExtraTokenAndABoundedWait() {
        val src = script.readText()
        assertEquals(Lesson001TestHooks.EXTRA_SAVE_BARRIER_MS, Regex("LESSON_BARRIER_EXTRA = \"([^\"]+)\"").find(src)?.groupValues?.get(1))
        assertEquals("files/" + Lesson001TestHooks.RELEASE_FILE_NAME, Regex("LESSON_RELEASE_FILE = \"([^\"]+)\"").find(src)?.groupValues?.get(1))
        val ms = Regex("LESSON_BARRIER_MAX_MS = ([\\d_]+)").find(src)?.groupValues?.get(1)?.replace("_", "")?.toLong()
        assertNotNull(ms)
        assertTrue("script wait $ms within the app's cap", ms!! in 1..Lesson001TestHooks.MAX_SAVE_BARRIER_MS)
        assertFalse("the old delay extra is gone from the script", src.contains("shai_test_lesson_save_delay_ms"))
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
