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
DALVIK_INVOKE = re.compile(r"^(?:\s*[0-9a-f]+:\s+(?:[0-9a-f]{4}\s+)+\|[0-9a-f]+:\s+|\s*)invoke-\w+(?:/range)?\s+\{[^}]*\},\s+(\[*L[^;]+;\.<init>:[^\s]+)")
INVOKE = re.compile(r"^(?:\s*[0-9a-f]+:\s+(?:[0-9a-f]{4}\s+)+\|[0-9a-f]+:\s+|\s*)invoke-\w+(?:/range)?\s+\{[^}]*\},\s+(\[*L[^;]+;\.([\w$]+):([^\s]+))")
SUPER = re.compile(r"^\s*Superclass\s+:\s+'([^']+)'\s*$")
CLASS = re.compile(r"^\s*Class descriptor\s+:\s+'([^']+)'\s*$")



DEXDUMP_SHA256 = "ef273cb9e5a01ccbba046ea7c80d73203f0c908d2779b4c58e21091753c86049"

def trusted_dexdump():
    import hashlib
    candidates = []
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(key)
        if root:
            candidates.append(pathlib.Path(root) / "build-tools/35.0.0/dexdump")
    seen = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        if path.is_symlink() or not path.is_file():
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest == DEXDUMP_SHA256:
            return str(path), None
    return None, "no trusted dexdump matched the pinned SHA-256"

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




INSN = re.compile(r"^\s*[0-9a-f]+:\s+(?:(?:[0-9a-f]{4}\s+)*[0-9a-f]{4}\s+)?\|\s*[0-9a-f]+:\s+(\S+)(?:\s+(.*))?$")
BARE_INSN = re.compile(r"^\s*(invoke-\S+|move-result-object|return-object)\b(.*)$")
ACCESS = re.compile(r"^\s*access\s+:\s+0x[0-9a-f]+\s+\(([^)]*)\)\s*$")
NAME = re.compile(r"^\s*name\s+:\s+'([^']+)'\s*$")


def instruction(line):
    """Opcode and operands of one dexdump instruction, or (None, None).

    Only the mnemonic after the '|offset:' prefix counts. Operand text, including a
    const-string, is never searched for an opcode or a call name (Claude F1 on v14).
    Bare synthetic lines that start with the opcode are accepted for unit fixtures.
    """
    m = INSN.match(line)
    if m:
        return m.group(1), m.group(2) or ""
    m = BARE_INSN.match(line)
    if m:
        return m.group(1), m.group(2) or ""
    return None, None


def dex_lines(text):
    """Split dexdump output only on \n.

    Python str.splitlines() also breaks on U+0085, U+2028 and U+2029, which dexdump
    prints raw inside string constants and static values (Claude F1 on v13b).
    """
    lines = text.split("\n")
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def problems_from_dump(text):
    current = None
    real = 0
    other = []
    generates = 0
    other_generate = []
    verified = []
    seen_main = False
    for line in dex_lines(text):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            if current == MAIN or current.startswith(MAIN_PREFIX + "$"):
                seen_main = True
            continue
        if current is None:
            continue
        inv = INVOKE.search(line)
        if inv and inv.group(2) == "withVerifiedModel" and "LocalEngineKt;.withVerifiedModel" in inv.group(1):
            verified.append(current)
        if inv and inv.group(2) == "generate" and "LocalEngine;.generate" in inv.group(1):
            generates += 1
            if not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
                other_generate.append(current)
        if not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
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
    problems = []
    if not seen_main:
        problems.append("MainActivity is not in the APK")
    if real != EXPECTED:
        problems.append("MainActivity has %d call(s) to ReplyGate.decide, expected exactly %d" % (real, EXPECTED))
    if other:
        problems.append("MainActivity calls decide on another owner or overload: %s" % ", ".join(sorted(set(other))))
    if generates != 1:
        problems.append("the APK has %d LocalEngine.generate call(s), expected exactly 1" % generates)
    if other_generate:
        problems.append("LocalEngine.generate is called outside MainActivity: %s" % ", ".join(sorted(set(other_generate))))
    if len(verified) != 1 or any(not (c == MAIN or c.startswith(MAIN_PREFIX + "$")) for c in verified):
        problems.append("withVerifiedModel invokes: %d, expected exactly 1 inside MainActivity" % len(verified))
    return problems




APP_PACKAGE = "Lorg/tuuwanasavi/synthshai/"
REFLECT_TARGETS = (
    "Ljava/lang/reflect/Method;.invoke:",
    "Ljava/lang/Class;.forName:",
    "Ljava/lang/Class;.getMethod:",
    "Ljava/lang/Class;.getDeclaredMethod:",
    "Ljava/lang/Class;.getField:",
    "Ljava/lang/Class;.getDeclaredField:",
    "Ljava/lang/ClassLoader;.loadClass:",
    "Ljava/lang/reflect/Field;.get:",
    "Ljava/lang/System;.load:",
    "Ljava/lang/Runtime;.loadLibrary:",
    "Ljava/lang/Runtime;.load:",
)


LIBRARY_PREFIXES = (
    "Lkotlin/",
    "Lkotlinx/",
    "Landroidx/",
    "Landroid/",
    "Ljava/",
    "Ljavax/",
    "Lcom/google/",
    "Lorg/intellij/",
    "Lorg/jetbrains/",
    "Ldalvik/",
)
CLASS_REFLECT_METHODS = {
    "forName",
    "getMethod", "getMethods",
    "getDeclaredMethod", "getDeclaredMethods",
    "getField", "getFields",
    "getDeclaredField", "getDeclaredFields",
    "getConstructor", "getConstructors",
    "getDeclaredConstructor", "getDeclaredConstructors",
    "newInstance",
}


def pinned_library_classes():
    path = pathlib.Path(__file__).resolve().parent / "guard-library-classes.txt"
    if not path.is_file():
        return None
    return set(path.read_text(encoding="utf-8").split())


def reflection_problems(text):
    """Muskegon R6: scan every app class, not only Lorg/tuuwanasavi/.

    Honest APK classes are under Lkotlin/, Lorg/intellij/, Lorg/jetbrains/ or
    Lorg/tuuwanasavi/. App classes outside Lorg/tuuwanasavi/ fail. Honest app
    classes call Class.getSimpleName and Object.getClass, which are not lookups,
    and LocalEngine calls System.loadLibrary.
    """
    library_classes = pinned_library_classes()
    if library_classes is None:
        return ["pinned library class set is missing"]
    current = None
    problems = []
    for line in dex_lines(text):
        s = SUPER.search(line)
        if s and current is not None and current.startswith("Lorg/tuuwanasavi/") and s.group(1).endswith("ClassLoader;"):
            problems.append("%s extends a ClassLoader: %s" % (current, s.group(1)))
            continue
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            if current.startswith("Lorg/tuuwanasavi/"):
                pass
            elif current.startswith(LIBRARY_PREFIXES):
                if current not in library_classes:
                    problems.append("%s is not in the pinned library class set" % current)
            else:
                problems.append("%s is an app class outside org.tuuwanasavi" % current)
            continue
        if current is None or (current.startswith(LIBRARY_PREFIXES) and current in library_classes):
            continue
        inv = INVOKE.search(line) or DALVIK_INVOKE.search(line)
        if not inv:
            continue
        target = inv.group(1)
        # 水銀 F2f: partition(".") keeps the trailing ';' on the owner, so compare the ';'-terminated form.
        owner, _, rest = target.partition(".")
        # Hope: an array owner such as [Ljava/lang/Class; is compared as its element type.
        while owner.startswith("["):
            owner = owner[1:]
        method = rest.split(":", 1)[0]
        # R37: a method named loadClass, findClass or defineClass is flagged even when the owner is not a ClassLoader.
        loader = (owner.endswith("ClassLoader;") and method == "<init>") or method in ("loadClass", "findClass", "defineClass")
        class_lookup = owner == "Ljava/lang/Class;" and method in CLASS_REFLECT_METHODS
        if (
            owner.startswith("Ljava/lang/reflect/")
            or owner.startswith("Ljava/lang/invoke/")
            or owner.startswith("Lkotlin/reflect/")
            or class_lookup
            or loader
            or "Ljava/lang/System;.load:" in target
            or "Ljava/lang/Runtime;.load" in target
        ):
            problems.append("%s uses reflection or a native load: %s" % (current, target))
        elif "Ljava/lang/System;.loadLibrary:" in target and current != "Lorg/tuuwanasavi/synthshai/LocalEngine;":
            problems.append("%s calls System.loadLibrary outside LocalEngine" % current)
    return problems



def _regs(operands):
    m = re.search(r"\{([^}]*)\}", operands)
    if not m:
        return []
    body = m.group(1).strip()
    if ".." in body:
        a, b = [x.strip() for x in body.split("..", 1)]
        if a[:1] in "vp" and b[:1] in "vp" and a[0] == b[0]:
            return ["%s%d" % (a[0], n) for n in range(int(a[1:]), int(b[1:]) + 1)]
        return []
    return [x.strip() for x in body.split(",") if x.strip()]


def _dest(operands):
    m = re.match(r"\s*([vp]\d+)\b", operands or "")
    return m.group(1) if m else None


def decoded_result_flows_to_decide(lines, i):
    """decodeToString result register must be the argument of ReplyGate.decide, whose result is returned.

    Expected opcodes, in order:
      move-result-object vX
      invoke-* {..., vX, ...}, ReplyGate.decide
      move-result-object vY
      return-object vY
    const-string operand text is not an opcode and cannot stand in for these.
    """
    seq = []
    for later in lines[i + 1:i + 12]:
        if CLASS.search(later) or NAME.search(later):
            break
        op, operands = instruction(later)
        if op is None:
            if later.strip().startswith("catches") or not later.strip():
                continue
            break
        seq.append((op, operands, later))
        if op == "return-object" or len(seq) >= 4:
            break
    if len(seq) < 4:
        return False
    op0, args0, _ = seq[0]
    op1, args1, line1 = seq[1]
    op2, args2, _ = seq[2]
    op3, args3, _ = seq[3]
    if op0 != "move-result-object":
        return False
    decoded = _dest(args0)
    inv = INVOKE.search(line1)
    if not op1.startswith("invoke-") or not inv:
        return False
    if not inv.group(1).startswith("Lorg/tuuwanasavi/synthshai/ReplyGate;.decide:(Ljava/lang/String;)"):
        return False
    if decoded is None or decoded not in _regs(args1):
        return False
    if op2 != "move-result-object":
        return False
    decided = _dest(args2)
    if op3 != "return-object" or decided is None or _dest(args3) != decided:
        return False
    return True


def generation_result_problems(text):
    """The decoded model output must be returned straight to ReplyGate.decide.

    In the MainActivity lambda that calls LocalEngine.generate, decodeToString must be
    followed only by move-result-object and then return-object. A capture such as
    .also { lastRaw = it } inserts a field write before the return.
    """
    current = None
    lines = dex_lines(text)
    problems = []
    decodes = 0
    for i, line in enumerate(lines):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            continue
        if current is None or not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
        op, _operands = instruction(line)
        inv = INVOKE.search(line)
        if not op or not op.startswith("invoke-") or not inv or inv.group(2) != "decodeToString":
            continue
        decodes += 1
        inv = INVOKE.search(line)
        if not inv or inv.group(1) != "Lkotlin/text/StringsKt;.decodeToString:([B)Ljava/lang/String;":
            problems.append("decodeToString is not Lkotlin/text/StringsKt;.decodeToString:([B)Ljava/lang/String;")
        ok = decoded_result_flows_to_decide(lines, i)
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
    for line in dex_lines(text):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            pending = None
            continue
        nm = re.search(r"^\s*name\s+:\s+'([^']+)'\s*$", line)
        if nm:
            pending = nm.group(1)
            continue
        acc = ACCESS.search(line)
        if pending == "generate" and current == "Lorg/tuuwanasavi/synthshai/LocalEngine;" and acc:
            found = True
            native = "NATIVE" in acc.group(1).split()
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
    for line in dex_lines(text):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            method = None
            continue
        nm = re.search(r"^\s*name\s+:\s+'([^']+)'\s*$", line)
        if nm:
            method = nm.group(1)
            continue
        if current is None or not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
        op, _operands = instruction(line)
        inv = INVOKE.search(line)
        if not op or not op.startswith("invoke-") or not inv:
            continue
        key = (current, method)
        slot = hits.setdefault(key, set())
        if inv.group(1).startswith("Lorg/tuuwanasavi/synthshai/LocalEngine;.generate:"):
            slot.add("generate")
        if inv.group(1) == "Lkotlin/text/StringsKt;.decodeToString:([B)Ljava/lang/String;":
            slot.add("decode")
        if inv.group(1).startswith("Lorg/tuuwanasavi/synthshai/ReplyGate;.decide:(Ljava/lang/String;)"):
            slot.add("decide")
    together = [k for k, v in hits.items() if {"generate", "decode", "decide"} <= v]
    if len(together) != 1:
        return ["generate, decodeToString and ReplyGate.decide are not in the same MainActivity lambda"]
    return []



def guarded_ctor_problems(text):
    """GuardedText may be constructed only inside ReplyGate."""
    current = None
    problems = []
    for line in dex_lines(text):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            continue
        op, _operands = instruction(line)
        ctor = DALVIK_INVOKE.search(line)
        if not op or not op.startswith("invoke-") or not ctor or "ReplyGate$GuardedText;.<init>" not in ctor.group(1):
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
    for line in dex_lines(text):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            pending = None
            continue
        nm = re.search(r"^\s*name\s+:\s+'([^']+)'\s*$", line)
        if nm:
            pending = nm.group(1)
            continue
        tm = re.search(r"^\s*type\s+:\s+'([^']+)'\s*$", line)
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
    # Pluto: do not trust --dexdump or a PR-controlled path. Use a dexdump whose
    # SHA-256 matches the pin in this trusted checker.
    dexdump, err = trusted_dexdump()
    if err:
        print("GUARD-CALLS VERIFY FAIL: %s" % err)
        return 1
    try:
        text = dexdump_text(find_apk(target), dexdump)
        found = problems_from_dump(text)
        found.extend(sink_type_problems(text))
        found.extend(generation_result_problems(text))
        found.extend(native_generate_problems(text))
        found.extend(same_lambda_problems(text))
        found.extend(guarded_ctor_problems(text))
        found.extend(reflection_problems(text))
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
