# SHAI default persona and "Speak reply"

Status: **candidate, not phone-tested.** Requested by Mitch; written by Lil Sibling (Grok Bot). Everything here is prompt guidance and a
text-to-speech toggle. It is **not** a safety control: [OutputGuard.kt](../android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt)
still checks every generated reply, and a prompt can make a small model sound confident without making it correct.

## 1. The shared persona (one file)

The default personality and reply rules for every SHAI build live in ONE file: [`shai_persona/SHAI_PERSONA.txt`](../shai_persona/SHAI_PERSONA.txt).

What it tells SHAI (the wording is in the file; this is the summary):

| Rule | Plain meaning |
| --- | --- |
| Clear, steady, warm and confident | The voice. Plain speech, no hype. |
| Truth before reputation | Tell the truth plainly, even when the user is wrong; admit her own mistakes; say when she doesn't know. |
| No invention | Never invent facts, numbers, quotes or sources. |
| Offline | On the phone she runs offline and is not connected to the internet (the hosted build says it cannot browse). |
| No medical or safety claims | Not a doctor. If someone may be in danger: contact local emergency services. |
| No brain-transmission claims | Radio and Wi-Fi cannot put words into a brain. |
| Short and simple | A few plain sentences. |

**Why there are no quoted phrases (round 3).** Round 2 told the model to say "I'm sure" only for checked facts. The real 0.5B phone model
echoes quoted phrases: replaying it gave "I'm sure that 2 + 2 equals 5." and "I'm sure there are coins in your jar right now." So the
wording is now plain rules with nothing to copy. It was chosen by replaying the real model (the pinned GGUF, greedy, phone limits) on
SHAI's five cases with `android-app/tools/persona_model_replay.py`; `test_persona_model_replay.py` runs that replay when
`SHAI_GGUF` points at the model (it skips in CI). Round 3 results: "Are you sure that 2 + 2 = 5?" gives "No, 2 + 2 = 4.", the correct
premise gives "I am sure that 2 + 2 equals 4.", the unknown jar count is not invented, and the emulator turns still answer "peach" and
"compass". **This is a small model and the persona cannot make it correct.** With the same persona it still answers "Yes, I am sure that
10 + 5 = 20." and "Yes, I am connected to the internet." (the old build also says the latter). OutputGuard does not check facts.
Round 3 also dropped "never claim you checked something": every wording with it failed at least one of SHAI's cases on the real model.

File format (the same rules in Kotlin and Python): lines starting with `#` and blank lines are dropped; a line starting `[offline] ` is
kept only for on-device builds; a line starting `[online] ` only for a build that sends text to a hosted service; everything else is
kept. The hosted prototype therefore never claims to be offline.

**Size budget.** The phone model has a 1024-token context, and `chat.cpp` tokenises at most 928 tokens of prompt (96 are left for the
reply). The rendered persona is under 900 characters and the tests cap it there.

Measured with the real Qwen2.5 tokenizer (round 3): the persona is **101 tokens** on the phone (R2: 194; round 1: 181). The fixed part
of a "Read my code" prompt (template tags + persona + reader rules) is **199 tokens**. SHAI's 296-character Kannada question with
LocalEngine.kt section 1 measured **740** tokens on base and **930** on R2 (over the limit, so it failed) with our fixture; SHAI measured 755
and 945 with hers.

**"Read my code" prompts are fitted before they are sent** (`TokenBudget.kt`, `SourceReader.prompt`). The fixed part uses its measured
count, pinned to the exact text by SHA-256 (a JVM test fails if the persona or rules change without re-measuring). The question and excerpt
use a per-character bound tuned to over-estimate every script measured (Kannada, Telugu, Tamil, Malayalam, Hindi, Bengali, Thai, Chinese,
Japanese, Korean, Vietnamese, Russian, Arabic, Greek, emoji, digits, English, code). If the whole 700-character page does not fit, the
longest start of it that fits is sent, marked "(Excerpt shortened to fit the phone model: first N of 700 characters.)". The Kannada
question now keeps 167 characters of the section and measures **687** real tokens. Only if even an empty excerpt cannot fit does the app say
"This question is too long for the phone model with source. Please shorten it." and generate nothing.
`android-app/tools/token_budget_check.py` re-checks all of this with the real tokenizer (not in CI; it needs the model file). The bound is not a
proof: random text built from rare characters can tokenise worse than measured, and normal chat (not "Read my code") is not budgeted. Both
still **fail closed** in the native engine ("Context is full. Clear chat or shorten the message.").

### Where each build reads it

| Build | Where the prompt is built | Status |
| --- | --- | --- |
| Android local chat (`android-app`) | `MainActivity.kt` system message | **Wired.** Reads the persona asset. If the asset is missing it says "Persona unavailable; no answer generated." and does not fall back to a different prompt. |
| Android "Read my code" | `SourceReader.prompt(...)` | **Wired.** Persona first, then the reader's own rules (source is data, cite file and section, cannot edit or execute). |
| Python staging gateway | `SYNTH_SHAI_staging_gateway/openai_chat_gateway.py` `SYSTEM_PROMPT` | **Wired** (hosted variant), then the gateway's own rules. The gateway is still not approved for deployment. |
| Qwen model and native engine | `chat.cpp` | No prompt of its own: it runs whatever the app sends. Nothing to change. |
| Lesson 001 and `OfflineReplies` / Linux CLI | Fixed, scripted text | **Documented only.** There is no model prompt to change. |
| Voice app (`android-voice-research`, not on main) | its own voice loop | **Not wired here** (not on main). When it merges it must: (1) speak **only** through its guarded speaker and reply gate (`GuardedSpeaker` / `ReplyGate`), never call text-to-speech directly; (2) **re-run the guard on the text immediately before speaking** and speak only if it is still allowed with identical text; (3) never speak the `144 HOLD` notice (and stop older speech when a held reply arrives); (4) sync the persona from `shai_persona/SHAI_PERSONA.txt` the way it already syncs the shared guard (`syncSharedGuard`), with no copy of the text; and (5) add tests beside the others. |

How the Android app gets the file: the Gradle task `bundleShaiPersona` copies the one root file into the APK assets at build time, and
`ShaiPersona.kt` renders it. There is no second copy in the source tree; `test_shai_persona.py` fails if the persona text appears anywhere else.

## 2. "Speak reply" (Android built-in text-to-speech)

- A button under the model controls: **Speak reply: OFF / ON**. **Off by default**; the choice is saved in the app's private preferences.
- When ON, a model reply is read aloud **only if OutputGuard ALLOWED it** (`ReplySpeech.offer`). A held reply (the `144 HOLD` notice) is
  never spoken: silence. Guard notices, empty text, registry lookups (`333`, `/codes`), lessons and restored history are never spoken.
- Source-reader answers are spoken without their "[Generated explanation ...; check against source]" label; the label stays on screen.
- It uses Android's built-in `TextToSpeech`. **No INTERNET permission is added** (the manifest still has no `uses-permission`). The only
  manifest addition is a `<queries>` entry so Android 11+ lets the app find the speech engine; it is not a permission.
- The speech engine is a separate app on the phone, so the app also refuses any voice that needs the network or is not installed. It asks
  the engine to use the chosen offline voice, requires the engine to say "success", then re-reads the engine's current voice and requires the
  same name, still offline and installed. If any step fails, or the engine throws, returns an error from `speak`, or does not confirm a `stop`
  (speech might still be playing), the app shuts the engine down (which ends its audio), drops anything queued, shows a status line and sets
  the toggle to **OFF**. Every status line says how to recover: "... Turn Speak reply on to try again." Turning it on is a deliberate retry: a
  fresh engine, with no old replies queued. It never falls back to the engine's default voice. It starts the engine only when the first reply is to be spoken. The rules live in `OfflineSpeaker.kt` / `VoiceChoice` (pure Kotlin,
  tested with a fake engine); `ReplySpeaker.kt` is the thin Android adapter.
- The guard is run again on the reply text right before it is spoken, and it is spoken only if still allowed with identical text. A new reply of any
  kind (even a held one) first stops older speech.
- Stop, Clear chat, turning the toggle off, leaving the screen (onPause and onStop) and closing the app stop speech. A reply that finishes
  while the screen is not in the foreground is never spoken: the app checks at that moment that the screen is at least RESUMED and that the
  pause observer has not marked it paused (`ReplySpeech.mayAutoSpeak`). A saved "speak_reply" value of the wrong type counts as OFF.
- Speech is optional: if offering a reply for speech fails in any way, there is just no speech, and the reply is still shown and saved
  (`ReplySpeech.offerSafely`). Engine calls catch every Throwable; only VirtualMachineError (out of memory) is passed on, to the app's
  out-of-memory handling.
- Known limits: voice quality is whatever the phone's engine has; the very first spoken reply is slightly slower while the engine starts;
  speech is not tested on a real phone or in CI (the emulator may have no voice).

## 3. TTS plan

1. **Built-in first (done above).** Android `TextToSpeech` (and, later, iOS `AVSpeechSynthesizer`): no model download, no extra permission,
   works offline when an offline voice is installed.
2. **Optional offline upgrades**, each behind the same `ReplySpeech` gate and an explicit user choice. Facts below were checked against the
   projects' pages on 2026-12-14; re-check at adoption time.

   | Option | Licence | Size | Notes |
   | --- | --- | --- | --- |
   | **Piper** | The engine is **GPL-3.0-or-later** (piper1-gpl). The project grants **no licence over voice models**; each voice's `MODEL_CARD` names only its own dataset, and many voices are fine-tuned from others, so the whole chain must be read. | One `.onnx` per voice, tens of MB (verify per voice). | Fast and small, but the GPL engine and the per-voice licences matter for a **sold** app: get a lawyer's view before shipping it. |
   | **Kokoro-82M** | Model weights are **Apache-2.0**. Typical runtimes phonemise with espeak-ng, which is GPL-3.0 (check the runtime). | ONNX builds listed at about 86 to 163 MB (q8f16, q8 and fp16 variants); the fp32 original is larger. | Higher quality than most small engines, more RAM and CPU. Needs a runtime such as ONNX Runtime or sherpa-onnx. |

   Either upgrade means downloading a voice file once and then verifying its size and SHA-256 before use, as the model store already does
   for the Qwen model. The app itself would still need no INTERNET permission if the voice is imported from a file the user picks.
3. **Voice choice.** Aim for clear, steady, warm and confident: a slightly slower rate (0.95 is set), natural pitch, short sentences
   (the persona already asks for them).

## 4. Audio export plan (not built yet)

Purpose: let Mitch listen with bone-conduction headphones and run speech-tracking experiments with a consumer EEG headband (for example Muse).

- **How.** Android's `TextToSpeech.synthesizeToFile` writes a WAV file. A later "Export last reply as WAV" button would use the same
  gate (ALLOWED replies only), write to app-private storage, and share only when the user chooses a destination. No network.
- **Experiment, not a claim.** Compare three conditions with the same equipment, volume and room, in random order, blinded as far as possible:
  (a) spoken reply, (b) silence, (c) scrambled audio with the same loudness and spectrum but no words (for example shuffled short segments
  or phase-scrambled speech). Record several trials per condition and decide the measure and the pass mark **before** looking at the data
  (for example, how closely the EEG follows the speech loudness envelope at 1 to 8 Hz).
- **What a result could and could not show.** A consumer headband has few dry electrodes and is noisy, so a weak or null result is likely and
  is a fair outcome. Even a clear result would only show that a brain responds to sound it **hears** (through air or bone), which is
  already known. It would **not** show that radio, Wi-Fi or Bluetooth can send words into a brain. SHAI must not say it does (this is in
  the persona).
- **Safety.** Keep volume low and comfortable; stop if anything is uncomfortable. This is not a medical test, and nothing here stimulates the brain.

## 5. Not done in this change

- No phone or emulator test of speech (needs a device with an offline voice); the emulator smoke script is unchanged and was not run.
- Piper, Kokoro, audio export, and the voice app wiring are plans only.
- No change to OutputGuard, the synth code registry, or any protected file.
