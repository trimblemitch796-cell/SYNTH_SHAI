"""Offline check: every test_*.py file in this repo is actually run by CI.

`python -m unittest discover` from the repo root only walks into folders that
have an `__init__.py` (Python 3.11 and newer do not search namespace
folders). A test file put in a folder without one is silently never run by
the main verification workflow, and the run still says OK.

Rule: every test_*.py file must be either
  * found by the root `python -m unittest discover` (top level, or every
    folder above it has an `__init__.py`), or
  * inside a folder that a workflow in .github/workflows runs with
    `unittest discover -s <that folder>` (for example plugins/shai_mcp_v01).
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Build output, caches and third-party trees are not our test files.
SKIP_DIRS = {"build", "node_modules", "__pycache__", "venv"}
# `unittest discover ... -s <dir>` or `--start-directory <dir>`, quotes optional.
_START_DIR = re.compile(
    r"unittest\s+discover\b[^\n]*?(?:-s|--start-directory)[ =]+['\"]?([^\s'\"]+)"
)


def test_files(root):
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
        )
        for name in sorted(filenames):
            if name.startswith("test_") and name.endswith(".py"):
                found.append(Path(dirpath) / name)
    return found


def found_by_root_discover(root, path):
    """True if root `unittest discover` reaches this file's folder."""
    folder = path.parent
    while folder != root:
        if not (folder / "__init__.py").is_file():
            return False
        folder = folder.parent
    return True


def workflow_start_dirs(root):
    """Folders (relative, '/'-separated) that workflows run discover -s on."""
    dirs = set()
    wf = root / ".github" / "workflows"
    if not wf.is_dir():
        return dirs
    for path in sorted(wf.iterdir()):
        if path.suffix not in (".yml", ".yaml"):
            continue
        for match in _START_DIR.finditer(path.read_text(encoding="utf-8")):
            dirs.add(match.group(1).strip("/").removeprefix("./"))
    return dirs


def uncovered_test_files(root):
    root = Path(root).resolve()
    start_dirs = workflow_start_dirs(root)
    missing = []
    for path in test_files(root):
        if found_by_root_discover(root, path):
            continue
        rel_dir = path.parent.relative_to(root).as_posix()
        if rel_dir in start_dirs:
            continue
        missing.append(path.relative_to(root).as_posix())
    return missing


class CheckerSelfTests(unittest.TestCase):
    def _tree(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return root

    def test_top_level_file_is_covered(self):
        root = self._tree({"test_a.py": ""})
        self.assertEqual(uncovered_test_files(root), [])

    def test_package_file_is_covered(self):
        root = self._tree({"pkg/__init__.py": "", "pkg/sub/__init__.py": "",
                           "pkg/sub/test_b.py": ""})
        self.assertEqual(uncovered_test_files(root), [])

    def test_folder_without_init_is_flagged(self):
        root = self._tree({"loose/test_c.py": ""})
        self.assertEqual(uncovered_test_files(root), ["loose/test_c.py"])

    def test_missing_init_higher_up_is_flagged(self):
        root = self._tree({"outer/inner/__init__.py": "", "outer/inner/test_d.py": ""})
        self.assertEqual(uncovered_test_files(root), ["outer/inner/test_d.py"])

    def test_workflow_start_dir_covers_folder(self):
        root = self._tree({
            "plugins/x/test_e.py": "",
            ".github/workflows/x.yml":
                "      - run: python -m unittest discover -s plugins/x -p 'test_*.py' -v\n",
        })
        self.assertEqual(uncovered_test_files(root), [])

    def test_quoted_and_long_option_forms(self):
        root = self._tree({
            "a/test_f.py": "", "b/test_g.py": "",
            ".github/workflows/y.yaml":
                "run: python -m unittest discover -s \"./a/\" -v\n"
                "run: python3 -m unittest discover --start-directory=b\n",
        })
        self.assertEqual(uncovered_test_files(root), [])

    def test_workflow_for_other_folder_does_not_count(self):
        root = self._tree({
            "plugins/x/test_e.py": "", "plugins/y/test_h.py": "",
            ".github/workflows/x.yml": "run: python -m unittest discover -s plugins/x\n",
        })
        self.assertEqual(uncovered_test_files(root), ["plugins/y/test_h.py"])

    def test_start_dir_does_not_cover_subfolders_without_init(self):
        root = self._tree({
            "plugins/x/deeper/test_i.py": "",
            ".github/workflows/x.yml": "run: python -m unittest discover -s plugins/x\n",
        })
        self.assertEqual(uncovered_test_files(root), ["plugins/x/deeper/test_i.py"])

    def test_skipped_and_hidden_dirs_are_ignored(self):
        root = self._tree({"build/test_j.py": "", ".venv/test_k.py": "",
                           "node_modules/m/test_l.py": ""})
        self.assertEqual(uncovered_test_files(root), [])


class RepoCoverageTests(unittest.TestCase):
    def test_this_file_is_found(self):
        self.assertIn(Path(__file__).resolve(), [p.resolve() for p in test_files(ROOT)])

    def test_every_test_file_is_run_by_ci(self):
        self.assertGreater(len(test_files(ROOT)), 10)
        missing = uncovered_test_files(ROOT)
        self.assertEqual(
            missing, [],
            "These test files are never run: root `unittest discover` skips "
            "folders without __init__.py and no workflow runs `unittest discover "
            "-s` on their folder. Add an __init__.py (if the folder imports "
            "cleanly as a package) or a workflow step: %s" % ", ".join(missing),
        )


if __name__ == "__main__":
    unittest.main()
