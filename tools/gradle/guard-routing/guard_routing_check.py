"""
Gradle pins are hard-coded in this trusted checker, not in a file the PR can edit, so a PR cannot change the expected Gradle hashes by editing its own copy.
G1 (Claude, PR #190 review): every voice model-reply display, save and speak path must go through ReplyGate.decide.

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



ALLOWED_MEMBERS = frozenset({"decide", "PLAYBACK_HOLD_NOTICE", "GuardedText", "FIXED_SPEECH_TEST"})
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
        arg_names = []
        depth = 0
        j = i + 4
        while j < len(toks):
            t = toks[j][1]
            if t in "([{":
                depth += 1
            elif t in ")]}":
                if depth == 0:
                    break
                depth -= 1
            else:
                arg_names.append(t)
            j += 1
        worker_arg = arg_names[:1] == ["LocalEngine"] and "generate" in arg_names and "decodeToString" in arg_names[-4:]
        if commas or (tuple(arg_names) not in (("text",), ("text", ".", "text")) and not worker_arg):
            problems.append("%s calls ReplyGate.decide with other than exactly one argument" % rel)
        # Muskegon N1: a trailing lambda calls the internal two-argument decide.
        if j + 1 < len(toks) and toks[j][1] == ")" and toks[j + 1][1] == "{":
            problems.append("%s calls ReplyGate.decide with a trailing lambda" % rel)
        # Jupiter: a scope function on the decide result can replace the Decision.
        k = j + 1
        while k < len(toks) and toks[k][1] == ")":
            k += 1
        if k < len(toks) and toks[k][1] in (".", "!!", "?."):
            problems.append("%s chains a call or assertion onto a ReplyGate.decide result" % rel)
        if k + 1 < len(toks) and toks[k][1] == "!" and toks[k + 1][1] == "!":
            problems.append("%s chains a call or assertion onto a ReplyGate.decide result" % rel)
    return problems



# Muskegon R2: a sink written as gate.display can still be fed by a rebound gate
# (S12 val gate = gate.copy(...), S13 a nested val gate, S15 a nested val allowed,
# or a lambda parameter named gate). Each tracked name may be bound only by its
# honest declaration, and every sink argument must be one exact honest expression.
TRACKED_BINDINGS = {
    # name: (honest declaration count, honest declaration token sequence)
    "gate": (2, ("val", "gate", "=", "ReplyGate", ".", "decide", "(")),
    "allowed": (1, ("val", "allowed", "=", "gate", ".", "speakable")),
    "notice": (0, None),
}
# notice is the parameter of holdSpeech, declared once.
NOTICE_PARAM = ("fun", "holdSpeech", "(", "notice", ":", "ReplyGate", ".", "GuardedText", ")")

# Sink calls in MainActivity.kt. Each entry: (receiver or None, method) -> list of allowed argument tuples, with counts.
SINK_CALLS = {
    ("panel", "unreviewed"): [(("gate", ".", "display"), 1)],
    ("panel", "synthetic"): [(("gate", ".", "display"), 1)],
    ("panel", "approved"): [(("allowed",), 1)],
    ("panel", "heldNotice"): [(("notice",), 1), (("gate", ".", "display"), 1)],
    ("review", "generated"): [(("t", ",", "gate", ".", "display"), 1)],
    ("panel", "reviewed"): [(("text",), 1)],
    (None, "holdSpeech"): [
        (("ReplyGate", ".", "PLAYBACK_HOLD_NOTICE"), 1),
        (("speaker", ".", "heldNotice"), 1),
        (("gate", ".", "display"), 1),
    ],
    ("speaker", "say"): [(("text", ".", "text"), 1)],
    (None, "prepareTts"): [
        (("token", ",", "allowed"), 1),
        (("t", ",", "text"), 1),
        (("t", ",", "ReplyGate", ".", "FIXED_SPEECH_TEST"), 1),
    ],
}


def _names(toks):
    return [name for _, name in toks]


def _binding_problems(text, lexer):
    problems = []
    toks = _tokens(text, lexer)
    names = _names(toks)
    for name, (expected, honest) in TRACKED_BINDINGS.items():
        decls = []
        for i, n in enumerate(names):
            if n != name:
                continue
            prev = names[i - 1] if i else None
            nxt = names[i + 1] if i + 1 < len(names) else None
            prev2 = names[i - 2] if i >= 2 else None
            if prev in ("val", "var"):
                decls.append(i)
            nxt2 = names[i + 2] if i + 2 < len(names) else None
            if nxt == "->" or (nxt == "-" and nxt2 == ">"):
                if not (name == "gate" and i >= 5 and tuple(names[i-5:i+2]) == ("result", ".", "fold", "(", "{", "gate", "-") and nxt2 == ">"):
                    problems.append("MainActivity.kt binds %s as a lambda parameter" % name)
            # { gate, other -> } or { other, gate -> }: the name is in a lambda parameter list
            if nxt in (",", ":") or prev == ",":
                j = i + 1
                while j < len(names) and names[j] not in ("{", "}", ";"):
                    if names[j] == "-" and j + 1 < len(names) and names[j + 1] == ">":
                        # a comma-separated parameter list ends at -> only if no '=' intervenes
                        segment = names[i:j]
                        if "=" not in segment and "(" not in segment:
                            problems.append("MainActivity.kt binds %s as a lambda parameter" % name)
                        break
                    if names[j] == "=" :
                        break
                    j += 1
            if nxt == ":" and prev in ("(", ","):
                if name != "notice":
                    problems.append("MainActivity.kt binds %s as a parameter" % name)
            if nxt == "in" and prev in ("(", ","):
                problems.append("MainActivity.kt binds %s in a for loop" % name)
            if prev == "as":
                problems.append("MainActivity.kt aliases another name as %s" % name)
            if nxt == "." and i + 2 < len(names) and names[i + 2] == "copy":
                problems.append("MainActivity.kt copies %s, which can replace its guarded text" % name)
            if nxt == "=" and prev not in ("val", "var") and prev != ".":
                # plain reassignment, or a named argument written as name =
                if not (prev in ("(", ",") and nxt == "="):
                    problems.append("MainActivity.kt reassigns %s" % name)
            # destructuring: val (gate, ...) or val (_, gate)
            if prev in ("(", ",") and prev2 in ("val", "var", "(", ",") and nxt in (",", ")"):
                # only flag if an opening destructuring paren is nearby after val/var
                j = i - 1
                while j >= 0 and names[j] not in ("val", "var", "{", "}", ";"):
                    if names[j] == "(" and j > 0 and names[j - 1] in ("val", "var"):
                        problems.append("MainActivity.kt destructures into %s" % name)
                        break
                    j -= 1
        if len(decls) != expected:
            problems.append("MainActivity.kt declares %s %d time(s), expected exactly %d honest binding(s)" % (name, len(decls), expected))
        if honest is not None:
            good = 0
            for i in decls:
                window = tuple(names[i - 1:i - 1 + len(honest)])
                if window == honest:
                    good += 1
            if good != expected:
                problems.append("MainActivity.kt has %d honest binding(s) of %s, expected exactly %d" % (good, name, expected))
    # notice parameter: exactly the holdSpeech declaration
    joined = names
    count = 0
    L = len(NOTICE_PARAM)
    for i in range(len(joined) - L + 1):
        if tuple(joined[i:i + L]) == NOTICE_PARAM:
            count += 1
    if count != 1:
        problems.append("MainActivity.kt declares holdSpeech(notice: String) %d time(s), expected exactly 1" % count)
    return problems


def _call_args(toks, open_index):
    """Return (argument token lists, index after the closing paren) or (None, ...)."""
    depth = 0
    args = [[]]
    i = open_index
    while i < len(toks):
        kind, name = toks[i]
        if name in "([{":
            depth += 1
            if depth > 1:
                args[-1].append((kind, name))
        elif name in ")]}":
            depth -= 1
            if depth == 0:
                if args == [[]]:
                    return [], i + 1
                return args, i + 1
            args[-1].append((kind, name))
        elif name == "," and depth == 1:
            args.append([])
        else:
            args[-1].append((kind, name))
        i += 1
    return None, len(toks)


def _sink_argument_problems(text, lexer):
    problems = []
    toks = _tokens(text, lexer)
    names = _names(toks)
    found = {key: [] for key in SINK_CALLS}
    for i, n in enumerate(names):
        for (recv, method) in SINK_CALLS:
            if n != method:
                continue
            if recv is None:
                if i and names[i - 1] in (".", "fun"):
                    continue
                if i + 1 >= len(names) or names[i + 1] != "(":
                    continue
                if i and names[i - 1] == "::":
                    problems.append("MainActivity.kt takes a callable reference to %s" % method)
                    continue
                open_at = i + 1
            else:
                if i < 2 or names[i - 1] != "." or names[i - 2] != recv:
                    # a sink method reached through another receiver or :: is not the honest call
                    if i >= 1 and names[i - 1] in (".", "::") and i + 1 < len(names) and names[i + 1] == "(":
                        problems.append("MainActivity.kt calls %s through %s, not %s" % (method, names[i - 2] if i >= 2 else "?", recv))
                    elif i >= 1 and names[i - 1] == "::":
                        problems.append("MainActivity.kt takes a callable reference to %s" % method)
                    continue
                if i + 1 >= len(names) or names[i + 1] != "(":
                    continue
                open_at = i + 1
            args, _ = _call_args(toks, open_at)
            if args is None:
                problems.append("MainActivity.kt has an unclosed %s call" % method)
                continue
            flat = []
            for k, arg in enumerate(args):
                if k:
                    flat.append(",")
                flat.extend(name for _, name in arg)
            found[(recv, method)].append(tuple(flat))
    for key, allowed in SINK_CALLS.items():
        label = ".".join(x for x in key if x)
        got = found[key]
        expected_n = sum(c for _, c in allowed)
        if len(got) != expected_n:
            problems.append("MainActivity.kt calls %s %d time(s), expected exactly %d" % (label, len(got), expected_n))
        for expr, count in allowed:
            n = sum(1 for g in got if g == expr)
            if n != count:
                problems.append("MainActivity.kt: %s is not fed only by %s (%d of %d)" % (label, " ".join(expr), n, count))
        allowed_exprs = {expr for expr, _ in allowed}
        for g in got:
            if g not in allowed_exprs:
                problems.append("MainActivity.kt: %s is called with %s, which is not an allowed argument" % (label, " ".join(g)))
    return problems



# 水銀 F2: raw model text must not reach any sink, including unpinned ones such as details/evidence.
# Inside each gated scope the raw parameter may appear only in the pinned calls below.
RAW_SCOPES = (
    {
        "label": "result.fold({gate->...})",
        "header": ("result", ".", "fold", "(", "{", "gate", "-", ">"),
        "raw": "response",
        "open": "{",
        "allowed": (
            ("ReplyGate", ".", "decide", "(", "response", ")"),
        ),
    },
    {
        "label": "speak(token, text)",
        "header": ("fun", "speak", "(", "token", ":", "Long", ",", "text", ":", "String", ")"),
        "raw": "text",
        "open": "{",
        "allowed": (
            ("ReplyGate", ".", "decide", "(", "text", ")"),
        ),
    },
    {
        "label": "prepareTts(t, text, after)",
        "header": ("fun", "prepareTts", "(", "t", ":", "Long", ",", "text", ":", "ReplyGate", ".", "GuardedText", ",", "after", ":", "(", ")", "-", ">", "Unit", ")"),
        "raw": "text",
        "open": "{",
        "allowed": (
            ("ReplyGate", ".", "decide", "(", "text", ".", "text", ")"),
            ("speaker", ".", "say", "(", "text", ".", "text", ")"),
        ),
    },
)


def _scope_end(names, start, opener):
    pairs = {"{": "}", "(": ")"}
    closer = pairs[opener]
    depth = 0
    for i in range(start, len(names)):
        if names[i] == opener:
            depth += 1
        elif names[i] == closer:
            depth -= 1
            if depth == 0:
                return i
    return None


def _raw_name_problems(text, lexer):
    problems = []
    toks = _tokens(text, lexer)
    names = _names(toks)
    for scope in RAW_SCOPES:
        header = scope["header"]
        hits = [i for i in range(len(names) - len(header) + 1) if tuple(names[i:i + len(header)]) == header]
        if len(hits) != 1:
            problems.append("MainActivity.kt has %d pinned scope header(s) for %s, expected exactly 1" % (len(hits), scope["label"]))
            continue
        start = hits[0]
        # body opens at the header brace for a lambda, or the next { for a function
        if "{" in header:
            open_at = start + header.index("{")
        else:
            open_at = None
            for j in range(start + len(header), len(names)):
                if names[j] == "{":
                    open_at = j
                    break
                if names[j] == "=":
                    break
            if open_at is None:
                problems.append("MainActivity.kt: cannot find the body of %s" % scope["label"])
                continue
        end = _scope_end(names, open_at, "{")
        if end is None:
            problems.append("MainActivity.kt: cannot find the end of %s" % scope["label"])
            continue
        raw = scope["raw"]
        allowed_spans = set()
        for form in scope["allowed"]:
            L = len(form)
            for i in range(open_at, end - L + 1):
                if tuple(names[i:i + L]) == form:
                    for k, part in enumerate(form):
                        if part == raw:
                            allowed_spans.add(i + k)
        header_param = None
        if "{" in header and raw in header:
            header_param = start + header.index(raw)
        for i in range(open_at, end + 1):
            if names[i] != raw:
                continue
            if i in allowed_spans or i == header_param:
                continue
            problems.append("MainActivity.kt uses raw %s outside its pinned ReplyGate.decide call in %s" % (raw, scope["label"]))
        # string templates inside the scope can carry the raw name without a code token
        for kind, name in toks[open_at:end + 1]:
            if kind == "string" and "$" in name and re.search(r"\b%s\b" % re.escape(raw), name):
                problems.append("MainActivity.kt interpolates raw %s inside %s" % (raw, scope["label"]))
    return problems


def _lookalike_and_inline_problems(text, rel, lexer):
    problems = []
    toks = _tokens(text, lexer)
    for kind, a, b in lexer.segments(text):
        if kind != "code":
            continue
        piece = text[a:b]
        for ch in piece:
            if ord(ch) > 127 and (ch.isalpha() or ch == "_"):
                problems.append("%s uses a non-ASCII identifier character %r, which can look like a gate name" % (rel, ch))
                break
    names = _names(toks)
    if "inline" in names or "crossinline" in names or "noinline" in names:
        problems.append("%s uses inline, crossinline or noinline, which can wrap ReplyGate.decide" % rel)
    return problems


def _guarded_ctor_problems(text, rel, lexer):
    """GuardedText is internal so the module can compile, but only ReplyGate.kt may construct it."""
    if rel.endswith("ReplyGate.kt"):
        return []
    problems = []
    names = _names(_tokens(text, lexer))
    for i, n in enumerate(names):
        if n != "GuardedText":
            continue
        if i + 1 < len(names) and names[i + 1] == "(":
            problems.append("%s constructs GuardedText; only ReplyGate.kt may do that" % rel)
    return problems



def _matching_paren(names, open_at):
    depth = 0
    for j in range(open_at, len(names)):
        if names[j] == "(":
            depth += 1
        elif names[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    return None


def _direct_decode_problems(text, lexer):
    """Whitelist: ReplyGate.decide(LocalEngine.generate(<args>).decodeToString()).

    Nothing may sit between generate(...) and .decodeToString(), and the generate
    result must not be assigned to a variable. Generate arguments are evaluated
    before the call returns, so they cannot read the result; a nested generate is
    already rejected by the exactly-one generate rule.
    """
    names = _names(_tokens(text, lexer))
    problems = []
    found = 0
    for i, n in enumerate(names):
        if n != "generate" or i < 2 or names[i-1] != "." or names[i-2] != "LocalEngine":
            continue
        found += 1
        if i < 5 or names[i-5:i-2] != ["ReplyGate", ".", "decide"] or names[i-3] != "(":
            # names[i-5:i] should be ReplyGate . decide ( LocalEngine
            pass
        prefix_ok = i >= 6 and names[i-6:i-1] == ["ReplyGate", ".", "decide", "(", "LocalEngine"]
        if not prefix_ok:
            problems.append("MainActivity.kt does not call ReplyGate.decide(LocalEngine.generate(...).decodeToString()) directly")
        if i + 1 >= len(names) or names[i+1] != "(":
            problems.append("MainActivity.kt generate is not a direct call")
            continue
        close = _matching_paren(names, i + 1)
        if close is None:
            problems.append("MainActivity.kt generate call is not closed")
            continue
        tail = names[close+1:close+6]
        if tail != [".", "decodeToString", "(", ")", ")"]:
            problems.append("MainActivity.kt does not decode the generate result immediately")
    if found != 1:
        problems.append("MainActivity.kt has %d LocalEngine.generate call(s), expected exactly 1" % found)
    # F2: a try that encloses the worker can save raw text in its catch.
    try_depth = []
    depth = 0
    for i, n in enumerate(names):
        if n == "{":
            depth += 1
        elif n == "}":
            depth -= 1
            if try_depth and depth < try_depth[-1]:
                try_depth.pop()
        elif n == "try":
            try_depth.append(depth + 1)
        elif n == "generate" and i >= 2 and names[i-2] == "LocalEngine" and try_depth:
            problems.append("MainActivity.kt wraps the generation worker in try/catch")
    return problems


def _generation_shape_problems(text, lexer):
    """水銀 F2b: raw generated text must not exist as a String in MainActivity.
    The only generate/decodeToString result is the direct argument of ReplyGate.decide inside runCatching.
    """
    problems = []
    toks = _tokens(text, lexer)
    names = _names(toks)
    if sum(1 for i,n in enumerate(names) if n=="generate" and i and names[i-1]==".") != 1:
        problems.append("MainActivity.kt names generate %d time(s), expected exactly 1" % names.count("generate"))
    if names.count("decodeToString") != 1:
        problems.append("MainActivity.kt calls decodeToString %d time(s), expected exactly 1" % names.count("decodeToString"))
    if "response" in names:
        problems.append("MainActivity.kt still names response, which can carry raw model text")
    for i, n in enumerate(names):
        if n in ("also", "let") and i and names[i-1] == ".":
            problems.append("MainActivity.kt uses .%s, which can capture raw model text" % n)
        if n == "decodeToString" and names[i+1:i+6] != ["(", ")", ")", "}", "}"]:
            problems.append("MainActivity.kt does not pass decodeToString directly to ReplyGate.decide")
        if n == "details" and i + 2 < len(names) and names[i+1] == "=" and names[i+2] == "result":
            problems.append("MainActivity.kt assigns details from result, which is not a pinned display string")
    prefix = ("val", "result", "=", "runCatching", "{", "withVerifiedModel")
    hits = sum(1 for i in range(len(names)-len(prefix)+1) if tuple(names[i:i+len(prefix)]) == prefix)
    if hits != 1:
        problems.append("MainActivity.kt has %d pinned worker form(s) val result=runCatching{withVerifiedModel(...){...ReplyGate.decide(...)}}, expected exactly 1" % hits)
    fold = ("result", ".", "fold", "(", "{", "gate", "-", ">")
    folds = sum(1 for i in range(len(names)-len(fold)+1) if tuple(names[i:i+len(fold)]) == fold)
    if folds != 1:
        problems.append("MainActivity.kt has %d result.fold({gate->...}) form(s), expected exactly 1" % folds)
    return problems



def _fold_sink_problems(text, lexer):
    """Muskegon R3: inside result.fold, details, stage and callbacks are string literals,
    and loop.error messages are string literals or the ModelFailureNotice template.
    """
    problems = []
    names = _names(_tokens(text, lexer))
    start = None
    for i in range(len(names) - 2):
        if names[i:i + 3] == ["result", ".", "fold"]:
            start = i
            break
    if start is None:
        return ["MainActivity.kt has no result.fold"]
    depth = 0
    end = len(names)
    seen = False
    for j in range(start, len(names)):
        if names[j] == "(":
            depth += 1
            seen = True
        elif names[j] == ")":
            depth -= 1
            if seen and depth == 0:
                end = j
                break
    body = names[start:end]

    def is_string(tok):
        return isinstance(tok, str) and len(tok) >= 2 and tok[0] in ('"', "'")

    for i, n in enumerate(body):
        if n in ("details", "stage", "callbacks") and i + 1 < len(body) and body[i + 1] == "=":
            if i + 2 >= len(body) or not is_string(body[i + 2]):
                problems.append("MainActivity.kt assigns %s inside result.fold from something other than a string literal" % n)
        # Pluto v9: details += raw, and plusAssign, are not the '=' form above.
        if n in ("details", "stage", "callbacks") and i + 2 < len(body) and body[i + 1] in ("+", "-", "*", "/", "%") and body[i + 2] == "=":
            problems.append("MainActivity.kt compound-assigns %s inside result.fold" % n)
        if n in ("details", "stage", "callbacks") and i + 2 < len(body) and body[i + 1] == "." and body[i + 2] in ("plusAssign", "minusAssign", "timesAssign", "divAssign", "remAssign"):
            problems.append("MainActivity.kt compound-assigns %s inside result.fold" % n)
        if n == "error" and i and body[i - 1] == "." and i + 1 < len(body) and body[i + 1] == "(":
            if i + 4 >= len(body) or body[i + 3] != ",":
                problems.append("MainActivity.kt calls loop.error inside result.fold without a pinned message")
                continue
            msg = body[i + 4]
            if not is_string(msg):
                problems.append("MainActivity.kt calls loop.error inside result.fold with a message that is not a string literal")
    return problems


VOICE_PATH_ALLOWLIST = {
    "android-voice-research/.gitignore",
    "android-voice-research/ANDROID_LOGIN_PREFLIGHT.md",
    "android-voice-research/BUILD_MATRIX.md",
    "android-voice-research/CONFIRMED_REPLY_08.md",
    "android-voice-research/LOCAL_CHAT_REVIEW_034.md",
    "android-voice-research/README.md",
    "android-voice-research/REVIEWED_QWEN_09.md",
    "android-voice-research/V023_INTEGRATED_UPDATE_20261107.md",
    "android-voice-research/VOICE_OUTPUT_GUARD.md",
    "android-voice-research/app/build.gradle.kts",
    "android-voice-research/app/src/main/AndroidManifest.xml",
    "android-voice-research/app/src/main/cpp/CMakeLists.txt",
    "android-voice-research/app/src/main/cpp/LoadDiagnostics.h",
    "android-voice-research/app/src/main/cpp/ModelFilePreflight.h",
    "android-voice-research/app/src/main/cpp/chat.cpp",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/AndroidMicrophonePort.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ConfirmedFixedReply.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/GenerationExitInfo.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/LocalEngine.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/MicrophoneProbe.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/OfflineReplies.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/RecognitionTiming.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyPanel.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReviewedTurn.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/UshaiVoiceGate.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/VerifiedModelStore.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/VoiceLoop.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/auth/AndroidPkcePreflight.kt",
    "android-voice-research/app/src/main/res/raw/llama_license.txt",
    "android-voice-research/app/src/main/res/values/strings.xml",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/ChatHistoryCodecTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/ConfirmedFixedReplyTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/Gate3DisplayFixesTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/GenerationExitInfoTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/MicrophoneProbeTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/OfflineRepliesTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/PlaybackHoldNoticeTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/RecognitionTimingTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/ReplyGateTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/ReplyPanelTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/ReviewedTurnTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/UshaiVoiceGateTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/VerifiedModelStoreTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/VoiceLoopTest.kt",
    "android-voice-research/app/src/test/java/org/tuuwanasavi/synthshai/auth/AndroidPkcePreflightTest.kt",
    "android-voice-research/app/src/test/resources/ushai-oracle.tsv",
    "android-voice-research/build.gradle.kts",
    "android-voice-research/gradle.properties",
    "android-voice-research/linux-cli/build.gradle.kts",
    "android-voice-research/linux-cli/src/main/kotlin/org/tuuwanasavi/synthshai/LinuxOfflineChat.kt",
    "android-voice-research/linux-cli/src/test/kotlin/org/tuuwanasavi/synthshai/LinuxOfflineCliTest.kt",
    "android-voice-research/native-tests/LOAD_DIAGNOSTICS.md",
    "android-voice-research/native-tests/load_diagnostics_test.cpp",
    "android-voice-research/native-tests/model_file_preflight_test.cpp",
    "android-voice-research/settings.gradle.kts",
    "android-voice-research/tools/emulator_local_chat_smoke.py",
    "android-voice-research/tools/emulator_quiz_smoke.py",
}


def _build_config_problems(root, voice):
    """水銀 F-G1: Gradle 8.9 prefers settings.gradle / build.gradle over the pinned .kts files,
    and buildSrc/ runs automatically. Reject every build-script or Gradle-config file under
    android-voice-research/ that is not one of GRADLE_PINS, plus prebuilt native libraries.

    Allowed, and hash-pinned below: the five GRADLE_PINS.
    Rejected: any other *.gradle or *.gradle.kts, anything under buildSrc/ or gradle/,
    init scripts, local.properties, any extra gradle.properties, *.so, *.a, and jniLibs/.
    """
    problems = []
    pins = set(GRADLE_PINS)
    for p in sorted(voice.rglob("*")):
        rel = p.relative_to(root).as_posix()
        parts = p.relative_to(voice).parts
        if (p.is_file() or p.is_symlink()) and rel not in VOICE_PATH_ALLOWLIST:
            problems.append("%s is not in the voice path allowlist" % rel)
        name = p.name.lower()
        if "buildsrc" in [x.lower() for x in parts]:
            problems.append("%s is under buildSrc, which Gradle runs automatically" % rel)
            continue
        if parts and parts[0].lower() == "gradle":
            problems.append("%s is under gradle/, which is not a pinned wrapper" % rel)
            continue
        if "jnilibs" in [x.lower() for x in parts]:
            problems.append("%s is under jniLibs, which can package a prebuilt native library" % rel)
            continue
        if not p.is_file() and not p.is_symlink():
            continue
        if name.endswith(".gradle") or name.endswith(".gradle.kts"):
            if rel not in pins:
                problems.append("%s is a build script that is not pinned" % rel)
            continue
        if name == "local.properties" or (name == "gradle.properties" and rel not in pins):
            problems.append("%s is a Gradle properties file that is not pinned" % rel)
            continue
        if name.endswith(".so") or name.endswith(".a"):
            problems.append("%s is a prebuilt native library" % rel)
    return problems


def _module_problems(root, voice):
    import hashlib
    problems = []
    for p in sorted(voice.rglob("*")):
        if p.is_file() and p.suffix.lower() == ".java":
            problems.append("%s is a Java source in the voice app" % p.relative_to(root).as_posix())
    problems.extend(_build_config_problems(root, voice))
    for rel, digest in GRADLE_PINS.items():
        path = root / rel
        if not path.is_file():
            problems.append("%s is missing" % rel)
            continue
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != digest:
            problems.append("%s differs from the reviewed voice build file" % rel)
    return problems


def _panel_overload_problems(root):
    """Reject a raw String overload of a ReplyPanel display sink."""
    path = pathlib.Path(root) / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyPanel.kt"
    if not path.is_file():
        return ["ReplyPanel.kt is missing"]
    text = path.read_text(encoding="utf-8")
    problems = []
    for name in ("unreviewed", "synthetic", "approved", "heldNotice", "reviewed"):
        decls = re.findall(r"\bfun\s+%s\s*\(([^)]*)\)" % name, text)
        if len(decls) != 1:
            problems.append("ReplyPanel.kt declares %s %d time(s), expected exactly 1" % (name, len(decls)))
        for decl in decls:
            if "GuardedText" not in decl or re.search(r":\s*String\b", decl):
                problems.append("ReplyPanel.kt %s does not take only ReplyGate.GuardedText" % name)
    return problems


def _model_access_problems(root, voice):
    """水銀 F2d: outside LocalEngine.kt, LocalEngine and withVerifiedModel appear only
    at the pinned MainActivity worker call. No other external fun, loadLibrary, or reflection.
    """
    problems = []
    src = voice / "app/src/main"
    main_rel = "MainActivity.kt"
    for p in sorted(q for q in src.rglob("*") if q.is_file() and q.suffix.lower() == ".kt"):
        if p.name == "LocalEngine.kt":
            continue
        text = p.read_text(encoding="utf-8")
        rel = p.relative_to(root).as_posix()
        if re.search(r"\bexternal\s+fun\b", text):
            problems.append("%s declares an external fun" % rel)
        if "System.loadLibrary" in text or re.search(r"\bloadLibrary\s*\(", text):
            problems.append("%s calls System.loadLibrary" % rel)
        if "Class.forName" in text or "LocalEngine::" in text:
            problems.append("%s uses reflection on LocalEngine" % rel)
        if p.name == main_rel:
            if len(re.findall(r"\bLocalEngine\b", text)) != 1:
                problems.append("MainActivity.kt names LocalEngine %d time(s), expected exactly 1" % len(re.findall(r"\bLocalEngine\b", text)))
            if len(re.findall(r"\bwithVerifiedModel\b", text)) != 1:
                problems.append("MainActivity.kt names withVerifiedModel %d time(s), expected exactly 1" % len(re.findall(r"\bwithVerifiedModel\b", text)))
    # Muskegon R5: reflection can reach LocalEngine.generate without naming LocalEngine.
    # Muskegon R6: match reflection identifiers case-insensitively, including plurals.
    # Honest voice sources use no ::class, KClass, or invoke.
    reflect = re.compile(
        r"(?:declared|getmethods?|getfields?|getconstructors?|forname|loadclass|methodhandles?|findstatic|findvirtual|kclass|dexclassloader|pathclassloader|newinstance|findclass|defineclass|^invoke$)",
        re.I,
    )
    for p in sorted(q for q in src.rglob("*") if q.is_file() and q.suffix.lower() in (".kt", ".java")):
        rel = p.relative_to(root).as_posix()
        try:
            raw = p.read_text(encoding="utf-8")
            toks = _tokens(raw, _lexer())
            code = _lexer().code_only(raw)
        except Exception as exc:
            problems.append("cannot lex %s: %s: %s" % (rel, type(exc).__name__, exc))
            continue
        names = _names(toks)
        pkg = None
        m = re.search(r"(?m)^\s*package\s+([A-Za-z_][A-Za-z0-9_.]*)", code)
        if m:
            pkg = m.group(1)
        if pkg != "org.tuuwanasavi.synthshai" and not (pkg or "").startswith("org.tuuwanasavi.synthshai."):
            problems.append("%s declares package %s, expected org.tuuwanasavi.synthshai" % (rel, pkg or "(none)"))
        hit = None
        for kind, name in toks:
            if kind == "ident" and reflect.search(name):
                hit = name
                break
        if hit:
            problems.append("%s uses reflection (%s)" % (rel, hit))
        for i, n in enumerate(names):
            if n == "::" and i + 1 < len(names) and names[i + 1] == "class":
                problems.append("%s uses reflection (::class)" % rel)
                break
        if "java.lang.reflect" in code or "kotlin.reflect" in code:
            problems.append("%s imports or names a reflection package" % rel)
        if re.search(r"\bSystem\s*\.\s*load\s*\(", code):
            problems.append("%s calls System.load" % rel)
        if re.search(r"\bRuntime\b", code) and re.search(r"\bload(?:Library)?\s*\(", code):
            problems.append("%s loads a native library through Runtime" % rel)
        if p.name != "LocalEngine.kt" and re.search(r"\bVerifiedModelStore\s*\(", code):
            if not (p.name == "VerifiedModelStore.kt" and re.search(r"\bclass\s+VerifiedModelStore\s*\(", code) and len(re.findall(r"\bVerifiedModelStore\s*\(", code)) == 1):
                problems.append("%s constructs VerifiedModelStore outside LocalEngine.kt" % rel)
    # 水銀 F2f: a shipped dex/jar/apk can be loaded by a class loader.
    assets = voice / "app/src/main/assets"
    if assets.is_dir():
        for q in sorted(assets.rglob("*")):
            if not q.is_file():
                continue
            head = q.read_bytes()[:8]
            if q.suffix.lower() in (".dex", ".jar", ".apk") or head.startswith(b"dex\n") or head.startswith(b"PK\x03\x04") or head.startswith(b"\x7fELF"):
                problems.append("%s is a dex, jar or apk under assets" % q.relative_to(root).as_posix())
    jni = voice / "app/src/main/jniLibs"
    if jni.exists():
        for q in sorted(jni.rglob("*")):
            if q.is_file():
                problems.append("%s is under jniLibs, which has no reviewed CMake output" % q.relative_to(root).as_posix())
    # SHAI F1: decodeToString must stay the Kotlin stdlib function.
    for q in sorted(x for x in src.rglob("*") if x.is_file() and x.suffix.lower() in (".kt", ".java")):
        rel = q.relative_to(root).as_posix()
        try:
            code = _lexer().code_only(q.read_text(encoding="utf-8"))
        except Exception as exc:
            problems.append("cannot lex %s: %s: %s" % (rel, type(exc).__name__, exc))
            continue
        if re.search(r"\bfun\s+(?:<[^>]+>\s*)?(?:[\w.]+\.)?decodeToString\s*\(", code):
            problems.append("%s declares decodeToString" % rel)
        if re.search(r"\bfun\s+(?:<[^>]+>\s*)?ByteArray\.", code):
            problems.append("%s declares an extension on ByteArray" % rel)
    # Hope: scan res/ for dex, zip and ELF magic. Pluto W9: extension alone still rejects.
    res = voice / "app/src/main/res"
    if res.is_dir():
        for q in sorted(res.rglob("*")):
            if not q.is_file():
                continue
            head = q.read_bytes()[:8]
            if head.startswith(b"dex\n") or head.startswith(b"PK\x03\x04") or head.startswith(b"\x7fELF"):
                problems.append("%s has dex, zip or ELF magic under res" % q.relative_to(root).as_posix())
    cpp = voice / "app/src/main/cpp"
    allowed = {"CMakeLists.txt", "LoadDiagnostics.h", "ModelFilePreflight.h", "chat.cpp"}
    if cpp.is_dir():
        for p in sorted(cpp.rglob("*")):
            if p.is_file() and p.name not in allowed:
                problems.append("%s is an unexpected native source" % p.relative_to(root).as_posix())
    return problems


def _panel_binding_problems(root, voice):
    """Hope: a local ReplyPanel can shadow the activity panel and hide the reply.

    The only ReplyPanel construction is the honest MainActivity declaration
    private val panel = ReplyPanel(). Any other ReplyPanel( or local val/var panel fails.
    """
    problems = []
    src = voice / "app/src/main"
    honest = 0
    for p in sorted(q for q in src.rglob("*") if q.is_file() and q.suffix.lower() == ".kt"):
        rel = p.relative_to(root).as_posix()
        try:
            names = _names(_tokens(p.read_text(encoding="utf-8"), _lexer()))
        except Exception as exc:
            problems.append("cannot lex %s: %s: %s" % (rel, type(exc).__name__, exc))
            continue
        for i, n in enumerate(names):
            if n == "ReplyPanel" and i + 1 < len(names) and names[i + 1] == "(":
                if p.name == "MainActivity.kt" and i >= 3 and i >= 4 and names[i - 4:i] == ["private", "val", "panel", "="]:
                    honest += 1
                    continue
                problems.append("%s constructs ReplyPanel outside the honest panel declaration" % rel)
            if n in ("val", "var") and i + 1 < len(names) and names[i + 1] == "panel":
                if p.name == "MainActivity.kt" and i > 0 and names[i - 1] == "private" and i + 3 < len(names) and names[i + 2] == "=" and names[i + 3] == "ReplyPanel":
                    continue
                problems.append("%s binds a local panel" % rel)
    if honest != 1:
        problems.append("MainActivity.kt declares the honest panel %d time(s), expected exactly 1" % honest)
    return problems


def _all_details_problems(text, lexer):
    """Every details assignment in MainActivity is a string literal or the microphone message parameter."""
    problems = []
    names = _names(_tokens(text, lexer))
    def is_string(tok):
        return isinstance(tok, str) and len(tok) >= 2 and tok[0] in ('"', "'")
    for i, n in enumerate(names):
        if n == "details" and i + 1 < len(names) and names[i + 1] == "=":
            rhs = names[i + 2] if i + 2 < len(names) else ""
            if not is_string(rhs) and rhs != "message":
                problems.append("MainActivity.kt assigns details from something other than a string literal")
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
        problems.extend(_binding_problems(main_path.read_text(encoding="utf-8"), lexer))
        problems.extend(_sink_argument_problems(main_path.read_text(encoding="utf-8"), lexer))
        problems.extend(_raw_name_problems(main_path.read_text(encoding="utf-8"), lexer))
        problems.extend(_generation_shape_problems(main_path.read_text(encoding="utf-8"), lexer))
        problems.extend(_direct_decode_problems(main_path.read_text(encoding="utf-8"), lexer))
        problems.extend(_fold_sink_problems(main_path.read_text(encoding="utf-8"), lexer))
        problems.extend(_lookalike_and_inline_problems(main_path.read_text(encoding="utf-8"), "MainActivity.kt", lexer))
        problems.extend(_guarded_ctor_problems(main_path.read_text(encoding="utf-8"), "MainActivity.kt", lexer))
        problems.extend(_lookalike_and_inline_problems(gate_path.read_text(encoding="utf-8"), "ReplyGate.kt", lexer))
        problems.extend(_module_problems(root, voice))
        problems.extend(_panel_overload_problems(root))
        problems.extend(_panel_binding_problems(root, voice))
        problems.extend(_model_access_problems(root, voice))
        problems.extend(_all_details_problems(main_path.read_text(encoding="utf-8"), lexer))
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
    for line in main.split("\n"):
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
    worker_decide = len(re.findall(r"\bval\s+result\s*=\s*runCatching\s*\{\s*withVerifiedModel\s*\(", main))
    if len(assigned) != 2 or worker_decide != 1 or len(calls) != len(assigned) + worker_decide:
        problems.append("MainActivity.kt has %d ReplyGate.decide call(s) assigned to a val and %d worker runCatching decide call(s), expected 2 and 1"
                        % (len(assigned), worker_decide))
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
        old_shape = re.search(r"\bif\s*\(\s*%s\s*\.\s*held\s*\)\s*Decision\s*\(\s*true\s*,\s*%s\s*\.\s*text\s*,\s*null\s*\)\s*else\s*Decision\s*\(\s*false\s*,\s*%s\s*\.\s*text\s*,\s*%s\s*\.\s*text\s*\)"
                         % (gname, gname, gname, gname), body)
        new_shape = re.search(r"\bif\s*\(\s*%s\s*\.\s*held\s*\)\s*Decision\s*\(\s*true\s*,\s*GuardedText\s*\(\s*%s\s*\.\s*text\s*\)\s*,\s*null\s*\)\s*else\s*Decision\s*\(\s*false\s*,\s*GuardedText\s*\(\s*%s\s*\.\s*text\s*\)\s*,\s*GuardedText\s*\(\s*%s\s*\.\s*text\s*\)\s*\)"
                         % (gname, gname, gname, gname), body)
        if not (old_shape or new_shape):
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
    src_root = voice / "app/src"
    if src_root.is_dir():
        for child in sorted(src_root.iterdir()):
            if child.is_dir() and child.name not in ("main", "test"):
                problems.append("android-voice-research/app/src/%s is a non-main source set that can compile into the debug APK" % child.name)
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
        problems.extend(_lookalike_and_inline_problems(p.read_text(encoding="utf-8"), rel, _lexer()))
        problems.extend(_guarded_ctor_problems(p.read_text(encoding="utf-8"), rel, _lexer()))
        if _SHADOW.search(code):
            problems.append("%s declares its own ReplyGate, which can shadow the guard gate" % rel)
        # Muskegon R4: another voice file must not call the model or the verified-model helper.
        if p.name != "LocalEngine.kt" and re.search(r"\b(?:LocalEngine|withVerifiedModel)\b", code):
            problems.append("%s names LocalEngine or withVerifiedModel outside LocalEngine.kt" % rel)
        if _DECISION_CTOR.search(code):
            problems.append("%s builds a ReplyGate.Decision directly" % rel)
        if _EXTENSION_DECIDE.search(code):
            problems.append("%s declares an extension decide on ReplyGate" % rel)
        for line in code.split("\n"):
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
