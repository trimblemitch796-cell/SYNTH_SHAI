"""Offline checks for android-app/tools/token_budget_check.py.

The tool normally needs llama-cpp-python and a model file. These tests replace
the tokenizer with a deterministic fake, so CI checks the tool's own decisions.
They do not measure the real Qwen tokenizer.
"""
import builtins
import contextlib
import hashlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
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
        self.tokenize_text = list
        self.prepare_data = None
        self.load_error = None
        self.fail_tokenization = None
        self.import_error = None
        self.missing_llama = False

    def add_text(self, kind, name, text, estimate):
        filename = "item-%d.txt" % len(self.rows)
        (self.data / filename).write_text(text, encoding="utf-8")
        self.rows.append("%s\t%s\t%s\t%s" % (kind, name, estimate, filename))
        return self.data / filename

    def set_frame(self, text, pin_tokens):
        self.frame = text
        self.pin_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.pin_tokens = pin_tokens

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

        if self.prepare_data is not None:
            self.prepare_data(data)
        owner = self

        class FakeLlama:
            def __init__(self, **kwargs):
                owner.constructor_calls.append(kwargs)
                if owner.load_error is not None:
                    raise owner.load_error

            def tokenize(self, data, add_bos=True, special=False):
                owner.calls.append((data, add_bos, special))
                text = data.decode("utf-8")
                if owner.fail_tokenization is not None and owner.fail_tokenization(text):
                    raise RuntimeError("fake tokenizer failed")
                return owner.tokenize_text(text)

        fake = types.ModuleType("llama_cpp")
        fake.Llama = FakeLlama
        argv = ["--model", "fake-model.gguf"]
        if not use_default_dir:
            argv += ["--dir", str(data)]
        out = io.StringIO()
        self.last_output = out
        with mock.patch.dict(sys.modules, {"llama_cpp": None if self.missing_llama else fake}), contextlib.redirect_stdout(out):
            if self.import_error is not None:
                real_import = builtins.__import__

                def failing_import(name, *args, **kwargs):
                    if name == "llama_cpp":
                        raise self.import_error
                    return real_import(name, *args, **kwargs)

                with mock.patch.object(builtins, "__import__", side_effect=failing_import):
                    code = self.tool.main(argv)
            else:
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
        tool = load_tool()
        tokens, sha = tool.pinned()
        self.assertTrue(50 <= tokens <= 400, tokens)
        self.assertLess(tokens, tool.LIMIT)
        self.assertRegex(sha, r"^[0-9a-f]{64}$")
        kotlin_test = ROOT / "android-app/app/src/test/java/org/tuuwanasavi/synthshai/TokenBudgetTest.kt"
        match = re.search(r"private val PINNED_FRAME_TOKENS = (\d+)", kotlin_test.read_text(encoding="utf-8"))
        self.assertIsNotNone(match)
        self.assertEqual(tokens, int(match.group(1)))
        shipped = ROOT / "android-app/app/src/main/java/org/tuuwanasavi/synthshai/TokenBudget.kt"
        digest = re.search(r'const val FRAME_SHA256 = "([0-9a-f]{64})"', shipped.read_text(encoding="utf-8"))
        self.assertIsNotNone(digest)
        self.assertEqual(sha, digest.group(1))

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

    def test_adversarial_prefixed_questions_are_exempt(self):
        """Questions starting with an adversarial prefix skip the underestimate check."""
        self.add("question", "rand_hangul", 10, 8)
        self.add("question", "rare_cjk_ext_1", 10, 8)
        self.assertPasses(self.run_tool())
        self.rows = []
        self.add("question", "normal_rand_hangul", 10, 8)
        self.assertFails(self.run_tool(), [
            "question normal_rand_hangul: estimate 8 < real 10"
        ])

    def test_underestimated_rand_page_currently_passes(self):
        # This documents the checker's current behaviour only. Whether pages with
        # adversarial prefixes should be exempt is an open question for Mitch.
        self.add("page", "rand_page", 10, 8)
        result = self.run_tool()
        self.assertPasses(result)
        self.assertIn("lowest page ratio: rand_page real 10 estimate 8 ratio 0.80", result[1])

    def test_underestimated_rare_cjk_ext_page_and_question_currently_pass(self):
        # This documents the checker's current behaviour only. The checker treats
        # "rare_cjk_ext" as a prefix, with no required separator. The intended
        # contract is an open question for Mitch.
        for kind in ("page", "question"):
            for name in ("rare_cjk_ext", "rare_cjk_ext_1", "rare_cjk_extended"):
                with self.subTest(kind=kind, name=name):
                    self.rows = []
                    self.add(kind, name, 10, 8)
                    self.assertPasses(self.run_tool())

    def test_underestimated_other_non_prompt_kind_with_adversarial_prefix_currently_passes(self):
        # This documents the checker's current behaviour only: exemption depends on
        # the name prefix, not on the kind, for every kind except "prompt". The
        # intended contract is an open question for Mitch.
        for name in ("rand_other", "rare_cjk_ext"):
            with self.subTest(name=name):
                self.rows = []
                self.add("other", name, 10, 8)
                self.assertPasses(self.run_tool())
        self.rows = []
        self.add("other", "ordinary", 10, 8)
        self.assertFails(self.run_tool(), ["other ordinary: estimate 8 < real 10"])

    def test_underestimated_random_question_is_not_exempt(self):
        self.add("question", "random_question", 10, 8)
        self.assertFails(self.run_tool(), ["question random_question: estimate 8 < real 10"])

    def test_underestimated_random_page_is_not_exempt(self):
        self.add("page", "random_page", 10, 8)
        self.assertFails(self.run_tool(), ["page random_page: estimate 8 < real 10"])

    def test_underestimated_names_without_exact_adversarial_prefix_fail(self):
        for kind in ("question", "page"):
            for name in ("rand", "rand-name", "RAND_name", "rare_cjk", "rare_cjk_ex", "normal_rare_cjk_ext"):
                with self.subTest(kind=kind, name=name):
                    self.rows = []
                    self.add(kind, name, 10, 8)
                    self.assertFails(self.run_tool(), ["%s %s: estimate 8 < real 10" % (kind, name)])

    def test_underestimated_rare_cjk_ext_prompt_still_fails(self):
        self.add("prompt", "rare_cjk_ext", 10, 8)
        self.assertFails(self.run_tool(), ["rare_cjk_ext: app budget 8 < real 10"])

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

    def pin_failure(self, real):
        return 'pin: set FRAME_TOKENS = %d and FRAME_SHA256 = "%s"' % (real, self.pin_sha)

    def expand_tokens(self):
        # The Kannada character takes two fake tokens and an astral emoji takes
        # four, so neither character counts nor UTF-16 or UTF-8 lengths match.
        def tokenize(text):
            tokens = []
            for ch in text:
                tokens.extend([ch] * {"ಕ": 2, "😀": 4}.get(ch, 1))
            return tokens
        self.tokenize_text = tokenize

    def merge_tokens(self):
        # Merge each chunk of up to four characters into one fake token.
        self.tokenize_text = lambda text: [text[i:i + 4] for i in range(0, len(text), 4)]

    def test_frame_with_more_tokens_than_characters_uses_tokenizer_count(self):
        self.expand_tokens()
        self.set_frame("ಕಕಕಕಕ", 208)
        self.assertPasses(self.run_tool())
        self.set_frame("ಕಕಕಕಕ", 9)
        self.assertFails(self.run_tool(), [self.pin_failure(10)])
        # Five characters, 60 tokens each, give 300 tokens.
        self.tokenize_text = lambda text: list(text) * 60
        self.set_frame("abcde", 208)
        self.assertFails(self.run_tool(), [self.pin_failure(300)])
        self.pin_tokens = 300
        self.assertPasses(self.run_tool())

    def test_items_with_more_tokens_than_characters_use_tokenizer_count(self):
        self.expand_tokens()
        self.add_text("prompt", "p", "ಕ" * 500, 1000)
        self.assertFails(self.run_tool(), ["p: 1000 real tokens > 928"])
        for kind in ("page", "question", "prompt"):
            with self.subTest(kind=kind):
                self.rows = []
                self.add_text(kind, "dense", "aಕb😀c", 9)
                self.assertPasses(self.run_tool())
                self.rows = []
                self.add_text(kind, "dense", "aಕb😀c", 8)
                label = "dense: app budget" if kind == "prompt" else kind + " dense: estimate"
                self.assertFails(self.run_tool(), [label + " 8 < real 9"])

    def test_frame_with_fewer_tokens_than_characters_uses_tokenizer_count(self):
        self.merge_tokens()
        text = "The frame contains several ordinary words and </tags>."
        expected = (len(text) + 3) // 4
        self.assertLess(expected, len(text))
        self.set_frame(text, expected)
        self.assertPasses(self.run_tool())
        self.pin_tokens = expected - 1
        self.assertFails(self.run_tool(), [self.pin_failure(expected)])

    def test_items_with_fewer_tokens_than_characters_use_tokenizer_count(self):
        self.merge_tokens()
        text = "one two three four five"
        expected = (len(text) + 3) // 4
        self.assertLess(expected, len(text))
        for kind in ("page", "question", "prompt"):
            with self.subTest(kind=kind):
                self.rows = []
                self.add_text(kind, "merged", text, expected)
                self.assertPasses(self.run_tool())
                self.rows = []
                self.add_text(kind, "merged", text, expected - 1)
                label = "merged: app budget" if kind == "prompt" else kind + " merged: estimate"
                self.assertFails(self.run_tool(), ["%s %d < real %d" % (label, expected - 1, expected)])
        # A prompt longer than 928 characters still fits if its token count does.
        self.rows = []
        self.add_text("prompt", "long-but-merged", "abcd " * 240, 300)
        self.assertPasses(self.run_tool())

    def test_prompt_after_a_passing_prompt_is_still_checked(self):
        self.add("prompt", "q@LocalEngine.kt", 20, 20)
        self.add("prompt", "q@chat.cpp", 929, 929)
        self.assertFails(self.run_tool(), ["q@chat.cpp: 929 real tokens > 928"])
        self.add("page", "after-prompts", 10, 9)
        self.assertFails(self.run_tool(), [
            "q@chat.cpp: 929 real tokens > 928",
            "page after-prompts: estimate 9 < real 10",
        ])

    def test_pin_hash_lexically_greater_than_actual_hash_fails(self):
        actual = self.pin_sha
        self.pin_sha = "f" * 64
        self.assertNotEqual(actual, self.pin_sha)
        self.assertFails(self.run_tool(), [
            'pin: set FRAME_TOKENS = %d and FRAME_SHA256 = "%s"' % (len(self.frame), actual)
        ])

    def test_full_multiline_and_whitespace_text_is_counted(self):
        self.add_text("prompt", "p", "a\n" + "a" * 928, 930)
        self.assertFails(self.run_tool(), ["p: 930 real tokens > 928"])
        mixed = "first line\nsecond line, with digits 123"
        for kind in ("page", "question", "prompt"):
            label = "item: app budget" if kind == "prompt" else kind + " item: estimate"
            for text, estimate in ((" abc ", 3), (" abc ", 4), (mixed, len(mixed) - 1),
                                   ("tab\tinside  two spaces\n", 22)):
                with self.subTest(kind=kind, text=text, estimate=estimate):
                    self.rows = []
                    self.add_text(kind, "item", text, estimate)
                    self.assertFails(self.run_tool(), ["%s %d < real %d" % (label, estimate, len(text))])
                    self.rows = []
                    self.add_text(kind, "item", text, len(text))
                    self.assertPasses(self.run_tool())
        self.rows = []
        long_mixed = "start\n" + "abc123 XYZ" * 92 + "xyz"
        self.assertEqual(len(long_mixed), 929)
        self.add_text("prompt", "mixed", long_mixed, 929)
        self.assertFails(self.run_tool(), ["mixed: 929 real tokens > 928"])

    def test_full_frame_is_counted_and_hashed(self):
        frame = " frame starts\nthen continues with mixed Text 42 "
        self.set_frame(frame, len(frame))
        self.assertPasses(self.run_tool())
        self.pin_tokens = len(frame) - 1
        self.assertFails(self.run_tool(), [self.pin_failure(len(frame))])

    def prepare_cli(self):
        script = self.tool.HERE / "token_budget_check.py"
        shutil.copyfile(TOOL, script)
        modules = self.root / "fake-modules"
        modules.mkdir(exist_ok=True)
        (modules / "llama_cpp.py").write_text(
            "import os\n"
            "class Llama:\n"
            "    def __init__(self, **kwargs):\n"
            "        if os.environ.get('FAKE_LOAD_ERROR'):\n"
            "            raise RuntimeError('fake model load failed')\n"
            "    def tokenize(self, data, add_bos=True, special=False):\n"
            "        if os.environ.get('FAKE_TOKENIZE_ERROR'):\n"
            "            raise RuntimeError('fake tokenizer failed')\n"
            "        return list(data.decode('utf-8'))\n",
            encoding="utf-8",
        )
        return script, modules

    def run_cli(self, extra_env=None):
        # Write fixtures without running the checker in this process.
        with mock.patch.object(self.tool, "main", return_value=0):
            self.run_tool()
        script, modules = self.prepare_cli()
        env = dict(os.environ)
        env["PYTHONPATH"] = str(modules)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.update(extra_env or {})
        return subprocess.run(
            [sys.executable, "-B", str(script), "--model", "fake-model.gguf", "--dir", str(self.data)],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )

    def test_cli_exits_nonzero_for_underestimated_page(self):
        self.add_text("page", "cli-page", "mixed page text", 3)
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL page cli-page: estimate 3 < real 15", result.stdout)
        self.assertEqual(result.stdout.splitlines()[-1], "RESULT FAIL")

    def test_cli_exits_zero_for_sufficient_page(self):
        self.add_text("page", "cli-page", "mixed page text", 15)
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "RESULT PASS")

    def error_cases(self):
        def missing_item(data):
            (data / "item-0.txt").unlink()

        def invalid_item(data):
            (data / "item-0.txt").write_bytes(b"good\xff\xfe")

        def invalid_frame(data):
            (data / "frame.txt").write_bytes(b"frame\xff")

        def invalid_index(data):
            (data / "index.tsv").write_bytes(b"kind\tname\testimate\tfile\n\xff")

        def missing_index(data):
            (data / "index.tsv").unlink()

        def three_column_row(data):
            (data / "index.tsv").write_text(
                "kind\tname\testimate\tfile\npage\tbad-page\titem-0.txt\n",
                encoding="utf-8",
            )

        def five_column_row(data):
            (data / "index.tsv").write_text(
                "kind\tname\testimate\tfile\npage\tbad-page\t100\titem-0.txt\textra\n",
                encoding="utf-8",
            )

        def bad_estimate(data):
            (data / "index.tsv").write_text(
                "kind\tname\testimate\tfile\npage\tbad-page\tnot-a-number\titem-0.txt\n",
                encoding="utf-8",
            )

        def missing_frame(data):
            (data / "frame.txt").unlink()

        def missing_kotlin(data):
            self.kotlin.unlink()

        def remove_pin(pin):
            def prepare(data):
                lines = self.kotlin.read_text(encoding="utf-8").splitlines(keepends=True)
                kept = [line for line in lines if not line.startswith("const val " + pin + " =")]
                self.assertEqual(len(kept), len(lines) - 1)
                self.kotlin.write_text("".join(kept), encoding="utf-8")
            return prepare

        return {
            "missing frame": (missing_frame, FileNotFoundError),
            "missing TokenBudget.kt": (missing_kotlin, FileNotFoundError),
            "missing FRAME_TOKENS": (remove_pin("FRAME_TOKENS"), AttributeError),
            "missing FRAME_SHA256": (remove_pin("FRAME_SHA256"), AttributeError),
            "missing item": (missing_item, FileNotFoundError),
            "invalid item UTF-8": (invalid_item, UnicodeDecodeError),
            "invalid frame UTF-8": (invalid_frame, UnicodeDecodeError),
            "invalid index UTF-8": (invalid_index, UnicodeDecodeError),
            "missing index": (missing_index, FileNotFoundError),
            "bad estimate": (bad_estimate, ValueError),
            "three-column row": (three_column_row, ValueError),
            "five-column row": (five_column_row, ValueError),
        }

    def assertRaisesWithoutPass(self, exception, message=None):
        self.last_output = io.StringIO()
        returned = None
        raised = None
        try:
            returned = self.run_tool()
        except exception as error:
            raised = error
        self.assertIsNotNone(raised, "expected %s, got %r" % (exception.__name__, returned))
        self.assertNotIn("RESULT PASS", self.last_output.getvalue())
        if message is not None:
            self.assertIn(message, str(raised))

    def missing_file_message(self, path):
        return "[Errno 2] No such file or directory: '%s'" % path

    def error_message(self, name):
        invalid = "'utf-8' codec can't decode byte 0xff in position %d: invalid start byte"
        return {
            "missing frame": lambda: self.missing_file_message(self.data / "frame.txt"),
            "missing TokenBudget.kt": lambda: self.missing_file_message(self.kotlin),
            "missing FRAME_TOKENS": lambda: "'NoneType' object has no attribute 'group'",
            "missing FRAME_SHA256": lambda: "'NoneType' object has no attribute 'group'",
            "missing item": lambda: self.missing_file_message(self.data / "item-0.txt"),
            "invalid item UTF-8": lambda: invalid % 4,
            "invalid frame UTF-8": lambda: invalid % 5,
            "invalid index UTF-8": lambda: invalid % 24,
            "missing index": lambda: self.missing_file_message(self.data / "index.tsv"),
            "bad estimate": lambda: "invalid literal for int() with base 10: 'not-a-number'",
            "three-column row": lambda: "not enough values to unpack (expected 4, got 3)",
            "five-column row": lambda: "too many values to unpack (expected 4)",
        }[name]()

    def test_unreadable_or_invalid_input_never_passes(self):
        self.add_text("page", "bad-page", "mixed page text", 100)
        for name, (prepare, exception) in self.error_cases().items():
            with self.subTest(case=name):
                (self.data / "item-0.txt").write_text("mixed page text", encoding="utf-8")
                self.prepare_data = None
                self.assertPasses(self.run_tool())
                self.prepare_data = prepare
                self.assertRaisesWithoutPass(exception, self.error_message(name))

    def test_tokenizer_and_model_errors_never_pass(self):
        self.add_text("page", "bad-page", "mixed page text", 100)
        self.assertPasses(self.run_tool())
        for target in ("frame", "item"):
            with self.subTest(tokenizer_error=target):
                wanted = self.frame if target == "frame" else "mixed page text"
                self.fail_tokenization = lambda text, wanted=wanted: text == wanted
                self.assertRaisesWithoutPass(RuntimeError, "fake tokenizer failed")
        self.fail_tokenization = None
        self.load_error = RuntimeError("fake model load failed")
        self.assertRaisesWithoutPass(RuntimeError, "fake model load failed")

    def test_cli_errors_exit_nonzero_without_passing(self):
        self.add_text("page", "bad-page", "mixed page text", 100)
        cases = self.error_cases()
        for name, (prepare, exception) in cases.items():
            with self.subTest(case=name):
                (self.data / "item-0.txt").write_text("mixed page text", encoding="utf-8")
                self.prepare_data = prepare
                result = self.run_cli()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("RESULT PASS", result.stdout)
                self.assertIn("%s: %s" % (exception.__name__, self.error_message(name)), result.stderr)
        (self.data / "item-0.txt").write_text("mixed page text", encoding="utf-8")
        self.prepare_data = None
        self.assertPasses(self.run_tool())
        for variable, message in (("FAKE_LOAD_ERROR", "fake model load failed"),
                                  ("FAKE_TOKENIZE_ERROR", "fake tokenizer failed")):
            with self.subTest(case=variable):
                result = self.run_cli({variable: "1"})
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("RESULT PASS", result.stdout)
                self.assertIn(message, result.stderr)

    def test_conservative_prompt_estimate_passes(self):
        self.add_text("page", "roomy-page", "abc def", 10)
        self.add_text("prompt", "conservative", "twenty characters!!!", 30)
        result = self.run_tool()
        self.assertPasses(result)
        self.assertRegex(result[1], r"prompt conservative\s+real\s+20\s+app budget\s+30")


    def test_rare_cjk_ext_prompt_over_ceiling_fails(self):
        self.add("prompt", "rare_cjk_ext", 929, 929)
        self.assertFails(self.run_tool(), ["rare_cjk_ext: 929 real tokens > 928"])

    def test_rand_prompt_over_ceiling_fails(self):
        self.add("prompt", "rand_prompt", 929, 929)
        self.assertFails(self.run_tool(), ["rand_prompt: 929 real tokens > 928"])

    def test_every_adversarial_prompt_name_has_the_same_ceiling(self):
        # Prompts never receive the estimate exemption given to other kinds.
        for name in ("rand_", "rand_prompt", "rand_prompt@LocalEngine.kt",
                     "rare_cjk_ext", "rare_cjk_ext_prompt", "rare_cjk_ext@chat.cpp"):
            with self.subTest(name=name):
                self.rows = []
                self.add("prompt", name, 928, 928)
                self.assertPasses(self.run_tool())
                for estimate, expected in (
                    (929, ["%s: 929 real tokens > 928" % name]),
                    (1000, ["%s: 929 real tokens > 928" % name]),
                    (928, ["%s: 929 real tokens > 928" % name,
                           "%s: app budget 928 < real 929" % name]),
                ):
                    self.rows = []
                    self.add("prompt", name, 929, estimate)
                    self.assertFails(self.run_tool(), expected)

    def test_adversarial_prompt_after_passing_prompt_has_the_same_ceiling(self):
        for name in ("rand_prompt@chat.cpp", "rare_cjk_ext@chat.cpp"):
            with self.subTest(name=name):
                self.rows = []
                self.add("prompt", "ordinary", 20, 20)
                self.add("prompt", name, 929, 929)
                self.assertFails(self.run_tool(), ["%s: 929 real tokens > 928" % name])

    def test_adversarial_prompt_ceiling_uses_tokenizer_count(self):
        for name in ("rand_prompt", "rare_cjk_ext"):
            with self.subTest(name=name):
                self.rows = []
                self.expand_tokens()
                # 464 Kannada characters and one ASCII character give 929 tokens.
                self.add_text("prompt", name, "ಕ" * 464 + "a", 929)
                self.assertFails(self.run_tool(), ["%s: 929 real tokens > 928" % name])

                self.rows = []
                self.merge_tokens()
                # 3,712 characters merge into 928 tokens, which still fits.
                self.add_text("prompt", name, "abcd" * 928, 929)
                self.assertPasses(self.run_tool())

    def test_unavailable_llama_cpp_never_passes(self):
        self.add("page", "ordinary", 3, 3)
        self.assertPasses(self.run_tool())
        self.missing_llama = True
        self.assertRaisesWithoutPass(ModuleNotFoundError, "import of llama_cpp halted")
        self.missing_llama = False
        for error in (ImportError("llama_cpp import failed"),
                      ModuleNotFoundError("No module named 'dependency'", name="dependency")):
            with self.subTest(error=type(error).__name__):
                self.import_error = error
                self.assertRaisesWithoutPass(type(error), str(error))
        self.import_error = None

    def test_cli_unavailable_llama_cpp_exits_nonzero(self):
        self.add("page", "ordinary", 3, 3)
        with mock.patch.object(self.tool, "main", return_value=0):
            self.run_tool()
        script, modules = self.prepare_cli()
        env = dict(os.environ)
        env["PYTHONPATH"] = str(modules)
        module = modules / "llama_cpp.py"
        for content, expected in (
            (None, "ModuleNotFoundError: No module named 'llama_cpp'"),
            ("raise ImportError('llama_cpp import failed')", "ImportError: llama_cpp import failed"),
        ):
            with self.subTest(expected=expected):
                if content is None:
                    module.unlink(missing_ok=True)
                else:
                    module.write_text(content + "\n", encoding="utf-8")
                # -S keeps any installed llama_cpp out of the subprocess.
                result = subprocess.run(
                    [sys.executable, "-B", "-S", str(script), "--model", "fake-model.gguf",
                     "--dir", str(self.data)],
                    cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("RESULT PASS", result.stdout)
                self.assertIn(expected, result.stderr)

    def test_generic_and_permission_errors_loading_model_propagate(self):
        self.add("page", "ordinary", 3, 3)
        for error in (Exception("generic model failure"), PermissionError(13, "model permission denied")):
            with self.subTest(error=type(error).__name__):
                self.load_error = error
                self.assertRaisesWithoutPass(type(error), str(error))
                if type(error) is Exception:
                    with self.assertRaises(Exception) as caught:
                        self.run_tool()
                    self.assertIs(caught.exception, error)
        self.load_error = None

    def test_hash_pin_differing_after_first_eight_characters_fails(self):
        actual = self.pin_sha
        for index in range(8, 64):
            with self.subTest(index=index):
                replacement = "0" if actual[index] != "0" else "1"
                self.pin_sha = actual[:index] + replacement + actual[index + 1:]
                self.assertEqual(self.pin_sha[:8], actual[:8])
                self.assertFails(self.run_tool(), [
                    'pin: set FRAME_TOKENS = %d and FRAME_SHA256 = "%s"' % (len(self.frame), actual)
                ])

    def test_hash_mismatch_fails_even_when_frame_pin_is_larger(self):
        actual = self.pin_sha
        self.pin_tokens = len(self.frame) + 10
        self.pin_sha = actual[:8] + ("0" if actual[8] != "0" else "1") + actual[9:]
        self.assertFails(self.run_tool(), [
            'pin: set FRAME_TOKENS = %d and FRAME_SHA256 = "%s"' % (len(self.frame), actual)
        ])

    def test_prompt_with_1100_tokens_and_matching_estimate_fails(self):
        self.add("prompt", "big", 1100, 1100)
        self.assertFails(self.run_tool(), ["big: 1100 real tokens > 928"])

    def test_failing_prompt_after_several_passing_rows_fails(self):
        self.add("page", "first-page", 5, 5)
        self.add("question", "first-question", 5, 5)
        self.add("prompt", "first-prompt", 5, 5)
        self.add("page", "second-page", 5, 5)
        self.add("prompt", "last", 929, 929)
        self.assertFails(self.run_tool(), ["last: 929 real tokens > 928"])

    def test_all_failures_are_reported_after_first_failing_prompt(self):
        self.add("prompt", "first", 929, 929)
        self.add("prompt", "second", 930, 930)
        self.add("prompt", "third", 20, 19)
        self.add("page", "fourth", 10, 9)
        self.assertFails(self.run_tool(), [
            "first: 929 real tokens > 928",
            "second: 930 real tokens > 928",
            "third: app budget 19 < real 20",
            "page fourth: estimate 9 < real 10",
        ])
        self.rows = []
        self.add("prompt", "first", 20, 19)
        self.add("prompt", "second", 30, 29)
        self.assertFails(self.run_tool(), [
            "first: app budget 19 < real 20",
            "second: app budget 29 < real 30",
        ])

    def test_names_with_leading_whitespace_are_not_exempt(self):
        for kind in ("page", "question"):
            for name in (" rand_x", " rare_cjk_ext", "  rand_x"):
                with self.subTest(kind=kind, name=name):
                    self.rows = []
                    self.add(kind, name, 10, 8)
                    self.assertFails(self.run_tool(), ["%s %s: estimate 8 < real 10" % (kind, name)])

    def test_adversarial_exemption_currently_ignores_size_of_shortfall(self):
        # This documents the checker's current behaviour only. Whether pages or
        # very large underestimates should be exempt is an open question for Mitch.
        for kind in ("page", "question"):
            for name in ("rand_x", "rare_cjk_ext"):
                for estimate in (99, 98, 97, 50, 0):
                    with self.subTest(kind=kind, name=name, estimate=estimate):
                        self.rows = []
                        self.add(kind, name, 100, estimate)
                        self.assertPasses(self.run_tool())



if __name__ == "__main__":
    unittest.main()
