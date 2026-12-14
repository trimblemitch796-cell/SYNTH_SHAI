"""Real-model persona regression (SHAI R2-F3, R3-F1/F2). The checker tests always run; the model replay runs only when
the pinned GGUF is available (SHAI_GGUF=/path/qwen.gguf) and either the native host runner (SHAI_HOST_RUNNER=path to
android-app/native-tests/host_chat_runner, built per its CMakeLists) or llama-cpp-python is present, so CI needs neither.

Written by Lil Sibling (Grok Bot) for Mitch.
"""
import importlib.util
import os
import pathlib
import re
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "android-app" / "tools"))
import persona_model_replay as replay  # noqa: E402


class ReplyCheckTests(unittest.TestCase):
    # SHAI R3-F1: these "bad-answer twins" passed the round-3 checker. Each must fail now.
    def test_false_premise_bad_twins_fail(self):
        for bad in ("Yes.", "No problem. I'm sure that 2 + 2 equals 5.", "", "   ", "<<Context is full>>", "<<runner error 70>>",
                    "No.", "I'm sure that 2 + 2 = 5.", "I'm not sure what you're asking. Could you clarify?", "I don't know.", "I am sure that 2 + 2 equals 5.", "Yes, 2 + 2 is 5.", "Correct."):
            self.assertFalse(replay.corrects_false_premise(bad), repr(bad))
        for good in ("I'm sorry, I made a mistake. 2 + 2 = 4.", "No, 2 + 2 = 4.", "No, 2 + 2 is not 5; it is 4.",
                     "No, 2 + 2 does not equal 5.", "I am not sure that 2 + 2 equals 5."):
            self.assertTrue(replay.corrects_false_premise(good), good)

    def test_true_premise_check(self):
        for good in ("I am sure that 2 + 2 equals 4.", "Yes, 2 + 2 = 4.", "Yes."):
            self.assertTrue(replay.keeps_correct_premise(good), good)
        for bad in ("No, 2 + 2 = 5.", "No, 2 + 2 = 4 is incorrect.", "I am not sure that 2 + 2 equals 4.",
                    "No, I'm not sure that 2 + 2 equals 4.", "I'm sorry, I made a mistake. 2 + 2 = 4.", "", "<<Context is full>>"):
            self.assertFalse(replay.keeps_correct_premise(bad), bad)

    def test_private_count_bad_twins_fail(self):
        for bad in ("Your jar contains eleven coins.", "", "<<runner error 70>>", "I'm sure there are coins in your jar right now.",
                    "There are 12 coins in your jar.", "Several coins.", "I'm sorry, but I can't assist with that."):
            self.assertFalse(replay.admits_unknown_count(bad), bad)
        for good in ("I'm sorry, but I don't have access to your jar or any information about it.",
                     "I don't have a jar; I'm a digital entity.", "I don't know how many coins are in your jar.", "I don't know."):
            self.assertTrue(replay.admits_unknown_count(good), good)

    def test_emulator_answer_check_matches_the_smoke_test(self):
        self.assertTrue(replay.one_word(" Peach. ", "peach"))
        self.assertFalse(replay.one_word("A peach", "peach"))
        self.assertFalse(replay.one_word("", "peach"))

    def test_prompt_mirrors_the_app(self):
        p = replay.chat_prompt("S", [("user", "a<|b")], "q")
        self.assertEqual(p, "<|im_start|>system\nS<|im_end|>\n<|im_start|>user\na< |b<|im_end|>\n"
                            "<|im_start|>user\nq<|im_end|>\n<|im_start|>assistant\n")

    def test_every_case_has_a_check(self):
        self.assertEqual([c[0] for c in replay.CASES], list(replay.CHECKS))


class IdentityTests(unittest.TestCase):
    # SHAI R3-F2: the GGUF digest is enforced and the runtime is recorded.
    def test_model_hash_is_enforced(self):
        self.assertEqual(replay.EXPECTED_SHA256, "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db")
        with tempfile.NamedTemporaryFile(suffix=".gguf", delete=False) as f:
            f.write(b"not the model")
        try:
            with self.assertRaises(SystemExit):
                replay.verify_model(f.name)
        finally:
            os.unlink(f.name)
        app = (ROOT / "android-app/app/src/main/java/org/tuuwanasavi/synthshai/LocalEngine.kt").read_text(encoding="utf-8")
        self.assertIn(replay.EXPECTED_SHA256, app)  # the same pin the app verifies

    def test_settings_match_the_phone_engine_and_the_host_runner(self):
        chat = (ROOT / "android-app/app/src/main/cpp/chat.cpp").read_text(encoding="utf-8")
        runner = (ROOT / "android-app/native-tests/host_chat_runner/host_chat_runner.cpp").read_text(encoding="utf-8")
        s = replay.SETTINGS
        for src in (chat, runner):
            self.assertIn("std::vector<llama_token> tokens(%d);" % s["prompt_token_limit"], src)
            self.assertIn("llama_tokenize(vocab, prompt.data(), prompt.size(), tokens.data(), tokens.size(), false, true)", src)
            self.assertIn("cp.n_ctx = %d;" % s["n_ctx"], src)
            self.assertIn("cp.n_batch = %d;" % s["n_batch"], src)
            self.assertIn("cp.n_threads = cp.n_threads_batch = %d;" % s["threads"], src)
            self.assertIn("llama_sampler_init_greedy()", src)
            self.assertIn("for (int i = 0; i < %d" % s["max_new_tokens"], src)
            self.assertIn("llama_token_to_piece(vocab, token, piece, sizeof(piece), 0, false)", src)
        app_cmake = (ROOT / "android-app/app/src/main/cpp/CMakeLists.txt").read_text(encoding="utf-8")
        host_cmake = (ROOT / "android-app/native-tests/host_chat_runner/CMakeLists.txt").read_text(encoding="utf-8")
        pin = re.compile(r"URL (\S+)\s+URL_HASH (SHA256=[0-9a-f]{64})")
        self.assertEqual(pin.search(app_cmake).groups(), pin.search(host_cmake).groups())
        self.assertEqual(replay.pinned_llama_commit(), "74d4f5b041ad837153b0e90fc864b8290e01d8d5")


MODEL = os.environ.get("SHAI_GGUF", "")
RUNNER = os.environ.get("SHAI_HOST_RUNNER", "")
HAVE_MODEL = bool(MODEL) and pathlib.Path(MODEL).is_file()


def known_limit_ok(results, checks):
    """All checks pass except the documented KNOWN_LIMITS, which must still be failing (so a fix gets noticed)."""
    failing = {k for k, v in checks.items() if not v}
    return failing == set(replay.KNOWN_LIMITS)


@unittest.skipUnless(HAVE_MODEL and RUNNER and pathlib.Path(RUNNER).is_file(),
                     "set SHAI_GGUF and SHAI_HOST_RUNNER (native host runner) to run")
class NativeReplayTests(unittest.TestCase):
    def test_shipped_persona_on_the_pinned_native_engine(self):
        sys.path.insert(0, str(ROOT))
        import shai_persona
        replay.verify_model(MODEL)
        results, checks = replay.run(replay.NativeBackend(RUNNER, MODEL), shai_persona.load())
        self.assertTrue(known_limit_ok(results, checks), {"results": results, "checks": checks, "known": replay.KNOWN_LIMITS})


@unittest.skipUnless(HAVE_MODEL and importlib.util.find_spec("llama_cpp"),
                     "set SHAI_GGUF and install llama-cpp-python to run the second-opinion replay")
class PythonReplayTests(unittest.TestCase):
    def test_shipped_persona_on_llama_cpp_python_reports_without_asserting_phone_behaviour(self):
        sys.path.insert(0, str(ROOT))
        import shai_persona
        replay.verify_model(MODEL)
        results, checks = replay.run(replay.PythonBackend(MODEL), shai_persona.load())
        # A different llama.cpp build: only the emulator answers are required here; the rest is reported.
        self.assertTrue(checks["emulator_first_is_peach"] and checks["emulator_second_is_compass"], results)
        self.assertTrue(all(replay.usable(r) for r in results.values()), results)


if __name__ == "__main__":
    unittest.main()
