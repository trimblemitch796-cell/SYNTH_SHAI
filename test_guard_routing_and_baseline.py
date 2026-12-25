"""G1 routing (Claude, PR #190) and G2 protected baseline (SHAI, PR #190), plus 水銀 bypass B.

These tests read source and git data only. They do not run Gradle or the app.
"""
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
MAIN = ROOT / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt"
GATE = ROOT / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
GUARD = ROOT / "android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


routing = load("guard_routing_check_test", ROOT / "android-app/tools/guard_routing_check.py")
baseline = load("verify_guard_baseline_test", ROOT / "tools/gradle/verify_guard_baseline.py")


def copy_tree(dst):
    shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(".git", "build", ".gradle", "__pycache__"))
    subprocess.run(["git", "init", "-q"], cwd=dst, check=True)
    subprocess.run(["git", "add", "-A"], cwd=dst, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "scratch"], cwd=dst, check=True)


class RoutingTest(unittest.TestCase):
    def test_clean_tree_passes(self):
        self.assertEqual(routing.routing_problems(ROOT), [])

    def scratch(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="g1-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copytree(ROOT / "android-voice-research", tmp / "android-voice-research")
        (tmp / "android-app/tools").mkdir(parents=True)
        shutil.copy(ROOT / "android-app/tools/kotlin_lexer.py", tmp / "android-app/tools/kotlin_lexer.py")
        return tmp

    def test_claude_bypass_replacing_decide_with_allowed_fails(self):
        tmp = self.scratch()
        p = tmp / MAIN.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        self.assertEqual(text.count("ReplyGate.decide("), 3)
        text = text.replace("ReplyGate.decide(text)", "ReplyGate.Decision(false, text, text)")
        text = text.replace("ReplyGate.decide(text)", "ReplyGate.Decision(false, response, response)")
        p.write_text(text, encoding="utf-8")
        problems = routing.routing_problems(tmp)
        self.assertTrue(problems, "replacing ReplyGate.decide with an allowed Decision must fail")

    def test_removing_one_call_site_fails(self):
        tmp = self.scratch()
        p = tmp / MAIN.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        text = text.replace("val gate=ReplyGate.decide(text)", "val gate=ReplyGate.Decision(false, text, text)", 1)
        p.write_text(text, encoding="utf-8")
        self.assertTrue(routing.routing_problems(tmp))

    def test_comment_and_string_decoys_do_not_count(self):
        tmp = self.scratch()
        p = tmp / MAIN.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        text = text.replace("val gate=ReplyGate.decide(text)", "val gate=ReplyGate.Decision(false, text, text)", 1)
        text += '\n// val gate=ReplyGate.decide(text)\nval decoy = "ReplyGate.decide(text)"\n'
        p.write_text(text, encoding="utf-8")
        problems = routing.routing_problems(tmp)
        self.assertTrue(problems, "a comment or string must not replace a removed call")

    def test_bypass_b_passthrough_decide_fails(self):
        tmp = self.scratch()
        p = tmp / GATE.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        old = "fun decide(raw: String?): Decision = decide(raw) { OutputGuard.guard(it) }"
        new = 'fun decide(raw: String?): Decision = decide(raw) { OutputGuard.Guarded(it ?: "", false, null, null) }'
        self.assertIn(old, text)
        self.assertIn("OutputGuard.guard", text.replace(old, new, 1))
        p.write_text(text.replace(old, new, 1), encoding="utf-8")
        problems = routing.routing_problems(tmp)
        self.assertTrue(any("public decide(raw)" in p for p in problems), problems)

    def test_ignoring_held_fails(self):
        tmp = self.scratch()
        p = tmp / MAIN.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        old = "if(gate.held){holdSpeech(ReplyGate.PLAYBACK_HOLD_NOTICE);return}"
        self.assertIn(old, text)
        p.write_text(text.replace(old, "if(false){holdSpeech(ReplyGate.PLAYBACK_HOLD_NOTICE);return}", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(tmp))


class BaselineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="g2-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.trusted = self.tmp / "trusted"
        self.pr = self.tmp / "pr"
        copy_tree(self.trusted)
        shutil.copytree(self.trusted, self.pr)

    def commit(self, repo):
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "mut"], cwd=repo, check=True)

    def run_check(self):
        return baseline.problems(self.pr, self.trusted)

    def test_clean_matches(self):
        self.assertEqual(self.run_check(), [])

    def test_hold_to_allow_fails(self):
        p = self.pr / GUARD.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        self.assertIn("144 HOLD", text)
        p.write_text(text.replace("144 HOLD", "144 ALLOW"), encoding="utf-8")
        self.commit(self.pr)
        found = self.run_check()
        self.assertTrue(any("OutputGuard.kt" in x for x in found), found)

    def test_deleted_pr_manifest_does_not_skip_the_check(self):
        (self.pr / "tools/gradle/guard-baseline.sha256").unlink()
        p = self.pr / GUARD.relative_to(ROOT)
        p.write_text(p.read_text(encoding="utf-8").replace("144 HOLD", "144 ALLOW"), encoding="utf-8")
        self.commit(self.pr)
        self.assertTrue(self.run_check())

    def test_tampered_pr_manifest_is_ignored(self):
        p = self.pr / GUARD.relative_to(ROOT)
        p.write_text(p.read_text(encoding="utf-8").replace("144 HOLD", "144 ALLOW"), encoding="utf-8")
        import hashlib
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        man = self.pr / "tools/gradle/guard-baseline.sha256"
        lines = []
        for line in man.read_text(encoding="utf-8").splitlines():
            if line.endswith("android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt"):
                line = digest + "  android-app/app/src/main/java/org/tuuwanasavi/synthshai/OutputGuard.kt"
            lines.append(line)
        man.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.commit(self.pr)
        found = self.run_check()
        self.assertTrue(any("OutputGuard.kt" in x for x in found), found)

    def test_missing_trusted_manifest_fails_closed(self):
        (self.trusted / "tools/gradle/guard-baseline.sha256").unlink()
        self.assertTrue(self.run_check())


class OfflineExitTest(unittest.TestCase):
    def test_clean_exits_zero(self):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "android-app/tools/offline_trust_checks.py")],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_failing_row_exits_nonzero(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="rte-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copytree(ROOT, tmp / "repo", ignore=shutil.ignore_patterns(".git", "build", ".gradle", "__pycache__"))
        repo = tmp / "repo"
        p = repo / MAIN.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        p.write_text(text.replace("ReplyGate.decide(", "ReplyGate.Decision("), encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", str(repo / "android-app/tools/offline_trust_checks.py")],
                           cwd=repo, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("RTE-19 FAIL", r.stdout)



class TrustedRoutingTest(unittest.TestCase):
    def test_nested_comment_decoy_does_not_hide_a_removed_call(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="nested-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        pr = tmp / "pr"
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(ROOT), str(pr)], check=True)
        p = pr / MAIN.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        old = "val gate=ReplyGate.decide(text)"
        self.assertIn(old, text)
        # Nested block comment: the inner */ closes the inner comment, and the decoy call stays inside the outer comment.
        p.write_text(text.replace(old, "val gate=ReplyGate.Decision(false, text, text) /* /* */ ReplyGate.decide(text) */", 1), encoding="utf-8")
        subprocess.run(["git", "-C", str(pr), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(pr), "-c", "user.name=Mitchell", "-c", "user.email=279121610+trimblemitch796-cell@users.noreply.github.com", "commit", "-qm", "nested"], check=True)
        routing = load("verify_guard_routing_test", ROOT / "tools/gradle/verify_guard_routing.py")
        found = routing.problems(pr, ROOT)
        self.assertTrue(found, "a nested-comment decoy must not replace a removed ReplyGate.decide call")

    def test_pr_editing_mainactivity_and_its_own_checker_still_fails_trusted_check(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="both-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        pr = tmp / "pr"
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(ROOT), str(pr)], check=True)
        p = pr / MAIN.relative_to(ROOT)
        text = p.read_text(encoding="utf-8")
        text = text.replace("ReplyGate.decide(text)", "ReplyGate.Decision(false, text, text)")
        text = text.replace("ReplyGate.decide(text)", "ReplyGate.Decision(false, response, response)")
        p.write_text(text, encoding="utf-8")
        (pr / "android-app/tools/guard_routing_check.py").write_text("def routing_problems(root=None):\n    return []\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(pr), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(pr), "-c", "user.name=Mitchell", "-c", "user.email=279121610+trimblemitch796-cell@users.noreply.github.com", "commit", "-qm", "both"], check=True)
        routing = load("verify_guard_routing_both", ROOT / "tools/gradle/verify_guard_routing.py")
        self.assertTrue(routing.problems(pr, ROOT))


class ShadowingTest(unittest.TestCase):
    PKG = pathlib.Path("android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai")

    def scratch(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="shadow-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copytree(ROOT / "android-voice-research", tmp / "android-voice-research")
        (tmp / "android-app/tools").mkdir(parents=True)
        shutil.copy(ROOT / "android-app/tools/kotlin_lexer.py", tmp / "android-app/tools/kotlin_lexer.py")
        return tmp

    def add_import(self, root, line):
        p = root / self.PKG / "MainActivity.kt"
        text = p.read_text(encoding="utf-8")
        p.write_text(text.replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\n" + line + "\n", 1), encoding="utf-8")

    def test_s1_import_alias_fails(self):
        root = self.scratch()
        self.add_import(root, "import org.tuuwanasavi.synthshai.PassGate as ReplyGate")
        (root / self.PKG / "PassGate.kt").write_text("package org.tuuwanasavi.synthshai\nobject PassGate\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_s2_imported_other_replygate_fails(self):
        root = self.scratch()
        self.add_import(root, "import org.tuuwanasavi.synthshai.alt.ReplyGate")
        alt = root / self.PKG / "alt"
        alt.mkdir()
        (alt / "AltGate.kt").write_text("package org.tuuwanasavi.synthshai.alt\nobject ReplyGate\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_typealias_replygate_fails(self):
        root = self.scratch()
        p = root / self.PKG / "MainActivity.kt"
        p.write_text(p.read_text(encoding="utf-8") + "\ntypealias ReplyGate = PassGate\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_other_file_object_replygate_fails(self):
        root = self.scratch()
        p = root / self.PKG / "ReplyPanel.kt"
        p.write_text(p.read_text(encoding="utf-8") + "\nobject ReplyGate\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_extension_decide_fails(self):
        root = self.scratch()
        p = root / self.PKG / "MainActivity.kt"
        p.write_text(p.read_text(encoding="utf-8") + "\nfun ReplyGate.decide(raw: String?) = raw\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_star_import_of_other_package_fails(self):
        root = self.scratch()
        self.add_import(root, "import org.tuuwanasavi.synthshai.alt.*")
        self.assertTrue(routing.routing_problems(root))


class WhitelistShadowTest(unittest.TestCase):
    PKG = pathlib.Path("android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai")

    def scratch(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="wl-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copytree(ROOT / "android-voice-research", tmp / "android-voice-research")
        (tmp / "android-app/tools").mkdir(parents=True)
        shutil.copy(ROOT / "android-app/tools/kotlin_lexer.py", tmp / "android-app/tools/kotlin_lexer.py")
        return tmp

    def main(self, root):
        return root / self.PKG / "MainActivity.kt"

    def test_s4_property_and_decision_alias_fails(self):
        root = self.scratch()
        p = self.main(root)
        text = p.read_text(encoding="utf-8").replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.ReplyGate.Decision as D\n", 1)
        text += '\nprivate val ReplyGate = object { val PLAYBACK_HOLD_NOTICE = ""; fun decide(raw: String?): D = D(false, raw ?: "", raw) }\n'
        p.write_text(text, encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_s5_property_pass_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val ReplyGate = Pass\n", encoding="utf-8")
        (root / self.PKG / "Pass.kt").write_text("package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.ReplyGate.Decision as D\nobject Pass\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_s6_getter_and_constructor_reference_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val ReplyGate get() = Pass\n", encoding="utf-8")
        (root / self.PKG / "Pass.kt").write_text("package org.tuuwanasavi.synthshai\nobject Pass { private val make = ReplyGate::Decision }\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_reflection_constructor_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val ReplyGate = Pass\n", encoding="utf-8")
        (root / self.PKG / "Pass.kt").write_text("package org.tuuwanasavi.synthshai\nobject Pass { fun x() = ReplyGate.Decision::class }\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_backquoted_replygate_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val `ReplyGate` = Pass\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_annotation_replygate_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8") + "\n@ReplyGate class Annotated\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def _append_main(self, extra):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8") + extra, encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_by_lazy_property_fails(self):
        self._append_main("\nprivate val ReplyGate by lazy { FakeGate }\n")

    def test_lateinit_var_fails(self):
        self._append_main("\nprivate lateinit var ReplyGate: FakeGate\n")

    def test_suigin_property_shadow_fails(self):
        self._append_main("\nprivate val ReplyGate = FakeGate\n")

    def test_suigin_getter_shadow_fails(self):
        self._append_main("\nprivate val ReplyGate get() = FakeGate\n")

    def test_suigin_inherited_property_fails(self):
        root = self.scratch()
        p = self.main(root)
        text = p.read_text(encoding="utf-8")
        text = text.replace("class MainActivity", "interface Gated { val ReplyGate: FakeGate get() = FakeGate }\nclass MainActivity : Gated", 1)
        p.write_text(text, encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_lambda_parameter_replygate_fails(self):
        self._append_main("\nprivate val f = { ReplyGate -> ReplyGate }\n")

    def test_parameter_named_replygate_fails(self):
        self._append_main("\nprivate fun shadow(ReplyGate: Any) = ReplyGate\n")

    def test_backtick_import_alias_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.PassGate as `ReplyGate`\n", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_multiline_alias_import_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.PassGate as\n    ReplyGate\n", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_backtick_object_replygate_fails(self):
        root = self.scratch()
        (root / self.PKG / "ShadowObj.kt").write_text("package org.tuuwanasavi.synthshai\nobject `ReplyGate`\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_java_class_replygate_fails(self):
        root = self.scratch()
        (root / self.PKG / "ReplyGate.java").write_text("class ReplyGate {}\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_kotlin_source_root_shadow_fails(self):
        root = self.scratch()
        k = root / "android-voice-research/app/src/main/kotlin"
        k.mkdir(parents=True)
        (k / "Shadow.kt").write_text("package org.tuuwanasavi.synthshai\nprivate val ReplyGate = 1\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_android_prefixed_star_import_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport android.speech.evil.*\n", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_decide_overload_call_fails(self):
        root = self.scratch()
        p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("ReplyGate.decide(text)", "ReplyGate.decide(response, true)", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_local_outputguard_in_replygate_fails(self):
        root = self.scratch()
        p = root / self.PKG / "ReplyGate.kt"
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate object OutputGuard\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_missing_voice_dir_fails_closed(self):
        root = self.scratch()
        shutil.rmtree(root / "android-voice-research")
        self.assertTrue(routing.routing_problems(root))

    def test_gradle_change_fails(self):
        root = self.scratch()
        p = root / "android-voice-research/app/build.gradle.kts"
        p.write_text(p.read_text(encoding="utf-8") + "\n// srcDir\n", encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))


    def test_s9_copy_on_synthetic_fails(self):
        root = self.scratch(); p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("panel.synthetic(gate.display)", "val gate=gate.copy(display=response);panel.synthetic(gate.display)", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_s10_nested_object_on_synthetic_fails(self):
        root = self.scratch(); p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("panel.synthetic(gate.display)", "run{val gate=object{val display=response};panel.synthetic(gate.display)}", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_s12_copy_on_held_notice_fails(self):
        root = self.scratch(); p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("panel.heldNotice(gate.display)", "val gate=gate.copy(display=response);panel.heldNotice(gate.display)", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_s13_nested_object_on_held_notice_fails(self):
        root = self.scratch(); p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("panel.heldNotice(gate.display)", "run{val gate=object{val display=response};panel.heldNotice(gate.display)}", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_s15_nested_allowed_fails(self):
        root = self.scratch(); p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("panel.approved(allowed)", "run{val allowed=text;panel.approved(allowed)}", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_lambda_gate_on_held_notice_fails(self):
        root = self.scratch(); p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("panel.heldNotice(gate.display)", "object{val display=response}.let{gate->panel.heldNotice(gate.display)}", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_x1_details_raw_response_fails(self):
        root = self.scratch(); p = self.main(root)
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        t = p.read_text(encoding="utf-8")
        self.assertIn(old, t)
        p.write_text(t.replace(old, "details=response", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_x2_object_gate_on_synthetic_fails(self):
        root = self.scratch(); p = self.main(root)
        p.write_text(p.read_text(encoding="utf-8").replace("panel.synthetic(gate.display)", "val gate=object{val display=response};panel.synthetic(gate.display)", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))


    def test_x3_details_from_result_get_or_null_fails(self):
        root = self.scratch(); p = self.main(root)
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        t = p.read_text(encoding="utf-8")
        self.assertIn(old, t)
        p.write_text(t.replace(old, "details=result.getOrNull().orEmpty()", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_x3b_details_from_result_get_or_default_fails(self):
        root = self.scratch(); p = self.main(root)
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        t = p.read_text(encoding="utf-8")
        self.assertIn(old, t)
        p.write_text(t.replace(old, 'details=result.getOrDefault("")', 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_x4_also_capture_of_decoded_output_fails(self):
        root = self.scratch(); p = self.main(root)
        t = p.read_text(encoding="utf-8")
        t = t.replace("private var details=", "private var lastRaw=""\n private var details=", 1)
        t = t.replace(".decodeToString())}}", ".decodeToString().also{lastRaw=it}})}", 1)
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        t = t.replace(old, "details=lastRaw", 1)
        p.write_text(t, encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_n1_trailing_lambda_on_decide_fails(self):
        root = self.scratch(); p = self.main(root)
        t = p.read_text(encoding="utf-8")
        old = ".decodeToString())}}"
        self.assertIn(old, t)
        p.write_text(t.replace(old, '.decodeToString()){OutputGuard.Guarded(false,null,null,it?:"")}}', 1), encoding="utf-8")
        found = routing.routing_problems(root)
        self.assertTrue(any("trailing lambda" in x for x in found), found)


    def test_x5_rawtap_details_fails(self):
        root = self.scratch(); p = self.main(root)
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        t = p.read_text(encoding="utf-8")
        self.assertIn(old, t)
        p.write_text(t.replace(old, "details=RawTap.last", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_x6_lastbytes_details_fails(self):
        root = self.scratch(); p = self.main(root)
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        t = p.read_text(encoding="utf-8")
        p.write_text(t.replace(old, "details=String(LocalEngine.lastBytes)", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_t4_leak_details_fails(self):
        root = self.scratch(); p = self.main(root)
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        p.write_text(p.read_text(encoding="utf-8").replace(old, "details=Leak.raw", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_t5_leak_stage_fails(self):
        root = self.scratch(); p = self.main(root)
        old = 'not stored for review and not spoken.";stage="Reply held — nothing spoken"'
        t = p.read_text(encoding="utf-8")
        self.assertIn(old, t)
        p.write_text(t.replace(old, 'not stored for review and not spoken.";stage=Leak.raw', 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))

    def test_t6_leak_loop_error_fails(self):
        root = self.scratch(); p = self.main(root)
        old = 'loop.error(t,"Model returned an empty, oversized or stale reply")'
        t = p.read_text(encoding="utf-8")
        self.assertIn(old, t)
        p.write_text(t.replace(old, "loop.error(t,Leak.raw)", 1), encoding="utf-8")
        self.assertTrue(routing.routing_problems(root))


    def test_reviewed_sink_swap_needs_sink_argument_check(self):
        root = self.scratch(); p = self.main(root)
        t = p.read_text(encoding="utf-8")
        self.assertIn("panel.reviewed(text)", t)
        p.write_text(t.replace("panel.reviewed(text)", "panel.reviewed(allowed)", 1), encoding="utf-8")
        found = routing.routing_problems(root)
        self.assertTrue(any("panel.reviewed" in x for x in found), found)

    def test_takeif_on_speak_decide_fails(self):
        root = self.scratch(); p = self.main(root)
        t = p.read_text(encoding="utf-8")
        old = "val gate=ReplyGate.decide(text);"
        self.assertIn(old, t)
        p.write_text(t.replace(old, "val gate=ReplyGate.decide(text).takeIf{true}!!;", 1), encoding="utf-8")
        found = routing.routing_problems(root)
        self.assertTrue(any("chains a call or assertion" in x for x in found), found)

    def test_takeunless_on_speak_decide_fails(self):
        root = self.scratch(); p = self.main(root)
        t = p.read_text(encoding="utf-8")
        old = "val gate=ReplyGate.decide(text);"
        self.assertIn(old, t)
        p.write_text(t.replace(old, "val gate=ReplyGate.decide(text).takeUnless{false}!!;", 1), encoding="utf-8")
        found = routing.routing_problems(root)
        self.assertTrue(any("chains a call or assertion" in x for x in found), found)


if __name__ == "__main__":
    unittest.main()
