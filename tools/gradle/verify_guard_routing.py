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
    ignored = _ignored_voice_problems(pr)
    if ignored:
        return ignored[0]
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



# Muskegon v17 W1: a pull_request run uses the PR's own workflow, so a PR can comment out a trusted
# step. When the trusted routing checker does run, it rejects a PR whose voice workflow or
# tools/gradle files differ from the reviewed bytes. This is not a trust root by itself: a workflow
# that deletes the routing step never runs this check. A pull_request_target or base-branch workflow,
# plus CODEOWNERS and branch protection, are what would make the workflow itself trusted.
VOICE_WORKFLOW_REL = ".github/workflows/android-voice-confirm.yml"
VOICE_WORKFLOW_SHA256 = "6218790afc81d2735b1e78dba433f0d66730d3a668598f116476e95be5b05323"
TOOLS_GRADLE_PINS = {
    "tools/gradle/guard-baseline-fixtures/CMakeLists.txt": "80bc6b4eb548bda7c550607b2c85e8b351406d8ff9f588be9c9a56c938f685e5",
    "tools/gradle/guard-baseline-fixtures/ChatHistoryCodec.kt": "1aa861d8075a8221d2d895baecdc231a9abed5ed1172f0eacfcf9a272bb52809",
    "tools/gradle/guard-baseline-fixtures/LoadDiagnostics.h": "db7220e49aef86e59e30403c4a44489e6f89416bb3bd4ff12f6d964f06ee707d",
    "tools/gradle/guard-baseline-fixtures/LocalEngine.kt": "2508041e214526354df257c287adf976d6d3c14816b4a94522b797ec00ff63cc",
    "tools/gradle/guard-baseline-fixtures/ModelFilePreflight.h": "baba23471d49db497e24369ae6280a23aea75e0abbc4efeaa926e5dc856f5272",
    "tools/gradle/guard-baseline-fixtures/ReplyGate.kt": "50963dfed8eb0d84e37d2059009a3e1484725e240ec8ea4e2b3621b394d30c34",
    "tools/gradle/guard-baseline-fixtures/VerifiedModelStore.kt": "b8698af357e5faca3e7dde953796d2ce0ddb6a2a535d19e15cc5252162b8e1ef",
    "tools/gradle/guard-baseline-fixtures/chat.cpp": "094dadf73ebb092712433ea12c351d1ed86b89be02dddd107a516372379c4b4a",
    "tools/gradle/guard-baseline.sha256": "a2ee5b9879602fb3f51027813073a0e640f387ba8445b17aec8eb22af90433ae",
    "tools/gradle/guard-library-classes.txt": "da662a0129c9de4d9c0ef456daa38bf26bfb04fad802393d3f43b370ff2b61a1",
    "tools/gradle/guard-ref/app/build.gradle.kts": "9f375274e80553abefac1bf0fbc35a8f42f161eabfc3d42a82f27c224d633375",
    "tools/gradle/guard-ref/app/src/main/AndroidManifest.xml": "60932188a596de9f550a366c14bce68435bc849e232382fe4b546aa89e2f0ea8",
    "tools/gradle/guard-ref/build.gradle.kts": "50425357e4449207a6e3098fa4f4dc66864a870859025051fc809589ddb858df",
    "tools/gradle/guard-ref/gradle.properties": "5c00ac5df23c7f00fc4e8b7df15f20b52bf6fd2b2d98339f8371ee885efc6f2f",
    "tools/gradle/guard-ref/settings.gradle.kts": "67a1fe01788d4162c32cba674778f629e81f4994b65550676246e7c2c724bbbf",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/build.gradle.kts": "a4e0893d11e6a2901330612c4e646aea5d59ead0d45a310108d0105ebeb89d11",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/AndroidMicrophonePort.kt": "60ee50e6d6d6b0f26e63bd84c6decad65a853acb7b16ffe5ad8c9967668d9f16",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt": "1aa861d8075a8221d2d895baecdc231a9abed5ed1172f0eacfcf9a272bb52809",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ConfirmedFixedReply.kt": "230a0c793c794ca1d18e1babfb77db15933ee1146ed931d025f3c645665d3801",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/GenerationExitInfo.kt": "fb8a694518779a13b1b7bf412d87a4fc78998ad34021ec08fa71d97eb254376d",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/LocalEngine.kt": "2508041e214526354df257c287adf976d6d3c14816b4a94522b797ec00ff63cc",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt": "e94a499bf5007dd842766d061682f1b5181cd241dcfa779c12ac9b3db307d58a",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/MicrophoneProbe.kt": "bc06c725b75e18695260d74f6a4996c34b932a85ff42436bdb9fa3e6cb8ce0f7",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/OfflineReplies.kt": "709242aa0d56f8c800cda100f04942e00bb5a3e42c5dbad6feb5cfe3380ea21c",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/RecognitionTiming.kt": "b7cb24c9e70b70810ff2508802adf9a1765a911c8bafa7c19000826958ffe6a5",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt": "50963dfed8eb0d84e37d2059009a3e1484725e240ec8ea4e2b3621b394d30c34",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyPanel.kt": "f4c471bc0b3591a86c42c60e5fa6522db51cac692f896febbde9099807fbf6f6",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReviewedTurn.kt": "b6ac8d3e1b178868b3857c157333bf0238c2e0c1be306833e343102d59998125",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/UshaiVoiceGate.kt": "73b6c61885e7db3e1b34daa06287a8d81b12e9caed9f5dbd9723fddd28c9ed51",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/VerifiedModelStore.kt": "b8698af357e5faca3e7dde953796d2ce0ddb6a2a535d19e15cc5252162b8e1ef",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/VoiceLoop.kt": "9c84d20afb1c36782080de87be3542cdd0d764f9e21ae8593952edb849f1df97",
    "tools/gradle/guard-routing-fixtures/android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/auth/AndroidPkcePreflight.kt": "3d4ab02f020104254f2ca905b4d52b5f6368bbfd027962261a2828b203867892",
    "tools/gradle/guard-routing-fixtures/android-voice-research/build.gradle.kts": "c2a1c2908c5ce008b2b24d9761e3cd5c5c213a83505eecd97f82093282a3f37c",
    "tools/gradle/guard-routing-fixtures/android-voice-research/gradle.properties": "dcf5f697ac8a80e22832d368917886d748cb37525407a228335e1624b41ea189",
    "tools/gradle/guard-routing-fixtures/android-voice-research/linux-cli/build.gradle.kts": "8509c1eb87d13d24c7a152025994f532108bd161e4de09241e01f82fee71887d",
    "tools/gradle/guard-routing-fixtures/android-voice-research/settings.gradle.kts": "6f64028b7c6c9ea03d3e1ddecd2cfa4b01f9c7682c112d9482da5594a3fff123",
    "tools/gradle/guard-routing/guard_routing_check.py": "4152a18f5dbd31521a1689b79fd0e88fda213284f6f6f9d5a875594c308838d0",
    "tools/gradle/guard-routing/kotlin_lexer.py": "848ad098a25094abe2c6571268dad8b142bd077aef065c056a08ea7973ec491e",
    "tools/gradle/guard-support/ChatHistoryCodec.kt": "1aa861d8075a8221d2d895baecdc231a9abed5ed1172f0eacfcf9a272bb52809",
    "tools/gradle/shared-guard-assert.init.gradle": "bba8013b5e9f0d1cdebfa809d829b6fd864c0c1285d23f28ca2a4f212dadaa6d",
    "tools/gradle/verify_guard_baseline.py": "c9991c335d3faea87be6d8fc07c36148c912e14d5ea5992b260d8102e629aac5",
    "tools/gradle/verify_guard_dex.py": "c62ab9b184c612203bf53270857eec9ba60313c4cc602e052774ae252701c731",
    "tools/gradle/verify_guard_classes.py": "e75c7a12851227f869456c43b09a65e152d72400980ece0f14458ebf1120b6a6",
    "tools/gradle/verify_shared_guard_build.py": "5138f3fc7a42aa940a2ec26c8a59fbf83b28900dac607ff3f81fdf07ae0eb1e2",
}
# TRANSITIONAL (Vietnamese guard 8.x landing, step 1a of 3; remove in step 3):
# Allow exactly the current pin (in TOOLS_GRADLE_PINS) OR step 1b's final hash for these two files.
# No wildcards; fail-closed for any third hash and for all other files.
TRANSITIONAL_TOOLS_GRADLE_PINS = {
    "tools/gradle/guard-baseline.sha256": "e6338feea4269d93f11869db7e96525e32220023318c819bf023dc675f2e8247",
    "tools/gradle/verify_guard_baseline.py": "19debffb490eca3fd5d433a1a8b2d827e928b3f36adf1549edf2a35a2b8aaabd",
}
# Present on the bootstrap branch and on B. B also carries the two B-only verifiers above.
TOOLS_GRADLE_REQUIRED = tuple(p for p in TOOLS_GRADLE_PINS if p not in (
    "tools/gradle/verify_guard_classes.py",
    "tools/gradle/verify_shared_guard_build.py",
))
# The routing wrapper and the calls checker are not pinned here: this file cannot contain its own
# hash, and the calls checker changes in this same round. The trusted job runs the base copies.


def _head_blob(pr, rel):
    listed = _git(pr, "ls-tree", "-z", "HEAD", "--", rel)
    if listed.returncode:
        return None, "cannot read the PR checkout %s" % pr
    entries = [e for e in listed.stdout.split(b"\0") if e]
    if not entries:
        return None, None
    meta, path = entries[0].split(b"\t", 1)
    mode, kind, obj = meta.split()
    if kind != b"blob" or mode not in (b"100644", b"100755"):
        return None, "%s in the PR commit is not a plain file" % rel
    blob = _git(pr, "cat-file", "blob", obj.decode())
    if blob.returncode:
        return None, "cannot read %s from the PR commit" % rel
    return blob.stdout, None


def _workflow_trust_problems(pr):
    import hashlib
    listed = _git(pr, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", "tools/gradle")
    if listed.returncode:
        return ["cannot list tools/gradle in the PR commit"]
    tool_paths = [p.decode("utf-8") for p in listed.stdout.split(b"\0") if p]
    wf, err = _head_blob(pr, VOICE_WORKFLOW_REL)
    if err:
        return [err]
    if wf is None and not tool_paths:
        return []
    problems = []
    if wf is None:
        # Bootstrap fixtures have voice sources but neither the workflow nor tools/gradle.
        # A voice tree that carries tools/gradle must also carry the reviewed workflow.
        if tool_paths:
            problems.append("%s is missing from the PR commit" % VOICE_WORKFLOW_REL)
    elif hashlib.sha256(wf).hexdigest() != VOICE_WORKFLOW_SHA256:
        problems.append("%s differs from the reviewed workflow (Muskegon W1)" % VOICE_WORKFLOW_REL)
    if wf is None and not tool_paths:
        return problems
    if not tool_paths and wf is not None:
        problems.append("tools/gradle is missing from the PR commit")
    seen = set()
    for rel in tool_paths:
        seen.add(rel)
        if rel in ("tools/gradle/verify_guard_routing.py", "tools/gradle/verify_guard_calls.py"):
            continue
        if rel not in TOOLS_GRADLE_PINS:
            problems.append("%s is not a reviewed tools/gradle file (Muskegon W1)" % rel)
            continue
        blob, err = _head_blob(pr, rel)
        if err:
            problems.append(err)
            continue
        allowed = (TOOLS_GRADLE_PINS[rel],)
        if rel in TRANSITIONAL_TOOLS_GRADLE_PINS:
            allowed = allowed + (TRANSITIONAL_TOOLS_GRADLE_PINS[rel],)
        if blob is None or hashlib.sha256(blob).hexdigest() not in allowed:
            problems.append("%s differs from the reviewed tools/gradle file (Muskegon W1)" % rel)
    if tool_paths:
        for rel in TOOLS_GRADLE_REQUIRED:
            if rel not in seen:
                problems.append("%s is missing from the PR commit" % rel)
    return problems



# Pluto v17 (2) and Jupiter v17 (2): Gradle and git inputs outside android-voice-research/.
# The voice build runs with working directory android-voice-research, so a repo-root Gradle file is
# not read by that invocation, but a workflow edit could run Gradle from the root or pass -I.
# Reject root build files, root buildSrc, and any change to the root .gitattributes.
ROOT_BUILD_NAMES = {
    "settings.gradle", "settings.gradle.kts", "build.gradle", "build.gradle.kts",
    "gradle.properties", "local.properties", "init.gradle", "init.gradle.kts",
}
GITATTRIBUTES_SHA256 = "5103bb25c92fc8322014ba0e00094e524581a7c1b1e3932752a83d33df0e8817"
ANDROID_APP_PROPS_SHA256 = "dcf5f697ac8a80e22832d368917886d748cb37525407a228335e1624b41ea189"


def _repo_wide_build_problems(pr):
    import hashlib
    listed = _git(pr, "ls-tree", "-r", "-z", "--name-only", "HEAD")
    if listed.returncode:
        return ["cannot list the PR commit"]
    problems = []
    paths = [p.decode("utf-8") for p in listed.stdout.split(b"\0") if p]
    for rel in paths:
        parts = rel.split("/")
        if len(parts) == 1 and parts[0].lower() in ROOT_BUILD_NAMES:
            problems.append("%s is a repo-root Gradle file and is not allowed" % rel)
        if parts[0].lower() == "buildsrc":
            problems.append("%s is a repo-root buildSrc file and is not allowed" % rel)
        if rel.startswith(".github/workflows/") and rel != VOICE_WORKFLOW_REL and rel.endswith((".yml", ".yaml")):
            blob, err = _head_blob(pr, rel)
            if blob and b"android-voice-research" in blob and b"gradle" in blob:
                problems.append("%s builds android-voice-research outside the reviewed voice workflow" % rel)
    ga, err = _head_blob(pr, ".gitattributes")
    if err:
        problems.append(err)
    elif ga is not None and hashlib.sha256(ga).hexdigest() != GITATTRIBUTES_SHA256:
        problems.append(".gitattributes differs from the reviewed file")
    props, err = _head_blob(pr, "android-app/gradle.properties")
    if err:
        problems.append(err)
    elif props is not None and hashlib.sha256(props).hexdigest() != ANDROID_APP_PROPS_SHA256:
        problems.append("android-app/gradle.properties differs from the reviewed file")
    return problems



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
    found.extend(_workflow_trust_problems(pr))
    found.extend(_repo_wide_build_problems(pr))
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
