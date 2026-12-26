"""Pluto (Grok Bot), gate 3 round 8, FAULT 1 fix: check the SHIPPED voice APK, in a job that runs no PR code.

The build job runs PR-controlled code (native tests, CMake, unit tests, lint, Gradle scripts), and any of it can fork the
guard for the compile and restore every file and record afterwards, so no check inside that job can be trusted. This
script runs in a separate job, from the BASE branch checkout (--trusted, default: the repository this script is in), and
makes two reference builds in a fixed, minimal Android project (tools/gradle/guard-ref, AGP 8.7.3, Kotlin 2.0.21,
minSdk 26, module app, debug), reading the PR commit only with git, as data, never run:

  WHOLE  the three canonical guard files plus the voice app's whole main java/ and res/ tree from the PR commit. EVERY
         class in the APK's dex must equal this build, so build-job code cannot rewire ReplyGate (or any caller) around
         the guard. Pluto, gate 3 round 9, FAULT 1.
  GUARD  the three canonical guard files plus the TRUSTED support they resolve from outside their own files (today only
         StoredChatLine, in ChatHistoryCodec.kt, taken from the --trusted commit, not the PR). The guard classes and every
         org.tuuwanasavi class they reference (found in this build, transitively) must equal this build in the APK too.
         PR code compiled into WHOLE can change what the guard resolves (a same-package String.lowercase(Locale)
         extension, a class named Regex, a changed StoredChatLine), and then the guard classes in WHOLE and in the APK
         change together; GUARD catches that. SHAI (ChatGPT), round 9 F2.

The APK must hold classes.dex, classes2.dex, ... (contiguous, each once, ART's order) and no other .dex entry, no zip
entry twice and no class in more than one dex (ART loads the first copy). SHAI R9-F4, Hope F1, Jupiter F2.
Classes are compared as structured dexdump -d output: every operand, literal and string is kept as dexdump prints it
(decoded byte-exactly), switch and array payloads are read in full from the dex file, and only these layout fields are
normalised: file offsets, pool-index comments at the end of an instruction, code_off, source_file_idx and the class
index. SHAI R9-F3.

Not covered: the native library (built from the PR's C++ by the build job) and the manifest, resources and assets in the
APK; signing. A guard change committed in the PR itself passes, because the reference reads the PR's guard files (see
android-voice-research/VOICE_OUTPUT_GUARD.md).

    python3 verify_guard_dex.py --pr <PR checkout> (--apk <app-debug.apk> | --artifact <artifact folder>)
                                [--trusted <base checkout>] [--gradle gradle]
"""
import argparse, hashlib, os, pathlib, re, shutil, subprocess, sys, tempfile, zipfile

PKG = "org/tuuwanasavi/synthshai"
GUARD = ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")
CANON = "android-app/app/src/main/java/%s/" % PKG
VOICE_MAIN = "android-voice-research/app/src/main"
# Trusted support the guard resolves from outside its own files (SynthCodeRegistry uses StoredChatLine).
# Bootstrap (Option C, Claude): the trusted support is a pinned copy under tools/gradle/guard-support/ on the
# --trusted commit, byte-identical to PR #169's android-voice-research copy, so main needs no
# android-voice-research/ folder (RTE-10 unchanged). Still read from the trusted commit, never the PR.
SUPPORT = ("tools/gradle/guard-support/ChatHistoryCodec.kt",)
# Where each SUPPORT file goes in the guard reference build (relative to app/src/main).
SUPPORT_DEST = ("java/%s/ChatHistoryCodec.kt" % PKG,)
GUARD_PREFIXES = tuple("L%s/%s" % (PKG, f[:-3]) for f in GUARD)
TEMPLATE = pathlib.Path(__file__).resolve().parent / "guard-ref"
TRUSTED = TEMPLATE.parents[2]

_INSN = re.compile(r"^([0-9a-f]{6,}): ((?:[0-9a-f]{4})(?: [0-9a-f]{4})*)?(?: \.\.\.)? *\|(.*)$")
_HEADER = re.compile(r"^\[([0-9a-f]{6,})\] (.*)$")
_POS = re.compile(r"^([0-9a-f]{4,}): (\S+)(.*)$")
_POOL_COMMENT = re.compile(r" // (?:string|type|method|field|call_site|proto|method_handle)@[0-9a-f]+$")
_PAYLOAD = re.compile(r"^(packed-switch-data|sparse-switch-data|array-data) \(([1-9][0-9]*) units\)$")
_PAYLOAD_IDENT = {"packed-switch-data": 0x0100, "sparse-switch-data": 0x0200, "array-data": 0x0300}
_CLASS = re.compile(r"^Class #([0-9]+) +-$")
_DESCRIPTOR = re.compile(r"^  Class descriptor  : '(L[^']*;)'$")
_SOURCE_FILE = re.compile(r"^  source_file_idx   : [0-9]+ (\(.*\))$")


def dex_entry_names(names):
    """The dex entries in ART's load order, or ValueError: classes.dex, classes2.dex, ... contiguous, each once, and no
    other *.dex entry at the root (classes0.dex, classes1.dex, classes02.dex, Classes.dex are refused)."""
    if len(names) != len(set(names)):
        raise ValueError("the APK has two zip entries with the same name")
    dex = [n for n in names if "/" not in n and n.lower().endswith(".dex")]
    want = ["classes.dex"] + ["classes%d.dex" % i for i in range(2, len(dex) + 1)]
    if not dex or sorted(dex) != sorted(want):
        raise ValueError("the APK's dex entries are %s, not exactly %s (ART's contiguous order)" % (sorted(dex), want))
    return want


def _payload_units(kind, data):
    """The unit count a payload's own header gives (dex format: switch and fill-array-data payloads)."""
    ident, size = int.from_bytes(data[0:2], "little"), int.from_bytes(data[2:4], "little")
    if len(data) < 4 or ident != _PAYLOAD_IDENT[kind]:
        return None
    if kind == "packed-switch-data":
        return 4 + 2 * size
    if kind == "sparse-switch-data":
        return 2 + 4 * size
    if len(data) < 8:
        return None
    count = int.from_bytes(data[4:8], "little")
    return 4 + (size * count + 1) // 2


def _split(text, dex=None):
    """{class descriptor: structured text}, or ValueError for a record this reader cannot place.

    text is dexdump -d output; dex is that dex file's bytes. Records are split ONLY at "\n" (dexdump escapes it inside
    strings as \n), so U+0085, U+2028, U+2029, \r and \f inside a string stay operand data (SHAI R10-F2). A class starts
    only at a "Class #N -" record whose N is the next index and whose next record is its descriptor. An instruction
    record is "<offset>: <hex> |<pos>: <text>" with offset and pos of ANY width (dexdump prints minimum widths), and its
    offset must equal the method's code start + 2*pos, so a misread record fails instead of being compared as text
    (SHAI R10-F1). A payload (packed-switch-data, sparse-switch-data, array-data) must parse in full; its bytes are read
    from the dex, must lie inside it and must agree with the payload's own header; without dex bytes it fails.
    Normalised: the offset column, the method header's [offset], an end-anchored pool-index comment and the
    source_file_idx number. Everything else, metadata included, is compared exactly as dexdump wrote it."""
    out, cur, buf, code_start, want_desc, index = {}, None, [], None, False, 0

    def close():
        if cur is not None:
            if cur in out:
                raise ValueError("class defined more than once in one dex file: " + cur)
            out[cur] = "".join(buf)

    records = text.split("\n")
    if records and records[-1] == "":
        records.pop()
    for line in records:
        mc = _CLASS.match(line)
        if mc:
            if int(mc.group(1)) != index:
                raise ValueError("class record #%s out of order (expected #%d)" % (mc.group(1), index))
            close()
            index += 1
            cur, buf, code_start, want_desc = None, [], None, True
            continue
        if want_desc:
            md = _DESCRIPTOR.match(line)
            if not md:
                raise ValueError("class record #%d is not followed by its descriptor: %r" % (index - 1, line[:80]))
            cur, want_desc = md.group(1), False
            buf.append("  Class descriptor  : '%s'\n" % cur)
            continue
        mi = _INSN.match(line)
        if mi is None and re.match(r"^[0-9a-f]+:", line):
            raise ValueError("dexdump record not understood: %r" % line[:100])
        if mi is not None:
            if cur is None:
                raise ValueError("instruction outside a class: %r" % line[:100])
            off, rhs = int(mi.group(1), 16), mi.group(3)
            mh = _HEADER.match(rhs)
            if mh:
                if int(mh.group(1), 16) != off:
                    raise ValueError("method header offset mismatch: %r" % line[:100])
                code_start = off + 16
                buf.append(mh.group(2) + "\n")
                continue
            mp = _POS.match(rhs)
            if mp is None or code_start is None:
                raise ValueError("instruction record not understood: %r" % line[:100])
            pos, op = int(mp.group(1), 16), mp.group(2)
            if off != code_start + 2 * pos:
                raise ValueError("instruction at offset 0x%x does not match method position 0x%x: %r" % (off, pos, line[:100]))
            if op in _PAYLOAD_IDENT or (op.endswith("-data") and op != "fill-array-data") or mp.group(3).endswith(" units)"):
                mpay = _PAYLOAD.match(op + mp.group(3))
                if mpay is None:
                    raise ValueError("payload record not understood: %r" % line[:100])
                if dex is None:
                    raise ValueError("payload without dex bytes: " + rhs.strip())
                kind, units = mpay.group(1), int(mpay.group(2))
                data = dex[off:off + 2 * units]
                if off % 2 or len(data) != 2 * units:
                    raise ValueError("payload outside the dex file at 0x%x" % off)
                if _payload_units(kind, data) != units:
                    raise ValueError("payload at 0x%x does not match its own header" % off)
                buf.append("%x: %s units=%d data=%s\n" % (pos, kind, units, data.hex()))
                continue
            buf.append("%x: %s\n" % (pos, _POOL_COMMENT.sub("", op + mp.group(3))))
            continue
        if cur is None:
            continue   # "Processing ..." and "Opened ..." before the first class
        ms = _SOURCE_FILE.match(line)
        buf.append(("  source_file_idx   : %s" % ms.group(1) if ms else line) + "\n")
    if want_desc:
        raise ValueError("the last class record has no descriptor")
    close()
    return out


def dex_class_count(data):
    """class_defs_size from the dex header (Hope)."""
    if len(data) < 0x70 or not data.startswith(b"dex\n"):
        raise ValueError("not a dex file")
    return int.from_bytes(data[0x60:0x64], "little")


class _EmptyDex(ValueError):
    """A dex file with no classes (or one whose header says so)."""


def dex_classes(apk, dexdump, empty_ok=False):
    """{descriptor: structured text} for the APK's dex files, read in ART's order."""
    out, where = {}, {}
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(apk) as z:
        names = z.namelist()
        if empty_ok and not [n for n in names if "/" not in n and n.lower().endswith(".dex")]:
            raise _EmptyDex("the reference APK has no dex entry")
        for n in dex_entry_names(names):
            data = z.read(n)
            p = pathlib.Path(tmp) / n
            p.write_bytes(data)
            raw = subprocess.run([dexdump, "-d", str(p)], capture_output=True, check=True).stdout
            one = _split(raw.decode("utf-8", "surrogateescape"), data)
            if len(one) != dex_class_count(data) or not one:   # Hope: the header's class count, and no empty dex
                raise _EmptyDex("dexdump read %d classes from %s, its header says %d" % (len(one), n, dex_class_count(data)))
            dupes = sorted(set(one) & set(out))
            if dupes:   # ART loads the first copy; a second one must fail, never overwrite
                raise ValueError("class defined in more than one dex (%s and %s): %s" % (where[dupes[0]], n, ", ".join(dupes[:5])))
            out.update(one)
            where.update((k, n) for k in one)
    return out


def support_classes(classes):
    """The org.tuuwanasavi classes the guard classes reference, transitively (outside the guard's own files)."""
    todo = [k for k in classes if k.startswith(GUARD_PREFIXES)]
    seen = set(todo)
    while todo:
        for ref in re.findall(r"L(?:org/tuuwanasavi/)[\w/$]+;", classes.get(todo.pop(), "")):
            if ref not in seen:
                seen.add(ref)
                todo.append(ref)
    return seen


def compare(want, got, what, keys=None):
    found = []
    for k in sorted(keys if keys is not None else set(want) | set(got)):
        kind = "guard class" if k.startswith(GUARD_PREFIXES) else "class"
        if k not in want:
            found.append("%s: the reference has no %s %s" % (what, kind, k) if k not in got
                         else "%s: the APK has a %s the reviewed sources do not make: %s" % (what, kind, k))
        elif k not in got:
            found.append("%s: the APK lacks %s %s" % (what, kind, k))
        elif want[k] != got[k]:
            found.append("%s: %s differs: %s" % (what, kind, k))
    return found


def _git_blob(repo, rel):
    r = subprocess.run(["git", "-C", str(repo), "show", "HEAD:" + rel], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def _build(tmp, name, files, gradle, dexdump):
    proj = pathlib.Path(tmp) / name
    shutil.copytree(TEMPLATE, proj)
    for rel, data in files.items():
        dest = (proj / "app/src/main" / rel).resolve()
        if (proj / "app/src/main").resolve() not in dest.parents:
            raise ValueError("unexpected path: " + rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    b = subprocess.run([gradle, "--no-daemon", "--no-build-cache", "-q", ":app:assembleDebug"], cwd=proj,
                       capture_output=True, text=True)
    if b.returncode:
        raise ValueError("%s reference build failed: %s" % (name, (b.stderr or b.stdout)[-600:]))
    apk = proj / "app/build/outputs/apk/debug/app-debug.apk"
    if not apk.is_file():   # a build that wrote no APK: an empty reference, refused by problems() (Jupiter J4)
        return {}
    try:
        return dex_classes(apk, dexdump, empty_ok=True)
    except _EmptyDex:   # reported by problems(), so an empty reference is refused in one place (Jupiter J4)
        return {}


ARTIFACT_FILES = ("app-debug.apk", "BUILD_INFO.txt", "SHA256SUMS.txt")
# The exact text the reviewed package step writes (Pluto, round 11: otherwise BUILD_INFO.txt can carry an unverified
# APK under a .txt name, or text telling the reader to install something else).
BUILD_INFO = "Source commit: %s\nResearch diagnostic build; 144 HOLD. Not device-verified.\n"


def artifact_problems(folder, source_sha=None):
    """Pluto, round 10 N5: the downloaded artifact must hold exactly app-debug.apk, BUILD_INFO.txt and SHA256SUMS.txt
    (plain files, no folders or links), and SHA256SUMS.txt must be the one line sha256sum wrote for the APK. The build
    job writes all three, so this proves the artifact is the expected shape, not that its content is trusted; the APK's
    classes are what guard-dex checks."""
    folder = pathlib.Path(folder)
    if folder.is_symlink():   # SHAI (ChatGPT), round 11 F2: the root itself, not only the files in it
        return ["artifact folder %s is a symlink" % folder]
    if not folder.is_dir():
        return ["artifact folder %s is missing" % folder]
    found = sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))
    if found != sorted(ARTIFACT_FILES):
        return ["the artifact holds %s, not exactly %s" % (found, sorted(ARTIFACT_FILES))]
    for n in ARTIFACT_FILES:
        if (folder / n).is_symlink() or not (folder / n).is_file():
            return ["artifact entry %s is not a plain file" % n]
    digest = hashlib.sha256((folder / "app-debug.apk").read_bytes()).hexdigest()
    if (folder / "SHA256SUMS.txt").read_bytes() != ("%s  app-debug.apk\n" % digest).encode():
        return ["the artifact's SHA256SUMS.txt does not match app-debug.apk"]
    if source_sha is not None and (folder / "BUILD_INFO.txt").read_bytes() != (BUILD_INFO % source_sha).encode():
        return ["the artifact's BUILD_INFO.txt is not the text the package step writes for %s" % source_sha]
    return apk_signature_problems(folder / "app-debug.apk")


def apk_signature_problems(apk):
    """Jupiter v17 (1): require the uploaded APK signature to verify.
    The debug signing key is public, so this catches a patch that was not signed again.
    It does not catch a patch that is signed again with the debug key.
    """
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    tool = pathlib.Path(sdk or "/nonexistent") / "build-tools/35.0.0/apksigner"
    if not tool.is_file():
        return ["cannot verify the APK signature: apksigner 35.0.0 was not found"]
    run = subprocess.run([str(tool), "verify", str(apk)], capture_output=True, text=True)
    if run.returncode != 0:
        return ["APK signature does not verify"]
    return []


def problems(pr, apk, gradle="gradle", dexdump=None, trusted=TRUSTED):
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    dexdump = dexdump or str(pathlib.Path(sdk or "/nonexistent") / "build-tools/35.0.0/dexdump")
    guard = {}
    for f in GUARD:
        data = _git_blob(pr, CANON + f)
        if data is None:
            return ["cannot read %s%s from the PR commit" % (CANON, f)]
        guard["java/%s/%s" % (PKG, f)] = data
    whole = {}
    for sub in ("java", "res"):   # the voice app's own main sources and resources, from the PR COMMIT, as data
        ls = subprocess.run(["git", "-C", str(pr), "ls-tree", "-r", "-z", "HEAD", "--", "%s/%s/" % (VOICE_MAIN, sub)],
                            capture_output=True)
        if ls.returncode:
            return ["cannot list %s/%s in the PR commit" % (VOICE_MAIN, sub)]
        for entry in filter(None, ls.stdout.split(b"\0")):
            meta, path = entry.split(b"\t", 1)
            mode, kind, obj = meta.split()
            rel = path.decode("utf-8")
            if kind != b"blob" or mode not in (b"100644", b"100755"):
                return ["%s in the PR commit is not a plain file" % rel]
            blob = subprocess.run(["git", "-C", str(pr), "cat-file", "blob", obj.decode()], capture_output=True)
            if blob.returncode:
                return ["cannot read %s from the PR commit" % rel]
            whole[rel[len(VOICE_MAIN) + 1:]] = blob.stdout
    if any(k in whole for k in guard):
        return ["the voice app has its own copy of a guard file; the shared guard must come only from android-app"]
    support = {}
    if len(SUPPORT) != len(SUPPORT_DEST):
        return ["the trusted support list and its build destinations do not match"]
    for rel, dest in zip(SUPPORT, SUPPORT_DEST):   # from the TRUSTED commit, never the PR (SHAI R9-F2)
        data = _git_blob(trusted, rel)
        if data is None:
            return ["cannot read trusted support %s from %s" % (rel, trusted)]
        support[dest] = data
    try:
        with tempfile.TemporaryDirectory() as tmp:
            ref_whole = _build(tmp, "whole", dict(whole, **guard), gradle, dexdump)
            ref_guard = _build(tmp, "guard", dict(support, **guard), gradle, dexdump)
        got = dex_classes(apk, dexdump)
    except (ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as e:
        return [str(e)]
    except OSError as e:   # Hope, round 11 note B: a missing dexdump or gradle, a clean message; still fails
        return ["cannot run a tool or read a file: %s" % e]
    for name, ref in (("whole-tree", ref_whole), ("trusted guard", ref_guard)):
        if not ref:
            return ["the %s reference build produced no classes" % name]
    if not got:
        return ["the APK has no classes"]
    if not any(k.startswith(GUARD_PREFIXES) for k in ref_guard):
        return ["the reference build has no guard classes"]
    locked = support_classes(ref_guard)
    return compare(ref_whole, got, "whole-tree reference") + compare(ref_guard, got, "trusted guard reference", locked)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pr", required=True, type=pathlib.Path)
    ap.add_argument("--apk", type=pathlib.Path)
    ap.add_argument("--artifact", type=pathlib.Path, help="the downloaded artifact folder (CI); its app-debug.apk is checked")
    ap.add_argument("--trusted", type=pathlib.Path, default=TRUSTED)
    ap.add_argument("--gradle", default="gradle")
    a = ap.parse_args(argv)
    if (a.apk is None) == (a.artifact is None):
        ap.error("give exactly one of --apk and --artifact")
    found = []
    if a.artifact:
        head = subprocess.run(["git", "-C", str(a.pr), "rev-parse", "HEAD"], capture_output=True, text=True)
        sha = head.stdout.strip()
        if head.returncode or not re.fullmatch(r"[0-9a-f]{40}", sha):
            found = ["cannot read the PR commit's sha from %s" % a.pr]
        else:
            found = artifact_problems(a.artifact, sha)
    if not found:
        found = problems(a.pr, a.apk or a.artifact / "app-debug.apk", a.gradle, trusted=a.trusted)
    for p in found:
        print("GUARD-DEX VERIFY FAILED: " + p)
    if not found:
        print("GUARD-DEX VERIFY OK")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
