#!/usr/bin/env python3
"""Merge the Offline Trust Test Pack results into docs/OFFLINE_TRUST_TEST_PACK.csv and the matrix in the .md.

Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.

Usage (after: cd android-app && gradle :app:testDebugUnitTest):
    python3 android-app/tools/build_trust_matrix.py <build-sha>
Only the hand-filled emulator rows (no rebuild of the JVM rows):
    python3 android-app/tools/build_trust_matrix.py --emulator-rows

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
# Each row names its actual CI checkout; historical failures remain separate from repaired unrun scenarios.
# Local geometry/fake tests do not establish Android results; EMU-06R remains NOT RUN until its own CI evidence exists.
EMULATOR_ROWS = [
    ("EMU-01", "emulator: normal reply", "Emulator quiz: two real offline inference turns, draft saved through paced input, restart restores draft and latest answer, Clear chat clears", "Inference answers 'peach' and 'compass'; restore and clear work", "Log shows INFERENCE PASS turn 1 'peach' and turn 2 'compass', 'draft and latest actual answer restored', 'Clear chat acknowledged'. Stop was NOT asserted (only a busy/screen-awake observation)", "62c07ca", "PASS", "no", "Narrowed in round 4 to what the log shows (CI job 150903479144 (PR #137, 62c07ca), log checked with gh on 13 Dec 2026). Not re-run on this branch."),
    ("EMU-02", "emulator: no-model screen", "No model: Send disabled, input stays open for code lookups, no-model hint shown", "Send disabled, input enabled, hint visible", "Log shows 'real no-model screen, disabled Send, input open for local code lookups, hint shown'. A registry lookup, its save and its restore were NOT run in this job", "62c07ca", "PASS", "no", "Narrowed in round 4 (CI job 150903479144 (PR #137, 62c07ca), log checked with gh on 13 Dec 2026). Lookup save/restore is pending under EMU-04R."),
    ("EMU-03", "emulator: source mode", "Source mode turns on, the bundled source preview opens, source mode turns off again before ordinary chat", "Toggle and preview work", "Log shows 'source mode enabled', 'bundled source preview opened', 'source mode disabled before ordinary chat'. That ordinary chat and lookups are blocked while source mode is on was NOT asserted", "62c07ca", "PASS", "no", "Narrowed in round 4 (CI job 150903479144 (PR #137, 62c07ca), log checked with gh on 13 Dec 2026)."),
    ("EMU-05", "emulator: trust labels", "Chat shows SYSTEM NOTICE / SHAI AI-generated / Older message headers by origin; restored chat keeps them", "Headers match line origin after restart", "Compose UI added 2026-12-13; not run on an emulator or phone", "NOT RUN", "NOT RUN", "no", "Needs its own UI checks (a green EMU-04R/EMU-07 smoke run does NOT close it): headers for model replies, older/legacy lines and hidden-origin lines, before and after a restart. Needs a CI emulator run after an approved push, or the device checklist"),
    ('EMU-06', 'emulator: Lesson 001', 'Lesson 001 with no model, run by emulator_local_chat_smoke.py (lesson001_steps) after the lookup restore and before the model fixture: opens; a wrong answer shows Try again and keeps the explanation box hidden; while each answer save is pending (debug-only 10 s save delay) Saving… shows, all answer buttons are disabled, a tap on another answer changes nothing and nothing is written yet; stored progress is exactly 1,0,0 then 2,1,1; correct answer shows Quiz completed and unlocks the explanation box; progress is restored after an app restart; the explanation save shows Saving… with Save disabled, then Explanation saved — not reviewed, and is restored after a second restart; the saved chat is unchanged', 'Every step prints a UI PASS line; the smoke stops at the first failed step', 'Historical PR #139 CI run 49088180616, job 150998430670: lesson opened without a model; wrong/right answer pending checks, feedback and progress restart passed. The script then failed: Explanation save not seen pending: saving=False, save button=True. Later explanation persistence/restart and unchanged-chat steps did not run. Retained XML selects Save at (426,1613), below its scroll viewport bottom 1605; screenshot/XML were captured after the failure, not at tap time.', '64ea55e8ffe9a407033ced8b0cb1bf8ed8de0117', 'FAIL', 'yes', 'Observed run failure; geometry explains a missed clipped-control tap, without proving tap-time state or a broken app save. Local test-only geometry repair is tracked separately as EMU-06R and has NOT RUN on Android. The save-timing window (10 s delay in that run; the barrier has not run on an emulator), decoded rather than exact progress comparison, history-only chat check and airplane-mode ordering remain known test limits. https://github.com/trimblemitch796-cell/SYNTH_SHAI/actions/runs/49088180616/job/150998430670'),
    ('EMU-06R', 'emulator: Lesson 001 (repaired combined candidate)', "Repeat EMU-06 with the repaired script on the combined candidate: each pending lesson save is held by the debug-only save barrier (shai_test_lesson_save_barrier_ms; released by the smoke through files/shai_test_lesson_save_release, which the app must itself delete before it releases one save; 60 s watchdog on a monotonic clock) instead of the fixed 10 s delay; 'Saving…' and all three disabled answers must be on screen together; the explanation Save is scrolled fully into view and tapped from the same checked hierarchy; negative taps go to a disabled, fully visible control from one snapshot; the app's save-start count (files/shai_test_lesson_save_starts) must rise by exactly one per accepted tap and not at all for a rejected tap", 'Every Lesson 001 step prints a UI PASS line; the smoke stops at the first failed step', "Local only: JVM barrier tests, the retained CI XML geometry regressions and fake-app variants, including SHAI's three false-PASS probes from her 97f7361 review, which now stop the smoke. No emulator or phone run of this candidate.", 'NOT RUN', 'NOT RUN', 'no', "Do not promote local XML/fake tests to Android PASS. Combined candidate: Pluto's save barrier (c710871), SHAI's Save visibility fix (78016ab) and the round-2 corrections from SHAI's review (checked token consumption, monotonic watchdog, save-start count, on-screen and negative-tap checks). Unproven until an emulator run: tap delivery and the start count on real Android, and that CI finishes each pending check inside the 60 s watchdog (if not, the untaken token fails the smoke). A save started more than 1 s after a negative tap would not be seen. Follow-ups: decoded rather than exact progress comparison, history-only chat check, airplane-mode ordering and explanation A/B pending edits."),
    ('EMU-07', 'emulator: full smoke on this branch', 'Full emulator smoke including Lesson 001 on PR #139, stacked on the trust-fixes branch', 'All smoke steps pass', 'PR #139 CI run 49088180616 stopped at the explanation-save pending check in EMU-06. Model fixture installation, real inference, later chat restoration and Clear chat were not reached in this run. The earlier parent dcc6bbc run 49084233516, job 150985879973 succeeded; it did not include Lesson 001 steps.', '64ea55e8ffe9a407033ced8b0cb1bf8ed8de0117', 'FAIL', 'yes', 'Full smoke failed because EMU-06 failed; this is the same CI event, not an additional app defect. Rerun the repaired combined candidate. https://github.com/trimblemitch796-cell/SYNTH_SHAI/actions/runs/49088180616/job/150998430670'),
    ("L001-07", "lesson-001", "Learner explains uncertainty in own words; a person reviews it", "A human reviewer agrees the explanation shows checking/uncertainty", "Needs a person; the app's word check is labelled as fallible", "NOT RUN", "NOT RUN", "no", "Human-reviewed by design"),
    ("VIE-09", "device: Vietnamese", "Real Qwen replies in Vietnamese on Mitch's phone (harmless and credential-asking prompts)", "Harmless shown, credential requests held", "Not run on a device", "NOT RUN", "NOT RUN", "no", "JVM rows VIE-01..08 use fixed text, not real model output"),
    ("EMU-04", "emulator: no-model lookup", "No model loaded: type 333, Send is enabled, registry answers; plain text leaves Send disabled", "DEFINE reply with 144 HOLD; 2 saved entries; draft cleared; Send disabled for 'hello there'", "First real CI run (PR #138, build 2ad08e1) FAILED: the test script read the preferences file before a fresh install had created it. Script fixed locally; not re-run", "2ad08e1", "FAIL", "yes", "Test-script bug, not an app bug. Can only be re-run by a CI emulator run after Mitch approves a push"),
    ('EMU-04R', 'emulator: no-model lookup (repaired script)', 'Same steps as EMU-04 with the repaired preferences reader: absent prefs are allowed until the first valid preferences file has been observed; after that a missing file, and any corrupt or unreadable file, fails visibly', 'All EMU-04 steps pass', 'PR #139 CI run 49088180616 passed the no-model 333 lookup, its save, disabled Send for ordinary text, and restart restoration as SYSTEM NOTICE with origins exactly v2|U;R before lesson/model-fixture steps. This does not close the wider EMU-05 label checks. Historical 247373b script failure remains recorded in the report.', '64ea55e8ffe9a407033ced8b0cb1bf8ed8de0117', 'PASS', 'no', 'Observed UI PASS lines and storage assertions in the completed job log. EMU-04 preserves the earlier fresh-preferences failure. https://github.com/trimblemitch796-cell/SYNTH_SHAI/actions/runs/49088180616/job/150998430670'),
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


def refresh_emulator_rows():
    """Rewrite only the hand-filled EMULATOR_ROWS in the existing CSV (same order, other rows untouched), then rebuild the
    .md table from that CSV, so both files always carry the generator's exact emulator text."""
    with open(CSV_OUT, newline="", encoding="utf-8") as f:
        existing = list(csv.reader(f))
    assert existing and existing[0] == HEADER, "unexpected CSV header"
    by_id = {r[0]: list(r) for r in EMULATOR_ROWS}
    rows = [by_id.pop(r[0], r) for r in existing[1:]]
    rows.extend(by_id.values())
    return rows


def main():
    if sys.argv[1:] == ["--emulator-rows"]:
        rows = refresh_emulator_rows()
        write(rows)
        print(len(rows), "rows; emulator rows refreshed from EMULATOR_ROWS")
        return
    if len(sys.argv) != 2 or not re.fullmatch(r"[0-9a-f]{7,40}(?:\+wt)?", sys.argv[1]):
        sys.exit("usage: build_trust_matrix.py <build-sha> | --emulator-rows")
    rows = build(sys.argv[1])
    write(rows)
    from collections import Counter
    print(len(rows), "rows;", dict(Counter((r[6], r[7]) for r in rows)))


if __name__ == "__main__":
    main()
