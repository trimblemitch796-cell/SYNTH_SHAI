package org.tuuwanasavi.synthshai

import org.junit.Assert.*
import org.junit.Test

/** The speaker fails SAFE: every engine problem below must end in silence, one status line and a shut-down engine. */
class OfflineSpeakerTest {
    private val good = VoiceInfo("en-offline", "en", needsNetwork = false, installed = true)
    private val netOnly = VoiceInfo("en-net", "en", needsNetwork = true, installed = true)

    private class FakeEngine(val onInit: (Boolean) -> Unit) : SpeechEngine {
        var voices: () -> Collection<VoiceInfo> = { emptyList() }
        var setVoiceResult: (String) -> Boolean = { true }
        var current: () -> VoiceInfo? = { null }
        var speakResult: (String) -> Boolean = { true }
        var stopThrows = false
        val spoken = mutableListOf<String>()
        val setVoiceCalls = mutableListOf<String>()
        var stops = 0
        var shutdowns = 0
        var rate: Float? = null
        override fun voices() = voices.invoke()
        override fun setVoice(name: String): Boolean { setVoiceCalls.add(name); return setVoiceResult(name) }
        override fun currentVoice() = current.invoke()
        override fun setRate(rate: Float) { this.rate = rate }
        override fun speak(chunk: String, id: String): Boolean { spoken.add(chunk); return speakResult(chunk) }
        override fun stop() { stops++; if (stopThrows) throw IllegalStateException("stop") }
        override fun shutdown() { shutdowns++ }
    }

    private class Rig(configure: FakeEngine.() -> Unit = {}, private val initInsideCreate: Boolean? = null, private val createThrows: Boolean = false) {
        val statuses = mutableListOf<String>()
        var engine: FakeEngine? = null
        private val setup = configure
        val speaker = OfflineSpeaker("en", { statuses.add(it) }) { onInit ->
            if (createThrows) throw IllegalStateException("no engine")
            FakeEngine(onInit).also { it.setup(); engine = it; if (initInsideCreate != null) onInit(initInsideCreate) }
        }
        fun init(ok: Boolean = true) = engine!!.onInit(ok)
    }

    private fun offlineEngine(): FakeEngine.() -> Unit = {
        voices = { listOf(netOnly, good) }
        current = { good }
    }

    @Test fun offlineVoiceIsUsedAndQueuedChunksAreSpokenAfterInit() {
        val r = Rig(offlineEngine())
        r.speaker.speak("one"); r.speaker.speak("two")
        assertTrue(r.engine!!.spoken.isEmpty())
        r.init()
        assertEquals(listOf("one", "two"), r.engine!!.spoken)
        assertEquals(listOf("en-offline"), r.engine!!.setVoiceCalls)
        assertEquals(0.95f, r.engine!!.rate!!, 0f)
        r.speaker.speak("three")
        assertEquals(listOf("one", "two", "three"), r.engine!!.spoken)
        assertTrue(r.statuses.isEmpty())
    }

    private fun assertSilent(r: Rig, status: String) {
        assertTrue("spoken: " + r.engine?.spoken, r.engine?.spoken.orEmpty().isEmpty())
        assertEquals(listOf(status), r.statuses)
        assertTrue("engine must be shut down", (r.engine?.shutdowns ?: 0) >= 1)
        r.speaker.speak("later")  // stays silent for the rest of the session, and does not restart the engine
        assertTrue(r.engine?.spoken.orEmpty().isEmpty())
    }

    @Test fun setVoiceFailsThenSilent() {
        val r = Rig({ offlineEngine()(this); setVoiceResult = { false } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.NO_VOICE)
    }

    @Test fun reReadVoiceMismatchThenSilent() {
        val other = VoiceInfo("en-default", "en", needsNetwork = false, installed = true)
        val r = Rig({ offlineEngine()(this); current = { other } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.NO_VOICE)
    }

    @Test fun reReadVoiceMissingThenSilent() {
        val r = Rig({ offlineEngine()(this); current = { null } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.NO_VOICE)
    }

    @Test fun engineSwitchesToNetworkVoiceAfterSetVoiceThenSilent() {
        val sameNameNet = VoiceInfo("en-offline", "en", needsNetwork = true, installed = true)
        val r = Rig({ offlineEngine()(this); current = { sameNameNet } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.NO_VOICE)
    }

    @Test fun onlyNetworkVoicesThenSilentAndNothingIsSelected() {
        val r = Rig({ voices = { listOf(netOnly) }; current = { netOnly } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.NO_VOICE)
        assertTrue(r.engine!!.setVoiceCalls.isEmpty())
    }

    @Test fun notInstalledVoiceIsNeverChosen() {
        val missing = VoiceInfo("en-missing", "en", needsNetwork = false, installed = false)
        val r = Rig({ voices = { listOf(missing) }; current = { missing } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.NO_VOICE)
    }

    @Test fun initCallbackFailureThenSilent() {
        val r = Rig(offlineEngine())
        r.speaker.speak("hello"); r.init(false)
        assertSilent(r, OfflineSpeaker.UNAVAILABLE)
    }

    @Test fun voicesThrowsThenSilent() {
        val r = Rig({ voices = { throw IllegalStateException("boom") } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.UNAVAILABLE)
    }

    @Test fun currentVoiceThrowsThenSilent() {
        val r = Rig({ offlineEngine()(this); current = { throw IllegalStateException("boom") } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.UNAVAILABLE)
    }

    @Test fun setVoiceThrowsThenSilent() {
        val r = Rig({ offlineEngine()(this); setVoiceResult = { throw IllegalStateException("boom") } })
        r.speaker.speak("hello"); r.init()
        assertSilent(r, OfflineSpeaker.UNAVAILABLE)
    }

    @Test fun engineCreationThrowsThenSilent() {
        val r = Rig(createThrows = true)
        r.speaker.speak("hello")
        assertEquals(listOf(OfflineSpeaker.UNAVAILABLE), r.statuses)
        r.speaker.speak("again")
        assertEquals(1, r.statuses.size)
    }

    @Test fun speakErrorThenGiveUpAndShutDown() {
        val r = Rig({ offlineEngine()(this); speakResult = { false } })
        r.speaker.speak("one"); r.speaker.speak("two"); r.init()
        assertEquals(listOf("one"), r.engine!!.spoken)  // the rest are dropped after the first ERROR
        assertEquals(listOf(OfflineSpeaker.SPEAK_FAILED), r.statuses)
        assertTrue(r.engine!!.shutdowns >= 1)
        r.speaker.speak("three")
        assertEquals(listOf("one"), r.engine!!.spoken)
    }

    @Test fun speakThrowsAfterReadyThenGiveUp() {
        val r = Rig({ offlineEngine()(this); speakResult = { throw IllegalStateException("boom") } })
        r.init0AndSpeak()
        assertEquals(listOf(OfflineSpeaker.SPEAK_FAILED), r.statuses)
    }

    private fun Rig.init0AndSpeak() { speaker.speak("a"); init(); speaker.speak("b") }

    @Test fun initThatRunsBeforeCreateReturnsStillSpeaks() {
        val r = Rig(offlineEngine(), initInsideCreate = true)
        r.speaker.speak("hello")
        assertEquals(listOf("hello"), r.engine!!.spoken)
    }

    @Test fun failedInitBeforeCreateReturnsIsSilent() {
        val r = Rig(offlineEngine(), initInsideCreate = false)
        r.speaker.speak("hello")
        assertSilent(r, OfflineSpeaker.UNAVAILABLE)
    }

    @Test fun stopDuringInitDropsQueuedChunks() {
        val r = Rig(offlineEngine())
        r.speaker.speak("old reply")
        r.speaker.stop()
        r.init()
        assertTrue(r.engine!!.spoken.isEmpty())
    }

    @Test fun toggleOffAndOnDuringInitSpeaksOnlyTheNewReply() {
        val r = Rig(offlineEngine())
        r.speaker.speak("old reply")   // toggle on, engine still starting
        r.speaker.stop()               // toggle off
        r.speaker.speak("new reply")   // toggle on again, a new reply arrives
        r.init()
        assertEquals(listOf("new reply"), r.engine!!.spoken)
    }

    @Test fun lateInitAfterShutdownIsIgnored() {
        val r = Rig(offlineEngine())
        r.speaker.speak("hello")
        val first = r.engine!!
        r.speaker.shutdown()
        first.onInit(true)
        first.onInit(false)
        assertTrue(first.spoken.isEmpty())
        assertTrue(r.statuses.isEmpty())
        assertEquals(1, first.shutdowns)
    }

    @Test fun lateInitFromAnOldEngineNeverInitialisesTheNewOne() {
        val r = Rig(offlineEngine())
        r.speaker.speak("old")
        val first = r.engine!!
        r.speaker.shutdown()
        r.speaker.speak("new")           // a second engine starts; it is not initialised yet
        val second = r.engine!!
        assertNotSame(first, second)
        first.onInit(true)               // the stale callback must be ignored
        assertTrue(second.spoken.isEmpty())
        second.onInit(true)
        assertEquals(listOf("new"), second.spoken)
        assertTrue(first.spoken.isEmpty())
        assertTrue(r.statuses.isEmpty())
    }

    @Test fun lateFailedInitAfterGiveUpDoesNotReportTwice() {
        val r = Rig({ offlineEngine()(this); setVoiceResult = { false } })
        r.speaker.speak("hello")
        val first = r.engine!!
        first.onInit(true)
        first.onInit(false)
        assertEquals(listOf(OfflineSpeaker.NO_VOICE), r.statuses)
    }

    @Test fun stopNeverThrows() {
        val r = Rig({ offlineEngine()(this); stopThrows = true })
        r.speaker.speak("a"); r.init()
        r.speaker.stop()
        assertEquals(listOf("a"), r.engine!!.spoken)
        assertTrue(r.statuses.isEmpty())
    }

    @Test fun engineStartsOnlyOnTheFirstChunk() {
        val r = Rig(offlineEngine())
        r.speaker.stop(); r.speaker.shutdown()
        assertNull(r.engine)
    }

    // ---- pure voice rules ----
    @Test fun pickPrefersTheDeviceLanguageThenEnglishAndNeverNetworkOrMissing() {
        val vi = VoiceInfo("vi-offline", "vi", false, true)
        val missing = VoiceInfo("vi-missing", "vi", false, false)
        assertEquals(vi, VoiceChoice.pick(listOf(netOnly, good, missing, vi), "vi"))
        assertEquals(good, VoiceChoice.pick(listOf(netOnly, good, vi), "fr"))
        assertNull(VoiceChoice.pick(listOf(netOnly, missing), "en"))
        assertNull(VoiceChoice.pick(emptyList(), "en"))
    }

    @Test fun confirmedNeedsTheSameOfflineInstalledVoice() {
        assertTrue(VoiceChoice.confirmed(good, good))
        assertFalse(VoiceChoice.confirmed(good, null))
        assertFalse(VoiceChoice.confirmed(good, good.copy(name = "other")))
        assertFalse(VoiceChoice.confirmed(good, good.copy(needsNetwork = true)))
        assertFalse(VoiceChoice.confirmed(good, good.copy(installed = false)))
    }
}
