"""Offline check: a test file's `if __name__ == "__main__":` block comes last.

If that block sits above some test classes, `python test_x.py` stops early:
unittest.main() runs before Python has read the later classes, so only some
tests run and the run still says OK. `python -m unittest discover` would run
them all, so the two ways of running the file disagree quietly.
SHAI found this in voice guard gate 3 round 12 (25 of 42 tests ran directly).

Rule: in every test*.py file in this repo, a top-level
`if __name__ == "__main__":` block must be the last top-level statement.
"""
import ast
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Build output, caches and third-party trees are not our test files.
SKIP_DIRS = {"build", "node_modules", "__pycache__", "venv"}


def _is_main_guard(node):
    """True for `if __name__ == "__main__":` (either side of the ==)."""
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    test = node.test
    if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
        return False
    sides = [test.left, test.comparators[0]]
    has_name = any(isinstance(s, ast.Name) and s.id == "__name__" for s in sides)
    has_main = any(isinstance(s, ast.Constant) and s.value == "__main__" for s in sides)
    return has_name and has_main


def statements_after_main_guard(source):
    """Names of top-level statements that come after the main block ([] if fine)."""
    body = ast.parse(source).body
    for i, node in enumerate(body):
        if _is_main_guard(node):
            return [
                getattr(n, "name", type(n).__name__) + " (line %d)" % n.lineno
                for n in body[i + 1:]
            ]
    return []


def repo_test_files():
    found = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(
            d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
        )
        for name in sorted(filenames):
            if name.startswith("test") and name.endswith(".py"):
                found.append(Path(dirpath) / name)
    return found


class CheckerSelfTests(unittest.TestCase):
    def test_block_before_a_class_is_found(self):
        src = (
            "import unittest\n"
            "class A(unittest.TestCase):\n    def test_a(self): pass\n"
            "if __name__ == '__main__':\n    unittest.main()\n"
            "class B(unittest.TestCase):\n    def test_b(self): pass\n"
        )
        self.assertEqual(statements_after_main_guard(src), ["B (line 6)"])

    def test_reversed_comparison_is_found(self):
        src = "if '__main__' == __name__:\n    pass\ndef helper(): pass\n"
        self.assertEqual(statements_after_main_guard(src), ["helper (line 3)"])

    def test_any_statement_after_the_block_is_found(self):
        src = "if __name__ == \"__main__\":\n    pass\nX = 1\n"
        self.assertEqual(statements_after_main_guard(src), ["Assign (line 3)"])

    def test_block_last_is_fine(self):
        src = (
            "import unittest\n"
            "class A(unittest.TestCase):\n    def test_a(self): pass\n"
            "if __name__ == '__main__':\n    unittest.main()\n"
        )
        self.assertEqual(statements_after_main_guard(src), [])

    def test_no_block_is_fine(self):
        self.assertEqual(statements_after_main_guard("X = 1\n"), [])

    def test_other_if_blocks_are_ignored(self):
        src = "if __name__ != '__main__':\n    pass\nX = 1\n"
        self.assertEqual(statements_after_main_guard(src), [])

    def test_skipped_dirs_are_not_scanned(self):
        for path in repo_test_files():
            parts = path.relative_to(ROOT).parts[:-1]
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertFalse(any(p in SKIP_DIRS or p.startswith(".") for p in parts))


class RepoTestFilesTests(unittest.TestCase):
    def test_this_file_is_found(self):
        self.assertIn(Path(__file__).resolve(), [p.resolve() for p in repo_test_files()])

    def test_main_block_is_last_in_every_test_file(self):
        files = repo_test_files()
        self.assertGreater(len(files), 10)
        for path in files:
            rel = str(path.relative_to(ROOT))
            with self.subTest(file=rel):
                after = statements_after_main_guard(path.read_text(encoding="utf-8"))
                self.assertEqual(
                    after, [],
                    "%s: move the `if __name__ == \"__main__\":` block to the end; "
                    "these come after it and are skipped by `python %s`: %s"
                    % (rel, rel, ", ".join(after)),
                )


if __name__ == "__main__":
    unittest.main()
