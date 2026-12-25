"""G1 (Claude, PR #190 review): every voice model-reply display, save and speak path must go through ReplyGate.decide.

Reads Kotlin source only, through the hardened lexer (android-app/tools/kotlin_lexer.py), so a call written in a
comment, a string, a char literal or a backquoted identifier never counts. Fails closed when a file cannot be read
or lexed.

What it checks in android-voice-research/app/src/main:
  1. MainActivity.kt has exactly EXPECTED_MAIN_DECIDE (3) real ReplyGate.decide(...) calls, each assigned to a
     val (val gate = ReplyGate.decide(x)).
  2. Each of those results is used: within the same block, before the next decide, the code reads gate.held or
     gate.speakable, and on the held path returns or shows only the gate's own notice.
  3. No other way to build a decision: ReplyGate.Decision(...) may appear only inside ReplyGate.kt, and no local
     object, class or function named ReplyGate may shadow it.
  4. ReplyGate.kt itself still calls OutputGuard.guard, and GuardedSpeaker.say still calls ReplyGate.decide and
     returns Outcome.HELD when there is nothing speakable.
  5. The speech engine is reached only through GuardedSpeaker: tts speak( appears once, inside the GuardedSpeaker
     constructed in MainActivity.kt.
  6. Every other voice source file has no ReplyGate.decide call except ReplyGate.kt, so a new caller is noticed
     (EXPECTED_OTHER_DECIDE = 0).
"""
import importlib.util
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PKG = "app/src/main/java/org/tuuwanasavi/synthshai/"
MAIN = PKG + "MainActivity.kt"
GATE = PKG + "ReplyGate.kt"
EXPECTED_MAIN_DECIDE = 3
EXPECTED_GATE_DECIDE = 1
EXPECTED_OTHER_DECIDE = 0
EXPECTED_ENGINE_SPEAK = 1

_DECIDE = re.compile(r"\bReplyGate\s*\.\s*decide\s*\(")
_ASSIGNED = re.compile(r"\bva[lr]\s+(\w+)\s*(?::\s*ReplyGate\s*\.\s*Decision\s*)?=\s*ReplyGate\s*\.\s*decide\s*\(")
_DECISION_CTOR = re.compile(r"\bReplyGate\s*\.\s*Decision\s*\(")
_SHADOW = re.compile(r"\b(?:object|class|fun|typealias)\s+ReplyGate\b")
_IMPORT_SHADOW = re.compile(r"^\s*import\s+[\w.`]+(?:\s+as\s+ReplyGate|\.ReplyGate)\s*$")
_ALLOWED_STAR = frozenset({"android.os", "android.speech", "android.speech.tts", "android.widget"})
_STAR_IMPORT = re.compile(r"^\s*import\s+([\w.`]+)\.\*\s*$")
_EXTENSION_DECIDE = re.compile(r"\bfun\s+ReplyGate\s*\.\s*decide\s*\(")
_ENGINE = re.compile(r"\btts\s*!!\s*\.\s*speak\s*\(|\btts\s*\?\.\s*speak\s*\(|\btts\s*\.\s*speak\s*\(")


def _lexer():
    spec = importlib.util.spec_from_file_location("guard_routing_kotlin_lexer",
                                                  pathlib.Path(__file__).resolve().parent / "kotlin_lexer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _code(path):
    return _lexer().code_only(path.read_text(encoding="utf-8"))


def _block_end(code, start):
    """End of the innermost block that starts before start: the next unmatched '}' at or after start, or len."""
    depth = 0
    for i in range(start, len(code)):
        c = code[i]
        if c == "{":
            depth += 1
        elif c == "}":
            if depth == 0:
                return i
            depth -= 1
    return len(code)



ALLOWED_MEMBERS = frozenset({"decide", "PLAYBACK_HOLD_NOTICE"})
_FORBIDDEN_BEFORE = frozenset({"val", "var", "fun", "object", "class", "interface", "typealias", "as", ".", "::", "@"})
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|::|[()\[\]{}.,;:@<>?=+\-*/%!&|^~#]|\S")


def _tokens(text, lexer):
    """Token list from lexer segments. Comments are dropped. Backquoted identifiers keep their name.
    Strings are kept as string tokens so Class.forName("...") can be seen."""
    out = []
    for kind, a, b in lexer.segments(text):
        piece = text[a:b]
        if kind == "comment":
            continue
        if kind == "ident":
            out.append(("ident", piece[1:-1]))
        elif kind == "string":
            out.append(("string", piece))
        elif kind == "char":
            out.append(("char", piece))
        else:
            for m in _TOKEN.finditer(piece):
                tok = m.group(0)
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tok):
                    out.append(("ident", tok))
                else:
                    out.append(("sym", tok))
    return out


def whitelist_problems(text, rel, lexer):
    """Token whitelist for every voice source except ReplyGate.kt."""
    problems = []
    toks = _tokens(text, lexer)
    for i, (kind, name) in enumerate(toks):
        prev = toks[i - 1] if i else (None, None)
        nxt = toks[i + 1] if i + 1 < len(toks) else (None, None)
        nxt2 = toks[i + 2] if i + 2 < len(toks) else (None, None)
        if kind == "string" and "ReplyGate" in name and prev[1] == "(" and i >= 2 and toks[i - 2][1] == "forName":
            problems.append("%s reflects on ReplyGate through Class.forName" % rel)
        if kind != "ident":
            continue
        if name == "Decision":
            problems.append("%s names Decision outside ReplyGate.kt" % rel)
        if name != "ReplyGate":
            continue
        if prev[1] in _FORBIDDEN_BEFORE:
            problems.append("%s uses ReplyGate after %s, which can shadow the gate" % (rel, prev[1]))
            continue
        if nxt[1] == "::":
            problems.append("%s uses a ReplyGate callable or class reference" % rel)
            continue
        if not (nxt[1] == "." and nxt2[0] == "ident" and nxt2[1] in ALLOWED_MEMBERS):
            problems.append("%s uses ReplyGate other than ReplyGate.decide or ReplyGate.PLAYBACK_HOLD_NOTICE" % rel)
            continue
        after = toks[i + 3] if i + 3 < len(toks) else (None, None)
        if after[1] in ("::",) or (after[1] == "." and i + 4 < len(toks) and toks[i + 4][1] in ("class", "javaClass")):
            problems.append("%s reflects on a ReplyGate member" % rel)
    # .javaClass on the gate is covered above. Also reject a bare ::class right after ReplyGate, already covered by ::.
    return problems


GRADLE_PINS = {
    "android-voice-research/app/build.gradle.kts": "a4e0893d11e6a2901330612c4e646aea5d59ead0d45a310108d0105ebeb89d11",
    "android-voice-research/build.gradle.kts": "c2a1c2908c5ce008b2b24d9761e3cd5c5c213a83505eecd97f82093282a3f37c",
    "android-voice-research/settings.gradle.kts": "6f64028b7c6c9ea03d3e1ddecd2cfa4b01f9c7682c112d9482da5594a3fff123",
    "android-voice-research/gradle.properties": "dcf5f697ac8a80e22832d368917886d748cb37525407a228335e1624b41ea189",
    "android-voice-research/linux-cli/build.gradle.kts": "8509c1eb87d13d24c7a152025994f532108bd161e4de09241e01f82fee71887d",
}
_OUTPUTGUARD_DECL = re.compile(r"\b(?:object|class|interface|typealias|val|var|fun)\s+OutputGuard\b")


def _one_arg_decide_problems(text, rel, lexer):
    """Each ReplyGate.decide call in MainActivity must pass exactly one argument."""
    problems = []
    toks = _tokens(text, lexer)
    for i, (kind, name) in enumerate(toks):
        if kind != "ident" or name != "ReplyGate":
            continue
        if i + 3 >= len(toks) or toks[i + 1][1] != "." or toks[i + 2][1] != "decide" or toks[i + 3][1] != "(":
            continue
        depth = 0
        commas = 0
        args = 0
        j = i + 4
        while j < len(toks):
            t = toks[j][1]
            if t in "([{":
                depth += 1
            elif t in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif t == "," and depth == 0:
                commas += 1
            elif depth == 0:
                args += 1
            j += 1
        if commas or args != 1:
            problems.append("%s calls ReplyGate.decide with other than exactly one argument" % rel)
    return problems


def _module_problems(root, voice):
    import hashlib
    problems = []
    for p in sorted(voice.rglob("*")):
        if p.is_file() and p.suffix.lower() == ".java":
            problems.append("%s is a Java source in the voice app" % p.relative_to(root).as_posix())
    for rel, digest in GRADLE_PINS.items():
        path = root / rel
        if not path.is_file():
            problems.append("%s is missing" % rel)
            continue
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != digest:
            problems.append("%s differs from the reviewed voice build file" % rel)
    return problems

def routing_problems(root=ROOT):
    root = pathlib.Path(root)
    voice = root / "android-voice-research"
    if not voice.is_dir():
        return ["android-voice-research is missing"]
    problems = []
    main_path, gate_path = voice / MAIN, voice / GATE
    for p in (main_path, gate_path):
        if not p.is_file():
            problems.append("%s is missing" % p.relative_to(root).as_posix())
    if problems:
        return problems
    try:
        lexer = _lexer()
        main = lexer.code_only(main_path.read_text(encoding="utf-8"))
        gate = lexer.code_only(gate_path.read_text(encoding="utf-8"))
        problems.extend(whitelist_problems(main_path.read_text(encoding="utf-8"), "MainActivity.kt", lexer))
        problems.extend(_one_arg_decide_problems(main_path.read_text(encoding="utf-8"), "MainActivity.kt", lexer))
        problems.extend(_module_problems(root, voice))
        if _OUTPUTGUARD_DECL.search(gate):
            problems.append("ReplyGate.kt declares its own OutputGuard")
    except Exception as exc:
        return ["cannot lex the voice sources: %s: %s" % (type(exc).__name__, exc)]

    if _SHADOW.search(main):
        problems.append("MainActivity.kt declares its own ReplyGate, which can shadow the guard gate")
    if _DECISION_CTOR.search(main):
        problems.append("MainActivity.kt builds a ReplyGate.Decision directly instead of calling ReplyGate.decide")
    # Muskegon B2: an import can make the name ReplyGate mean another object.
    # The real gate is in the same package, so MainActivity never needs to import it.
    for line in main.splitlines():
        if _IMPORT_SHADOW.match(line):
            problems.append("MainActivity.kt imports a different ReplyGate: %s" % line.strip())
        star = _STAR_IMPORT.match(line)
        if star and star.group(1) not in _ALLOWED_STAR:
            problems.append("MainActivity.kt star-imports %s, which can bring in another ReplyGate" % star.group(1))
    if _EXTENSION_DECIDE.search(main):
        problems.append("MainActivity.kt declares an extension decide on ReplyGate")

    calls = list(_DECIDE.finditer(main))
    if len(calls) != EXPECTED_MAIN_DECIDE:
        problems.append("MainActivity.kt has %d ReplyGate.decide call(s), expected exactly %d"
                        % (len(calls), EXPECTED_MAIN_DECIDE))
    assigned = list(_ASSIGNED.finditer(main))
    if len(assigned) != len(calls):
        problems.append("MainActivity.kt has %d ReplyGate.decide call(s) whose result is not assigned to a val"
                        % (len(calls) - len(assigned)))
    starts = [m.start() for m in calls]
    for m in assigned:
        name = m.group(1)
        end = _block_end(main, m.end())
        later = [s for s in starts if s > m.end()]
        if later:
            end = min(end, later[0])
        window = main[m.end():end]
        held = re.search(r"\b%s\s*\.\s*held\b" % re.escape(name), window)
        speakable = re.search(r"\b%s\s*\.\s*speakable\b" % re.escape(name), window)
        if not (held or speakable):
            line = main.count("\n", 0, m.start()) + 1
            problems.append("MainActivity.kt line %d: the ReplyGate.decide result '%s' is not checked (no %s.held or %s.speakable)"
                            % (line, name, name, name))
            continue
        if held and not re.search(r"\bif\s*\(\s*%s\s*\.\s*held\s*\)\s*\{?[^{}]*\breturn\b" % re.escape(name), window) \
                and not re.search(r"\bif\s*\(\s*%s\s*\.\s*held\s*\)" % re.escape(name), window):
            problems.append("MainActivity.kt: %s.held is read but does not decide a branch" % name)
        if speakable and not re.search(r"\b%s\s*\.\s*speakable\s*\?:" % re.escape(name), window):
            problems.append("MainActivity.kt: %s.speakable is read without the ?: hold path" % name)

    # ReplyGate itself. 水銀 bypass B: the public decide(raw) can become a pass-through while
    # OutputGuard.guard still appears later, in GuardedSpeaker's default argument. Require the public
    # one-argument decide to hand its own input to OutputGuard.guard, and the internal decide to use
    # that guard's result.
    public_decide = re.search(
        r"\bfun\s+decide\s*\(\s*raw\s*:\s*String\?\s*\)\s*:\s*Decision\s*=\s*decide\s*\(\s*raw\s*\)\s*\{\s*OutputGuard\s*\.\s*guard\s*\(\s*it\s*\)\s*\}",
        gate)
    if not public_decide:
        problems.append("ReplyGate.kt: the public decide(raw) does not call OutputGuard.guard on its own input")
    internal_decide = re.search(
        r"\bfun\s+decide\s*\(\s*raw\s*:\s*String\?\s*,\s*guard\s*:\s*\(\s*String\?\s*\)\s*->\s*OutputGuard\s*\.\s*Guarded\s*\)\s*:\s*Decision\s*=\s*try\s*\{\s*val\s+(\w+)\s*=\s*guard\s*\(\s*raw\s*\)",
        gate)
    if not internal_decide:
        problems.append("ReplyGate.kt: the internal decide does not run the guard on raw")
    else:
        gname = internal_decide.group(1)
        body = gate[internal_decide.end():internal_decide.end() + 400]
        if not re.search(r"\bif\s*\(\s*%s\s*\.\s*held\s*\)\s*Decision\s*\(\s*true\s*,\s*%s\s*\.\s*text\s*,\s*null\s*\)\s*else\s*Decision\s*\(\s*false\s*,\s*%s\s*\.\s*text\s*,\s*%s\s*\.\s*text\s*\)"
                         % (gname, gname, gname, gname), body):
            problems.append("ReplyGate.kt: the internal decide does not turn the guard result into a held or allowed decision")
    if not re.search(r"\bOutputGuard\s*\.\s*guard\s*\(", gate):
        problems.append("ReplyGate.kt no longer calls OutputGuard.guard")
    gate_calls = list(_DECIDE.finditer(gate))
    if len(gate_calls) != EXPECTED_GATE_DECIDE:
        problems.append("ReplyGate.kt has %d ReplyGate.decide call(s), expected exactly %d (GuardedSpeaker.say)"
                        % (len(gate_calls), EXPECTED_GATE_DECIDE))
    if not re.search(r"\bspeakable\s*\?:\s*run\s*\{[^{}]*return\s+Outcome\s*\.\s*HELD", gate):
        problems.append("ReplyGate.kt: GuardedSpeaker.say no longer returns Outcome.HELD when nothing is speakable")

    # speech engine only through GuardedSpeaker
    engine = list(_ENGINE.finditer(main))
    if len(engine) != EXPECTED_ENGINE_SPEAK:
        problems.append("MainActivity.kt calls the speech engine %d time(s), expected exactly %d" % (len(engine), EXPECTED_ENGINE_SPEAK))
    speakers = list(re.finditer(r"\bGuardedSpeaker\s*\(", main))
    if len(speakers) != 1:
        problems.append("MainActivity.kt constructs GuardedSpeaker %d time(s), expected exactly 1" % len(speakers))
    elif engine and not (speakers[0].start() < engine[0].start()):
        problems.append("MainActivity.kt reaches the speech engine outside the GuardedSpeaker it constructs")

    # other callers, and shadowing declarations in any voice source (Muskegon B2)
    src = voice / "app/src/main"
    others = 0
    for p in sorted(q for q in src.rglob("*") if q.is_file() and q.suffix.lower() == ".kt"):
        if p in (main_path, gate_path):
            continue
        try:
            code = _code(p)
        except Exception as exc:
            problems.append("cannot lex %s: %s: %s" % (p.relative_to(root).as_posix(), type(exc).__name__, exc))
            continue
        others += len(_DECIDE.findall(code))
        rel = p.relative_to(root).as_posix()
        problems.extend(whitelist_problems(p.read_text(encoding="utf-8"), rel, _lexer()))
        if _SHADOW.search(code):
            problems.append("%s declares its own ReplyGate, which can shadow the guard gate" % rel)
        if _DECISION_CTOR.search(code):
            problems.append("%s builds a ReplyGate.Decision directly" % rel)
        if _EXTENSION_DECIDE.search(code):
            problems.append("%s declares an extension decide on ReplyGate" % rel)
        for line in code.splitlines():
            if _IMPORT_SHADOW.match(line):
                problems.append("%s imports a different ReplyGate: %s" % (rel, line.strip()))
    if others != EXPECTED_OTHER_DECIDE:
        problems.append("other voice sources have %d ReplyGate.decide call(s), expected %d; review the new caller" % (others, EXPECTED_OTHER_DECIDE))

    # Model-reply display and save sinks must be fed by the gate's own text, a pinned number of times.
    sinks = {
        "panel.unreviewed(": (r"\bpanel\s*\.\s*unreviewed\s*\(", r"\bpanel\s*\.\s*unreviewed\s*\(\s*gate\s*\.\s*display\s*\)", 1),
        "panel.synthetic(": (r"\bpanel\s*\.\s*synthetic\s*\(", r"\bpanel\s*\.\s*synthetic\s*\(\s*gate\s*\.\s*display\s*\)", 1),
        "panel.approved(": (r"\bpanel\s*\.\s*approved\s*\(", r"\bpanel\s*\.\s*approved\s*\(\s*allowed\s*\)", 1),
        "review.generated(": (r"\breview\s*\.\s*generated\s*\(", r"\breview\s*\.\s*generated\s*\(\s*t\s*,\s*gate\s*\.\s*display\s*\)", 1),
        "panel.heldNotice(": (r"\bpanel\s*\.\s*heldNotice\s*\(", r"\bpanel\s*\.\s*heldNotice\s*\(\s*(?:notice|gate\s*\.\s*display)\s*\)", 2),
    }
    for label, (any_call, guarded, expected) in sinks.items():
        n = len(re.findall(any_call, main))
        if n != expected:
            problems.append("MainActivity.kt calls %s %d time(s), expected exactly %d" % (label, n, expected))
        if guarded is not None:
            g = len(re.findall(guarded, main))
            if g != expected:
                problems.append("MainActivity.kt: %s is not fed only by the guard's own text (%d of %d guarded)" % (label, g, expected))
    # The approved text shown and passed on to speech must be the speakable value of the gate.
    if not re.search(r"\bva[lr]\s+allowed\s*=\s*gate\s*\.\s*speakable\s*\?:", main):
        problems.append("MainActivity.kt: 'allowed' is not taken from gate.speakable")
    if not re.search(r"\bprepareTts\s*\(\s*token\s*,\s*allowed\s*\)", main):
        problems.append("MainActivity.kt: speak() does not pass the guarded 'allowed' text on to prepareTts")
    return problems
