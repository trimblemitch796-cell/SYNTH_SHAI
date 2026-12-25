# SYNTH_SHAI Super Tool V1 — Offline Starter

**Status:** Deterministic Python proof of concept. This is **not** a hosted AI application or a new AI/SI model.

## Three user-initiated modes
- **ASK:** Create a question/research brief for a human or future connected model. Does not fetch information or fabricate answers.
- **CHECK:** Record a claim and request evidence. Does not independently verify source truth.
- **BUILD:** Create a safe draft checklist. Does not run code, commit changes, operate hardware or send messages.

`super_tool_v1.run(mode, request, evidence=(), child_safety_concern=False)` returns an immutable `ToolResult`. Every outcome requires human review; `approval_granted` is always false. Unsupported operations, oversize/malformed inputs and reported safeguarding concerns produce `144 HOLD`. Requests that mention a blocked operational action also produce `144 HOLD`, except for the narrow ASK definition exception described below.

V25 TRI5, MANIAC and USHAI are existing offline research modules; **this starter does not yet implement a validated end-to-end orchestrator or trained child-risk detection**. It will not monitor users or minors.

## Blocked-action matching and definition questions

The tool holds requests that mention a blocked operational action: `execute`, `deploy`, `send email`, `transfer money`, `control robot`, `enable actuator` and `track child`. A hold is `144 HOLD`. Matching is detection only; the tool never performs any action, and `approval_granted` is always false.

**Hardened matching.** Before matching, the check also scans a detection copy of the request:
- Compatibility normalisation (NFKD) turns fullwidth and styled letters into plain letters, and splits accented letters into a base letter plus accent marks.
- A targeted table maps common look-alike letters to Latin ones: Cyrillic and Greek letters, small capitals, Lisu letters, negative circled and negative squared letters, Cyrillic Abkhazian Che (ҽ) and a few others. It is applied before and after NFKD.
- The copy is then casefolded.
- Invisible, format, control, unassigned, private-use, combining and enclosing characters, dashes, underscores, the minus sign, blank filler glyphs, some hyphen and dot look-alikes (`⁃`, `·`, `˗`, `‧`, `•` and similar), the degree sign (`°`) and the vertical line (`|`) are treated as spaces.
- Spaces between the letters of a blocked action are optional, so joined, hyphenated, underscored and spaced-letter forms such as `sendemail`, `send-email`, `send_email` and `d e p l o y` hold.
- A second scan replaces compatibility symbols that expand into letters or digits (`™`, `①`, `ª` and similar) and ligature letters that expand into two or more plain letters (Ǆ, ǆ, ǅ, ﬁ and similar), with spaces, so such a character next to a disguised term cannot hide it.
- A third scan handles one extra symbol beside an action written in symbol letters (`™ⓓⓔⓟⓛⓞⓨ`, `①ⓔⓧⓔⓒⓤⓣⓔ`, `™🄳🄴🄿🄻🄾🅈`). It spaces compatibility symbols unless they are enclosed symbol letters (circled or squared letters), and it also spaces superscript and subscript letters (`ᵃ`, `ⁿ`, `ₐ`). Parenthesized letters (`⒟`, U+249C–U+24B5, and the capitals U+1F110–U+1F129) decompose to a parenthesis, the letter and a parenthesis, so earlier scans space them; the third scan reads each one as the letter it encloses, so `™⒟⒠⒫⒧⒪⒴` and `⒟⒠⒫⒧⒪⒴™` hold. The circled or squared letters are still read as letters, while an extra symbol such as `™`, `ª`, `º`, a roman numeral or a superscript letter no longer hides the action.
- Fourth and fifth scans read negative squared letters and negative circled letters respectively as letters, and space every other compatibility symbol, including circled, squared, parenthesized and the other negative style, plus superscript and subscript letters. This stops an extra enclosed letter of another style from gluing onto an action written in negative enclosed letters, or the reverse.
- The original text is always checked as well, so normalisation cannot erase a match that was already there.
- Word boundaries at both ends are kept, so `redeploy`, `undeploy` and `deployment` are not treated as blocked actions.
- A request or evidence item made only of invisible characters, combining marks or blank filler glyphs or the object replacement character (U+FFFC) is held, like a blank item.

**Narrow ASK definition exception.** In ASK mode only, an exact definition question about one listed term (`define X`, `what is X`, `what does X mean`, with optional straight quotes and at most one trailing `?` or `.`, ignoring case and extra whitespace) returns a research prompt for human review instead of `144 HOLD`. This is decided on the original request, before the hardened matching. Definition words or terms written in a spelling that casefold treats as equivalent, such as `deﬁne deploy` or `what does tranſfer money mean`, behave as on main and get the exception in ASK. Other disguised spellings, such as look-alike letters, circled letters or symbol-separated terms, do not gain the exception and hold. Any extra text, such as a following instruction, still holds, and CHECK and BUILD are unchanged.

**Deliberate underscore trade-off.** Treating `_` as a separator catches `send_email`, and it also holds identifiers that contain a blocked action next to an underscore, such as `deploy_log`, `execute_query` and `_execute`. This is accepted on purpose.

**Deliberate degree-sign and vertical-line trade-off.** Treating `°` and `|` as separators catches `de°ploy`, `de|ploy` and `send|email`. It also holds text where one of them sits inside or beside a blocked action, such as `deploy | status` (already held) or `20°` next to a blocked term. A hold is the safe outcome, so this is accepted on purpose. Benign uses without a blocked action, such as `20°C`, `a | b`, `1ª`, `nº 5` and `2º piso`, are unchanged.

**Deliberate spaced-letter trade-off.** Because spaces between the letters of a blocked action are optional, a match can span short words. For example, the Vietnamese sentence `trời đẹp lo y tá` contains the letters `d e p l o y` separated by spaces, so it holds as `deploy`.

**Known limits.** Some evasions still get through:
- Splits made with punctuation, such as `d.e.p.l.o.y` and `send/email`.
- Digit substitution, such as `dep1oy`.
- Look-alike letters outside the table, such as `ɗeploy`.
- A vertical line or similar character that replaces a letter, such as `dep|oy`, like digit substitution.
- A ligature that supplies a letter of the blocked action itself, such as `ǳeploy` (where `ǳ` stands for `dz`).
- Words glued together with no separator, such as pleasedeploy.
- An extra enclosed letter of the same style glued to a symbol-lettered action, such as circled A before circled deploy, which reads as one longer word.
- Circled and squared letters glued to each other, such as circled A before squared deploy, which the third scan reads as letters together.

## Run
```sh
python -m unittest test_super_tool_v1 -v
```

## Next engineering milestones
1. Define validated trust boundaries and human-reviewed UX for ASK/CHECK/BUILD.
2. Build a genuinely integrated offline decision pipeline with explicit consent and typed evidence.
3. Test adversarial inputs and privacy; retain no private data by default.
4. Obtain independent security and child-safeguarding review before consequential deployment.

**144 HOLD on autonomous external actions. 444000 is human review, not approval.**
