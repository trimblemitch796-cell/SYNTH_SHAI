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
    # Hope: bare lines that start with an opcode are not dexdump output.
    # Real dexdump instructions always carry the '|offset:' prefix, so a bare
    # line is never treated as an instruction.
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
    regs = _regs(args1)
    # Jupiter (3): the decoded register must be the String argument, not merely
    # present in the register list (a virtual receiver can hold it instead).
    if decoded is None or not regs or regs[-1] != decoded:
        return False
    if op1.startswith("invoke-virtual") or op1.startswith("invoke-direct") or op1.startswith("invoke-interface"):
        if len(regs) != 2:
            return False
    elif len(regs) != 1:
        return False
    if op2 != "move-result-object":
        return False
    decided = _dest(args2)
    if op3 != "return-object" or decided is None or _dest(args3) != decided:
        return False
    return True



def _method_bounds(lines, i):
    start = 0
    for j in range(i, -1, -1):
        if NAME.search(lines[j]) or CLASS.search(lines[j]):
            start = j
            break
    end = len(lines)
    for j in range(i + 1, len(lines)):
        if NAME.search(lines[j]) or CLASS.search(lines[j]):
            end = j
            break
    return start, end


def _register_reads(op, operands):
    regs = []
    if op and op.startswith("invoke-"):
        regs.extend(_regs(operands))
    else:
        # destination is written; other registers are reads
        found = re.findall(r"\b[vp]\d+\b", operands or "")
        if found and op and not op.startswith("move-result"):
            regs.extend(found[1:] if op.startswith(("move", "const", "new-", "sget", "iget", "aget")) or op in ("move-result-object",) else found)
        elif found:
            regs.extend(found[1:])
    return regs


def generate_to_decode_problems(text):
    """generate result must be decoded immediately, and its register must not be read elsewhere.

    invoke LocalEngine.generate
    move-result-object vA
    invoke-static {vA}, StringsKt.decodeToString
    with no instruction between them. vA must not be read again before it is overwritten
    by the decode result, and must not be read after that except as the decode destination reuse.
    """
    current = None
    lines = dex_lines(text)
    problems = []
    generates = 0
    for i, line in enumerate(lines):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            continue
        if current is None or not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
        op, operands = instruction(line)
        inv = INVOKE.search(line)
        if not op or not op.startswith("invoke-") or not inv:
            continue
        if not inv.group(1).startswith("Lorg/tuuwanasavi/synthshai/LocalEngine;.generate:"):
            continue
        generates += 1
        nxt = None
        nxt2 = None
        seen = 0
        for later in lines[i+1:]:
            if CLASS.search(later) or NAME.search(later):
                break
            lop, largs = instruction(later)
            if lop is None:
                continue
            seen += 1
            if seen == 1:
                nxt = (lop, largs, later)
            elif seen == 2:
                nxt2 = (lop, largs, later)
                break
        if not nxt or nxt[0] != "move-result-object":
            problems.append("LocalEngine.generate is not followed immediately by move-result-object")
            continue
        reg = _dest(nxt[1])
        if not nxt2 or not nxt2[0].startswith("invoke-"):
            problems.append("generate result is not decoded immediately")
            continue
        inv2 = INVOKE.search(nxt2[2])
        if not inv2 or inv2.group(1) != "Lkotlin/text/StringsKt;.decodeToString:([B)Ljava/lang/String;":
            problems.append("generate result is not decoded immediately")
            continue
        if reg is None or _regs(nxt2[1]) != [reg]:
            problems.append("decodeToString does not read only the generate result register")
            continue
        start, end = _method_bounds(lines, i)
        # After the decode invoke, the next move-result-object overwrites the decoded string, not the bytes,
        # unless it writes a different register. Count reads of reg from after the decode call until overwritten.
        decode_index = None
        for j in range(i+1, end):
            if instruction(lines[j])[0] and lines[j] == nxt2[2]:
                decode_index = j
                break
        overwritten = False
        for j in range((decode_index or i) + 1, end):
            lop, largs = instruction(lines[j])
            if lop is None:
                if lines[j].strip().startswith("catches") and "(none)" not in lines[j]:
                    problems.append("generation method has a catch handler")
                continue
            if lop == "move-result-object" and _dest(largs) == reg and not overwritten:
                overwritten = True
                continue
            if overwritten:
                continue
            if reg in _register_reads(lop, largs) or (lop and lop.startswith("invoke-") and reg in _regs(largs)):
                problems.append("generate result register is read outside the decode")
                break
        for j in range(start, end):
            if lines[j].strip().startswith("catches") and "(none)" not in lines[j]:
                problems.append("generation method has a catch handler")
    if generates != 1:
        problems.append("MainActivity has %d LocalEngine.generate call(s) in bytecode, expected exactly 1" % generates)
    return problems



OFFSET = re.compile(r"\|([0-9a-f]+):")


def _offset(line):
    m = OFFSET.search(line)
    return int(m.group(1), 16) if m else None


def generation_method_return_and_handler_problems(text):
    """Every return in the generation method must be the decide result, and no handler may cover it."""
    current = None
    lines = dex_lines(text)
    problems = []
    for i, line in enumerate(lines):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            continue
        if current is None or not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
        op, operands = instruction(line)
        inv = INVOKE.search(line)
        if not op or not op.startswith("invoke-") or not inv:
            continue
        if not inv.group(1).startswith("Lorg/tuuwanasavi/synthshai/LocalEngine;.generate:"):
            continue
        start, end = _method_bounds(lines, i)
        returns = []
        for j in range(start, end):
            lop, largs = instruction(lines[j])
            if lop and lop.startswith("return"):
                returns.append((j, lop, largs))
        if len(returns) != 1 or returns[0][1] != "return-object":
            problems.append("generation method has %d return(s), expected exactly one return-object of the decide result" % len(returns))
        # handlers
        gen_off = _offset(line)
        ret_off = _offset(lines[returns[0][0]]) if returns else None
        j = start
        while j < end:
            if lines[j].strip().startswith("catches") and "(none)" not in lines[j]:
                problems.append("generation method has a catch handler")
                k = j + 1
                while k < end and (lines[k].startswith(" ") or lines[k].strip().startswith("0x")):
                    rng = re.search(r"0x([0-9a-f]+)\s*-\s*0x([0-9a-f]+)", lines[k])
                    if rng and gen_off is not None and ret_off is not None:
                        a, b = int(rng.group(1), 16), int(rng.group(2), 16)
                        if a <= gen_off <= b or a <= ret_off <= b:
                            problems.append("a catch handler covers the generation sequence")
                    k += 1
            j += 1
    return problems



def strict_worker_sequence_problems(text):
    """Muskegon: the generate method must be exactly this consecutive sequence:

      invoke LocalEngine.generate
      move-result-object vB
      invoke-static {vB} StringsKt.decodeToString
      move-result-object vX
      invoke ReplyGate.decide with vX as the String argument
      move-result-object vY
      return-object vY

    The honest APK calls generate with invoke-virtual (LocalEngine is an object),
    so any invoke-* of that exact target is accepted for step 1.
    vB may not be read except by the decode. vX may not be read except as decide's argument.
    The method catches table must be (none). Applied to the method that contains generate.
    """
    current = None
    lines = dex_lines(text)
    problems = []
    found = 0
    for i, line in enumerate(lines):
        m = CLASS.search(line)
        if m:
            current = m.group(1)
            continue
        if current is None or not (current == MAIN or current.startswith(MAIN_PREFIX + "$")):
            continue
        op, operands = instruction(line)
        inv = INVOKE.search(line)
        if not op or not op.startswith("invoke-") or not inv:
            continue
        if not inv.group(1).startswith("Lorg/tuuwanasavi/synthshai/LocalEngine;.generate:"):
            continue
        found += 1
        start, end = _method_bounds(lines, i)
        insns = []
        for j in range(i, end):
            lop, largs = instruction(lines[j])
            if lop is None:
                continue
            insns.append((j, lop, largs, lines[j]))
        if len(insns) < 7:
            problems.append("generation method does not have the seven-instruction worker sequence")
            continue
        seq = insns[:7]
        ok = True
        if seq[1][1] != "move-result-object":
            ok = False
        vb = _dest(seq[1][2])
        inv2 = INVOKE.search(seq[2][3])
        if not seq[2][1].startswith("invoke-") or not inv2 or inv2.group(1) != "Lkotlin/text/StringsKt;.decodeToString:([B)Ljava/lang/String;":
            ok = False
        elif vb is None or _regs(seq[2][2]) != [vb]:
            ok = False
        if seq[3][1] != "move-result-object":
            ok = False
        vx = _dest(seq[3][2])
        inv4 = INVOKE.search(seq[4][3])
        if not seq[4][1].startswith("invoke-") or not inv4 or not inv4.group(1).startswith("Lorg/tuuwanasavi/synthshai/ReplyGate;.decide:(Ljava/lang/String;)"):
            ok = False
        else:
            regs = _regs(seq[4][2])
            if vx is None or not regs or regs[-1] != vx:
                ok = False
        if seq[5][1] != "move-result-object":
            ok = False
        vy = _dest(seq[5][2])
        if seq[6][1] != "return-object" or vy is None or _dest(seq[6][2]) != vy:
            ok = False
        if not ok:
            problems.append("generation method is not the exact generate, decode, decide, return sequence")
        # extra reads of vB while it holds the bytes: only the decode invoke
        if vb is not None:
            for j, lop, largs, raw in insns[2:]:
                if j == seq[2][0]:
                    continue
                if lop == "move-result-object" and _dest(largs) == vb:
                    break
                reads = _regs(largs) if lop.startswith("invoke-") else _register_reads(lop, largs)
                if vb in reads:
                    problems.append("generate result register is read outside decodeToString")
                    break
        if vx is not None:
            for j, lop, largs, raw in insns[4:]:
                if j == seq[4][0]:
                    reads = _regs(largs)
                    if reads.count(vx) > 1:
                        problems.append("decoded string register is read outside the decide argument")
                    continue
                if lop == "move-result-object" and _dest(largs) == vx:
                    break
                reads = _regs(largs) if lop.startswith("invoke-") else _register_reads(lop, largs)
                if vx in reads and not (lop == "return-object" and False):
                    problems.append("decoded string register is read outside the decide argument")
                    break
        catches = [lines[j].strip() for j in range(start, end) if lines[j].strip().startswith("catches")]
        if catches != ["catches       : (none)"] and not (len(catches) == 1 and catches[0].endswith("(none)")):
            problems.append("generation method catches table is not (none)")
    if found != 1:
        problems.append("MainActivity has %d LocalEngine.generate call(s) in bytecode, expected exactly 1" % found)
    return problems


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



def native_lib_problems(apk):
    """Reject any native library in the APK other than lib/<abi>/libshai_local.so.

    This does not prove libshai_local.so was built from the pinned C++.
    """
    problems = []
    with zipfile.ZipFile(apk) as z:
        names = z.namelist()
        libs = [n for n in names if n.endswith(".so") or n.startswith("lib/")]
        payloads = []
        for n in names:
            parts = n.split("/")
            if len(parts) == 3 and parts[0] == "lib" and parts[2] == "libshai_local.so":
                continue
            if re.fullmatch(r"classes\d*\.dex", n):
                continue
            data = z.read(n)[:4]
            if data == b"\x7fELF" or data.startswith(b"dex\n") or data.startswith(b"PK\x03\x04"):
                payloads.append(n)
    for n in libs:
        parts = n.split("/")
        if len(parts) == 3 and parts[0] == "lib" and parts[2] == "libshai_local.so":
            continue
        problems.append("APK contains unexpected native entry %s" % n)
    for n in payloads:
        problems.append("APK contains a native or archive payload in %s" % n)
    return problems



def native_jni_export_problems(apk):
    """Fallback for native integrity: libshai_local.so may define only one Java_ export.

    This does not prove the library was built from the pinned C++.
    """
    import struct
    problems = []
    with zipfile.ZipFile(apk) as z:
        names = [n for n in z.namelist() if n.endswith("/libshai_local.so")]
        blobs = [(n, z.read(n)) for n in names]
    for name, data in blobs:
        if data[:4] != b"\x7fELF" or data[4] != 2:
            problems.append("%s is not a 64-bit ELF library" % name)
            continue
        e_shoff = struct.unpack_from("<Q", data, 40)[0]
        e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
        secs = []
        for i in range(e_shnum):
            off = e_shoff + i * e_shentsize
            secs.append(struct.unpack_from("<IIQQQQIIQQ", data, off))
        def sec_name(n):
            base = secs[e_shstrndx][4]
            end = data.index(b"\0", base + n)
            return data[base + n:end]
        dynsym = dynstr = None
        for s in secs:
            nm = sec_name(s[0])
            if nm == b".dynsym":
                dynsym = s
            elif nm == b".dynstr":
                dynstr = s
        if dynsym is None or dynstr is None:
            problems.append("%s has no dynamic symbol table" % name)
            continue
        found = []
        count = dynsym[5] // 24
        for i in range(count):
            off = dynsym[4] + i * 24
            st_name, st_info, st_other, st_shndx = struct.unpack_from("<IBBH", data, off)
            if st_shndx == 0:
                continue
            end = data.index(b"\0", dynstr[4] + st_name)
            sym = data[dynstr[4] + st_name:end].decode("ascii", "replace")
            if sym.startswith("Java_"):
                found.append(sym)
        if found != ["Java_org_tuuwanasavi_synthshai_LocalEngine_generate"]:
            problems.append("%s exports Java_ symbols %s, expected only LocalEngine.generate" % (name, found))
    return problems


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
        found.extend(generate_to_decode_problems(text))
        found.extend(generation_method_return_and_handler_problems(text))
        found.extend(strict_worker_sequence_problems(text))
        found.extend(native_generate_problems(text))
        found.extend(same_lambda_problems(text))
        found.extend(guarded_ctor_problems(text))
        found.extend(native_lib_problems(find_apk(target)))
        found.extend(native_jni_export_problems(find_apk(target)))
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
