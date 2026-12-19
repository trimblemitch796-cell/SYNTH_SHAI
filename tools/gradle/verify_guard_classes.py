"""Pluto, gate 3 round 7 (L1 mitigation, outside Gradle): compile the three canonical guard files from GIT (not the work
tree, which a build script can edit and restore) with the pinned kotlinc, and compare the class files byte for byte with
what the voice build compiled. Every class whose SourceFile is a guard file must be identical, and the two sets must match.

    python3 verify_guard_classes.py <repo> <voice classes dir> [--rev HEAD] [--kotlinc PATH]
"""
import argparse, os, pathlib, struct, subprocess, sys, tempfile

GUARD = ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")
CANON = "android-app/app/src/main/java/org/tuuwanasavi/synthshai/"


def source_file(data):
    """The SourceFile attribute of a class file (None if absent)."""
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a class file")
    n = struct.unpack(">H", data[8:10])[0]
    pool, i, k = [None] * n, 10, 1
    while k < n:
        tag = data[i]
        if tag == 1:
            ln = struct.unpack(">H", data[i + 1:i + 3])[0]
            pool[k] = data[i + 3:i + 3 + ln].decode("utf-8", "replace"); i += 3 + ln
        elif tag in (7, 8, 16, 19, 20):
            i += 3
        elif tag == 15:
            i += 4
        elif tag in (3, 4, 9, 10, 11, 12, 17, 18):
            i += 5
        elif tag in (5, 6):
            i += 9; k += 1
        else:
            raise ValueError("bad constant tag %d" % tag)
        k += 1
    i += 6
    ifaces = struct.unpack(">H", data[i:i + 2])[0]; i += 2 + 2 * ifaces

    def skip_members(i):
        cnt = struct.unpack(">H", data[i:i + 2])[0]; i += 2
        for _ in range(cnt):
            i += 6
            ac = struct.unpack(">H", data[i:i + 2])[0]; i += 2
            for _ in range(ac):
                i += 2 + 4 + struct.unpack(">I", data[i + 2:i + 6])[0]
        return i
    i = skip_members(skip_members(i))
    ac = struct.unpack(">H", data[i:i + 2])[0]; i += 2
    for _ in range(ac):
        name = pool[struct.unpack(">H", data[i:i + 2])[0]]
        ln = struct.unpack(">I", data[i + 2:i + 6])[0]
        if name == "SourceFile":
            return pool[struct.unpack(">H", data[i + 6:i + 8])[0]]
        i += 6 + ln
    return None


def guard_classes(classes_dir):
    """Classes compiled from a guard file (SourceFile), plus their nested and synthetic classes (Outer$...), whose
    SourceFile can be a stdlib file when a lambda was inlined."""
    allc = {p.relative_to(classes_dir).as_posix(): p for p in pathlib.Path(classes_dir).rglob("*.class")}
    out = {n: p.read_bytes() for n, p in allc.items() if source_file(p.read_bytes()) in GUARD}
    outers = {n[:-len(".class")] for n in out}
    for n, p in allc.items():
        if n not in out and any(n.startswith(o + "$") for o in outers):
            out[n] = p.read_bytes()
    return out


def problems(repo, classes_dir, rev="HEAD", kotlinc="kotlinc", module="app_debug"):
    repo, classes_dir = pathlib.Path(repo), pathlib.Path(classes_dir)
    got = guard_classes(classes_dir)
    with tempfile.TemporaryDirectory() as tmp:
        srcs = []
        for f in GUARD:
            blob = subprocess.run(["git", "-C", str(repo), "show", "%s:%s%s" % (rev, CANON, f)], capture_output=True, check=True).stdout
            (pathlib.Path(tmp) / f).write_bytes(blob); srcs.append(str(pathlib.Path(tmp) / f))
        out = pathlib.Path(tmp) / "out"
        r = subprocess.run([kotlinc, *srcs, "-cp", str(classes_dir), "-Xfriend-paths=" + str(classes_dir), "-module-name", module,
                            "-jvm-target", "17", "-d", str(out)], capture_output=True, text=True)
        if r.returncode != 0:
            return ["reference compile failed: " + r.stderr[-400:]]
        want = guard_classes(out)
    found = []
    for name in sorted(set(got) | set(want)):
        if name not in want:
            found.append("the build has a guard class the canonical sources do not make: " + name)
        elif name not in got:
            found.append("the build lacks guard class " + name)
        elif got[name] != want[name]:
            found.append("guard class differs from the canonical compile: " + name)
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo"); ap.add_argument("classes_dir")
    ap.add_argument("--rev", default="HEAD"); ap.add_argument("--kotlinc", default="kotlinc")
    a = ap.parse_args()
    found = problems(a.repo, a.classes_dir, a.rev, a.kotlinc)
    for p in found:
        print("GUARD-CLASSES VERIFY FAILED: " + p)
    if not found:
        print("GUARD-CLASSES VERIFY OK (%d classes identical)" % len(guard_classes(a.classes_dir)))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
