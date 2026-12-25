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


def routing_problems(root=ROOT):
    root = pathlib.Path(root)
    voice = root / "android-voice-research"
    if not voice.is_dir():
        return []   # no voice app on this branch: nothing to route
    problems = []
    main_path, gate_path = voice / MAIN, voice / GATE
    for p in (main_path, gate_path):
        if not p.is_file():
            problems.append("%s is missing" % p.relative_to(root).as_posix())
    if problems:
        return problems
    try:
        main = _code(main_path)
        gate = _code(gate_path)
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
        if star and not star.group(1).startswith("android."):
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
    for p in sorted(src.rglob("*.kt")):
        if p in (main_path, gate_path):
            continue
        try:
            code = _code(p)
        except Exception as exc:
            problems.append("cannot lex %s: %s: %s" % (p.relative_to(root).as_posix(), type(exc).__name__, exc))
            continue
        others += len(_DECIDE.findall(code))
        rel = p.relative_to(root).as_posix()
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
