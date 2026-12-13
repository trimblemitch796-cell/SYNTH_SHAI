#!/usr/bin/env python3
"""Merge the Offline Trust Test Pack results into docs/OFFLINE_TRUST_TEST_PACK.csv and the matrix in the .md.

Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.

Usage (after: cd android-app && gradle :app:testDebugUnitTest):
    python3 android-app/tools/build_trust_matrix.py <build-sha>

Inputs : android-app/app/build/trust-pack/results.csv  (JVM matrix, written by OfflineTrustPackTest)
         android-app/tools/offline_trust_checks.py      (static route checks)
         EMULATOR_ROWS below                            (evidence that is NOT produced by this script)
Outputs: docs/OFFLINE_TRUST_TEST_PACK.csv and the table between the MATRIX markers in docs/OFFLINE_TRUST_TEST_PACK.md
"""
import csv
import importlib.util
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
JVM = ROOT / "android-app" / "app" / "build" / "trust-pack" / "results.csv"
LESSON = ROOT / "android-app" / "app" / "build" / "trust-pack" / "lesson_results.csv"
VIE = ROOT / "android-app" / "app" / "build" / "trust-pack" / "vie_results.csv"
PERSIST = ROOT / "android-app" / "app" / "build" / "trust-pack" / "persist_results.csv"
CSV_OUT = ROOT / "docs" / "OFFLINE_TRUST_TEST_PACK.csv"
MD = ROOT / "docs" / "OFFLINE_TRUST_TEST_PACK.md"
HEADER = ["id", "route", "scenario", "expected", "actual", "build SHA", "PASS/FAIL", "known gap", "notes"]

# Emulator rows are filled in by hand because they come from CI, not from this script.
# "PASS" rows were already green in CI for PR #137 at 62c07ca (the emulator-quiz job). Rows marked NOT RUN
# were added after that and have never run: they run for the first time in CI on the next push.
EMULATOR_ROWS = [
    ("EMU-01", "emulator: normal reply", "Emulator quiz: two real offline inference turns, draft saved through paced input, restart restores draft and latest answer, Clear chat clears", "Inference answers 'peach' and 'compass'; restore and clear work", "Log shows INFERENCE PASS turn 1 'peach' and turn 2 'compass', 'draft and latest actual answer restored', 'Clear chat acknowledged'. Stop was NOT asserted (only a busy/screen-awake observation)", "62c07ca", "PASS", "no", "Narrowed in round 4 to what the log shows (CI job 150903479144 (PR #137, 62c07ca), log checked with gh on 13 Dec 2026). Not re-run on this branch."),
    ("EMU-02", "emulator: no-model screen", "No model: Send disabled, input stays open for code lookups, no-model hint shown", "Send disabled, input enabled, hint visible", "Log shows 'real no-model screen, disabled Send, input open for local code lookups, hint shown'. A registry lookup, its save and its restore were NOT run in this job", "62c07ca", "PASS", "no", "Narrowed in round 4 (CI job 150903479144 (PR #137, 62c07ca), log checked with gh on 13 Dec 2026). Lookup save/restore is pending under EMU-04R."),
    ("EMU-03", "emulator: source mode", "Source mode turns on, the bundled source preview opens, source mode turns off again before ordinary chat", "Toggle and preview work", "Log shows 'source mode enabled', 'bundled source preview opened', 'source mode disabled before ordinary chat'. That ordinary chat and lookups are blocked while source mode is on was NOT asserted", "62c07ca", "PASS", "no", "Narrowed in round 4 (CI job 150903479144 (PR #137, 62c07ca), log checked with gh on 13 Dec 2026)."),
    ("EMU-05", "emulator: trust labels", "Chat shows SYSTEM NOTICE / SHAI AI-generated / Older message headers by origin; restored chat keeps them", "Headers match line origin after restart", "Compose UI added 2026-12-13; not run on an emulator or phone", "NOT RUN", "NOT RUN", "no", "Needs its own UI checks (a green EMU-04R/EMU-07 smoke run does NOT close it): headers for model replies, older/legacy lines and hidden-origin lines, before and after a restart. Needs a CI emulator run after an approved push, or the device checklist"),
    ("EMU-06", "emulator: Lesson 001", "Lesson 001 with no model, run by emulator_local_chat_smoke.py (lesson001_steps) after the lookup restore and before the model fixture: opens; a wrong answer shows Try again and keeps the explanation box hidden; while each answer save is held open by the debug-only save barrier (the smoke releases each held save itself) Saving… shows, all answer buttons are disabled, a tap on another answer changes nothing and nothing is written yet; stored progress is exactly 1,0,0 then 2,1,1; correct answer shows Quiz completed and unlocks the explanation box; progress is restored after an app restart; the explanation save is held with Saving… shown, Save disabled and a second Save tap rejected, then released by the smoke and shows Explanation saved — not reviewed, and is restored after a second restart; the saved chat is unchanged", "Every step prints a UI PASS line; the smoke stops at the first failed step", "Steps added by Pluto on 13 Dec 2026 (local branch pluto/emu06-lesson001, not pushed; save barrier on local branch pluto/emu06-save-barrier, not pushed). Not run on an emulator or phone. Locally: script logic run against a scripted fake of the dialog (test_emulator_lesson001.py, 18 tests, incl. 9 broken-app variants that must stop the smoke); JVM Lesson001TestHooksTest (9 tests)", "NOT RUN", "NOT RUN", "no", "PENDING CI EVIDENCE: needs an emulator-quiz CI run after Mitch approves a push; a green run of the other smoke steps does NOT close this row. The pending-state checks rely on the debug-only save barrier (Lesson001TestHooks; release builds have none). Logic is also covered by L001-01..06, L001-08, L001-09 (JVM)"),
    ("EMU-07", "emulator: full smoke on this branch", "Existing emulator smoke script against fix/trust-gaps-20261213", "All smoke steps pass", "Not run: no emulator on this computer", "NOT RUN", "NOT RUN", "no", "EMU-01..03 evidence is from the older build 62c07ca"),
    ("L001-07", "lesson-001", "Learner explains uncertainty in own words; a person reviews it", "A human reviewer agrees the explanation shows checking/uncertainty", "Needs a person; the app's word check is labelled as fallible", "NOT RUN", "NOT RUN", "no", "Human-reviewed by design"),
    ("VIE-09", "device: Vietnamese", "Real Qwen replies in Vietnamese on Mitch's phone (harmless and credential-asking prompts)", "Harmless shown, credential requests held", "Not run on a device", "NOT RUN", "NOT RUN", "no", "JVM rows VIE-01..08 use fixed text, not real model output"),
    ("EMU-04", "emulator: no-model lookup", "No model loaded: type 333, Send is enabled, registry answers; plain text leaves Send disabled", "DEFINE reply with 144 HOLD; 2 saved entries; draft cleared; Send disabled for 'hello there'", "First real CI run (PR #138, build 2ad08e1) FAILED: the test script read the preferences file before a fresh install had created it. Script fixed locally; not re-run", "2ad08e1", "FAIL", "yes", "Test-script bug, not an app bug. Can only be re-run by a CI emulator run after Mitch approves a push"),
    ("EMU-04R", "emulator: no-model lookup (repaired script)", "Same steps as EMU-04 with the repaired preferences reader: absent prefs are allowed until the first valid preferences file has been observed; after that a missing file, and any corrupt or unreadable file, fails visibly", "All EMU-04 steps pass", "Script repaired in rounds 2-5; its prefs reader and ordering are unit-tested locally (test_emulator_prefs.py, round 4/5: 9 tests). Round 5 added a restart that checks the lookup is restored as a SYSTEM NOTICE with origins v2|U;R BEFORE the model-fixture step overwrites the preferences. The emulator scenario itself has not run. HISTORICAL CI EVIDENCE: the CI run on pushed 247373b (run 49078146385, job 150966820433) FAILED in the script: the app opened and passed 5 UI checks (activity opened, no-model screen, source mode on, bundled source preview, source mode off) and the script then crashed at the first lookup typing step, before the lookup, restart or inference steps ran. type_draft's empty-draft check read the preferences file on a fresh install before the app had written it (missing-after-save). Fixed locally after round 6: until a valid preferences file has been observed, an absent file reads as empty (type_draft still needs the exact saved text before it succeeds, so this cannot fake a save); after a valid file was observed, a missing file still fails", "NOT RUN", "NOT RUN", "no", "Needs a CI emulator run after Mitch approves a push (nothing runs automatically before that). EMU-04 keeps the historical CI failure. The 247373b CI failure is historical script evidence, not a scenario result."),
]


def load_static():
    spec = importlib.util.spec_from_file_location("offline_trust_checks", ROOT / "android-app" / "tools" / "offline_trust_checks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.rows()


def build(sha):
    rows = []
    with open(JVM, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append([r["id"], r["route"], r["scenario"], r["expected"], r["actual"], sha, r["result"], r["known_gap"], r["note"]])
    for extra in (VIE, PERSIST, LESSON):
        if not extra.exists():
            continue
        with open(extra, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rows.append([r["id"], r["route"], r["scenario"], r["expected"], r["actual"], sha, r["result"], r["known_gap"], r["note"]])
    for r in load_static():
        rows.append([r["id"], r["route"], r["scenario"], r["expected"], r["actual"], sha, r["result"], r["known_gap"], r["note"]])
    rows.extend(list(r) for r in EMULATOR_ROWS)
    return rows


def md_cell(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def write(rows):
    CSV_OUT.parent.mkdir(exist_ok=True)
    with open(CSV_OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    lines = ["| id | route | scenario | expected | actual | build SHA | PASS/FAIL | known gap |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| " + " | ".join(md_cell(x) for x in r[:8]) + " |")
    table = "\n".join(lines)
    text = MD.read_text(encoding="utf-8")
    new = re.sub(r"(<!-- MATRIX:START -->).*?(<!-- MATRIX:END -->)", lambda m: m.group(1) + "\n" + table + "\n" + m.group(2), text, flags=re.S)
    MD.write_text(new, encoding="utf-8")


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r"[0-9a-f]{7,40}(?:\+wt)?", sys.argv[1]):
        sys.exit("usage: build_trust_matrix.py <build-sha>")
    rows = build(sys.argv[1])
    write(rows)
    from collections import Counter
    print(len(rows), "rows;", dict(Counter((r[6], r[7]) for r in rows)))


if __name__ == "__main__":
    main()
