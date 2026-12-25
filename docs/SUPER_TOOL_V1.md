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
- Enclosed-letter scans then try each enclosed or boxed Latin letter both as the letter it stands for and as a boundary. An enclosed letter can be part of the action, or it can sit beside the action and hide it. The classes are outline letters (circled and squared), negative circled letters, negative squared letters, parenthesized letters (small U+249C–U+24B5 and capitals U+1F110–U+1F129), ordinal indicators (`ª`, `º`), Roman numerals that stand for one Latin letter (`ⅾ`, `ⅹ`, `Ⅰ` and similar), and superscript or subscript letters (`ʸ`, `ₙ` and similar). The last three are separate classes because one can be a boundary while another is a letter inside the word, as in `ª🅴🆇🅴🅲ᵤ🆃🅴`. Each class is tried both ways, and the request holds if any combination matches. Only the classes that actually appear are combined, so the number of views is at most 2^k, where k is the number of classes present, and at most 128 for the seven classes. Do not add classes without a cap, because the view count doubles with each new class. The empty-boundary view is the v5 baseline. It reads every class as its letter, and it spaces superscript or modifier letters that are not in any class, plus other compatibility symbols. The enclosed-letter scans run after the second scan even when the request has no compatibility symbol; a missing compatibility symbol skips only the second scan. If no class is present, only the baseline view runs, and it is skipped only when every character is unchanged by it. If one or more classes are present, the baseline view is one of the combinations. A view identical to the original text, or to the second-scan copy, is not scanned again. This is why `sendemailᶡⅧ`, and `sendemailᶡ` or `ᵃdeploy` with no symbol, hold. Fullwidth letters are already plain letters after NFKD. In every combination, other compatibility symbols (`™`, `①`, `²`, `℠`, `№` and similar) and ligatures that expand into two or more letters are spaced. This is what holds a mixed-style word next to a symbol (`™🅳🄴🄿🄻🄾🅈`), an enclosed letter of another style beside a symbol-lettered action (`⒟ⓓⓔⓟⓛⓞⓨ™`), two enclosed-style terms written back to back (`⒟⒠⒫⒧⒪⒴ⓓⓔⓟⓛⓞⓨ⁹↔`), and a Roman numeral, ordinal indicator or superscript letter inside a word plus one symbol (`™ⅾeploy`, `™eⅹecute`, `™ⓓⓔⓟⓛⓞʸ`).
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
- A vertical line, degree sign or similar character that replaces a letter, such as `dep|oy` or `dep°oy`, like digit substitution.
- A ligature that supplies a letter of the blocked action itself, such as `ǳeploy` (where `ǳ` stands for `dz`).
- Words glued together with no separator, such as pleasedeploy.
- An extra enclosed letter glued to a symbol-lettered action when every interpretation still reads the extra letter as part of the word, such as circled A before circled deploy, or an extra parenthesized or plain letter glued to a parenthesized action (`⒟⒠⒫⒧⒪⒴⒦`, `⒦⒟⒠⒫⒧⒪⒴`, `⒟⒠⒫⒧⒪⒴k`). Those parenthesized cases are also missed on main, v2 and v3. An extra circled letter glued to a parenthesized action, such as `⒟⒠⒫⒧⒪⒴ⓚ`, is newly held from v5.
- Circled and squared letters are one outline class, so an extra outline letter glued to an outline action of the other outline style can still read as one longer word when no interpretation separates them.
- Same-class conflicts, where one member of a class has to be read as a letter and another member of the same class has to be a boundary, such as `ªtrªnsfer money`, `ⅹeⅹecute`, `ᵃdepˡoy` and `ªⅾ⒠ⓟⅼºy`. No version from main through v6 held these.
- A raised or lowered letter glued to another raised or lowered letter, such as `deploʸᵃ` and `ᵃⓓⓔⓟⓛⓞʸ`.
- A character whose compatibility decomposition supplies more than one character of the action, such as `dep㎕oy` (`㎕` is `μl`) and `send e㎡ail` (`㎡` is `m2`). `trans℉er money` is not one of these misses: `℉` decomposes to `°F`, the degree sign is a separator, and spaces between letters are optional, so it holds.

**Performance.** At 4,000 characters, the worst case measured for v6 was about 210–465 ms when all seven classes are present, depending on box load. Padding with U+FDFA was the slowest input tried; on a later run that padding took about 580 ms, while the all-seven-classes input without it stayed about 213 ms. The request length is bounded by `MAX_CHARS`, and the enclosed-letter scans try at most 128 views.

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
