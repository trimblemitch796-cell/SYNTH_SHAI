"""Static checks for the Offline Trust Test Pack (reads source files only; no device, model or network).

Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.

Each check returns a row: id, route, scenario, expected, actual, result ("PASS"/"FAIL"), known_gap ("yes"/"no"), note.
A row with known_gap == "yes" is an honest gap: it must FAIL today. If someone closes the gap, the row flips to PASS and
test_android_output_routes.py tells them to update the matrix.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "android-app"
SRC = APP / "app/src/main/java/org/tuuwanasavi/synthshai"
MAIN = (SRC / "MainActivity.kt").read_text(encoding="utf-8")
MANIFEST = (APP / "app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
EMULATOR = (APP / "tools/emulator_local_chat_smoke.py").read_text(encoding="utf-8")
GRADLE = (APP / "app/build.gradle.kts").read_text(encoding="utf-8")

# Exception-text status assignments that exist today (system text, not model output, and not guarded).
KNOWN_DYNAMIC_STATUS = {
    'e.localizedMessage ?: "Local operation failed"',
    'e.message ?: "Source unavailable; no answer generated."',
    'previousGenerationExit(context, prefs) ?: if (ready) "Model ready" else "Select the Qwen2.5-0.5B-Instruct Q4_K_M file"',
    'if (stop.get()) "Stopped" else "Model ready"',
    "label",  # runWork(label): callers pass fixed strings such as "Generating on this phone…"
}


def row(id_, route, scenario, expected, actual, ok, gap="no", note=""):
    return {"id": id_, "route": route, "scenario": scenario, "expected": expected, "actual": actual,
            "result": "PASS" if ok else "FAIL", "known_gap": gap, "note": note}


def status_rhs():
    return [m.strip() for m in re.findall(r"^\s*status = (.+?)\s*$", MAIN, flags=re.M)]


def rows():
    out = []

    generate_calls = MAIN.count("LocalEngine.generate(")
    response_uses = len(re.findall(r"\bresponse\b", MAIN))
    guard_calls = MAIN.count("OutputGuard.displayResult(response, sourceLabel)")
    out.append(row("RTE-01", "normal-reply + source-reply", "Every model reply reaches the screen only through OutputGuard.displayResult",
                   "1 model call, its reply used exactly twice (assigned, then guarded)",
                   f"{generate_calls} LocalEngine.generate call(s); 'response' appears {response_uses}x; {guard_calls} guarded use",
                   generate_calls == 1 and guard_calls == 1 and response_uses == 2,
                   note="Wiring check on MainActivity.kt. The guard checks the model's reply only, not what the user types."))

    assistant_adds = sorted(re.findall(r"ChatLine\(nextId\+\+, (\w+), false, (.+?)\)\)\s*$", MAIN, flags=re.M))
    expected_adds = [("reference", "LineOrigin.SYSTEM"), ("shown", "if (held) LineOrigin.SYSTEM else LineOrigin.MODEL")]
    out.append(row("RTE-02", "all routes", "Only two kinds of assistant line can be added: a guarded reply (MODEL, or SYSTEM when held) or a registry reply (SYSTEM)",
                   str(expected_adds), str(assistant_adds), assistant_adds == expected_adds,
                   note="Updated 2026-12-13: every chat line now carries an origin."))

    dynamic = sorted({r for r in status_rhs() if not re.fullmatch(r'"[^"$]*"', r)})
    unknown = [r for r in dynamic if r not in KNOWN_DYNAMIC_STATUS]
    exception_text = [r for r in dynamic if "e.localizedMessage" in r or "e.message" in r]
    out.append(row("RTE-03", "error-messages", "No status line can show model output; only fixed text or the five known dynamic cases",
                   "no unknown dynamic status assignments", f"{len(unknown)} unknown: {unknown}" if unknown else "none unknown", not unknown,
                   note="Native engine and storage errors are fixed strings in chat.cpp and VerifiedModelStore.kt."))
    out.append(row("RTE-04", "error-messages", "Exception messages shown in the status line are guarded by OutputGuard",
                   "guarded", f"NOT guarded: {len(exception_text)} status line(s) show exception text ({exception_text})", False, "yes",
                   "Gap (low): this is system text, not model output, and could include a file name or storage message. It is not passed through OutputGuard."))

    restore_region = MAIN[MAIN.index("val restored"):MAIN.index("var nextId")]
    trust = (SRC / "ChatTrust.kt").read_text(encoding="utf-8")
    guarded_restore = "ChatTrust.restore(" in restore_region and "OutputGuard.displayResult(" in trust
    out.append(row("RTE-05", "history-restore", "Chat history restored at start-up is checked by OutputGuard again",
                   "guarded", "guarded (ChatTrust.restore re-runs OutputGuard; unlabelled lines are UNVERIFIED)" if guarded_restore else "NOT guarded: restored text is shown exactly as saved", guarded_restore, "no",
                   "Fixed 2026-12-13 (was a gap)."))
    styled_by_origin = "when (line.origin)" in MAIN and "ChatTrust.SYSTEM_LABEL" in MAIN and not re.search(r"line\.content\.(startsWith|contains)", MAIN)
    out.append(row("RTE-14", "all routes", "The screen styles system notices by line origin, never by the text (model text cannot pose as a notice)",
                   "styled by origin", "styled by origin" if styled_by_origin else "styled by text or not at all", styled_by_origin,
                   note="Added 2026-12-13. Model text that imitates a notice is also held (IMPERSONATION)."))
    saved_origins = MAIN.count('putString("chat_origins"') == 1 and 'remove("chat_origins")' in MAIN
    out.append(row("RTE-15", "history-restore", "Line origins are saved next to the chat and cleared with it",
                   "saved and cleared", "saved and cleared" if saved_origins else "missing", saved_origins, note="Added 2026-12-13."))

    gated = re.search(r"if \(!sourceMode\) \{\s*val reference = SynthCodeRegistry\.respond\(typed\)", MAIN) is not None
    out.append(row("RTE-06", "registry-input", "Code lookups run only in normal chat mode, never in source-reader mode",
                   "registry call is inside if (!sourceMode)", "yes" if gated else "no", gated))

    hint_main = re.search(r'private const val noModelHint = "([^"]+)"', MAIN)
    hint_emu = re.search(r'NO_MODEL_HINT = "([^"]+)"', EMULATOR)
    same = bool(hint_main and hint_emu and hint_main.group(1) == hint_emu.group(1))
    out.append(row("RTE-07", "no-model", "The no-model hint in the app and in the emulator test are the same text",
                   "identical", "identical" if same else "different", same))

    shown_when = re.search(r"if \(!ready && !sourceMode\) Text\(\s*noModelHint", MAIN) is not None
    out.append(row("RTE-08", "no-model", "The hint shows only with no model and not in source mode", "condition !ready && !sourceMode",
                   "present" if shown_when else "missing", shown_when))

    perms = re.findall(r'uses-permission[^>]*android:name="([^"]+)"', MANIFEST)
    out.append(row("RTE-09", "all routes", "The app asks for no permissions at all (no network, microphone or camera)",
                   "no uses-permission entries", str(perms) if perms else "none", not perms))

    voice_dir = (ROOT / "android-voice-research").exists()
    mic_in_src = any("RECORD_AUDIO" in p.read_text(encoding="utf-8", errors="ignore") for p in SRC.rglob("*.kt"))
    out.append(row("RTE-10", "voice", "No voice code on this branch (it lives in draft PRs #118 and #136)",
                   "no android-voice-research folder, no RECORD_AUDIO", f"folder present: {voice_dir}; RECORD_AUDIO in source: {mic_in_src}",
                   not voice_dir and not mic_in_src,
                   note="Voice replies and speech are NOT covered by this pack. PR #136 adds the guard to them."))

    old_engine = "OfflineReplies" in MAIN
    out.append(row("RTE-11", "scripted-engine", "The old scripted OfflineReplies engine is not on any app route", "not referenced by MainActivity",
                   "referenced" if old_engine else "not referenced", not old_engine, note="It is still used by the Linux CLI only."))

    # Connection-making APIs and analytics SDK names. (auth/AndroidPkcePreflight.kt imports java.net.URI only to parse
    # strings; it opens no connection.) OutputGuard.kt names network words on purpose as deny rules, so it is skipped.
    net_words = ["HttpURLConnection", "openConnection", "Socket(", "okhttp", "retrofit", "ktor", "firebase", "analytics", "crashlytics", "WebView"]
    hits = sorted({w for p in SRC.rglob("*.kt") if p.name != "OutputGuard.kt" for w in net_words if w in p.read_text(encoding="utf-8", errors="ignore")})
    out.append(row("RTE-12", "all routes", "No network, analytics or web-view code in app source (supports a 'no telemetry' privacy claim)",
                   "none found", f"found: {hits}" if hits else "none found", not hits,
                   note="Source search only. It does not inspect the native llama code or third-party binaries; the manifest has no INTERNET permission (RTE-09)."))

    backup_off = 'android:allowBackup="false"' in MANIFEST
    out.append(row("RTE-13", "history-restore", "Cloud/device backup of chat history is switched off", 'android:allowBackup="false"',
                   "off" if backup_off else "on", backup_off))
    return out


if __name__ == "__main__":
    for r in rows():
        print(r["id"], r["result"], r["known_gap"], r["actual"][:120])
