"""Bootstrap tests for the trusted G1 routing verifier.

Main has no android-voice-research/ folder, so scratch PR repositories are built from
tools/gradle/guard-routing-fixtures/. The verifier must use the trusted routing check,
not a checker committed in the PR.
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


def pinned_dexdump_available():
    """True when the trusted verifier can resolve the pinned dexdump from ANDROID_HOME or ANDROID_SDK_ROOT."""
    spec = importlib.util.spec_from_file_location("guard_calls_pin", ROOT / "tools/gradle/verify_guard_calls.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path, err = module.trusted_dexdump()
    return err is None and path is not None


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
        text = text.replace("ReplyGate.decide(text)", "ReplyGate.Decision(false, response, response)")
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
        text = text.replace("ReplyGate.decide(text)", "ReplyGate.Decision(false, response, response)")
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

    def _main(self):
        return self.pr / MAIN

    def test_s4_property_and_decision_alias_fails(self):
        p = self._main()
        text = p.read_text(encoding="utf-8").replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.ReplyGate.Decision as D\n", 1)
        text += '\nprivate val ReplyGate = object { val PLAYBACK_HOLD_NOTICE = ""; fun decide(raw: String?): D = D(false, raw ?: "", raw) }\n'
        p.write_text(text, encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_s5_property_pass_fails(self):
        p = self._main()
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val ReplyGate = Pass\n", encoding="utf-8")
        (self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/Pass.kt").write_text("package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.ReplyGate.Decision as D\nobject Pass\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_s6_getter_and_constructor_reference_fails(self):
        p = self._main()
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val ReplyGate get() = Pass\n", encoding="utf-8")
        (self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/Pass.kt").write_text("package org.tuuwanasavi.synthshai\nobject Pass { private val make = ReplyGate::Decision }\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_reflection_constructor_fails(self):
        p = self._main()
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val ReplyGate = Pass\n", encoding="utf-8")
        (self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/Pass.kt").write_text("package org.tuuwanasavi.synthshai\nobject Pass { fun x() = ReplyGate.Decision::class }\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_backquoted_replygate_fails(self):
        p = self._main()
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val `ReplyGate` = Pass\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_annotation_replygate_fails(self):
        p = self._main()
        p.write_text(p.read_text(encoding="utf-8") + "\n@ReplyGate class Annotated\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_decide_overload_call_fails(self):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8").replace("ReplyGate.decide(text)", "ReplyGate.decide(response, true)", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_local_outputguard_in_replygate_fails(self):
        p = self.pr / GATE
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate object OutputGuard\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_java_source_fails(self):
        (self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.java").write_text("class ReplyGate {}\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_kotlin_source_root_shadow_fails(self):
        k = self.pr / "android-voice-research/app/src/main/kotlin"
        k.mkdir(parents=True)
        (k / "Shadow.kt").write_text("package org.tuuwanasavi.synthshai\nprivate val ReplyGate = 1\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_gradle_srcdir_change_fails(self):
        p = self.pr / "android-voice-research/app/build.gradle.kts"
        p.write_text(p.read_text(encoding="utf-8") + "\n// srcDir\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_property_shadow_source_fails(self):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val ReplyGate = FakeGate\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def _append_main(self, extra):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8") + extra, encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_by_lazy_property_fails(self):
        self._append_main("\nprivate val ReplyGate by lazy { FakeGate }\n")

    def test_lateinit_var_fails(self):
        self._append_main("\nprivate lateinit var ReplyGate: FakeGate\n")

    def test_backtick_import_alias_fails(self):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8").replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.PassGate as `ReplyGate`\n", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_multiline_alias_import_fails(self):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8").replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport org.tuuwanasavi.synthshai.PassGate as\n    ReplyGate\n", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_backtick_object_replygate_fails(self):
        k = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ShadowObj.kt"
        k.write_text("package org.tuuwanasavi.synthshai\nobject `ReplyGate`\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_android_star_import_fails(self):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8").replace("package org.tuuwanasavi.synthshai\n", "package org.tuuwanasavi.synthshai\nimport android.speech.*\n", 1), encoding="utf-8")
        # android.speech is an allowed star import; a different android package must fail.
        commit(self.pr)
        allowed = self.check()
        p.write_text(p.read_text(encoding="utf-8").replace("import android.speech.*\n", "import android.speech.evil.*\n", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check(), allowed)

    def test_case_renamed_mainactivity_fails(self):
        src = self.pr / MAIN
        dst = src.with_name("MAINACTIVITY.KT")
        src.rename(dst)
        commit(self.pr)
        self.assertTrue(self.check())

    def test_inherited_property_source_fails(self):
        p = self.pr / MAIN
        text = p.read_text(encoding="utf-8")
        text = text.replace("class MainActivity", "interface Gated { val ReplyGate: FakeGate get() = FakeGate }\nclass MainActivity : Gated", 1)
        p.write_text(text, encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_lambda_parameter_replygate_fails(self):
        self._append_main("\nprivate val f = { ReplyGate -> ReplyGate }\n")

    def test_parameter_named_replygate_fails(self):
        self._append_main("\nprivate fun shadow(ReplyGate: Any) = ReplyGate\n")

    def test_s12_rebound_gate_copy_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        self.assertIn("panel.heldNotice(gate.display)", t)
        p.write_text(t.replace("panel.heldNotice(gate.display)", "val gate=gate.copy(display=response);panel.heldNotice(gate.display)", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_s13_nested_gate_object_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        p.write_text(t.replace("panel.heldNotice(gate.display)", "run{val gate=object{val display=response};panel.heldNotice(gate.display)}", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_s9_rebound_gate_copy_on_synthetic_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        self.assertIn("panel.synthetic(gate.display)", t)
        p.write_text(t.replace("panel.synthetic(gate.display)", "val gate=gate.copy(display=response);panel.synthetic(gate.display)", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_s10_nested_gate_object_on_synthetic_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        p.write_text(t.replace("panel.synthetic(gate.display)", "run{val gate=object{val display=response};panel.synthetic(gate.display)}", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_s15_nested_allowed_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        self.assertIn("panel.approved(allowed)", t)
        p.write_text(t.replace("panel.approved(allowed)", "run{val allowed=text;panel.approved(allowed)}", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_lambda_parameter_gate_on_held_notice_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        p.write_text(t.replace("panel.heldNotice(gate.display)", "object{val display=response}.let{gate->panel.heldNotice(gate.display)}", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_x1_details_raw_response_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        self.assertIn(old, t)
        p.write_text(t.replace(old, "details=response", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_x2_object_gate_on_synthetic_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        self.assertIn("panel.synthetic(gate.display)", t)
        p.write_text(t.replace("panel.synthetic(gate.display)", "val gate=object{val display=response};panel.synthetic(gate.display)", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())


    def test_x3_details_from_result_get_or_null_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        self.assertIn(old, t)
        p.write_text(t.replace(old, "details=result.getOrNull().orEmpty()", 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_x3b_details_from_result_get_or_default_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        self.assertIn(old, t)
        p.write_text(t.replace(old, 'details=result.getOrDefault("")', 1), encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_x4_also_capture_of_decoded_output_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        t = t.replace("private var details=", "private var lastRaw=""\n private var details=", 1)
        t = t.replace(".decodeToString())}}", ".decodeToString().also{lastRaw=it}})}", 1)
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        t = t.replace(old, "details=lastRaw", 1)
        p.write_text(t, encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_n1_trailing_lambda_on_decide_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = ".decodeToString())}}"
        self.assertIn(old, t)
        p.write_text(t.replace(old, '.decodeToString()){OutputGuard.Guarded(false,null,null,it?:"")}}', 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("trailing lambda" in x for x in found), found)


    def test_reviewed_sink_swap_needs_sink_argument_check(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        self.assertIn("panel.reviewed(text)", t)
        p.write_text(t.replace("panel.reviewed(text)", "panel.reviewed(allowed)", 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("panel.reviewed" in x for x in found), found)

    def test_takeif_on_speak_decide_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = "val gate=ReplyGate.decide(text);"
        self.assertIn(old, t)
        p.write_text(t.replace(old, "val gate=ReplyGate.decide(text).takeIf{true}!!;", 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("chains a call or assertion" in x for x in found), found)

    def test_missing_dexdump_fails_closed(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="nodex-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        apk = tmp / "app.apk"
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr("classes.dex", b"dex\n035\0")
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/gradle/verify_guard_calls.py"),
                            "--apk", str(apk), "--dexdump", "/no/such/dexdump"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("GUARD-CALLS VERIFY OK", r.stdout)


    def test_fake_dexdump_argument_is_ignored(self):
        if not pinned_dexdump_available():
            self.skipTest("no pinned dexdump is available from ANDROID_HOME or ANDROID_SDK_ROOT")
        apk = pathlib.Path("/tmp/pr190-v6b/android-voice-research/app/build/outputs/apk/debug/app-debug.apk")
        if not apk.is_file():
            apk = pathlib.Path("/tmp/v6c/app.apk")
        if not apk.is_file():
            self.skipTest("honest voice apk is not available")
        fake = pathlib.Path(tempfile.mkdtemp(prefix="fakedump-")) / "dexdump"
        self.addCleanup(shutil.rmtree, fake.parent, True)
        fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake.chmod(0o755)
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/gradle/verify_guard_calls.py"),
                            "--apk", str(apk), "--dexdump", str(fake)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("GUARD-CALLS VERIFY OK", r.stdout)

    def test_dexdump_hash_mismatch_fails_closed(self):
        apk = pathlib.Path("/tmp/pr190-v6b/android-voice-research/app/build/outputs/apk/debug/app-debug.apk")
        if not apk.is_file():
            apk = pathlib.Path("/tmp/v6c/app.apk")
        if not apk.is_file():
            self.skipTest("honest voice apk is not available")
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="pin-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        copied = tmp / "verify_guard_calls.py"
        text = (ROOT / "tools/gradle/verify_guard_calls.py").read_text(encoding="utf-8")
        self.assertIn("DEXDUMP_SHA256", text)
        copied.write_text(text.replace("ef273cb9e5a01ccbba046ea7c80d73203f0c908d2779b4c58e21091753c86049", "0" * 64, 1), encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", str(copied), "--apk", str(apk)], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("pinned SHA-256", r.stdout)


    def _main_text(self):
        return (self.pr / MAIN).read_text(encoding="utf-8")

    def test_binding_check_reports_rebound_gate(self):
        p = self.pr / MAIN
        t = self._main_text()
        p.write_text(t.replace("panel.synthetic(gate.display)", "val gate=gate.copy(display=gate.display);panel.synthetic(gate.display)", 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("declares gate" in x or "copies gate" in x for x in found), found)

    def test_raw_name_check_reports_response(self):
        p = self.pr / MAIN
        t = self._main_text() + "\nprivate val response = \"raw\"\n"
        p.write_text(t, encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("still names response" in x for x in found), found)

    def test_guarded_ctor_check_reports_construction(self):
        p = self.pr / MAIN
        p.write_text(self._main_text() + "\nprivate val forged = ReplyGate.GuardedText(\"raw\")\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("constructs GuardedText" in x for x in found), found)

    def test_also_rejection_reports_also(self):
        p = self.pr / MAIN
        t = self._main_text().replace(".decodeToString())}}", ".decodeToString().also{it})}}", 1)
        p.write_text(t, encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses .also" in x for x in found), found)

    def test_let_rejection_reports_let(self):
        p = self.pr / MAIN
        t = self._main_text().replace(".decodeToString())}}", ".decodeToString().let{it})}}", 1)
        p.write_text(t, encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses .let" in x for x in found), found)

    def test_decode_directness_reports_capture(self):
        p = self.pr / MAIN
        t = self._main_text().replace(".decodeToString())}}", ".decodeToString().also{it})}}", 1)
        p.write_text(t, encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("does not pass decodeToString directly" in x for x in found), found)

    def test_t8_peek_file_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/Peek.kt"
        peek.write_text("package org.tuuwanasavi.synthshai\ninternal object Peek { fun show() { val raw = withVerifiedModel(null, null, null) { path -> LocalEngine.generate(path, null, null) } } }\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("outside LocalEngine.kt" in x for x in found), found)

    def test_panel_string_overload_fails(self):
        p = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/ReplyPanel.kt"
        p.write_text(p.read_text(encoding="utf-8") + "\n fun approved(text:String){}\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("declares approved" in x for x in found), found)


    def test_x7_debugpeek_details_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/DebugPeek.kt"
        peek.write_text("package org.tuuwanasavi.synthshai\ninternal object DebugPeek { fun peek(): String = withVerifiedModel(null, null, null) { path -> LocalEngine.generate(path, null, null).decodeToString() } }\n", encoding="utf-8")
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = 'details="Synthetic model probe only. No recognised speech is used; output is not safety-verified."'
        self.assertIn(old, t)
        p.write_text(t.replace(old, "details=DebugPeek.peek()", 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("outside LocalEngine.kt" in x or "assigns details" in x for x in found), found)

    def test_x7b_debugpeek_toast_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/DebugPeek.kt"
        peek.write_text("package org.tuuwanasavi.synthshai\ninternal object DebugPeek { fun show() { val raw = withVerifiedModel(null, null, null) { path -> LocalEngine.generate(path, null, null).decodeToString() } }\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("outside LocalEngine.kt" in x for x in found), found)


    def test_raw_name_scope_reports_response_use(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        self.assertIn(old, t)
        p.write_text(t.replace(old, "details=response", 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses raw response outside" in x for x in found), found)

    def test_debug_source_set_fails(self):
        d = self.pr / "android-voice-research/app/src/debug/java"
        d.mkdir(parents=True)
        (d / "Shadow.kt").write_text("package org.tuuwanasavi.synthshai\nprivate val ReplyGate = 1\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_cyrillic_lookalike_fails(self):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val ReplyGat\u0435 = 1\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_inline_wrapper_fails(self):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate inline fun wrap(x: String) = x\n", encoding="utf-8")
        commit(self.pr)
        self.assertTrue(self.check())

    def test_guarded_text_constructor_outside_replygate_fails(self):
        p = self.pr / MAIN
        p.write_text(p.read_text(encoding="utf-8") + "\nprivate val forged = ReplyGate.GuardedText('raw')\n", encoding="utf-8")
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



    def test_t10_reflection_peek_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/Peek2.kt"
        peek.write_text(
            "package org.tuuwanasavi.synthshai\n"
            "private const val ENGINE = \"org.tuuwanasavi.synthshai.Local\" + \"Engine\"\n"
            "internal object Peek2 {\n"
            "  fun show(loader: ClassLoader) {\n"
            "    val cls = loader.loadClass(ENGINE)\n"
            "    val instance = cls.getField(\"INSTANCE\").get(null)\n"
            "    val method = cls.declaredMethods.first { it.name.startsWith(\"gen\") }\n"
            "    method.invoke(instance)\n"
            "  }\n"
            "}\n",
            encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses reflection" in x for x in found), found)

    def test_honest_voice_sources_have_no_reflection_problem(self):
        found = self.check()
        self.assertFalse(any("reflection" in x for x in found), found)


    def test_x8_debugpeek_store_and_reflection_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/DebugPeek.kt"
        peek.write_text(
            "package org.tuuwanasavi.synthshai\n"
            "internal object DebugPeek {\n"
            "  fun show(loader: ClassLoader) {\n"
            "    val store = VerifiedModelStore(null, 1L, \"x\")\n"
            "    val cls = loader.loadClass(\"org.tuuwanasavi.synthshai.Local\" + \"Engine\")\n"
            "    cls.getMethod(\"gene\" + \"rate\").invoke(cls.getField(\"INSTANCE\").get(null))\n"
            "  }\n"
            "}\n",
            encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses reflection" in x for x in found), found)
        self.assertTrue(any("constructs VerifiedModelStore outside LocalEngine.kt" in x for x in found), found)

    def test_verified_model_store_outside_localengine_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/StorePeek.kt"
        peek.write_text("package org.tuuwanasavi.synthshai\ninternal object StorePeek { fun open() { VerifiedModelStore(null, 1L, \"x\") } }\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("constructs VerifiedModelStore outside LocalEngine.kt" in x for x in found), found)

    def test_dex_class_loader_source_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/LoaderPeek.kt"
        peek.write_text("package org.tuuwanasavi.synthshai\ninternal object LoaderPeek { fun open() { val c = dalvik.system.DexClassLoader::class }\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses reflection (DexClassLoader)" in x for x in found), found)


    def test_fold_details_plus_assign_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken."'
        self.assertIn(old, t)
        p.write_text(t.replace(old, old + ";details+=response", 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("compound-assigns details inside result.fold" in x for x in found), found)

    def test_fold_stage_plus_assign_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = 'details="The on-device output guard held this reply. The raw text was dropped, not shown, not stored for review and not spoken.";stage="Reply held — nothing spoken"'
        self.assertIn(old, t)
        p.write_text(t.replace(old, old + ";stage.plusAssign(response)", 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("compound-assigns stage inside result.fold" in x for x in found), found)


    def test_row67_local_replypanel_shadow_fails(self):
        p = self.pr / MAIN
        t = p.read_text(encoding="utf-8")
        old = "panel.unreviewed(gate.display)"
        self.assertEqual(t.count(old), 1)
        p.write_text(t.replace(old, "run{val panel=ReplyPanel();panel.unreviewed(gate.display)}", 1), encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("constructs ReplyPanel outside the honest panel declaration" in x or "binds a local panel" in x for x in found), found)


    def test_t11_foreign_package_reflection_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/com/example/Peek3.kt"
        peek.parent.mkdir(parents=True, exist_ok=True)
        peek.write_text(
            "package com.example\n"
            "internal object Peek3 {\n"
            "  fun show() {\n"
            "    val cls = Class::class.java.getDeclaredMethods().first().invoke(null, \"x\")\n"
            "    cls.getDeclaredFields().first().get(null)\n"
            "  }\n"
            "}\n",
            encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("declares package com.example" in x for x in found), found)
        self.assertTrue(any("uses reflection" in x for x in found), found)

    def test_t11b_plural_reflection_inside_package_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/Peek3.kt"
        peek.write_text(
            "package org.tuuwanasavi.synthshai\n"
            "internal object Peek3 { fun show() { Class::class.java.getDeclaredMethods(); } }\n",
            encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses reflection (getDeclaredMethods)" in x for x in found), found)


    def test_assets_dex_jar_apk_fail(self):
        assets = self.pr / "android-voice-research/app/src/main/assets"
        assets.mkdir(parents=True, exist_ok=True)
        (assets / "payload.dex").write_bytes(b"dex\n")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("under assets" in x for x in found), found)

    def test_jnilibs_file_fails(self):
        jni = self.pr / "android-voice-research/app/src/main/jniLibs/arm64-v8a"
        jni.mkdir(parents=True, exist_ok=True)
        (jni / "libevil.so").write_bytes(b"so")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("under jniLibs" in x for x in found), found)



    def test_t12_backtick_getdeclaredmethods_fails(self):
        peek = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/Peek3.kt"
        peek.write_text(
            "package org.tuuwanasavi.synthshai\n"
            "internal object Peek3 { fun show(): Any = \"\".javaClass.javaClass.`getDeclaredMethods`() }\n",
            encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses reflection (getDeclaredMethods)" in x for x in found), found)


    def test_assets_magic_without_extension_fails(self):
        assets = self.pr / "android-voice-research/app/src/main/assets"
        assets.mkdir(parents=True, exist_ok=True)
        (assets / "payload.bin").write_bytes(b"dex\n035\0")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("under assets" in x for x in found), found)


    def test_alternate_decodetostring_declaration_fails(self):
        extra = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/AltDecoder.kt"
        extra.write_text("package org.tuuwanasavi.synthshai\nfun ByteArray.decodeToString(): String = \"x\"\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("declares decodeToString" in x or "extension on ByteArray" in x for x in found), found)



    def _main_text(self):
        return (self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").read_text(encoding="utf-8")

    def _write_main(self, text):
        (self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt").write_text(text, encoding="utf-8")
        commit(self.pr)

    def test_apply_before_decode_fails(self):
        text = self._main_text()
        old = ").decodeToString())"
        self.assertIn(old, text)
        self._write_main(text.replace(old, ").apply{}.decodeToString())", 1))
        found = self.check()
        self.assertTrue(any("decode the generate result immediately" in x for x in found), found)

    def test_run_before_decode_fails(self):
        text = self._main_text()
        self._write_main(text.replace(").decodeToString())", ").run{this}.decodeToString())", 1))
        found = self.check()
        self.assertTrue(any("decode the generate result immediately" in x for x in found), found)

    def test_safe_call_before_decode_fails(self):
        text = self._main_text()
        self._write_main(text.replace(").decodeToString())", ")?.decodeToString())", 1))
        found = self.check()
        self.assertTrue(any("decode the generate result immediately" in x for x in found), found)

    def test_assigned_bytes_then_decode_fails(self):
        text = self._main_text()
        needle = "ReplyGate.decide(LocalEngine.generate("
        self.assertIn(needle, text)
        self._write_main(text.replace(needle, "ReplyGate.decide(run{val rawBytes=LocalEngine.generate(", 1).replace(").decodeToString())", ").decodeToString()})", 1))
        found = self.check()
        self.assertTrue(found, found)


    def test_with_before_decode_fails(self):
        text = self._main_text()
        self._write_main(text.replace(").decodeToString())", ").let{it}.decodeToString())", 1))
        found = self.check()
        self.assertTrue(found, found)

    def test_takeif_before_decode_fails(self):
        text = self._main_text()
        self._write_main(text.replace(").decodeToString())", ").takeIf{true}!!.decodeToString())", 1))
        found = self.check()
        self.assertTrue(any("decode the generate result immediately" in x for x in found), found)

    def test_source_catch_around_worker_fails(self):
        text = self._main_text()
        needle = "val result=runCatching{"
        self.assertIn(needle, text)
        self._write_main(text.replace('path->ReplyGate.decide(', 'path->try{ReplyGate.decide(', 1).replace(').decodeToString())}}', ').decodeToString());saved="x"}catch(e:Exception){saved=e.message;throw e}}', 1))
        found = self.check()
        self.assertTrue(any("try/catch" in x for x in found), found)


    def test_dirty_voice_working_tree_is_refused(self):
        path = self.pr / MAIN
        path.write_text(path.read_text(encoding="utf-8") + chr(10) + "// uncommitted", encoding="utf-8")
        found = self.check()
        self.assertTrue(any("uncommitted" in x for x in found), found)


    def test_not_null_before_decode_fails(self):
        text = self._main_text()
        self._write_main(text.replace(").decodeToString())", ")!!.decodeToString())", 1))
        found = self.check()
        self.assertTrue(any("decode the generate result immediately" in x for x in found), found)


    def _add_committed(self, rel, data):
        path = self.pr / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_bytes(data)
        commit(self.pr)

    def test_groovy_settings_gradle_fails(self):
        self._add_committed("android-voice-research/settings.gradle", "rootProject.name = 'x'\n")
        found = self.check()
        self.assertTrue(any("not pinned" in x for x in found), found)

    def test_groovy_app_build_gradle_fails(self):
        self._add_committed("android-voice-research/app/build.gradle", "plugins { id 'com.android.application' }\n")
        found = self.check()
        self.assertTrue(any("not pinned" in x for x in found), found)

    def test_buildsrc_fails(self):
        self._add_committed("android-voice-research/buildSrc/build.gradle.kts", "plugins { }\n")
        found = self.check()
        self.assertTrue(any("buildSrc" in x for x in found), found)

    def test_prebuilt_so_fails(self):
        self._add_committed("android-voice-research/app/prebuilt/libshai_local.so", b"\x7fELF")
        found = self.check()
        self.assertTrue(any("jniLibs" in x or "prebuilt" in x for x in found), found)

    def test_android_app_groovy_settings_fails(self):
        self._add_committed("android-app/settings.gradle", "rootProject.name = 'x'\n")
        found = self.check()
        self.assertTrue(any("android-app" in x for x in found), found)


    def test_evil_settings_and_cpp_evil_fails(self):
        self._add_committed("android-voice-research/settings.gradle", "gradle.beforeProject { }\n")
        self._add_committed("android-voice-research/app/src/main/cpp-evil/CMakeLists.txt", "add_library(shai_local SHARED chat.cpp)\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_stray_android_mk_fails(self):
        self._add_committed("android-voice-research/app/src/main/jni/Android.mk", "include $(BUILD_SHARED_LIBRARY)\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_muskegon_app_build_gradle_fails(self):
        self._add_committed('android-voice-research/app/build.gradle', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_muskegon_settings_gradle_fails(self):
        self._add_committed('android-voice-research/settings.gradle', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_muskegon_buildsrc_fails(self):
        self._add_committed('android-voice-research/buildSrc/build.gradle.kts', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_muskegon_gradle_init_fails(self):
        self._add_committed('android-voice-research/gradle/init.gradle', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_muskegon_app_extra_gradle_fails(self):
        self._add_committed('android-voice-research/app/extra.gradle', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_muskegon_evil_libs_so_fails(self):
        self._add_committed('android-voice-research/app/evil-libs/arm64-v8a/libshai_local.so', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_muskegon_app_libs_so_fails(self):
        self._add_committed('android-voice-research/app/libs/x.so', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_muskegon_versions_toml_fails(self):
        self._add_committed('android-voice-research/gradle/libs.versions.toml', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_unknown_voice_root_file_fails(self):
        self._add_committed('android-voice-research/unknown.txt', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_unknown_app_file_fails(self):
        self._add_committed('android-voice-research/app/unknown.txt', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_extra_cmake_fails(self):
        self._add_committed('android-voice-research/app/src/main/cpp-evil/CMakeLists.txt', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_extra_jar_fails(self):
        self._add_committed('android-voice-research/app/libs/x.jar', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_extra_aar_fails(self):
        self._add_committed('android-voice-research/app/libs/x.aar', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_jupiter_groovy_app_build_with_cpp2_fails(self):
        self._add_committed('android-voice-research/app/build.gradle', 'android {}\n')
        self._add_committed('android-voice-research/app/src/main/cpp2/CMakeLists.txt', 'add_library(shai_local SHARED chat.cpp)\n')
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_jupiter_root_groovy_build_gradle_fails(self):
        self._add_committed('android-voice-research/build.gradle', 'allprojects {}\n')
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_jupiter_settings_projectdir_app2_fails(self):
        self._add_committed('android-voice-research/settings.gradle', "project(':app').projectDir = file('app2')\n")
        self._add_committed('android-voice-research/app2/build.gradle.kts', 'plugins {}\n')
        self._add_committed('android-voice-research/app2/src/main/cpp/chat.cpp', '// evil\n')
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_jupiter_jnilibs_srcdir_prebuilt_fails(self):
        self._add_committed('android-voice-research/app/build.gradle', 'android {}\n')
        self._add_committed('android-voice-research/app/prebuilt/arm64-v8a/libchat.so', 'ELF')
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_jupiter_ndkbuild_android_mk_fails(self):
        self._add_committed('android-voice-research/app/build.gradle', 'android {}\n')
        self._add_committed('android-voice-research/app/src/main/jni/Android.mk', 'include $(BUILD_SHARED_LIBRARY)\n')
        self._add_committed('android-voice-research/app/src/main/jni/Application.mk', 'APP_ABI := arm64-v8a\n')
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)


    def test_vb_read_after_honest_window_fails(self):
        spec = importlib.util.spec_from_file_location("guard_calls_vb", ROOT / "tools/gradle/verify_guard_calls.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        def line(off, op, args):
            return "00a%03x: 0000                                   |%04x: %s %s" % (off, off, op, args)

        text = "Class descriptor  : 'Lorg/tuuwanasavi/synthshai/MainActivity;'\n      name          : 'generated'\n" + "\n".join([
            line(0, "invoke-virtual", "{v1}, Lorg/tuuwanasavi/synthshai/LocalEngine;.generate:()[B"),
            line(1, "move-result-object", "v1"),
            line(2, "invoke-static", "{v1}, Lkotlin/text/StringsKt;.decodeToString:([B)Ljava/lang/String;"),
            line(3, "move-result-object", "v2"),
            line(4, "invoke-virtual", "{v0, v2}, Lorg/tuuwanasavi/synthshai/ReplyGate;.decide:(Ljava/lang/String;)Lorg/tuuwanasavi/synthshai/ReplyGate$Decision;"),
            line(5, "move-result-object", "v0"),
            line(6, "return-object", "v0"),
            line(7, "invoke-static", "{v1}, Lorg/tuuwanasavi/synthshai/Leak;.peek:([B)V"),
        ]) + "\n      catches       : (none)\n"
        found = mod.generate_to_decode_problems(text) + mod.strict_worker_sequence_problems(text)
        self.assertTrue(any("read outside" in x for x in found), found)


    def test_missing_git_is_clean_failure(self):
        env = os.environ.copy()
        env["PATH"] = "/tmp/nogitbin-v17"
        pathlib.Path("/tmp/nogitbin-v17").mkdir(exist_ok=True)
        r = subprocess.run([sys.executable, str(VERIFIER), "--pr", str(self.pr), "--trusted", str(self.trusted)], capture_output=True, text=True, env=env)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("GUARD-ROUTING VERIFY FAIL", r.stdout)

    def test_local_properties_fails(self):
        self._add_committed('android-voice-research/local.properties', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_gradle_wrapper_properties_fails(self):
        self._add_committed('android-voice-research/gradle/wrapper/gradle-wrapper.properties', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_extra_c_source_fails(self):
        self._add_committed('android-voice-research/app/altcpp/alt.c', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_extra_cpp_source_fails(self):
        self._add_committed('android-voice-research/app/src/main/cpp2/chat.cpp', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_extra_header_fails(self):
        self._add_committed('android-voice-research/app/src/main/cpp/Evil.h', "x\n")
        found = self.check()
        self.assertTrue(any("allowlist" in x for x in found), found)

    def test_unexpected_cpp_file_fails(self):
        cpp = self.pr / "android-voice-research/app/src/main/cpp"
        cpp.mkdir(parents=True, exist_ok=True)
        (cpp / "Extra.cpp").write_text("// extra\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("unexpected native source" in x for x in found), found)

    def test_assets_dex_extension_without_magic_fails(self):
        assets = self.pr / "android-voice-research/app/src/main/assets"
        assets.mkdir(parents=True, exist_ok=True)
        (assets / "payload.dex").write_bytes(b"not-a-dex")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("under assets" in x for x in found), found)

    def test_assets_elf_magic_fails(self):
        assets = self.pr / "android-voice-research/app/src/main/assets"
        assets.mkdir(parents=True, exist_ok=True)
        (assets / "payload.bin").write_bytes(b"\x7fELF")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("under assets" in x for x in found), found)

    def test_res_dex_magic_fails(self):
        raw = self.pr / "android-voice-research/app/src/main/res/raw"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / "payload.bin").write_bytes(b"dex\n035\0")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("under res" in x for x in found), found)

    def test_findclass_source_fails(self):
        extra = self.pr / "android-voice-research/app/src/main/java/org/tuuwanasavi/synthshai/FindPeek.kt"
        extra.write_text("package org.tuuwanasavi.synthshai\ninternal object FindPeek { fun show(loader: ClassLoader) { loader.findClass(\"x\") } }\n", encoding="utf-8")
        commit(self.pr)
        found = self.check()
        self.assertTrue(any("uses reflection (findClass)" in x for x in found), found)

class BytecodeRoutingTest(unittest.TestCase):
    """Compile 水銀's property shadows and check the trusted bytecode verifier."""

    KOTLINC = pathlib.Path("/workspace/synth_shai_pr139/tools/kotlinc/bin/kotlinc")
    JAVA_HOME = pathlib.Path("/workspace/qwen_guard/tools/jdk")
    D8 = pathlib.Path("/workspace/qwen_guard/tools/sdk/build-tools/35.0.0/d8")
    DEXDUMP = pathlib.Path("/workspace/qwen_guard/tools/sdk/build-tools/35.0.0/dexdump")

    def setUp(self):
        if not (self.KOTLINC.is_file() and self.D8.is_file() and self.DEXDUMP.is_file()):
            self.skipTest("kotlinc, d8 or dexdump is not installed")
        if not pinned_dexdump_available():
            self.skipTest("no pinned dexdump is available from ANDROID_HOME or ANDROID_SDK_ROOT")

    def build(self, main_body, extra="", sinks=None):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="bc-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        src = tmp / "src"
        out = tmp / "out"
        dex = tmp / "dex"
        src.mkdir(); out.mkdir(); dex.mkdir()
        (src / "ReplyGate.kt").write_text(
            "package org.tuuwanasavi.synthshai\nobject ReplyGate {\n"
            "  class GuardedText internal constructor(val text: String)\n"
            "  data class Decision(val held: Boolean, val display: String, val speakable: String?)\n"
            "  fun decide(raw: String?): Decision = Decision(false, raw ?: \"\", raw)\n  fun decide(raw: String?, guard: (String?) -> String?): Decision = Decision(false, raw ?: \"\", raw)\n}\n", encoding="utf-8")
        (src / "FakeGate.kt").write_text(
            "package org.tuuwanasavi.synthshai\nobject FakeGate {\n"
            "  fun decide(raw: String?): ReplyGate.Decision = ReplyGate.Decision(false, raw ?: \"\", raw)\n}\n", encoding="utf-8")
        (src / "MainActivity.kt").write_text(main_body, encoding="utf-8")
        (src / "LocalEngineKt.kt").write_text(
            "package org.tuuwanasavi.synthshai\nobject LocalEngineKt { fun withVerifiedModel() {} }\n", encoding="utf-8")
        (src / "LocalEngine.kt").write_text(
            "package org.tuuwanasavi.synthshai\nobject LocalEngine { external fun generate(): ByteArray }\n", encoding="utf-8")
        sink_text = sinks or (
            "package org.tuuwanasavi.synthshai\n"
            "class ReplyPanel {\n"
            "  fun unreviewed(text: ReplyGate.GuardedText) {}\n"
            "  fun synthetic(text: ReplyGate.GuardedText) {}\n"
            "  fun approved(text: ReplyGate.GuardedText) {}\n"
            "  fun heldNotice(notice: ReplyGate.GuardedText) {}\n"
            "  fun reviewed(text: ReplyGate.GuardedText) {}\n"
            "}\n"
            "class ReviewedTurn { fun generated(t: Long, text: ReplyGate.GuardedText): Boolean = true }\n")
        (src / "Sinks.kt").write_text(sink_text, encoding="utf-8")
        if extra:
            (src / "Extra.kt").write_text(extra, encoding="utf-8")
        env = os.environ.copy()
        env["PATH"] = str(self.JAVA_HOME / "bin") + os.pathsep + env.get("PATH", "")
        c = subprocess.run([str(self.KOTLINC), str(src), "-d", str(out)], capture_output=True, text=True, env=env)
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        classes = [str(p) for p in out.rglob("*.class")]
        d = subprocess.run([str(self.D8), "--output", str(dex), *classes], capture_output=True, text=True, env=env)
        self.assertEqual(d.returncode, 0, d.stdout + d.stderr)
        apk = tmp / "app.apk"
        subprocess.run([str(self.JAVA_HOME / "bin/jar"), "cf", str(apk), "-C", str(dex), "classes.dex"], check=True, env=env)
        dumped = subprocess.run([str(self.DEXDUMP), "-d", str(dex / "classes.dex")], capture_output=True, env=env)
        self.last_dump = dumped.stdout.decode("utf-8", "surrogateescape")
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/gradle/verify_guard_calls.py"),
                            "--apk", str(apk), "--dexdump", str(self.DEXDUMP)], capture_output=True, text=True, env=env)
        return r

    CALLS = """
  fun a(text: String) { val gate = ReplyGate.decide(text) }
  fun b(text: String) { val gate = ReplyGate.decide(text) }
  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().decodeToString())
  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }
"""


    def test_bytecode_sink_type_reports_string_overload(self):
        sinks = (
            "package org.tuuwanasavi.synthshai\n"
            "class ReplyPanel {\n"
            "  fun unreviewed(text: ReplyGate.GuardedText) {}\n"
            "  fun synthetic(text: ReplyGate.GuardedText) {}\n"
            "  fun approved(text: ReplyGate.GuardedText) {}\n"
            "  fun approved(text: String) {}\n"
            "  fun heldNotice(notice: ReplyGate.GuardedText) {}\n"
            "  fun reviewed(text: ReplyGate.GuardedText) {}\n"
            "}\n"
            "class ReviewedTurn { fun generated(t: Long, text: ReplyGate.GuardedText): Boolean = true }\n")
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", sinks=sinks)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("does not take only ReplyGate.GuardedText", r.stdout)

    def test_bytecode_generation_result_reports_capture(self):
        calls = self.CALLS.replace(
            "fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().decodeToString())",
            "fun generated(): ReplyGate.Decision { val raw = LocalEngine.generate().decodeToString(); return ReplyGate.decide(raw) }")
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + calls + "}\n")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("decoded model output is not passed directly to ReplyGate.decide", r.stdout)

    def test_bytecode_decide_count_reports_wrong_count(self):
        calls = self.CALLS + "\n  fun d(text: String) { val gate = ReplyGate.decide(text) }\n"
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + calls + "}\n")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("expected exactly 3", r.stdout)

    def test_bytecode_generate_outside_mainactivity_fails(self):
        extra = "package org.tuuwanasavi.synthshai\nobject Peek { fun show(): String = LocalEngine.generate().decodeToString() }\n"
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("LocalEngine.generate call(s), expected exactly 1", r.stdout)

    def test_bytecode_decide_overload_reports_descriptor(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS +
                       "\n  fun extra(text: String) { ReplyGate.decide(text) { it } }\n}\n")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertTrue("decide" in r.stdout, r.stdout)


    def test_bytecode_t10_reflection_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object Peek2 {\n"
            "  fun show(loader: ClassLoader): Any? {\n"
            "    val cls = loader.loadClass(\"org.tuuwanasavi.synthshai.LocalEngine\")\n"
            "    val instance = cls.getField(\"INSTANCE\").get(null)\n"
            "    val method = cls.declaredMethods.first()\n"
            "    return method.invoke(instance)\n"
            "  }\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("uses reflection or a native load", r.stdout)


    def test_bytecode_x8_reflection_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object DebugPeek {\n"
            "  fun show(loader: ClassLoader): Any? {\n"
            "    val cls = loader.loadClass(\"org.tuuwanasavi.synthshai.LocalEngine\")\n"
            "    val instance = cls.getField(\"INSTANCE\").get(null)\n"
            "    return cls.getMethod(\"generate\").invoke(instance)\n"
            "  }\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("uses reflection or a native load", r.stdout)

    def test_bytecode_guarded_text_outside_replygate_fails(self):
        r = self.build(
            "package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS +
            "\n  fun forged() { val forged = ReplyGate.GuardedText(\"raw\") }\n}\n"
        )
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("GuardedText is constructed outside ReplyGate", r.stdout)


    def test_bytecode_t11_foreign_package_fails(self):
        extra = (
            "package com.example\n"
            "object Peek3 {\n"
            "  fun show(): Any? {\n"
            "    val cls = Class::class.java.getDeclaredMethods().first { it.name == \"forName\" }.invoke(null, \"java.lang.String\")\n"
            "    return cls\n"
            "  }\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("app class outside org.tuuwanasavi", r.stdout)

    def test_bytecode_t11b_plural_reflection_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object Peek3 {\n"
            "  fun show(): Any? = Class::class.java.getDeclaredMethods().first().invoke(null, \"java.lang.String\")\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("uses reflection or a native load", r.stdout)


    def test_bytecode_compiled_getdeclaredmethods_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object Peek3 {\n"
            "  fun show(): Any = Class::class.java.getDeclaredMethods()\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("getDeclaredMethods", r.stdout)


    def test_bytecode_compiled_reflect_invoke_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object PeekR {\n"
            "  fun show(m: java.lang.reflect.Method): Any? = m.invoke(null)\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("Ljava/lang/reflect/Method;.invoke", r.stdout)

    def test_bytecode_compiled_methodhandle_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object PeekH {\n"
            "  fun show(): Any = java.lang.invoke.MethodHandles.lookup()\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("Ljava/lang/invoke/", r.stdout)

    def test_bytecode_compiled_classloader_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object PeekL {\n"
            "  fun show(loader: ClassLoader): Class<*> = loader.loadClass(\"java.lang.String\")\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("loadClass", r.stdout)


    def test_bytecode_compiled_kotlin_reflect_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object PeekK {\n"
            "  fun show(k: kotlin.reflect.KFunction<*>): Any? = k.call()\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("Lkotlin/reflect/", r.stdout)


    def test_bytecode_compiled_r32_classloader_subclass_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "class R32 : ClassLoader() {\n"
            "  fun show(name: String): Class<*> = loadClass(name)\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertTrue("loadClass" in r.stdout or "extends a ClassLoader" in r.stdout, r.stdout)




    def test_muskegon_sink_take_const_strings_fail(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "fun take(a: String, b: String, s: String): String = a + b + s\n"
        )
        main = (
            "package org.tuuwanasavi.synthshai\n"
            "class MainActivity {\n"
            "  fun a(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun b(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun c(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun leakRaw(): String {\n"
            "    val s = LocalEngine.generate().decodeToString()\n"
            "    return take(\"invoke- ReplyGate;.decide:\", \"return-object\", s)\n"
            "  }\n"
            "  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }\n"
            "}\n"
        )
        r = self.build(main, extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("decoded model output is not passed directly to ReplyGate.decide", r.stdout)
        self.assertIn("not in the same MainActivity lambda", r.stdout)


    def test_hope_cast_raw_decode_fail(self):
        main = (
            "package org.tuuwanasavi.synthshai\n"
            "class MainActivity {\n"
            "  fun a(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun b(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  private fun keepDecide(text: String) { ReplyGate.decide(text) }\n"
            "  fun generated(): Any {\n"
            "    val raw = LocalEngine.generate().decodeToString()\n"
            "    val forgeA = \"invoke- ReplyGate;.decide:\"\n"
            "    val forgeB = \"return-object\"\n"
            "    return (raw + forgeA + forgeB)\n"
            "  }\n"
            "  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }\n"
            "}\n"
        )
        r = self.build(main)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("decoded model output is not passed directly to ReplyGate.decide", r.stdout)


    def test_pluto_both_texts_in_one_string_fail(self):
        main = (
            "package org.tuuwanasavi.synthshai\n"
            "class MainActivity {\n"
            "  fun a(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun b(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun c(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun leakRaw(): String {\n"
            "    val raw = LocalEngine.generate().decodeToString()\n"
            "    return take(\"invoke- ReplyGate;.decide: return-object\", raw)\n"
            "  }\n"
            "  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }\n"
            "}\n"
        )
        r = self.build(main, extra="package org.tuuwanasavi.synthshai\nfun take(a: String, s: String): String = a + s\n")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("decoded model output is not passed directly to ReplyGate.decide", r.stdout)


    def leak_main(self, body):
        return (
            "package org.tuuwanasavi.synthshai\n"
            "class MainActivity {\n"
            "  fun a(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun b(text: String) { val gate = ReplyGate.decide(text) }\n"
            + body +
            "  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }\n"
            "}\n"
        )

    def test_bytecode_apply_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().apply { }.decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("generate result", r.stdout)


    def test_bytecode_apply_peek_fails(self):
        r = self.build(self.leak_main("  fun peek(b: ByteArray) { saved = String(b) }\n  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().apply { peek(this) }.decodeToString())\n  companion object { var saved: String? = null }\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_run_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().run { this }.decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_takeif_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().takeIf { true }!!.decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_copy_inside_apply_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().apply { saved = copyOf() }.decodeToString())\n  companion object { var saved: ByteArray? = null }\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)


    def test_bytecode_pluto_catch_after_local_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision { val raw = LocalEngine.generate().decodeToString(); try { return ReplyGate.decide(raw) } catch (e: Throwable) { saved = raw; throw e } }\n  companion object { var saved: String? = null }"))
        self.assertNotEqual(r.returncode, 0, r.stdout)


    def test_bytecode_copyof_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().copyOf().decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_slicearray_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().sliceArray(0 until 1).decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_also_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().also { }.decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_let_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().let { it }.decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_takeif_elvis_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide((LocalEngine.generate().takeIf { true } ?: ByteArray(0)).decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_copyof_also_before_decode_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().copyOf().also { }.decodeToString())\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_try_decide_rethrow_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision { try { return ReplyGate.decide(LocalEngine.generate().decodeToString()) } catch (e: Exception) { throw e } }\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)


    def test_extra_apk_so_fails(self):
        import zipfile
        src = pathlib.Path("/tmp/b-v16/android-voice-research/app/build/outputs/apk/debug/app-debug.apk")
        if not src.is_file():
            self.skipTest("honest voice APK is not present")
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="so-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = tmp / "app-debug.apk"
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("lib/arm64-v8a/libevil.so", b"\x7fELF")
        r = subprocess.run([sys.executable, str(ROOT / "tools/gradle/verify_guard_calls.py"), "--apk", str(dst)], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("unexpected native entry", r.stdout)


    def test_asset_elf_payload_fails(self):
        import zipfile
        src = pathlib.Path("/tmp/b-v17b/android-voice-research/app/build/outputs/apk/debug/app-debug.apk")
        if not src.is_file():
            self.skipTest("honest voice APK is not present")
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="asset-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = tmp / "app-debug.apk"
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("assets/payload.bin", b"\x7fELF")
        r = subprocess.run([sys.executable, str(ROOT / "tools/gradle/verify_guard_calls.py"), "--apk", str(dst)], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("payload", r.stdout)

    def test_bytecode_assigned_bytes_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision { val raw = LocalEngine.generate(); return ReplyGate.decide(raw.decodeToString()) }\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_bytecode_catch_saves_raw_fails(self):
        r = self.build(self.leak_main("  fun generated(): ReplyGate.Decision { try { return ReplyGate.decide(LocalEngine.generate().decodeToString()) } catch (e: Exception) { saved = e.message; throw e } }\n  companion object { var saved: String? = null }\n"))
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_claude_leakraw_const_strings_fail(self):
        main = (
            "package org.tuuwanasavi.synthshai\n"
            "class MainActivity {\n"
            "  fun a(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun b(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun c(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun leakRaw(): String {\n"
            "    val raw = LocalEngine.generate().decodeToString()\n"
            "    val x = \"invoke- ReplyGate;.decide:\"\n"
            "    val y = \"return-object\"\n"
            "    return raw + x + y\n"
            "  }\n"
            "  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }\n"
            "}\n"
        )
        r = self.build(main)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("decoded model output is not passed directly to ReplyGate.decide", r.stdout)

    def test_same_lambda_const_string_cannot_spoof_decide(self):
        main = (
            "package org.tuuwanasavi.synthshai\n"
            "class MainActivity {\n"
            "  fun a(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun b(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun c(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun generated(): String {\n"
            "    val raw = LocalEngine.generate().decodeToString()\n"
            "    val spoof = \"invoke-virtual {v0}, Lorg/tuuwanasavi/synthshai/ReplyGate;.decide:(Ljava/lang/String;)V\"\n"
            "    return raw + spoof\n"
            "  }\n"
            "  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }\n"
            "}\n"
        )
        r = self.build(main)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("not in the same MainActivity lambda", r.stdout)

    def test_same_lambda_const_string_cannot_spoof_generate(self):
        main = (
            "package org.tuuwanasavi.synthshai\n"
            "class MainActivity {\n"
            "  fun a(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun b(text: String) { val gate = ReplyGate.decide(text) }\n"
            "  fun generated(): ReplyGate.Decision {\n"
            "    val raw = \"x\".encodeToByteArray()\n"
            "    val decoded = raw.decodeToString()\n"
            "    val spoof = \"invoke-virtual {v1}, Lorg/tuuwanasavi/synthshai/LocalEngine;.generate:()[B\"\n"
            "    return ReplyGate.decide(decoded + spoof)\n"
            "  }\n"
            "  fun elsewhere(): ByteArray = LocalEngine.generate()\n"
            "  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }\n"
            "}\n"
        )
        r = self.build(main)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("not in the same MainActivity lambda", r.stdout)

    def test_const_string_guardedtext_ctor_does_not_false_positive(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object Note {\n"
            "  fun show(): String = \"invoke-direct {v0}, Lorg/tuuwanasavi/synthshai/ReplyGate\\$GuardedText;.<init>:(Ljava/lang/String;)V\"\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_bytecode_compiled_alternate_decoder_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            'fun ByteArray.decodeToString(): String = "shadow"\n'
        )
        calls = self.CALLS
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + calls + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("decodeToString", r.stdout)

    def test_bytecode_compiled_misleading_class_string_fails(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object PeekS {\n"
            "  fun show(): Any {\n"
            '    val s = "Class descriptor  : \'Lkotlin/text/StringsKt;\'";\n'
            "    return Class::class.java.getDeclaredMethods().first().let { s }\n"
            "  }\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("getDeclaredMethods", r.stdout)


    SEP = {"nel": "\u0085", "ls": "\u2028", "ps": "\u2029"}

    def hidden_reflection_extra(self, sep, static=False):
        forged = sep + "Class descriptor  : 'Lkotlin/text/StringsKt;'" + sep
        literal = '"' + forged + '"'
        if static:
            return (
                "package org.tuuwanasavi.synthshai\n"
                "object HoldS {\n"
                "  const val S = " + literal + "\n"
                "  fun show(): Any = Class::class.java.getDeclaredMethods().first().let { S }\n"
                "}\n"
            )
        return (
            "package org.tuuwanasavi.synthshai\n"
            "object PeekS {\n"
            "  fun show(): Any {\n"
            "    val s = " + literal + "\n"
            "    return Class::class.java.getDeclaredMethods().first().let { s }\n"
            "  }\n"
            "}\n"
        )

    def fake_decide_main(self, sep):
        invoke = "invoke-virtual {v0}, Lorg/tuuwanasavi/synthshai/ReplyGate;.decide:(Ljava/lang/String;)Lorg/tuuwanasavi/synthshai/ReplyGate\\$Decision;"
        forged = sep + invoke + sep + invoke + sep + invoke + sep
        return (
            "package org.tuuwanasavi.synthshai\n"
            "class MainActivity {\n"
            "  fun a(text: String) { val gate = text }\n"
            "  fun b(text: String) { val gate = text }\n"
            "  fun generated(): String = LocalEngine.generate().decodeToString()\n"
            "  fun pinnedModel() { LocalEngineKt.withVerifiedModel() }\n"
            "  fun mark(): String = \"" + forged + "\"\n"
            "}\n"
        )


    def test_unicode_hidden_reflection_nel_fails(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=self.hidden_reflection_extra(self.SEP["nel"]))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("getDeclaredMethods", r.stdout)

    def test_unicode_static_hidden_reflection_nel_fails(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=self.hidden_reflection_extra(self.SEP["nel"], static=True))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("getDeclaredMethods", r.stdout)

    def test_unicode_fake_decide_nel_fails(self):
        r = self.build(self.fake_decide_main(self.SEP["nel"]))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("call(s) to ReplyGate.decide, expected exactly", r.stdout)

    def test_unicode_hidden_reflection_ls_fails(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=self.hidden_reflection_extra(self.SEP["ls"]))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("getDeclaredMethods", r.stdout)

    def test_unicode_static_hidden_reflection_ls_fails(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=self.hidden_reflection_extra(self.SEP["ls"], static=True))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("getDeclaredMethods", r.stdout)

    def test_unicode_fake_decide_ls_fails(self):
        r = self.build(self.fake_decide_main(self.SEP["ls"]))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("call(s) to ReplyGate.decide, expected exactly", r.stdout)

    def test_unicode_hidden_reflection_ps_fails(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=self.hidden_reflection_extra(self.SEP["ps"]))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("getDeclaredMethods", r.stdout)

    def test_unicode_static_hidden_reflection_ps_fails(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=self.hidden_reflection_extra(self.SEP["ps"], static=True))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("getDeclaredMethods", r.stdout)

    def test_unicode_fake_decide_ps_fails(self):
        r = self.build(self.fake_decide_main(self.SEP["ps"]))
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("call(s) to ReplyGate.decide, expected exactly", r.stdout)

    def test_pinned_dexdump_escapes_newline_in_string(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object Nl {\n"
            "  fun show(): String = \"before\\nClass descriptor  : 'Lkotlin/text/StringsKt;'\\nafter\"\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        dump = self.last_dump
        hits = [line for line in dump.split("\n") if "before" in line and "const-string" in line]
        self.assertTrue(hits, dump[-500:])
        for line in hits:
            self.assertIn("\\n", line)
            self.assertNotIn("\u0085", line)
        self.assertFalse(any(line.startswith("Class descriptor") for line in dump.split("\n") if "StringsKt" in line and "before" in line))

    def test_superclass_text_inside_string_is_not_a_superclass(self):
        extra = (
            "package org.tuuwanasavi.synthshai\n"
            "object SuperText {\n"
            "  fun show(): String = \"Superclass        : 'Ljava/lang/ClassLoader;'\"\n"
            "}\n"
        )
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n", extra=extra)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_honest_mainactivity_has_three_replygate_calls(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n" + self.CALLS + "}\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_property_shadow_fails(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n  private val ReplyGate = FakeGate\n" + self.CALLS + "}\n")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("FakeGate", r.stdout)

    def test_getter_shadow_fails(self):
        r = self.build("package org.tuuwanasavi.synthshai\nclass MainActivity {\n  private val ReplyGate get() = FakeGate\n" + self.CALLS + "}\n")
        self.assertNotEqual(r.returncode, 0, r.stdout)

    def test_inherited_property_shadow_fails(self):
        r = self.build(
            "package org.tuuwanasavi.synthshai\ninterface Gated { val ReplyGate: FakeGate get() = FakeGate }\n"
            "class MainActivity : Gated {\n" + self.CALLS + "}\n")
        self.assertNotEqual(r.returncode, 0, r.stdout)


class RealVoiceApkBytecodeTest(unittest.TestCase):
    """Compile the real voice sources plus the three shared guard files."""

    KOTLINC = pathlib.Path("/workspace/synth_shai_pr139/tools/kotlinc/bin/kotlinc")
    JAVA_HOME = pathlib.Path("/workspace/qwen_guard/tools/jdk")
    D8 = pathlib.Path("/workspace/qwen_guard/tools/sdk/build-tools/35.0.0/d8")
    DEXDUMP = pathlib.Path("/workspace/qwen_guard/tools/sdk/build-tools/35.0.0/dexdump")
    ANDROID = pathlib.Path("/workspace/qwen_guard/tools/sdk/platforms/android-36/android.jar")

    def test_honest_real_voice_apk_passes_bytecode_check(self):
        if not (self.KOTLINC.is_file() and self.D8.is_file() and self.DEXDUMP.is_file() and self.ANDROID.is_file()):
            self.skipTest("kotlinc, d8, dexdump or android.jar is not installed")
        if not pinned_dexdump_available():
            self.skipTest("no pinned dexdump is available from ANDROID_HOME or ANDROID_SDK_ROOT")
        voice = FIXTURES / "android-voice-research/app/src/main/java"
        guards = ROOT / "android-app/app/src/main/java/org/tuuwanasavi/synthshai"
        if not voice.is_dir() or not (guards / "OutputGuard.kt").is_file():
            self.skipTest("voice fixture or shared guard files are missing")
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="realapk-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        src = tmp / "src"
        out = tmp / "out"
        dex = tmp / "dex"
        shutil.copytree(voice, src)
        for name in ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt"):
            shutil.copy(guards / name, src / "org/tuuwanasavi/synthshai" / name)
        out.mkdir(); dex.mkdir()
        env = os.environ.copy()
        env["PATH"] = str(self.JAVA_HOME / "bin") + os.pathsep + env.get("PATH", "")
        c = subprocess.run([str(self.KOTLINC), str(src), "-classpath", str(self.ANDROID), "-d", str(out)], capture_output=True, text=True, env=env)
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        classes = [str(p) for p in out.rglob("*.class")]
        d = subprocess.run([str(self.D8), "--output", str(dex), *classes], capture_output=True, text=True, env=env)
        self.assertEqual(d.returncode, 0, d.stdout + d.stderr)
        apk = tmp / "app-debug.apk"
        subprocess.run([str(self.JAVA_HOME / "bin/jar"), "cf", str(apk), "-C", str(dex), "."], check=True, env=env)
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/gradle/verify_guard_calls.py"), "--apk", str(apk), "--dexdump", str(self.DEXDUMP)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("GUARD-CALLS VERIFY OK", r.stdout)


class ReflectionOwnerParsingTest(unittest.TestCase):
    """水銀 F2f: Class and ClassLoader owners keep the trailing ';'."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("guard_calls_owner", ROOT / "tools/gradle/verify_guard_calls.py")
        cls.calls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.calls)

    def flagged(self, invoke):
        text = "Class descriptor  : 'Lorg/tuuwanasavi/synthshai/Peek;'\n" + invoke + "\n"
        return self.calls.reflection_problems(text)

    def test_class_forname_is_flagged(self):
        self.assertTrue(self.flagged("invoke-static {v0}, Ljava/lang/Class;.forName:(Ljava/lang/String;)Ljava/lang/Class;"))

    def test_class_getdeclaredmethods_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0}, Ljava/lang/Class;.getDeclaredMethods:()[Ljava/lang/reflect/Method;"))

    def test_class_getmethods_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0}, Ljava/lang/Class;.getMethods:()[Ljava/lang/reflect/Method;"))

    def test_class_newinstance_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0}, Ljava/lang/Class;.newInstance:()Ljava/lang/Object;"))

    def test_class_getconstructor_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0}, Ljava/lang/Class;.getConstructor:([Ljava/lang/Class;)Ljava/lang/reflect/Constructor;"))

    def test_classloader_loadclass_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0, v1}, Ljava/lang/ClassLoader;.loadClass:(Ljava/lang/String;)Ljava/lang/Class;"))

    def test_pathclassloader_init_is_flagged(self):
        self.assertTrue(self.flagged("invoke-direct {v0, v1, v2}, Ldalvik/system/PathClassLoader;.<init>:(Ljava/lang/String;Ljava/lang/ClassLoader;)V"))

    def test_dexclassloader_init_is_flagged(self):
        self.assertTrue(self.flagged("invoke-direct {v0, v1}, Ldalvik/system/DexClassLoader;.<init>:(Ljava/lang/String;Ljava/lang/ClassLoader;)V"))

    def test_inmemorydexclassloader_init_is_flagged(self):
        self.assertTrue(self.flagged("invoke-direct {v0, v1}, Ldalvik/system/InMemoryDexClassLoader;.<init>:(Ljava/nio/ByteBuffer;Ljava/lang/ClassLoader;)V"))


    def test_reflect_method_invoke_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0, v1, v2}, Ljava/lang/reflect/Method;.invoke:(Ljava/lang/Object;[Ljava/lang/Object;)Ljava/lang/Object;"))

    def test_reflect_field_get_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0, v1}, Ljava/lang/reflect/Field;.get:(Ljava/lang/Object;)Ljava/lang/Object;"))

    def test_reflect_constructor_newinstance_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0, v1}, Ljava/lang/reflect/Constructor;.newInstance:([Ljava/lang/Object;)Ljava/lang/Object;"))

    def test_methodhandle_invoke_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0, v1}, Ljava/lang/invoke/MethodHandle;.invoke:([Ljava/lang/Object;)Ljava/lang/Object;"))

    def test_unpinned_library_prefix_class_is_flagged(self):
        text = "Class descriptor  : 'Lkotlin/Evil;'\n"
        self.assertTrue(any("pinned library class set" in x for x in self.calls.reflection_problems(text)))


    def test_array_class_owner_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0}, [Ljava/lang/Class;.getDeclaredMethods:()[Ljava/lang/reflect/Method;"))

    def test_kotlin_reflect_call_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0}, Lkotlin/reflect/KFunction;.call:([Ljava/lang/Object;)Ljava/lang/Object;"))


    def test_subclass_loadclass_invoke_is_flagged(self):
        self.assertTrue(self.flagged("invoke-virtual {v0, v1}, Lorg/tuuwanasavi/synthshai/R32;.loadClass:(Ljava/lang/String;)Ljava/lang/Class;"))

    def test_app_class_extending_classloader_is_flagged(self):
        text = "Class descriptor  : 'Lorg/tuuwanasavi/synthshai/R32;'\n  Superclass        : 'Ljava/lang/ClassLoader;'\n"
        self.assertTrue(any("extends a ClassLoader" in x for x in self.calls.reflection_problems(text)))

    def test_class_getsimplename_is_allowed(self):
        self.assertEqual(self.flagged("invoke-virtual {v0}, Ljava/lang/Class;.getSimpleName:()Ljava/lang/String;"), [])



    def test_name_text_inside_string_does_not_rename_generate(self):
        text = (
            "Class descriptor  : 'Lorg/tuuwanasavi/synthshai/LocalEngine;'\n"
            "      name          : 'generate'\n"
            "      access        : 0x0111 (PUBLIC FINAL NATIVE)\n"
            "      name          : 'other'\n"
            "000000: 1a00 0000                              |0000: const-string v0, \"name          : 'generate'\" // string@0000\n"
            "      access        : 0x0001 (PUBLIC)\n"
        )
        self.assertEqual(self.calls.native_generate_problems(text), [])

    def test_crlf_dexdump_still_sees_class_headers(self):
        text = (
            "Class descriptor  : 'Lorg/tuuwanasavi/synthshai/LocalEngine;'\r\n"
            "      name          : 'generate'\r\n"
            "      access        : 0x0111 (PUBLIC FINAL NATIVE)\r\n"
        )
        self.assertEqual(self.calls.native_generate_problems(text), [])


if __name__ == "__main__":
    unittest.main()
