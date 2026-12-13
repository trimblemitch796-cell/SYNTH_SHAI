"""Offline Trust Test Pack: static wiring checks for every route by which output reaches the Android user.

Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
Reads source files only: no device, model or network. See docs/OFFLINE_TRUST_TEST_PACK.md.
"""
import importlib.util
import pathlib
import unittest

CHECKS = pathlib.Path(__file__).resolve().parent / "android-app" / "tools" / "offline_trust_checks.py"


def load_rows():
    spec = importlib.util.spec_from_file_location("offline_trust_checks", CHECKS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.rows()


class AndroidOutputRoutesTest(unittest.TestCase):
    def test_every_row_behaves_as_documented(self):
        for r in load_rows():
            with self.subTest(r["id"]):
                if r["known_gap"] == "yes":
                    self.assertEqual(
                        r["result"], "FAIL",
                        "%s is documented as a known gap but now passes: update docs/OFFLINE_TRUST_TEST_PACK.md and the gap mark" % r["id"])
                else:
                    self.assertEqual(r["result"], "PASS", "%s: %s" % (r["id"], r["actual"]))

    def test_row_ids_are_unique_and_complete(self):
        rows = load_rows()
        ids = [r["id"] for r in rows]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 13)
        for r in rows:
            for key in ("id", "route", "scenario", "expected", "actual", "result", "known_gap", "note"):
                self.assertIn(key, r)
            self.assertIn(r["result"], ("PASS", "FAIL"))


if __name__ == "__main__":
    unittest.main()
