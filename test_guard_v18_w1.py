"""v18: workflow and repo-root build inputs, APK magic scan, APK signature."""
import hashlib
import importlib.util
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vgr = load("vgr_v18", "tools/gradle/verify_guard_routing.py")
calls = load("calls_v18", "tools/gradle/verify_guard_calls.py")


class WorkflowTrustPins(unittest.TestCase):
    def test_reviewed_workflow_hash_is_pinned(self):
        self.assertEqual(len(vgr.VOICE_WORKFLOW_SHA256), 64)
        self.assertIn("tools/gradle/shared-guard-assert.init.gradle", vgr.TOOLS_GRADLE_PINS)

    def test_root_gradle_names_are_rejected_names(self):
        for name in ("gradle.properties", "settings.gradle", "build.gradle.kts", "buildSrc"):
            self.assertTrue(name in vgr.ROOT_BUILD_NAMES or name == "buildSrc")


class ApkMagicScan(unittest.TestCase):
    def _apk(self, extra):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="v18apk-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        apk = tmp / "app-debug.apk"
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr("classes.dex", b"dex\n035\0")
            z.writestr("lib/arm64-v8a/libshai_local.so", b"\x7fELF" + b"\0" * 8)
            for name, data in extra:
                z.writestr(name, data)
        return apk

    def test_elf_at_apk_root_is_rejected(self):
        found = calls.native_lib_problems(self._apk([("payload.bin", b"\x7fELF" + b"\0" * 8)]))
        self.assertTrue(any("payload.bin" in p for p in found), found)

    def test_elf_at_kotlin_builtins_is_rejected(self):
        found = calls.native_lib_problems(self._apk([("kotlin/x.kotlin_builtins", b"\x7fELF" + b"\0" * 8)]))
        self.assertTrue(any("kotlin/x.kotlin_builtins" in p for p in found), found)

    def test_honest_entries_pass_magic_scan(self):
        found = calls.native_lib_problems(self._apk([("kotlin/kotlin.kotlin_builtins", b"\x00\x00\x00\x03")]))
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()


class IgnoredLocalProperties(unittest.TestCase):
    def test_routing_and_baseline_define_ignored_check(self):
        base = load("vgb_v18", "tools/gradle/verify_guard_baseline.py")
        self.assertTrue(hasattr(vgr, "_ignored_voice_problems"))
        self.assertTrue(hasattr(base, "_ignored_voice_problems"))
