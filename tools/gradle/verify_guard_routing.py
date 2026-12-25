#!/usr/bin/env python3
"""Trusted G1 routing check (水銀 R1 on the #190 continuation).

Run from the BASE checkout in CI:

    python3 trusted/tools/gradle/verify_guard_routing.py --pr pr --trusted trusted

The routing logic and the hardened Kotlin lexer are loaded from the trusted checkout
(tools/gradle/guard-routing/), never from the PR. The PR's voice sources are read only
with git, at HEAD, and must be plain blobs. A PR that edits MainActivity and also edits
its own guard_routing_check.py or offline_trust_checks.py is still checked by this
trusted copy.

If the PR commit has no android-voice-research/ tree, the check fails closed.

Exit 0 and print GUARD-ROUTING VERIFY OK, or exit 1 and print the problems.
"""
import argparse
import importlib.util
import pathlib
import subprocess
import sys
import tempfile

VOICE_MAIN = "android-voice-research"
ROUTING_REL = "tools/gradle/guard-routing/guard_routing_check.py"
LEXER_REL = "tools/gradle/guard-routing/kotlin_lexer.py"


def _git(repo, *args):
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    except OSError as exc:
        return subprocess.CompletedProcess(["git", *args], 127, b"", ("git is not available: %s" % exc).encode())


def _trusted_file(trusted, rel):
    root = pathlib.Path(trusted)
    path = root / rel
    if path.is_symlink() or not path.is_file():
        return None, "trusted checkout has no plain %s" % rel
    cur = path.parent
    root_res = root.resolve()
    while True:
        if cur.is_symlink():
            return None, "trusted %s is reached through a symlink" % rel
        if cur.resolve() == root_res or cur == cur.parent:
            break
        cur = cur.parent
    return path, None


def _load_routing(trusted):
    routing_path, err = _trusted_file(trusted, ROUTING_REL)
    if err:
        return None, err
    lexer_path, err = _trusted_file(trusted, LEXER_REL)
    if err:
        return None, err
    spec = importlib.util.spec_from_file_location("trusted_guard_routing_check", routing_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # The routing module loads the lexer from beside itself. Confirm that beside-file is the trusted lexer.
    if lexer_path.resolve() != (routing_path.parent / "kotlin_lexer.py").resolve():
        return None, "trusted lexer is not beside the trusted routing check"
    return module, None


def _dirty_voice_tree(pr):
    """Refuse uncommitted voice edits. ls-tree HEAD ignores the working tree (Jupiter 6)."""
    status = _git(pr, "status", "--porcelain", "--", VOICE_MAIN, "android-voice-research/app/src/main")
    if status.returncode:
        return "cannot read the PR working tree status"
    if status.stdout.strip():
        return "PR working tree has uncommitted voice changes; routing reads HEAD only"
    return None


def _pr_voice_files(pr):
    dirty = _dirty_voice_tree(pr)
    if dirty:
        return None, dirty
    listed = _git(pr, "ls-tree", "-r", "-z", "HEAD", "--", VOICE_MAIN)
    if listed.returncode:
        return None, "cannot read the PR checkout %s" % pr
    files = {}
    for entry in filter(None, listed.stdout.split(b"\0")):
        meta, path = entry.split(b"\t", 1)
        mode, kind, obj = meta.split()
        rel = path.decode("utf-8")
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            return None, "%s in the PR commit is not a plain file" % rel
        blob = _git(pr, "cat-file", "blob", obj.decode())
        if blob.returncode:
            return None, "cannot read %s from the PR commit" % rel
        files[rel] = blob.stdout
    if not files:
        return None, "the PR commit has no voice Kotlin sources under %s" % VOICE_MAIN
    return files, None



ANDROID_APP_BUILD_ALLOWED = {
    "android-app/app/build.gradle.kts",
    "android-app/build.gradle.kts",
    "android-app/gradle.properties",
    "android-app/linux-cli/build.gradle.kts",
    "android-app/settings.gradle.kts",
}


def _android_app_build_problems(pr):
    """Same Gradle-precedence gap on the android-app side (Suigin F-G1)."""
    listed = _git(pr, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", "android-app")
    if listed.returncode:
        return ["cannot list android-app in the PR commit"]
    problems = []
    for raw in listed.stdout.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8")
        parts = rel.split("/")
        name = parts[-1].lower()
        low = [x.lower() for x in parts]
        if "buildsrc" in low or "jnilibs" in low or (len(parts) > 1 and parts[1].lower() == "gradle"):
            problems.append("%s is a Gradle or native-library path that is not allowed" % rel)
            continue
        if name.endswith(".gradle") or name.endswith(".gradle.kts") or name in ("gradle.properties", "local.properties"):
            if rel not in ANDROID_APP_BUILD_ALLOWED:
                problems.append("%s is an android-app build file that is not allowed" % rel)
        if name.endswith(".so") or name.endswith(".a"):
            problems.append("%s is a prebuilt native library" % rel)
    return problems


def problems(pr, trusted):
    routing, err = _load_routing(trusted)
    if err:
        return [err]
    files, err = _pr_voice_files(pr)
    if err:
        return [err]
    with tempfile.TemporaryDirectory(prefix="guard-routing-") as tmp:
        root = pathlib.Path(tmp)
        for rel, data in files.items():
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        try:
            found = routing.routing_problems(root)
        except Exception as exc:
            return ["trusted routing check could not run: %s: %s" % (type(exc).__name__, exc)]
    found = list(found)
    found.extend(_android_app_build_problems(pr))
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check the PR's voice routing with the trusted routing checker.")
    ap.add_argument("--pr", required=True, type=pathlib.Path)
    ap.add_argument("--trusted", type=pathlib.Path, default=None)
    a = ap.parse_args(argv)
    trusted = a.trusted if a.trusted is not None else pathlib.Path(__file__).resolve().parents[2]
    found = problems(a.pr, trusted)
    if found:
        for p in found:
            print("GUARD-ROUTING VERIFY FAIL: " + p)
        return 1
    print("GUARD-ROUTING VERIFY OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
