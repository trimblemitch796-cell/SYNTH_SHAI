"""Transitional guard-routing pin tests (Vietnamese guard 8.x landing, step 1a of 3).

Proves TOOLS_GRADLE_PINS + TRANSITIONAL_TOOLS_GRADLE_PINS accept the current pin,
accept the exact configured step 1b pin, and reject any third hash or non-transitional edit.
Also rejects either transitional file carrying the other transitional file's pin (cross-swap),
and pins every sha256 literal in the verifier so a hard-coded third hash is caught.
Remove with TRANSITIONAL_TOOLS_GRADLE_PINS in step 3.
"""
import hashlib
import re
from collections import Counter
import importlib.util
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
VERIFIER = ROOT / "tools/gradle/verify_guard_routing.py"

spec = importlib.util.spec_from_file_location("vgr_transition_1a", VERIFIER)
vgr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vgr)

MANIFEST_REL = "tools/gradle/guard-baseline.sha256"
BASELINE_REL = "tools/gradle/verify_guard_baseline.py"
NON_TRANSITIONAL_REL = "tools/gradle/shared-guard-assert.init.gradle"

EXPECTED_STEP1B_PINS = {
    MANIFEST_REL: "e6338feea4269d93f11869db7e96525e32220023318c819bf023dc675f2e8247",
    BASELINE_REL: "19debffb490eca3fd5d433a1a8b2d827e928b3f36adf1549edf2a35a2b8aaabd",
}


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def commit(repo):
    git(repo, "add", "-A")
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        check=True, capture_output=True, text=True,
    ).stdout
    if status.strip():
        git(repo, "-c", "user.name=Mitchell",
            "-c", "user.email=279121610+trimblemitch796-cell@users.noreply.github.com",
            "commit", "-qm", "scratch")


class TransitionalRoutingPinsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="vgr-trans-1a-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pr = self.tmp / "pr"
        self.pr.mkdir()
        git(self.pr, "init", "-q")
        wf_dst = self.pr / vgr.VOICE_WORKFLOW_REL
        wf_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / vgr.VOICE_WORKFLOW_REL, wf_dst)
        shutil.copytree(
            ROOT / "tools/gradle",
            self.pr / "tools/gradle",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        commit(self.pr)

    def test_transitional_map_is_narrow_and_exact(self):
        self.assertEqual(vgr.TRANSITIONAL_TOOLS_GRADLE_PINS, EXPECTED_STEP1B_PINS)
        for rel, digest in vgr.TRANSITIONAL_TOOLS_GRADLE_PINS.items():
            self.assertIn(rel, vgr.TOOLS_GRADLE_PINS)
            self.assertEqual(len(digest), 64)
            self.assertTrue(all(c in "0123456789abcdef" for c in digest))
            self.assertNotEqual(digest, vgr.TOOLS_GRADLE_PINS[rel])

    def test_current_repo_files_pass_workflow_trust_check(self):
        self.assertEqual(vgr._workflow_trust_problems(self.pr), [])

    def test_old_new_and_third_hash_for_transitional_files(self):
        for rel in (MANIFEST_REL, BASELINE_REL):
            with self.subTest(rel=rel):
                target = self.pr / rel
                orig = target.read_bytes()
                old_bytes = orig + b"\n# synthetic-old-pin\n"
                new_bytes = orig + b"\n# synthetic-new-pin\n"
                third_bytes = orig + b"\n# unauthorized-third\n"
                old_hash = hashlib.sha256(old_bytes).hexdigest()
                new_hash = hashlib.sha256(new_bytes).hexdigest()

                saved_pins = dict(vgr.TOOLS_GRADLE_PINS)
                saved_trans = dict(vgr.TRANSITIONAL_TOOLS_GRADLE_PINS)
                try:
                    vgr.TOOLS_GRADLE_PINS[rel] = old_hash
                    vgr.TRANSITIONAL_TOOLS_GRADLE_PINS[rel] = new_hash
                    # Old hash passes.
                    target.write_bytes(old_bytes)
                    commit(self.pr)
                    self.assertEqual(vgr._workflow_trust_problems(self.pr), [])
                    # Exact configured new hash passes.
                    target.write_bytes(new_bytes)
                    commit(self.pr)
                    self.assertEqual(vgr._workflow_trust_problems(self.pr), [])
                    # Any third hash fails closed.
                    target.write_bytes(third_bytes)
                    commit(self.pr)
                    probs = vgr._workflow_trust_problems(self.pr)
                    self.assertTrue(any(rel in p for p in probs), probs)
                finally:
                    vgr.TOOLS_GRADLE_PINS.clear()
                    vgr.TOOLS_GRADLE_PINS.update(saved_pins)
                    vgr.TRANSITIONAL_TOOLS_GRADLE_PINS.clear()
                    vgr.TRANSITIONAL_TOOLS_GRADLE_PINS.update(saved_trans)
                    target.write_bytes(orig)
                    commit(self.pr)

    def _write(self, rel, data):
        (self.pr / rel).write_bytes(data)
        commit(self.pr)

    def test_real_pins_accept_current_files_and_reject_third_hash(self):
        # Uses the real pins, without replacing TOOLS_GRADLE_PINS or TRANSITIONAL_TOOLS_GRADLE_PINS.
        for rel in (MANIFEST_REL, BASELINE_REL):
            with self.subTest(rel=rel):
                orig = (self.pr / rel).read_bytes()
                # At step 1a the files are at the current pin; from step 1b on they are at the step 1b pin.
                self.assertIn(
                    hashlib.sha256(orig).hexdigest(),
                    (vgr.TOOLS_GRADLE_PINS[rel], EXPECTED_STEP1B_PINS[rel]),
                )
                self.assertEqual(vgr._workflow_trust_problems(self.pr), [])
                self._write(rel, orig + b"\n# unauthorized-third\n")
                probs = vgr._workflow_trust_problems(self.pr)
                self.assertEqual(
                    probs, ["%s differs from the reviewed tools/gradle file (Muskegon W1)" % rel]
                )
                self._write(rel, orig)
        self.assertEqual(vgr._workflow_trust_problems(self.pr), [])

    def test_cross_swap_of_transitional_pins_fails(self):
        # Either transitional file carrying the OTHER transitional file's old or new pin must fail.
        contents = {}
        for rel in (MANIFEST_REL, BASELINE_REL):
            orig = (self.pr / rel).read_bytes()
            contents[rel] = {
                "old": orig + b"\n# synthetic-old-pin\n",
                "new": orig + b"\n# synthetic-new-pin\n",
            }
        saved_pins = dict(vgr.TOOLS_GRADLE_PINS)
        saved_trans = dict(vgr.TRANSITIONAL_TOOLS_GRADLE_PINS)
        originals = {rel: (self.pr / rel).read_bytes() for rel in (MANIFEST_REL, BASELINE_REL)}
        try:
            for rel in (MANIFEST_REL, BASELINE_REL):
                vgr.TOOLS_GRADLE_PINS[rel] = hashlib.sha256(contents[rel]["old"]).hexdigest()
                vgr.TRANSITIONAL_TOOLS_GRADLE_PINS[rel] = hashlib.sha256(contents[rel]["new"]).hexdigest()
            for rel, other in ((MANIFEST_REL, BASELINE_REL), (BASELINE_REL, MANIFEST_REL)):
                for version in ("old", "new"):
                    with self.subTest(rel=rel, other=other, version=version):
                        for r in (MANIFEST_REL, BASELINE_REL):
                            (self.pr / r).write_bytes(contents[r]["old"])
                        (self.pr / rel).write_bytes(contents[other][version])
                        commit(self.pr)
                        probs = vgr._workflow_trust_problems(self.pr)
                        self.assertEqual(
                            probs,
                            ["%s differs from the reviewed tools/gradle file (Muskegon W1)" % rel],
                        )
                # Control: the file's own old and new pins still pass.
                for version in ("old", "new"):
                    for r in (MANIFEST_REL, BASELINE_REL):
                        (self.pr / r).write_bytes(contents[r][version])
                    commit(self.pr)
                    self.assertEqual(vgr._workflow_trust_problems(self.pr), [])
        finally:
            vgr.TOOLS_GRADLE_PINS.clear()
            vgr.TOOLS_GRADLE_PINS.update(saved_pins)
            vgr.TRANSITIONAL_TOOLS_GRADLE_PINS.clear()
            vgr.TRANSITIONAL_TOOLS_GRADLE_PINS.update(saved_trans)
            for rel, data in originals.items():
                (self.pr / rel).write_bytes(data)
            commit(self.pr)

    def test_verifier_source_has_no_hard_coded_third_hash(self):
        source = VERIFIER.read_text(encoding="utf-8")
        # Count occurrences, so a third hash that reuses a literal already present elsewhere is caught too.
        literals = Counter(re.findall(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])", source))
        expected = Counter(vgr.TOOLS_GRADLE_PINS.values())
        expected.update(EXPECTED_STEP1B_PINS.values())
        expected.update([vgr.VOICE_WORKFLOW_SHA256, vgr.GITATTRIBUTES_SHA256, vgr.ANDROID_APP_PROPS_SHA256])
        self.assertEqual(literals, expected)
        self.assertEqual(vgr.TRANSITIONAL_TOOLS_GRADLE_PINS, EXPECTED_STEP1B_PINS)

    def test_non_transitional_tools_gradle_file_still_fails(self):
        target = self.pr / NON_TRANSITIONAL_REL
        target.write_bytes(target.read_bytes() + b"\n// tamper\n")
        commit(self.pr)
        probs = vgr._workflow_trust_problems(self.pr)
        self.assertTrue(any(NON_TRANSITIONAL_REL in p for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
