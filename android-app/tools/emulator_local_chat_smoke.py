#!/usr/bin/env python3
"""Real local-Qwen smoke test on a DISPOSABLE, already-booted Android emulator.

Usage: python3 emulator_local_chat_smoke.py /path/to/verified/qwen.gguf
Requires the installed debuggable x86_64 local-chat APK and adb on PATH.
This clears only this test package, then seeds app-private GGUF and preferences
with run-as. It tests actual inference/UI/persistence, NOT SAF selection, model
import/copy, or phone/ARM compatibility. No behavior mocks or scripted replies.
The fixture URI is deliberately unreadable: inference must use the verified
private model. No chats/replies are seeded. Airplane mode remains enabled.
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
    adb("shell", "am", "force-stop", APP)
    private_command(f"mkdir -p no_backup/verified-model shared_prefs; cat > {PRIVATE_MODEL}", input_file=args.model)
    actual = adb("shell", "run-as", APP, "sha256sum", PRIVATE_MODEL).split()[0]
    assert actual == SHA256, "On-emulator model fixture hash mismatch"
    fixture = b'<?xml version="1.0" encoding="utf-8"?><map><string name="uri">content://shai.test.fixture/unreadable</string></map>'
    private_command(f"cat > {PREFS}", data=fixture)
    print("FIXTURE: private model + URI seeded; no chats/replies seeded; NOT a SAF/import test", flush=True)
    adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
    adb("shell", "svc", "wifi", "disable")
    adb("shell", "svc", "data", "disable")
    assert adb("shell", "settings", "get", "global", "airplane_mode_on") == "1", "Airplane mode not enabled"
    launch()
    generate(FIRST, 1, "peach", args.generation_timeout)
    completed = generate(SECOND, 2, "compass", args.generation_timeout)
    type_draft(DRAFT)
    deadline = time.monotonic() + 10
    while read_prefs().get("chat_draft") != DRAFT and time.monotonic() < deadline:
        time.sleep(0.2)
    assert read_prefs().get("chat_draft") == DRAFT, "Draft not saved before restart"
    adb("shell", "am", "force-stop", APP)
    launch()
    root = wait_ui(lambda r: field(r).get("text") == DRAFT and has_text(r, completed[-1][1].strip()),
                   "draft and latest actual answer restored")
    assert history() == completed, "Saved conversation changed during relaunch"
    # LazyColumn may not compose the first turn until scrolled. Saved roles/content
    # and visible final answer jointly establish restoration without a substring match.
    tap(control(root, "Clear chat"))
    root = wait_ui(lambda r: has_text(r, "Chat cleared"), "Clear chat acknowledged")
    assert not field(root).get("text", ""), "Clear chat left a draft"
    assert not history() and not read_prefs().get("chat_draft"), "Clear chat did not clear persistence"
    assert not any(has_text(root, text.strip()) for _, text in completed), "Old chat still visible after clear"
    adb("shell", "am", "force-stop", APP)
    root = launch()
    assert not field(root).get("text", "") and not history(), "Cleared state returned after restart"
    assert not any(has_text(root, text.strip()) for _, text in completed), "Cleared chat restored on screen"
    assert adb("shell", "settings", "get", "global", "airplane_mode_on") == "1"
    print("LOCAL CHAT SMOKE PASS: actual offline inference/followup, saved history/draft, restart and clear", flush=True)


if __name__ == "__main__":
    main()
