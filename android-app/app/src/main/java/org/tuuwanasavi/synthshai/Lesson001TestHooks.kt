package org.tuuwanasavi.synthshai

import android.os.SystemClock
import java.io.File
import kotlinx.coroutines.delay

/**
 * EMU-06 test hook for the Lesson 001 screen: a test-controlled SAVE BARRIER. When a debug build is started with
 * [EXTRA_SAVE_BARRIER_MS], each Lesson 001 save is held open (the screen shows "Saving…" and the controls stay locked)
 * until the emulator test releases it. This normally keeps the save pending while slow CI UI dumps run, but it is not a
 * guarantee: the watchdog cap ([MAX_SAVE_BARRIER_MS]) still ends a held save if the test is slower than that. The smoke
 * then fails visibly, because its release token is left untaken.
 *
 * How the test releases a held save: it creates the empty regular file files/[RELEASE_FILE_NAME] in this app's private
 * storage with "adb shell run-as <package> ..." (run-as only works on debuggable builds). The app polls for that file and
 * releases a save ONLY after it has itself deleted the file (one successful delete = one released save; a waiter whose
 * delete fails keeps holding). A path that is not a regular file, or cannot be deleted, never releases a save.
 *
 * Observable count: every held save records its start in files/[STARTS_FILE_NAME] (the number of lesson saves the app
 * accepted since this launch), so the test can check that a rejected tap started no second save. If the count cannot be
 * written, the app tries not to leave the old number behind: it deletes the count file and writes
 * files/[STARTS_ERROR_FILE_NAME] (and [Lesson001SaveBarrier.publishFailed] is set). Limitation: a storage failure could
 * block the publication, the deletion and the marker creation together; the old number could then stay readable and the
 * smoke would have no marker to catch it. The smoke treats a marker, a missing count or an invalid count as a
 * FAIL, never as "no new starts".
 *
 * Bounded: a held save auto-releases after the requested wait, capped at [MAX_SAVE_BARRIER_MS], measured on a monotonic
 * clock (SystemClock.elapsedRealtime, which wall-clock changes do not move), and the activity closes the barrier in
 * onDestroy. The barrier only exists in a DEBUG build started with the extra; in release builds and on normal launches
 * without the debug extra there is no barrier and no wait (zero delay). The write itself (commit() on the IO dispatcher)
 * is unchanged.
 * Written and tested by Pluto (Grok Bot) for Mitch. Round 2 (SHAI's review of 97f7361: checked token consumption,
 * monotonic clock, start counter) and round 3 (SHAI's review of 189c303: a failed count write is visible) written and
 * tested by Lil Sibling (Grok Bot) for Mitch.
 */
internal object Lesson001TestHooks {
    /** Long intent extra (debug builds only): the longest a save may be held, e.g. "--el shai_test_lesson_save_barrier_ms 60000". */
    const val EXTRA_SAVE_BARRIER_MS = "shai_test_lesson_save_barrier_ms"
    /** Auto-release cap so a missing release can never stall a save for long. Only reached when the test failed to release. */
    const val MAX_SAVE_BARRIER_MS = 60_000L
    /** Release token in the app's private files dir (Context.filesDir); the test creates it with run-as. */
    const val RELEASE_FILE_NAME = "shai_test_lesson_save_release"
    /** Count of lesson saves started (accepted) since this launch, in the app's private files dir; the test reads it. */
    const val STARTS_FILE_NAME = "shai_test_lesson_save_starts"
    /** Debug-only marker written when the count could not be published; its presence means the count cannot be trusted. */
    const val STARTS_ERROR_FILE_NAME = STARTS_FILE_NAME + ".error"
    /** How often a held save looks for the release token. */
    const val POLL_MS = 100L

    /** The longest a save may be held: 0 (no barrier) unless a positive wait was requested; never above the cap. */
    fun barrierMaxMs(requested: Long?): Long =
        if (requested == null || requested <= 0L) 0L else minOf(requested, MAX_SAVE_BARRIER_MS)

    /**
     * The barrier for this launch, or null (no barrier, no wait). MainActivity calls this ONLY inside its
     * "if (BuildConfig.DEBUG)" branch, so release builds never read the extra. A stale token from an earlier run is removed
     * (if that fails, [Lesson001SaveBarrier.staleCleanupFailed] is set and the bad path still cannot release a save), and
     * the start count is reset to 0.
     */
    fun saveBarrier(
        requested: Long?,
        filesDir: File,
        clock: () -> Long = SystemClock::elapsedRealtime,
    ): Lesson001SaveBarrier? {
        val maxMs = barrierMaxMs(requested)
        if (maxMs == 0L) return null
        return Lesson001SaveBarrier(File(filesDir, RELEASE_FILE_NAME), maxMs, File(filesDir, STARTS_FILE_NAME), clock)
            .also { it.clearStaleRelease(); it.resetStarts() }
    }
}

/** One held Lesson 001 save ends in exactly one of these ways. */
internal enum class BarrierOutcome { RELEASED, TIMED_OUT, CLOSED }

/**
 * EMU-06 debug-only save barrier (see [Lesson001TestHooks]). Polled from the IO dispatcher; safe for concurrent waiters
 * because a release is decided by the result of one file delete, which only one caller can win.
 * [clock] must be monotonic (elapsed time, not wall-clock time); production uses SystemClock.elapsedRealtime.
 */
internal class Lesson001SaveBarrier(
    private val releaseFile: File,
    val maxWaitMs: Long,
    private val startsFile: File? = null,
    private val clock: () -> Long = SystemClock::elapsedRealtime,
) {
    @Volatile private var closed = false
    private var starts = 0

    /** True when a stale token path from an earlier run could not be removed (it then never releases a save). */
    @Volatile var staleCleanupFailed = false
        private set

    /** Removes a stale token. Returns false (and records it) when something is still at the path afterwards. */
    fun clearStaleRelease(): Boolean {
        releaseFile.delete()
        val ok = !releaseFile.exists()
        if (!ok) staleCleanupFailed = true
        return ok
    }

    /** True once a count write has failed since the last reset: the published count was removed and cannot be trusted. */
    @Volatile var publishFailed = false
        private set

    /** Lesson saves started (accepted) since this barrier was created. */
    @Synchronized fun startCount(): Int = starts

    @Synchronized fun resetStarts() {
        starts = 0
        publishFailed = false
        startsFile?.let { File(it.path + ".error").delete() }
        publishStarts()
    }

    /** Records that one more lesson save has started (called once at the top of each held save). */
    @Synchronized fun recordStart(): Int {
        starts += 1
        publishStarts()
        return starts
    }

    /**
     * Publishes the count. A failed write is never swallowed: the count file is removed (so an older readable number cannot
     * be trusted) and an error marker is written. If even that fails the count stays unpublished or wrong, but [publishFailed]
     * is still set for in-process checks; the smoke trusts the count only when the marker is absent.
     */
    private fun publishStarts() {
        val target = startsFile ?: return
        val published = runCatching {
            val tmp = File(target.path + ".tmp")
            tmp.writeText(starts.toString())
            if (!tmp.renameTo(target)) { target.writeText(starts.toString()); tmp.delete() }
        }.isSuccess
        if (published) return
        publishFailed = true
        runCatching { target.delete() }
        runCatching { File(target.path + ".error").writeText("start count could not be published; count=" + starts) }
    }

    /**
     * True only when THIS caller consumed the release token: it is a regular file and this caller's delete succeeded.
     * Of several callers that see the same token, only one delete can succeed. A directory, or a file that cannot be
     * deleted, is never consumed.
     */
    private fun consumeRelease(): Boolean = releaseFile.isFile && releaseFile.delete()

    /**
     * One look at the barrier for a save that started at [startedAt] (a [clock] reading): null while it must keep holding,
     * otherwise how it ended.
     */
    fun check(startedAt: Long): BarrierOutcome? = when {
        closed -> BarrierOutcome.CLOSED
        consumeRelease() -> BarrierOutcome.RELEASED
        clock() - startedAt >= maxWaitMs -> BarrierOutcome.TIMED_OUT
        else -> null
    }

    /** Holds the calling coroutine until the test releases the save, the cap is reached, or the barrier is closed. */
    suspend fun await(): BarrierOutcome {
        recordStart()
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
