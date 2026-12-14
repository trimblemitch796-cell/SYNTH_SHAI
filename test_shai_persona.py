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
            "I'm sure", "I think", "I don't know",            # confidence matches verification
            "Never invent numbers, quotes, sources",           # no invention
            "check this",                                      # unverified figures
            "Truth before reputation", "correct your own mistakes", "correct the user kindly",
            "You cannot check facts: never say you checked or verified something",
            "work offline", "no internet", "Never say you browsed",
            "not a doctor", "no diagnosis", "emergency services",  # no medical or safety claims
            "Radio and Wi-Fi cannot put words into a brain", "Never claim you can send thoughts",
            "short and beginner-friendly",
            "clear, steady, warm and confident",
        ):
            with self.subTest(needle):
                self.assertIn(needle, p)

    def test_persona_never_promises_evidence_or_claims_to_check(self):
        for online in (False, True):
            p = shai_persona.load(online=online)
            self.assertNotIn("with your evidence", p)
            self.assertIn("never say you checked or verified", p)

    def test_online_render_never_claims_offline_and_keeps_core_rules(self):
        p = shai_persona.load(online=True)
        self.assertNotIn("work offline", p)
        self.assertNotIn("no internet", p)
        self.assertIn("no browsing", p)
        for needle in ("I'm sure", "check this", "Truth before reputation", "not a doctor", "put words into a brain"):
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
        self.assertEqual(main.count("ReplySpeech.offer("), 1)
        self.assertNotIn("speaker.speak(", main)
        self.assertNotIn(".speak(", main)
        self.assertLess(main.index("OutputGuard.displayGuarded("), main.index("ReplySpeech.offer("))
        self.assertIn("ReplySpeech.offer(shown, sourceLabel, speakOn, speaker)", main)
        # Only generated replies are offered; registry lookups, lessons and held notices are not spoken.
        self.assertNotIn("ReplySpeech.offer(reference", main)

    def test_gate_guards_again_and_speaks_only_allowed_identical_text(self):
        gate = text(KT / "ReplySpeech.kt")
        self.assertEqual(gate.count("sink.speak("), 1)
        speak_at = gate.index("sink.speak(")
        for guard in ("if (!enabled) return false", "speakable(shown, sourceLabel) ?: return false"):
            self.assertIn(guard, gate)
            self.assertLess(gate.index(guard), speak_at)
        for check in ("shown.held", "OutputGuard.isGuardNotice(shown.text)", "OutputGuard.guard(body)",
                      "if (fresh.held || fresh.text != body) return null",
                      'val prefix = "[Generated explanation of $sourceLabel; check against source]\\n"'):
            self.assertIn(check, gate)
        # Older speech is stopped first, even for a held reply or when the toggle is off (Pluto N1).
        offer = gate[gate.index("fun offer("):]
        self.assertLess(offer.index("sink.stop()"), offer.index("if (!enabled) return false"))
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
        self.assertIn("if (!speakOn) speaker.stop()", toggle)
        self.assertIn('Button(onClick = { stop.set(true); speaker.stop() }) { Text("Stop") }', main)
        self.assertIn("Button(onClick = { speaker.stop(); messages.clear()", main)
        # Leaving the screen (pause or stop) stops speech; disposing the screen shuts the engine down.
        self.assertIn("androidx.lifecycle.Lifecycle.Event.ON_PAUSE || event == androidx.lifecycle.Lifecycle.Event.ON_STOP) speaker.stop()", main)
        self.assertIn("owner?.lifecycle?.addObserver(observer)", main)
        self.assertIn("onDispose { owner?.lifecycle?.removeObserver(observer); speaker.shutdown() }", main)
        # The screen's signature is pinned by Lesson001TestHooksTest and must not change.
        self.assertIn("private fun ShaiOfflineScreen(lessonSaveBarrier: Lesson001SaveBarrier? = null) {", main)

    def test_speaker_fails_safe_on_every_engine_problem(self):
        spk = text(KT / "OfflineSpeaker.kt")
        self.assertIn("if (engine == null) start()", spk)  # lazy start
        self.assertIn("if (!e.setVoice(voice.name) || !VoiceChoice.confirmed(voice, e.currentVoice())) { giveUp(NO_VOICE); return }", spk)
        self.assertIn("!it.needsNetwork && it.installed", spk)
        self.assertIn("current.name == chosen.name && !current.needsNetwork && current.installed", spk)
        self.assertIn("catch (_: Exception) {  // a misbehaving engine must not crash the app or speak", spk)
        self.assertIn("if (!ok) giveUp(SPEAK_FAILED)", spk)
        self.assertIn("if (mine != epoch) return", spk)  # a late init callback after shutdown says nothing
        self.assertIn("giveUp(UNAVAILABLE)", spk)
        self.assertNotIn("TextToSpeech", spk)
        self.assertNotIn("android.", spk)  # pure Kotlin, so the fake-engine JVM tests can run it
        eng = text(KT / "ReplySpeaker.kt")
        self.assertIn("isNetworkConnectionRequired", eng)
        self.assertIn("KEY_FEATURE_NOT_INSTALLED", eng)
        self.assertIn("tts.setVoice(v) == TextToSpeech.SUCCESS", eng)
        self.assertIn("tts.speak(chunk, TextToSpeech.QUEUE_ADD, null, id) == TextToSpeech.SUCCESS", eng)
        self.assertNotIn("synthesizeToFile", eng)  # audio export is a documented plan only
        self.assertNotIn("setEngineByPackageName", eng)

    def test_no_internet_permission_added(self):
        manifest = text(APP / "src" / "main" / "AndroidManifest.xml")
        self.assertNotIn("uses-permission", manifest)
        self.assertNotIn("INTERNET", manifest)
        self.assertNotIn("RECORD_AUDIO", manifest)
        self.assertIn("android.intent.action.TTS_SERVICE", manifest)
        self.assertIn('android:usesCleartextTraffic="false"', manifest)

    def test_output_guard_and_registry_are_untouched_by_this_feature(self):
        # The persona and speech code only call OutputGuard; they must not redefine or relax it.
        for name in ("ReplySpeech.kt", "ReplySpeaker.kt", "OfflineSpeaker.kt", "ShaiPersona.kt"):
            body = text(KT / name)
            self.assertNotIn("object OutputGuard", body)
            self.assertNotIn("Rule(", body)


if __name__ == "__main__":
    unittest.main()
