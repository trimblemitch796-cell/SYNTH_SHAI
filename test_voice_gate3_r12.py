"""Gate 3 round 12: SHAI (ChatGPT) R11 faults. Prepared by 水銀 (Grok Bot) for Mitch.

F1 (Jupiter J4, "empty reference accepted"): a non-empty trusted guard reference with ordinary classes but no guard
    classes. The whole-tree comparison passes, yet verification must fail on "the reference build has no guard classes".
F2: artifact_problems() must reject an artifact root folder that is itself a symlink.
"""
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import test_voice_gate3_r10 as r10   # noqa: E402
import test_voice_gate3_r11 as r11   # noqa: E402

vgd = r10.vgd


class ShaiR11F1Test(r10.CompareTest):
    def test_trusted_reference_without_guard_classes_fails(self):
        no_guard = {r10.SCL: "line", "Ljava/lang/Object;": "o"}
        self.assertTrue(no_guard and not any(k.startswith(vgd.GUARD_PREFIXES) for k in no_guard))
        # control: the honest case passes, so the whole-tree comparison alone would pass below
        self.assertEqual(self.run_case([self.honest]), [])
        found = self.run_case([self.honest], guard=[no_guard])
        self.assertEqual(vgd.compare(self.honest, self.honest, "whole-tree reference"), [])
        self.assertTrue(any("no guard classes" in p for p in found), found)

    def test_trusted_reference_without_guard_classes_fails_with_support_absent(self):
        found = self.run_case([self.honest], guard=[{"Ljava/lang/Object;": "o"}])
        self.assertTrue(any("no guard classes" in p for p in found), found)


class ShaiR11F2Test(r11.PlutoArtifactTest):
    def test_symlinked_artifact_root_fails(self):
        real = self.make()
        self.assertEqual(vgd.artifact_problems(real), [])
        link = pathlib.Path(tempfile.mkdtemp(prefix="r12_link_")) / "apk"
        self.addCleanup(lambda: link.parent.rmdir())
        link.symlink_to(real, target_is_directory=True)
        self.addCleanup(link.unlink)
        found = vgd.artifact_problems(link)
        self.assertTrue(any("symlink" in p for p in found), found)
        self.assertEqual(vgd.main(["--pr", ".", "--artifact", str(link)]), 1)



class EmptyReferenceTest(r10.CompareTest):
    """Jupiter (Grok Bot) J4, "empty reference accepted": since round 11 an empty reference dex fails earlier, in
    dex_classes ("0 classes"), so the old test passed even when problems() accepted an empty reference. These cases reach
    problems() with an empty reference class set: a reference APK with no dex entry at all, and a reference build that
    "succeeds" without writing an APK. problems() must refuse an empty reference itself."""

    def run_gradle_case(self, script_tail):
        self.gradle.write_text(self.gradle.read_text() + script_tail)
        return self.run_case([self.honest])

    def test_reference_apk_without_dex_fails(self):
        for cond in ("whole", "not whole"):
            with self.subTest(cond):
                self.setUp()
                found = self.run_gradle_case(
                    "\nif %s:\n    with zipfile.ZipFile('app/build/outputs/apk/debug/app-debug.apk', 'w') as z:\n"
                    "        z.writestr('AndroidManifest.xml', 'x')\n" % cond)
                self.assertTrue(any("reference build produced no classes" in p for p in found), found)

    def test_reference_build_without_apk_fails(self):
        found = self.run_gradle_case(
            "\nimport os as _o\n_o.remove('app/build/outputs/apk/debug/app-debug.apk')\n")
        self.assertTrue(any("reference build produced no classes" in p for p in found), found)

    def test_empty_reference_dex_still_fails(self):
        for kw in ({"whole": [{}]}, {"guard": [{}]}):
            found = self.run_case([self.honest], **kw)
            self.assertTrue(any("reference build produced no classes" in p for p in found), found)



class HopeR11NoteATest(r10.Base):
    """Hope (Grok Bot), round 11 note A: expansions glued into a word run gradle without -I."""

    def problems_for(self, run):
        return self.check(r10.PACKAGE, r10.step(run) + r10.PACKAGE)

    def test_non_plain_braced_expansions_refused(self):
        for run in ("gra${X:-}dle --version", "gra${PWD:0:0}dle --version", "gra${PWD##*}dle --version",
                    "gra${A[@]}dle --version", "${X:-gra}dle --version", "gra${X-}dle x", "gra${X:+y}dle x",
                    "grad${IFS:0:0}le --version", "grad${IFS:0:0}le -I ../tools/gradle/shared-guard-assert.init.gradle",
                    "echo x > tools/gra${X:-}dle/x"):
            with self.subTest(run):
                self.assertTrue(any("other than a plain" in p for p in self.problems_for(run)), (run, self.problems_for(run)))

    def test_name_glued_to_quote_backslash_or_dollar_refused(self):
        for run in ("X=gra; $X''dle --version", 'X=gra; $X"dle" --version', "X=gra; $X\\\\dle --version",
                    "gra$FUNCNAME''dle x", "X=gra; $X$Y", "echo x > tools/$X''gradle/x"):
            with self.subTest(run):
                self.assertTrue(any("$name" in p for p in self.problems_for(run)), (run, self.problems_for(run)))

    def test_plain_expansions_still_pass(self):
        for run in ('echo "${HOME}"', "echo $HOME", 'echo "$SHARED_GUARD_NONCE"', "echo '$HOME'",
                    'echo "${ANDROID_HOME}/x"', "echo $HOME/x", "echo ${HOME}/x"):
            with self.subTest(run):
                found = self.problems_for(run)
                self.assertEqual([p for p in found if "plain" in p or "$name" in p], [], (run, found))
        self.assertEqual(self.check(None, None), [])


class HopeR11NoteBTest(r10.CompareTest):
    """Hope (Grok Bot), round 11 note B: a missing dexdump or gradle gives a clean failure, not a traceback."""

    def test_missing_gradle_or_dexdump_fails_cleanly(self):
        import os
        self.run_case([self.honest])
        env = {"FAKE_WHOLE": str(self.tmp / "whole"), "FAKE_GUARD": str(self.tmp / "guard")}
        old = dict(os.environ)
        os.environ.update(env)
        try:
            for gradle, dd in ((str(self.tmp / "no-gradle"), str(self.dd)), (str(self.gradle), str(self.tmp / "no-dexdump"))):
                found = vgd.problems(self.pr, self.tmp / "app.apk", gradle, dd, self.tr)
                self.assertTrue(any("cannot run a tool" in p for p in found), found)
        finally:
            os.environ.clear()
            os.environ.update(old)


class PlutoR11N9CliTest(r11.PlutoArtifactTest):
    """Pluto (Grok Bot), round 11 N9: main() must pass the PR commit's sha to the BUILD_INFO.txt check (mutant E8)."""

    def cli(self, folder):
        import contextlib, io
        from unittest import mock
        buf = io.StringIO()
        with mock.patch.object(vgd, "problems", side_effect=AssertionError("reference build started")), contextlib.redirect_stdout(buf):
            try:
                rc = vgd.main(["--pr", str(ROOT), "--artifact", str(folder)])
            except AssertionError as e:
                return None, str(e)
        return rc, buf.getvalue()

    def test_cli_checks_build_info_against_the_pr_commit(self):
        import subprocess
        sha = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        good = self.make(extra=lambda d: (d / "BUILD_INFO.txt").write_text(vgd.BUILD_INFO % sha))
        rc, out = self.cli(good)
        self.assertIsNone(rc, out)   # control: the right text reaches the APK check
        for body in (vgd.BUILD_INFO % ("b" * 40), "Source commit: local\n"):
            rc, out = self.cli(self.make(extra=lambda d, b=body: (d / "BUILD_INFO.txt").write_text(b)))
            self.assertEqual(rc, 1, out)
            self.assertIn("BUILD_INFO.txt is not the text", out)


if __name__ == "__main__":
    unittest.main()
