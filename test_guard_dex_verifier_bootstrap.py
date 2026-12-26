"""Bootstrap tests for tools/gradle/verify_guard_dex.py (the trusted guard-dex verifier from PR #169).

Written by Lil Sibling (Grok Bot) for Mitch. These run on main, where PR #169's own verifier tests
(test_voice_gate3_r8_pluto.py, r10, r12) cannot run because they need the voice workflow and app.
They use only the standard library, fake dexdump/gradle scripts and temporary git repositories:
no Android SDK, no Gradle, no network. They check that the verifier fails closed and that its
dex reader and comparisons keep their reviewed behaviour. They do not replace PR #169's tests.
"""
import hashlib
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
VERIFIER = ROOT / "tools/gradle/verify_guard_dex.py"
SUPPORT = "tools/gradle/guard-support/ChatHistoryCodec.kt"
VOICE_CODEC = "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt"
PINNED_SHA256 = "1aa861d8075a8221d2d895baecdc231a9abed5ed1172f0eacfcf9a272bb52809"
TEMPLATE_FILES = ("settings.gradle.kts", "build.gradle.kts", "gradle.properties", "app/build.gradle.kts",
                  "app/src/main/AndroidManifest.xml")

spec = importlib.util.spec_from_file_location("vgd_bootstrap", VERIFIER)
vgd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vgd)

GUARD_DESC = "Lorg/tuuwanasavi/synthshai/OutputGuard;"
REPLY_DESC = "Lorg/tuuwanasavi/synthshai/ReplyGate;"


def dex_header(class_count):
    return b"dex\n035\0" + bytes(0x58) + class_count.to_bytes(4, "little") + bytes(0x0C)


def make_apk(path, entries):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries:
            z.writestr(name, data)


def fake_dexdump(folder):
    """A dexdump stand-in: the dex payload after the 0x70-byte header is the dump text."""
    script = folder / "dexdump"
    script.write_text("#!/bin/sh\nexec %s -c 'import sys; sys.stdout.write(open(sys.argv[2], \"rb\").read()[0x70:].decode())' \"$@\"\n"
                      % sys.executable)
    script.chmod(0o755)
    return str(script)


def dump(desc, text="HOLD", base=0x1000, idx=0x12, number=0):
    return ("Class #%d            -\n  Class descriptor  : '%s'\n  source_file_idx   : %d (X.kt)\n"
            "%06x:                                        |[%06x] f:()V\n"
            "%06x: 1a00 %04x                              |0000: const-string v0, \"%s\" // string@%04x\n"
            "%06x: 0e00                                   |0002: return-void\n"
            % (number, desc, idx, base, base, base + 16, idx, text, idx, base + 20))


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


class BootstrapFilesTest(unittest.TestCase):
    def test_verifier_template_and_trusted_support_are_present(self):
        self.assertTrue(VERIFIER.is_file())
        for rel in TEMPLATE_FILES:
            self.assertTrue((ROOT / "tools/gradle/guard-ref" / rel).is_file(), rel)
        self.assertEqual(vgd.TEMPLATE, ROOT / "tools/gradle/guard-ref")
        self.assertEqual(vgd.TRUSTED, ROOT)
        tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--", SUPPORT], capture_output=True, text=True)
        if tracked.returncode == 0 and tracked.stdout.strip():
            self.assertEqual(tracked.stdout.strip(), SUPPORT)
        self.assertEqual(vgd.SUPPORT, (SUPPORT,))


class DexEntryNamesTest(unittest.TestCase):
    def test_art_order_is_accepted(self):
        self.assertEqual(vgd.dex_entry_names(["classes.dex", "classes2.dex", "classes3.dex", "res/a.dex"]),
                         ["classes.dex", "classes2.dex", "classes3.dex"])

    def test_bad_dex_names_are_refused(self):
        for names in ([], ["classes1.dex"], ["classes.dex", "classes3.dex"], ["classes.dex", "Classes2.dex"],
                      ["classes.dex", "classes02.dex"], ["classes.dex", "classes.dex"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                vgd.dex_entry_names(names)


class DexReaderTest(unittest.TestCase):
    def test_layout_is_ignored_but_code_is_not(self):
        a = vgd._split(dump(GUARD_DESC, base=0x1000, idx=0x12))
        b = vgd._split(dump(GUARD_DESC, base=0x9000, idx=0x7A))
        c = vgd._split(dump(GUARD_DESC, text="OPEN"))
        self.assertEqual(a[GUARD_DESC], b[GUARD_DESC])
        self.assertNotEqual(a[GUARD_DESC], c[GUARD_DESC])

    def test_duplicate_class_in_one_dex_fails(self):
        with self.assertRaises(ValueError):
            vgd._split(dump(GUARD_DESC) + dump(GUARD_DESC, text="OPEN", number=1))

    def test_class_in_two_dex_files_fails(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        try:
            apk = tmp / "a.apk"
            body = dex_header(1)
            make_apk(apk, [("classes.dex", body + dump(REPLY_DESC).encode()),
                           ("classes2.dex", body + dump(REPLY_DESC, text="OPEN").encode())])
            with self.assertRaisesRegex(ValueError, "more than one dex"):
                vgd.dex_classes(apk, fake_dexdump(tmp))
            make_apk(apk, [("classes.dex", body + dump(REPLY_DESC).encode())])
            self.assertEqual(list(vgd.dex_classes(apk, fake_dexdump(tmp))), [REPLY_DESC])
        finally:
            shutil.rmtree(tmp)

    def test_header_class_count_must_match(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        try:
            apk = tmp / "a.apk"
            make_apk(apk, [("classes.dex", dex_header(2) + dump(REPLY_DESC).encode())])
            with self.assertRaises(ValueError):
                vgd.dex_classes(apk, fake_dexdump(tmp))
        finally:
            shutil.rmtree(tmp)


class CompareTest(unittest.TestCase):
    def test_extra_missing_and_changed_classes_are_reported(self):
        want = {GUARD_DESC: "a", REPLY_DESC: "b"}
        self.assertEqual(vgd.compare(want, dict(want), "ref"), [])
        self.assertTrue(vgd.compare(want, {GUARD_DESC: "a", REPLY_DESC: "changed"}, "ref"))
        self.assertTrue(vgd.compare(want, {GUARD_DESC: "a"}, "ref"))
        self.assertTrue(vgd.compare(want, dict(want, **{"Lx;": "c"}), "ref"))

    def test_locked_keys_limit_the_guard_reference(self):
        want = {GUARD_DESC: "a", REPLY_DESC: "b"}
        got = {GUARD_DESC: "a", REPLY_DESC: "changed"}
        self.assertEqual(vgd.compare(want, got, "ref", {GUARD_DESC}), [])
        self.assertTrue(vgd.compare(want, got, "ref", {GUARD_DESC, REPLY_DESC}))

    def test_support_classes_are_followed_transitively(self):
        classes = {GUARD_DESC: "invoke L%s/ChatHistoryCodec;" % vgd.PKG,
                   "L%s/ChatHistoryCodec;" % vgd.PKG: "get Lother/Thing; L%s/StoredChatLine;" % vgd.PKG,
                   "L%s/StoredChatLine;" % vgd.PKG: "", "Lother/Thing;": "L%s/Unrelated;" % vgd.PKG}
        self.assertEqual(vgd.support_classes(classes),
                         {GUARD_DESC, "L%s/ChatHistoryCodec;" % vgd.PKG, "L%s/StoredChatLine;" % vgd.PKG})


class ArtifactTest(unittest.TestCase):
    SHA = "a" * 40

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.folder = self.tmp / "apk"
        self.folder.mkdir()
        data = (ROOT / "test_fixtures_signed_mini.apk").read_bytes()
        (self.folder / "app-debug.apk").write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        (self.folder / "SHA256SUMS.txt").write_text("%s  app-debug.apk\n" % digest)
        (self.folder / "BUILD_INFO.txt").write_text(vgd.BUILD_INFO % self.SHA)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_expected_artifact_passes(self):
        self.assertEqual(vgd.artifact_problems(self.folder, self.SHA), [])

    def test_extra_file_bad_sums_wrong_build_info_and_symlink_fail(self):
        (self.folder / "x").write_text("x")
        self.assertTrue(vgd.artifact_problems(self.folder, self.SHA))
        (self.folder / "x").unlink()
        (self.folder / "SHA256SUMS.txt").write_text("0" * 64 + "  app-debug.apk\n")
        self.assertTrue(vgd.artifact_problems(self.folder, self.SHA))
        self.setUp_sums()
        self.assertTrue(vgd.artifact_problems(self.folder, "b" * 40))
        link = self.tmp / "link"
        link.symlink_to(self.folder)
        self.assertTrue(vgd.artifact_problems(link, self.SHA))
        self.assertTrue(vgd.artifact_problems(self.tmp / "missing", self.SHA))

    def setUp_sums(self):
        digest = hashlib.sha256((self.folder / "app-debug.apk").read_bytes()).hexdigest()
        (self.folder / "SHA256SUMS.txt").write_text("%s  app-debug.apk\n" % digest)


class FakeBuildTest(unittest.TestCase):
    """problems() with a fake gradle that writes an APK whose classes come from the copied sources."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.pr = self.repo("pr", guard=True, voice=True)
        self.trusted = self.repo("trusted", guard=False, voice=False, support=True)
        self.gradle = self.tmp / "gradle"
        gradle_src = '#!/usr/bin/env python3\nimport os, pathlib, zipfile\nsrc = pathlib.Path(\'app/src/main\')\nnames = sorted(p.stem for p in src.rglob(\'*.kt\'))\nif os.environ.get(\'FAKE_NO_GUARD\'):\n    names = [n for n in names if n not in (\'OutputGuard\', \'VietnameseRules\', \'SynthCodeRegistry\')] or [\'Empty\']\nout = pathlib.Path(\'app/build/outputs/apk/debug\'); out.mkdir(parents=True, exist_ok=True)\ndump = \'\'.join("Class #%d            -\\n  Class descriptor  : \'LPKG/%s;\'\\n" % (i, n) for i, n in enumerate(names))\nhead = b\'dex\\n035\\0\' + bytes(0x58) + len(names).to_bytes(4, \'little\') + bytes(0x0c)\nzipfile.ZipFile(out / \'app-debug.apk\', \'w\').writestr(\'classes.dex\', head + dump.encode())\n'
        self.gradle.write_text(gradle_src.replace('LPKG/', 'L' + vgd.PKG + '/'))
        self.gradle.chmod(0o755)
        self.dexdump = fake_dexdump(self.tmp)
        self.apk = self.tmp / "shipped.apk"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def repo(self, name, guard, voice, support=False):
        repo = self.tmp / name
        pkg = repo / "android-app/app/src/main/java" / vgd.PKG
        pkg.mkdir(parents=True)
        if guard:
            for f in vgd.GUARD:
                (pkg / f).write_text("// %s\n" % f)
        vpkg = repo / vgd.VOICE_MAIN / "java" / vgd.PKG
        vpkg.mkdir(parents=True)
        if voice:
            (vpkg / "ReplyGate.kt").write_text("// reply\n")
        if voice:
            (vpkg / "ChatHistoryCodec.kt").write_text("// pr codec\n")
        if support:   # the trusted support is the pinned copy under tools/gradle/guard-support/
            pinned = repo / SUPPORT
            pinned.parent.mkdir(parents=True, exist_ok=True)
            pinned.write_text("// codec\n")
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "x", "--allow-empty")
        return repo

    def shipped(self, names):
        text = "".join("Class #%d            -\n  Class descriptor  : 'L%s/%s;'\n" % (i, vgd.PKG, n)
                       for i, n in enumerate(names))
        make_apk(self.apk, [("classes.dex", dex_header(len(names)) + text.encode())])

    def run_problems(self, trusted=None):
        return vgd.problems(self.pr, self.apk, str(self.gradle), dexdump=self.dexdump, trusted=trusted or self.trusted)

    def test_matching_apk_passes(self):
        self.shipped(["ChatHistoryCodec", "OutputGuard", "ReplyGate", "SynthCodeRegistry", "VietnameseRules"])
        self.assertEqual(self.run_problems(), [])

    def test_apk_with_an_extra_class_fails(self):
        self.shipped(["ChatHistoryCodec", "OutputGuard", "ReplyGate", "SynthCodeRegistry", "VietnameseRules", "Evil"])
        self.assertTrue(self.run_problems())

    def test_apk_missing_a_guard_class_fails(self):
        self.shipped(["ChatHistoryCodec", "ReplyGate", "SynthCodeRegistry", "VietnameseRules"])
        self.assertTrue(self.run_problems())

    def test_missing_trusted_support_fails_closed(self):
        self.shipped(["ChatHistoryCodec", "OutputGuard", "ReplyGate", "SynthCodeRegistry", "VietnameseRules"])
        bare = self.repo("bare", guard=False, voice=False)
        found = self.run_problems(trusted=bare)
        self.assertTrue(any("cannot read trusted support" in p for p in found), found)

    def test_reference_without_guard_classes_fails(self):
        self.shipped(["ChatHistoryCodec", "ReplyGate"])
        os.environ["FAKE_NO_GUARD"] = "1"
        try:
            found = self.run_problems()
        finally:
            del os.environ["FAKE_NO_GUARD"]
        self.assertTrue(any("no guard classes" in p for p in found), found)

    def test_support_only_at_old_voice_path_on_trusted_fails_closed(self):
        self.shipped(["ChatHistoryCodec", "OutputGuard", "ReplyGate", "SynthCodeRegistry", "VietnameseRules"])
        old = self.repo("old", guard=False, voice=True)
        found = self.run_problems(trusted=old)
        self.assertTrue(any("cannot read trusted support" in p for p in found), found)

    def test_pr_codec_is_not_used_as_trusted_support(self):
        # the PR fixture carries its own voice codec; with no pinned copy on trusted, verification must fail
        self.shipped(["ChatHistoryCodec", "OutputGuard", "ReplyGate", "SynthCodeRegistry", "VietnameseRules"])
        self.assertTrue((self.pr / VOICE_CODEC).is_file())
        bare = self.repo("bare2", guard=False, voice=False)
        self.assertTrue(any("cannot read trusted support" in p for p in self.run_problems(trusted=bare)))

    def test_support_destination_is_the_voice_codec_path(self):
        self.assertEqual(vgd.SUPPORT_DEST, ("java/%s/ChatHistoryCodec.kt" % vgd.PKG,))
        self.assertEqual(len(vgd.SUPPORT), len(vgd.SUPPORT_DEST))

    def test_missing_gradle_fails_closed(self):
        self.shipped(["ChatHistoryCodec", "OutputGuard", "ReplyGate", "SynthCodeRegistry", "VietnameseRules"])
        found = vgd.problems(self.pr, self.apk, str(self.tmp / "no-such-gradle"), dexdump=self.dexdump,
                             trusted=self.trusted)
        self.assertTrue(found)


class CommandLineTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(VERIFIER), *args], capture_output=True, text=True)

    def test_missing_artifact_fails_and_never_prints_ok(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        try:
            r = self.run_cli("--pr", str(ROOT), "--artifact", str(tmp / "missing"))
            self.assertEqual(r.returncode, 1)
            self.assertIn("GUARD-DEX VERIFY FAILED", r.stdout)
            self.assertNotIn("GUARD-DEX VERIFY OK", r.stdout)
        finally:
            shutil.rmtree(tmp)

    def test_apk_and_artifact_are_exclusive(self):
        self.assertEqual(self.run_cli("--pr", str(ROOT)).returncode, 2)
        self.assertEqual(self.run_cli("--pr", str(ROOT), "--apk", "a", "--artifact", "b").returncode, 2)


def _plain_file_bytes(path, root=ROOT):
    """Bytes of path if it is a plain file with no symlink on its path below root; otherwise None.

    root is the repository root being checked (SHAI F1: an alternate root must get its own ancestor walk)."""
    import stat
    path = pathlib.Path(path)
    root = pathlib.Path(root)
    try:
        probe = path
        while probe != root and root in probe.parents:
            if probe.is_symlink():
                return None
            probe = probe.parent
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        return path.read_bytes()
    except OSError:
        return None


def drift_problems(root):
    """Problems with the pinned guard-support copy. Returns (problems, voice_copy_present).

    Always: the pinned copy exists as a plain file (no symlink) and has the sha256 of PR #169's codec.
    When PR #169's android-voice-research copy exists: the two must be byte-identical, so changing one
    without the other fails. When android-voice-research exists but its codec is missing, not a plain
    file or a symlink, that fails too (fail closed). When android-voice-research is absent (before #169
    lands), only the pinned checks apply."""
    root = pathlib.Path(root)
    problems = []
    pinned = _plain_file_bytes(root / SUPPORT, root)
    if pinned is None:
        problems.append("the pinned guard support %s is missing or not a plain file" % SUPPORT)
    elif hashlib.sha256(pinned).hexdigest() != PINNED_SHA256:
        problems.append("the pinned guard support %s is not PR #169's ChatHistoryCodec.kt" % SUPPORT)
    voice_dir = root / "android-voice-research"
    present = voice_dir.exists() or voice_dir.is_symlink()
    if present:
        voice = _plain_file_bytes(root / VOICE_CODEC, root)
        if voice is None:
            problems.append("android-voice-research exists but %s is missing or not a plain file" % VOICE_CODEC)
        elif pinned is not None and voice != pinned:
            problems.append("%s and %s differ; update both copies together" % (SUPPORT, VOICE_CODEC))
    return problems, present


class GuardSupportDriftTest(unittest.TestCase):
    """Option C (Claude): the pinned support under tools/gradle/guard-support must stay PR #169's codec."""

    def test_pinned_copy_is_plain_and_matches_pr169(self):
        data = _plain_file_bytes(ROOT / SUPPORT, ROOT)
        self.assertIsNotNone(data, SUPPORT)
        self.assertEqual(hashlib.sha256(data).hexdigest(), PINNED_SHA256)

    def test_no_voice_folder_before_pr169_or_identical_copies_after(self):
        problems, present = drift_problems(ROOT)
        self.assertEqual(problems, [])
        if not present:
            self.skipTest("PR #169 is not on this branch: android-voice-research is absent, pinned copy checked above")

    def fixture(self, voice=None, pinned=True, voice_dir=True):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        real = (ROOT / SUPPORT).read_bytes()
        if pinned:
            (tmp / SUPPORT).parent.mkdir(parents=True)
            (tmp / SUPPORT).write_bytes(real)
        if voice_dir:
            (tmp / VOICE_CODEC).parent.mkdir(parents=True)
            if voice is not None:
                (tmp / VOICE_CODEC).write_bytes(voice)
        return tmp, real

    def test_fixture_identical_copies_pass(self):
        tmp, real = self.fixture()
        (tmp / VOICE_CODEC).write_bytes(real)
        self.assertEqual(drift_problems(tmp), ([], True))

    def test_fixture_changed_voice_copy_fails(self):
        tmp, real = self.fixture()
        (tmp / VOICE_CODEC).write_bytes(real + b"// drift\n")
        self.assertTrue(drift_problems(tmp)[0])

    def test_fixture_changed_pinned_copy_fails(self):
        tmp, real = self.fixture()
        (tmp / VOICE_CODEC).write_bytes(real)
        (tmp / SUPPORT).write_bytes(real + b"// drift\n")
        self.assertTrue(drift_problems(tmp)[0])

    def test_fixture_both_changed_alike_still_fails_the_pin(self):
        tmp, real = self.fixture()
        (tmp / VOICE_CODEC).write_bytes(real + b"// drift\n")
        (tmp / SUPPORT).write_bytes(real + b"// drift\n")
        self.assertTrue(drift_problems(tmp)[0])

    def test_fixture_missing_pinned_copy_fails(self):
        tmp, real = self.fixture(pinned=False)
        (tmp / VOICE_CODEC).write_bytes(real)
        self.assertTrue(drift_problems(tmp)[0])

    def test_fixture_voice_folder_without_codec_fails(self):
        tmp, real = self.fixture(voice=None)
        self.assertTrue(drift_problems(tmp)[0])

    def test_fixture_symlinked_copies_fail(self):
        tmp, real = self.fixture()
        (tmp / VOICE_CODEC).write_bytes(real)
        (tmp / VOICE_CODEC).unlink()
        (tmp / VOICE_CODEC).symlink_to(tmp / SUPPORT)
        self.assertTrue(drift_problems(tmp)[0])
        (tmp / VOICE_CODEC).unlink()
        (tmp / VOICE_CODEC).write_bytes(real)
        (tmp / SUPPORT).unlink()
        (tmp / SUPPORT).symlink_to(tmp / VOICE_CODEC)
        self.assertTrue(drift_problems(tmp)[0])

    def test_fixture_before_pr169_checks_only_the_pin(self):
        tmp, real = self.fixture(voice_dir=False)
        self.assertEqual(drift_problems(tmp), ([], False))
        (tmp / SUPPORT).write_bytes(real + b"x")
        self.assertTrue(drift_problems(tmp)[0])

    # SHAI F2: a symlinked parent or ancestor must fail even when the bytes reached through it are identical.
    PINNED_PARENT = "tools/gradle/guard-support"
    VOICE_ANCESTORS = ("android-voice-research",
                       "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai")

    def build_root(self, root, voice):
        real = (ROOT / SUPPORT).read_bytes()
        (root / SUPPORT).parent.mkdir(parents=True, exist_ok=True)
        (root / SUPPORT).write_bytes(real)
        if voice:
            (root / VOICE_CODEC).parent.mkdir(parents=True, exist_ok=True)
            (root / VOICE_CODEC).write_bytes(real)
        return real

    def replace_copied_dir_with_symlink(self, root, rel):
        """In a temp root only: move root/rel beside itself and symlink it there (identical bytes through the link).

        The move stays inside root, so it never crosses filesystems, and no real repository folder is touched."""
        target = root / rel
        moved = target.parent / (target.name + ".drift-real")
        self.assertFalse(moved.exists() or moved.is_symlink())
        target.rename(moved)
        target.symlink_to(moved, target_is_directory=True)

    def check_pinned_parent_symlink(self, root):
        self.replace_copied_dir_with_symlink(root, self.PINNED_PARENT)
        self.assertEqual((root / SUPPORT).read_bytes(), (ROOT / SUPPORT).read_bytes())
        self.assertTrue(drift_problems(root)[0], "symlinked parent of the pinned codec was accepted")

    def check_voice_ancestor_symlink(self, root, rel):
        self.replace_copied_dir_with_symlink(root, rel)
        self.assertEqual((root / VOICE_CODEC).read_bytes(), (ROOT / SUPPORT).read_bytes())
        self.assertTrue(drift_problems(root)[0], "symlinked ancestor %s of the voice codec was accepted" % rel)

    def alt_root(self, voice):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        self.build_root(tmp, voice)
        self.assertEqual(drift_problems(tmp), ([], voice))
        return tmp

    def test_alt_root_symlinked_parent_of_pinned_codec_fails(self):
        self.check_pinned_parent_symlink(self.alt_root(False))
        self.check_pinned_parent_symlink(self.alt_root(True))

    def test_alt_root_symlinked_ancestor_of_voice_codec_fails(self):
        for rel in self.VOICE_ANCESTORS:
            with self.subTest(ancestor=rel):
                self.check_voice_ancestor_symlink(self.alt_root(True), rel)

    def test_alt_root_dangling_voice_folder_symlink_fails(self):
        tmp = self.alt_root(False)
        (tmp / "android-voice-research").symlink_to(tmp / "does-not-exist", target_is_directory=True)
        problems, present = drift_problems(tmp)
        self.assertTrue(present, "a dangling android-voice-research symlink must count as present")
        self.assertTrue(problems)

    def copied_repo_root(self, voice):
        """A temp root holding copies of the real repository's guard-support (and voice folder, if present).

        Muskegon D1: the repo-root cases use the real pinned bytes and the real relative paths, but never
        rename, create or write anything in the real tree. If the real voice folder is absent (before PR
        #169 lands) and voice is wanted, the real pinned bytes are written at the real voice path in the copy."""
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        real_support = ROOT / self.PINNED_PARENT
        self.assertTrue(real_support.is_dir())
        shutil.copytree(real_support, tmp / self.PINNED_PARENT, symlinks=True)
        self.assertEqual((tmp / SUPPORT).read_bytes(), (ROOT / SUPPORT).read_bytes())
        real_voice = ROOT / "android-voice-research"
        if real_voice.is_dir() and not real_voice.is_symlink():
            shutil.copytree(real_voice, tmp / "android-voice-research", symlinks=True,
                            ignore=shutil.ignore_patterns("build", ".gradle", ".cxx"))
        elif voice and not (real_voice.exists() or real_voice.is_symlink()):
            (tmp / VOICE_CODEC).parent.mkdir(parents=True)
            shutil.copy2(ROOT / SUPPORT, tmp / VOICE_CODEC)
        return tmp

    def test_repo_root_copy_matches_repo_root_result(self):
        tmp = self.copied_repo_root(voice=True)
        self.assertEqual(drift_problems(tmp)[0], drift_problems(ROOT)[0])
        self.assertEqual(drift_problems(tmp)[0], [])

    def test_repo_root_symlinked_parent_of_pinned_codec_fails(self):
        self.check_pinned_parent_symlink(self.copied_repo_root(voice=False))
        self.check_pinned_parent_symlink(self.copied_repo_root(voice=True))

    def test_repo_root_symlinked_ancestor_of_voice_codec_fails(self):
        for rel in self.VOICE_ANCESTORS:
            with self.subTest(ancestor=rel):
                self.check_voice_ancestor_symlink(self.copied_repo_root(voice=True), rel)

    def test_repo_root_dangling_voice_folder_symlink_fails(self):
        tmp = self.copied_repo_root(voice=False)
        voice_dir = tmp / "android-voice-research"
        if voice_dir.exists() or voice_dir.is_symlink():
            shutil.rmtree(voice_dir)
        voice_dir.symlink_to(tmp / "no-such-voice-folder", target_is_directory=True)
        problems, present = drift_problems(tmp)
        self.assertTrue(present, "a dangling android-voice-research symlink must count as present")
        self.assertTrue(problems)

    def real_tree_snapshot(self):
        status = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=all"],
                                capture_output=True, text=True)
        pinned = ROOT / SUPPORT
        voice = ROOT / "android-voice-research"
        return {
            "status": status.stdout if status.returncode == 0 else None,
            "pinned": pinned.read_bytes() if pinned.is_file() and not pinned.is_symlink() else None,
            "pinned_parent_is_dir": (ROOT / self.PINNED_PARENT).is_dir() and not (ROOT / self.PINNED_PARENT).is_symlink(),
            "voice_exists": voice.exists() or voice.is_symlink(),
            "voice_codec": (ROOT / VOICE_CODEC).read_bytes() if (ROOT / VOICE_CODEC).is_file() else None,
        }

    def test_injected_symlink_failure_leaves_real_repo_intact(self):
        """SHAI F3: if symlink_to fails after a folder was moved, the real repository must be untouched."""
        from unittest import mock
        before = self.real_tree_snapshot()
        self.assertIsNotNone(before["pinned"])

        def boom(*args, **kwargs):
            raise OSError("injected symlink failure")

        raised = 0
        scenarios = [lambda: self.check_pinned_parent_symlink(self.copied_repo_root(voice=False)),
                     lambda: self.check_pinned_parent_symlink(self.alt_root(True))]
        scenarios += [(lambda rel=rel: self.check_voice_ancestor_symlink(self.copied_repo_root(voice=True), rel))
                      for rel in self.VOICE_ANCESTORS]
        scenarios.append(lambda: self.test_repo_root_dangling_voice_folder_symlink_fails())
        for scenario in scenarios:
            with mock.patch.object(pathlib.Path, "symlink_to", boom), mock.patch.object(os, "symlink", boom):
                try:
                    scenario()
                except OSError:
                    raised += 1
                except Exception as exc:  # a subTest failure wraps nothing here; record unexpected errors
                    self.fail("unexpected error during injected failure: %r" % (exc,))
            self.assertEqual(self.real_tree_snapshot(), before)
        self.assertGreater(raised, 0, "the injected failure never fired")
        self.assertTrue((ROOT / SUPPORT).is_file())


if __name__ == "__main__":
    unittest.main()
