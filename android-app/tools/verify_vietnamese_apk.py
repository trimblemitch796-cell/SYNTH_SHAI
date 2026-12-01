#!/usr/bin/env python3
"""Verify the compiled Vietnamese APK and its exact bundled lesson bytes.

Before running, write successful `aapt dump badging` and `apksigner verify
--verbose --print-certs` output to APK_BADGING.txt and APK_SIGNATURE.txt in
the evidence directory. This script does not substitute for those tools.
"""

import argparse
import csv
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from pathlib import Path


EXPECTED_PACKAGE = "org.tuuwanasavi.synthshai.vietnamese"
ASSET_DIR = "lessons/vi_beginner_v1"
HEADERS = {
    "lessons.tsv": ["lesson_id", "title_en", "goal_en"],
    "phrases.tsv": ["phrase_id", "lesson_id", "position", "vi", "en", "pronunciation_en", "usage_en", "origin"],
    "quizzes.tsv": ["quiz_id", "lesson_id", "type", "prompt_en", "answer_phrase_id", "answer_text", "accepted_answers", "explanation_en"],
}
COUNTS = {"lessons.tsv": 10, "phrases.tsv": 100, "quizzes.tsv": 50}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("module", type=Path, help="android-app/vietnamese-lessons")
    args = parser.parse_args()
    args.evidence.mkdir(parents=True, exist_ok=True)
    badging = (args.evidence / "APK_BADGING.txt").read_text(encoding="utf-8")
    signature = (args.evidence / "APK_SIGNATURE.txt").read_text(encoding="utf-8")
    package_line = next((x for x in badging.splitlines() if x.startswith("package: ")), "")
    fields = dict(re.findall(r"(\w+)='([^']*)'", package_line))
    for key, expected in {"name": EXPECTED_PACKAGE, "versionCode": "1", "versionName": "1.0.0"}.items():
        require(fields.get(key) == expected, f"Unexpected APK {key}: {fields.get(key)!r}")
    require("sdkVersion:'26'" in badging.splitlines(), "Minimum SDK is not 26")
    require("targetSdkVersion:'35'" in badging.splitlines(), "Target SDK is not 35")
    require("application-label:'SHAI Vietnamese'" in badging.splitlines(), "Unexpected launcher label")
    require("launchable-activity:" in badging, "No launcher activity")
    platform_permissions = re.findall(r"uses-permission(?:-sdk-\d+)?: name='(android\.permission\.[^']+)'", badging)
    require(not platform_permissions, f"Unexpected platform permissions: {platform_permissions}")
    require("Verifies" in signature.splitlines(), "Missing successful apksigner verification output")
    require(re.search(r"Verified using v[234].*: true", signature) is not None, "No verified APK v2/v3/v4 signature")
    signer = re.search(r"Signer #1 certificate SHA-256 digest: (\S+)", signature)
    require(signer is not None, "Missing signer certificate SHA-256")
    rows_by_name = {}
    asset_evidence = {}
    with zipfile.ZipFile(args.apk) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)), "Duplicate archive entries")
        require("classes.dex" in names, "Missing executable DEX")
        require(not any(n.startswith("lib/") or n.endswith(".so") for n in names), "Unexpected native library")
        require(not any(n.lower().endswith((".gguf", ".onnx", ".tflite", ".safetensors")) for n in names), "Unexpected model asset")
        for name, expected_count in COUNTS.items():
            apk_name = f"assets/{ASSET_DIR}/{name}"
            packed = archive.read(apk_name)
            source = (args.module / "src/main/assets" / ASSET_DIR / name).read_bytes()
            require(packed == source, f"Bundled asset differs from authored source: {name}")
            text = packed.decode("utf-8", errors="strict")
            require(text == unicodedata.normalize("NFC", text), f"Non-NFC text: {name}")
            reader = csv.DictReader(io.StringIO(text), delimiter="\t")
            require(reader.fieldnames == HEADERS[name], f"Unexpected columns: {name}")
            rows = list(reader)
            require(len(rows) == expected_count, f"Wrong record count: {name}: {len(rows)}")
            require(all(None not in row and None not in row.values() for row in rows), f"Malformed TSV rows: {name}")
            key = HEADERS[name][0]
            require(len({row[key] for row in rows}) == len(rows), f"Duplicate IDs: {name}")
            rows_by_name[name] = rows
            asset_evidence[name] = {"records": len(rows), "sha256": hashlib.sha256(packed).hexdigest(), "matches_source": True}
    lessons = {row["lesson_id"] for row in rows_by_name["lessons.tsv"]}
    phrases = rows_by_name["phrases.tsv"]
    quizzes = rows_by_name["quizzes.tsv"]
    require(len({row["vi"] for row in phrases}) == 100, "Primary phrases are not unique")
    require(all(row["lesson_id"] in lessons for row in phrases + quizzes), "Unknown lesson reference")
    phrase_lessons = {row["phrase_id"]: row["lesson_id"] for row in phrases}
    require(all(phrase_lessons.get(row["answer_phrase_id"]) == row["lesson_id"] for row in quizzes), "Invalid answer phrase reference")
    for lesson in lessons:
        require(sum(row["lesson_id"] == lesson for row in phrases) == 10, f"Wrong phrase count for {lesson}")
        require(sum(row["lesson_id"] == lesson for row in quizzes) == 5, f"Wrong question count for {lesson}")
    digest = hashlib.sha256(args.apk.read_bytes()).hexdigest()
    result = {
        "status": "PASS", "apk": args.apk.name, "apk_sha256": digest,
        "apk_bytes": args.apk.stat().st_size, "package": EXPECTED_PACKAGE,
        "version_code": 1, "version_name": "1.0.0", "min_sdk": 26, "target_sdk": 35,
        "launcher_label": "SHAI Vietnamese", "signer_certificate_sha256": signer.group(1),
        "platform_permissions": platform_permissions, "native_libraries": [], "model_files": [],
        "assets": asset_evidence, "device_execution": "Not established by this packaging check.",
        "project_status": "144 HOLD",
    }
    (args.evidence / "APK_VERIFICATION.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (args.evidence / "SHA256SUMS.txt").write_text(f"{digest}  {args.apk.name}\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
