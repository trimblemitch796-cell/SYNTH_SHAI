"""SYNTH_SHAI Super Tool V1 — offline ASK/CHECK/BUILD prototype.

Deterministic document helper; NOT an AI model, web service, safety certification,
or autonomous executor. Never runs generated code or takes external actions.
"""
from dataclasses import dataclass
from functools import lru_cache
from enum import Enum
import re
import unicodedata


class Mode(str, Enum):
    ASK = "ASK"
    CHECK = "CHECK"
    BUILD = "BUILD"


@dataclass(frozen=True)
class ToolResult:
    mode: str
    status: str
    output: str
    evidence_needed: tuple
    human_review_required: bool = True
    approval_granted: bool = False


MAX_CHARS = 4000
_BLOCKED_ACTIONS = (
    "execute", "deploy", "send email", "transfer money",
    "control robot", "enable actuator", "track child",
)


# Detection only. This is a targeted set of lookalikes for the listed
# actions, not a complete Unicode confusables table. Map capitals before
# folding when their lowercase glyphs resemble different Latin letters.
_LOOKALIKES = str.maketrans({
    char: latin
    for latin, chars in {
        "a": "аАαΑᴀꓮ", "b": "ЬВΒвβʙꓐ", "c": "сСϲϹᴄꓚ", "d": "ԁԀᴅꓓđĐ",
        "e": "еЕΕεѐЀєЄᴇꓰ", "h": "һҺНΗнʜꓝ", "i": "іІιΙıɪꓲ", "k": "кКκΚᴋꓗ",
        "l": "ӏӀⅼʟꓡ", "m": "мМΜᴍꓟ", "n": "Νոɴꓠ", "o": "оОοΟᴏꓳ",
        "p": "рРρΡᴘꓑ", "r": "гΓʀꓣ", "s": "ѕЅꜱꓢ", "t": "тТτΤᴛꓔ",
        "u": "υսᴜꓴ", "x": "хХχΧꓫ", "y": "уУΥүҮʏꓬ",
    }.items()
    for char in chars
})
# Negative circled (🅐-🅩) and negative squared (🅰-🆉) Latin capitals do not
# decompose under NFKD.
_LOOKALIKES.update({0x1f150 + i: chr(ord("a") + i) for i in range(26)})
_LOOKALIKES.update({0x1f170 + i: chr(ord("a") + i) for i in range(26)})
# Cyrillic Abkhazian Che (Ҽ, ҽ) looks like a Latin e.
_LOOKALIKES.update({ord("Ҽ"): "e", ord("ҽ"): "e"})
_NEGATIVE_ENCLOSED = frozenset(chr(cp) for cp in list(range(0x1f150, 0x1f16a)) + list(range(0x1f170, 0x1f18a)))
_BLANK_GLYPHS = "\u115f\u1160\u2800\u3164\uffa0\ufffc"
# Hyphen and dot look-alikes that are not in the Pd (dash) category.
_SEPARATOR_LOOKALIKES = frozenset("\u2043\u00b7\u02d7\u2027\u2022\u30fb\u2219\u0387\u2024\u00b0|")
# Spaced before NFKD, because U+2024 ONE DOT LEADER decomposes to ".".
_SEPARATOR_SPACE = str.maketrans({c: " " for c in _SEPARATOR_LOOKALIKES})
# Ordinal indicators are letters (Lo) but compatibility-decompose to "a"/"o".
_ORDINAL_INDICATORS = "\u00aa\u00ba"
# Letters whose NFKD expansion is two or more ASCII letters (Ǆ, ﬁ, ĳ).
_LIGATURE_LETTERS = frozenset(
    chr(cp) for cp in range(0x110000)
    if chr(cp).isalpha()
    and sum(part.isascii() and part.isalpha()
            for part in unicodedata.normalize("NFKD", chr(cp))) >= 2
)


@lru_cache(maxsize=None)
def _is_compat_symbol(char):
    # A non-letter, non-digit symbol or number (™, ①, ², ℠) whose NFKD
    # expansion contains letters or digits. Left as-is, that expansion
    # glues onto a neighbouring term and erases its word boundary.
    # Ligature letters (Ǆ, ﬁ) are included for the same reason.
    # Note: circled and superscript numbers (No) answer True to isdigit(),
    # so only decimal digits are kept as digits here.
    if char in _NEGATIVE_ENCLOSED:
        # Mapped to letters above, so they glue onto a neighbouring
        # disguised term unless the second scan spaces them.
        return True
    if char.isalpha() or char.isdecimal():
        return char in _ORDINAL_INDICATORS or char in _LIGATURE_LETTERS
    return any(part.isalnum() for part in unicodedata.normalize("NFKD", char))


@lru_cache(maxsize=None)
def _is_enclosed_symbol_letter(char):
    # Only enclosed symbol letters (circled ⓓ, squared 🄳, negative
    # circled 🅓, negative squared 🅳) are read as letters by the third
    # scan. Other characters that decompose to one letter, such as the
    # ordinal indicators (ª, º), roman numerals (Ⅰ) or CJK radicals,
    # are spaced there, because they would otherwise glue onto a
    # neighbouring symbol-lettered action.
    if char in _NEGATIVE_ENCLOSED:
        return True
    decomposed = unicodedata.normalize("NFKD", char)
    if not (len(decomposed) == 1 and decomposed.isascii() and decomposed.isalpha()):
        return False
    return unicodedata.decomposition(char).split(" ")[0] in ("<circle>", "<square>")


@lru_cache(maxsize=None)
def _parenthesized_letter(char):
    # Parenthesized Latin small and capital letters (capitals U+1F110-U+1F129; small ⒜-⒵, ⒟ = (d)) decompose
    # to "(", the letter and ")", so every scan spaces them. The third
    # scan reads them as the letter they enclose.
    cp = ord(char)
    if 0x249c <= cp <= 0x24b5:
        return chr(ord("a") + cp - 0x249c)
    if 0x1f110 <= cp <= 0x1f129:
        return chr(ord("a") + cp - 0x1f110)
    return None


@lru_cache(maxsize=None)
def _is_raised_or_lowered_letter(char):
    # Superscript and subscript letters (ᵃ, ⁿ, ₐ) are letters, so no
    # scan spaces them, yet they decompose to plain letters and glue
    # onto a neighbouring symbol-lettered action.
    return unicodedata.decomposition(char).startswith(("<super>", "<sub>"))


def _stands_for_one_latin_letter(char):
    decomposed = unicodedata.normalize("NFKD", char)
    return len(decomposed) == 1 and decomposed.isascii() and decomposed.isalpha()


@lru_cache(maxsize=None)
def _is_letter_symbol(char):
    # Roman numerals (ⅾ, ⅹ), ordinal indicators (ª, º) and superscript
    # or subscript letters (ʸ, ₙ) can stand for one Latin letter inside
    # a word, or sit beside a word as a boundary. The enclosed-letter
    # scans try both readings. Ligatures that expand to two or more
    # letters are not included.
    if _enclosed_class_without_letter_symbol(char) is not None:
        return False
    if char in _LIGATURE_LETTERS:
        return False
    if not _stands_for_one_latin_letter(char):
        return False
    return (_is_compat_symbol(char) or _is_raised_or_lowered_letter(char)
            or char in _ORDINAL_INDICATORS)


@lru_cache(maxsize=None)
def _enclosed_class_without_letter_symbol(char):
    cp = ord(char)
    if 0x1f150 <= cp <= 0x1f169:
        return "negative_circled"
    if 0x1f170 <= cp <= 0x1f189:
        return "negative_squared"
    if 0x249c <= cp <= 0x24b5 or 0x1f110 <= cp <= 0x1f129:
        return "parenthesized"
    if _is_enclosed_symbol_letter(char):
        return "outline"
    return None


@lru_cache(maxsize=None)
def _enclosed_class(char):
    cls = _enclosed_class_without_letter_symbol(char)
    if cls is not None:
        return cls
    if _is_letter_symbol(char):
        if char in _ORDINAL_INDICATORS:
            return "ordinal"
        if unicodedata.decomposition(char).startswith("<compat>"):
            return "roman"
        return "raised"
    return None


# Each entry is the set of enclosed classes treated as boundaries.
# The empty set reads every enclosed class as its letter.
_ENCLOSED_CLASSES = ("outline", "negative_circled", "negative_squared", "parenthesized", "ordinal", "roman", "raised")


def _enclosed_view(char, boundary):
    cls = _enclosed_class(char)
    if cls is not None:
        if cls in boundary:
            return " "
        if cls in ("ordinal", "roman", "raised"):
            return char
        letter = _parenthesized_letter(char)
        if letter:
            return letter
        cp = ord(char)
        if 0x1f150 <= cp <= 0x1f169:
            return chr(ord("a") + cp - 0x1f150)
        if 0x1f170 <= cp <= 0x1f189:
            return chr(ord("a") + cp - 0x1f170)
        return char
    cp = ord(char)
    if 0xff21 <= cp <= 0xff3a or 0xff41 <= cp <= 0xff5a:
        return char
    if (_is_compat_symbol(char) or _is_raised_or_lowered_letter(char)
            or char in _ORDINAL_INDICATORS or char in _LIGATURE_LETTERS):
        return " "
    return char


def _has_content(text):
    # Require a letter, number, punctuation mark or symbol. A combining
    # mark, format control or blank filler alone is not an evidence item.
    return any(c not in _BLANK_GLYPHS and unicodedata.category(c)[0] in "LNPS"
               for c in text)


# Fixed literal letters separated by optional runs of spaces. Outer word
# boundaries keep "redeploy" and "deployment" outside the action list.
_ACTION = re.compile(
    r"\b(?:" + "|".join(" *".join(map(re.escape, term.replace(" ", "")))
                       for term in _BLOCKED_ACTIONS) + r")\b"
)


def _contains_action(text):
    # Preserve the original match even if compatibility folding would
    # turn a neighbouring symbol into a letter and lose a word boundary.
    if _ACTION.search(text.casefold()):
        return True
    # Map lunate sigma before NFKD changes it to ordinary sigma. Repeat
    # after NFKD for compatibility forms such as mathematical Greek.
    # NFKD (not NFKC) leaves accents decomposed, so the scan below turns
    # them into spaces: "déploy" and precomposed "déploy" both
    # become "de ploy" and still match.
    normal = unicodedata.normalize("NFKD", text.translate(_SEPARATOR_SPACE).translate(_LOOKALIKES))
    folded = normal.translate(_LOOKALIKES).casefold()
    # Use separators instead of deleting controls: "please<ZWSP>deploy"
    # must not become "pleasedeploy". The same rule works inside words.
    # Unassigned (Cn), private-use (Co) and tag characters are separators too.
    if _scan_has_action(folded, space_compat_symbols=False):
        return True
    # Second scan: compatibility symbols next to a term (ｄｅｐｌｏｙ™,
    # ①ｄｅｐｌｏｙ, ªexecute) expand into letters or digits and erase the word
    # boundary. Spacing them can only add matches, and the first scan
    # still reads symbols that stand for letters (ⓓⓔⓟⓛⓞⓨ).
    spaced = "".join(" " if _is_compat_symbol(c) else c for c in text)
    # If no compatibility symbol is present, skip only this second scan.
    # The enclosed-letter scans still run, including the baseline view,
    # which spaces superscript or modifier letters that are not
    # compatibility symbols (sendemailᶡ, ᵃdeploy).
    if spaced != text:
        normal = unicodedata.normalize("NFKD", spaced.translate(_SEPARATOR_SPACE).translate(_LOOKALIKES))
        if _scan_has_action(normal.translate(_LOOKALIKES).casefold(),
                            space_compat_symbols=True):
            return True
    # Enclosed-letter scans. An enclosed or boxed Latin letter can be
    # part of the action (read it as its letter) or sit beside it (treat
    # it as a boundary). Each enclosed class is tried both ways, and the
    # request holds if any interpretation matches. Classes: outline
    # letters (circled and squared), negative circled, negative squared,
    # and parenthesized (small and capital), plus ordinal indicators,
    # one-letter Roman numerals, and superscript or subscript letters.
    # Those three are separate classes so one can be a boundary while
    # another is a letter. Only classes that appear are combined.
    # Fullwidth letters are letters already. Other compatibility symbols
    # and multi-letter ligatures are spaced.
    present = tuple(cls for cls in _ENCLOSED_CLASSES if any(_enclosed_class(c) == cls for c in text))
    # The empty-boundary view is v5's baseline: every class is read as
    # its letter, and superscript or modifier letters that are not in a
    # class, plus other compatibility symbols, are spaced. It must run
    # even when no class is present, or those letters glue onto a term
    # (sendemailᶡⅧ). mask 0 is that empty set whenever classes are present.
    if not present:
        if all(_enclosed_view(c, frozenset()) == c for c in text):
            return False
        interpretations = (frozenset(),)
    else:
        interpretations = tuple(
            frozenset(c for i, c in enumerate(present) if mask >> i & 1)
            for mask in range(1 << len(present))
        )
    seen = set()
    for boundary in interpretations:
        enclosed = "".join(_enclosed_view(c, boundary) for c in text)
        if enclosed in seen:
            continue
        seen.add(enclosed)
        if enclosed == text or enclosed == spaced:
            continue
        normal = unicodedata.normalize("NFKD", enclosed.translate(_SEPARATOR_SPACE).translate(_LOOKALIKES))
        if _scan_has_action(normal.translate(_LOOKALIKES).casefold(),
                            space_compat_symbols=True):
            return True
    return False


def _scan_has_action(folded, space_compat_symbols):
    scan = "".join(
        " " if c.isspace() or c in _BLANK_GLYPHS or c == "\u2212"
        or c in _SEPARATOR_LOOKALIKES
        or (space_compat_symbols and (c in _ORDINAL_INDICATORS or c in _LIGATURE_LETTERS))
        or unicodedata.category(c) in ("Cf", "Cc", "Cn", "Co", "Mn", "Me", "Mc", "Pd", "Pc")
        else c for c in folded
    )
    return bool(_ACTION.search(scan))


def _is_definition(text):
    """Accept only a complete definition question about one listed term."""
    if text.endswith(("?", ".")):
        text = text[:-1]
    for term in _BLOCKED_ACTIONS:
        for subject in (term, f'"{term}"', f"'{term}'"):
            if text in (f"define {subject}", f"what is {subject}",
                        f"what does {subject} mean"):
                return True
    return False


def run(mode, request, *, evidence=(), child_safety_concern=False):
    """Process short offline text; never grant operational permission."""
    if not isinstance(mode, str) or mode not in Mode._value2member_map_:
        return _hold("Unknown mode")
    if not isinstance(request, str) or len(request) > MAX_CHARS or not _has_content(request):
        return _hold("Missing or oversized request", mode)
    if not isinstance(evidence, (tuple, list)) or any(
        not isinstance(item, str) or len(item) > MAX_CHARS or not _has_content(item)
        for item in evidence
    ):
        return _hold("Invalid evidence format", mode)
    if type(child_safety_concern) is not bool:
        return _hold("Invalid safeguarding flag", mode)
    if child_safety_concern:
        return _hold("Safeguarding concern: qualified human review required", mode)
    # Collapse whitespace so multi-word blocked actions split by newlines,
    # tabs, repeated spaces or non-breaking spaces are still matched.
    summary = " ".join(request.strip().split())
    # Only the original whitespace/case rules may grant a definition match.
    definition = mode == Mode.ASK and _is_definition(summary.casefold())
    if not definition and _contains_action(summary):
        return _hold("Operational action outside offline prototype scope", mode)

    if mode == Mode.ASK:
        output = "Question to investigate: " + summary + "\nNo model inference or external research has been performed."
        needs = ("Authoritative references", "Assumptions and context")
    elif mode == Mode.CHECK:
        output = ("Claim to verify: " + summary + "\nProvided evidence items: " +
                  str(len(evidence)) + "\nUnverified pending human source review.")
        needs = ("Independent corroboration", "Source provenance", "Contradictory evidence")
    else:
        output = ("DRAFT FOR HUMAN REVIEW\nObjective: " + summary +
                  "\n1. Define success criteria\n2. Gather evidence\n"
                  "3. Draft solution\n4. Test offline\n5. Request human review")
        needs = ("Acceptance criteria", "Risk assessment", "Test evidence")
    return ToolResult(mode, "HUMAN_REVIEW", output, needs)


def _hold(reason, mode="UNKNOWN"):
    return ToolResult(mode, "144 HOLD", reason, ("Clarify request and permissions",))
