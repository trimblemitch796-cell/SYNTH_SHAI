package org.tuuwanasavi.synthshai

import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.cancel
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Generation state lives in ChatGenerationViewModel so rotating the phone or recreating the screen while a reply is
 * generating no longer stops it. Round 2: status, speech notice, "Speak reply", draft and nextId live there too (single
 * source of truth), and these JVM tests drive the EXACT production ChatGenerationViewModel.generateReply() and runWork()
 * through the ViewModel's test seams (fake engine, fake saved chat, test dispatchers). No Android main looper, no native
 * model: the fake engine waits until the test releases it or stop is set, like native code polling the stop flag.
 * Written by Lil Sibling (Grok Bot) for Mitch.
 */
class ChatGenerationViewModelTest {
    private val executor = Executors.newSingleThreadExecutor()
    private val ioExecutor = Executors.newSingleThreadExecutor()
    private val genExecutor = Executors.newSingleThreadExecutor()
    private val scope = CoroutineScope(SupervisorJob() + executor.asCoroutineDispatcher())
    private val stores = mutableListOf<ViewModelStore>()

    @After fun tearDown() {
        stores.forEach { it.clear() }
        scope.cancel()
        executor.shutdownNow(); ioExecutor.shutdownNow(); genExecutor.shutdownNow()
    }

    private fun newStore() = ViewModelStore().also { stores.add(it) }

    /** Stands in for the phone's saved chat ("chat_history" / "chat_origins") and the saved input ("chat_draft"). */
    /**
     * Stands in for the phone's saved chat and draft, modelling real SharedPreferences semantics: commit() changes the
     * in-memory map FIRST and only then tries the disk write; if that fails it returns false but the in-memory map stays
     * changed, and the next successful write (commit or apply) flushes the whole in-memory map to disk.
     * The save mirrors ChatGenerationViewModel.writeChatHistory: history + origins in one commit, and only if that
     * succeeded and clearDraft is true, "chat_draft" removed in a second commit.
     */
    private class FakeDisk {
        val inMemory = mutableMapOf<String, String>("chat_draft" to "hello")
        val disk = mutableMapOf<String, String>("chat_draft" to "hello")
        var history: String?
            get() = disk["chat_history"]
            set(v) { if (v == null) disk.remove("chat_history") else disk["chat_history"] = v }
        var draft: String?
            get() = disk["chat_draft"]
            set(v) { if (v == null) { disk.remove("chat_draft"); inMemory.remove("chat_draft") } else { disk["chat_draft"] = v; inMemory["chat_draft"] = v } }
        var saveOk = true
        /** Commit 1 (history + origins) result; defaults to [saveOk]. */
        var historyCommitOk: Boolean? = null
        /** Commit 2 (removing "chat_draft") result; defaults to [saveOk]. */
        var draftClearCommitOk: Boolean? = null
        var clearOk = true
        var saveCalls = 0
        var clearCalls = 0
        val clearDraftArgs = mutableListOf<Boolean>()
        /** Optional gate: when set, a write waits here (lets a test look at the state mid-write). */
        var writeStarted: CountDownLatch? = null
        var allowWrite: CountDownLatch? = null

        private fun commit(ok: Boolean = saveOk, edit: MutableMap<String, String>.() -> Unit): Boolean {
            inMemory.edit()  // in-memory map changes before the disk write is attempted
            if (!ok) return false
            disk.clear(); disk.putAll(inMemory)
            return true
        }

        fun save(saved: Pair<String, String>, clearDraft: Boolean): HistorySaveResult {
            saveCalls++
            clearDraftArgs.add(clearDraft)
            writeStarted?.countDown()
            allowWrite?.await(10, TimeUnit.SECONDS)
            val ok = commit(historyCommitOk ?: saveOk) { put("chat_history", saved.first); put("chat_origins", saved.second) }
            if (!ok) return HistorySaveResult.FAILED
            if (!clearDraft) return HistorySaveResult.SAVED
            val cleared = commit(draftClearCommitOk ?: saveOk) { remove("chat_draft") }
            return if (cleared) HistorySaveResult.SAVED else HistorySaveResult.SAVED_DRAFT_NOT_CLEARED
        }

        /** updateDraft()'s draft save (apply), modelled as a successful write. */
        fun saveDraft(text: String) {
            commit(true) { put("chat_draft", text) }
        }

        /** clearChat()'s stored-chat removal. */
        fun clear(): Boolean {
            clearCalls++
            val before = saveOk
            saveOk = clearOk
            val ok = commit { remove("chat_history"); remove("chat_origins"); remove("chat_draft") }
            saveOk = before
            return ok
        }

        /** A later successful preference write, e.g. generateReply's finally removing the generation markers. */
        fun laterSuccessfulWrite() {
            val before = saveOk
            saveOk = true
            commit { remove("generation_started"); remove("generation_pid") }
            saveOk = before
        }

        /** Typing in the input field saves the draft (apply), modelled as a successful write. */
        fun typeDraft(text: String) {
            val before = saveOk
            saveOk = true
            commit { put("chat_draft", text) }
            saveOk = before
        }

        fun restart() = ChatTrust.restore(ChatHistoryCodec.decode(disk["chat_history"]), disk["chat_origins"])
    }

    private class FakeModel(val reply: String = "Plants make food from sunlight.") {
        val started = CountDownLatch(1)
        val release = CountDownLatch(1)
        var waitForRelease = false
        var failure: Throwable? = null
        fun run(stop: AtomicBoolean): String {
            started.countDown()
            if (waitForRelease) while (!release.await(10, TimeUnit.MILLISECONDS)) if (stop.get()) return "partial"
            failure?.let { throw it }
            return reply
        }
    }

    private fun vmIn(store: ViewModelStore, disk: FakeDisk = FakeDisk(), model: FakeModel = FakeModel(),
                     io: CoroutineDispatcher = ioExecutor.asCoroutineDispatcher()): ChatGenerationViewModel =
        ViewModelProvider(store, object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : androidx.lifecycle.ViewModel> create(modelClass: Class<T>): T =
                ChatGenerationViewModel(
                    injectedScope = scope,
                    engine = { _, _, _, stop -> model.run(stop) },
                    persistHistory = { saved, clearDraft -> disk.save(saved, clearDraft) },
                    ioDispatcher = io,
                    generationDispatcher = genExecutor.asCoroutineDispatcher(),
                ) as T
        })[ChatGenerationViewModel::class.java].also { vm ->
            if (vm.clearHistory == null) vm.clearHistory = { disks[vm]?.clear() ?: true }
            if (vm.saveDraft == null) vm.saveDraft = { text -> disks[vm]?.saveDraft(text) }
            disks[vm] = disk
        }

    private val disks = java.util.IdentityHashMap<ChatGenerationViewModel, FakeDisk>()

    private class FakeEngine(var speakOk: Boolean = true, val stopOk: Boolean = true) : SpeechEngine {
        val spoken = mutableListOf<String>()
        private val voice = VoiceInfo("fake-en", "en", needsNetwork = false, installed = true)
        override fun voices() = listOf(voice)
        override fun setVoice(name: String) = true
        override fun currentVoice(): VoiceInfo? = voice
        override fun setRate(rate: Float) = Unit
        override fun speak(chunk: String, id: String): Boolean { if (speakOk) spoken.add(chunk); return speakOk }
        override fun stop() = stopOk
        override fun shutdown() = Unit
    }

    private class Owner(state: Lifecycle.State) : LifecycleOwner {
        private val lc = object : Lifecycle() {
            override val currentState = state
            override fun addObserver(observer: LifecycleObserver) = Unit
            override fun removeObserver(observer: LifecycleObserver) = Unit
        }
        override val lifecycle: Lifecycle get() = lc
    }

    /** A composed screen: its speaker and lifecycle. Its state is the ViewModel's (delegated), as in ShaiOfflineScreen. */
    private class Screen(val resumed: Boolean = true, speakOk: Boolean = true, stopOk: Boolean = true) {
        val engine = FakeEngine(speakOk, stopOk)
        lateinit var vm: ChatGenerationViewModel
        // Same callback as ShaiOfflineScreen: writes straight into the ViewModel.
        val speaker = OfflineSpeaker("en", report = { m -> vm.speechNotice = m; vm.status = m; vm.speakReply = false }) { onInit -> onInit(true); engine }
        val paused = AtomicBoolean(!resumed)
        fun attachTo(vm: ChatGenerationViewModel) { this.vm = vm; vm.attach(speaker, Owner(if (resumed) Lifecycle.State.RESUMED else Lifecycle.State.STARTED), paused) }
    }

    private fun waitUntil(what: String, condition: () -> Boolean) {
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(10)
        while (System.nanoTime() < end) {
            if (condition()) return
            Thread.sleep(10)
        }
        throw AssertionError("timed out waiting for: " + what)
    }

    /** Seeds a fresh ViewModel the way the first screen does. */
    private fun seed(vm: ChatGenerationViewModel, draft: String = "hello", speak: Boolean = true) {
        vm.status = "Model ready"; vm.speakReply = speak; vm.draft = draft; vm.screenStateSeeded = true
    }

    /** Sends through runWork + the production generateReply, like ShaiOfflineScreen.sendMessage. */
    /**
     * Exactly what the "Clear chat" button in ShaiOfflineScreen does (delegated properties write to the ViewModel):
     * speechNotice = null; speaker.stop(); messages.clear(); draft = ""; saved chat and draft removed; status = speechNotice ?: "Chat cleared".
     */
    private fun clearChatLikeTheScreen(vm: ChatGenerationViewModel) = vm.clearChat()

    private fun send(vm: ChatGenerationViewModel, typed: String = vm.draft.trim()) {
        vm.runWork("Generating on this phone…") { vm.generateReply(null, null, "<prompt>", null, typed) }
    }

    @Test fun generationSurvivesScreenDetachAndReattachAndTheTurnIsDeliveredAndSaved() {
        val store = newStore()
        val disk = FakeDisk()
        val model = FakeModel().apply { waitForRelease = true }
        val vm = vmIn(store, disk, model)
        seed(vm)
        val first = Screen()
        first.attachTo(vm)
        send(vm)
        assertTrue(model.started.await(10, TimeUnit.SECONDS))
        assertTrue(vm.busy)
        assertEquals("Generating on this phone…", vm.status)

        // Rotation: the screen leaves composition and is recreated. The ViewModel is kept by the store.
        vm.detach(first.speaker)
        val again = vmIn(store)
        assertTrue("same ViewModel after recreation", again === vm)
        assertFalse("detach must not stop generation", vm.stop.get())
        assertTrue("still generating after detach", vm.busy)
        val second = Screen()
        second.attachTo(vm)

        model.release.countDown()
        waitUntil("work finished") { !vm.busy }
        assertEquals(2, vm.messages.size)
        assertEquals("hello", vm.messages[0].content)
        assertEquals("Plants make food from sunlight.", vm.messages[1].content)
        assertEquals(LineOrigin.MODEL, vm.messages[1].origin)
        assertEquals("finished reply clears the input", "", vm.draft)
        assertEquals(1, vm.repliesThatClearedDraft)
        val restored = disk.restart()
        assertEquals(listOf("hello", "Plants make food from sunlight."), restored.map { it.content })
        assertEquals(LineOrigin.MODEL, restored[1].origin)
        assertNull("saved draft removed", disk.draft)
        assertEquals("Model ready", vm.status)
        assertEquals("reply finished on the re-attached foreground screen is spoken there", listOf("Plants make food from sunlight."), second.engine.spoken)
        assertTrue(first.engine.spoken.isEmpty())
    }

    @Test fun aReplyThatFinishesWhileNoScreenIsAttachedIsSavedButNeverSpoken() {
        val disk = FakeDisk()
        val model = FakeModel().apply { waitForRelease = true }
        val vm = vmIn(newStore(), disk, model)
        seed(vm)
        val screen = Screen()
        screen.attachTo(vm)
        send(vm)
        assertTrue(model.started.await(10, TimeUnit.SECONDS))
        vm.detach(screen.speaker)  // rotating: no screen attached while the reply finishes
        model.release.countDown()
        waitUntil("work finished") { !vm.busy }
        assertTrue(screen.engine.spoken.isEmpty())
        assertEquals(2, vm.messages.size)
        assertEquals(2, disk.restart().size)
        assertEquals("", vm.draft)
    }

    @Test fun aReplyThatFinishesWhileTheScreenIsPausedIsNotSpoken() {
        val vm = vmIn(newStore())
        seed(vm)
        val screen = Screen(resumed = false)
        screen.attachTo(vm)
        send(vm)
        waitUntil("work finished") { !vm.busy }
        assertTrue(screen.engine.spoken.isEmpty())
        assertEquals(2, vm.messages.size)
    }

    @Test fun aStaleDetachFromTheOldScreenDoesNotDetachTheNewScreen() {
        val vm = vmIn(newStore())
        seed(vm)
        val old = Screen()
        val fresh = Screen()
        old.attachTo(vm)
        fresh.attachTo(vm)      // new screen composed before the old one's dispose runs
        vm.detach(old.speaker)
        send(vm)
        waitUntil("work finished") { !vm.busy }
        assertEquals(listOf("Plants make food from sunlight."), fresh.engine.spoken)
    }

    @Test fun explicitStopCancelsCleanlyAndAddsNothing() {
        val disk = FakeDisk()
        val model = FakeModel().apply { waitForRelease = true }
        val vm = vmIn(newStore(), disk, model)
        seed(vm)
        send(vm)
        assertTrue(model.started.await(10, TimeUnit.SECONDS))
        vm.stop.set(true)  // the Stop button
        waitUntil("work finished") { !vm.busy }
        assertEquals("Stopped", vm.status)
        assertTrue(vm.messages.isEmpty())
        assertNull(disk.history)
        assertEquals("a stopped reply leaves the draft for editing", "hello", vm.draft)
        // The next send starts fresh: runWork resets the stop flag.
        model.waitForRelease = false
        send(vm)
        waitUntil("second work finished") { !vm.busy && vm.messages.size == 2 }
        assertEquals("Model ready", vm.status)
    }

    @Test fun onClearedSetsStopAndTheStoreClearReallyCallsIt() {
        val store = newStore()
        val vm = vmIn(store)
        Screen().attachTo(vm)
        assertFalse(vm.stop.get())
        store.clear()  // the screen is really finished (not rotation): Android clears the ViewModelStore
        assertTrue("onCleared must set stop", vm.stop.get())
        assertEquals("screen detached on clear", false, vm.speaker.canSpeak)
    }

    @Test fun runWorkReportsErrorsOnTheViewModelAndIgnoresASecondStart() {
        val vm = vmIn(newStore())
        val logged = mutableListOf<String>()
        vm.logLocalFn = { logged.add(it) }
        val gate = CountDownLatch(1)
        vm.runWork("Preparing private model copy…") {
            gate.await(10, TimeUnit.SECONDS)
            throw IllegalStateException("x")
        }
        var secondRan = false
        vm.runWork("Generating on this phone…") { secondRan = true }
        gate.countDown()
        waitUntil("work finished") { !vm.busy }
        val e = IllegalStateException("x")
        assertEquals(listOf(ErrorReport.logLine(ErrorReport.forWork(e, true), e, BuildConfig.DEBUG)), logged)
        assertEquals("error status kept in the ViewModel", ErrorReport.forWork(e, true).status, vm.status)
        assertFalse("busy ViewModel ignores a second runWork", secondRan)
    }

    @Test fun anErrorAfterRotationUpdatesTheViewModelStatusAndUsesTheCurrentLogger() {
        val model = FakeModel().apply { waitForRelease = true; failure = IllegalStateException("boom") }
        val vm = vmIn(newStore(), FakeDisk(), model)
        seed(vm)
        val oldLogs = mutableListOf<String>()
        vm.logLocalFn = { oldLogs.add(it) }
        val old = Screen(); old.attachTo(vm)
        send(vm)
        assertTrue(model.started.await(10, TimeUnit.SECONDS))
        vm.detach(old.speaker)
        val newLogs = mutableListOf<String>()
        vm.logLocalFn = { newLogs.add(it) }  // the recreated screen installs its logger
        Screen().attachTo(vm)
        model.release.countDown()
        waitUntil("work finished") { !vm.busy }
        assertEquals(ErrorReport.forWork(IllegalStateException("boom"), false).status, vm.status)
        assertTrue("old screen's logger not used", oldLogs.isEmpty())
        assertEquals(1, newLogs.size)
        assertTrue(vm.messages.isEmpty())
    }

    @Test fun turningSpeakReplyOffJustBeforeCompletionKeepsTheReplySilent() {
        val model = FakeModel().apply { waitForRelease = true }
        val vm = vmIn(newStore(), FakeDisk(), model)
        seed(vm, speak = true)
        val screen = Screen(); screen.attachTo(vm)
        send(vm)
        assertTrue(model.started.await(10, TimeUnit.SECONDS))
        vm.speakReply = false  // toggle off; no recomposition happens in between
        model.release.countDown()
        waitUntil("work finished") { !vm.busy }
        assertTrue("reply must stay silent", screen.engine.spoken.isEmpty())
        assertEquals(2, vm.messages.size)
    }

    @Test fun aRepeatedIdenticalSpeechFailureDuringWorkIsNotSwallowed() {
        val vm = vmIn(newStore())
        seed(vm)
        // Speaker gives up with "X".
        vm.speechNotice = "X"; vm.status = "X"
        // New work clears the notice (as before); the speaker fails again with the same "X" during the work.
        val gate = CountDownLatch(1)
        vm.runWork("Generating on this phone…") {
            assertNull(vm.speechNotice)
            gate.await(10, TimeUnit.SECONDS)
            vm.speechNotice = "X"; vm.status = "X"
        }
        gate.countDown()
        waitUntil("work finished") { !vm.busy }
        assertEquals("X", vm.speechNotice)
        assertEquals("speech error kept, not overwritten by Model ready", "X", vm.status)
    }

    /** Pluto r1: a synchronous give-up inside ReplySpeech.offerSafely during the production generateReply. */
    private fun synchronousGiveUpDuringOffer(case: String) {
        val vm = vmIn(newStore())
        seed(vm)
        val screen = if (case == "speak") Screen(speakOk = false) else Screen(stopOk = false)
        screen.attachTo(vm)
        if (case == "stop") screen.speaker.speak("an earlier reply")  // something is talking, so the offer's stop() reaches the engine
        send(vm)
        waitUntil("work finished") { !vm.busy }
        val expected = if (case == "speak") OfflineSpeaker.SPEAK_FAILED else OfflineSpeaker.STOP_FAILED
        assertEquals(case, expected, vm.speechNotice)
        assertEquals(case + ": speech error kept, not overwritten by Model ready", expected, vm.status)
        assertFalse(case + ": Speak reply turned off", vm.speakReply)
        assertEquals(case + ": reply still added", 2, vm.messages.size)
    }

    @Test fun aSynchronousSpeakFailedInsideTheOfferIsKeptOnTheStatusLine() = synchronousGiveUpDuringOffer("speak")

    @Test fun aSynchronousStopFailedInsideTheOfferIsKeptOnTheStatusLine() = synchronousGiveUpDuringOffer("stop")

    private fun draftAcrossSave(whenLook: String) {
        val disk = FakeDisk()
        val model = FakeModel().apply { waitForRelease = true }
        if (whenLook == "during") { disk.writeStarted = CountDownLatch(1); disk.allowWrite = CountDownLatch(1) }
        val vm = vmIn(newStore(), disk, model)
        seed(vm, draft = "  hello ")
        val first = Screen(); first.attachTo(vm)
        send(vm, typed = "hello")
        assertTrue(model.started.await(10, TimeUnit.SECONDS))
        if (whenLook == "before") {
            // Rotation before the reply is done: the recreated screen sees the seeded flag and keeps the ViewModel's draft.
            vm.detach(first.speaker)
            assertTrue(vm.screenStateSeeded)
            Screen().attachTo(vm)
            assertEquals("  hello ", vm.draft)
        }
        model.release.countDown()
        if (whenLook == "during") {
            assertTrue(disk.writeStarted!!.await(10, TimeUnit.SECONDS))
            vm.detach(first.speaker)  // rotation while the save is suspended mid-write
            Screen().attachTo(vm)
            assertTrue(vm.screenStateSeeded)
            assertEquals("sent draft still held while the save runs (input disabled while busy)", "  hello ", vm.draft)
            disk.allowWrite!!.countDown()
        }
        waitUntil("work finished") { !vm.busy }
        if (whenLook == "after") { vm.detach(first.speaker); Screen().attachTo(vm) }
        assertEquals("rotation " + whenLook + " the save: sent draft cleared", "", vm.draft)
        assertNull(disk.draft)
    }

    @Test fun rotationBeforeDuringAndAfterTheSaveNeverRestoresTheSentDraft() {
        for (w in listOf("before", "during", "after")) draftAcrossSave(w)
    }

    @Test fun aDraftUpdateDuringTheSaveIsRefusedSoMemoryAndStorageStayConsistent() {
        val disk = FakeDisk()
        disk.writeStarted = CountDownLatch(1)
        disk.allowWrite = CountDownLatch(1)
        val vm = vmIn(newStore(), disk)
        seed(vm, draft = "hello")
        send(vm, typed = "hello")
        assertTrue("save started", disk.writeStarted!!.await(10, TimeUnit.SECONDS))
        assertTrue("still busy while the save runs", vm.busy)
        vm.updateDraft("new question")  // refused: busy stays true through the whole save
        assertEquals("hello", vm.draft)
        assertEquals("hello", disk.draft)
        disk.allowWrite!!.countDown()
        waitUntil("work finished") { !vm.busy }
        assertEquals("sent draft cleared in memory", "", vm.draft)
        assertNull("sent draft removed from storage", disk.draft)
        assertEquals(listOf(true), disk.clearDraftArgs)
        assertEquals(1, vm.repliesThatClearedDraft)
        // After the work, typing works again and is saved.
        vm.updateDraft("new question")  // saved through the ViewModel's draft persistence wiring
        assertEquals("new question", vm.draft)
        assertEquals("new question", disk.draft)
    }

    @Test fun aDraftThatDiffersIsKeptInMemoryAndStorageWhenTheConditionalClearApplies() {
        val disk = FakeDisk()
        val model = FakeModel().apply { waitForRelease = true }
        val vm = vmIn(newStore(), disk, model)
        seed(vm, draft = "hello")
        send(vm, typed = "hello")
        assertTrue(model.started.await(10, TimeUnit.SECONDS))
        // Programmatic change (bypassing updateDraft) so the conditional clear itself is exercised.
        vm.draft = "new question"
        disk.draft = "new question"
        model.release.countDown()
        waitUntil("work finished") { !vm.busy }
        assertEquals("new question", vm.draft)
        assertEquals("saved draft kept in storage", "new question", disk.draft)
        assertEquals(listOf(false), disk.clearDraftArgs)
        assertEquals(0, vm.repliesThatClearedDraft)
        assertEquals("Model ready", vm.status)
    }

    @Test fun aFailedHistoryCommitNeverRemovesTheSavedDraftEvenAfterALaterSuccessfulWrite() {
        val disk = FakeDisk().apply { saveOk = false }
        val vm = vmIn(newStore(), disk)
        seed(vm, draft = "hello")
        send(vm, typed = "hello")
        waitUntil("work finished") { !vm.busy }
        assertEquals("Reply shown, but local save failed", vm.status)
        assertEquals("hello", vm.draft)
        assertEquals("in-memory history changed by the failed commit (no rollback)", 1, disk.inMemory.count { it.key == "chat_history" })
        assertEquals("hello", disk.inMemory["chat_draft"])
        assertEquals("hello", disk.disk["chat_draft"])
        assertNull("failed write not on disk yet", disk.disk["chat_history"])
        // generateReply's finally removes the generation markers with a successful write, flushing in-memory to disk.
        disk.laterSuccessfulWrite()
        assertEquals("hello", disk.inMemory["chat_draft"])
        assertEquals("chat_draft still recoverable on disk", "hello", disk.disk["chat_draft"])
    }

    @Test fun aSuccessfulHistoryCommitWithAFailedDraftClearReportsPartialSuccess() {
        val disk = FakeDisk().apply { historyCommitOk = true; draftClearCommitOk = false }
        val vm = vmIn(newStore(), disk)
        seed(vm, draft = "hello")
        send(vm, typed = "hello")
        waitUntil("work finished") { !vm.busy }
        assertEquals(listOf("hello", "Plants make food from sunlight."), disk.restart().map { it.content })
        assertEquals("Reply saved, but could not clear saved draft", vm.status)
        assertEquals("reply saved, so the input is cleared in memory", "", vm.draft)
        assertEquals("saved draft not removed", "hello", disk.disk["chat_draft"])
        assertEquals(2, vm.messages.size)
    }

    @Test fun aSpeechNoticeWinsOverThePartialSaveNotice() {
        val disk = FakeDisk().apply { historyCommitOk = true; draftClearCommitOk = false }
        val vm = vmIn(newStore(), disk)
        seed(vm)
        val screen = Screen(speakOk = false); screen.attachTo(vm)
        send(vm)
        waitUntil("work finished") { !vm.busy }
        assertEquals(OfflineSpeaker.SPEAK_FAILED, vm.status)
        assertEquals(listOf("hello", "Plants make food from sunlight."), disk.restart().map { it.content })
    }

    @Test fun clearChatReportsAFailedStorageClearInsteadOfChatCleared() {
        val disk = FakeDisk().apply { clearOk = false }
        val vm = vmIn(newStore(), disk)
        seed(vm)
        vm.messages.add(ChatLine(1, "hello", true, LineOrigin.USER, "U"))
        vm.clearChat()
        assertEquals(1, disk.clearCalls)
        assertEquals("Could not clear saved chat", vm.status)
        // A notice raised by stop() still wins over the failure status.
        vm.messages.add(ChatLine(1, "hello", true, LineOrigin.USER, "U"))
        val failing = Screen(stopOk = false); failing.attachTo(vm)
        failing.speaker.speak("talking")
        vm.clearChat()
        assertEquals(OfflineSpeaker.STOP_FAILED, vm.status)
    }

    @Test fun aFailedLocalSaveKeepsTheDraftAndReportsTheFailure() {
        val disk = FakeDisk().apply { saveOk = false }
        val vm = vmIn(newStore(), disk)
        seed(vm, draft = "hello")
        send(vm, typed = "hello")
        waitUntil("work finished") { !vm.busy }
        assertEquals("reply shown in memory", 2, vm.messages.size)
        assertEquals("draft kept in memory", "hello", vm.draft)
        assertEquals("draft kept in storage", "hello", disk.draft)
        assertNull("nothing saved", disk.history)
        assertEquals("Reply shown, but local save failed", vm.status)
        assertEquals(0, vm.repliesThatClearedDraft)
        // The next successful run starts clean and ends with "Model ready" again.
        disk.saveOk = true
        send(vm, typed = "hello")
        waitUntil("second work finished") { !vm.busy && vm.messages.size == 4 }
        assertEquals("Model ready", vm.status)
        assertEquals("", vm.draft)
    }

    @Test fun aFailedLocalSaveStillLetsASpeechNoticeWin() {
        val disk = FakeDisk().apply { saveOk = false }
        val vm = vmIn(newStore(), disk)
        seed(vm)
        val screen = Screen(speakOk = false); screen.attachTo(vm)
        send(vm)
        waitUntil("work finished") { !vm.busy }
        assertEquals(OfflineSpeaker.SPEAK_FAILED, vm.status)
        assertEquals("hello", vm.draft)
    }

    @Test fun clearChatWhileGeneratingIsRefusedAndTheReplyStillSaves() {
        val disk = FakeDisk()
        val model = FakeModel().apply { waitForRelease = true }
        val vm = vmIn(newStore(), disk, model)
        seed(vm)
        vm.messages.add(ChatLine(vm.nextId++, "earlier", true, LineOrigin.USER, "U"))
        vm.messages.add(ChatLine(vm.nextId++, "Earlier reply.", false, LineOrigin.MODEL, "M"))
        Screen().attachTo(vm)
        send(vm)
        assertTrue(model.started.await(10, TimeUnit.SECONDS))
        assertTrue(vm.busy)
        vm.clearChat()  // refused: work is running
        assertEquals(2, vm.messages.size)
        assertEquals("earlier", vm.messages[0].content)
        assertEquals("hello", vm.draft)
        assertEquals("Generating on this phone…", vm.status)
        assertEquals(0, disk.saveCalls)
        model.release.countDown()
        waitUntil("work finished") { !vm.busy }
        assertEquals(4, vm.messages.size)
        assertEquals(1, disk.saveCalls)
        assertEquals(listOf("earlier", "Earlier reply.", "hello", "Plants make food from sunlight."), disk.restart().map { it.content })
        // Once idle, Clear chat works again.
        vm.clearChat()
        assertTrue(vm.messages.isEmpty())
        assertEquals("Chat cleared", vm.status)
    }

    @Test fun clearChatFollowsTheOldOrderForNoticesIncludingAfterRotation() {
        val vm = vmIn(newStore())
        seed(vm)
        vm.messages.add(ChatLine(1, "hello", true, LineOrigin.USER, "U"))
        // 093b12d Clear chat order: speechNotice = null; speaker.stop(); ...; status = speechNotice ?: "Chat cleared".
        // An OLD notice (e.g. the safety re-check timeout notice) is cleared by that first step, so status is "Chat cleared".
        vm.speechNotice = ReplySpeech.CHECK_TIMED_OUT_NOTICE
        vm.draft = "unsent"
        val old = Screen(); old.attachTo(vm)
        vm.detach(old.speaker)
        Screen().attachTo(vm)  // rotated: the recreated screen calls the same clearChatLikeTheScreen(vm)
        clearChatLikeTheScreen(vm)
        assertNull(vm.speechNotice)
        assertEquals("Chat cleared", vm.status)
        assertEquals("", vm.draft)
        assertTrue(vm.messages.isEmpty())

        // A NEW notice raised by Clear chat's own speaker.stop() (stop failure) is kept on the status line.
        vm.messages.add(ChatLine(1, "hello", true, LineOrigin.USER, "U"))
        val failing = Screen(stopOk = false); failing.attachTo(vm)
        failing.speaker.speak("talking")
        clearChatLikeTheScreen(vm)
        assertEquals(OfflineSpeaker.STOP_FAILED, vm.speechNotice)
        assertEquals(OfflineSpeaker.STOP_FAILED, vm.status)
    }

    @Test fun aStaleGiveUpNoticeIsClearedByTheNextWorkAndDoesNotResurfaceOnClearChat() {
        val vm = vmIn(newStore())
        seed(vm)
        vm.speechNotice = OfflineSpeaker.SPEAK_FAILED
        send(vm)
        waitUntil("work finished") { !vm.busy }
        assertNull(vm.speechNotice)
        assertEquals("Model ready", vm.status)
        clearChatLikeTheScreen(vm)
        assertNull(vm.speechNotice)
        assertEquals("Chat cleared", vm.status)
    }

    @Test fun clearChatIsOnlyOfferedWhenNotBusySoALateReplyCannotRestoreAClearedChat() {
        val main = java.io.File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        assertTrue(main.contains("if (!busy && messages.isNotEmpty()) Button(onClick = { vm.clearChat() })"))
        val clear = main.substring(main.indexOf("fun clearChat() {")).substringBefore("\n    }")
        assertTrue("clearChat refuses while busy", clear.contains("if (busy) return"))
    }

    @Test fun screenDelegatesStateToTheViewModelAndNeverSyncsDuringComposition() {
        val main = java.io.File("src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").readText()
        for (d in listOf("var status by vm::status", "var speechNotice by vm::speechNotice", "var speakOn by vm::speakReply", "var draft by vm::draft"))
            assertTrue(d, main.contains(d))
        for (gone in listOf("syncedStatus", "seenDraftClears", "draftClearedByReply", "noticeInViewModel", "screenNoticeAtLastWrite", "rememberUpdatedState", "onError"))
            assertFalse(gone, main.contains(gone))
    }

    /** SHAI r2 observation: the ScreenSpeechBridge forwarder is reached only through the ViewModel's sink, which only
     * ReplySpeech.offerSafely speaks to, so no speech can bypass the guard. */
    @Test fun theScreenSpeechBridgeIsOnlyReachedThroughTheGuardedOffer() {
        val dir = java.io.File("src/main/java/org/tuuwanasavi/synthshai")
        val callers = dir.listFiles()!!.filter { it.name.endsWith(".kt") && it.name != "ScreenSpeechBridge.kt" }
            .flatMap { f -> f.readLines().filter { it.contains("speakOnSink(") }.map { f.name + ": " + it.trim() } }
        assertEquals(listOf("MainActivity.kt: override fun speak(chunk: String) { uiSpeaker?.let { speakOnSink(it, chunk) } }"), callers)
        val main = java.io.File(dir, "MainActivity.kt").readText()
        // The ViewModel's sink is handed to speech only as offerSafely's sink argument.
        assertEquals(1, Regex("""ReplySpeech\.offerSafely\(shown, sourceLabel, speakOn, speaker, foreground,""").findAll(main).count())
        assertFalse(main.contains("speaker.speak("))
        assertFalse(main.contains("vm.speaker.speak("))
    }
}
