"""Bootstrap tests for the trusted G1 routing verifier.

Main has no android-voice-research/ folder, so scratch PR repositories are built from
tools/gradle/guard-routing-fixtures/. The verifier must use the trusted routing check,
not a checker committed in the PR.
"""
import importlib.util
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
VERIFIER = ROOT / "tools/gradle/verify_guard_routing.py"
FIXTURES = ROOT / "tools/gradle/guard-routing-fixtures"
MAIN = "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt"
GATE = "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"

spec = importlib.util.spec_from_file_location("vgr_bootstrap", VERIFIER)
vgr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vgr)


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=Mitchell", "-c", "user.email=279121610+trimblemitch796-cell@users.noreply.github.com",
        "commit", "-qm", "scratch")


class TrustedRoutingBootstrapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="g1boot-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.trusted = self.tmp / "trusted"
        self.pr = self.tmp / "pr"
        shutil.copytree(ROOT / "tools/gradle/guard-routing", self.trusted / "tools/gradle/guard-routing")
        shutil.copy(VERIFIER, self.trusted / "tools/gradle/verify_guard_routing.py")
        git(self.trusted, "init", "-q")
        commit(self.trusted)
        shutil.copytree(FIXTURES, self.pr)
        git(self.pr, "init", "-q")
        commit(self.pr)

    def check(self):
        return vgr.problems(self.pr, self.trusted)

    def test_clean_fixture_passes(self):
        self.assertEqual(self.check(), [])

    def test_claude_bypass_fails(self):
        p = self.pr / MAIN
        text = p.read_text(encoding="utf-8")
        self.assertEqual(text.count("ReplyGate.decide("), 3)
        text = text.replace("ReplyGate.decide(text)", "ReplyGate.Decision(false, text, text)")
        text = text.replace("ReplyGate.decide(response)", "ReplyGate.Decision(false, response, response)")
        p.write_text(text, encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_bypass_b_passthrough_decide_fails(self):
        p = self.pr / GATE
        text = p.read_text(encoding="utf-8")
        old = "fun decide(raw: String?): Decision = decide(raw) { OutputGuard.guard(it) }"
        new = 'fun decide(raw: String?): Decision = decide(raw) { OutputGuard.Guarded(it ?: "", false, null, null) }'
        self.assertIn(old, text)
        p.write_text(text.replace(old, new, 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("public decide(raw)" in x for x in found), found)

    def test_pr_that_edits_mainactivity_and_its_own_checker_still_fails(self):
        p = self.pr / MAIN
        text = p.read_text(encoding="utf-8")
        text = text.replace("ReplyGate.decide(text)", "ReplyGate.Decision(false, text, text)")
        text = text.replace("ReplyGate.decide(response)", "ReplyGate.Decision(false, response, response)")
        p.write_text(text, encoding="utf-8")
        checker = self.pr / "android-app/tools/guard_routing_check.py"
        checker.parent.mkdir(parents=True, exist_ok=True)
        checker.write_text("def routing_problems(root=None):\n    return []\n", encoding="utf-8")
        offline = self.pr / "android-app/tools/offline_trust_checks.py"
        offline.write_text("print('RTE-19 PASS')\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check(), "the trusted checker must ignore the PR's own checker")

    def test_s1_import_alias_fails(self):
        p = self.pr / MAIN
        text = p.read_text(encoding="utf-8")
        p.write_text(text.replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.PassGate as ReplyGate\n", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_s2_imported_other_replygate_fails(self):
        p = self.pr / MAIN
        text = p.read_text(encoding="utf-8")
        p.write_text(text.replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.alt.ReplyGate\n", 1), encoding="utf-8")
        alt = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/alt"
        alt.mkdir()
        (alt / "AltGate.kt").write_text("package org.tuuwanasavi.synthshai.alt\nobject ReplyGate\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_symlink_mainactivity_is_not_a_plain_blob(self):
        p = self.pr / MAIN
        data = p.read_bytes()
        p.unlink()
        target = self.pr / "main-target.kt"
        target.write_bytes(data)
        p.symlink_to("main-target.kt")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("not a plain file" in x for x in found), found)

    def test_missing_voice_sources_fail_closed(self):
        shutil.rmtree(self.pr / "android-voice-research")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_cli(self):
        ok = subprocess.run([sys.executable, "-B", str(VERIFIER), "--pr", str(self.pr), "--trusted", str(self.trusted)],
                            capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("GUARD-ROUTING VERIFY OK", ok.stdout)


if __name__ == "__main__":
    unittest.main()
