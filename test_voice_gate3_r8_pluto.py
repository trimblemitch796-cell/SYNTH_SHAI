"""Pluto (Grok Bot), gate 3 round 8, FAULT 1: the guard-dex job (a separate job that runs no PR code) must stay in the
voice workflow unchanged, and its dexdump comparison must ignore layout but see any code change."""
import importlib.util, pathlib, shutil, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "android-app/tools"))
import offline_trust_checks as otc

spec = importlib.util.spec_from_file_location("vgd", ROOT / "tools/gradle/verify_guard_dex.py")
vgd = importlib.util.module_from_spec(spec); spec.loader.exec_module(vgd)
WF = ".github/workflows/android-voice-confirm.yml"
REAL = (ROOT / WF).read_text(encoding="utf-8")
MARK = "\n  # Pluto (Grok Bot), gate 3 round 8, FAULT 1"


class GuardDexJobTest(unittest.TestCase):
    def check(self, text):
        tmp = pathlib.Path(tempfile.mkdtemp())
        try:
            (tmp / ".github/workflows").mkdir(parents=True)
            (tmp / WF).write_text(text, encoding="utf-8")
            (tmp / "tools/gradle").mkdir(parents=True)
            for f in ("shared-guard-assert.init.gradle", "verify_shared_guard_build.py"):
                shutil.copy(ROOT / "tools/gradle" / f, tmp / "tools/gradle" / f)
            return otc.voice_ci_assert_problems(tmp)
        finally:
            shutil.rmtree(tmp)

    def test_real_workflow_passes(self):
        self.assertEqual(self.check(REAL), [])

    def test_job_present_last_and_unchanged(self):
        cut = REAL[:REAL.index(MARK) + 1]
        self.assertTrue(any("no guard-dex job" in p for p in self.check(cut)))
        for old, new in (("--artifact apk", "--artifact apk || true"),
                         ("          cache-disabled: true\n", ""),
                         ("python3 trusted/tools", "python3 pr/tools"),
                         ("    needs: debug-apk\n", "    needs: debug-apk\n    if: false\n"),
                         ("          path: trusted\n", "          path: trusted\n          ref: x\n")):
            self.assertIn(old, REAL)
            self.assertTrue(any("not the reviewed text" in p for p in self.check(REAL.replace(old, new, 1))), old)
        self.assertTrue(any("not the reviewed text" in p for p in self.check(REAL + "\n  extra:\n    runs-on: x\n    steps:\n      - run: true\n")))

    def test_template_and_tool_exist(self):
        for rel in ("settings.gradle.kts", "build.gradle.kts", "gradle.properties", "app/build.gradle.kts",
                    "app/src/main/AndroidManifest.xml"):
            self.assertTrue((ROOT / "tools/gradle/guard-ref" / rel).is_file(), rel)
        self.assertIn('version "8.7.3"', (ROOT / "tools/gradle/guard-ref/build.gradle.kts").read_text(encoding="utf-8"))
        self.assertIn("minSdk = 26", (ROOT / "tools/gradle/guard-ref/app/build.gradle.kts").read_text(encoding="utf-8"))


DUMP = """Class #0            -
  Class descriptor  : 'Lorg/tuuwanasavi/synthshai/OutputGuard;'
  source_file_idx   : %d (OutputGuard.kt)
      code          -
      insns size    : 4 16-bit code units
%06x:                                        |[%06x] org.tuuwanasavi.synthshai.OutputGuard.f:()V
%06x: 1a00 %04x                              |0000: const-string v0, "%s" // string@%04x
%06x: 0e00                                   |0002: return-void
"""


class DexNormaliserTest(unittest.TestCase):
    def dump(self, base, idx, s):
        return DUMP % (idx, base, base, base + 16, idx, s, idx, base + 20)

    def test_layout_is_ignored_code_is_not(self):
        a = vgd._split(self.dump(0x1000, 0x12, "HOLD"))
        b = vgd._split(self.dump(0x9000, 0x7a, "HOLD"))
        c = vgd._split(self.dump(0x1000, 0x12, "OPEN"))
        k = "Lorg/tuuwanasavi/synthshai/OutputGuard;"
        self.assertEqual(a[k], b[k])
        self.assertNotEqual(a[k], c[k])


class AllClassesTest(unittest.TestCase):
    """Pluto, gate 3 round 9, FAULT 1: every class is compared, and a second copy of a class fails."""

    def test_every_class_compared_not_only_the_guard(self):
        src = (ROOT / "tools/gradle/verify_guard_dex.py").read_text(encoding="utf-8")
        self.assertNotIn("k.startswith(PREFIXES)", src)
        self.assertIn('("java", "res")', src)

    def test_duplicate_class_in_one_dump_fails(self):
        d = DexNormaliserTest()
        with self.assertRaises(ValueError):
            vgd._split(d.dump(0x1000, 0x12, "HOLD") + d.dump(0x2000, 0x12, "OPEN"))

    def test_duplicate_class_across_dex_files_fails(self):
        import zipfile
        HEAD = b"dex\n035\0" + bytes(0x58) + (1).to_bytes(4, "little") + bytes(0x0c)   # class_defs_size = 1 (R11, Hope)
        tmp = pathlib.Path(tempfile.mkdtemp())
        try:
            apk = tmp / "a.apk"
            with zipfile.ZipFile(apk, "w") as z:
                z.writestr("classes.dex", HEAD + b"OPEN")
                z.writestr("classes2.dex", HEAD + b"HOLD")
            fake = tmp / "dexdump.py"
            fake.write_text("import sys\nk = open(sys.argv[2], 'rb').read()[0x70:].decode()\n"
                            "print(\"Class #0            -\\n  Class descriptor  : 'Lorg/tuuwanasavi/synthshai/ReplyGate;'\\n  \" + k)\n")
            wrapper = tmp / "dexdump"
            wrapper.write_text("#!/bin/sh\nexec %s %s \"$@\"\n" % (sys.executable, fake))
            wrapper.chmod(0o755)
            with self.assertRaisesRegex(ValueError, "more than one dex"):
                vgd.dex_classes(apk, str(wrapper))
            with zipfile.ZipFile(apk, "w") as z:
                z.writestr("classes.dex", HEAD + b"OPEN")
            self.assertEqual(list(vgd.dex_classes(apk, str(wrapper))), ["Lorg/tuuwanasavi/synthshai/ReplyGate;"])
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
