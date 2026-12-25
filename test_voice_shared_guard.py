"""Keeps the voice app on ONE shared OutputGuard (android-app's), with no second copy.

Prepared by 水銀 (Grok Bot) for Mitch. Offline, reads source/build files only. No YAML or Gradle dependency: the two
files are parsed structurally with small, strict parsers defined below (this repo's policy is "no YAML dependency",
see test_ci_workflow_policy.py), so a comment, a string, a nested block or a look-alike line cannot satisfy a check.

The voice app (android-voice-research) used to carry its own copy of OutputGuard.kt. Now its build copies the guard
files out of android-app at build time, so a safety fix made once in android-app reaches both apps. That only works
while ALL of the following stay true, and each is checked separately (and has removal/mutation tests further down):

  (a) the sourceSet main java/kotlin srcDir is exactly the directory the Sync task writes to;
  (b) preBuild dependsOn syncSharedGuard;
  (c) the Sync task copies from the android-app guard folder and includes all three exact files;
  (d) the voice CI workflow's push AND pull_request path filters list all three exact shared paths.

check_gradle() and check_workflow() take TEXT and return a list of problems ([] means fine), so the mutation tests
can delete one element in memory and assert that the checker then fails, without touching the disk.
"""
import bisect
import importlib.util
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


def _load_kotlin_lexer():
    """android-app/tools/kotlin_lexer.py: one Kotlin lexer shared with offline_trust_checks.py (RTE-10)."""
    spec = importlib.util.spec_from_file_location("voice_guard_kotlin_lexer", ROOT / "android-app/tools/kotlin_lexer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


klex = _load_kotlin_lexer()
PKG = "app/src/main/java/org/tuuwanasavi/synthshai"
SHARED = ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")
GRADLE = ROOT / "android-voice-research/app/build.gradle.kts"
WORKFLOW = ROOT / ".github/workflows/android-voice-confirm.yml"

SYNC_TASK = "syncSharedGuard"
SYNC_FROM = "../../android-app/" + PKG            # relative to android-voice-research/app
SYNC_FROM_INTO = "org/tuuwanasavi/synthshai"       # package folder inside the destination
SYNC_DEST = "generated/shared-guard/kotlin"        # under the voice app's build directory
SHARED_PATHS = tuple("android-app/%s/%s" % (PKG, n) for n in SHARED)
TRIGGERS = ("push", "pull_request")
FILTER_PAIRS = ("paths", "branches", "tags")


# --------------------------------------------------------------------------------------------------------------
# Gradle Kotlin DSL: just enough structure to tell real top-level code from comments, strings and nested blocks.
# --------------------------------------------------------------------------------------------------------------
class ParseError(ValueError):
    pass


def _skip_string(code, i):
    """code[i] is a double quote; return the index just after the string literal (plain or raw, templates followed to
    their matching brace, see kotlin_lexer). SHAI gate 3 round 2, finding 1."""
    try:
        return klex.string_end(code, i)
    except klex.LexError as exc:
        raise ParseError(str(exc)) from None


def _skip_literal(code, i):
    """If a string, char literal or backquoted identifier starts at code[i], the index just after it; else None."""
    if code[i] not in "\"'\x60":
        return None
    try:
        return klex.skip_non_code(code, i)
    except klex.LexError as exc:
        raise ParseError(str(exc)) from None


def strip_kotlin_comments(text):
    """Remove // and /* */ comments (outside string literals; block comments NEST, as in Kotlin). Newlines are kept."""
    try:
        return klex.without_comments(text)
    except klex.LexError as exc:
        raise ParseError(str(exc)) from None


_PAIRS = {"(": ")", "{": "}", "[": "]"}


def _match_close(code, i):
    """code[i] opens a bracket; return the index of its matching close (string-aware)."""
    stack = [_PAIRS[code[i]]]
    j = i + 1
    while j < len(code):
        c = code[j]
        k = _skip_literal(code, j)
        if k is not None:
            j = k
            continue
        if c in _PAIRS:
            stack.append(_PAIRS[c])
        elif c in ")}]":
            if c != stack[-1]:
                raise ParseError("mismatched %r" % c)
            stack.pop()
            if not stack:
                return j
        j += 1
    raise ParseError("unbalanced brackets")


_HEAD = re.compile(
    r"(?<![\w.])(?:val\s+(?P<var>\w+)\s*=\s*)?"
    r"(?P<head>[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*(?:<[\w.<>?, ]+>)?)\s*(?P<open>[({])"
)


class Stmt:
    """One call/block found at the top nesting level of a piece of Kotlin DSL."""

    def __init__(self, head, var, args, block, start=0, end=None):
        self.head, self.var, self.args, self.block, self.start = head, var, args, block, start
        self.end = end   # index just after the call/block (round 7: the Sync body may hold nothing else)


def statements(code):
    """Calls/blocks at nesting depth 0 of code that ALWAYS RUN: foo(args) { block }, foo { block },
    val v = foo<T>(args) { block }. A call in a dead or conditional position is not reported at all (see _live_start)."""
    out = []
    i = 0
    n = len(code)
    while i < n:
        c = code[i]
        k = _skip_literal(code, i)
        if k is not None:
            i = k
            continue
        if c in _PAIRS:
            i = _match_close(code, i) + 1
            continue
        m = _HEAD.match(code, i)
        if not m:
            i += 1
            continue
        args = block = None
        if m.group("open") == "(":
            close = _match_close(code, m.end() - 1)
            args = code[m.end():close]
            j = close + 1
            k = j
            while k < n and code[k] in " \t":
                k += 1
            if k < n and code[k] == "{":
                bc = _match_close(code, k)
                block = code[k + 1:bc]
                j = bc + 1
        else:
            bc = _match_close(code, m.end() - 1)
            block = code[m.end():bc]
            j = bc + 1
        out.append(Stmt(re.sub(r"\s+", "", m.group("head")), m.group("var"), args, block, m.start(), j))
        i = j
    return _live_statements(code, out)


def depth0_text(code):
    """code with every {...} block emptied to {}; only text that sits directly at this level remains."""
    out = []
    i = 0
    n = len(code)
    while i < n:
        c = code[i]
        k = _skip_literal(code, i)
        if k is not None:
            out.append(code[i:k])
            i = k
        elif c == "{":
            out.append("{}")
            i = _match_close(code, i) + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


NOT_A_LITERAL = object()   # a string with a template: its value is not known statically, so it never matches


def _literals(args):
    """Values of the string literals in args (escapes decoded). A literal with a template becomes NOT_A_LITERAL."""
    try:
        segs = klex.segments(args or "")
    except klex.LexError as exc:
        raise ParseError(str(exc)) from None
    out = []
    for kind, a, b in segs:
        if kind == "string":
            v = klex.plain_string_value(args[a:b])
            out.append(NOT_A_LITERAL if v is None else v)
    return out


def _exact_literals(args):
    """Values of the arguments in args when EACH argument is one complete plain string literal and nothing else; any
    other argument (a call, a selector, an operator, a template, a name) becomes NOT_A_LITERAL. SHAI, gate 3 round 6, F3:
    include("OutputGuard.kt".drop(1), ...) copies "utputGuard.kt", but _literals() saw the literal inside the expression and
    counted it. Used for every exact-value position (task name, from, include, into, "main", "preBuild")."""
    args = args or ""
    if not args.strip():
        return []
    try:
        segs = klex.segments(args)
    except klex.LexError as exc:
        raise ParseError(str(exc)) from None
    cuts, depth = [], 0
    for kind, a, b in segs:
        if kind != "code":
            continue
        for i in range(a, b):
            c = args[i]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            elif c == "," and depth == 0:
                cuts.append(i)
    bounds = [-1] + cuts + [len(args)]
    pieces = [args[bounds[k] + 1:bounds[k + 1]].strip() for k in range(len(bounds) - 1)]
    if len(pieces) > 1 and not pieces[-1]:
        pieces.pop()   # a trailing comma
    out = []
    for piece in pieces:
        try:
            inner = klex.segments(piece)
        except klex.LexError as exc:
            raise ParseError(str(exc)) from None
        if len(inner) == 1 and inner[0] == ("string", 0, len(piece)):
            v = klex.plain_string_value(piece)
            out.append(NOT_A_LITERAL if v is None else v)
        else:
            out.append(NOT_A_LITERAL)
    return out


def _only_these(block, stmts, heads):
    """True if block holds nothing but stmts (statements(block)) and their heads are exactly heads (each once, any order).
    Round 7 (SHAI F2, and the copy filters it implies): a Sync body may not also say  enabled = false , filter { },
    rename { }, eachFile { }, exclude(...), an if (...) around one of its parts, and so on."""
    if sorted(x.head for x in stmts) != sorted(heads) or any(x.end is None for x in stmts):
        return False
    rest, pos = [], 0
    for x in sorted(stmts, key=lambda x: x.start):
        rest.append(block[pos:x.start])
        pos = x.end
    rest.append(block[pos:])
    return re.fullmatch(r"[\s;]*", "".join(rest)) is not None


_BUILD_DIR = re.compile(r'^\s*layout\s*\.\s*buildDirectory\s*\.\s*dir\(\s*"([^"]+)"\s*\)\s*$')
_SRCDIR = re.compile(r'(?:java|kotlin)\s*\.\s*srcDir\(\s*(layout\s*\.\s*buildDirectory\s*\.\s*dir\(\s*"[^"]+"\s*\))\s*\)')
_SRCDIR_MAIN_LINE = re.compile(
    r'sourceSets\s*(?:\.\s*getByName\(\s*"main"\s*\)|\.\s*named\(\s*"main"\s*\)|\[\s*"main"\s*\])\s*\.\s*'
    + _SRCDIR.pattern)


def _string_spans(code):
    """(start, end) of every span that is not executable code: string and char literals and backquoted identifiers
    (Hope, gate 3 round 4: a srcDir line written as a backquoted name, val NAME = 1 or NAME@ run { }, is a name, not a
    registration). check_gradle removes comments BEFORE it calls this, so no comment is left to find in its input; the
    "comment" kind is still listed so that this function is right for text that was not stripped (Pluto, N3)."""
    try:
        return [(a, b) for kind, a, b in klex.segments(code) if kind in ("string", "char", "comment", "ident")]
    except klex.LexError as exc:
        raise ParseError(str(exc)) from None


def _merged(spans):
    """The spans sorted and with overlaps joined, so that bisect can answer "is this position inside one?"."""
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            if b > out[-1][1]:
                out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _code_matches(pattern, code, spans=None):
    """Matches of pattern that START outside every string literal and every backquoted identifier. A registration written
    inside a string (for example a triple-quoted documentation string) or spelled as a backquoted name is text, not a
    call. SHAI gate 3 review, B3. Fix by Lil Sibling (Grok Bot); backquoted names by Hope (Grok Bot), round 5.
    Sorted spans and bisect: O(n log n), not one scan of every span per match (Pluto, N2: 20000 srcDir lines took 47 s)."""
    spans = _merged(_string_spans(code) if spans is None else spans)
    starts = [a for a, _ in spans]
    out = []
    for m in pattern.finditer(code):
        k = bisect.bisect_right(starts, m.start()) - 1
        if k >= 0 and m.start() < spans[k][1]:
            continue
        out.append(m)
    return out


# --------------------------------------------------------------------------------------------------------------
# "Does it run?"  Pluto, gate 3 round 5, FAULT 1: a registration that only appears where it never runs (if (false) LINE,
# fun decoy() = LINE, false && LINE, the line after return@android) must not count, or a fork srcDir next to it would
# pass RTE-10 while the app builds from the fork. This is a SYNTAX rule, not a dead-code analysis, and it is an ALLOW-list:
# a registration counts only when ALL of these hold, otherwise it is refused (fail closed):
#   1. it starts at bracket depth 0 of the block that is being read (not inside any (...), [...] or {...});
#   2. nothing before it in that block, at any depth, is  return  throw  break  or  continue  (it could be skipped);
#   3. it is the FIRST thing of its statement: the block start, or directly after ";", or on a new line after a complete
#      statement. "Complete" means the text before it does not end in an operator, "=", ",", ".", ":" or "->", does not
#      end in a keyword (else, do, in, is, as, by, fun, val, ...) and is not the header  if (...)  while (...)  for (...)
#      when (...)  catch (...)  of a statement that has no braces, and is not an annotation (@Name or @Name(...)).
# So  if (true) LINE  is refused too: this checker cannot prove a condition.
# --------------------------------------------------------------------------------------------------------------
_JUMP = re.compile(r"(?<![\w$])(?:return|throw|break|continue)(?!\w)")
_LABEL_END = re.compile(r"(?<![\w@])[A-Za-z_]\w*@\s*$")
_ANNOTATION_END = re.compile(r"@[\w.:]+(?:\(\)|\[\])?\s*$")
# Round 7 (Jupiter F2/F3, SHAI F1): @[A B], @A ("x"), @A NL ("x") and a backquoted @`A` slipped past _ANNOTATION_END. Now ANY
# annotation start in the current statement (the text since the last ";") refuses it. "name@" is a label, not an annotation.
# Round 8 (Jupiter N1, A1): "@[" is an annotation even glued to a word (else@[Suppress("x")]), and a keyword glued to "@"
# (else@Foo) cannot be a label, so it is an annotation too. return@, break@, continue@, this@ and super@ stay label uses.
_ANNOTATION_START = re.compile(r"(?<![\w$])@\s*[\[A-Za-z_$\x60]|@\s*\[|(?<![\w$])(?:else|do|try|in|is|as|if|when|throw)@")
_CONTROL_HEADER = re.compile(r"(?<!\w)(?:if|while|for|when|catch)\s*\(\)\s*$")
_KEYWORDS = frozenset("""else do return throw break continue in is as by where fun val var class object interface typealias
import package if while for when try catch finally constructor init get set private public internal protected open abstract
final override lateinit const inline operator infix suspend data sealed enum annotation companion tailrec external vararg
noinline crossinline reified out expect actual inner value dynamic""".split())
_TAIL_LIMIT = 512


def _mask(code, spans=None):
    """code with every string, char and backquoted span replaced by underscores (same length): an operand, never code."""
    spans = _merged(_string_spans(code) if spans is None else spans)
    out, pos = [], 0
    for a, b in spans:
        out.append(code[pos:a])
        out.append("_" * (b - a))
        pos = b
    out.append(code[pos:])
    return "".join(out)


def _level_tails(masked, positions):
    """For each wanted position: (bracket depth, text at THIS level just before it), nested (...) [...] {...} groups
    collapsed to their two brackets and runs of white space to one space (or one newline). The text is cut to the last
    _TAIL_LIMIT characters; the flag says whether anything was cut. One left-to-right sweep. Unbalanced brackets raise."""
    want = sorted(set(positions))
    out, k, depth = {}, 0, 0
    tail, cut = [], False
    n_want = len(want)
    for i, c in enumerate(masked):
        while k < n_want and want[k] == i:
            out[i] = (depth, "".join(tail), cut)
            k += 1
        if k >= n_want:
            break
        if c in "([{":
            if depth == 0:
                tail.append(c)
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth < 0:
                raise ParseError("unbalanced brackets")
            if depth == 0:
                tail.append(c)
        elif depth == 0:
            if c.isspace():
                if tail and tail[-1].isspace():
                    if c in "\r\n" and tail[-1] not in "\r\n":
                        tail[-1] = "\n"
                else:
                    tail.append("\n" if c in "\r\n" else " ")
            else:
                tail.append(c)
        if len(tail) > 4 * _TAIL_LIMIT:
            del tail[:-_TAIL_LIMIT]
            cut = True
    while k < n_want:   # positions at or after the end of the text
        out[want[k]] = (depth, "".join(tail), cut)
        k += 1
    return out


def _live_start(tail, cut):
    """tail is the text at this level just before a statement; True if the statement starts a fresh statement that runs."""
    tail = tail[-_TAIL_LIMIT:]
    cut = cut or len(tail) == _TAIL_LIMIT
    while True:   # a label  name@  in front of the statement is not a condition
        m = _LABEL_END.search(tail)
        if not m:
            break
        tail = tail[:m.start()]
    stripped = tail.rstrip()
    gap = tail[len(stripped):]
    if not stripped:
        return not cut   # an empty tail is the start of the block, unless the real text before it was cut off
    if cut and not re.search(r"[;\s]", stripped):
        return False
    if stripped[-1] == ";":
        return True
    if _ANNOTATION_START.search(stripped.rsplit(";", 1)[-1]):
        return False   # round 7: an annotation anywhere in this statement (it may annotate the dead body we are in)
    if "\n" not in gap:
        return False   # on the same line as something else: an operand, an argument, an infix operand, an annotation target
    if _ANNOTATION_END.search(stripped):
        return False
    last = stripped[-1]
    if last == ")":
        return not _CONTROL_HEADER.search(stripped)
    if last in "}]":
        return True
    word = re.search(r"[\w$]+$", stripped)
    if word:
        line = re.split(r"[\n;]", stripped)[-1]
        return word.group(0) not in _KEYWORDS and not _ends_in_infix_name(line)
    return False   # an operator, "=", ",", ".", ":", "->" or other punctuation: the statement is not complete


_INFIX_LAST = re.compile(r"(?<![\w$])(?:[^\W\d]|\$)[\w$]*$")   # Pluto r7: any Unicode letter can start an infix name (if (false) Unit \u03c8 NL LINE)
_NOT_AN_OPERAND = frozenset(("as", "is", "in", "else", "return", "throw"))   # Pluto r7: not "by", a soft keyword that can name a value (val by = 1; if (false) by to NL LINE)


def _ends_in_infix_name(line):
    """True if line ends in  operand NAME  (an unfinished infix call such as  Unit to  or  1 until ): Kotlin allows a newline
    after an infix function name, so the next line is that call's right operand, not a fresh statement.
    Pluto, gate 3 round 6, FAULT 1 (and Jupiter F1):  if (false) Unit to NL LINE.
    Round 7 rule (replaces Pluto's even/odd count, which let  x!! to ,  x++ to ,  Foo::class to  and  a.value to  through):
    the last word is an identifier, separated by white space from what is before it, and what is before it can END an
    operand: a word (unless it is as/is/in/else/by/return/throw), a number, ) ] } a string or backquoted name, a postfix
    !! ++ --, or a type ending in > or ? glued to a name. Fail closed:  Unit to Unit  and  x to "a"  are refused too."""
    line = line.rstrip(" \t")
    m = _INFIX_LAST.search(line)
    if not m:
        return False   # ends in a number, a bracket or an operator: no infix name here
    before = line[:m.start()]
    if before and before[-1] in ")]}\x22'\x60":
        return True    # round 8 (Jupiter N1, G1/G4): glued to the end of an operand, (Unit)to  (1)to  "a"to
    if before.endswith(("!!", "++", "--")):
        return True    # round 8 (Jupiter N1, G5): glued to a postfix operator, x!!to
    if not before or before[-1] not in " \t":
        return False   # the word is the whole line, or is glued to what is before it (a.to, !b, ::class, @label)
    before = before.rstrip(" \t")
    if not before:
        return False
    prev = before[-1]
    if prev.isalnum() or prev in "_$":
        w = re.search(r"[\w$]+$", before).group(0)
        return w not in _NOT_AN_OPERAND
    if prev in ")]}\x22'\x60":
        return True
    if prev in "+-!":
        return len(before) >= 2 and before[-2] == prev   # postfix x++ x-- x!!
    if prev in ">?":
        return len(before) >= 2 and (before[-2].isalnum() or before[-2] in "_$>?)")   # x as List<Int> to, x as Int? to
    return False   # an operator before the word: the word is that operator's operand


def _first_jump(masked):
    m = _JUMP.search(masked)
    return m.start() if m else None


def _live_statements(code, stmts):
    """The statements of stmts (all at depth 0 of code) that always run, in order."""
    if not stmts:
        return stmts
    masked = _mask(code)
    jump = _first_jump(masked)
    tails = _level_tails(masked, [s.start for s in stmts])
    return [s for s in stmts
            if (jump is None or s.start < jump) and tails[s.start][0] == 0 and _live_start(tails[s.start][1], tails[s.start][2])]


def _live_matches(pattern, code):
    """Matches of pattern (outside literals) that start at depth 0 of code, as an ordinary statement that always runs
    (see the rules above). A match in the middle of a word or after a dot belongs to some other name or receiver
    (mysourceSets..., other.java.srcDir(...), project(":x").sourceSets...) and never counts."""
    spans = _merged(_string_spans(code))
    found = _code_matches(pattern, code, spans)
    if not found:
        return found
    masked = _mask(code, spans)
    jump = _first_jump(masked)
    tails = _level_tails(masked, [m.start() for m in found])
    out = []
    for m in found:
        s = m.start()
        depth, tail, cut = tails[s]
        if depth != 0 or (jump is not None and s > jump):
            continue
        if s > 0 and (masked[s - 1].isalnum() or masked[s - 1] in "_$."):
            continue
        if _live_start(tail, cut):
            out.append(m)
    return out


def _build_dir_of(expr):
    m = _BUILD_DIR.match(expr)
    return m.group(1) if m else None


def check_gradle(text):
    """Return a list of problems with how the voice build.gradle.kts pulls in the shared guard ([] means fine)."""
    try:
        code = strip_kotlin_comments(text)
        top = statements(code)
        return _check_gradle_statements(top) + _neutraliser_problems(code)
    except ParseError as exc:
        return ["gradle: cannot parse build.gradle.kts structurally: %s" % exc]
    except RecursionError:   # gate 3 round 3 (Hope): input that nests too deeply is a parse failure, never a pass
        return ["gradle: cannot parse build.gradle.kts structurally: input nests too deeply"]


# --------------------------------------------------------------------------------------------------------------
# Pluto, gate 3 round 6, FAULT 2: the registration can RUN and still not register the shared guard. Shown end to end
# (voice app compiled from a fork, RTE-10 PASS): a local  val sourceSets = object { ... }  shadows the real one, a later
# setSrcDirs(...) replaces the srcDir list, or the Sync task is switched off. A Gradle script can do anything, so no text
# rule is complete; these rules fail closed on the forms the real file never needs:
#   * exactly ONE srcDir / srcDirs / setSrcDirs in the whole file (the real one; no second source folder at all);
#   * no declaration (val, var, fun, class, object, interface, typealias, import ... as, destructuring) of a name the
#     wiring uses, except the one  val syncSharedGuard ;
#   * syncSharedGuard named exactly twice in code (declared, then dependsOn) and "syncSharedGuard" as a literal once;
#   * none of the task / lifecycle switches the real file never uses (enabled, onlyIf, actions, configureEach, ...).
# --------------------------------------------------------------------------------------------------------------
_WIRING_NAMES = ("sourceSets|getByName|named|maybeCreate|main|java|kotlin|srcDir|srcDirs|setSrcDirs|layout|buildDirectory|dir|"
                 "tasks|register|android|dependsOn|syncSharedGuard|Sync|from|into|include|exclude|file|project|providers")
_SRCDIR_TOKEN = re.compile(r"(?<![\w$])(?:srcDirs?|setSrcDirs?|getSrcDirs)(?![\w$])")
_DECLARED = re.compile(r"(?<![\w$])(?:val|var|fun|class|object|interface|typealias|as)\s+(?:<[^=;{}()\n]*>\s*)?(?:[\w$.]+\.)?(%s)(?![\w$])"
                       r"|\{\s*(%s)\s*(?::[^{}>]*)?->" % (_WIRING_NAMES, _WIRING_NAMES))   # round 7: fun <T> android, { tasks -> }
_DESTRUCTURED = re.compile(r"(?<![\w$])(?:val|var)\s*\(([^)]*)\)")
_WIRING_NAME = re.compile(r"^(?:%s)$" % _WIRING_NAMES)
_SYNC_REF = re.compile(r"(?<![\w$])syncSharedGuard(?![\w$])")
_SWITCHES = re.compile(r"(?<![\w$])(?:enabled|isEnabled|setEnabled|onlyIf|setOnlyIf|actions|setActions|setDependsOn|"
                       r"configureEach|whenReady|whenTaskAdded|afterEvaluate|beforeEvaluate|projectsEvaluated|taskGraph|"
                       r"withGroovyBuilder|invokeMethod|setProperty|destinationDir|setDestinationDir|"
                       # round 7: other ways to reach or change the Sync task, the copy, or the source set
                       r"withType|matching|whenObjectAdded|filter|filesMatching|filesNotMatching|eachFile|rename|expand|"
                       r"doFirst|doLast|duplicatesStrategy|preserve|androidComponents|onVariants|beforeVariants|"
                       r"addStaticSourceDirectory|addGeneratedSourceDirectory|extensions|rootProject|buildFile|"
                       r"buildFileName|evaluationDependsOn)(?![\w$])|(?<![\w$])(?:apply|project)\s*\(|(?<![\w$.])gradle\s*\.")


def _names_text(code):
    """code with strings, chars and comments masked, and every backquoted name written plainly (backquotes dropped): a
    backquoted  java.\x60srcDir\x60(fork)  or  val \x60layout\x60 = ...  is the same call or declaration (round 7)."""
    try:
        segs = klex.segments(code)
    except klex.LexError as exc:
        raise ParseError(str(exc)) from None
    out = []
    for kind, a, b in segs:
        if kind == "ident" and re.fullmatch(r"[A-Za-z_$][\w$]*", code[a + 1:b - 1]):
            out.append(" " + code[a + 1:b - 1] + " ")   # only a plain name can be a wiring name (Hope's decoys stay names)
        elif kind == "code":
            out.append(code[a:b])
        else:
            out.append("_" * (b - a))
    return "".join(out)


_TASKS_TOKEN = re.compile(r"(?<![\w$])tasks(?![\w$])")
_TASKS_OK = re.compile(r'(?<![\w$.])tasks\s*\.\s*(?:register\s*<\s*Sync\s*>\s*\(\s*"syncSharedGuard"\s*\)|named\s*\(\s*"preBuild"\s*\))')


def _neutraliser_problems(code):
    masked = _names_text(code)
    problems = []
    n = len(_SRCDIR_TOKEN.findall(masked))
    if n != 1:
        problems.append("srcDir: the file must name srcDir/srcDirs/setSrcDirs exactly once (found %d)" % n)
    declared = [m.group(1) or m.group(2) for m in _DECLARED.finditer(masked)]
    for m in _DESTRUCTURED.finditer(masked):
        declared += [x.strip().split(":")[0].strip() for x in m.group(1).split(",") if _WIRING_NAME.match(x.strip().split(":")[0].strip())]
    if declared.count("syncSharedGuard") == 1 and re.search(r"(?m)^val syncSharedGuard = tasks\.register<Sync>", masked):
        declared.remove("syncSharedGuard")
    if declared:
        problems.append("gradle: declares a name the shared-guard wiring uses: %s" % ", ".join(sorted(set(declared))))
    if len(_SYNC_REF.findall(masked)) != 2 or code.count('"syncSharedGuard"') != 1:
        problems.append("Sync: syncSharedGuard must be named exactly twice (declared, then dependsOn) and registered once")
    ok_tasks = len(_code_matches(_TASKS_OK, code))
    if len(_TASKS_TOKEN.findall(masked)) != ok_tasks:
        problems.append('gradle: uses tasks other than  tasks.register<Sync>("syncSharedGuard")  and  tasks.named("preBuild")')
    sw = sorted(set(re.sub(r"\s+", "", m.group(0)) for m in _SWITCHES.finditer(masked)))
    if sw:
        problems.append("gradle: uses a task or lifecycle switch the shared-guard wiring forbids: %s" % ", ".join(sw))
    return problems


def _check_gradle_statements(top):
    problems = []

    # ---- (c) the Sync task: right type and name, right source folder, all three exact files, right destination.
    sync = [s for s in top if s.var == SYNC_TASK]
    sync_dest = None
    if len(sync) != 1:
        problems.append('Sync: no single top-level  val %s = tasks.register<Sync>("%s") { ... }' % (SYNC_TASK, SYNC_TASK))
    else:
        s = sync[0]
        if s.head != "tasks.register<Sync>" or _exact_literals(s.args) != [SYNC_TASK] or s.block is None:
            problems.append('Sync: %s must be registered as tasks.register<Sync>("%s")' % (SYNC_TASK, SYNC_TASK))
        else:
            body = statements(s.block)
            if not _only_these(s.block, body, ("from", "into")):
                problems.append("Sync: the task body must hold only  from(...) { ... }  and  into(...) , once each")
            froms = [x for x in body if x.head == "from" and _exact_literals(x.args) == [SYNC_FROM]]
            if len(froms) != 1 or froms[0].block is None:
                problems.append('Sync: no single  from("%s") { ... }  (the android-app guard folder)' % SYNC_FROM)
            else:
                inner = statements(froms[0].block)
                if not _only_these(froms[0].block, inner, ("include", "into")):
                    problems.append("Sync: from(...) { } must hold only  include(...)  and  into(...) , once each")
                included = [lit for x in inner if x.head == "include" for lit in _exact_literals(x.args)]
                if sorted(included, key=repr) != sorted(SHARED, key=repr):
                    problems.append("Sync: include(...) must list the three plain file names %s and nothing else" % (SHARED,))
                excluded = [lit for x in inner + body if x.head == "exclude" for lit in _literals(x.args)]
                for name in SHARED:
                    if name not in included:
                        problems.append("Sync: from(...) include(...) is missing %s" % name)
                    if name in excluded:
                        problems.append("Sync: %s is excluded from the copy" % name)
                if [lit for x in inner if x.head == "into" for lit in _exact_literals(x.args)] != [SYNC_FROM_INTO]:
                    problems.append('Sync: from(...) must  into("%s")' % SYNC_FROM_INTO)
            dests = [_build_dir_of(x.args) for x in body if x.head == "into"]
            if len(dests) != 1 or dests[0] != SYNC_DEST:
                problems.append('Sync: the task must  into(layout.buildDirectory.dir("%s"))  (found %r)' % (SYNC_DEST, dests))
            else:
                sync_dest = dests[0]

    # ---- (a) the sourceSet registration: main java/kotlin srcDir is exactly the Sync destination.
    android = [s for s in top if s.head == "android" and s.block is not None]
    srcdirs = []
    if len(android) != 1:
        problems.append("srcDir: no single top-level android { ... } block")
    else:
        for m in _live_matches(_SRCDIR_MAIN_LINE, android[0].block):
            srcdirs.append(_build_dir_of(m.group(1)))
        for ss in statements(android[0].block):
            if ss.head != "sourceSets" or ss.block is None:
                continue
            for g in statements(ss.block):
                named_main = g.head in ("getByName", "named", "maybeCreate") and _exact_literals(g.args) == ["main"]
                if (named_main or (g.head == "main" and g.args is None)) and g.block is not None:
                    for m in _live_matches(_SRCDIR, g.block):
                        srcdirs.append(_build_dir_of(m.group(1)))
        if not srcdirs:
            problems.append("srcDir: no sourceSets main java/kotlin srcDir(layout.buildDirectory.dir(...)) in android { }")
        elif SYNC_DEST not in srcdirs:
            problems.append("srcDir: points at %r, not the Sync destination %r" % (srcdirs, SYNC_DEST))
        elif sync_dest is not None and sync_dest not in srcdirs:
            problems.append("srcDir: %r differs from the Sync task's destination %r" % (srcdirs, sync_dest))

    # ---- (b) preBuild depends on the Sync task, at top level (not inside some other block).
    ok = False
    for s in top:
        if s.head == "tasks.named" and _exact_literals(s.args) == ["preBuild"] and s.block is not None:
            for d in statements(s.block):
                if d.head == "dependsOn":
                    tokens = [t.strip().strip('"') for t in (d.args or "").split(",")]
                    if SYNC_TASK in tokens:
                        ok = True
    if not ok:
        problems.append('preBuild: tasks.named("preBuild") { dependsOn(%s) } is missing' % SYNC_TASK)
    return problems


# --------------------------------------------------------------------------------------------------------------
# Workflow YAML: a strict reader for the "on:" section only (mappings, block lists, flow lists, quoted scalars).
# --------------------------------------------------------------------------------------------------------------
def _strip_yaml_comment(line):
    quote = None
    escaped = False
    for i, c in enumerate(line):
        if quote:
            if escaped:
                escaped = False
            elif quote == '"' and c == "\\":
                escaped = True
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


# YAML 1.2 double-quoted escapes (spec 5.7). Anything else after a backslash is refused (fail closed).
_YAML_SIMPLE_ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f",
                        "r": "\r", "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0",
                        "L": "\u2028", "P": "\u2029"}
_YAML_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}


def _yaml_double_quoted(body):
    """Decode the inside of a one-line YAML double-quoted scalar. SHAI gate 3 round 2, finding 2: an escaped
    "\\u0021android-app/**" is "!android-app/**" to GitHub, so it must be evaluated decoded, never as raw text."""
    out, j, n = [], 0, len(body)
    while j < n:
        c = body[j]
        if c == '"':
            raise ParseError("unescaped double quote inside a double-quoted scalar")
        if c != "\\":
            out.append(c)
            j += 1
            continue
        e = body[j + 1:j + 2]
        if e in _YAML_SIMPLE_ESCAPES:
            out.append(_YAML_SIMPLE_ESCAPES[e])
            j += 2
        elif e in _YAML_HEX_ESCAPES:
            width = _YAML_HEX_ESCAPES[e]
            digits = body[j + 2:j + 2 + width]
            if len(digits) != width or not re.fullmatch(r"[0-9A-Fa-f]+", digits):
                raise ParseError("bad \\%s escape in a double-quoted scalar" % e)
            code = int(digits, 16)
            if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
                raise ParseError("escape \\%s%s is not a valid character" % (e, digits))
            out.append(chr(code))
            j += 2 + width
        else:
            raise ParseError("unsupported escape %r in a double-quoted scalar" % body[j:j + 2])
    return "".join(out)


def _yaml_single_quoted(body):
    """Decode the inside of a one-line YAML single-quoted scalar: '' is one quote; a lone quote is an error."""
    if body.replace("''", "").count("'"):
        raise ParseError("lone single quote inside a single-quoted scalar")
    return body.replace("''", "'")


def _scalar(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return _yaml_double_quoted(s[1:-1])
    if len(s) >= 2 and s[0] == s[-1] == "'":
        return _yaml_single_quoted(s[1:-1])
    if s[:1] in "'\"" or s[:1] in "|>&*!{":
        raise ParseError("unsupported YAML scalar %r" % s)
    return s


def _flow_list(s):
    inner = s.strip()[1:-1]
    parts, cur, quote, escaped = [], "", None, False
    for c in inner:
        if quote:
            cur += c
            if escaped:
                escaped = False
            elif quote == '"' and c == "\\":
                escaped = True
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
            cur += c
        elif c == ",":
            parts.append(cur)
            cur = ""
        else:
            cur += c
    if quote:
        raise ParseError("unterminated quote in flow list")
    if cur.strip():
        parts.append(cur)
    return [_scalar(p) for p in parts]


def _value(rest):
    rest = rest.strip()
    if rest.startswith("["):
        if not rest.endswith("]"):
            raise ParseError("unsupported multi-line flow list")
        return _flow_list(rest)
    return _scalar(rest)


_KEY = re.compile(r"""^("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[\w\-./]+)\s*:(?:\s+(.*))?$""")


def _parse_block(items, idx, indent):
    ind, txt = items[idx]
    if ind != indent:
        raise ParseError("bad indentation near %r" % txt)
    if txt == "-" or txt.startswith("- "):
        seq = []
        while idx < len(items) and items[idx][0] == indent and (items[idx][1] == "-" or items[idx][1].startswith("- ")):
            val = items[idx][1][1:].strip()
            if not val or _KEY.match(val) and not val[:1] in "'\"":
                raise ParseError("only lists of plain values are supported here: %r" % items[idx][1])
            seq.append(_scalar(val))
            idx += 1
        return seq, idx
    mapping = {}
    while idx < len(items) and items[idx][0] == indent:
        txt = items[idx][1]
        m = _KEY.match(txt)
        if not m:
            raise ParseError("cannot read line %r" % txt)
        key = m.group(1)
        key = _scalar(key) if key[:1] in "'\"" else key   # quoted keys are decoded too ("paths\x2dignore")
        if key in mapping:
            raise ParseError("duplicate key %r" % key)
        idx += 1
        if m.group(2):
            mapping[key] = _value(m.group(2))
        elif idx < len(items) and (items[idx][0] > indent or (
                items[idx][0] == indent and (items[idx][1] == "-" or items[idx][1].startswith("- ")))):
            mapping[key], idx = _parse_block(items, idx, items[idx][0])
        else:
            mapping[key] = None
    if idx < len(items) and items[idx][0] > indent:
        raise ParseError("bad indentation near %r" % items[idx][1])
    return mapping, idx


# YAML 1.1 reads these bare words as the boolean true, the same value as a bare on: key (Pluto N3, gate 3 round 3).
_YAML11_TRUE = {"y", "yes", "true", "on"}


def _top_level_on_lines(lines):
    """Indexes of the lines that hold a top-level key that decodes to exactly on, including  "on"  and  'on'  and escaped
    spellings such as  "o\\x6en" . A bare key that YAML 1.1 would also read as the boolean true (On, ON, yes, true, ...)
    next to or instead of on: is refused, because a 1.1 reader would see a second on: key (fail closed)."""
    found = []
    for i, line in enumerate(lines):
        if not line or line[0] in " \t-#":
            continue
        m = _KEY.match(line)
        if not m:
            continue
        raw = m.group(1)
        quoted = raw[:1] in "'\""
        key = _scalar(raw) if quoted else raw
        if key == "on":
            found.append(i)
        elif not quoted and key.lower() in _YAML11_TRUE:
            raise ParseError("top-level key %r would also read as on: in YAML 1.1" % key)
    return found


def parse_on_section(text):
    """The workflow's top-level  on:  section as {trigger: {...}|None}. Raises ParseError when it is not plain YAML."""
    if "\t" in text:
        raise ParseError("tab characters are not valid YAML indentation")
    lines = [_strip_yaml_comment(l) for l in text.splitlines()]
    starts = _top_level_on_lines(lines)
    if len(starts) != 1:
        raise ParseError("expected exactly one top-level on: key, found %d" % len(starts))
    inline = (_KEY.match(lines[starts[0]]).group(2) or "").strip()
    if inline:
        v = _value(inline)
        return {t: None for t in (v if isinstance(v, list) else [v])}
    items = []
    for l in lines[starts[0] + 1:]:
        if not l.strip():
            continue
        indent = len(l) - len(l.lstrip(" "))
        if indent == 0:
            break
        items.append((indent, l.strip()))
    if not items:
        raise ParseError("on: has no content")
    value, end = _parse_block(items, 0, items[0][0])
    if end != len(items) or not isinstance(value, dict):
        raise ParseError("on: is not a mapping of triggers")
    return value


def _glob_regex(pattern):
    """GitHub path-filter glob as a regex: ** any characters (a leading **/ also matches no folder), * any characters except
    '/'. Returns None for ?, +, [ ] or other special characters, which this checker does not evaluate."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] in "?+[]!{}\\":
            return None
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def effectively_included(path, patterns):
    """True/False: does an ordered GitHub paths: list select path? Patterns are read in order; a later !pattern excludes
    earlier matches and a later positive pattern re-includes them (GitHub's documented ordering). None: a pattern that
    could exclude path cannot be evaluated here (fail closed). SHAI gate 3 review, B3. Fix by Lil Sibling (Grok Bot)."""
    included = False
    for pat in patterns:
        if not isinstance(pat, str):
            return None
        negative = pat.startswith("!")
        rx = _glob_regex(pat[1:] if negative else pat)
        if rx is None:
            if negative:
                return None
            continue
        if rx.match(path):
            included = not negative
    return included


def check_workflow(text):
    """Return a list of problems with the voice CI path filters ([] means fine)."""
    try:
        on = parse_on_section(text)
    except ParseError as exc:
        return ["workflow: cannot parse the on: section: %s" % exc]
    except RecursionError:   # gate 3 round 3 (Hope): too deeply nested input is a parse failure, never a pass
        return ["workflow: cannot parse the on: section: input nests too deeply"]
    problems = []
    # SHAI gate 3 round 2, finding 3: GitHub rejects a workflow whose event has both a filter and its -ignore form
    # (paths/paths-ignore, and likewise branches and tags), so such a workflow never runs for the shared guard.
    for event, spec in on.items():
        if isinstance(spec, dict):
            for key in FILTER_PAIRS:
                if key in spec and key + "-ignore" in spec:
                    problems.append("%s: has both %s and %s-ignore; GitHub rejects this workflow" % (event, key, key))
    for trig in TRIGGERS:
        spec = on.get(trig)
        if not isinstance(spec, dict) or not isinstance(spec.get("paths"), list):
            problems.append("%s: trigger is missing or has no paths: filter" % trig)
            continue
        paths = spec["paths"]
        ignored = spec.get("paths-ignore") or []
        # Gate 3 round 3 (Jupiter note, SHAI option): a pattern with a leading or trailing space or non-breaking space is
        # a different string from the one it looks like. This checker cannot tell how GitHub treats it, so it fails closed.
        for pat in paths + (ignored if isinstance(ignored, list) else [ignored]):
            if isinstance(pat, str) and pat != pat.strip():
                problems.append("%s: pattern %r has leading or trailing whitespace; this checker cannot evaluate it" % (trig, pat))
        for p in SHARED_PATHS:
            if p not in paths:
                problems.append("%s: paths filter is missing %s" % (trig, p))
            if "!" + p in paths or p in (ignored if isinstance(ignored, list) else []):
                problems.append("%s: %s is excluded from the filter" % (trig, p))
            effective = effectively_included(p, paths)
            if effective is None:
                problems.append("%s: a paths pattern that could exclude %s cannot be evaluated by this checker" % (trig, p))
            elif not effective and p in paths and "!" + p not in paths:
                problems.append("%s: %s is excluded by a later negative paths pattern (patterns apply in order)" % (trig, p))
            ignore_list = ignored if isinstance(ignored, list) else [ignored]
            for pat in ignore_list:
                rx = _glob_regex(pat) if isinstance(pat, str) else None
                if rx is None:
                    problems.append("%s: paths-ignore pattern %r cannot be evaluated by this checker" % (trig, pat))
                elif rx.match(p) and p not in ignore_list:
                    problems.append("%s: %s is excluded by paths-ignore pattern %r" % (trig, p, pat))
    return problems


# --------------------------------------------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------------------------------------------
def _read(path):
    return path.read_text(encoding="utf-8")


class VoiceSharedGuardTest(unittest.TestCase):
    def test_voice_app_has_no_copy_of_the_guard(self):
        for name in SHARED:
            self.assertFalse(
                (ROOT / "android-voice-research" / PKG / name).exists(),
                "android-voice-research must not keep its own copy of %s; it is shared from android-app" % name,
            )
        self.assertFalse(
            (ROOT / "android-voice-research" / "app/src/test/java/org/tuuwanasavi/synthshai/OutputGuardTest.kt").exists(),
            "the guard rule tests live in android-app only",
        )

    def test_shared_files_exist_in_android_app(self):
        for name in SHARED:
            self.assertTrue((ROOT / "android-app" / PKG / name).is_file(), "missing shared guard file %s" % name)

    def test_sync_source_folder_resolves_to_the_android_app_guard_folder(self):
        # SYNC_FROM is relative to android-voice-research/app (where build.gradle.kts lives).
        resolved = (GRADLE.parent / SYNC_FROM).resolve()
        self.assertEqual(resolved, (ROOT / "android-app" / PKG).resolve())
        self.assertTrue(resolved.is_dir())

    def test_voice_build_wiring_is_exact(self):
        self.assertEqual(check_gradle(_read(GRADLE)), [])

    def test_voice_ci_runs_when_the_shared_guard_changes(self):
        self.assertEqual(check_workflow(_read(WORKFLOW)), [])

    def test_voice_ci_path_filters_exist_for_push_and_pull_request(self):
        on = parse_on_section(_read(WORKFLOW))
        for trig in TRIGGERS:
            self.assertIsInstance(on.get(trig), dict, trig)
            for p in SHARED_PATHS:
                self.assertIn(p, on[trig]["paths"], "%s filter" % trig)
                self.assertTrue((ROOT / p).is_file(), "%s names a file that does not exist" % p)


class ParserSelfTest(unittest.TestCase):
    """The small parsers must not be fooled by comments, strings or nesting (that was the loose-substring fault)."""

    def test_comments_and_strings_are_not_code(self):
        code = strip_kotlin_comments('a() // dependsOn(x)\n/* tasks.named("preBuild") */ val s = "// not a comment"\n')
        self.assertNotIn("dependsOn", code)
        self.assertNotIn("preBuild", code)
        self.assertIn('"// not a comment"', code)

    def test_statements_only_report_the_top_level(self):
        top = statements('foo("a") { bar("b") { baz() } }\nval v = tasks.register<Sync>("n") { into("x") }\nandroid { inner() }')
        self.assertEqual([s.head for s in top], ["foo", "tasks.register<Sync>", "android"])
        self.assertEqual(top[1].var, "v")
        self.assertEqual([s.head for s in statements(top[0].block)], ["bar"])

    def test_unbalanced_gradle_is_an_error_not_a_pass(self):
        self.assertTrue(check_gradle("android { sourceSets"))
        self.assertTrue(check_gradle(""))

    def test_workflow_parser_reads_quotes_comments_and_flow_lists(self):
        text = (
            "name: x\non:\n  push:\n    branches: [a, 'b c']\n    paths:\n      - 'p/one'  # c\n      - \"p/two\"\n"
            "  pull_request:\n    paths:\n    - p/three\njobs:\n  j:\n    runs-on: x\n"
        )
        on = parse_on_section(text)
        self.assertEqual(on["push"]["branches"], ["a", "b c"])
        self.assertEqual(on["push"]["paths"], ["p/one", "p/two"])
        self.assertEqual(on["pull_request"]["paths"], ["p/three"])

    def test_workflow_parser_refuses_what_it_cannot_read(self):
        for bad in ("name: x\n", "on:\n  push:\n    paths:\n      - a\n    paths:\n      - b\n", "on:\n\tpush:\n",
                    "on:\n  push:\n    paths:\n      - key: value\n"):
            with self.assertRaises(ParseError, msg=bad):
                parse_on_section(bad)
        self.assertTrue(check_workflow("name: x\n"))

    def test_a_path_only_in_a_comment_is_not_in_the_filter(self):
        text = "on:\n  push:\n    paths:\n      - 'a'\n      # - 'b'\n  pull_request:\n    paths:\n      - 'a'\n"
        self.assertEqual(parse_on_section(text)["push"]["paths"], ["a"])


# ---- helpers for the mutation tests: take the REAL file text, change one thing in memory, never write to disk ----
def _mutate(original, old, new, count=1):
    """Replace old with new, insisting that old occurs exactly count times, so a changed file cannot make a mutation vacuous."""
    assert original.count(old) == count, "mutation target %r found %d times, expected %d" % (old, original.count(old), count)
    mutated = original.replace(old, new)
    assert mutated != original
    return mutated


def _drop_nth_line(original, needle, n, total):
    """Remove the n-th (0-based) line containing needle; insist there are exactly total such lines."""
    lines = original.splitlines(keepends=True)
    idx = [i for i, l in enumerate(lines) if needle in l]
    assert len(idx) == total, "%r found on %d lines, expected %d" % (needle, len(idx), total)
    del lines[idx[n]]
    mutated = "".join(lines)
    assert mutated != original
    return mutated


SRCDIR_LINE = 'sourceSets.getByName("main").java.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))'
PREBUILD_LINE = 'tasks.named("preBuild") { dependsOn(syncSharedGuard) }'
INCLUDE_LINE = 'include("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")'


class GradleWiringMutationTest(unittest.TestCase):
    """Each test removes or breaks ONE element of the real build.gradle.kts in memory; the checker must then fail."""

    @classmethod
    def setUpClass(cls):
        cls.real = _read(GRADLE)

    def assertFails(self, mutated, *needles):
        problems = check_gradle(mutated)
        self.assertTrue(problems, "checker still passes after the mutation")
        for n in needles:
            self.assertTrue(any(n in p for p in problems), "no problem mentions %r: %r" % (n, problems))

    def test_baseline_is_clean(self):
        self.assertEqual(check_gradle(self.real), [])

    # (a) srcDir registration
    def test_no_srcdir_fails(self):
        self.assertFails(_mutate(self.real, SRCDIR_LINE, ""), "srcDir")

    def test_commented_out_srcdir_fails(self):
        self.assertFails(_mutate(self.real, SRCDIR_LINE, "// " + SRCDIR_LINE), "srcDir")

    def test_srcdir_decoy_in_a_string_fails(self):
        self.assertFails(_mutate(self.real, SRCDIR_LINE, 'val decoy = "%s"' % SRCDIR_LINE.replace('"', '\\"')), "srcDir")

    def test_srcdir_in_a_nested_block_fails(self):
        self.assertFails(_mutate(self.real, SRCDIR_LINE, "if (false) { %s }" % SRCDIR_LINE), "srcDir")

    def test_srcdir_pointing_somewhere_else_fails(self):
        self.assertFails(_mutate(self.real, SRCDIR_LINE, SRCDIR_LINE.replace("shared-guard", "shared-gaurd")), "srcDir", "shared-gaurd")

    def test_srcdir_on_a_non_main_source_set_fails(self):
        self.assertFails(_mutate(self.real, SRCDIR_LINE, SRCDIR_LINE.replace('"main"', '"test"')), "srcDir")

    def test_srcdir_must_match_the_sync_destination(self):
        broken = _mutate(self.real, "into(layout.buildDirectory.dir(\"generated/shared-guard/kotlin\"))",
                         "into(layout.buildDirectory.dir(\"generated/shared-guard/other\"))")
        self.assertFails(broken, "Sync: the task must", "into(layout.buildDirectory.dir(")

    def test_kotlin_srcdir_spelling_is_accepted_but_exact(self):
        self.assertEqual(check_gradle(_mutate(self.real, SRCDIR_LINE, SRCDIR_LINE.replace(".java.", ".kotlin."))), [])

    # (b) preBuild dependency
    def test_no_dependson_fails(self):
        self.assertFails(_mutate(self.real, PREBUILD_LINE, 'tasks.named("preBuild") { }'), "preBuild")

    def test_removed_prebuild_line_fails(self):
        self.assertFails(_mutate(self.real, PREBUILD_LINE, ""), "preBuild")

    def test_commented_out_dependson_fails(self):
        self.assertFails(_mutate(self.real, PREBUILD_LINE, "// " + PREBUILD_LINE), "preBuild")

    def test_dependson_decoy_in_a_string_fails(self):
        self.assertFails(_mutate(self.real, PREBUILD_LINE, 'val decoy = "%s"' % PREBUILD_LINE.replace('"', '\\"')), "preBuild")

    def test_dependson_the_wrong_task_fails(self):
        self.assertFails(_mutate(self.real, PREBUILD_LINE, 'tasks.named("preBuild") { dependsOn("clean") }'), "preBuild")

    def test_dependson_on_a_different_task_fails(self):
        self.assertFails(_mutate(self.real, PREBUILD_LINE, 'tasks.named("assemble") { dependsOn(syncSharedGuard) }'), "preBuild")

    def test_dependson_inside_a_nested_block_fails(self):
        self.assertFails(_mutate(self.real, PREBUILD_LINE, 'tasks.named("preBuild") { if (false) { dependsOn(syncSharedGuard) } }'), "preBuild")

    # (c) Sync task
    def test_each_shared_file_missing_from_the_sync_fails(self):
        for name in SHARED:
            with self.subTest(missing=name):
                others = ", ".join('"%s"' % n for n in SHARED if n != name)
                self.assertFails(_mutate(self.real, INCLUDE_LINE, "include(%s)" % others), "missing %s" % name)

    def test_wildcard_include_is_not_the_exact_files(self):
        self.assertFails(_mutate(self.real, INCLUDE_LINE, 'include("*.kt")'), *["missing %s" % n for n in SHARED])

    def test_no_include_at_all_fails(self):
        self.assertFails(_mutate(self.real, INCLUDE_LINE, ""), *["missing %s" % n for n in SHARED])

    def test_each_shared_file_excluded_fails(self):
        for name in SHARED:
            with self.subTest(excluded=name):
                self.assertFails(_mutate(self.real, INCLUDE_LINE, INCLUDE_LINE + '\n        exclude("%s")' % name), "%s is excluded" % name)

    def test_a_misspelled_shared_file_fails(self):
        self.assertFails(_mutate(self.real, '"VietnameseRules.kt"', '"VietnameseRule.kt"'), "missing VietnameseRules.kt")

    def test_sync_copying_from_the_wrong_folder_fails(self):
        self.assertFails(_mutate(self.real, "../../android-app/", "../android-app/"), "no single  from(")

    def test_sync_without_a_destination_fails(self):
        self.assertFails(_mutate(self.real, '    into(layout.buildDirectory.dir("generated/shared-guard/kotlin"))\n', ""), "Sync: the task must")

    def test_sync_registered_as_a_different_task_type_fails(self):
        self.assertFails(_mutate(self.real, "tasks.register<Sync>", "tasks.register<Copy>"), "Sync:")

    def test_sync_registered_under_another_name_fails(self):
        self.assertFails(_mutate(self.real, 'tasks.register<Sync>("syncSharedGuard")', 'tasks.register<Sync>("syncGuard")'), "Sync:")

    def test_sync_task_deleted_fails(self):
        start = self.real.index("val syncSharedGuard")
        end = self.real.index("// Phone builds remain ARM64")
        self.assertFails(self.real[:start] + self.real[end:], "Sync:")

    def test_everything_removed_reports_every_element(self):
        mutated = _mutate(_mutate(self.real, SRCDIR_LINE, ""), PREBUILD_LINE, "")
        self.assertFails(mutated, "srcDir", "preBuild")


class WorkflowTriggerMutationTest(unittest.TestCase):
    """Each test removes or breaks ONE shared path in ONE trigger of the real workflow, in memory."""

    @classmethod
    def setUpClass(cls):
        cls.real = _read(WORKFLOW)

    def assertFails(self, mutated, *needles):
        problems = check_workflow(mutated)
        self.assertTrue(problems, "checker still passes after the mutation")
        for n in needles:
            self.assertTrue(any(n in p for p in problems), "no problem mentions %r: %r" % (n, problems))
        return problems

    def test_baseline_is_clean(self):
        self.assertEqual(check_workflow(self.real), [])

    def test_each_shared_path_missing_from_each_trigger_fails_that_trigger_only(self):
        for n, trig in enumerate(TRIGGERS):  # push is listed before pull_request in the file
            other = TRIGGERS[1 - n]
            for path in SHARED_PATHS:
                with self.subTest(trigger=trig, path=path):
                    problems = self.assertFails(_drop_nth_line(self.real, path, n, 2), "%s: paths filter is missing %s" % (trig, path))
                    self.assertEqual(len(problems), 1, problems)
                    self.assertFalse(any(p.startswith(other) for p in problems), problems)

    def test_path_replaced_by_a_comment_fails(self):
        for n, trig in enumerate(TRIGGERS):
            for path in SHARED_PATHS:
                with self.subTest(trigger=trig, path=path):
                    lines = self.real.splitlines(keepends=True)
                    idx = [i for i, l in enumerate(lines) if path in l]
                    lines[idx[n]] = "      # - '%s'\n" % path
                    self.assertFails("".join(lines), "%s: paths filter is missing %s" % (trig, path))

    def test_a_misspelled_path_fails(self):
        for path in SHARED_PATHS:
            with self.subTest(path=path):
                self.assertFails(_mutate(self.real, "'%s'" % path, "'%s'" % path.replace(".kt", ".kts"), count=2),
                                 "push: paths filter is missing %s" % path, "pull_request: paths filter is missing %s" % path)

    def test_a_path_negated_with_bang_fails(self):
        path = SHARED_PATHS[0]
        self.assertFails(_mutate(self.real, "      - '%s'\n" % path, "      - '%s'\n      - '!%s'\n" % (path, path), count=2),
                         "push: %s is excluded" % path)

    def test_a_path_in_paths_ignore_fails(self):
        path = SHARED_PATHS[1]
        broken = _mutate(self.real, "  pull_request:\n    paths:\n", "  pull_request:\n    paths-ignore:\n      - '%s'\n    paths:\n" % path)
        self.assertFails(broken, "pull_request: %s is excluded" % path)

    def test_a_trigger_removed_entirely_fails(self):
        start = self.real.index("  pull_request:")
        end = self.real.index("permissions:")
        self.assertFails(self.real[:start] + "\n" + self.real[end:], "pull_request: trigger is missing")
        pstart = self.real.index("  push:")
        pend = self.real.index("  pull_request:")
        self.assertFails(self.real[:pstart] + self.real[pend:], "push: trigger is missing")

    def test_a_trigger_without_a_paths_filter_fails(self):
        self.assertFails(_mutate(self.real, "  pull_request:\n    paths:\n", "  pull_request:\n    types: [opened]\n    pathz:\n"),
                         "pull_request: trigger is missing or has no paths")

    def test_all_paths_removed_reports_both_triggers(self):
        text = self.real
        for path in SHARED_PATHS:
            text = _drop_nth_line(_drop_nth_line(text, path, 0, 2), path, 0, 1)
        problems = self.assertFails(text)
        self.assertEqual(len(problems), 2 * len(SHARED_PATHS))


if __name__ == "__main__":
    unittest.main()
