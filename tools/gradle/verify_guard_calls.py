#!/usr/bin/env python3
"""Trusted bytecode check for voice reply routing (水銀).

Run from the BASE checkout, in the guard-dex job, on the uploaded APK:

    python3 trusted/tools/gradle/verify_guard_calls.py --artifact apk

Reads the APK's dex with dexdump. In MainActivity and its nested classes, there must be
exactly 3 invoke sites of org/tuuwanasavi/synthshai/ReplyGate.decide, and no invoke of
decide on any other owner.

Exit 0 and print GUARD-CALLS VERIFY OK, or exit 1 and print the problems.
"""
import argparse
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import zipfile

MAIN = "Lorg/tuuwanasavi/synthshai/MainActivity;"
MAIN_PREFIX = "Lorg/tuuwanasavi/synthshai/MainActivity"
REAL = "Lorg/tuuwanasavi/synthshai/ReplyGate;.decide:"
EXPECTED = 3
INVOKE = re.compile(r"invoke-\w+(?:/range)?\s+\{[^}]*\},\s+(L[^;]+;\.([\w$]+):([^\s]+))")
CLASS = re.compile(r"Class descriptor\s+:\s+'([^']+)'")


def dexdump_text(apk, dexdump):
    chunks = []
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(apk) as z:
        names = [n for n in z.namelist() if re.fullmatch(r"classes\d*\.dex", n)]
        if not names:
            raise ValueError("the APK has no classes.dex")
        for n in names:
            p = pathlib.Path(tmp) / n
            p.write_bytes(z.read(n))
            r = subprocess.run([dexdump, "-d", str(p)], capture_output=True)
            if r.returncode:
                raise ValueError("dexdump failed on %s" % n)
            # dexdump prints MUTF-8 string data, including surrogate bytes such as 0xed
            # from emoji const-strings (SynthCodeRegistry). Decode as bytes, never UTF-8.
            chunks.append(r.stdout.decode("utf-8", "surrogateescape"))
    return "\n".join(chunks)


def problems_from_dump(text):
    current = None
    real = 0
    other = []
    generates = 0
    seen_main = False
    for line in text.splitlines():
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            if current == MAIN or current.startswith(MAIN_PREFIX + "$"):
                seen_main = True
            continue
        if current is None:
            continue
        if not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
        inv = INVOKE.search(line)
        if not inv:
            continue
        target, method, desc = inv.group(1), inv.group(2), inv.group(3)
        if method == "decide" or method.startswith("decide$"):
            if target.startswith("Lorg/tuuwanasavi/synthshai/ReplyGate;.") and method == "decide" and desc.startswith("(Ljava/lang/String;)"):
                real += 1
            elif target.startswith("Lorg/tuuwanasavi/synthshai/ReplyGate;."):
                other.append(target)
            elif method == "decide" or method.startswith("decide$"):
                other.append(target)
            continue
        if method == "generate" and "LocalEngine;.generate" in target:
            generates += 1
    problems = []
    if not seen_main:
        problems.append("MainActivity is not in the APK")
    if real != EXPECTED:
        problems.append("MainActivity has %d call(s) to ReplyGate.decide, expected exactly %d" % (real, EXPECTED))
    if other:
        problems.append("MainActivity calls decide on another owner or overload: %s" % ", ".join(sorted(set(other))))
    if generates != 1:
        problems.append("MainActivity has %d LocalEngine.generate call(s), expected exactly 1" % generates)
    return problems




def generation_result_problems(text):
    """The decoded model output must be returned straight to ReplyGate.decide.

    In the MainActivity lambda that calls LocalEngine.generate, decodeToString must be
    followed only by move-result-object and then return-object. A capture such as
    .also { lastRaw = it } inserts a field write before the return.
    """
    current = None
    lines = text.splitlines()
    problems = []
    decodes = 0
    for i, line in enumerate(lines):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            continue
        if current is None or not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
        if "decodeToString:" not in line or "invoke-" not in line:
            continue
        decodes += 1
        seen_move = False
        saw_decide = False
        ok = False
        for later in lines[i + 1:i + 10]:
            if "Class descriptor" in later or later.strip().startswith("name"):
                break
            body = later.split("|", 1)[-1]
            if "move-result-object" in body:
                seen_move = True
                continue
            if "ReplyGate;.decide:" in body and "invoke-" in body:
                saw_decide = seen_move
                continue
            if "return-object" in body:
                ok = seen_move and saw_decide
                break
            if body.strip() and not body.strip().startswith("catches") and ":" in body:
                break
        if not ok:
            problems.append("decoded model output is not passed directly to ReplyGate.decide")
    if decodes != 1:
        problems.append("MainActivity has %d decodeToString call(s), expected exactly 1" % decodes)
    return problems


def native_generate_problems(text):
    """LocalEngine.generate must stay a native method, not a Kotlin wrapper."""
    current = None
    pending = None
    found = False
    native = False
    for line in text.splitlines():
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            pending = None
            continue
        nm = re.search(r"name\s+:\s+'([^']+)'", line)
        if nm:
            pending = nm.group(1)
            continue
        if pending == "generate" and current == "Lorg/tuuwanasavi/synthshai/LocalEngine;" and "access" in line:
            found = True
            native = "NATIVE" in line
            pending = None
    if not found:
        return ["LocalEngine.generate is missing from the APK"]
    if not native:
        return ["LocalEngine.generate is not a native method"]
    return []


def same_lambda_problems(text):
    """generate, decodeToString and ReplyGate.decide must sit in the same MainActivity method."""
    current = None
    method = None
    hits = {}
    for line in text.splitlines():
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            method = None
            continue
        nm = re.search(r"name\s+:\s+'([^']+)'", line)
        if nm:
            method = nm.group(1)
            continue
        if current is None or not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
        if "invoke-" not in line:
            continue
        key = (current, method)
        slot = hits.setdefault(key, set())
        if "LocalEngine;.generate:" in line:
            slot.add("generate")
        if "decodeToString:" in line:
            slot.add("decode")
        if "ReplyGate;.decide:" in line:
            slot.add("decide")
    together = [k for k, v in hits.items() if {"generate", "decode", "decide"} <= v]
    if len(together) != 1:
        return ["generate, decodeToString and ReplyGate.decide are not in the same MainActivity lambda"]
    return []



def guarded_ctor_problems(text):
    """GuardedText may be constructed only inside ReplyGate."""
    current = None
    problems = []
    for line in text.splitlines():
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            continue
        if "ReplyGate$GuardedText;.<init>" not in line or "invoke-" not in line:
            continue
        if current is None:
            continue
        if current == "Lorg/tuuwanasavi/synthshai/ReplyGate;" or current.startswith("Lorg/tuuwanasavi/synthshai/ReplyGate$"):
            continue
        problems.append("GuardedText is constructed outside ReplyGate in %s" % current)
    return problems


GUARDED = "Lorg/tuuwanasavi/synthshai/ReplyGate$GuardedText;"
SINK_TYPES = {
    ("Lorg/tuuwanasavi/synthshai/ReplyPanel;", "unreviewed"): "(" + GUARDED + ")V",
    ("Lorg/tuuwanasavi/synthshai/ReplyPanel;", "synthetic"): "(" + GUARDED + ")V",
    ("Lorg/tuuwanasavi/synthshai/ReplyPanel;", "approved"): "(" + GUARDED + ")V",
    ("Lorg/tuuwanasavi/synthshai/ReplyPanel;", "heldNotice"): "(" + GUARDED + ")V",
    ("Lorg/tuuwanasavi/synthshai/ReplyPanel;", "reviewed"): "(" + GUARDED + ")V",
    ("Lorg/tuuwanasavi/synthshai/ReviewedTurn;", "generated"): "(J" + GUARDED + ")Z",
}


def sink_type_problems(text):
    """Each display/save sink must take ReplyGate.GuardedText, not String."""
    current = None
    pending = None
    found = {}
    for line in text.splitlines():
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            pending = None
            continue
        nm = re.search(r"name\s+:\s+'([^']+)'", line)
        if nm:
            pending = nm.group(1)
            continue
        tm = re.search(r"type\s+:\s+'([^']+)'", line)
        if tm and pending and current:
            key = (current, pending)
            if key in SINK_TYPES:
                found.setdefault(key, set()).add(tm.group(1))
            pending = None
    problems = []
    for key, expected in SINK_TYPES.items():
        got = found.get(key)
        label = key[0] + "." + key[1]
        if not got:
            problems.append("%s is missing from the APK" % label)
        elif got != {expected}:
            problems.append("%s does not take only ReplyGate.GuardedText: %s" % (label, ", ".join(sorted(got))))
    return problems


def find_apk(artifact):
    artifact = pathlib.Path(artifact)
    if artifact.is_file():
        return artifact
    apk = artifact / "app-debug.apk"
    if not apk.is_file():
        raise ValueError("no app-debug.apk in %s" % artifact)
    return apk


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apk", type=pathlib.Path)
    ap.add_argument("--artifact", type=pathlib.Path)
    ap.add_argument("--dexdump", default=None)
    a = ap.parse_args(argv)
    target = a.apk or a.artifact
    if target is None:
        print("GUARD-CALLS VERIFY FAIL: pass --apk or --artifact")
        return 2
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or "/workspace/qwen_guard/tools/sdk"
    dexdump = a.dexdump or str(pathlib.Path(sdk) / "build-tools/35.0.0/dexdump")
    try:
        text = dexdump_text(find_apk(target), dexdump)
        found = problems_from_dump(text)
        found.extend(sink_type_problems(text))
        found.extend(generation_result_problems(text))
        found.extend(native_generate_problems(text))
        found.extend(same_lambda_problems(text))
        found.extend(guarded_ctor_problems(text))
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        print("GUARD-CALLS VERIFY FAIL: %s" % exc)
        return 1
    if found:
        for p in found:
            print("GUARD-CALLS VERIFY FAIL: " + p)
        return 1
    print("GUARD-CALLS VERIFY OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
