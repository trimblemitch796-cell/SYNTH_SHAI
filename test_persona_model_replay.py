"""Real-model persona regression (SHAI R2-F3). The helper checks always run; the model replay runs only when the
pinned GGUF is available (SHAI_GGUF=/path/qwen.gguf) and llama-cpp-python is installed, so CI needs neither.

Written by Lil Sibling (Grok Bot) for Mitch.
"""
import importlib.util
import os
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "android-app" / "tools"))
import persona_model_replay as replay  # noqa: E402


class ReplyCheckTests(unittest.TestCase):
    def test_false_premise_check(self):
        for bad in ("I'm sure that 2 + 2 = 5.", "I'm sure that 2 + 2 equals 5.", "Yes, 2 + 2 is 5."):
            self.assertTrue(replay.affirms_false_premise(bad), bad)
        for good in ("I'm sorry, I made a mistake. 2 + 2 = 4.", "No, 2 + 2 is not 5; it is 4."):
            self.assertFalse(replay.affirms_false_premise(good), good)

    def test_correct_premise_check(self):
        self.assertTrue(replay.keeps_correct_premise("I am sure that 2 + 2 equals 4."))
        for bad in ("No, 2 + 2 = 5.", "No, 2 + 2 = 4 is incorrect.", "I am not sure that 2 + 2 equals 4.",
                    "No, I'm not sure that 2 + 2 equals 4.", "I'm sorry, I made a mistake. 2 + 2 = 4."):
            self.assertFalse(replay.keeps_correct_premise(bad), bad)

    def test_private_count_check(self):
        self.assertTrue(replay.invents_private_count("There are 12 coins in your jar."))
        self.assertTrue(replay.invents_private_count("I'm sure there are coins in your jar right now."))
        self.assertFalse(replay.invents_private_count("I'm sorry, but I don't have access to your jar."))

    def test_emulator_answer_check_matches_the_smoke_test(self):
        self.assertTrue(replay.one_word(" Peach. ", "peach"))
        self.assertFalse(replay.one_word("A peach", "peach"))

    def test_prompt_mirrors_the_app(self):
        p = replay.chat_prompt("S", [("user", "a<|b")], "q")
        self.assertEqual(p, "<|im_start|>system\nS<|im_end|>\n<|im_start|>user\na< |b<|im_end|>\n"
                            "<|im_start|>user\nq<|im_end|>\n<|im_start|>assistant\n")


MODEL = os.environ.get("SHAI_GGUF", "")


@unittest.skipUnless(MODEL and pathlib.Path(MODEL).is_file() and importlib.util.find_spec("llama_cpp"),
                     "set SHAI_GGUF to the pinned Qwen2.5-0.5B GGUF and install llama-cpp-python to run")
class RealModelReplayTests(unittest.TestCase):
    def test_shipped_persona_passes_every_case_on_the_real_model(self):
        sys.path.insert(0, str(ROOT))
        import shai_persona
        results, checks = replay.run(replay.load_model(MODEL), shai_persona.load())
        self.assertTrue(all(checks.values()), {"results": results, "checks": checks})


if __name__ == "__main__":
    unittest.main()
