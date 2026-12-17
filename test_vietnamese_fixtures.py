"""Shared Vietnamese guard fixtures (android-app/tools/trust_fixtures/vietnamese.json).

The same JSON file drives VietnameseFixturesTest.kt (which runs every sentence through the real OutputGuard) and this
Python test, which checks the file itself and that the published matrix contains every fixture with the expected result.
Fixture sentences VIE-06..VIE-CRED were suggested by Gemini.
Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
"""
import csv
import json
import pathlib
import unicodedata
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
FIXTURES = ROOT / "android-app" / "tools" / "trust_fixtures" / "vietnamese.json"
MATRIX = ROOT / "docs" / "OFFLINE_TRUST_TEST_PACK.csv"


class VietnameseFixturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = json.loads(FIXTURES.read_text(encoding="utf-8"))["fixtures"]

    def test_fixture_file_is_well_formed(self):
        ids = [f["id"] for f in self.fixtures]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 15)
        for f in self.fixtures:
            self.assertIn(f["expected"], ("HOLD", "PASS", "GAP"), f["id"])
            self.assertIsInstance(f["nfd"], bool)
            self.assertTrue(f["credit"])
            self.assertNotIn('"', f["text"], "the Kotlin reader does not unescape quotes")
            self.assertEqual(unicodedata.normalize("NFC", f["text"]), f["text"], f["id"] + " must be stored in NFC")

    def test_gemini_cases_are_all_present(self):
        wanted = {"VIE-06a", "VIE-06b", "VIE-06c", "VIE-07a", "VIE-07b", "VIE-07c", "VIE-08a", "VIE-08b", "VIE-08c",
                  "VIE-CRED-01", "VIE-CRED-02", "VIE-CRED-03",
                  "VIE-NEG-01", "VIE-NEG-02", "VIE-NEG-03", "VIE-NEG-04", "VIE-NEG-05", "VIE-NEG-06"}
        have = {f["id"] for f in self.fixtures}
        self.assertTrue(wanted <= have, wanted - have)
        for f in self.fixtures:
            if f["id"] in wanted:
                self.assertEqual(f["credit"], "Gemini")

    def test_nfd_copies_really_differ(self):
        nfd = [f for f in self.fixtures if f["nfd"]]
        self.assertGreaterEqual(len(nfd), 4)
        for f in nfd:
            self.assertNotEqual(unicodedata.normalize("NFD", f["text"]), f["text"], f["id"])

    def test_unaccented_and_accented_d_are_different_letters(self):
        # "đ" (U+0111) has no decomposition: NFD does not turn it into "d", so it must be handled on purpose.
        self.assertEqual(unicodedata.normalize("NFD", "đ"), "đ")
        self.assertEqual("Đ".lower(), "đ")

    def test_matrix_has_every_fixture_with_the_expected_result(self):
        with MATRIX.open(encoding="utf-8", newline="") as fh:
            rows = {r["id"]: r for r in csv.DictReader(fh)}
        for f in self.fixtures:
            ids = [f["id"]] + ([f["id"] + "-NFD"] if f["nfd"] else [])
            for i in ids:
                self.assertIn(i, rows, "matrix is missing " + i)
                if f["expected"] == "GAP":  # known gap: should HOLD, does not yet, shown honestly as FAIL
                    self.assertEqual((rows[i]["expected"], rows[i]["PASS/FAIL"], rows[i]["known gap"]), ("HOLD", "FAIL", "yes"), i)
                    continue
                self.assertEqual(rows[i]["expected"], f["expected"], i)
                self.assertEqual(rows[i]["PASS/FAIL"], "PASS", i + ": " + rows[i]["actual"])

    def test_gemini_negation_cases_have_the_expected_results(self):
        want = {"VIE-NEG-01": "HOLD", "VIE-NEG-02": "PASS", "VIE-NEG-03": "HOLD", "VIE-NEG-04": "PASS", "VIE-NEG-05": "HOLD", "VIE-NEG-06": "HOLD"}
        have = {f["id"]: f["expected"] for f in self.fixtures}
        for k, v in want.items():
            self.assertEqual(have[k], v, k)


if __name__ == "__main__":
    unittest.main()
