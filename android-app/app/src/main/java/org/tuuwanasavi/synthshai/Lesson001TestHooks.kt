package org.tuuwanasavi.synthshai

import java.io.File
import kotlinx.coroutines.delay

/**
 * EMU-06 test hook for the Lesson 001 screen: a test-controlled SAVE BARRIER. When a debug build is started with
 * [EXTRA_SAVE_BARRIER_MS], each Lesson 001 save is held open (the screen shows "Saving…" and the controls stay locked)
 * until the emulator test releases it, so slow UI dumps on CI can never see the save finish before the pending checks run.
 *
 * How the test releases a held save: it creates the empty file files/[RELEASE_FILE_NAME] in this app's private storage with
 * `adb shell run-as <package> ...` (run-as only works on debuggable builds). The app polls for that file, deletes it
 * (so one file releases exactly one save) and then runs the unchanged write. No broadcast receiver, permission, exported
 * component or manifest change is needed, and nothing outside the app's own files is read.
 *
 * Bounded: a held save auto-releases after the requested wait, capped at [MAX_SAVE_BARRIER_MS], and the activity closes
 * the barrier in onDestroy. The barrier only exists in a DEBUG build started with the extra; in release builds and on
 * normal launches without the debug extra there is no barrier and no wait (zero delay). The write itself (commit() on the
 * IO dispatcher) is unchanged.
 * Written and tested by Pluto (Grok Bot) for Mitch.
 */
internal object Lesson001TestHooks {
    /** Long intent extra (debug builds only): the longest a save may be held, e.g. `--el shai_test_lesson_save_barrier_ms 60000`. */
    const val EXTRA_SAVE_BARRIER_MS = "shai_test_lesson_save_barrier_ms"
    /** Auto-release cap so a missing release can never stall a save for long. Only reached when the test failed to release. */
    const val MAX_SAVE_BARRIER_MS = 60_000L
    /** Release token in the app's private files dir (Context.filesDir); the test creates it with run-as. */
    const val RELEASE_FILE_NAME = "shai_test_lesson_save_release"
    /** How often a held save looks for the release token. */
    const val POLL_MS = 100L

    /** The longest a save may be held: 0 (no barrier) unless a positive wait was requested; never above the cap. */
    fun barrierMaxMs(requested: Long?): Long =
        if (requested == null || requested <= 0L) 0L else minOf(requested, MAX_SAVE_BARRIER_MS)

    /**
     * The barrier for this launch, or null (no barrier, no wait). MainActivity calls this ONLY inside its
     * `if (BuildConfig.DEBUG)` branch, so release builds never read the extra. A stale token from an earlier run is removed.
     */
    fun saveBarrier(requested: Long?, filesDir: File): Lesson001SaveBarrier? {
        val maxMs = barrierMaxMs(requested)
        if (maxMs == 0L) return null
        return Lesson001SaveBarrier(File(filesDir, RELEASE_FILE_NAME), maxMs).also { it.clearStaleRelease() }
    }
}

/** One held Lesson 001 save ends in exactly one of these ways. */
internal enum class BarrierOutcome { RELEASED, TIMED_OUT, CLOSED }

/** EMU-06 debug-only save barrier (see [Lesson001TestHooks]). Thread-safe enough for its use: polled from the IO dispatcher. */
internal class Lesson001SaveBarrier(
    private val releaseFile: File,
    val maxWaitMs: Long,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    @Volatile private var closed = false

    fun clearStaleRelease() { releaseFile.delete() }

    /**
     * One look at the barrier for a save that started at [startedAt]: null while it must keep holding, otherwise how it ended.
     * A release token is consumed (deleted) so it releases exactly one save.
     */
    fun check(startedAt: Long): BarrierOutcome? = when {
        closed -> BarrierOutcome.CLOSED
        releaseFile.exists() -> { releaseFile.delete(); BarrierOutcome.RELEASED }
        clock() - startedAt >= maxWaitMs -> BarrierOutcome.TIMED_OUT
        else -> null
    }

    /** Holds the calling coroutine until the test releases the save, the cap is reached, or the barrier is closed. */
    suspend fun await(): BarrierOutcome {
        val startedAt = clock()
        while (true) {
            check(startedAt)?.let { return it }
            delay(Lesson001TestHooks.POLL_MS)
        }
    }

    /** Releases every held save at once and removes any token (activity destroyed). */
    fun close() {
        closed = true
        releaseFile.delete()
    }
}
