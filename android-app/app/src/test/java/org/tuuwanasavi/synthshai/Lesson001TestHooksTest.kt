package org.tuuwanasavi.synthshai

import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * EMU-06 save-barrier tests (no emulator needed). Written and tested by Pluto (Grok Bot) for Mitch.
 * Round 2 (SHAI's review of 97f7361; her BarrierProbe cases kept as regressions) and round 3 (SHAI's review of 189c303:
 * failed count publication) by Lil Sibling (Grok Bot) for Mitch.
 * JVM tests always inject a clock: android.os.SystemClock is not available off-device.
 */
class Lesson001TestHooksTest {
    private val main = File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
    private val script = File("../tools/emulator_local_chat_smoke.py")

    private fun tempDir(): File = Files.createTempDirectory("emu06-barrier").toFile().also { it.deleteOnExit() }
    private val hooksSrc = File("src/main/java/org/tuuwanasavi/synthshai/Lesson001TestHooks.kt").readText()
    private fun monotonicMs(): Long = System.nanoTime() / 1_000_000L

    @Test fun noBarrierUnlessAPositiveWaitIsRequestedAndNeverAboveTheCap() {
        for (requested in listOf(null, -5L, 0L)) assertEquals("requested=$requested", 0L, Lesson001TestHooks.barrierMaxMs(requested))
        assertEquals(1L, Lesson001TestHooks.barrierMaxMs(1L))
        assertEquals(20_000L, Lesson001TestHooks.barrierMaxMs(20_000L))
        assertEquals(Lesson001TestHooks.MAX_SAVE_BARRIER_MS, Lesson001TestHooks.barrierMaxMs(Long.MAX_VALUE))
        val dir = tempDir()
        for (requested in listOf(null, -1L, 0L)) assertNull(Lesson001TestHooks.saveBarrier(requested, dir))
        assertEquals(Lesson001TestHooks.MAX_SAVE_BARRIER_MS, Lesson001TestHooks.saveBarrier(Long.MAX_VALUE, dir) { 0L }!!.maxWaitMs)
    }

    @Test fun aNewBarrierRemovesAStaleReleaseToken() {
        val dir = tempDir()
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME).apply { writeText("") }
        val barrier = Lesson001TestHooks.saveBarrier(60_000L, dir) { 0L }!!
        assertFalse("a token left by an earlier run must not release the first save", token.exists())
        assertFalse(barrier.staleCleanupFailed)
        assertNull("held: no token yet", barrier.check(0L))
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
        val released = Lesson001SaveBarrier(token, 10_000L, null, ::monotonicMs)
        val writer = Thread { Thread.sleep(150); token.writeText("") }.apply { start() }
        val started = monotonicMs()
        assertEquals(BarrierOutcome.RELEASED, runBlocking { released.await() })
        writer.join()
        assertTrue("released by the token, long before the cap", monotonicMs() - started < 5_000L)
        assertEquals(BarrierOutcome.TIMED_OUT, runBlocking { Lesson001SaveBarrier(token, 250L, null, ::monotonicMs).await() })
    }

    // ---- Round 2 (SHAI B1): one token releases at most one waiter.
    @Test fun oneTokenReleasesAtMostOneWaiterEvenWhenBothSeeIt() {
        val root = tempDir()
        val token = File(root, Lesson001TestHooks.RELEASE_FILE_NAME).apply { writeText("") }
        val bothSawToken = CountDownLatch(2)
        val deletes = Collections.synchronizedList(mutableListOf<Boolean>())
        // SHAI's probe schedule: both waiters see the token before either deletes it.
        val coordinated = object : File(token.path) {
            override fun isFile(): Boolean {
                val present = super.isFile()
                if (present) {
                    bothSawToken.countDown()
                    check(bothSawToken.await(3, TimeUnit.SECONDS)) { "second checker never arrived" }
                }
                return present
            }
            override fun exists(): Boolean = isFile()
            override fun delete(): Boolean = super.delete().also { deletes.add(it) }
        }
        val barrier = Lesson001SaveBarrier(coordinated, 60_000L, null) { 0L }
        val pool = Executors.newFixedThreadPool(2)
        try {
            val a = pool.submit<BarrierOutcome?> { barrier.check(0L) }
            val b = pool.submit<BarrierOutcome?> { barrier.check(0L) }
            val outcomes = listOf(a.get(5, TimeUnit.SECONDS), b.get(5, TimeUnit.SECONDS))
            assertEquals("exactly one waiter released: $outcomes", 1, outcomes.count { it == BarrierOutcome.RELEASED })
            assertEquals("the other keeps holding: $outcomes", 1, outcomes.count { it == null })
            assertEquals(listOf(true), deletes.filter { it })
            assertFalse(token.exists())
        } finally {
            pool.shutdownNow()
        }
    }

    @Test fun manySequentialWaitersNeedOneTokenEach() {
        val token = File(tempDir(), Lesson001TestHooks.RELEASE_FILE_NAME)
        val barrier = Lesson001SaveBarrier(token, 60_000L, null) { 0L }
        repeat(3) {
            token.writeText("")
            assertEquals(BarrierOutcome.RELEASED, barrier.check(0L))
            assertNull("no token left for a second save", barrier.check(0L))
        }
    }

    // ---- Round 2 (SHAI B2): a token that cannot be consumed never releases a save.
    @Test fun anUndeletableTokenNeverReleasesASave() {
        val dir = tempDir()
        val blocked = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME).apply { mkdir() }
        File(blocked, "keep").writeText("synthetic fixture")
        var now = 0L
        val barrier = Lesson001TestHooks.saveBarrier(60_000L, dir) { now }!!
        assertTrue("stale cleanup failure is reported, not ignored", barrier.staleCleanupFailed)
        assertFalse(barrier.clearStaleRelease())
        assertTrue(blocked.exists())
        assertNull("a nonempty directory is not a release", barrier.check(0L))
        assertNull("still not a release on the next look", barrier.check(0L))
        now = 60_000L
        assertEquals("only the watchdog ends it", BarrierOutcome.TIMED_OUT, barrier.check(0L))
        // An empty directory is not a release either (only a regular file is a token).
        blocked.deleteRecursively(); blocked.mkdir()
        assertNull(Lesson001SaveBarrier(blocked, 60_000L, null) { 0L }.check(0L))
    }

    @Test fun aFileWhoseDeleteFailsIsNotARelease() {
        val token = object : File(tempDir(), Lesson001TestHooks.RELEASE_FILE_NAME) {
            override fun isFile(): Boolean = true
            override fun exists(): Boolean = true
            override fun delete(): Boolean = false
        }
        val barrier = Lesson001SaveBarrier(token, 60_000L, null) { 0L }
        assertFalse(barrier.clearStaleRelease())
        assertTrue(barrier.staleCleanupFailed)
        assertNull(barrier.check(0L))
        assertNull(barrier.check(0L))
    }

    // ---- Round 2 (SHAI B3): the watchdog uses a monotonic clock, so wall-clock jumps do not move it.
    @Test fun wallClockJumpsDoNotChangeTheWatchdog() {
        var wall = 1_000_000L
        var elapsed = 5_000L
        val token = File(tempDir(), Lesson001TestHooks.RELEASE_FILE_NAME)
        val barrier = Lesson001SaveBarrier(token, 60_000L, null) { elapsed }
        val started = elapsed
        wall += 3_600_000L          // forward jump of one hour
        elapsed += 1L
        assertNull("a forward wall-clock jump does not time out a fresh save (wall=$wall)", barrier.check(started))
        wall -= 7_200_000L          // backward jump of two hours
        elapsed = started + 65_000L
        assertEquals("a backward wall-clock jump does not keep it held past the cap (wall=$wall)",
            BarrierOutcome.TIMED_OUT, barrier.check(started))
    }

    @Test fun productionClockIsElapsedRealtimeNotWallClock() {
        val code = hooksSrc.lines().filterNot { it.trimStart().startsWith("*") || it.trimStart().startsWith("/**") }.joinToString("\n")
        assertFalse("no wall clock in the barrier", code.contains("currentTimeMillis"))
        assertEquals("barrier and factory default to elapsedRealtime", 2, Regex("clock: \\(\\) -> Long = SystemClock::elapsedRealtime").findAll(code).count())
        assertFalse("no claim that slow dumps can never race", hooksSrc.contains("can never see the save finish"))
    }

    // ---- Round 2 (SHAI UI point 3): an observable count of accepted saves.
    @Test fun everyHeldSaveIsCountedAndPublishedForTheTest() {
        val dir = tempDir()
        File(dir, Lesson001TestHooks.STARTS_FILE_NAME).writeText("7")
        val barrier = Lesson001TestHooks.saveBarrier(60_000L, dir) { 0L }!!
        val starts = File(dir, Lesson001TestHooks.STARTS_FILE_NAME)
        assertEquals("reset for this launch", "0", starts.readText())
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME)
        token.writeText("")
        assertEquals(BarrierOutcome.RELEASED, runBlocking { barrier.await() })
        assertEquals("1", starts.readText())
        barrier.close()
        assertEquals(BarrierOutcome.CLOSED, runBlocking { barrier.await() })
        assertEquals("a closed barrier still counts every save that started", "2", starts.readText())
        assertEquals(2, barrier.startCount())
        assertFalse("no temp file left", File(dir, Lesson001TestHooks.STARTS_FILE_NAME + ".tmp").exists())
    }

    // ---- Round 3 (SHAI, review of 189c303): a failed count write must not leave an older readable number trusted.
    @Test fun aFailedCountWriteRemovesTheOldNumberAndLeavesAMarker() {
        val dir = tempDir()
        val starts = File(dir, Lesson001TestHooks.STARTS_FILE_NAME)
        val marker = File(dir, Lesson001TestHooks.STARTS_ERROR_FILE_NAME)
        val barrier = Lesson001TestHooks.saveBarrier(60_000L, dir) { 0L }!!
        assertEquals("0", starts.readText())
        assertFalse(marker.exists())
        assertEquals(1, barrier.recordStart())
        assertEquals("1", starts.readText())
        assertFalse(barrier.publishFailed)
        // SHAI's case: a directory at the .tmp path makes the next write fail.
        File(dir, Lesson001TestHooks.STARTS_FILE_NAME + ".tmp").mkdir()
        assertEquals("memory still counts the second save", 2, barrier.recordStart())
        assertTrue(barrier.publishFailed)
        assertFalse("the stale 1 must not stay readable", starts.exists())
        assertTrue("a debug-only error marker is written", marker.isFile)
        assertEquals(2, barrier.startCount())
        // The marker stays until the next launch's reset; a later successful write does not hide the failure.
        File(dir, Lesson001TestHooks.STARTS_FILE_NAME + ".tmp").delete()
        barrier.recordStart()
        assertTrue(marker.exists())
        assertTrue(barrier.publishFailed)
    }

    @Test fun aNewLaunchResetsTheCountAndClearsTheErrorMarker() {
        val dir = tempDir()
        val marker = File(dir, Lesson001TestHooks.STARTS_ERROR_FILE_NAME).apply { writeText("old failure") }
        File(dir, Lesson001TestHooks.STARTS_FILE_NAME).writeText("9")
        val barrier = Lesson001TestHooks.saveBarrier(60_000L, dir) { 0L }!!
        assertFalse(marker.exists())
        assertFalse(barrier.publishFailed)
        assertEquals("0", File(dir, Lesson001TestHooks.STARTS_FILE_NAME).readText())
    }

    @Test fun aFailedResetIsAlsoVisible() {
        val dir = tempDir()
        File(dir, Lesson001TestHooks.STARTS_FILE_NAME + ".tmp").mkdir()
        val barrier = Lesson001TestHooks.saveBarrier(60_000L, dir) { 0L }!!
        assertTrue(barrier.publishFailed)
        assertFalse(File(dir, Lesson001TestHooks.STARTS_FILE_NAME).exists())
        assertTrue(File(dir, Lesson001TestHooks.STARTS_ERROR_FILE_NAME).isFile)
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
        assertEquals("files/" + Lesson001TestHooks.STARTS_FILE_NAME, Regex("LESSON_STARTS_FILE = \"([^\"]+)\"").find(src)?.groupValues?.get(1))
        assertEquals("files/" + Lesson001TestHooks.STARTS_ERROR_FILE_NAME, Regex("LESSON_STARTS_ERROR_FILE = \"([^\"]+)\"").find(src)?.groupValues?.get(1))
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

    // ---- Edge cases (Lil Sibling / Grok Bot, 2026-12-25) ----

    @Test fun checkPrecedenceClosedBeatsTokenAndTokenBeatsTimeoutAndExactBoundary() {
        val dir = tempDir()
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME)
        var now = 100L
        val barrier = Lesson001SaveBarrier(token, maxWaitMs = 500L, startsFile = null, clock = { now })

        // Exact off-by-one boundary: elapsed == maxWaitMs - 1 holds, elapsed == maxWaitMs times out.
        now = 599L
        assertNull("one ms before cap must still hold", barrier.check(100L))
        now = 600L
        assertEquals(BarrierOutcome.TIMED_OUT, barrier.check(100L))

        // Token present at/after the timeout boundary wins over TIMED_OUT and consumes the token.
        token.writeText("")
        now = 900L
        assertEquals(BarrierOutcome.RELEASED, barrier.check(100L))
        assertFalse("token consumed by RELEASED", token.exists())

        // Once closed, CLOSED wins over both a present token and elapsed >= maxWaitMs without consuming the token.
        barrier.close()
        token.writeText("")
        now = 999L
        assertEquals(BarrierOutcome.CLOSED, barrier.check(100L))
        assertTrue("closed check must not consume a newly created token", token.exists())
    }

    @Test fun inactiveSaveBarrierLeavesExistingFilesUntouchedAndBarrierMaxMsHandlesExtremes() {
        assertEquals(0L, Lesson001TestHooks.barrierMaxMs(null))
        assertEquals(0L, Lesson001TestHooks.barrierMaxMs(Long.MIN_VALUE))
        assertEquals(0L, Lesson001TestHooks.barrierMaxMs(-1L))
        assertEquals(0L, Lesson001TestHooks.barrierMaxMs(0L))
        assertEquals(1L, Lesson001TestHooks.barrierMaxMs(1L))
        assertEquals(Lesson001TestHooks.MAX_SAVE_BARRIER_MS, Lesson001TestHooks.barrierMaxMs(Lesson001TestHooks.MAX_SAVE_BARRIER_MS))
        assertEquals(Lesson001TestHooks.MAX_SAVE_BARRIER_MS, Lesson001TestHooks.barrierMaxMs(Lesson001TestHooks.MAX_SAVE_BARRIER_MS + 1L))
        assertEquals(Lesson001TestHooks.MAX_SAVE_BARRIER_MS, Lesson001TestHooks.barrierMaxMs(Long.MAX_VALUE))

        val dir = tempDir()
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME).apply { writeText("keep") }
        val starts = File(dir, Lesson001TestHooks.STARTS_FILE_NAME).apply { writeText("42") }
        for (req in listOf(null, 0L, -100L)) {
            assertNull("requested=$req", Lesson001TestHooks.saveBarrier(req, dir))
        }
        assertTrue("inactive barrier must not delete existing token", token.exists())
        assertEquals("inactive barrier must not overwrite starts file", "42", starts.readText())
    }

    @Test fun barrierWithoutStartsFileTracksCountsAcrossOutcomesAndReset() {
        val dir = tempDir()
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME)
        var now = 0L
        val barrier = Lesson001SaveBarrier(token, maxWaitMs = 50L, startsFile = null, clock = { now })

        assertEquals(0, barrier.startCount())
        assertFalse(barrier.publishFailed)
        assertEquals(1, barrier.recordStart())
        assertEquals(2, barrier.recordStart())
        assertEquals(2, barrier.startCount())
        assertFalse(barrier.publishFailed)

        barrier.resetStarts()
        assertEquals(0, barrier.startCount())
        assertFalse(barrier.publishFailed)

        // await() increments startCount even when ending via TIMED_OUT or CLOSED.
        now = 0L
        var step = 0
        val timeoutBarrier = Lesson001SaveBarrier(token, maxWaitMs = 10L, startsFile = null, clock = {
            if (step++ == 0) 0L else 10L
        })
        assertEquals(BarrierOutcome.TIMED_OUT, runBlocking { withTimeout(1_000) { timeoutBarrier.await() } })
        assertEquals(1, timeoutBarrier.startCount())

        timeoutBarrier.close()
        assertEquals(BarrierOutcome.CLOSED, runBlocking { withTimeout(1_000) { timeoutBarrier.await() } })
        assertEquals(2, timeoutBarrier.startCount())
        assertFalse(timeoutBarrier.publishFailed)
    }

    @Test fun clearStaleReleaseReportsCleanSuccessAndNonEmptyDirectoryFailure() {
        val dir = tempDir()
        val token = File(dir, Lesson001TestHooks.RELEASE_FILE_NAME)
        val barrier = Lesson001SaveBarrier(token, maxWaitMs = 100L, startsFile = null, clock = { 0L })

        // Nothing present -> returns true, staleCleanupFailed stays false.
        assertTrue(barrier.clearStaleRelease())
        assertFalse(barrier.staleCleanupFailed)

        // Regular file -> removed, returns true, staleCleanupFailed stays false.
        token.writeText("stale")
        assertTrue(barrier.clearStaleRelease())
        assertFalse(token.exists())
        assertFalse(barrier.staleCleanupFailed)

        // Non-empty directory at token path -> cannot delete, returns false, sets staleCleanupFailed, never releases.
        assertTrue(token.mkdir())
        File(token, "child").writeText("block")
        assertFalse(barrier.clearStaleRelease())
        assertTrue(barrier.staleCleanupFailed)
        assertTrue(token.isDirectory)
        assertNull("non-empty dir at release path must never release", barrier.check(0L))
    }
}
