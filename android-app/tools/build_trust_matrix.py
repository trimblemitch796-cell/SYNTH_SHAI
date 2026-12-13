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
CSV_OUT = ROOT / "docs" / "OFFLINE_TRUST_TEST_PACK.csv"
MD = ROOT / "docs" / "OFFLINE_TRUST_TEST_PACK.md"
HEADER = ["id", "route", "scenario", "expected", "actual", "build SHA", "PASS/FAIL", "known gap", "notes"]

# Emulator rows are filled in by hand because they come from CI, not from this script.
# "PASS" rows were already green in CI for PR #137 at 62c07ca (the emulator-quiz job). Rows marked NOT RUN
# were added after that and have never run: they run for the first time in CI on the next push.
EMULATOR_ROWS = [
    ("EMU-01", "emulator: normal reply", "Emulator quiz: typed question, model reply shown, Send/Stop work", "Reply appears with the guard wiring", "Passed in CI at 62c07ca (PR #137 emulator-quiz job)", "62c07ca", "PASS", "no", "CI evidence, not re-run on this branch"),
    ("EMU-02", "emulator: registry", "Emulator quiz: registry lookups answer without the model and are saved/restored", "Fixed registry text, 144 HOLD ending", "Passed in CI at 62c07ca", "62c07ca", "PASS", "no", "CI evidence"),
    ("EMU-03", "emulator: source mode", "Source mode disables ordinary chat and registry", "Chat disabled", "Passed in CI at 62c07ca", "62c07ca", "PASS", "no", "CI evidence"),
    ("EMU-04", "emulator: no-model lookup", "No model loaded: type 333, Send is enabled, registry answers; plain text leaves Send disabled", "DEFINE reply with 144 HOLD; 2 saved entries; draft cleared; Send disabled for 'hello there'", "Step added to emulator_local_chat_smoke.py; never run locally", "NOT RUN", "NOT RUN", "no", "Runs for the first time in CI on the next push to an android-app branch"),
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
    if len(sys.argv) != 2 or not re.fullmatch(r"[0-9a-f]{7,40}", sys.argv[1]):
        sys.exit("usage: build_trust_matrix.py <build-sha>")
    rows = build(sys.argv[1])
    write(rows)
    from collections import Counter
    print(len(rows), "rows;", dict(Counter((r[6], r[7]) for r in rows)))


if __name__ == "__main__":
    main()
