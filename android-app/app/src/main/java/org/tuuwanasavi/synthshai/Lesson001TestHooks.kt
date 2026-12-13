package org.tuuwanasavi.synthshai

/**
 * EMU-06 test hook for the Lesson 001 screen: an optional delay before each Lesson 001 save, so the emulator test can see
 * the pending state ("Saving…" and the disabled answer buttons) that is otherwise over in a few milliseconds.
 * Only a DEBUG build honours it. A release build always gets 0, and a normal launch (no extra) gets 0 on every build.
 * The write itself (commit() on the IO dispatcher) is unchanged.
 * Written and tested by Pluto (Grok Bot) for Mitch.
 */
internal object Lesson001TestHooks {
    /** Long intent extra, e.g. `adb shell am start -n <activity> --el shai_test_lesson_save_delay_ms 8000`. */
    const val EXTRA_SAVE_DELAY_MS = "shai_test_lesson_save_delay_ms"
    /** Upper bound so a bad value can never stall a save for long. */
    const val MAX_SAVE_DELAY_MS = 10_000L

    /** The delay before each Lesson 001 write: 0 unless this is a debug build AND a positive delay was requested. */
    fun saveDelayMs(debuggable: Boolean, requested: Long?): Long =
        if (!debuggable || requested == null || requested <= 0L) 0L else minOf(requested, MAX_SAVE_DELAY_MS)
}
