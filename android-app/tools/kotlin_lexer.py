r"""A small, strict lexer for Kotlin source and Gradle Kotlin DSL scripts (.kts), used by the offline evidence checkers.

SHAI gate 3 round 2 review, finding 1: the earlier checkers stripped comments and strings with simple scans, so
  - a nested block comment  /* outer /* nested */ OutputGuard.guard(it) */  left the call visible after the first */,
  - a string template  "${"OutputGuard.guard(raw)"}"  made the inner string look like code, and
  - a Gradle registration inside a nested comment was still read as a registration.
This lexer follows Kotlin's own rules for the constructs that can hide text from a checker:
  - line comments  // ...  and block comments  /* ... */  which NEST in Kotlin;
  - string literals  "..."  with escapes, and triple-quoted raw strings  (which end at the LAST quote of a closing run);
  - string templates  $name  and  ${ expression }  inside both kinds of string. The expression is Kotlin code, so it
    may itself hold strings, comments, char literals and braces; nesting is followed to the matching close brace;
  - char literals  'x'  '\n'  '\u0041';
  - backquoted identifiers (code_only() replaces each by a placeholder: a name that spells a call is not a call, and
    kotlinc does accept such names as labels, import aliases and enum entries), and the short template of a backquoted identifier (dollar, backquote, name, backquote) inside
    strings. The name may hold a double quote, so it must be consumed whole (Jupiter and SHAI, gate 3 round 3);
  - multi-dollar interpolation (a dollar sign directly before a string's opening quote) is refused.
The lexer is iterative: nested templates are tracked with an explicit stack, so deep nesting cannot cause a RecursionError.
Anything it cannot read exactly (an unterminated literal or comment, an unknown escape, a newline inside a "..." string,
a malformed char literal) raises LexError, and every checker that uses it treats that as a FAILED check (fail closed).
Groovy build scripts (build.gradle without .kts) are NOT supported: Groovy has other string forms ('...', /.../,
$/.../$), so the checkers refuse such files instead of reading them with Kotlin rules.

Written by 水銀 (Grok Bot) for Mitch, SHAI gate 3 round 3.
"""

SIMPLE_ESCAPES = set("tbnr'\"\\$")
HEX = set("0123456789abcdefABCDEF")
TEMPLATE_OPEN = "$" + "{"
BACKQUOTE = "\x60"


class LexError(ValueError):
    pass


def _escape_end(text, j):
    """text[j] is a backslash inside a string or char literal; return the index just after the escape sequence."""
    if j + 1 >= len(text):
        raise LexError("unterminated escape at %d" % j)
    c = text[j + 1]
    if c in SIMPLE_ESCAPES:
        return j + 2
    if c == "u":
        digits = text[j + 2:j + 6]
        if len(digits) == 4 and all(d in HEX for d in digits):
            return j + 6
        raise LexError("bad \\u escape at %d" % j)
    raise LexError("unsupported escape \\%s at %d" % (c, j))


def block_comment_end(text, i):
    """text[i:i+2] == '/*'; return the index just after the matching '*/' (Kotlin block comments nest)."""
    depth, j, n = 0, i, len(text)
    while j < n:
        if text.startswith("/*", j):
            depth += 1
            j += 2
        elif text.startswith("*/", j):
            depth -= 1
            j += 2
            if depth == 0:
                return j
        else:
            j += 1
    raise LexError("unterminated block comment starting at %d" % i)


def line_comment_end(text, i):
    j = text.find("\n", i)
    return len(text) if j < 0 else j


def template_ident_end(text, j):
    """text[j] is a dollar sign and text[j+1] a backquote: Kotlin reads this inside a string as the short template of an
    escaped identifier ($`name`). The name is one or more characters other than a backquote or a line break, so it MAY hold a
    double quote (Jupiter and SHAI, gate 3 round 3). Return the index just after the closing backquote. When no such
    closing backquote follows on the same line, Kotlin would take the dollar as a plain character; this lexer cannot be
    sure the string is read the same way, so it raises (fail closed)."""
    k, n = j + 2, len(text)
    while k < n and text[k] not in (BACKQUOTE, "\n", "\r"):
        k += 1
    if k >= n or text[k] != BACKQUOTE or k == j + 2:
        raise LexError("unreadable dollar-backquote template at %d" % j)
    return k + 1


def _flat_skip(text, j):
    """End of a comment, char literal or backquoted identifier that starts at j (none of these can hold another string);
    None when none starts here. Strings are handled by string_end."""
    c = text[j]
    if c == "/":
        if text.startswith("//", j):
            return line_comment_end(text, j)
        if text.startswith("/*", j):
            return block_comment_end(text, j)
        return None
    if c == "'":
        return char_end(text, j)
    if c == BACKQUOTE:
        return backquote_end(text, j)
    return None


_CODE, _PLAIN, _RAW = "code", "plain", "raw"


def string_end(text, i):
    """text[i] == '"' starts a string literal (plain or raw); return the index just after it.

    Iterative (an explicit stack, no recursion): a template expression can hold further strings with templates of their
    own, and a deeply nested input must not exhaust Python's stack (Hope, gate 3 round 3). Each stack frame is the
    text of a plain string, of a raw string, or of the code inside one template expression (with its brace depth)."""
    n = len(text)
    if i > 0 and text[i - 1] == "$":
        raise LexError("multi-dollar string interpolation is not supported (at %d)" % i)
    raw = text.startswith('"""', i)
    modes = [_RAW if raw else _PLAIN]
    depths = [0]
    j = i + (3 if raw else 1)
    while modes:
        if j >= n:
            raise LexError("unterminated %s starting at %d" % ("string template or literal", i))
        mode, c = modes[-1], text[j]
        if mode == _CODE:
            if c == '"':
                if text[j - 1] == "$":
                    raise LexError("multi-dollar string interpolation is not supported (at %d)" % j)
                if text.startswith('"""', j):
                    modes.append(_RAW)
                    j += 3
                else:
                    modes.append(_PLAIN)
                    j += 1
                depths.append(0)
                continue
            k = _flat_skip(text, j)
            if k is not None:
                j = k
                continue
            if c == "{":
                depths[-1] += 1
            elif c == "}":
                depths[-1] -= 1
                if depths[-1] == 0:
                    modes.pop()
                    depths.pop()
            j += 1
            continue
        if c == "$":
            if text.startswith(TEMPLATE_OPEN, j):
                modes.append(_CODE)
                depths.append(1)
                j += 2
            elif text.startswith("$" + BACKQUOTE, j):
                j = template_ident_end(text, j)
            else:
                j += 1
            continue
        if mode == _PLAIN:
            if c in "\n\r":
                raise LexError("newline inside a string literal")
            if c == "\\":
                j = _escape_end(text, j)
                continue
            if c == '"':
                modes.pop()
                depths.pop()
        elif c == '"' and text.startswith('"""', j):
            k = j + 3
            while k < n and text[k] == '"':
                k += 1
            modes.pop()
            depths.pop()
            j = k
            continue
        j += 1
    return j


def char_end(text, i):
    """text[i] == "'" starts a char literal; return the index just after it."""
    j = i + 1
    if j >= len(text) or text[j] in "'\n\r":
        raise LexError("malformed char literal at %d" % i)
    j = _escape_end(text, j) if text[j] == "\\" else j + 1
    if j >= len(text) or text[j] != "'":
        raise LexError("malformed char literal at %d" % i)
    return j + 1


def backquote_end(text, i):
    j = i + 1
    while j < len(text):
        if text[j] == BACKQUOTE:
            if j == i + 1:
                raise LexError("empty backquoted identifier at %d" % i)
            return j + 1
        if text[j] in "\n\r":
            break
        j += 1
    raise LexError("unterminated backquoted identifier at %d" % i)


def skip_non_code(text, i):
    """If a comment, string, char literal or backquoted identifier starts at i, return the index just after it;
    otherwise None."""
    c = text[i]
    if c == '"':
        return string_end(text, i)
    return _flat_skip(text, i)


_KINDS = {"/": "comment", '"': "string", "'": "char", BACKQUOTE: "ident"}


def segments(text):
    """Split text into (kind, start, end) pieces; kind is code, comment, string, char or ident (backquoted).
    A RecursionError (not expected: the lexer is iterative) is reported as a LexError, so every caller fails closed."""
    try:
        return _segments(text)
    except RecursionError:
        raise LexError("input nests too deeply to read") from None


def _segments(text):
    out, i, start, n = [], 0, 0, len(text)
    while i < n:
        c = text[i]
        if c in _KINDS:
            end = skip_non_code(text, i)
            if end is not None:
                if start < i:
                    out.append(("code", start, i))
                out.append((_KINDS[c], i, end))
                i = start = end
                continue
        i += 1
    if start < n:
        out.append(("code", start, n))
    return out


def without_comments(text):
    """text with every comment removed (its newlines kept, otherwise one space); strings, chars and code unchanged."""
    return "".join((("\n" * text.count("\n", a, b)) or " ") if kind == "comment" else text[a:b]
                   for kind, a, b in segments(text))


def code_only(text):
    """Only executable Kotlin text: comments removed and every string or char literal emptied (including the
    expressions of its templates, so a call there does not count: fail closed). Every backquoted identifier is replaced by
    a fixed placeholder, so its text can never spell a call (Pluto, gate 3 round 3): kotlinc 2.0.21 accepts a name such as
    a backquoted  OutputGuard.guard(it)  as a LABEL, an IMPORT ALIAS and an ENUM ENTRY. The cost is that a real call
    written  OutputGuard.<backquoted guard>(x)  no longer counts (fail closed)."""
    out = []
    for kind, a, b in segments(text):
        if kind == "comment":
            out.append(("\n" * text.count("\n", a, b)) or " ")
        elif kind == "string":
            out.append('""')
        elif kind == "char":
            out.append("' '")
        elif kind == "ident":
            out.append(BACKQUOTE + "_" + BACKQUOTE)
        else:
            out.append(text[a:b])
    return "".join(out)


_SIMPLE_VALUES = {"t": "\t", "b": "\b", "n": "\n", "r": "\r", "'": "'", '"': '"', "\\": "\\", "$": "$"}


def plain_string_value(literal):
    """The value of one complete string literal without templates, escapes decoded; None when it has a template
    (its value is not known statically) or is not a single complete literal."""
    if literal.startswith('"""'):
        if len(literal) < 6 or not literal.endswith('"""'):
            return None
        body = literal[3:-3]
        return None if "$" in body else body
    if len(literal) < 2 or literal[0] != '"' or literal[-1] != '"':
        return None
    out, j, body = [], 0, literal[1:-1]
    while j < len(body):
        c = body[j]
        if c == "\\":
            e = body[j + 1:j + 2]
            if e == "u":
                out.append(chr(int(body[j + 2:j + 6], 16)))
                j += 6
            elif e in _SIMPLE_VALUES:
                out.append(_SIMPLE_VALUES[e])
                j += 2
            else:
                return None
        elif c == "$" and (body[j + 1:j + 2].isidentifier() or body[j + 1:j + 2] in ("{", BACKQUOTE)):
            return None   # a template of any form (name, braces or backquoted name): the value is not known statically
        elif c == '"':
            return None
        else:
            out.append(c)
            j += 1
    return "".join(out)
