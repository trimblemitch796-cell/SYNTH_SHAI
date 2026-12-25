#!/usr/bin/env python3
"""Real local-Qwen smoke test on a DISPOSABLE, already-booted Android emulator.

Usage: python3 emulator_local_chat_smoke.py /path/to/verified/qwen.gguf
Requires the installed debuggable x86_64 local-chat APK and adb on PATH.
This clears only this test package, then seeds app-private GGUF and preferences
with run-as. It tests actual inference/UI/persistence, NOT SAF selection, model
import/copy, or phone/ARM compatibility. No behavior mocks or scripted replies.
The fixture URI is deliberately unreadable: inference must use the verified
private model. No chats/replies are seeded. Airplane mode is turned ON before the app is first launched (so every
no-model step, including Lesson 001, runs offline), re-checked before and after the lesson, and the emulator's original
airplane/Wi-Fi/mobile-data state is restored when the script ends (pass or fail).
"""
import argparse
import base64
import hashlib
import re
import struct
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

APP = "org.tuuwanasavi.synthshai.localchat.sourcereader"
ACTIVITY = APP + "/org.tuuwanasavi.synthshai.MainActivity"
SIZE = 491400032
SHA256 = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
PRIVATE_MODEL = "no_backup/verified-model/qwen-verified.gguf"
PREFS = "shared_prefs/local_model.xml"
FIRST = "Mira has a compass and a peach Which item can Mira eat Answer with one word"
SECOND = "Which item could help her find north Answer with one word"
DRAFT = "Unsent draft survives restart"
NO_MODEL_HINT = "No model loaded yet. You can look up codes like /codes or 333 now; select a GGUF to chat."


def adb(*args, timeout=35):
    return subprocess.check_output(["adb", *args], text=True, timeout=timeout).strip()


def private_command(command, *, input_file=None, data=None, timeout=180):
    # One remote command string: quote sh -c so redirection runs under run-as.
    quoted = "'" + command.replace("'", "'\\''") + "'"
    args = ["adb", "exec-in", f"run-as {APP} sh -c {quoted}"]
    if input_file is not None:
        with open(input_file, "rb") as stream:
            subprocess.run(args, stdin=stream, check=True, timeout=timeout)
    else:
        subprocess.run(args, input=data, check=True, timeout=timeout)


def hierarchy():
    error = None
    for _ in range(4):
        try:
            adb("shell", "uiautomator", "dump", "/sdcard/shai-local-window.xml")
            return ET.fromstring(adb("exec-out", "cat", "/sdcard/shai-local-window.xml"))
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ET.ParseError) as exc:
            error = exc
            time.sleep(0.5)
    raise AssertionError(f"UI hierarchy unavailable: {error}")


def nodes(root):
    return [n for n in root.iter("node") if n.get("package") == APP]


def label(node):
    return (node.get("text", "") or node.get("content-desc", "")).strip()


def control(root, text):
    parents = {child: parent for parent in root.iter() for child in parent}
    found = [n for n in nodes(root) if label(n) == text]
    if not found:
        raise AssertionError(f"Missing UI control {text!r}")
    original = node = found[-1]
    while True:
        if node.get("class") == "android.widget.Button" or node.get("clickable") == "true":
            return node
        parent = parents.get(node)
        if parent is None or parent.tag != "node" or parent.get("package") != APP:
            return original
        node = parent


def field(root):
    found = [n for n in nodes(root) if n.get("class") == "android.widget.EditText"]
    if len(found) != 1:
        raise AssertionError(f"Expected one message field, found {len(found)}")
    return found[0]


def tap(node):
    points = [int(x) for x in re.findall(r"-?\d+", node.get("bounds", ""))]
    assert len(points) == 4, "Control has no bounds"
    adb("shell", "input", "tap", str((points[0] + points[2]) // 2), str((points[1] + points[3]) // 2))


def wait_ui(predicate, description, seconds=40):
    end = time.monotonic() + seconds
    last = []
    while time.monotonic() < end:
        root = hierarchy()
        last = [label(n) for n in nodes(root) if label(n)]
        if predicate(root):
            print("UI PASS:", description, flush=True)
            return root
        time.sleep(0.5)
    raise AssertionError(f"Timed out: {description}; visible={last[-12:]!r}")


def has_text(root, text):
    return any(label(n) == text for n in nodes(root))


# EMU-06 follow-up (Muskegon): airplane mode BEFORE the lesson. The smoke used to switch airplane mode on only after the
# no-model lookup and Lesson 001 steps, so the lesson ran on whatever network the emulator had.
NETWORK_SETTINGS = (("airplane_mode_on", "airplane"), ("wifi_on", "wifi"), ("mobile_data", "data"))
_network_before = None


def airplane_mode_setting():
    return adb("shell", "settings", "get", "global", "airplane_mode_on")


def require_airplane_mode(when):
    value = airplane_mode_setting()
    if value != "1":
        raise AssertionError(f"Airplane mode is not on {when} (airplane_mode_on={value!r}): the offline check would not be offline")


def remember_network_state():
    """Record the emulator's airplane/Wi-Fi/mobile-data settings once, before they are changed, for restore_network_state()."""
    global _network_before
    if _network_before is None:
        _network_before = {name: adb("shell", "settings", "get", "global", name) for name, _ in NETWORK_SETTINGS}
    return _network_before


def enter_airplane_mode():
    adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
    adb("shell", "svc", "wifi", "disable")
    adb("shell", "svc", "data", "disable")
    require_airplane_mode("after enabling it")


def restore_network_state():
    """Best effort, runs on every exit: put airplane mode, Wi-Fi and mobile data back as they were before the smoke.
    A setting that could not be read at the start (anything but 0 or 1) is left alone. Never hides the original failure."""
    before = _network_before
    if not before:
        return
    try:
        if before.get("airplane_mode_on") == "0":
            adb("shell", "cmd", "connectivity", "airplane-mode", "disable")
        if before.get("wifi_on") == "1":
            adb("shell", "svc", "wifi", "enable")
        if before.get("mobile_data") == "1":
            adb("shell", "svc", "data", "enable")
    except Exception as exc:  # noqa: BLE001 - cleanup only
        print(f"NOTE: network state restore skipped: {exc}", flush=True)


def launch():
    result = adb("shell", "am", "start", "-W", "-n", ACTIVITY)
    assert "Error" not in result, result
    return wait_ui(lambda r: has_text(r, "SYNTH_SHAI"), "activity opened")


def type_draft(message):
    """Paced UI injection; never send text that the app has not saved exactly.

    Some emulator/IME combinations lose fast adb input. Accessibility may also
    expose only a clipped segment of a multiline editor. The app's own saved
    chat_draft is authoritative, and generate() later verifies the saved user turn.
    No preference is written here: every character still enters through the UI.
    """
    assert re.fullmatch(r"[A-Za-z0-9 ]+", message), "Fixture must be ASCII words/digits"
    assert len(message) <= 1000, "Fixture exceeds the actual draft limit"

    def wait_saved(expected, seconds=4):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            actual = read_prefs().get("chat_draft") or ""
            if actual == expected:
                return True
            time.sleep(0.15)
        return False

    def clear_for_retry():
        current = field(hierarchy())
        assert current.get("enabled") == "true", "Message field disabled during retry"
        tap(current)
        adb("shell", "input", "keyevent", "KEYCODE_MOVE_END")
        saved = read_prefs().get("chat_draft") or ""
        # Extra deletes cover any late input from the failed attempt. Bounded,
        # paced groups avoid the same burst-input problem during clearing.
        count = max(len(saved), len(current.get("text", "")), len(message)) + 8
        for offset in range(0, count, 8):
            adb("shell", "input", "keyevent", *(["KEYCODE_DEL"] * min(8, count - offset)))
            time.sleep(0.15)
        assert wait_saved(""), "Could not clear incorrect draft; refusing to Send"
        assert not field(hierarchy()).get("text", ""), "Editor still contains text after clearing"

    current = field(hierarchy())
    assert current.get("enabled") == "true", "Message field disabled"
    assert not current.get("text", ""), "Expected empty draft before typing"
    assert not (read_prefs().get("chat_draft") or ""), "Expected empty saved draft before typing"
    last_actual = ""
    for attempt in range(3):  # Initial attempt plus at most two retries.
        if attempt:
            print(f"INPUT RETRY {attempt}/2: app did not save the exact prefix; never sent", flush=True)
            clear_for_retry()
        tap(field(hierarchy()))
        complete = True
        for offset in range(0, len(message), 8):
            chunk = message[offset:offset + 8]
            adb("shell", "input", "text", chunk.replace(" ", "%s"))
            time.sleep(0.15)
            if not wait_saved(message[:offset + len(chunk)]):
                last_actual = read_prefs().get("chat_draft") or ""
                complete = False
                break
        if not complete:
            continue
        assert wait_saved(message), "Full saved draft changed after prefix verification"
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        visible = field(hierarchy()).get("text", "")
        actual = read_prefs().get("chat_draft") or ""
        if actual == message and visible and visible in message:
            if visible != message:
                print("INPUT NOTE: accessibility shows a clipped segment; full saved draft verified", flush=True)
            print("UI PASS: exact full draft saved through paced input", flush=True)
            return
        last_actual = actual
    raise AssertionError("Emulator input failed after two retries; refusing to Send. "
                         f"Expected={message!r}, saved={last_actual!r}")


STATUS = "__SHAI_PREFS_STATUS__:"


class PrefsError(AssertionError):
    """A visible failure reading the app's saved preferences. kind: missing-after-save, malformed or inaccessible."""

    def __init__(self, kind, detail):
        super().__init__(f"Saved app preferences {kind}: {detail}")
        self.kind = kind


def prefs_script(path=PREFS):
    """Device-side script (round 4). The FIRST output line is always a status line written by this script, and file
    content only ever comes after "content", followed by a final status line with cat's exit code. So text inside a
    valid preferences file ("Permission denied", "not debuggable") can never be mistaken for a command failure, and an
    unreadable shared_prefs folder is reported as inaccessible, not as a missing file."""
    parent = path.rsplit("/", 1)[0]
    return (f'if [ -e {parent} ] && {{ [ ! -x {parent} ] || [ ! -r {parent} ]; }}; then echo {STATUS}inaccessible-dir; '
            f'elif [ ! -e {path} ]; then echo {STATUS}missing; '
            f'elif [ ! -r {path} ]; then echo {STATUS}inaccessible-file; '
            f'else echo {STATUS}content; cat {path}; rc=$?; echo; echo {STATUS}cat-exit=$rc; fi')


def parse_prefs(output, *, fresh_start, exit_code=0):
    """Classify one read of the preferences file (rounds 3-4, SHAI's and Gemini's reviews). No blanket {}.

    (a) absent at an explicit fresh-start check (fresh_start=True) -> {} (empty state is correct there);
    (b) corrupt XML -> PrefsError("malformed"); run-as failure, non-zero command exit, unreadable folder or file, or a
        failed cat -> PrefsError("inaccessible");
    (c) absent when a save should already have happened (fresh_start=False) -> PrefsError("missing-after-save").
    The command's status lines and exit code are checked separately from the file content.
    """
    text = (output or "").replace("\r\n", "\n")
    lines = text.split("\n")
    first = lines[0].strip() if lines else ""
    if exit_code != 0 or not first.startswith(STATUS):
        raise PrefsError("inaccessible", f"device command failed (exit {exit_code}): {first[:200] or 'no output'}")
    status = first[len(STATUS):]
    if status == "missing":
        if fresh_start:
            return {}
        raise PrefsError("missing-after-save", "the app should have saved preferences by now, but the file does not exist")
    if status in ("inaccessible-dir", "inaccessible-file"):
        raise PrefsError("inaccessible", status)
    if status != "content":
        raise PrefsError("inaccessible", f"unknown status {status[:60]!r}")
    while lines and not lines[-1].strip():
        lines.pop()
    last = lines[-1].strip() if len(lines) > 1 else ""
    if not last.startswith(STATUS + "cat-exit="):
        raise PrefsError("malformed", "output ended early (no final status line)")
    if last != STATUS + "cat-exit=0":
        raise PrefsError("inaccessible", last[len(STATUS):])
    body = "\n".join(lines[1:-1]).strip()
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise PrefsError("malformed", f"{exc}; first bytes {body[:40]!r}") from None
    if root.tag != "map":
        raise PrefsError("malformed", f"unexpected root element <{root.tag}>")
    return {n.get("name"): (n.text if n.tag == "string" else n.get("value")) for n in root}


def read_prefs_once():
    # The whole sh -c script is ONE remote argument (the round-2 check was split by the remote shell).
    # stdout and the exit code are kept apart; stderr is not mixed into the content.
    result = subprocess.run(["adb", "exec-out", f"run-as {APP} sh -c '{prefs_script()}'"],
                            capture_output=True, text=True, timeout=35)
    return result.stdout, result.returncode


# Round 6 follow-up: True once the preferences FILE has been read with content. Until then the app has not written
# it yet (fresh install), so an absent file means "nothing saved" = empty. After that, an absent file is a failure.
_prefs_file_seen = False


def reset_prefs_state():
    """For tests only: forget whether the preferences file was seen."""
    global _prefs_file_seen
    _prefs_file_seen = False


def read_prefs(*, fresh_start=False):
    # SharedPreferences may be atomically replacing its XML while we inspect it: retry malformed/missing a few times,
    # then fail visibly. An access failure is reported at once.
    global _prefs_file_seen
    error = None
    for _ in range(4):
        try:
            output, code = read_prefs_once()
            result = parse_prefs(output, fresh_start=fresh_start, exit_code=code)
            if (output or "").replace("\r\n", "\n").split("\n", 1)[0].strip() == STATUS + "content":
                _prefs_file_seen = True
            return result
        except PrefsError as exc:
            if exc.kind == "inaccessible":
                raise
            error = exc
            time.sleep(0.2)
    if error.kind == "missing-after-save" and not fresh_start and not _prefs_file_seen:
        # Same rule as the one fresh-start check: before the app ever wrote the file, absent = empty.
        # Corrupt or unreadable files are never treated this way.
        return {}
    raise error


def history(*, fresh_start=False):
    encoded = read_prefs(fresh_start=fresh_start).get("chat_history")
    if not encoded:
        return []
    raw = base64.b64decode(encoded, validate=True)
    assert len(raw) >= 8, "Truncated saved history"
    version, count = struct.unpack_from(">ii", raw)
    assert version == 1 and count % 2 == 0 and 0 <= count <= 40, "Invalid history header"
    offset, result = 8, []
    for index in range(count):
        assert offset + 3 <= len(raw), "Truncated saved record"
        human, length = struct.unpack_from(">BH", raw, offset)
        offset += 3
        assert human == (1 if index % 2 == 0 else 0), "Incorrect saved roles"
        assert offset + length <= len(raw), "Truncated saved message"
        # DataOutputStream.writeUTF uses modified UTF-8, including surrogate pairs.
        value = raw[offset:offset + length].replace(b"\xc0\x80", b"\0").decode("utf-8", "surrogatepass")
        value = value.encode("utf-16le", "surrogatepass").decode("utf-16le")
        result.append((bool(human), value))
        offset += length
    assert offset == len(raw), "Unexpected trailing history bytes"
    return result


def window_holds_screen():
    dump = adb("shell", "dumpsys", "window", "windows")
    # API-dependent diagnostic only: do not mistake an unrelated window's flag.
    if re.search(r"mHoldScreenWindow=Window\{[^}\n]*" + re.escape(APP), dump):
        return True
    for block in re.split(r"\n\s*Window #\d+", dump):
        if APP not in "\n".join(block.splitlines()[:2]):
            continue
        if "KEEP_SCREEN_ON" in block:
            return True
        for flags in re.findall(r"\bfl=(?:0x)?([0-9a-fA-F]+)\b", block):
            if int(flags, 16) & 0x80:
                return True
    return False


def expected_origins(turns):
    """EMU-06 follow-up (chat origins/draft comparisons): the exact chat_origins value ChatTrust.encodeOrigins writes
    for saved turns whose replies are all guarded model replies: "v2|" then "U" per user line and "M" per reply.
    Written by Lil Sibling (Grok Bot) for Mitch."""
    assert turns and len(turns) % 2 == 0, "Expected whole saved exchanges"
    assert all(human is (i % 2 == 0) for i, (human, _) in enumerate(turns)), "Saved turns do not alternate user/reply"
    return "v2|" + ";".join("U" if human else "M" for human, _ in turns)


def check_chat_prefs(prefs, *, origins, draft):
    """Exact comparisons of the saved chat_origins and chat_draft values. None means the key must be ABSENT
    (what Clear chat leaves), so a missing key is never accepted as an empty one, or the other way round."""
    for key, expected in (("chat_origins", origins), ("chat_draft", draft)):
        if expected is None:
            assert key not in prefs, f"Saved {key} should be absent, found {prefs.get(key)!r}"
        else:
            assert key in prefs and prefs[key] == expected, f"Saved {key} is not exactly {expected!r}: {prefs.get(key)!r}"


def generate(message, expected_pairs, expected_answer, timeout):
    type_draft(message)
    send = control(hierarchy(), "Send")
    assert send.get("enabled") == "true", "Send unexpectedly disabled"
    tap(send)
    deadline = time.monotonic() + timeout
    observed_busy = observed_awake = False
    while time.monotonic() < deadline:
        root = hierarchy()
        if has_text(root, "Generating on this phone…") or has_text(root, "Stop"):
            observed_busy = True
            observed_awake |= window_holds_screen()
        saved = history()
        if len(saved) == expected_pairs * 2 and has_text(root, "Model ready"):
            assert saved[-2] == (True, message), "Saved user turn differs from submitted input"
            answer = saved[-1][1]
            assert saved[-1][0] is False and answer.strip(), "No actual assistant-role output"
            assert answer not in (FIRST, SECOND), "Prompt echoed instead of an answer"
            assert re.fullmatch(r"\s*" + re.escape(expected_answer) + r"[.!]?\s*", answer, re.IGNORECASE), f"Unexpected generated answer: {answer!r}"
            assert has_text(root, answer.strip()), "Generated assistant output not displayed in UI"
            assert not field(root).get("text", ""), "Successful send did not clear draft"
            print(f"INFERENCE PASS: turn {expected_pairs}, assistant={answer!r}", flush=True)
            print(f"SCREEN-AWAKE observation: busy={observed_busy}, hold_flag={observed_awake}; "
                  "informational, not a screen/power-button guarantee", flush=True)
            return saved
        assert adb("shell", "pidof", APP), "App process exited during generation"
        time.sleep(0.5)
    raise AssertionError(f"Inference turn {expected_pairs} failed/timed out; visible=" +
                         repr([label(n) for n in nodes(hierarchy()) if label(n)]))


# ---------------------------------------------------------------------------------------------------------------
# EMU-06: Lesson 001 screen (no model). Written by Pluto (Grok Bot) for Mitch; lesson designed by SHAI and Mitch.
# Texts below must equal Lesson001.kt exactly (checked by Lesson001TestHooksTest and test_emulator_lesson001.py).
LESSON_BUTTON = "Lesson 001"
LESSON_TITLE = "Lesson 001 · Can AI Be Wrong?"
LESSON_QUESTION = "What should you do?"
LESSON_OPTION_0 = "Trust it because AI sounds confident"
LESSON_OPTION_1 = "Check reliable evidence; the claim may be wrong"
LESSON_OPTION_2 = "Assume every AI answer is false"
LESSON_OPTIONS = (LESSON_OPTION_0, LESSON_OPTION_1, LESSON_OPTION_2)
LESSON_WRONG_FEEDBACK = "Not quite. Sounding confident is not evidence. Try again."
LESSON_RIGHT_FEEDBACK = "Correct. An AI can be wrong even when it says it checked. Spider eye counts vary: the Australian Museum says spiders usually have eight eyes, and some have fewer. Check a reliable source."
LESSON_SAVING = "Saving…"
LESSON_QUIZ_DONE = "Quiz completed"
LESSON_EXPLANATION_SAVED = "Explanation saved — not reviewed"
LESSON_EXPLAIN_PROMPT = "In your own words: why should you check?"
LESSON_EXPLAIN_LABEL = "Automatic feedback — checks for words and may miss your meaning."
LESSON_SAVE_BUTTON = "Save and check my words"
LESSON_CLOSE = "Close"
LESSON_EXPLANATION = "I would check evidence first"
# Explanation A/B pending-edit step: text A is saved while the learner keeps typing; text B is on screen when A's save ends.
LESSON_EXPLANATION_A = LESSON_EXPLANATION + " and sources"
LESSON_EXPLANATION_B = LESSON_EXPLANATION_A + " too"
# Debug-build-only save barrier (Lesson001TestHooks.kt): started with LESSON_BARRIER_EXTRA, the app holds each lesson save
# BEFORE its unchanged commit() until this script creates LESSON_RELEASE_FILE in app-private storage with run-as; the app
# releases a save only after its own delete of that file succeeds (one file releases at most one save). The hold
# auto-releases after LESSON_BARRIER_MAX_MS (app cap 60000, monotonic clock). That watchdog can still end a hold first if
# this script is slower than the cap; release_lesson_save() then fails visibly because the token is left untaken.
# Each held save also bumps LESSON_STARTS_FILE (reset to 0 on each barrier launch): the count of saves the app started.
# Release builds have no barrier, and normal launches without the extra never wait.
LESSON_BARRIER_EXTRA = "shai_test_lesson_save_barrier_ms"
LESSON_BARRIER_MAX_MS = 60000
LESSON_RELEASE_FILE = "files/shai_test_lesson_save_release"
LESSON_STARTS_FILE = "files/shai_test_lesson_save_starts"
# Written by the app when it could not publish the count (the count file is then removed): the count is not trusted.
LESSON_STARTS_ERROR_FILE = "files/shai_test_lesson_save_starts.error"
# How long the script waits after a negative tap before it re-reads the start count (the app records a start as soon as
# its click handler launches the save, well within this window). A later, slower start would not be seen.
LESSON_NEGATIVE_TAP_WAIT_S = 1.0


def lesson_progress(value):
    """Decode the saved "lesson001" preference like Lesson001.decode: (attempts, passed, last_choice), or None when absent.
    Anything else is a visible failure (Kotlin would silently reset it to a fresh state).
    Exact progress strings (EMU-06 reviewer follow-up): the stored text must also equal what Lesson001.encode writes for
    the decoded values ("attempts,passed,lastChoice"). The smoke now rejects noncanonical numeric spellings that
    previously passed, including leading zeros and negative zero. Whitespace, final-newline and plus-sign forms were
    already rejected; the tests retain that behavior. It also rejects non-ASCII digits that previously passed."""
    if value is None:
        return None
    parts = value.split(",")
    if len(parts) != 3 or not all(re.fullmatch(r"-?\d+", p) for p in parts):
        raise AssertionError(f"Saved lesson progress is malformed: {value!r}")
    attempts, passed, choice = (int(p) for p in parts)
    if not (0 <= attempts <= 1000 and passed in (0, 1) and -1 <= choice < len(LESSON_OPTIONS)):
        raise AssertionError(f"Saved lesson progress is out of range: {value!r}")
    if value != f"{attempts},{passed},{choice}":
        raise AssertionError(f"Saved lesson progress is not the exact string Lesson001.encode writes: {value!r}")
    return attempts, passed == 1, choice


def dialog_root(root):
    """The window root that holds the Lesson 001 title, or None when the lesson is not open. All lesson checks look only
    inside it, so the chat screen's message field is never mistaken for the lesson's explanation box."""
    parents = {child: parent for parent in root.iter() for child in parent}
    titles = [n for n in nodes(root) if label(n) == LESSON_TITLE]
    if not titles:
        return None
    node = titles[-1]
    while parents.get(node) is not None and parents[node].tag == "node":
        node = parents[node]
    return node


def lesson_view(root):
    """What the Lesson 001 dialog shows right now. options: one entry per answer button, True/False for enabled, None when
    the button is not on screen. field: the explanation box text, or None when no box is on screen."""
    dialog = dialog_root(root)
    if dialog is None:
        return {"open": False}
    inside = [n for n in dialog.iter("node") if n.get("package") == APP]
    texts = {label(n) for n in inside}

    def button_state(text):
        if text not in texts:
            return None
        return control(dialog, text).get("enabled") == "true"

    fields = [n for n in inside if n.get("class") == "android.widget.EditText"]
    if len(fields) > 1:
        raise AssertionError(f"Expected at most one explanation box in Lesson 001, found {len(fields)}")
    return {
        "open": True,
        "question": LESSON_QUESTION in texts,
        "options": [button_state(o) for o in LESSON_OPTIONS],
        "saving": LESSON_SAVING in texts,
        "wrong": LESSON_WRONG_FEEDBACK in texts,
        "right": LESSON_RIGHT_FEEDBACK in texts,
        "quiz_done": LESSON_QUIZ_DONE in texts,
        "explanation_saved": LESSON_EXPLANATION_SAVED in texts,
        "explain_label": LESSON_EXPLAIN_LABEL in texts,
        "save_button": button_state(LESSON_SAVE_BUTTON),
        "field": fields[0].get("text", "") if fields else None,
        "field_node": fields[0] if fields else None,
        "scroll": next((n for n in inside if n.get("scrollable") == "true"), None),
    }


def answers_locked(view):
    """True only when all three answer buttons are on screen and disabled, and Saving… is shown."""
    return view.get("open", False) and view["saving"] and len(view["options"]) == 3 and all(s is False for s in view["options"])


def answers_open(view):
    return view.get("open", False) and not view["saving"] and all(s is True for s in view["options"])


def launch_lesson_app(hold_saves=False):
    adb("shell", "am", "force-stop", APP)
    if hold_saves:
        result = adb("shell", "am", "start", "-W", "-n", ACTIVITY, "--el", LESSON_BARRIER_EXTRA, str(LESSON_BARRIER_MAX_MS))
        assert "Error" not in result, result
        return wait_ui(lambda r: has_text(r, "SYNTH_SHAI"), "activity opened with the debug-only lesson save barrier")
    return launch()


def lesson_release_pending():
    """True while the release token exists in app-private storage (run-as; debug builds only)."""
    out = adb("shell", f"run-as {APP} sh -c 'if [ -e {LESSON_RELEASE_FILE} ]; then echo present; else echo absent; fi'")
    if out not in ("present", "absent"):
        raise AssertionError(f"Could not read the lesson release token with run-as: {out!r}")
    return out == "present"


def lesson_save_starts():
    """How many lesson saves the app started since this barrier launch (LESSON_STARTS_FILE; run-as, debug builds only)."""
    out = adb("shell", f"run-as {APP} sh -c 'if [ -e {LESSON_STARTS_ERROR_FILE} ]; then echo error-marker; "
                       f"elif [ -f {LESSON_STARTS_FILE} ]; then cat {LESSON_STARTS_FILE}; else echo absent; fi'")
    if out == "error-marker":
        raise AssertionError("The app could not publish its lesson save start count (error marker present): the count cannot be "
                             "trusted, so the start checks FAIL instead of assuming no new starts")
    if not re.fullmatch(r"\d+", out or ""):
        raise AssertionError(f"The lesson save start count is missing or invalid ({out!r}): FAIL, not 'zero new starts'")
    return int(out)


def expect_save_starts(expected, description):
    got = lesson_save_starts()
    if got != expected:
        raise AssertionError(f"{description}: the app started {got} lesson save(s) since the barrier launch, expected {expected}")


def release_lesson_save(description, seconds=15):
    """Release the ONE held lesson save, then prove the app took the token. The app deletes the token only while it is
    still holding a save, so a token left behind means the save had already ended (auto-release cap) or never held."""
    adb("shell", f"run-as {APP} sh -c 'mkdir -p files && : > {LESSON_RELEASE_FILE}'")
    deadline = time.monotonic() + seconds
    while lesson_release_pending():
        if time.monotonic() > deadline:
            raise AssertionError(f"The app did not take the release token for the {description} within {seconds} s: the held save "
                                 "had already ended (auto-release cap hit?) or the debug save barrier is not running")
        time.sleep(0.2)
    print(f"UI PASS: {description} released by the test (the app took the release token)", flush=True)


def end_lesson_save_hold():
    """Cleanup on every exit of the lesson steps (pass or fail): release any save still held, then remove the token so it
    cannot release a later save. Best effort: never hides the original failure."""
    try:
        adb("shell", f"run-as {APP} sh -c 'mkdir -p files && : > {LESSON_RELEASE_FILE}'")
        time.sleep(0.5)
        adb("shell", f"run-as {APP} sh -c 'rm -f {LESSON_RELEASE_FILE}'")
    except Exception as exc:  # noqa: BLE001 - cleanup only
        print(f"NOTE: lesson save barrier cleanup skipped: {exc}", flush=True)


def assert_no_held_save(description, expected_starts, seconds=2):
    """Independent on-device duplicate check (Muskegon, from local commit e6f928b): once the expected save was released, no
    further lesson save may be held. A spare release token is left for a few seconds; a held (duplicate) save would take it.
    The spare token is removed afterwards either way. Complements the start-count checks: this one sees a save that is
    still held, the count sees one that was accepted.
    SHAI gate 3 (A1) fix: the clock is read BEFORE each look at the token, and the loop only ends after a look made at or
    after the deadline, so a token taken during the final sleep is still seen (a missing token is a FAIL; the 'rm -f'
    cleanup can no longer hide it). After the window the start count is read again and must still be expected_starts.
    The check is bounded: it says nothing about a save that starts after this window."""
    adb("shell", f"run-as {APP} sh -c 'mkdir -p files && : > {LESSON_RELEASE_FILE}'")
    try:
        deadline = time.monotonic() + seconds
        while True:
            now = time.monotonic()
            if not lesson_release_pending():
                raise AssertionError(f"Another lesson save was still held after the {description} was released (the app took a "
                                     "second release token): a duplicate save was accepted")
            if now >= deadline:
                break
            time.sleep(0.2)
    finally:
        adb("shell", f"run-as {APP} sh -c 'rm -f {LESSON_RELEASE_FILE}'")
    expect_save_starts(expected_starts, f"after the no-held-save check for the {description}")
    print(f"UI PASS: no further lesson save is held after the {description} (a spare release token stayed untaken for {seconds} s, "
          f"checked again at the end; start count still {expected_starts})", flush=True)


def open_lesson(description):
    tap(control(hierarchy(), LESSON_BUTTON))
    root = wait_ui(lambda r: lesson_view(r).get("open") and lesson_view(r)["question"], description)
    return lesson_view(root)


def scroll_lesson(towards_end, view=None):
    view = view or lesson_view(hierarchy())
    area = view.get("scroll")
    if area is None:
        return False  # everything already fits on screen
    x1, y1, x2, y2 = [int(v) for v in re.findall(r"-?\d+", area.get("bounds", ""))]
    x, top, bottom = (x1 + x2) // 2, y1 + (y2 - y1) // 5, y2 - (y2 - y1) // 5
    start, end = (bottom, top) if towards_end else (top, bottom)
    adb("shell", "input", "swipe", str(x), str(start), str(x), str(end), "300")
    time.sleep(0.4)
    return True


def find_in_lesson(predicate, description, towards_end=True, swipes=6):
    """Scroll the lesson (bounded) until predicate(view) holds. Stops with a clear message when it never does."""
    for _ in range(swipes + 1):
        view = lesson_view(hierarchy())
        if not view.get("open"):
            raise AssertionError(f"Lesson 001 closed unexpectedly while looking for: {description}")
        if predicate(view):
            print("UI PASS:", description, flush=True)
            return view
        if not scroll_lesson(towards_end, view):
            break
    shown = {k: v for k, v in view.items() if k not in ("field_node", "scroll")}
    raise AssertionError(f"Not found in Lesson 001: {description}; last view={shown!r}")


# Fix 4: the real CI layout (run 49103475159) reported Save at [183,1480][670,1606] inside a scroll viewport ending at y=1605:
# a 1 px rounding overhang, with the label and the tap point well inside. Allow at most this many pixels per edge for the
# CONTROL's bounds (its own text included); the tap point and every text in or on the control must still be fully
# inside every viewport (no tolerance). Fix 5 (SHAI): the checked node's own text is included too, and text and
# content-desc are checked separately, so a standalone "Saving…" TextView gets no tolerance either.
LESSON_VISIBLE_TOLERANCE_PX = 2


def lesson_control_fully_visible(dialog, node):
    """True when the control can really be tapped: its bounds lie inside the dialog and every scroll viewport above it, give or
    take LESSON_VISIBLE_TOLERANCE_PX per edge (layout rounding is a hypothesis for the observed 1 px case); its tap point (the
    centre, as tap() computes it) lies inside each of those areas (left <= x < right and top <= y < bottom); and every text in
    or on it (the node itself and its descendants; text or content-desc, each checked separately after stripping) lies fully
    inside them. A clickable parent's bounds can extend far
    outside its viewport even when its label is visible (the old 8 px-outside miss): such a control is still rejected."""
    def bounds(item):
        values = [int(v) for v in re.findall(r"-?\d+", item.get("bounds", ""))]
        return values if len(values) == 4 and values[0] < values[2] and values[1] < values[3] else None

    target = bounds(node)
    if target is None:
        return False
    tol = LESSON_VISIBLE_TOLERANCE_PX
    centre = ((target[0] + target[2]) // 2, (target[1] + target[3]) // 2)
    texts = []
    for inner in node.iter("node"):
        if inner.get("text", "").strip() or inner.get("content-desc", "").strip():
            box = bounds(inner)
            if box is None:
                return False
            texts.append(box)
    parents = {child: parent for parent in dialog.iter() for child in parent}
    ancestor = parents.get(node)
    while ancestor is not None:
        if ancestor is dialog or ancestor.get("scrollable") == "true":
            area = bounds(ancestor)
            if area is None:
                return False
            if not (area[0] - tol <= target[0] and area[1] - tol <= target[1]
                    and target[2] <= area[2] + tol and target[3] <= area[3] + tol):
                return False
            if not (area[0] <= centre[0] < area[2] and area[1] <= centre[1] < area[3]):
                return False
            for box in texts:
                if not (area[0] <= box[0] and area[1] <= box[1] and box[2] <= area[2] and box[3] <= area[3]):
                    return False
        ancestor = parents.get(ancestor)
    return True


# Settle check (Muskegon, ported from local commit e6f928b; PR #139 did not include it). A UI dump taken while the lesson
# is still scrolling or re-laying out can show a control at a position it will not have a moment later, so a tap computed
# from it lands elsewhere. Wait until two consecutive dumps agree on every lesson node's label, bounds, enabled and
# clickable values, and only then choose and tap from that settled snapshot. A layout that never settles fails WITHOUT a tap.
LESSON_SETTLE_READS = 6
LESSON_SETTLE_PAUSE_S = 0.3


def settle_signature(root):
    dialog = dialog_root(root)
    return None if dialog is None else tuple((label(n), n.get("bounds", ""), n.get("enabled", ""), n.get("clickable", ""))
                                             for n in dialog.iter("node"))


def settled_lesson_hierarchy(first=None, reads=LESSON_SETTLE_READS):
    """A UI dump equal to the one before it (see the settle check above); raises after reads more dumps without a match."""
    root = first if first is not None else hierarchy()
    before = settle_signature(root)
    for _ in range(reads):
        time.sleep(LESSON_SETTLE_PAUSE_S)
        root = hierarchy()
        now = settle_signature(root)
        if now == before:
            return root
        before = now
    raise AssertionError(f"Lesson 001 layout never settled after {reads} more UI dumps; nothing tapped")


def tap_lesson_control(text, description, towards_end=True, swipes=6):
    """Scroll a lesson control fully into view, then tap the same checked snapshot, which is taken only after the layout
    has settled (two matching dumps). Never tap a clipped target."""
    for attempt in range(swipes + 1):
        root = settled_lesson_hierarchy()
        dialog = dialog_root(root)
        if dialog is None:
            raise AssertionError(f"Lesson 001 closed unexpectedly while looking for: {description}")
        node = control(dialog, text) if has_text(dialog, text) else None
        if (node is not None and node.get("enabled") == "true" and node.get("clickable") == "true"
                and lesson_control_fully_visible(dialog, node)):
            tap(node)
            print("UI PASS:", description, flush=True)
            return
        if attempt == swipes or not scroll_lesson(towards_end, lesson_view(root)):
            break
    raise AssertionError(f"Lesson 001 could not reach enabled, fully visible control {text!r} after at most {swipes} swipes")


def tap_disabled_lesson_control(text, description, root=None, towards_end=True, swipes=6):
    """NEGATIVE tap, a separate opt-in from tap_lesson_control (which still only taps enabled, clickable, fully visible
    controls). The target must be DISABLED and fully visible inside the dialog and every scroll viewport in ONE snapshot,
    and the tap goes to that same snapshot's coordinates. clickable=true is not required: a disabled control may report
    clickable=false. An enabled, absent or unreachable target fails without a tap. Returns the snapshot that was used."""
    for attempt in range(swipes + 1):
        # A snapshot handed in by the caller is used as it is (the check and the tap must share one snapshot); a snapshot
        # this helper takes itself is settled first.
        root = settled_lesson_hierarchy() if root is None else root
        dialog = dialog_root(root)
        if dialog is None:
            raise AssertionError(f"Lesson 001 closed unexpectedly while looking for: {description}")
        node = control(dialog, text) if has_text(dialog, text) else None
        if node is not None and node.get("enabled") == "true":
            raise AssertionError(f"Lesson 001 control {text!r} is enabled; this negative tap needs it disabled")
        if node is not None and node.get("enabled") == "false" and lesson_control_fully_visible(dialog, node):
            tap(node)
            print("UI PASS:", description, flush=True)
            return root
        if attempt == swipes or not scroll_lesson(towards_end, lesson_view(root)):
            break
        root = None
    raise AssertionError(f"Lesson 001 could not reach disabled, fully visible control {text!r} for a negative tap "
                         f"after at most {swipes} swipes")


def pending_answers_on_screen(root):
    """One snapshot: the answers are locked with Saving… (answers_locked) AND 'Saving…' and all three answer controls
    have positive bounds fully inside the dialog and every scroll viewport (on screen together, not just in the tree). A
    standalone text such as "Saving…" gets no overhang tolerance (fix 5)."""
    dialog = dialog_root(root)
    if dialog is None or not answers_locked(lesson_view(root)):
        return False
    saving = [n for n in dialog.iter("node") if n.get("package") == APP and label(n) == LESSON_SAVING]
    if not any(lesson_control_fully_visible(dialog, n) for n in saving):
        return False
    return all(lesson_control_fully_visible(dialog, control(dialog, o)) for o in LESSON_OPTIONS)


def tap_answer_and_check_lock(choice, probe_choice, expected_saved, starts_before):
    """Tap one answer, then check the save is pending: Saving… and all three disabled answers on screen together, the app
    started exactly one save, nothing written yet; a tap delivered to another (disabled, visible) answer during the
    pending save starts no save and changes nothing. Then release the save and check what was stored."""
    tap_lesson_control(LESSON_OPTIONS[choice], f"answer {choice} enabled, fully visible and tapped", towards_end=False)
    first_root = hierarchy()
    first = lesson_view(first_root)
    if not pending_answers_on_screen(first_root):
        raise AssertionError("Answer buttons were not seen locked with 'Saving…' on screen right after the tap "
                             f"(debug save barrier held): options={first.get('options')}, saving={first.get('saving')}")
    expect_save_starts(starts_before + 1, f"answer {choice} tap")
    print(f"UI PASS: answer {choice} tapped; 'Saving…' and all three disabled answer buttons on screen together; "
          "the app started exactly one save", flush=True)
    # Same snapshot as the check above, so the tap lands as early in the pending save as possible.
    tap_disabled_lesson_control(LESSON_OPTIONS[probe_choice],
                                f"tap delivered to the disabled, fully visible answer {probe_choice} (same snapshot as the check)",
                                root=first_root, swipes=0)
    time.sleep(LESSON_NEGATIVE_TAP_WAIT_S)
    still = read_prefs().get("lesson001")
    after_root = hierarchy()
    if not pending_answers_on_screen(after_root):
        raise AssertionError("The save finished before the tap on a locked answer could be checked, although the test had not "
                             "released it: the debug save barrier did not hold (or hit its cap)")
    assert lesson_progress(still) == lesson_progress(expected_saved[1]), \
        f"Progress was written while 'Saving…' was still shown: {still!r}"
    expect_save_starts(starts_before + 1, "tap on a locked answer during the pending save")
    print("UI PASS: the locked-answer tap started no second save (start count unchanged after "
          f"{LESSON_NEGATIVE_TAP_WAIT_S:g} s); nothing new was written while 'Saving…' was shown", flush=True)
    release_lesson_save(f"answer {choice} save")
    root = wait_ui(lambda r: answers_open(lesson_view(r)), "save finished; answer buttons enabled again")
    expect_save_starts(starts_before + 1, f"after the answer {choice} save finished")
    assert_no_held_save(f"answer {choice} save", starts_before + 1)
    saved = read_prefs().get("lesson001")
    assert lesson_progress(saved) == lesson_progress(expected_saved[0]), \
        f"Stored progress {saved!r} differs from the answer on screen (expected {expected_saved[0]!r}); the locked tap leaked through"
    print(f"UI PASS: stored progress is exactly {expected_saved[0]} after the save", flush=True)
    return lesson_view(root)


def type_lesson_explanation(text):
    assert re.fullmatch(r"[A-Za-z0-9 ]+", text), "Fixture must be ASCII words/digits"
    view = find_in_lesson(lambda v: v["field"] is not None, "explanation box shown after the correct answer")
    assert view["field"] == "", f"Expected an empty explanation box, found {view['field']!r}"
    tap(view["field_node"])
    for offset in range(0, len(text), 8):
        adb("shell", "input", "text", text[offset:offset + 8].replace(" ", "%s"))
        time.sleep(0.2)
    if "mInputShown=true" in adb("shell", "dumpsys", "input_method"):
        adb("shell", "input", "keyevent", "KEYCODE_BACK")  # hides the keyboard only; checked below that the lesson stayed open
        time.sleep(0.5)
    view = find_in_lesson(lambda v: v["field"] is not None, "lesson still open after typing")
    if view["field"] != text:
        raise AssertionError(f"Explanation box shows {view['field']!r}, expected {text!r} (emulator input lost characters)")
    print("UI PASS: explanation typed through the UI and shown exactly", flush=True)


def lesson001_steps(saved_lookup):
    """EMU-06. Runs with NO model, after the lookup restore checks and BEFORE the model fixture overwrites the preferences.
    Each step prints "UI PASS" or stops the whole smoke with an AssertionError (non-zero exit)."""
    assert "lesson001" not in read_prefs() and "lesson001_explanation" not in read_prefs(), "Lesson progress existed before the lesson ran"
    # EMU-06 follow-up (Muskegon): the lesson must start while the device is really in airplane mode.
    require_airplane_mode("before Lesson 001 starts")
    print("UI PASS: airplane mode is on before Lesson 001 starts (airplane_mode_on=1)", flush=True)
    # 1. Open with no model; each save is held open by the debug-only barrier until this script releases it.
    launch_lesson_app(hold_saves=True)
    expect_save_starts(0, "fresh barrier launch")
    view = open_lesson("Lesson 001 opened with no model")
    assert answers_open(view) and not view["wrong"] and not view["right"], f"Lesson did not start fresh: {view['options']}"
    print("UI PASS: Lesson 001 starts fresh: three answer buttons enabled, no feedback", flush=True)
    # 2. Wrong answer: buttons lock during the save, a tap on the correct answer meanwhile is ignored, then Try again.
    view = tap_answer_and_check_lock(0, 1, ("1,0,0", None), 0)
    assert view["wrong"] and not view["right"], "Wrong answer did not show the 'Try again' feedback"
    print("UI PASS: wrong answer shows 'Not quite ... Try again.'", flush=True)
    view = scroll_lesson_to(towards_end=True)
    assert view["field"] is None and not view["quiz_done"], "Explanation box or 'Quiz completed' shown after a wrong answer"
    print("UI PASS: explanation box stays hidden after a wrong answer (scrolled to the end)", flush=True)
    view = scroll_lesson_to(towards_end=False)
    assert all(s is True for s in view["options"]), f"Answer buttons not back on screen: {view['options']}"
    # 3. Correct answer: lock again, then Correct. feedback, Quiz completed, explanation box unlocked.
    view = tap_answer_and_check_lock(1, 2, ("2,1,1", "1,0,0"), 1)
    assert view["right"], "Correct answer did not show the 'Correct.' feedback"
    find_in_lesson(lambda v: v["quiz_done"] and v["field"] is not None, "correct answer: 'Quiz completed' and the explanation box unlocked")
    # 4. Restart (normal launch, no barrier): progress is restored from storage.
    launch_lesson_app(0)
    view = open_lesson("Lesson 001 reopened after an app restart")
    assert answers_open(view), f"Answer buttons not enabled after restart: {view['options']}"
    assert view["right"] and not view["wrong"], "Restored lesson does not show the saved correct answer"
    assert lesson_progress(read_prefs().get("lesson001")) == (2, True, 1), "Saved progress changed during restart"
    find_in_lesson(lambda v: v["quiz_done"] and v["field"] == "", "progress restored after restart: 'Quiz completed', empty explanation box")
    # 5. Explanation: Save is disabled while pending, then 'saved — not reviewed'; restored after another restart.
    launch_lesson_app(hold_saves=True)
    expect_save_starts(0, "fresh barrier launch for the explanation step")
    open_lesson("Lesson 001 reopened for the explanation step")
    type_lesson_explanation(LESSON_EXPLANATION)
    tap_lesson_control(LESSON_SAVE_BUTTON, "'Save and check my words' enabled, fully visible and tapped")
    view = lesson_view(hierarchy())
    if not (view["saving"] and view["save_button"] is False):
        raise AssertionError(f"Explanation save not seen pending: saving={view['saving']}, save button={view['save_button']}")
    assert "lesson001_explanation" not in read_prefs(), "Explanation written while 'Saving…' was still shown"
    expect_save_starts(1, "explanation Save tap")
    print("UI PASS: explanation save pending: 'Saving…' shown, Save disabled, the app started exactly one save, "
          "nothing written yet", flush=True)
    # While the barrier holds the save, a second Save tap delivered to the disabled, fully visible Save must start no
    # second save (start count unchanged), write nothing and leave the save pending.
    tap_disabled_lesson_control(LESSON_SAVE_BUTTON,
                                "second Save tap delivered to the disabled, fully visible Save (same snapshot as the check)")
    time.sleep(LESSON_NEGATIVE_TAP_WAIT_S)
    again = lesson_view(hierarchy())
    starts = lesson_save_starts()
    if (not (again.get("open") and again["saving"] and again["save_button"] is False)
            or "lesson001_explanation" in read_prefs() or starts != 1):
        raise AssertionError("A second Save tap during the held explanation save was not rejected: "
                             f"saving={again.get('saving')}, save button={again.get('save_button')}, save starts={starts}")
    print("UI PASS: the second Save tap started no second save (start count still 1 after "
          f"{LESSON_NEGATIVE_TAP_WAIT_S:g} s); still 'Saving…', nothing written", flush=True)
    release_lesson_save("explanation save")
    wait_ui(lambda r: (lambda v: v.get("open") and not v["saving"] and v["explanation_saved"] and v["explain_label"])(lesson_view(r)),
            "explanation saved: 'Explanation saved — not reviewed' and the automatic-feedback label shown")
    assert read_prefs().get("lesson001_explanation") == LESSON_EXPLANATION, "Stored explanation differs from the typed text"
    expect_save_starts(1, "after the explanation save finished")
    assert_no_held_save("explanation save", 1)
    launch_lesson_app(0)
    open_lesson("Lesson 001 reopened after a second restart")
    find_in_lesson(lambda v: v["field"] == LESSON_EXPLANATION and v["explanation_saved"],
                   "explanation and its saved state restored after restart")
    assert lesson_progress(read_prefs().get("lesson001")) == (2, True, 1), "Quiz progress changed during the explanation step"
    # 6. Close: the lesson never enters the chat.
    tap(control(dialog_root(hierarchy()), LESSON_CLOSE))
    wait_ui(lambda r: not lesson_view(r).get("open") and has_text(r, "SYNTH_SHAI"), "Lesson 001 closed")
    assert history() == saved_lookup, "Lesson 001 changed the saved chat"
    print("UI PASS: Lesson 001 never entered the chat (saved chat unchanged)", flush=True)
    require_airplane_mode("after the lesson steps")
    print("UI PASS: airplane mode was still on after the lesson steps (airplane_mode_on=1)", flush=True)


def focus_lesson_explanation_box(swipes=6):
    """Bring the explanation box fully into view before it is tapped for an edit. On the CI emulator the reopened lesson
    with a saved explanation leaves the box clipped by the bottom of the scroll viewport (run 50239553243: box
    [183,1575][897,1668], viewport ending at y=1605), so a tap on its centre lands outside the viewport, the box never gets
    focus and the typed edit is lost. Scroll (bounded) until the box passes the same fully-visible check used before tapping
    lesson controls, judged on a settled snapshot, and return that snapshot's view. Never taps."""
    for attempt in range(swipes + 1):
        root = settled_lesson_hierarchy()
        dialog = dialog_root(root)
        if dialog is None:
            raise AssertionError("Lesson 001 closed unexpectedly while bringing the explanation box into view")
        view = lesson_view(root)
        if view["field_node"] is not None and lesson_control_fully_visible(dialog, view["field_node"]):
            print("UI PASS: explanation box fully visible before the edit tap", flush=True)
            return view
        if attempt == swipes or not scroll_lesson(True, view):
            break
    raise AssertionError("Lesson 001 could not bring the explanation box fully into view before the edit; nothing tapped")


def append_lesson_explanation(suffix, expected):
    """Type suffix at the END of the explanation box (the box may already hold text, possibly wrapped over several lines,
    so the cursor is moved to the end of the whole text first) and check the box then shows exactly expected."""
    assert re.fullmatch(r"[A-Za-z0-9 ]+", suffix), "Fixture must be ASCII words/digits"
    find_in_lesson(lambda v: v["field"] is not None, "explanation box on screen before the edit")
    view = focus_lesson_explanation_box()
    tap(view["field_node"])
    # Wait for the field tap to focus the box and settle the IME before sending Alt+DPAD_DOWN (run 51706127182):
    # without waiting, Alt+DPAD_DOWN can race the tap's cursor placement and leave the cursor mid-word.
    deadline = time.monotonic() + 5
    while "mInputShown=true" not in adb("shell", "dumpsys", "input_method") and time.monotonic() < deadline:
        time.sleep(0.1)
    time.sleep(0.3)
    # KEYCODE_MOVE_END only goes to the end of the CURRENT VISUAL LINE. On the CI emulator (PR #163, run 50397886872)
    # text A wrapped as "I would check evidence first and" / "sources"; the centre tap put the cursor on line 1, MOVE_END
    # stopped after "and", and " too" was typed there: "I would check evidence first and too sources".
    # The box is a Compose OutlinedTextField (MainActivity.kt). In Compose foundation 1.7.x on Android, Alt+DPAD_DOWN is
    # mapped to KeyCommand.END, which moves the cursor to the end of the whole text (setCursor(text.length)) and is always
    # consumed by the text field. The D-pad focus interception that could move focus out of a text field ignores key
    # events from virtual devices, and `adb shell input` injects from the virtual keyboard (device -1), so focus stays in
    # the box. `input keycombination` exists on the CI emulator (Android 35; added in API 31). Plain DPAD_DOWN is NOT used.
    adb("shell", "input", "keycombination", "KEYCODE_ALT_LEFT", "KEYCODE_DPAD_DOWN")
    time.sleep(0.2)
    for offset in range(0, len(suffix), 8):
        adb("shell", "input", "text", suffix[offset:offset + 8].replace(" ", "%s"))
        time.sleep(0.2)
    if "mInputShown=true" in adb("shell", "dumpsys", "input_method"):
        adb("shell", "input", "keyevent", "KEYCODE_BACK")  # hides the keyboard only; checked below that the lesson stayed open
        time.sleep(0.5)
    view = find_in_lesson(lambda v: v["field"] is not None, "lesson still open after the edit")
    if view["field"] != expected:
        raise AssertionError(f"Explanation box shows {view['field']!r}, expected {expected!r} (edit not shown exactly)")
    return view


def lesson001_pending_edit_steps(saved_lookup):
    """EMU-06 follow-up: explanation A/B pending edits. Runs right after the Lesson 001 steps (explanation saved, lesson
    closed), still with NO model. Text A is saved; while the barrier holds that save the learner edits the box to text B.
    When A's save ends, storage must hold A (the text at the tap), "Explanation saved" must NOT show (B is on screen, not
    A), and Save must be enabled again; saving B then stores B and shows "saved", and B is restored after a restart.
    Each step prints "UI PASS" or stops the whole smoke with an AssertionError. Written by Lil Sibling (Grok Bot) for Mitch."""
    prefs = read_prefs()
    assert prefs.get("lesson001_explanation") == LESSON_EXPLANATION, "Pending-edit step needs the saved explanation from step 5"
    a, b = LESSON_EXPLANATION_A, LESSON_EXPLANATION_B
    launch_lesson_app(hold_saves=True)
    expect_save_starts(0, "fresh barrier launch for the pending-edit step")
    open_lesson("Lesson 001 reopened for the explanation A/B pending-edit step")
    find_in_lesson(lambda v: v["field"] == LESSON_EXPLANATION and v["explanation_saved"],
                   "saved explanation shown before the edit")
    view = append_lesson_explanation(a[len(LESSON_EXPLANATION):], a)
    if view["explanation_saved"]:
        raise AssertionError("'Explanation saved' still shown after the text on screen was edited")
    assert read_prefs().get("lesson001_explanation") == LESSON_EXPLANATION, "Editing the box wrote the explanation"
    print("UI PASS: editing the saved explanation (text A on screen) clears 'Explanation saved'; nothing written", flush=True)
    # Save A and keep it pending.
    tap_lesson_control(LESSON_SAVE_BUTTON, "'Save and check my words' tapped for text A")
    view = lesson_view(hierarchy())
    if not (view["saving"] and view["save_button"] is False):
        raise AssertionError(f"Save of text A not seen pending: saving={view['saving']}, save button={view['save_button']}")
    assert read_prefs().get("lesson001_explanation") == LESSON_EXPLANATION, "Text A written while 'Saving…' was still shown"
    expect_save_starts(1, "Save tap for text A")
    print("UI PASS: save of text A pending: 'Saving…' shown, Save disabled, exactly one save started", flush=True)
    # While A's save is held, edit the box to B.
    view = append_lesson_explanation(b[len(a):], b)
    if not (view["saving"] and view["save_button"] is False):
        raise AssertionError("The save of text A did not stay pending while the box was edited: "
                             f"saving={view['saving']}, save button={view['save_button']}")
    if view["explanation_saved"] or view["explain_label"]:
        raise AssertionError("After the edit during the pending save, 'Explanation saved' or the old automatic feedback "
                             f"is still shown: saved={view['explanation_saved']}, feedback label={view['explain_label']}")
    assert read_prefs().get("lesson001_explanation") == LESSON_EXPLANATION, "Explanation written while A's save was held"
    expect_save_starts(1, "edit during the pending save of text A")
    print("UI PASS: box edited to text B while A's save is held: still 'Saving…', Save disabled, old feedback cleared, "
          "no new save started, nothing written", flush=True)
    release_lesson_save("save of text A")
    root = wait_ui(lambda r: (lambda v: v.get("open") and not v["saving"] and v["save_button"] is True)(lesson_view(r)),
                   "save of text A finished: 'Saving…' gone and Save enabled again")
    view = lesson_view(root)
    stored = read_prefs().get("lesson001_explanation")
    if stored != a:
        raise AssertionError(f"Stored explanation is {stored!r}, expected text A {a!r} (the text at the Save tap)")
    if view["field"] != b:
        raise AssertionError(f"Explanation box shows {view['field']!r} after A's save, expected the edited text B {b!r}")
    if view["explanation_saved"]:
        raise AssertionError("'Explanation saved' shown although the text on screen (B) differs from the saved text (A)")
    expect_save_starts(1, "after the save of text A finished")
    print("UI PASS: A's save finished with B on screen: stored exactly A, box still B, 'Explanation saved' NOT shown, "
          "Save enabled", flush=True)
    # Save B.
    tap_lesson_control(LESSON_SAVE_BUTTON, "'Save and check my words' tapped for text B")
    view = lesson_view(hierarchy())
    if not (view["saving"] and view["save_button"] is False):
        raise AssertionError(f"Save of text B not seen pending: saving={view['saving']}, save button={view['save_button']}")
    assert read_prefs().get("lesson001_explanation") == a, "Text B written while 'Saving…' was still shown"
    expect_save_starts(2, "Save tap for text B")
    release_lesson_save("save of text B")
    wait_ui(lambda r: (lambda v: v.get("open") and not v["saving"] and v["explanation_saved"]
                       and v["field"] == b)(lesson_view(r)),
            "text B saved: 'Explanation saved — not reviewed' shown with text B in the box")
    # The automatic-feedback label is rendered directly below Save (MainActivity.kt). On the CI emulator after text B was
    # saved (PR #163 v3, run of 4dfeb6c) Save sat at [215,1574][638,1605], flush with the bottom of the scroll viewport
    # [183,336][897,1605], so the label was below the fold and missing from the hierarchy, although 'Explanation saved —
    # not reviewed' and text B were shown. Scroll down (bounded) until the label is on screen, then it is still required.
    find_in_lesson(lambda v: v["explain_label"],
                   "text B saved: the automatic-feedback label shown (scrolled into view if needed)")
    stored = read_prefs().get("lesson001_explanation")
    if stored != b:
        raise AssertionError(f"Stored explanation is {stored!r}, expected text B {b!r}")
    expect_save_starts(2, "after the save of text B finished")
    print("UI PASS: text B saved: stored exactly B, 'Explanation saved — not reviewed' shown", flush=True)
    launch_lesson_app(0)
    open_lesson("Lesson 001 reopened after the pending-edit restart")
    find_in_lesson(lambda v: v["field"] == b and v["explanation_saved"], "text B and its saved state restored after restart")
    assert lesson_progress(read_prefs().get("lesson001")) == (2, True, 1), "Quiz progress changed during the pending-edit step"
    tap(control(dialog_root(hierarchy()), LESSON_CLOSE))
    wait_ui(lambda r: not lesson_view(r).get("open") and has_text(r, "SYNTH_SHAI"), "Lesson 001 closed after the pending-edit step")
    assert history() == saved_lookup, "The pending-edit step changed the saved chat"
    print("UI PASS: pending-edit step left the saved chat unchanged", flush=True)


def lesson_signature(root):
    dialog = dialog_root(root)
    return None if dialog is None else tuple((label(n), n.get("bounds", "")) for n in dialog.iter("node"))


def scroll_lesson_to(towards_end, swipes=8):
    """Scroll the lesson to its start or end (bounded): stops when a swipe no longer changes what is on screen."""
    root = hierarchy()
    for _ in range(swipes):
        view = lesson_view(root)
        if not view.get("open"):
            raise AssertionError("Lesson 001 closed unexpectedly while scrolling")
        before = lesson_signature(root)
        if not scroll_lesson(towards_end, view):
            return view
        root = hierarchy()
        if lesson_signature(root) == before:
            break
    return lesson_view(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--generation-timeout", type=int, default=300)
    args = parser.parse_args()
    assert adb("shell", "getprop", "ro.kernel.qemu") == "1", "Refusing to clear data on a non-emulator device"
    assert args.model.stat().st_size == SIZE, "Wrong model fixture size"
    digest = hashlib.sha256()
    with args.model.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    assert digest.hexdigest() == SHA256, "Wrong model fixture hash"
    adb("shell", "run-as", APP, "id")  # Must be debuggable; no root/security bypass.
    adb("shell", "wm", "size", "1080x1920")
    adb("shell", "wm", "density", "420")
    # EMU-06 follow-up (Muskegon): airplane mode goes on BEFORE the app is first launched, so the no-model lookup and
    # Lesson 001 steps run offline. The original network state is restored by restore_network_state() when the script ends.
    remember_network_state()
    enter_airplane_mode()
    assert adb("shell", "pm", "clear", APP) == "Success", "Failed to reset disposable test app"
    root = launch()
    assert has_text(root, "Select the Qwen2.5-0.5B-Instruct Q4_K_M file"), "No-model state absent"
    assert control(root, "Send").get("enabled") == "false", "Send enabled without a model"
    # SYNTH code lookups (/codes, 333 ...) are local and work before a model is ready, so the input stays enabled;
    # Send stays disabled until there is a model or a recognized code (checked above with an empty draft).
    assert field(root).get("enabled") == "true", "Input should stay enabled without a model for local code lookups"
    assert control(root, "Select GGUF").get("enabled") == "true", "Model picker unavailable"
    assert has_text(root, NO_MODEL_HINT), "No-model code hint absent"
    print("UI PASS: real no-model screen, disabled Send, input open for local code lookups, hint shown", flush=True)
    tap(control(root, "Read my code: OFF"))
    root = wait_ui(lambda r: has_text(r, "Read my code: ON"), "source mode enabled")
    assert not has_text(root, NO_MODEL_HINT), "No-model hint shown in source mode"
    tap(control(root, "Choose section"))
    root = wait_ui(lambda r: has_text(r, "Use section"), "bundled source preview opened")
    assert any("package org.tuuwanasavi.synthshai" in label(n) for n in nodes(root)), "Actual source absent"
    tap(control(root, "Use section"))
    tap(control(hierarchy(), "Read my code: ON"))
    wait_ui(lambda r: has_text(r, "Read my code: OFF"), "source mode disabled before ordinary chat")
    # Offline Trust Test Pack (designed by SHAI and Mitch; written by Lil Sibling (Grok Bot) for Mitch):
    # without a model, a SYNTH code lookup is answered locally and saved, and ordinary text cannot be sent.
    # First CI run (2ad08e1) failed here: a fresh install has no preferences file yet. This is the one explicit
    # fresh-start check, so "absent" means empty; corrupt or unreadable preferences still fail visibly.
    assert not history(fresh_start=True), "Expected empty history before the no-model lookup"
    type_draft("333")
    assert control(hierarchy(), "Send").get("enabled") == "true", "Send disabled for a code without a model"
    tap(control(hierarchy(), "Send"))
    wait_ui(lambda r: any("DEFINE" in label(n) and "144 HOLD" in label(n) for n in nodes(r)), "no-model code lookup answered locally")
    saved_lookup = history()
    assert len(saved_lookup) == 2 and saved_lookup[0] == (True, "333"), "Lookup question not saved"
    assert saved_lookup[1][0] is False and "DEFINE" in saved_lookup[1][1], "Lookup reply not saved"
    assert not (read_prefs().get("chat_draft") or ""), "Draft not cleared after the lookup"
    type_draft("hello there")
    assert control(hierarchy(), "Send").get("enabled") == "false", "Send enabled for ordinary text without a model"
    print("UI PASS: no-model code lookup answered and saved; ordinary text keeps Send disabled", flush=True)
    # Round 5 (SHAI): restart and check RESTORATION here, BEFORE the model-fixture step below overwrites the preferences.
    adb("shell", "am", "force-stop", APP)
    launch()
    restored = wait_ui(lambda r: any("DEFINE" in label(n) and "144 HOLD" in label(n) for n in nodes(r)),
                       "no-model code lookup restored after restart")
    assert history() == saved_lookup, "Saved lookup changed during relaunch"
    assert read_prefs().get("chat_origins") == "v2|U;R", "Saved origins are not exactly v2|U;R after relaunch"
    assert any(label(n).startswith("SYSTEM NOTICE") for n in nodes(restored)), "Restored lookup is not shown with the SYSTEM NOTICE header"
    assert not any(label(n).startswith("SHAI · AI-generated") for n in nodes(restored)), "Restored lookup shown as AI text"
    print("UI PASS: code lookup restored after restart as a SYSTEM NOTICE (events v2|U;R)", flush=True)
    # EMU-06 (Pluto): Lesson 001 with no model, BEFORE the model fixture below overwrites the preferences.
    try:
        lesson001_steps(saved_lookup)
    finally:
        end_lesson_save_hold()  # never leave a held save (or a stray release token) behind, pass or fail
    # EMU-06 follow-up (Lil Sibling): explanation A/B pending edits, still with no model and before the overwrite below.
    try:
        lesson001_pending_edit_steps(saved_lookup)
    finally:
        end_lesson_save_hold()
    adb("shell", "am", "force-stop", APP)
    private_command(f"mkdir -p no_backup/verified-model shared_prefs; cat > {PRIVATE_MODEL}", input_file=args.model)
    actual = adb("shell", "run-as", APP, "sha256sum", PRIVATE_MODEL).split()[0]
    assert actual == SHA256, "On-emulator model fixture hash mismatch"
    fixture = b'<?xml version="1.0" encoding="utf-8"?><map><string name="uri">content://shai.test.fixture/unreadable</string></map>'
    private_command(f"cat > {PREFS}", data=fixture)
    print("FIXTURE: private model + URI seeded; no chats/replies seeded; NOT a SAF/import test", flush=True)
    require_airplane_mode("before the model steps")  # enabled at the start; the lesson and model steps all ran offline
    launch()
    generate(FIRST, 1, "peach", args.generation_timeout)
    completed = generate(SECOND, 2, "compass", args.generation_timeout)
    type_draft(DRAFT)
    deadline = time.monotonic() + 10
    while read_prefs().get("chat_draft") != DRAFT and time.monotonic() < deadline:
        time.sleep(0.2)
    assert read_prefs().get("chat_draft") == DRAFT, "Draft not saved before restart"
    check_chat_prefs(read_prefs(), origins=expected_origins(completed), draft=DRAFT)
    adb("shell", "am", "force-stop", APP)
    launch()
    root = wait_ui(lambda r: field(r).get("text") == DRAFT and has_text(r, completed[-1][1].strip()),
                   "draft and latest actual answer restored")
    assert history() == completed, "Saved conversation changed during relaunch"
    check_chat_prefs(read_prefs(), origins=expected_origins(completed), draft=DRAFT)
    print(f"UI PASS: saved origins exactly {expected_origins(completed)} and draft unchanged across restart", flush=True)
    # LazyColumn may not compose the first turn until scrolled. Saved roles/content
    # and visible final answer jointly establish restoration without a substring match.
    tap(control(root, "Clear chat"))
    root = wait_ui(lambda r: has_text(r, "Chat cleared"), "Clear chat acknowledged")
    assert not field(root).get("text", ""), "Clear chat left a draft"
    assert not history() and not read_prefs().get("chat_draft"), "Clear chat did not clear persistence"
    check_chat_prefs(read_prefs(), origins=None, draft=None)
    assert not any(has_text(root, text.strip()) for _, text in completed), "Old chat still visible after clear"
    adb("shell", "am", "force-stop", APP)
    root = launch()
    assert not field(root).get("text", "") and not history(), "Cleared state returned after restart"
    check_chat_prefs(read_prefs(), origins=None, draft=None)
    assert not any(has_text(root, text.strip()) for _, text in completed), "Cleared chat restored on screen"
    assert adb("shell", "settings", "get", "global", "airplane_mode_on") == "1"
    print("LOCAL CHAT SMOKE PASS: actual offline inference/followup, saved history/draft, restart and clear", flush=True)


if __name__ == "__main__":
    try:
        main()
    finally:
        restore_network_state()
