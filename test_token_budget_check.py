"""Offline checks for android-app/tools/token_budget_check.py.

The tool normally needs llama-cpp-python and a model file. These tests replace
the tokenizer with a deterministic fake, so CI checks the tool's own decisions.
They do not measure the real Qwen tokenizer.
"""
import contextlib
import hashlib
import importlib.util
import io
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
TOOL = ROOT / "android-app" / "tools" / "token_budget_check.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("token_budget_check_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TokenBudgetCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tool = load_tool()
        self.app = self.root / "android-app"
        tools = self.app / "tools"
        tools.mkdir(parents=True)
        # Redirect only the fake frame pins and data; never write into the repo.
        self.tool.HERE = tools
        self.kotlin = self.app / "app/src/main/java/org/tuuwanasavi/synthshai/TokenBudget.kt"
        self.kotlin.parent.mkdir(parents=True)
        self.data = self.root / "data"
        self.data.mkdir()
        self.frame = "Khung <|system|> lời nhắc"
        self.pin_tokens = len(self.frame)
        self.pin_sha = hashlib.sha256(self.frame.encode("utf-8")).hexdigest()
        self.rows = []
        self.calls = []
        self.constructor_calls = []

    def add(self, kind, name, count, estimate):
        filename = "item-%d.txt" % len(self.rows)
        # One Vietnamese character per fake token, so counting bytes would differ.
        (self.data / filename).write_text("ệ" * count, encoding="utf-8")
        self.rows.append("%s\t%s\t%d\t%s" % (kind, name, estimate, filename))

    def run_tool(self, use_default_dir=False):
        self.kotlin.write_text(
            'const val FRAME_TOKENS = %d\nconst val FRAME_SHA256 = "%s"\n'
            % (self.pin_tokens, self.pin_sha),
            encoding="utf-8",
        )
        data = self.app / "app/build/token-budget" if use_default_dir else self.data
        if use_default_dir:
            data.parent.mkdir(parents=True, exist_ok=True)
            self.data.rename(data)
        (data / "frame.txt").write_text(self.frame, encoding="utf-8")
        (data / "index.tsv").write_text(
            "kind\tname\testimate\tfile\n" + "".join(row + "\n" for row in self.rows),
            encoding="utf-8",
        )

        owner = self

        class FakeLlama:
            def __init__(self, **kwargs):
                owner.constructor_calls.append(kwargs)

            def tokenize(self, data, add_bos=True, special=False):
                owner.calls.append((data, add_bos, special))
                return list(data.decode("utf-8"))

        fake = types.ModuleType("llama_cpp")
        fake.Llama = FakeLlama
        argv = ["--model", "fake-model.gguf"]
        if not use_default_dir:
            argv += ["--dir", str(data)]
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"llama_cpp": fake}), contextlib.redirect_stdout(out):
            code = self.tool.main(argv)
        return code, out.getvalue()

    def assertPasses(self, result):
        code, out = result
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[-1], "RESULT PASS")
        self.assertNotIn("FAIL", [line.split(" ")[0] for line in out.splitlines()])

    def assertFails(self, result, expected_failures):
        code, out = result
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines()[-1], "RESULT FAIL")
        actual = [line[len("FAIL "):] for line in out.splitlines() if line.startswith("FAIL ")]
        self.assertEqual(actual, expected_failures)

    def test_shipped_kotlin_pins_are_readable(self):
        tokens, sha = load_tool().pinned()
        self.assertGreater(tokens, 0)
        self.assertRegex(sha, r"^[0-9a-f]{64}$")

    def test_exact_estimates_pass_and_tokenizer_receives_utf8(self):
        self.add("page", "page1", 10, 10)
        self.add("question", "q1", 5, 5)
        self.add("prompt", "p1", 20, 20)
        self.assertPasses(self.run_tool())
        self.assertEqual(
            self.constructor_calls,
            [{"model_path": "fake-model.gguf", "vocab_only": True, "verbose": False}],
        )
        self.assertEqual(
            self.calls,
            [
                (self.frame.encode("utf-8"), False, True),
                ("ệ".encode("utf-8") * 10, False, True),
                ("ệ".encode("utf-8") * 5, False, True),
                ("ệ".encode("utf-8") * 20, False, True),
            ],
        )

    def test_default_directory_is_used(self):
        self.add("page", "page1", 3, 2)
        self.assertFails(self.run_tool(use_default_dir=True), ["page page1: estimate 2 < real 3"])

    def test_underestimated_frame_pin_fails(self):
        self.pin_tokens -= 1
        self.assertFails(self.run_tool(), [
            'pin: set FRAME_TOKENS = %d and FRAME_SHA256 = "%s"' % (len(self.frame), self.pin_sha)
        ])

    def test_larger_frame_pin_passes(self):
        self.pin_tokens += 1
        self.assertPasses(self.run_tool())

    def test_changed_frame_fails_even_when_token_count_is_unchanged(self):
        self.frame = self.frame[:-1] + "x"
        self.assertEqual(len(self.frame), self.pin_tokens)
        actual = hashlib.sha256(self.frame.encode("utf-8")).hexdigest()
        self.assertNotEqual(actual, self.pin_sha)
        self.assertFails(self.run_tool(), [
            'pin: set FRAME_TOKENS = %d and FRAME_SHA256 = "%s"' % (len(self.frame), actual)
        ])

    def test_prompt_limit_928_passes_929_fails(self):
        self.add("prompt", "at-limit", 928, 928)
        self.assertPasses(self.run_tool())
        self.rows = []
        self.add("prompt", "over-limit", 929, 929)
        self.assertFails(self.run_tool(), ["over-limit: 929 real tokens > 928"])

    def test_prompt_budget_underestimate_fails(self):
        self.add("prompt", "small-budget", 30, 29)
        self.assertFails(self.run_tool(), ["small-budget: app budget 29 < real 30"])

    def test_prompt_reports_both_limit_and_budget_failures(self):
        self.add("prompt", "rand_prompt", 929, 900)
        self.assertFails(self.run_tool(), [
            "rand_prompt: 929 real tokens > 928",
            "rand_prompt: app budget 900 < real 929",
        ])

    def test_page_and_question_underestimates_are_all_reported(self):
        self.add("page", "p", 10, 9)
        self.add("question", "q", 8, 7)
        self.add("question", "ok", 8, 9)
        self.assertFails(self.run_tool(), [
            "page p: estimate 9 < real 10",
            "question q: estimate 7 < real 8",
        ])

    def test_only_adversarial_question_prefixes_are_exempt(self):
        self.add("question", "rand_hangul", 10, 8)
        self.add("question", "rare_cjk_ext_1", 10, 8)
        self.assertPasses(self.run_tool())
        self.rows = []
        self.add("question", "normal_rand_hangul", 10, 8)
        self.assertFails(self.run_tool(), [
            "question normal_rand_hangul: estimate 8 < real 10"
        ])

    def test_lowest_page_ratio_ignores_questions_and_handles_empty_text(self):
        self.add("page", "roomy", 10, 30)
        self.add("page", "tight", 10, 12)
        self.add("page", "also-tight", 5, 6)
        self.add("page", "empty", 0, 0)
        self.add("question", "q", 10, 10)
        result = self.run_tool()
        self.assertPasses(result)
        lines = [line for line in result[1].splitlines() if line.startswith("lowest page ratio:")]
        self.assertEqual(lines, ["lowest page ratio: tight real 10 estimate 12 ratio 1.20"])

    def test_no_lowest_page_ratio_without_pages(self):
        self.add("question", "q", 0, 0)
        result = self.run_tool()
        self.assertPasses(result)
        self.assertNotIn("lowest page ratio:", result[1])


if __name__ == "__main__":
    unittest.main()
