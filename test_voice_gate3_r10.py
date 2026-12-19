"""Gate 3 round 10: the R9 review faults. Prepared by 水銀 (Grok Bot) for Mitch.

SHAI (ChatGPT) R9-F1: guard-dex hidden inside a top-level name: | block scalar (with a valid block-scalar name as control).
SHAI (ChatGPT) F4, Hope (Grok Bot) F1, Jupiter (Grok Bot) F2: dex entries in ART order only, duplicate entries and classes;
    comparison tests that kill Jupiter's verify_guard_dex mutants.
SHAI (ChatGPT) R9-F3: the structured comparison keeps operands, literals and payloads.
Pluto (Grok Bot) F1 + SHAI (ChatGPT) R9-F2: whole-tree reference plus the trusted guard reference; SHAI's codec-only
    mutation (opt-in, real Gradle) must fail.
Jupiter (Grok Bot) R9-F1: backslash-newline joins, brace expansion, $"..", also hiding a tools/gradle write.
Hope (Grok Bot) nits: a second on: key, the top-level permissions: pin.
"""
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import test_voice_gate3_r9 as r9   # noqa: E402

REAL, step, Base = r9.REAL, r9.step, r9.Base
PACKAGE = r9.PACKAGE
MARK = "  # Pluto (Grok Bot), gate 3 round 8, FAULT 1"
FIRST_NAME = next(l for l in REAL.splitlines() if l.startswith("name: "))
APK = ROOT / "android-voice-research/app/build/outputs/apk/debug/app-debug.apk"
SDK = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or "/workspace/qwen_guard/tools/sdk"
DEXDUMP = pathlib.Path(SDK) / "build-tools/35.0.0/dexdump"
# Round 11 (Hope): the real-APK tests are opt-in, so the default skip count does not depend on whether the APK was
# built; when opted in, a missing APK or dexdump is an error, not a skip.
OPT_IN = os.environ.get("SHARED_GUARD_GRADLE_TESTS") == "1"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vgd = _load("vgd_r10", ROOT / "tools/gradle/verify_guard_dex.py")
G = "Lorg/tuuwanasavi/synthshai/OutputGuard;"
RG = "Lorg/tuuwanasavi/synthshai/ReplyGate;"
SCL = "Lorg/tuuwanasavi/synthshai/StoredChatLine;"


class ShaiR9F1Test(Base):
    def test_guard_dex_hidden_in_name_block_fails(self):
        text = REAL.replace(FIRST_NAME + "\n", "", 1).replace(MARK, "name: |\n" + MARK, 1)
        found = self.check(REAL, text)
        self.assertTrue(any("guard-dex job is a real job" in p for p in found), found)

    def test_valid_block_scalar_name_passes(self):
        self.assertEqual(self.check(FIRST_NAME + "\n", "name: |\n  " + FIRST_NAME[6:] + "\n"), [])

    def test_quoted_scalar_over_lines_and_indent_indicator(self):
        self.refused(FIRST_NAME + "\n", 'name: "x\n  y"\n', "unclosed quote")
        self.refused(FIRST_NAME + "\n", "name: |2\n  x\n", "indentation indicator")


class HopeNitsTest(Base):
    def test_second_on_after_permissions(self):
        self.refused("permissions:\n  contents: read\n", "permissions:\n  contents: read\non:\n  workflow_dispatch:\n", "each once")

    def test_permissions_pinned(self):
        self.refused("permissions:\n  contents: read\n", "permissions: write-all\n", "permissions: must be exactly")
        self.refused("permissions:\n  contents: read\n", "permissions:\n  contents: write\n", "permissions: must be exactly")


class JupiterR9ReaderTest(Base):
    def test_b1_backslash_newline_joins_with_nothing(self):
        found = self.check(PACKAGE, step("|\n          gra\\\n          dle --version") + PACKAGE)
        self.assertTrue(any("gradle" in p for p in found), found)
        found = self.check(PACKAGE, step("|\n          echo x > tools/gra\\\n          dle/x") + PACKAGE)
        self.assertTrue(any("tools/gradle" in p for p in found), found)

    def test_b2_brace_expansion(self):
        for run in ("gr{a..a}dle --version", "/usr/{bin,}/gradle --version", "timeout 5 gr{a..a}dle x",
                    "command /usr/{bin,}/gradle x", "cp x tools/gr{a..a}dle/x"):
            self.refused(PACKAGE, step(run) + PACKAGE, "brace expansion")

    def test_b3_locale_quoting(self):
        for run in ('gra$"d"le --version', 'echo x > tools/gra$"d"le/x'):
            self.refused(PACKAGE, step(run) + PACKAGE, "locale quoting")

    def test_parameter_braces_still_allowed(self):
        self.assertEqual([p for p in self.check(PACKAGE, step('echo ${HOME}') + PACKAGE) if "brace" in p], [])


def fake_dex(text, count):
    """A dex header carrying class_defs_size, then dexdump text for the stub dexdump (which skips the header)."""
    head = bytearray(0x70)
    head[0:8] = b"dex\n035\0"
    head[0x60:0x64] = count.to_bytes(4, "little")
    return bytes(head) + text.encode("utf-8")


STUB_DEXDUMP = '#!/bin/sh\ntail -c +113 "$2"\n'


def _zip(path, entries):
    with zipfile.ZipFile(path, "w") as z:
        for n, data in entries:
            z.writestr(n, data)


class DexSequenceTest(unittest.TestCase):
    def test_names(self):
        ok = vgd.dex_entry_names
        self.assertEqual(ok(["AndroidManifest.xml", "classes2.dex", "classes.dex", "lib/x/classes9.dex"]), ["classes.dex", "classes2.dex"])
        for bad in (["classes.dex", "classes0.dex"], ["classes.dex", "classes1.dex"], ["classes1.dex"], ["classes.dex", "classes3.dex"],
                    ["classes.dex", "classes02.dex"], ["Classes.dex"], ["classes.dex", "Classes2.dex"], ["classes.dex", "extra.dex"], [],
                    ["classes.dex", "classes.dex"], ["classes.dex", "x", "x"]):
            with self.assertRaises(ValueError, msg=bad):
                ok(bad)

    def _fake(self, tmp):
        dd = tmp / "dd"
        dd.write_text(STUB_DEXDUMP)
        dd.chmod(0o755)
        return str(dd)

    def test_hope_fork_first_and_classes1_variant(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        dd = self._fake(tmp)
        fork = fake_dex("Class #0            -\n  Class descriptor  : '%s'\n  FORK\n" % G, 1)
        honest = fake_dex("Class #0            -\n  Class descriptor  : '%s'\n  HONEST\n" % G, 1)
        _zip(tmp / "a.apk", [("classes.dex", fork), ("classes2.dex", honest)])
        with self.assertRaisesRegex(ValueError, "more than one dex"):
            vgd.dex_classes(tmp / "a.apk", dd)
        _zip(tmp / "b.apk", [("classes1.dex", fork), ("classes.dex", honest)])
        with self.assertRaisesRegex(ValueError, "ART's contiguous order"):
            vgd.dex_classes(tmp / "b.apk", dd)
        with self.assertWarns(UserWarning):
            _zip(tmp / "c.apk", [("classes.dex", honest), ("classes.dex", fork)])
        with self.assertRaisesRegex(ValueError, "same name"):
            vgd.dex_classes(tmp / "c.apk", dd)

    @unittest.skipUnless(OPT_IN, "opt-in (SHARED_GUARD_GRADLE_TESTS=1): needs the built voice APK and dexdump")
    def test_real_dex_duplicated_before_and_after_the_honest_ones(self):
        self.assertTrue(APK.is_file() and DEXDUMP.is_file(), "build the voice APK first")
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        with zipfile.ZipFile(APK) as z:
            dexes = [(n, z.read(n)) for n in vgd.dex_entry_names(z.namelist())]
        guard_dex = next(d for n, d in dexes if b"OutputGuard" in d)
        _zip(tmp / "d.apk", dexes + [("classes%d.dex" % (len(dexes) + 1), guard_dex)])
        with self.assertRaisesRegex(ValueError, "more than one dex"):
            vgd.dex_classes(tmp / "d.apk", str(DEXDUMP))
        _zip(tmp / "e.apk", [("classes.dex", guard_dex)] + [("classes%d.dex" % (i + 2), d) for i, (n, d) in enumerate(dexes)])
        with self.assertRaisesRegex(ValueError, "more than one dex"):
            vgd.dex_classes(tmp / "e.apk", str(DEXDUMP))


HDR = "Class #0            -\n  Class descriptor  : '%s'\n" % G
BASE = 0x100


def meth(base=BASE, name="check"):
    return "%06x:                                        |[%06x] %s.%s:(Ljava/lang/String;)Z\n" % (base, base, G, name)


def insn(pos, hexs, text, base=BASE, owidth=6, pwidth=4):
    return "%0*x: %-38s|%0*x: %s\n" % (owidth, base + 16 + 2 * pos, hexs, pwidth, pos, text)


class ShaiR9F3StructuredTest(unittest.TestCase):
    def one(self, body, dex=None):
        return vgd._split(HDR + body, dex)[G]

    def test_string_operands_kept(self):
        a = meth() + insn(0, "1a03 d335", 'const-string v3, "https?://\\S+" // string@35d3')
        b = meth() + insn(0, "1a03 d335", 'const-string v3, "https?://\\S+(in disabled)" // string@35d3')
        c = meth() + insn(0, "1a03 d335", 'const-string v3, "a // string@0 x" // string@35d3')
        d = meth() + insn(0, "1a03 d335", 'const-string v3, "a x" // string@35d3')
        self.assertNotEqual(self.one(a), self.one(b))
        self.assertNotEqual(self.one(c), self.one(d))
        self.assertIn("(in disabled)", self.one(b))

    def test_layout_only_normalised(self):
        a = meth(0x100) + insn(0, "1a03 d335", 'const-string v3, "x" // string@35d3', base=0x100)
        b = meth(0x900) + insn(0, "1a03 0100", 'const-string v3, "x" // string@0001', base=0x900)
        src_a, src_b = "  source_file_idx   : 1234 (OutputGuard.kt)\n", "  source_file_idx   : 9 (OutputGuard.kt)\n"
        self.assertEqual(self.one(a + src_a), self.one(b + src_b))
        self.assertNotEqual(self.one(src_a), self.one(src_a.replace("OutputGuard.kt", "Other.kt")))
        jump_a = meth() + insn(2, "3803 0400", "if-eqz v3, 0006 // +0004")
        jump_b = meth() + insn(2, "3803 0500", "if-eqz v3, 0007 // +0005")
        self.assertNotEqual(self.one(jump_a), self.one(jump_b))

    def test_payloads_compared_in_full(self):
        pos = 0x36
        off = BASE + 16 + 2 * pos
        line = meth() + insn(pos, "0001 0300 0100 0000 1900 0000 1100 ...", "packed-switch-data (10 units)")
        dex1 = bytearray(off + 64)
        dex1[off:off + 20] = bytes.fromhex("0001030001000000190000001100000022000000")
        dex2 = bytearray(dex1)
        dex2[off + 18] ^= 1   # beyond what dexdump shows
        self.assertNotEqual(self.one(line, bytes(dex1)), self.one(line, bytes(dex2)))
        arr = meth() + insn(pos, "0003 0100 0400 0000 ...", "array-data (6 units)")
        dex3 = bytearray(dex1)
        dex3[off:off + 12] = bytes.fromhex("0003010004000000aabbccdd")
        dex4 = bytearray(dex3)
        dex4[off + 10] ^= 0xff
        self.assertNotEqual(self.one(arr, bytes(dex3)), self.one(arr, bytes(dex4)))
        with self.assertRaisesRegex(ValueError, "without dex bytes"):
            self.one(line)
        with self.assertRaisesRegex(ValueError, "outside the dex"):
            self.one(line, bytes(off + 4))

    @unittest.skipUnless(OPT_IN, "opt-in (SHARED_GUARD_GRADLE_TESTS=1): needs the built voice APK and dexdump")
    def test_real_payloads_read(self):
        self.assertTrue(APK.is_file() and DEXDUMP.is_file(), "build the voice APK first")
        found = vgd.dex_classes(APK, str(DEXDUMP))
        self.assertTrue(any("-switch-data units=" in t for t in found.values()))
        self.assertTrue(any(k.startswith(vgd.GUARD_PREFIXES) for k in found))
        self.assertIn(SCL, vgd.support_classes(found))


def _dump(classes):
    return "".join("Class #%d            -\n  Class descriptor  : '%s'\n  %s\n" % (i, k, v) for i, (k, v) in enumerate(sorted(classes.items())))


class CompareTest(unittest.TestCase):
    """Jupiter, round 9 F2: run the comparison itself (differing, missing, extra, empty reference, failed reference build,
    only classes.dex read)."""

    def setUp(self):
        self.tmp = tmp = pathlib.Path(tempfile.mkdtemp(prefix="r10_vgd_"))
        self.addCleanup(shutil.rmtree, tmp)
        pr, tr = tmp / "pr", tmp / "trusted"
        for repo, files in ((pr, {**{vgd.CANON + f: "guard " + f for f in vgd.GUARD}, vgd.VOICE_MAIN + "/java/org/tuuwanasavi/synthshai/ReplyGate.kt": "rg", vgd.SUPPORT[0]: "pr codec"}),
                            (tr, {vgd.SUPPORT[0]: "codec"})):
            for rel, body in files.items():
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text(body)
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            subprocess.run("git init -q && git add -A && git commit -qm x", shell=True, cwd=repo, env=env, check=True)
        self.pr, self.tr = pr, tr
        self.dd = tmp / "dd"
        self.dd.write_text(STUB_DEXDUMP)
        self.dd.chmod(0o755)
        self.gradle = tmp / "gradle"
        self.gradle.write_text("#!/usr/bin/env python3\nimport os, pathlib, sys, zipfile\n"
                               "if os.environ.get('FAKE_FAIL'): sys.exit(1)\n"
                               "whole = any(pathlib.Path('app/src/main').rglob('ReplyGate.kt'))\n"
                               "src = os.environ['FAKE_WHOLE' if whole else 'FAKE_GUARD']\n"
                               "pathlib.Path('app/build/outputs/apk/debug').mkdir(parents=True)\n"
                               "with zipfile.ZipFile('app/build/outputs/apk/debug/app-debug.apk', 'w') as z:\n"
                               "    for i, part in enumerate(open(src).read().split('@@@')):\n"
                               "        head = bytearray(0x70); head[0:8] = b'dex\\n035\\0'\n"
                               "        head[0x60:0x64] = part.count('Class #').to_bytes(4, 'little')\n"
                               "        z.writestr('classes.dex' if i == 0 else 'classes%d.dex' % (i + 1), bytes(head) + part.encode())\n")
        self.gradle.chmod(0o755)
        self.honest = {G: "HOLD uses " + SCL, G[:-1] + "$Rule;": "R", SCL: "line", RG: "gate"}
        self.guard_only = {k: v for k, v in self.honest.items() if k != RG}

    def run_case(self, apk_parts, whole=None, guard=None, fail=False):
        for name, val in (("whole", whole or [self.honest]), ("guard", guard or [self.guard_only])):
            (self.tmp / name).write_text("@@@".join(_dump(c) for c in val))
        _zip(self.tmp / "app.apk", [("classes.dex" if i == 0 else "classes%d.dex" % (i + 1), fake_dex(_dump(c), len(c))) for i, c in enumerate(apk_parts)])
        env = {"FAKE_WHOLE": str(self.tmp / "whole"), "FAKE_GUARD": str(self.tmp / "guard")}
        if fail:
            env["FAKE_FAIL"] = "1"
        old = dict(os.environ)
        os.environ.update(env)
        try:
            return vgd.problems(self.pr, self.tmp / "app.apk", str(self.gradle), str(self.dd), self.tr)
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_honest_passes(self):
        self.assertEqual(self.run_case([self.honest]), [])
        self.assertEqual(self.run_case([{G: self.honest[G]}, {k: v for k, v in self.honest.items() if k != G}]), [])

    def test_differing_missing_extra(self):
        self.assertTrue(any("ReplyGate" in p and "differs" in p for p in self.run_case([dict(self.honest, **{RG: "fork"})])))
        self.assertTrue(any("lacks" in p for p in self.run_case([{k: v for k, v in self.honest.items() if k != RG}])))
        self.assertTrue(any("do not make" in p for p in self.run_case([dict(self.honest, **{"LX;": "x"})])))

    def test_extra_class_in_a_later_dex(self):
        self.assertTrue(self.run_case([self.honest, {"LX;": "x"}]))
        self.assertTrue(any("ReplyGate" in p for p in self.run_case([{k: v for k, v in self.honest.items() if k != RG}, {RG: "fork"}])))

    def test_empty_reference_fails(self):
        self.assertTrue(self.run_case([self.honest], whole=[{}]))
        self.assertTrue(self.run_case([self.honest], guard=[{}]))
        self.assertTrue(self.run_case([{}], whole=[{}], guard=[{}]))

    def test_reference_build_failure_fails(self):
        self.assertTrue(any("reference build failed" in p for p in self.run_case([self.honest], fail=True)))

    def test_trusted_guard_reference(self):
        # SHAI R9-F2 shape: guard and support identical between app and whole build, but not the trusted build
        changed = dict(self.honest, **{G: "ALLOW uses " + SCL})
        found = self.run_case([changed], whole=[changed])
        self.assertTrue(any("trusted guard reference" in p and "OutputGuard" in p for p in found), found)
        found = self.run_case([dict(self.honest, **{SCL: "pr line"})], whole=[dict(self.honest, **{SCL: "pr line"})])
        self.assertTrue(any("trusted guard reference" in p and "StoredChatLine" in p for p in found), found)

    def test_trusted_support_read_from_trusted_repo(self):
        shutil.rmtree(self.tr / ".git")
        self.assertTrue(any("trusted support" in p for p in self.run_case([self.honest])))


GRADLE = os.environ.get("SHARED_GUARD_GRADLE_TESTS") == "1"
CODEC = ROOT / vgd.SUPPORT[0]


@unittest.skipUnless(GRADLE and DEXDUMP.is_file(), "set SHARED_GUARD_GRADLE_TESTS=1 (real Gradle, slow)")
class ShaiCodecMutationTest(unittest.TestCase):
    """SHAI (ChatGPT), round 9 F2: a same-package String.lowercase(Locale) extension in ChatHistoryCodec.kt changes what
    OutputGuard resolves. The PR-built guard classes then differ from the trusted guard reference, so guard-dex fails."""

    def build(self, codec):
        gradle = os.environ.get("SHARED_GUARD_GRADLE", "/workspace/voiceguard-r10/gradle_offline.sh")
        files = {"java/%s/%s" % (vgd.PKG, f): (ROOT / vgd.CANON / f).read_bytes() for f in vgd.GUARD}
        files["java/%s/ChatHistoryCodec.kt" % vgd.PKG] = codec
        with tempfile.TemporaryDirectory() as tmp:
            return vgd._build(tmp, "case", files, gradle, str(DEXDUMP))

    def test_codec_only_mutation_fails(self):
        honest = CODEC.read_bytes()
        trusted = self.build(honest)
        locked = vgd.support_classes(trusted)
        self.assertIn(SCL, locked)
        self.assertEqual(vgd.compare(trusted, self.build(honest), "t", locked), [])
        evil = honest + b"\ninternal fun String.lowercase(locale: java.util.Locale): String = \"\"\n"
        found = vgd.compare(trusted, self.build(evil), "trusted guard reference", locked)
        self.assertTrue(any("OutputGuard" in p for p in found), found)


if __name__ == "__main__":
    unittest.main()
