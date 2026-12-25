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
INVOKE = re.compile(r"invoke-\w+(?:/range)?\s+\{[^}]*\},\s+(L[^;]+;\.(\w+):)")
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
            r = subprocess.run([dexdump, "-d", str(p)], capture_output=True, text=True)
            if r.returncode:
                raise ValueError("dexdump failed on %s" % n)
            chunks.append(r.stdout)
    return "\n".join(chunks)


def problems_from_dump(text):
    current = None
    real = 0
    other = []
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
        target, method = inv.group(1), inv.group(2)
        if method != "decide":
            continue
        if target.startswith(REAL):
            real += 1
        else:
            other.append(target)
    problems = []
    if not seen_main:
        problems.append("MainActivity is not in the APK")
    if real != EXPECTED:
        problems.append("MainActivity has %d call(s) to ReplyGate.decide, expected exactly %d" % (real, EXPECTED))
    if other:
        problems.append("MainActivity calls decide on another owner: %s" % ", ".join(sorted(set(other))))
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
