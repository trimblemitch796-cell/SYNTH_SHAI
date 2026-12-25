"""SYNTH_SHAI Super Tool V1 — offline ASK/CHECK/BUILD prototype.

Deterministic document helper; NOT an AI model, web service, safety certification,
or autonomous executor. Never runs generated code or takes external actions.
"""
from dataclasses import dataclass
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
# Negative squared Latin capitals (🅰-🆉) do not decompose under NFKD.
_LOOKALIKES.update({0x1f170 + i: chr(ord("a") + i) for i in range(26)})
_BLANK_GLYPHS = "\u115f\u1160\u2800\u3164\uffa0\ufffc"
# Hyphen and dot look-alikes that are not in the Pd (dash) category.
_SEPARATOR_LOOKALIKES = frozenset("\u2043\u00b7\u02d7\u2027\u2022\u30fb\u2219\u0387\u2024")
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


def _is_compat_symbol(char):
    # A non-letter, non-digit symbol or number (™, ①, ², ℠) whose NFKD
    # expansion contains letters or digits. Left as-is, that expansion
    # glues onto a neighbouring term and erases its word boundary.
    # Ligature letters (Ǆ, ﬁ) are included for the same reason.
    # Note: circled and superscript numbers (No) answer True to isdigit(),
    # so only decimal digits are kept as digits here.
    if char.isalpha() or char.isdecimal():
        return char in _ORDINAL_INDICATORS or char in _LIGATURE_LETTERS
    return any(part.isalnum() for part in unicodedata.normalize("NFKD", char))


def _stands_for_one_letter(char):
    # Symbol letters such as circled or squared letters (ⓓ, 🄳) and the
    # ordinal indicators (ª, º) decompose to exactly one letter.
    decomposed = unicodedata.normalize("NFKD", char)
    return len(decomposed) == 1 and decomposed.isalpha()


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
    if spaced == text:
        return False
    normal = unicodedata.normalize("NFKD", spaced.translate(_SEPARATOR_SPACE).translate(_LOOKALIKES))
    if _scan_has_action(normal.translate(_LOOKALIKES).casefold(),
                        space_compat_symbols=True):
        return True
    # Third scan: one extra symbol can hide a symbol-lettered action
    # (™ⓓⓔⓟⓛⓞⓨ, ①ⓔⓧⓔⓒⓤⓣⓔ). The first scan sees the symbol's expansion
    # glued to the word, and the second scan also spaces the symbol
    # letters. Here only compatibility symbols that do not stand for
    # exactly one letter are spaced, so ⓓ is still read as "d".
    partly = "".join(
        " " if _is_compat_symbol(c) and not _stands_for_one_letter(c) else c
        for c in text
    )
    if partly == text or partly == spaced:
        return False
    normal = unicodedata.normalize("NFKD", partly.translate(_SEPARATOR_SPACE).translate(_LOOKALIKES))
    return _scan_has_action(normal.translate(_LOOKALIKES).casefold(),
                            space_compat_symbols=True)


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
