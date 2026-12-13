# Voice output guard (0.9.1) — research, 144 HOLD remains

Written by Lil Sibling (Grok Bot) for Mitch.

## What changed

Before 0.9.1, a Qwen reply in this voice app was shown after only a human glance, and the human then tapped **Approve displayed reply** to have it spoken. Nothing checked the text itself. Now every reply goes through the same deterministic output guard as the text-chat app (android-app 0.3.6):

| Where | What happens |
|---|---|
| Model reply arrives (`MainActivity.runModel`) | `ReplyGate.decide(reply)`. Held: only the 144 HOLD notice is shown, the raw text is dropped, and the turn is cleared so there is nothing to approve. Allowed: the (trimmed) reply is shown and stored for your review. |
| Fixed 2 + 2 model test | Same check before display (it is never spoken). |
| You tap **Approve displayed reply** | The text is checked again before text-to-speech starts. Held: nothing is spoken. |
| The speech call itself | `GuardedSpeaker` is the only code that calls the speech engine, and it re-checks the exact string first. |
| VoiceLoop `speak` callback | Checked too (that path is not reachable from the screen today). |

**A held reply is never spoken, and the notice is not spoken either.** Choosing silence is the safest and simplest option: the notice is on screen, it adds no extra audio path, and a spoken notice would need its own text-to-speech start-up. Any failure inside the guard counts as held.

## One copy of the rules

`OutputGuard.kt` and `OutputGuardTest.kt` here are exact copies of `android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt` and its test (from main at 0.3.6, commit 5ff8d9e). The two apps are separate Gradle projects, so they cannot share one source file without a build change. To stop the rules drifting apart, `test_voice_output_guard_parity.py` (repository root) fails if the two copies differ once both exist in the same checkout. If you change a rule, change it in android-app, run its tests, then copy both files here. The full description of the rule categories is in `android-app/OUTPUT_GUARD_036.md`.

## What it still does NOT do

- It is a keyword/pattern guard, **not full content safety**. Paraphrases, Vietnamese and other languages, and spaced-out letters can pass.
- It **over-holds** harmless replies (for example safety advice mentioning passwords).
- It checks only the model's reply. The recognised transcript and typed text are not checked by the guard; the human transcript review remains the only check on input.
- It does not make answers correct, and it does not authorise anything. There is still no action executor.
- It has not been tried on a physical phone, and no audio or emulator test of the held path has been run. A unit test proves held text never reaches the speech engine, using a fake engine.
- Voice builds still have the `RECORD_AUDIO` permission and no INTERNET or camera permission. 144 HOLD is unchanged.

## Tests

`ReplyGateTest` (12 tests): allowed reply is shown and speakable; held reply shows only the notice; empty/null/oversized are held; a guard that throws (including StackOverflowError and OutOfMemoryError) holds the reply; an allowed reply reaches the speech engine; held replies never reach it; a failing guard speaks nothing; speech-engine failure is reported; the spoken string is the checked string; the fixed built-in speech texts pass; a held reply leaves nothing to approve; the panel never shows raw held text. `OutputGuardTest` (26 tests) is the copied rule suite.
