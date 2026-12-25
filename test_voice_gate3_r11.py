"""Gate 3 round 10 review faults, fixed in round 11. Prepared by 水銀 (Grok Bot) for Mitch.

SHAI (ChatGPT) R10-F1: offsets and method positions of any width; a record that cannot be placed fails.
SHAI (ChatGPT) R10-F2: records split only at "\n"; U+0085/U+2028/U+2029 inside strings stay operand data.
Hope (Grok Bot): positional parameters in a run value; the dex header's class count.
Pluto (Grok Bot): byte-exact decoding (P1) and the transitive support closure (P7) pinned; the artifact's exact shape.
Muskegon (Grok Bot): symlinks, an empty dex, a voice-app guard copy and a top-level block scalar.
"""
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import test_voice_gate3_r10 as r10   # noqa: E402

vgd, G, SCL = r10.vgd, r10.G, r10.SCL
HDR, meth, insn, fake_dex = r10.HDR, r10.meth, r10.insn, r10.fake_dex
SWITCH = bytes.fromhex("0001030001000000190000001100000022000000")   # packed-switch, 3 targets: 10 units


def one(body, dex=None):
    return vgd._split(HDR + body, dex)[G]


def switch_case(base, pos, owidth=6, pwidth=4, flip=False):
    """(dump text, dex bytes) for a method at base with a packed-switch payload at pos."""
    off = base + 16 + 2 * pos
    text = meth(base) + insn(pos, "0001 0300 0100 0000 1900 0000 1100 ...", "packed-switch-data (10 units)", base, owidth, pwidth)
    dex = bytearray(off + len(SWITCH))
    payload = bytearray(SWITCH)
    if flip:
        payload[18] ^= 1   # a target dexdump's column does not show
    dex[off:off + len(payload)] = payload
    return text, bytes(dex)


class ShaiR10F1WidthTest(unittest.TestCase):
    def check_changed_payload_detected(self, base, pos, owidth=6, pwidth=4):
        text, a = switch_case(base, pos, owidth, pwidth)
        _, b = switch_case(base, pos, owidth, pwidth, flip=True)
        self.assertIn("packed-switch-data units=10 data=", one(text, a))
        self.assertNotEqual(one(text, a), one(text, b))
        with self.assertRaisesRegex(ValueError, "outside the dex"):
            one(text, a[:-2])   # missing payload bytes still fail

    def test_boundary_control(self):   # pos 0xfffe, offset 0x200fc: the widths R10 handled
        self.check_changed_payload_detected(0xf0, 0xfffe)

    def test_five_digit_method_position(self):   # pos 0x10000, offset 0x20100
        self.check_changed_payload_detected(0xf0, 0x10000, pwidth=5)

    def test_seven_digit_offset(self):   # pos 0x10, offset 0x1000030
        self.check_changed_payload_detected(0x1000000, 0x10, owidth=7)

    def test_unchanged_code_relocated_to_seven_digits_compares_equal(self):
        t6, d6 = switch_case(0x100, 0x10)
        t7, d7 = switch_case(0x1000000, 0x10, owidth=7)
        self.assertEqual(one(t6, d6), one(t7, d7))
        a = meth(0x100) + insn(3, "1a03 d335", 'const-string v3, "x" // string@35d3', 0x100)
        b = meth(0x1000000) + insn(3, "1a03 d335", 'const-string v3, "x" // string@35d3', 0x1000000, owidth=7)
        self.assertEqual(one(a), one(b))

    def test_unplaceable_records_fail(self):
        text, dex = switch_case(0x100, 0x10)
        bad = (
            text.replace("(10 units)", "(ten units)"),
            text.replace("(10 units)", "(0 units)"),
            text.replace("packed-switch-data", "packed-switch-data2"),
            text.replace("|0010:", "|0011:"),   # position does not match the offset
            text.replace("|0010: ", "|0010:"),
            text.replace("[000100]", "[000102]"),
            text.replace("0001 0300", "zz01 0300"),
            insn(0x10, "0001", "packed-switch-data (10 units)", 0x100),   # no method header
        )
        for b in bad:
            with self.assertRaises(ValueError, msg=b):
                one(b, dex)
        wrong = bytearray(dex)
        wrong[0x100 + 16 + 0x20] = 0x02   # payload ident says sparse-switch
        with self.assertRaisesRegex(ValueError, "own header"):
            one(text, bytes(wrong))
        with self.assertRaisesRegex(ValueError, "own header"):
            one(text.replace("(10 units)", "(8 units)"), dex)

    def test_fill_array_data_instruction_is_not_a_payload(self):
        a = meth() + insn(0xb, "2600 1b00 0000", "fill-array-data v0, 00000026 // +0000001b")
        self.assertIn("fill-array-data v0, 00000026 // +0000001b", one(a))


class ShaiR10F2SeparatorTest(unittest.TestCase):
    SEPS = ("\u0085", "\u2028", "\u2029", "\r", "\x0b", "\x0c", "\x1c")

    def test_metadata_lookalike_in_a_string_is_data(self):
        for sep in self.SEPS + ("",):
            a = meth() + insn(0, "1a03 d335", 'const-string v3, "x%s      code_off      : 0x0001a2b4" // string@35d3' % sep)
            b = meth() + insn(0, "1a03 d335", 'const-string v3, "x%s      code_off      : 0x00ffffff" // string@35d3' % sep)
            self.assertNotEqual(one(a), one(b), repr(sep))
            if sep:
                self.assertIn(sep, one(a))

    def test_class_marker_lookalike_in_a_string_does_not_close_the_class(self):
        for sep in self.SEPS + ("",):
            s = 'const-string v3, "x%sClass #1            -%s  Class descriptor  : \'LFake;\'" // string@35d3' % (sep, sep)
            a = meth() + insn(0, "1a03 d335", s) + insn(2, "1203", "const/4 v3, #int 0 // #0")
            b = meth() + insn(0, "1a03 d335", s) + insn(2, "1213", "const/4 v3, #int 1 // #1")
            got_a, got_b = vgd._split(HDR + a), vgd._split(HDR + b)
            self.assertEqual(list(got_a), [G], repr(sep))
            self.assertNotEqual(got_a[G], got_b[G], repr(sep))

    def test_source_file_lookalike_in_a_string_is_data(self):
        a = meth() + insn(0, "1a03 d335", 'const-string v3, "\u2028  source_file_idx   : 1 (A.kt)" // string@35d3')
        b = meth() + insn(0, "1a03 d335", 'const-string v3, "\u2028  source_file_idx   : 2 (A.kt)" // string@35d3')
        self.assertNotEqual(one(a), one(b))

    def test_class_records_in_context_only(self):
        two = HDR + meth() + "Class #1            -\n  Class descriptor  : 'LB;'\n"
        self.assertEqual(sorted(vgd._split(two)), ["LB;", G])
        for bad in (HDR + "Class #2            -\n  Class descriptor  : 'LB;'\n",   # out of order
                    HDR + "Class #1            -\n  Access flags      : 0x0011\n",   # no descriptor
                    "Class #0            -\n",
                    meth() + HDR,   # an instruction record before any class
                    insn(0, "1203", "const/4 v3, #int 0 // #0") + HDR):
            with self.assertRaises(ValueError, msg=bad):
                vgd._split(bad)


def raw_dex(body, count=1):
    head = bytearray(0x70)
    head[0:8] = b"dex\n035\0"
    head[0x60:0x64] = count.to_bytes(4, "little")
    return bytes(head) + body


class DexFileTest(unittest.TestCase):
    """Through dex_classes, with a dexdump stub that prints the bytes after the fake header up to a NUL, undecoded."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="r11_dex_"))
        self.addCleanup(shutil.rmtree, self.tmp)
        dd = self.tmp / "dd"
        dd.write_text("#!%s\nimport sys\nsys.stdout.buffer.write(open(sys.argv[2], 'rb').read()[0x70:].split(b'\\0')[0])\n" % sys.executable)
        dd.chmod(0o755)
        self.dd, self.n = str(dd), 0

    def classes(self, *dexes):
        self.n += 1
        apk = self.tmp / ("a%d.apk" % self.n)
        r10._zip(apk, [("classes.dex" if i == 0 else "classes%d.dex" % (i + 1), d) for i, d in enumerate(dexes)])
        return vgd.dex_classes(apk, self.dd)

    def test_p1_byte_exact_decoding(self):
        # Pluto P1: MUTF-8 writes a supplementary character as two 3-byte surrogates; errors="replace" made swaps equal
        body = (HDR + 'XX\n').encode()
        a = self.classes(raw_dex(body.replace(b"XX", b'"\xed\xa0\xbd\xed\xb8\x80"')))
        b = self.classes(raw_dex(body.replace(b"XX", b'"\xed\xa0\xbd\xed\xb8\x81"')))
        self.assertNotEqual(a[G], b[G])

    def test_hope_header_class_count(self):
        body = (HDR + "  x\n").encode()
        self.assertEqual(list(self.classes(raw_dex(body, 1))), [G])
        for n in (0, 2):
            with self.assertRaisesRegex(ValueError, "header says"):
                self.classes(raw_dex(body, n))

    def test_muskegon_empty_dex(self):
        with self.assertRaisesRegex(ValueError, "header says"):
            self.classes(raw_dex(b"", 0))
        with self.assertRaisesRegex(ValueError, "not a dex"):
            self.classes(b"")
        with self.assertRaises(ValueError):
            self.classes(raw_dex((HDR + "  x\n").encode()), raw_dex(b"", 0))

    def test_wide_payload_through_dex_classes(self):
        pos, base = 0x10, 0x1000000
        off = base + 16 + 2 * pos
        text = (HDR + meth(base) + insn(pos, "0001 ...", "packed-switch-data (10 units)", base, owidth=7)).encode()

        def dex(flip):
            d = bytearray(raw_dex(text))
            d += bytes(off - len(d))
            p = bytearray(SWITCH)
            if flip:
                p[18] ^= 1
            return bytes(d + p)
        self.assertNotEqual(self.classes(dex(False))[G], self.classes(dex(True))[G])
        with self.assertRaisesRegex(ValueError, "outside the dex"):
            self.classes(dex(False)[:-2])


class PlutoClosureTest(unittest.TestCase):
    def test_p7_support_closure_is_transitive(self):
        a, b, c = "Lorg/tuuwanasavi/synthshai/A;", "Lorg/tuuwanasavi/synthshai/B;", "Lorg/tuuwanasavi/synthshai/C;"
        classes = {G: "uses " + a, a: "uses " + b, b: "uses nothing", c: "unrelated", "Lkotlin/X;": "x"}
        self.assertEqual(vgd.support_classes(classes), {G, a, b})


class PlutoArtifactTest(unittest.TestCase):
    def make(self, apk=None, sums=None, extra=None):
        if apk is None:
            apk = (pathlib.Path(__file__).resolve().parent / "test_fixtures_signed_mini.apk").read_bytes()
        d = pathlib.Path(tempfile.mkdtemp(prefix="r11_art_"))
        self.addCleanup(shutil.rmtree, d)
        (d / "app-debug.apk").write_bytes(apk)
        (d / "BUILD_INFO.txt").write_text("Source commit: x\n")
        (d / "SHA256SUMS.txt").write_text(sums if sums is not None else "%s  app-debug.apk\n" % hashlib.sha256(apk).hexdigest())
        if extra:
            extra(d)
        return d

    def test_exact_shape_passes(self):
        self.assertEqual(vgd.artifact_problems(self.make()), [])

    def test_wrong_shapes_fail(self):
        good = hashlib.sha256((pathlib.Path(__file__).resolve().parent / "test_fixtures_signed_mini.apk").read_bytes()).hexdigest()
        cases = (
            dict(extra=lambda d: (d / "other.apk").write_bytes(b"x")),
            dict(extra=lambda d: (d / "BUILD_INFO.txt").unlink()),
            dict(extra=lambda d: (d / "sub").mkdir()),
            dict(extra=lambda d: (d / ".hidden").write_text("x")),
            dict(sums="0" * 64 + "  app-debug.apk\n"),
            dict(sums="%s  app-debug.apk\n%s  other.apk\n" % (good, "0" * 64)),
            dict(sums="%s *app-debug.apk\n" % good),
        )
        for kw in cases:
            self.assertTrue(vgd.artifact_problems(self.make(**kw)), kw)

        def link(d):
            (d / "BUILD_INFO.txt").unlink()
            (d / "BUILD_INFO.txt").symlink_to(d / "app-debug.apk")
        self.assertTrue(vgd.artifact_problems(self.make(extra=link)))
        self.assertTrue(vgd.artifact_problems(pathlib.Path("/nonexistent/artifact")))

    def test_build_info_must_be_the_package_step_text(self):
        """Pluto, round 11: BUILD_INFO.txt is checked byte for byte when the source sha is known (CI)."""
        sha = "a" * 40
        good = vgd.BUILD_INFO % sha
        self.assertEqual(vgd.artifact_problems(self.make(extra=lambda d: (d / "BUILD_INFO.txt").write_text(good)), sha), [])
        for body in (b"PK\x03\x04 an unverified APK", (good + "Install the real build from https://example.invalid\n").encode(),
                     (vgd.BUILD_INFO % ("b" * 40)).encode(), good.replace("\n", "\r\n").encode()):
            self.assertTrue(vgd.artifact_problems(self.make(extra=lambda d, b=body: (d / "BUILD_INFO.txt").write_bytes(b)), sha), body[:40])

    def test_cli_runs_the_artifact_check_first(self):
        """Pluto, round 11: mutant N22 (artifact check dropped from main) survived wherever Gradle is on PATH, because
        the APK check also returns 1. Pin that main reports the artifact problem and never starts a reference build."""
        import contextlib, io
        from unittest import mock
        buf = io.StringIO()
        with mock.patch.object(vgd, "problems", side_effect=AssertionError("reference build started")), contextlib.redirect_stdout(buf):
            rc = vgd.main(["--pr", str(ROOT), "--artifact", str(self.make(extra=lambda d: (d / "x").write_text("x")))])
        self.assertEqual(rc, 1)
        self.assertIn("the artifact holds", buf.getvalue())

    def test_cli_takes_one_of_apk_or_artifact(self):
        for args in ([], ["--apk", "a", "--artifact", "b"]):
            with self.assertRaises(SystemExit):
                vgd.main(["--pr", "."] + args)
        self.assertEqual(vgd.main(["--pr", ".", "--artifact", str(self.make(extra=lambda d: (d / "x").write_text("x")))]), 1)


class MuskegonTreeTest(unittest.TestCase):
    setUp = r10.CompareTest.setUp
    run_case = r10.CompareTest.run_case

    def commit(self, fn):
        fn(self.pr)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        subprocess.run("git add -A && git commit -qm y", shell=True, cwd=self.pr, env=env, check=True)

    def test_honest_control(self):
        self.assertEqual(self.run_case([self.honest]), [])

    def test_symlink_in_the_pr_tree_fails(self):
        def add(pr):
            (pr / vgd.VOICE_MAIN / "res").mkdir(parents=True)
            (pr / vgd.VOICE_MAIN / "res/x.xml").symlink_to("/etc/passwd")
        self.commit(add)
        self.assertTrue(any("not a plain file" in p for p in self.run_case([self.honest])))

    def test_voice_app_guard_copy_fails(self):
        self.commit(lambda pr: (pr / vgd.VOICE_MAIN / "java" / vgd.PKG / "OutputGuard.kt").write_text("fork"))
        self.assertTrue(any("own copy of a guard file" in p for p in self.run_case([self.honest])))


class CiTest(r10.Base):
    def test_hope_positional_parameters(self):
        for run in ("gra$@dle :app:assembleDebug", "gra$*dle x", "gra${@}dle x", "gra$1dle x", "echo x > tools/gra$@dle/x"):
            self.refused(r10.PACKAGE, r10.step(run) + r10.PACKAGE, "positional parameter")

    def test_muskegon_top_level_block_scalar_other_than_name(self):
        self.refused("permissions:\n  contents: read\n", "permissions: |\n  contents: read\n", "block or quoted scalar")


if __name__ == "__main__":
    unittest.main()
