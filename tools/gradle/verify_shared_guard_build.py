"""After a voice build run with tools/gradle/shared-guard-assert.init.gradle: check from OUTSIDE Gradle that the assertion
ran in that build (its .ok records carry this run's nonce and are complete and well-formed) and that the copied guard
files are byte for byte the canonical android-app files. With --canonical-from-git REV (CI uses HEAD) the canonical
files must also match the committed ones, so a build that left android-app's copy rewritten on disk fails. Locally, leave it
off to verify a build of uncommitted work. Prepared by 水銀 (Grok Bot) for Mitch.

What this does NOT show: a .ok record means the assertion inspected the inputs; it is written before the compile task
runs, so it does not prove the build finished. Code in the voice build files runs with the build's full rights and can
write these records or swap files after they are checked; build-file and workflow changes need a human read (see
android-voice-research/VOICE_OUTPUT_GUARD.md).

    python3 tools/gradle/verify_shared_guard_build.py android-voice-research --nonce RUN --require compileDebugKotlin \
        [--canonical-from-git HEAD]

Exit 0 and "SHARED-GUARD VERIFY OK", or exit 1 with the problems.
"""
import argparse
import hashlib
import pathlib
import re
import subprocess
import sys

GUARD_FILES = ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")
GUARD_PKG = "org/tuuwanasavi/synthshai"
INIT_SCRIPT = pathlib.Path(__file__).resolve().parent / "shared-guard-assert.init.gradle"
# One record row, the whole line: a guard file name, one space, 64 lowercase hex digits. SHAI (ChatGPT), round 7 F2.
_ROW = re.compile(r"\A(OutputGuard\.kt|VietnameseRules\.kt|SynthCodeRegistry\.kt) ([0-9a-f]{64})\Z")


def _lines(path):
    """The record's lines, or (None, problem). It must be UTF-8 and end with exactly one newline."""
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None, "%s is not UTF-8" % path.name
    if not text.endswith("\n") or text.endswith("\n\n"):
        return None, "%s does not end with exactly one newline (truncated or trailing junk)" % path.name
    return text[:-1].split("\n"), None


def hash_record_problems(name, path, nonce, want):
    """A sharedGuardAssert/compile record: line 1 is the nonce, then EXACTLY one row per guard file, each the canonical
    sha256, and nothing else: no comments, no stale or extra names, no duplicate or conflicting rows, no trailing junk."""
    lines, bad = _lines(path)
    if bad:
        return ["%s: %s" % (name, bad)]
    out = []
    if lines[0] != nonce:
        out.append("%s: recorded for another run (nonce %r, expected %r)" % (name, lines[0], nonce))
    seen = {}
    for row in lines[1:]:
        m = _ROW.match(row)
        if not m:
            out.append("%s: line is not a guard record: %r" % (name, row[:120]))
            continue
        if m.group(1) in seen:
            out.append("%s: %s is recorded more than once" % (name, m.group(1)))
            continue
        seen[m.group(1)] = m.group(2)
    for f in GUARD_FILES:
        if f not in seen:
            out.append("%s: no record of %s" % (name, f))
        elif seen[f] != want[f]:
            out.append("%s: the recorded sha256 of %s is not the canonical one" % (name, f))
    return out


def config_record_problems(path, nonce, allowed):
    """configuration.ok: line 1 is the nonce, then each resolved main source folder once, all from the allowed three."""
    lines, bad = _lines(path)
    if bad:
        return ["configuration: %s" % bad]
    out = []
    if lines[0] != nonce:
        out.append("configuration: recorded for another run (nonce %r, expected %r)" % (lines[0], nonce))
    dirs = lines[1:]
    if len(set(dirs)) != len(dirs):
        out.append("configuration: a source folder is recorded twice")
    for d in dirs:
        if d not in allowed:
            out.append("configuration: line is not an allowed source folder: %r" % d[:160])
    if allowed[-1] not in dirs:
        out.append("configuration: the shared-guard folder is not recorded as a source folder")
    return out


def git_canonical(repo, rev, f):
    """The committed bytes of a canonical guard file, or None if git cannot give them."""
    try:
        return subprocess.run(["git", "-C", str(repo), "show", "%s:android-app/app/src/main/java/%s/%s" % (rev, GUARD_PKG, f)],
                              check=True, capture_output=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def problems(voice_dir, nonce, required=("compileDebugKotlin",), canonical_rev=None):
    voice_dir = pathlib.Path(voice_dir).resolve()
    canonical = voice_dir.parent / "android-app/app/src/main/java" / GUARD_PKG
    gen = voice_dir / "app/build/generated/shared-guard/kotlin"
    report = voice_dir / "app/build/shared-guard-assert"
    out = []
    if not nonce or nonce == "none" or "\n" in nonce or "\r" in nonce:
        out.append("no nonce given, or it is not usable: cannot tell this run's report from an old one")
    want = {}
    for f in GUARD_FILES:
        b = canonical / f
        if not b.is_file():
            out.append("canonical guard file missing: %s" % b)
            continue
        data = b.read_bytes()
        if canonical_rev is not None:
            committed = git_canonical(voice_dir.parent, canonical_rev, f)
            if committed is None:
                out.append("cannot read %s from git %s" % (f, canonical_rev))
            elif committed != data:
                out.append("android-app's %s on disk is not the committed one at %s" % (f, canonical_rev))
        want[f] = hashlib.sha256(data).hexdigest()
        a = gen / GUARD_PKG / f
        if not a.is_file() or a.read_bytes() != data:
            out.append("%s in the shared-guard folder is not byte for byte android-app's copy" % f)
    found = sorted(p.relative_to(gen).as_posix() for p in gen.rglob("*") if p.is_file()) if gen.is_dir() else []
    expected = sorted("%s/%s" % (GUARD_PKG, f) for f in GUARD_FILES)
    if found != expected:
        out.append("the shared-guard folder holds %s, not exactly %s" % (found, expected))
    app = voice_dir / "app"
    allowed = [str((app / "src/main/java").resolve()), str((app / "src/main/kotlin").resolve()), str(gen.resolve())]
    for name in ("configuration", "sharedGuardAssert") + tuple(required):
        ok = report / (name + ".ok")
        if not ok.is_file():
            out.append("%s: the assertion did not record a pass (%s missing): was the build run with -I %s?"
                       % (name, ok, INIT_SCRIPT.name))
        elif name == "configuration":
            out += config_record_problems(ok, nonce, allowed)
        elif len(want) == len(GUARD_FILES):
            out += hash_record_problems(name, ok, nonce, want)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("voice_dir")
    ap.add_argument("--nonce", required=True)
    ap.add_argument("--require", action="append", default=None, help="compile task that must have been checked")
    ap.add_argument("--canonical-from-git", metavar="REV", default=None,
                    help="also require android-app's guard files to match git REV (CI: HEAD)")
    args = ap.parse_args(argv)
    found = problems(args.voice_dir, args.nonce, tuple(args.require or ["compileDebugKotlin"]), args.canonical_from_git)
    for p in found:
        print("SHARED-GUARD VERIFY FAILED: " + p)
    if not found:
        print("SHARED-GUARD VERIFY OK")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
