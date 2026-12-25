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



class BytecodeRoutingTest(unittest.TestCase):
    """Compile 水銀's property shadows and check the trusted bytecode verifier."""

    KOTLINC = pathlib.Path("/workspace/synth_shai_pr139/tools/kotlinc/bin/kotlinc")
    JAVA_HOME = pathlib.Path("/workspace/qwen_guard/tools/jdk")
    D8 = pathlib.Path("/workspace/qwen_guard/tools/sdk/build-tools/35.0.0/d8")
    DEXDUMP = pathlib.Path("/workspace/qwen_guard/tools/sdk/build-tools/35.0.0/dexdump")

    def setUp(self):
        if not (self.KOTLINC.is_file() and self.D8.is_file() and self.DEXDUMP.is_file()):
            self.skipTest("kotlinc, d8 or dexdump is not installed")

    def build(self, main_body, extra=""):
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
            "  fun decide(raw: String?): Decision = Decision(false, raw ?: \"\", raw)\n}\n", encoding="utf-8")
        (src / "FakeGate.kt").write_text(
            "package org.tuuwanasavi.synthshai\nobject FakeGate {\n"
            "  fun decide(raw: String?): ReplyGate.Decision = ReplyGate.Decision(false, raw ?: \"\", raw)\n}\n", encoding="utf-8")
        (src / "MainActivity.kt").write_text(main_body, encoding="utf-8")
        (src / "LocalEngine.kt").write_text(
            "package org.tuuwanasavi.synthshai\nobject LocalEngine { external fun generate(): ByteArray }\n", encoding="utf-8")
        (src / "Sinks.kt").write_text(
            "package org.tuuwanasavi.synthshai\n"
            "class ReplyPanel {\n"
            "  fun unreviewed(text: ReplyGate.GuardedText) {}\n"
            "  fun synthetic(text: ReplyGate.GuardedText) {}\n"
            "  fun approved(text: ReplyGate.GuardedText) {}\n"
            "  fun heldNotice(notice: ReplyGate.GuardedText) {}\n"
            "  fun reviewed(text: ReplyGate.GuardedText) {}\n"
            "}\n"
            "class ReviewedTurn { fun generated(t: Long, text: ReplyGate.GuardedText): Boolean = true }\n",
            encoding="utf-8")
        if extra:
            (src / "Extra.kt").write_text(extra, encoding="utf-8")
        env = os.environ.copy()
        env["PATH"] = str(self.JAVA_HOME / "bin") + os.pathsep + env.get("PATH", "")
        c = subprocess.run([str(self.KOTLINC), str(src), "-d", str(out)], capture_output=True, text=True, env=env)
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        classes = [str(p) for p in (out / "org/tuuwanasavi/synthshai").glob("*.class")]
        d = subprocess.run([str(self.D8), "--output", str(dex), *classes], capture_output=True, text=True, env=env)
        self.assertEqual(d.returncode, 0, d.stdout + d.stderr)
        apk = tmp / "app.apk"
        subprocess.run([str(self.JAVA_HOME / "bin/jar"), "cf", str(apk), "-C", str(dex), "classes.dex"], check=True, env=env)
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/gradle/verify_guard_calls.py"),
                            "--apk", str(apk), "--dexdump", str(self.DEXDUMP)], capture_output=True, text=True, env=env)
        return r

    CALLS = """
  fun a(text: String) { val gate = ReplyGate.decide(text) }
  fun b(text: String) { val gate = ReplyGate.decide(text) }
  fun generated(): ReplyGate.Decision = ReplyGate.decide(LocalEngine.generate().decodeToString())
"""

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

if __name__ == "__main__":
    unittest.main()
