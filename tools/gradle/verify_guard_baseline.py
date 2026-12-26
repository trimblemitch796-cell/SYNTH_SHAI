#!/usr/bin/env python3
"""Protected-baseline integrity check for the output guard (G2, SHAI finding on PR #190).

Run from the BASE checkout in CI, the same trusted-base pattern as verify_guard_dex.py:

    python3 trusted/tools/gradle/verify_guard_baseline.py --pr pr --trusted trusted

The manifest is read from the trusted checkout (the directory of this script, or --trusted), never from the PR.
The PR is read only with git, as data, at its HEAD commit. A listed file must be a plain blob (not a symlink or
submodule) whose SHA-256 equals the trusted manifest. The PR's own copy of the manifest is ignored, so editing or
deleting that copy cannot make a changed guard pass.

Exit 0 and print GUARD-BASELINE VERIFY OK, or exit 1 and print the problems. Exit 2 on a usage error.
"""
import argparse
import hashlib
import pathlib
import re
import subprocess
import sys

MANIFEST_REL = "tools/gradle/guard-baseline.sha256"
LINE = re.compile(r"^([0-9a-f]{64})  ([A-Za-z0-9_./+-]+)$")

# The files the guard's behaviour depends on. The trusted manifest must list exactly these paths, so a manifest
# that drops a path cannot silently stop checking it. This list lives in the trusted verifier.
REQUIRED = (
    "android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt",
    "android-app/app/src/main/java/org/tuuwanasavi/synthshai/VietnameseRules.kt",
    "android-app/app/src/main/java/org/tuuwanasavi/synthshai/SynthCodeRegistry.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt",
    "tools/gradle/guard-support/ChatHistoryCodec.kt",
    "android-app/app/src/main/java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt",
    "android-app/app/src/main/java/org/tuuwanasavi/synthshai/ReplySpeech.kt",
    "android-app/app/src/main/java/org/tuuwanasavi/synthshai/ChatTrust.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/LocalEngine.kt",
    "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/VerifiedModelStore.kt",
    "android-voice-research/app/src/main/cpp/chat.cpp",
    "android-voice-research/app/src/main/cpp/CMakeLists.txt",
    "android-voice-research/app/src/main/cpp/LoadDiagnostics.h",
    "android-voice-research/app/src/main/cpp/ModelFilePreflight.h",
    "tools/gradle/shared-guard-assert.init.gradle",
)


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True)


def trusted_manifest(trusted):
    """Manifest bytes from the trusted checkout on disk, refusing a symlink or a non-file."""
    root = pathlib.Path(trusted)
    path = root / MANIFEST_REL
    try:
        if path.is_symlink() or not path.is_file():
            return None, "trusted checkout has no plain %s" % MANIFEST_REL
        # Refuse a symlinked parent inside the trusted checkout.
        cur = path.parent
        root_res = root.resolve()
        while True:
            if cur.is_symlink():
                return None, "trusted %s is reached through a symlink" % MANIFEST_REL
            if cur.resolve() == root_res or cur == cur.parent:
                break
            cur = cur.parent
        return path.read_bytes(), None
    except OSError as exc:
        return None, "cannot read trusted %s: %s" % (MANIFEST_REL, exc)


def parse_manifest(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, "trusted manifest is not UTF-8"
    found = {}
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        m = LINE.match(raw)
        if not m:
            return None, "trusted manifest line %d is not '<sha256>  <path>'" % n
        digest, path = m.group(1), m.group(2)
        if path.startswith("/") or ".." in path.split("/"):
            return None, "trusted manifest line %d has an unsafe path" % n
        if path in found:
            return None, "trusted manifest lists %s twice" % path
        found[path] = digest
    missing = [p for p in REQUIRED if p not in found]
    extra = [p for p in found if p not in REQUIRED]
    if missing or extra:
        bits = []
        if missing:
            bits.append("missing " + ", ".join(missing))
        if extra:
            bits.append("unexpected " + ", ".join(extra))
        return None, "trusted manifest does not list exactly the guard files: " + "; ".join(bits)
    return found, None


def pr_blob(pr, rel):
    listed = _git(pr, "ls-tree", "-z", "HEAD", "--", rel)
    if listed.returncode:
        return None, "cannot read the PR checkout %s" % pr
    entries = [e for e in listed.stdout.split(b"\0") if e]
    if not entries:
        return None, "%s is missing from the PR commit" % rel
    if len(entries) != 1:
        return None, "%s is not a single path in the PR commit" % rel
    meta, path = entries[0].split(b"\t", 1)
    mode, kind, obj = meta.split()
    if kind != b"blob" or mode not in (b"100644", b"100755"):
        return None, "%s in the PR commit is not a plain file" % rel
    blob = _git(pr, "cat-file", "blob", obj.decode())
    if blob.returncode:
        return None, "cannot read %s from the PR commit" % rel
    return blob.stdout, None



# Hope v17 residual: gitignored untracked files, especially android-voice-research/local.properties,
# are invisible to git status --porcelain. local.properties can set ndk.dir or cmake.dir.

def _ignored_voice_problems(pr):
    status = _git(pr, "status", "--porcelain", "--ignored", "--", "android-voice-research")
    if status.returncode:
        return ["cannot read ignored files under android-voice-research"]
    problems = []
    for raw in status.stdout.decode("utf-8", "replace").splitlines():
        if not raw.startswith("!! "):
            continue
        rel = raw[3:].strip()
        inner = rel[len("android-voice-research/"):] if rel.startswith("android-voice-research/") else rel
        parts = [p for p in inner.split("/") if p]
        if any(part in (".gradle", "build", ".cxx", ".kotlin") for part in parts):
            continue
        problems.append("ignored file under android-voice-research is not a build output: %s" % rel)
    return problems


def problems(pr, trusted):
    status = _git(pr, "status", "--porcelain")
    if status.returncode:
        return ["cannot read the PR working tree status"]
    if status.stdout.strip():
        return ["PR working tree has uncommitted changes; baseline reads HEAD only"]
    ignored = _ignored_voice_problems(pr)
    if ignored:
        return ignored
    data, err = trusted_manifest(trusted)
    if err:
        return [err]
    manifest, err = parse_manifest(data)
    if err:
        return [err]
    out = []
    for rel in REQUIRED:
        blob, err = pr_blob(pr, rel)
        if err:
            out.append(err)
            continue
        got = hashlib.sha256(blob).hexdigest()
        if got != manifest[rel]:
            out.append("%s does not match the protected baseline (trusted %s, PR %s)" % (rel, manifest[rel], got))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compare the PR's guard files with the trusted baseline manifest.")
    ap.add_argument("--pr", required=True, type=pathlib.Path)
    ap.add_argument("--trusted", type=pathlib.Path, default=None,
                    help="trusted base checkout (default: the repository that contains this script)")
    a = ap.parse_args(argv)
    trusted = a.trusted
    if trusted is None:
        trusted = pathlib.Path(__file__).resolve().parents[2]
    found = problems(a.pr, trusted)
    if found:
        for p in found:
            print("GUARD-BASELINE VERIFY FAIL: " + p)
        return 1
    print("GUARD-BASELINE VERIFY OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
