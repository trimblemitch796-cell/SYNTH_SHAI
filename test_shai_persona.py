"""SHAI default persona and "Speak reply" wiring: static checks, no device, model or network.

Designed with Mitch; written by Lil Sibling (Grok Bot). Reads source files only.
The one shared persona text is shai_persona/SHAI_PERSONA.txt; see docs/SHAI_PERSONA_AND_SPEECH.md.
"""
import os
import pathlib
import re
import unittest

import shai_persona

ROOT = pathlib.Path(__file__).resolve().parent
APP = ROOT / "android-app" / "app"
KT = APP / "src" / "main" / "java" / "org" / "tuuwanasavi" / "synthshai"
PERSONA_FILE = ROOT / "shai_persona" / "SHAI_PERSONA.txt"
# Rendered persona is part of every phone prompt, which has a ~928 token budget (n_ctx 1024). Keep it small.
MAX_PERSONA_CHARS = 900


def text(path):
    return pathlib.Path(path).read_text(encoding="utf-8")


def main_sources():
    return sorted(p for p in KT.rglob("*.kt"))


class PersonaFileTests(unittest.TestCase):
    def test_single_source_file_exists_and_is_nonempty(self):
        self.assertTrue(PERSONA_FILE.is_file())
        self.assertTrue(shai_persona.load())
        self.assertEqual(shai_persona.PERSONA_FILE.resolve(), PERSONA_FILE.resolve())

    def test_key_rules_are_present_offline(self):
        p = shai_persona.load(online=False)
        for needle in (
            "clear, steady, warm and confident",
            "Tell the truth plainly, even when the user is wrong",       # truth before reputation, without quoting it
            "Admit your mistakes", "say when you don't know",
            "Never invent facts, numbers, quotes or sources",           # no invention
            "When the user is right, say so",                         # round 4: keeps a true premise (native replay)
            "You run offline on this phone", "You are not connected to the internet",
            "not a doctor", "contact local emergency services",       # no medical or safety claims
            "Radio and Wi-Fi cannot put words into a brain",
            "Keep answers short and simple",
        ):
            with self.subTest(needle):
                self.assertIn(needle, p)

    def test_the_overfit_round_5_line_is_not_shipped(self):
        # Round 6 (Jupiter R5-F2): "When the user is wrong, say what the correct answer is." fixed only the two tuned prompts and
        # turned two near variants into a wrong yes; across the wider set it was no better than round 4, so the round-4 text is back.
        for online in (False, True):
            with self.subTest(online=online):
                self.assertNotIn("say what the correct answer is", shai_persona.load(online=online))

    def test_no_quoted_phrases_the_small_model_echoes(self):
        # SHAI R2-F3: with "I'm sure ..." in the persona, the real 0.5B model answered "I'm sure that 2 + 2 equals 5."
        # (round 3 replay, android-app/tools/persona_model_replay.py). Quoted phrases are echoed, so none are given.
        for online in (False, True):
            p = shai_persona.load(online=online)
            for phrase in ("I'm sure", "I think", '"Yes"', '"No"', "check this"):
                with self.subTest(online=online, phrase=phrase):
                    self.assertNotIn(phrase, p)

    def test_persona_never_promises_evidence_or_claims_to_check(self):
        for online in (False, True):
            p = shai_persona.load(online=online)
            self.assertNotIn("with your evidence", p)
            self.assertNotIn("I checked", p)
            self.assertIn("Never invent facts, numbers, quotes or sources", p)

    def test_online_render_never_claims_offline_and_keeps_core_rules(self):
        p = shai_persona.load(online=True)
        self.assertNotIn("run offline", p)
        self.assertNotIn("not connected to the internet", p)
        self.assertIn("You cannot browse the internet", p)
        for needle in ("Tell the truth plainly", "Admit your mistakes", "not a doctor", "put words into a brain"):
            self.assertIn(needle, p)

    def test_offline_render_has_no_online_line(self):
        self.assertNotIn("text-only prototype", shai_persona.load(online=False))

    def test_rendered_persona_fits_the_phone_prompt_budget(self):
        self.assertLessEqual(len(shai_persona.load(online=False)), MAX_PERSONA_CHARS)
        self.assertLessEqual(len(shai_persona.load(online=True)), MAX_PERSONA_CHARS)

    def test_no_comments_tags_or_template_markers_leak_into_the_render(self):
        for online in (False, True):
            p = shai_persona.load(online=online)
            self.assertNotIn("#", p)
            self.assertNotIn("[offline]", p)
            self.assertNotIn("[online]", p)
            self.assertNotIn("<|", p)

    def test_render_rules(self):
        raw = "# c\n\nA\n[offline] B\n[online] C\r\nD\n"
        self.assertEqual(shai_persona.render(raw), "A\nB\nD")
        self.assertEqual(shai_persona.render(raw, online=True), "A\nC\nD")
        with self.assertRaises(ValueError):
            shai_persona.render("# only a comment\n")
        with self.assertRaises(ValueError):
            shai_persona.render("ok <|im_start|>system")

    def test_blank_rendered_persona_is_rejected(self):
        # SHAI R2-F5: whitespace-only content after filtering and tag removal must fail, as in Kotlin.
        for raw in ("[offline]    \n# c", "   \n\t\n", "[offline] \t \n[online] hosted only"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                shai_persona.render(raw)
        with self.assertRaises(ValueError):
            shai_persona.render("[online]   \n[offline] phone only", online=True)
        self.assertEqual(shai_persona.render("[offline] \t \n[online] hosted only", online=True), "hosted only")
        self.assertEqual(shai_persona.render("A\n[online]   \nC", online=True), "A\nC")
        self.assertEqual(shai_persona.render("A\n[offline] \t\nC"), "A\nC")
        kt = text(KT / "ShaiPersona.kt")
        self.assertIn(".filter { it.isNotBlank() }", kt)
        self.assertIn('require(text.isNotBlank()) { "SHAI persona is empty." }', kt)


class EveryBuildReadsTheSharedPersonaTests(unittest.TestCase):
    def test_android_chat_prompt_uses_the_shared_persona(self):
        main = text(KT / "MainActivity.kt")
        self.assertIn("ShaiPersona.render(", main)
        self.assertIn("ShaiPersona.ASSET_PATH", main)
        self.assertIn('append("<|im_start|>system\\n").append(persona)', main)
        # Fails closed: no fallback to an unreviewed prompt when the persona asset is missing.
        self.assertIn("Persona unavailable; no answer generated.", main)

    def test_source_reader_prompt_takes_the_persona(self):
        src = text(KT / "SourceReader.kt")
        self.assertIn("persona: String", src)
        self.assertIn("persona.trim()", src)
        self.assertIn("SourceReader.prompt(SourceReader.files[sourceIndex], sourcePage, readSource(), typed, persona)", text(KT / "MainActivity.kt"))

    def test_gradle_copies_the_one_file_into_the_assets(self):
        gradle = text(APP / "build.gradle.kts")
        self.assertIn("shai_persona/SHAI_PERSONA.txt", gradle)
        self.assertIn("bundleShaiPersona", gradle)
        self.assertIn('tasks.named("preBuild").configure { dependsOn(bundleShaiPersona) }', gradle)
        self.assertIn(
            'ASSET_PATH = "shai_persona/SHAI_PERSONA.txt"', text(KT / "ShaiPersona.kt"))

    def test_staging_gateway_prompt_starts_with_the_online_persona(self):
        from SYNTH_SHAI_staging_gateway.openai_chat_gateway import SYSTEM_PROMPT
        self.assertTrue(SYSTEM_PROMPT.startswith(shai_persona.load(online=True)))
        self.assertIn("144 HOLD", SYSTEM_PROMPT)  # the gateway's own rules are still there
        self.assertNotIn("work offline", SYSTEM_PROMPT)

    def test_no_other_copy_of_the_persona_anywhere(self):
        pattern = re.compile(r"You are (?:SHAI|SYNTH_SHAI)\b|helpful offline text companion|Confidence matches checking")
        skip = {PERSONA_FILE.resolve(), pathlib.Path(__file__).resolve()}
        offenders = []
        pruned = {".git", "build", ".gradle", ".kotlin", ".cxx", "__pycache__"}
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in pruned]
            for name in filenames:
                path = pathlib.Path(dirpath) / name
                if path.suffix not in {".py", ".kt", ".cpp", ".h", ".kts"} or name.startswith("test_"):
                    continue
                if path.resolve() in skip or "src/test" in path.as_posix() or not path.is_file():
                    continue
                if pattern.search(path.read_text(encoding="utf-8", errors="ignore")):
                    offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [], "persona text must live only in shai_persona/SHAI_PERSONA.txt")

    def test_scripted_linux_cli_has_no_prompt(self):
        cli = text(ROOT / "android-app" / "linux-cli" / "src" / "main" / "kotlin" / "org" / "tuuwanasavi" / "synthshai" / "LinuxOfflineChat.kt")
        self.assertNotIn("im_start", cli)
        self.assertNotIn("ShaiPersona", cli)  # deterministic lessons and scripted replies: documented, not wired
        self.assertIn("SHAI_PERSONA", text(ROOT / "docs" / "SHAI_PERSONA_AND_SPEECH.md"))


class SpeakReplyWiringTests(unittest.TestCase):
    def test_text_to_speech_class_is_used_in_exactly_one_file(self):
        users = [p.name for p in main_sources() if "TextToSpeech" in text(p)]
        self.assertEqual(users, ["ReplySpeaker.kt"])

    def test_only_reply_speech_offer_reaches_a_speech_sink_from_the_ui(self):
        main = text(KT / "MainActivity.kt")
        self.assertEqual(main.count("ReplySpeech.offer("), 0)
        self.assertEqual(main.count("ReplySpeech.offerSafely("), 1)
        self.assertNotIn("speaker.speak(", main)
        self.assertNotIn(".speak(", main)
        call = "ReplySpeech.offerSafely(shown, sourceLabel, speakOn, speaker, foreground,"
        self.assertIn(call, main)
        self.assertLess(main.index("OutputGuard.displayGuarded("), main.index(call))
        # Only generated replies are offered; registry lookups, lessons and held notices are not spoken.
        self.assertNotIn("offerSafely(reference", main)

    def test_offer_happens_only_for_an_unstopped_reply_and_before_it_is_saved(self):
        # Hope: the offer is inside "if (!stop.get()) {", so a stopped generation is never spoken. Muskegon F1: it is
        # offerSafely (a failure only means no speech), and the reply is still added and saved after it.
        main = text(KT / "MainActivity.kt")
        call = main.index("ReplySpeech.offerSafely(")
        block = main.rindex("if (!stop.get()) {", 0, call)
        self.assertLess(block, call)
        self.assertNotIn("}", main[block + len("if (!stop.get()) {"):main.index("val shown = OutputGuard.displayGuarded(response, sourceLabel)")])
        self.assertLess(call, main.index("messages.add(ChatLine(nextId++, shown.text", call))
        self.assertLess(call, main.index("saveHistory(saved, shouldClearDraft)", call))
        self.assertLess(call, main.index("} finally {", call))
        gate = text(KT / "ReplySpeech.kt")
        self.assertIn("try { outcome(shown, sourceLabel, enabled, sink, foreground, reguard) } catch (t: Throwable) {\n            if (t is VirtualMachineError) throw t\n", gate)
        self.assertIn("fun offer(shown: OutputGuard.Shown, sourceLabel: String?, enabled: Boolean, sink: SpeechSink, foreground: Boolean = true,\n              reguard: (String) -> OutputGuard.Guarded = { OutputGuard.guard(it) }): Boolean =\n        outcome(shown, sourceLabel, enabled, sink, foreground, reguard) == SpeechOutcome.SPOKEN", gate)

    def test_automatic_speech_only_in_the_foreground(self):
        # SHAI R2-F2 / 水銀 F1: decided at the moment of offer, from the lifecycle state AND the observer's paused flag.
        main = text(KT / "MainActivity.kt")
        self.assertIn("val lifecycleOwner = LocalLifecycleOwner.current", main)
        self.assertIn("import androidx.lifecycle.compose.LocalLifecycleOwner", main)
        self.assertNotIn("as? androidx.lifecycle.LifecycleOwner", main)
        self.assertIn("val foreground = ReplySpeech.mayAutoSpeak(lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED), screenPaused.get())", main)
        self.assertIn("Lifecycle.Event.ON_PAUSE, Lifecycle.Event.ON_STOP -> { screenPaused.set(true); speaker.stop() }", main)
        self.assertIn("Lifecycle.Event.ON_RESUME -> screenPaused.set(false)", main)
        gate = text(KT / "ReplySpeech.kt")
        self.assertIn("fun mayAutoSpeak(atLeastResumed: Boolean, pausedByObserver: Boolean): Boolean = atLeastResumed && !pausedByObserver", gate)
        offer = gate[gate.index("internal fun outcome("):]
        self.assertLess(offer.index("if (!foreground) return SpeechOutcome.SILENT"), offer.index("sink.speak("))

    def test_gate_guards_again_and_speaks_only_allowed_identical_text(self):
        gate = text(KT / "ReplySpeech.kt")
        self.assertEqual(gate.count("sink.speak("), 1)
        speak_at = gate.index("sink.speak(")
        for guard in ("if (!enabled) return SpeechOutcome.SILENT", "val (text, timedOut) = check(shown, sourceLabel, reguard)",
                      "if (text == null) return if (timedOut) SpeechOutcome.CHECK_TIMED_OUT else SpeechOutcome.SILENT"):
            self.assertIn(guard, gate)
            self.assertLess(gate.index(guard), speak_at)
        for check in ("shown.held", "OutputGuard.isGuardNotice(shown.text)", "val fresh = try { reguard(body) }",
                      "if (fresh.held) return null to (fresh.reason == OutputGuard.Reason.TIMEOUT)",
                      "if (fresh.text != body) return null to false",
                      'val prefix = "[Generated explanation of $sourceLabel; check against source]\\n"'):
            self.assertIn(check, gate)
        # Older speech is stopped first, even for a held reply or when the toggle is off (Pluto N1).
        offer = gate[gate.index("internal fun outcome("):]
        self.assertLess(offer.index("sink.stop()"), offer.index("if (!enabled) return SpeechOutcome.SILENT"))
        # Production always re-checks with the real guard: the injectable reguard defaults to it and the app never passes one.
        self.assertEqual(gate.count("reguard: (String) -> OutputGuard.Guarded = { OutputGuard.guard(it) }"), 4)  # check, outcome, offer, offerSafely
        self.assertNotIn("reguard", text(KT / "MainActivity.kt"))
        # Chunks are bounded and are what reaches the sink.
        self.assertRegex(gate, r"const val MAX_CHUNK = 400\n")
        self.assertIn("chunks(text).forEach { sink.speak(it) }", gate)
        self.assertIn("require(max > 0)", gate)
        self.assertIn("while (rest.length > max)", gate)

    def test_toggle_is_off_by_default_safe_to_read_and_persisted_privately(self):
        main = text(KT / "MainActivity.kt")
        self.assertIn('ReplySpeech.safeFlag { prefs.getBoolean("speak_reply", false) }', main)
        self.assertNotIn('mutableStateOf(prefs.getBoolean("speak_reply"', main)
        self.assertIn('putBoolean("speak_reply", speakOn)', main)
        self.assertIn('"Speak reply: ON"', main)
        self.assertIn('"Speak reply: OFF"', main)
        self.assertIn("catch (_: ClassCastException) { false }", text(KT / "ReplySpeech.kt"))

    def test_speech_stops_on_toggle_off_stop_clear_pause_stop_and_dispose(self):
        main = text(KT / "MainActivity.kt")
        toggle = main[main.index("speakOn = !speakOn"):main.index('Text(if (speakOn) "Speak reply: ON"')]
        self.assertIn("putBoolean(\"speak_reply\", speakOn)", toggle)
        self.assertIn("if (!speakOn) speaker.stop() else speaker.retry()", toggle)  # turning it on is the retry
        self.assertIn('Button(onClick = { stop.set(true); speaker.stop() }) { Text("Stop") }', main)
        # Round 3 (LS-111): the Clear chat steps moved unchanged into ChatGenerationViewModel.clearChat (with a busy guard).
        self.assertIn('Button(onClick = { vm.clearChat() }) { Text("Clear chat") }', main)
        clear = main[main.index("fun clearChat() {"):]
        steps = [clear.index(x) for x in ("if (busy) return", "speechNotice = null", "speaker.stop()", "messages.clear()", 'status = speechNotice ?: if (clearedOk) "Chat cleared" else "Could not clear saved chat"')]
        self.assertEqual(steps, sorted(steps))  # same order as before, with the busy guard first
        # Leaving the screen (pause or stop) stops speech; disposing the screen asks the engine to shut down (best effort).
        self.assertIn("Lifecycle.Event.ON_PAUSE, Lifecycle.Event.ON_STOP -> { screenPaused.set(true); speaker.stop() }", main)
        self.assertIn("lifecycleOwner.lifecycle.addObserver(observer)", main)
        self.assertIn("onDispose { lifecycleOwner.lifecycle.removeObserver(observer); speaker.shutdown() }", main)
        # A give-up shows its notice and the toggle's real state (OFF), so the user can retry by turning it on.
        self.assertIn('{ message -> speechNotice = message; status = message; speakOn = false; prefs.edit().putBoolean("speak_reply", false).apply() }', main)
        # The screen's signature is pinned by Lesson001TestHooksTest and must not change.
        self.assertIn("private fun ShaiOfflineScreen(lessonSaveBarrier: Lesson001SaveBarrier? = null) {", main)

    def test_speaker_fails_safe_on_every_engine_problem(self):
        spk = text(KT / "OfflineSpeaker.kt")
        self.assertIn("if (engine == null) start()", spk)  # lazy start
        self.assertIn("if (!e.setVoice(voice.name) || !VoiceChoice.confirmed(voice, e.currentVoice())) { giveUp(NO_VOICE); return }", spk)
        self.assertIn("!it.needsNetwork && it.installed", spk)
        self.assertIn("current.name == chosen.name && !current.needsNetwork && current.installed", spk)
        self.assertIn("catch (t: Throwable) {  // a misbehaving engine must not crash the app or speak", spk)
        self.assertNotIn("catch (_: Exception)", spk)  # Errors from the engine also mean no speech (only VirtualMachineError escapes)
        # SHAI R2-F1: an unconfirmed stop invalidates the engine and ATTEMPTS a shutdown (Android cannot confirm it; SHAI R3-F3).
        self.assertIn("fun stop(): Boolean", spk)
        self.assertIn("if (!ok) giveUp(STOP_FAILED)", spk)
        self.assertIn("override fun stop(): Boolean = EngineResult.accepted(tts.stop())", text(KT / "ReplySpeaker.kt"))
        self.assertIn("if (!ok) giveUp(SPEAK_FAILED)", spk)
        self.assertIn("if (mine != epoch) return", spk)  # a late init callback after shutdown says nothing
        self.assertIn("giveUp(UNAVAILABLE)", spk)
        self.assertNotIn("TextToSpeech", spk)
        self.assertNotIn("android.", spk)  # pure Kotlin, so the fake-engine JVM tests can run it
        eng = text(KT / "ReplySpeaker.kt")
        self.assertIn("isNetworkConnectionRequired", eng)
        self.assertIn("KEY_FEATURE_NOT_INSTALLED", eng)
        # Jupiter R28: every engine result is mapped by EngineResult.accepted (pinned by the JVM tests), with nothing else.
        self.assertIn("return EngineResult.accepted(tts.setVoice(v))", eng)
        self.assertIn("override fun speak(chunk: String, id: String): Boolean = EngineResult.accepted(tts.speak(chunk, TextToSpeech.QUEUE_ADD, null, id))\n", eng)
        self.assertIn("override fun stop(): Boolean = EngineResult.accepted(tts.stop())\n", eng)
        self.assertIn("fun accepted(code: Int): Boolean = code == SUCCESS\n", text(KT / "OfflineSpeaker.kt"))
        self.assertNotIn("TextToSpeech.SUCCESS", eng)
        self.assertNotIn("synthesizeToFile", eng)  # audio export is a documented plan only
        self.assertNotIn("setEngineByPackageName", eng)

    def test_init_result_goes_through_engine_result(self):
        # Round 4 (item 7): the onInit mapping mutants survived; pin the exact line.
        eng = text(KT / "ReplySpeaker.kt")
        self.assertIn("private val tts = TextToSpeech(context.applicationContext) { status -> onInit(EngineResult.accepted(status)) }", eng)
        self.assertEqual(eng.count("onInit("), 1)

    def test_a_speech_notice_survives_the_end_of_work_and_clear_chat(self):
        # Hope R3 F1 / Jupiter: the notice set during work must not be replaced by "Model ready", "Stopped" or "Chat cleared".
        main = text(KT / "MainActivity.kt")
        # Round 2 (LS-111): the notice lives in ChatGenerationViewModel (single source of truth) and the screen delegates to it.
        self.assertIn("var speechNotice by mutableStateOf<String?>(null)", main)
        self.assertIn("var speechNotice by vm::speechNotice", main)
        self.assertNotIn("var speechNotice by remember", main)
        self.assertLess(main.index("var speechNotice by vm::speechNotice"), main.index("TtsReplySpeaker(context) { message ->"))
        vm_run = main.index("fun runWork(label: String, work: suspend () -> Unit) {")  # the ViewModel's runWork
        run = main[vm_run:main.index("} finally {", vm_run)]
        self.assertLess(run.index("speechNotice = null"), run.index("scope.launch"))
        self.assertIn("status = ReplySpeech.statusAfterWork(stop.get(), speechNotice)", run)
        self.assertNotIn('status = if (stop.get()) "Stopped" else "Model ready"', main)
        self.assertIn('status = speechNotice ?: if (clearedOk) "Chat cleared" else "Could not clear saved chat"', main[main.index("fun clearChat() {"):])
        gate = text(KT / "ReplySpeech.kt")
        self.assertIn('fun statusAfterWork(stopped: Boolean, speechNotice: String?): String = speechNotice ?: if (stopped) "Stopped" else "Model ready"', gate)
        # Only fixed notices are ever assigned to speechNotice.
        assigned = re.findall(r"speechNotice = ([^;\n]+)", main)
        self.assertEqual(sorted(set(a.strip() for a in assigned)), ["ReplySpeech.noticeAfterOffer(spoken, speechNotice)", "message", "null"])
        # SHAI R4-F2: the speaker's own notice outranks the timeout notice, and the offer ends when the speaker gives up.
        self.assertIn("fun noticeAfterOffer(outcome: SpeechOutcome, current: String?): String? =\n        current ?: if (outcome == SpeechOutcome.CHECK_TIMED_OUT) CHECK_TIMED_OUT_NOTICE else null", gate)
        self.assertIn("val canSpeak: Boolean get() = true", gate)
        self.assertIn("override val canSpeak: Boolean get() = !unavailable", text(KT / "OfflineSpeaker.kt"))
        out = gate[gate.index("internal fun outcome("):]
        self.assertLess(out.index("sink.stop()"), out.index("if (!sink.canSpeak) return SpeechOutcome.SILENT"))
        self.assertLess(out.index("if (!sink.canSpeak) return SpeechOutcome.SILENT"), out.index("check(shown, sourceLabel, reguard)"))

    def test_timeout_notice_and_logging_of_swallowed_speech_errors(self):
        main = text(KT / "MainActivity.kt")
        self.assertIn('onFailure = { e -> logLocal("SPEECH-OFFER-01 " + e.javaClass.simpleName) })', main)
        self.assertIn("speechNotice = ReplySpeech.noticeAfterOffer(spoken, speechNotice)", main)
        self.assertNotIn("speechNotice = ReplySpeech.CHECK_TIMED_OUT_NOTICE", main)  # never assigned directly: it must not overwrite a notice
        self.assertEqual(main.count("android.util.Log."), 1)  # the one logcat call (RTE-17)
        self.assertNotIn("e.message", main[main.index("fun logLocal("):main.index("fun showError(")])

    def test_accuracy_note_under_the_speak_toggle(self):
        main = text(KT / "MainActivity.kt")
        toggle_end = main.index('Text(if (speakOn) "Speak reply: ON" else "Speak reply: OFF") }')
        note = main.index("Text(ReplySpeech.ACCURACY_NOTE", toggle_end)
        self.assertLess(note - toggle_end, 200)
        self.assertIn('const val ACCURACY_NOTE = "SHAI is a small offline model and can be wrong. Replies are not fact-checked. This app has no internet access. " +\n'
                      '        "SHAI is not medical advice; in an emergency, contact local emergency services."', text(KT / "ReplySpeech.kt"))
        # Static text: it is not generated and not passed through any guard or model path.
        self.assertEqual(main.count("ReplySpeech.ACCURACY_NOTE"), 1)

    def test_stop_failed_text_only_claims_an_attempt(self):
        spk = text(KT / "OfflineSpeaker.kt")
        self.assertIn('const val STOP_FAILED = "Speech did not confirm it stopped. Speak reply is now off, and the app attempted to shut the voice down. Turn Speak reply on to try again."', spk)
        doc = text(ROOT / "docs" / "SHAI_PERSONA_AND_SPEECH.md")
        self.assertNotIn("shuts the engine down (which ends its audio)", doc)

    def test_no_internet_permission_added(self):
        manifest = text(APP / "src" / "main" / "AndroidManifest.xml")
        self.assertNotIn("uses-permission", manifest)
        self.assertNotIn("INTERNET", manifest)
        self.assertNotIn("RECORD_AUDIO", manifest)
        self.assertIn("android.intent.action.TTS_SERVICE", manifest)
        self.assertIn('android:usesCleartextTraffic="false"', manifest)

    def test_source_prompts_are_budgeted_to_the_native_token_limit(self):
        # SHAI R2-F4: the source prompt is fitted to chat.cpp's 928-token prompt buffer before it is sent.
        budget = text(KT / "TokenBudget.kt")
        self.assertIn("const val PROMPT_LIMIT = 928", budget)
        self.assertIn("std::vector<llama_token> tokens(928)", text(APP / "src" / "main" / "cpp" / "chat.cpp"))
        # CI pin (Jupiter T14, Pluto, Muskegon N6): the real-tokenizer count and the hash of the frame it was measured on.
        self.assertIn("const val FRAME_TOKENS = 208\n", budget)
        self.assertIn('const val FRAME_SHA256 = "0d6cc6a2e2b4f0e08587764f88a1a96a3484eee7e63a92542135cd148d2fcd18"', budget)
        self.assertIn("cp in 0x1F000..0x1FAFF -> 30", budget)
        reader = text(KT / "SourceReader.kt")
        self.assertIn("fun fits(ex: String, note: String) = budget(frame, user(ex, note)) <= TokenBudget.PROMPT_LIMIT", reader)
        self.assertIn("if (kept.isEmpty()) throw QuestionTooLong()", reader)
        self.assertIn("Excerpt shortened to fit the phone model", reader)
        main = text(KT / "MainActivity.kt")
        self.assertIn("catch (e: SourceReader.QuestionTooLong)", main)
        self.assertLess(main.index("catch (e: SourceReader.QuestionTooLong)"), main.index("showError(ErrorReport.forSource(e), e)"))
        self.assertTrue((APP / "src" / "test" / "resources" / "token_budget_questions.tsv").is_file())

    def test_android_ci_runs_when_the_persona_changes(self):
        # Pluto N7: the persona is bundled into the app, so the Android workflows must run when it changes.
        wf = ROOT / ".github" / "workflows"
        for name in ("android-v01-debug.yml", "shai-linux-android-build.yml", "android-v022-emulator-smoke.yml"):
            body = text(wf / name)
            with self.subTest(name):
                self.assertEqual(body.count("- 'shai_persona/**'"), body.count("- 'android-app/**'"))

    def test_output_guard_and_registry_are_untouched_by_this_feature(self):
        # The persona and speech code only call OutputGuard; they must not redefine or relax it.
        for name in ("ReplySpeech.kt", "ReplySpeaker.kt", "OfflineSpeaker.kt", "ShaiPersona.kt", "TokenBudget.kt"):
            body = text(KT / name)
            self.assertNotIn("object OutputGuard", body)
            self.assertNotIn("Rule(", body)


if __name__ == "__main__":
    unittest.main()
