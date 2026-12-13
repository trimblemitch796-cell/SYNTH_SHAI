"""Offline Trust Test Pack: shape checks for docs/OFFLINE_TRUST_TEST_PACK.csv and its table in the .md.

Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
These checks do not run the app. They stop the written evidence from going stale or being edited into nonsense.
"""
import csv
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent
CSV_PATH = ROOT / "docs" / "OFFLINE_TRUST_TEST_PACK.csv"
MD_PATH = ROOT / "docs" / "OFFLINE_TRUST_TEST_PACK.md"
HEADER = ["id", "route", "scenario", "expected", "actual", "build SHA", "PASS/FAIL", "known gap", "notes"]


def matrix_block(text):
    """Only the text between the MATRIX markers: rows copied elsewhere in the document must never count as the matrix."""
    block = re.search(r"<!-- MATRIX:START -->(.*?)<!-- MATRIX:END -->", text, re.S)
    return None if block is None else block.group(1)


def row_is_in_matrix(text, md_line):
    block = matrix_block(text)
    return block is not None and ("\n" + md_line + "\n") in block


class TrustPackMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(CSV_PATH, newline="", encoding="utf-8") as f:
            cls.reader = csv.reader(f)
            cls.rows = list(cls.reader)

    def test_header_is_exact(self):
        self.assertEqual(self.rows[0], HEADER)

    def test_rows_are_well_formed(self):
        body = self.rows[1:]
        self.assertGreaterEqual(len(body), 150)
        ids = [r[0] for r in body]
        self.assertEqual(len(ids), len(set(ids)), "duplicate ids")
        for r in body:
            self.assertEqual(len(r), len(HEADER), r[0])
            self.assertRegex(r[0], r"^(?:[A-Z]{3}|L\d{3})(?:-[0-9A-Za-z]+)+$")
            self.assertIn(r[6], ("PASS", "FAIL", "NOT RUN"), r[0])
            self.assertIn(r[7], ("yes", "no"), r[0])
            self.assertTrue(r[3].strip() and r[4].strip(), r[0])
            if r[6] == "NOT RUN":
                self.assertEqual(r[5], "NOT RUN", r[0])
            else:
                # "<sha>+wt" = built from the working tree on top of <sha> and committed together with this matrix (so a commit never
                # records a matrix that does not match its own code; a commit cannot contain its own hash).
                self.assertRegex(r[5], r"^[0-9a-f]{7,40}(?:\+wt)?$", r[0])

    def test_every_failure_is_a_written_down_gap(self):
        for r in self.rows[1:]:
            if r[6] == "FAIL":
                self.assertEqual(r[7], "yes", "%s fails but is not marked as a known gap" % r[0])
            if r[7] == "yes":
                self.assertEqual(r[6], "FAIL", "%s is marked a gap but does not fail: update the pack" % r[0])

    def test_route_families_are_all_present(self):
        prefixes = {r[0].split("-")[0] for r in self.rows[1:]}
        self.assertTrue({"NEG", "MAL", "BYP", "MIS", "NOM", "HIS", "RTE", "EMU", "TWN", "VIE", "L001"} <= prefixes, prefixes)

    def test_markdown_table_matches_csv(self):
        text = MD_PATH.read_text(encoding="utf-8")
        block = re.search(r"<!-- MATRIX:START -->(.*?)<!-- MATRIX:END -->", text, re.S)
        self.assertIsNotNone(block)
        table_ids = re.findall(r"^\| ((?:[A-Z]{3}|L\d{3})(?:-[0-9A-Za-z]+)+) \|", block.group(1), re.M)
        self.assertEqual(table_ids, [r[0] for r in self.rows[1:]])

    def test_emulator_rows_equal_the_generator(self):
        # SHAI's 97f7361 review: the emulator rows are hand-filled in build_trust_matrix.py; the CSV and the .md table must
        # carry exactly that text (regenerate with: build_trust_matrix.py --emulator-rows). Round 2 by Lil Sibling (Grok Bot).
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_trust_matrix", ROOT / "android-app" / "tools" / "build_trust_matrix.py")
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        csv_rows = {r[0]: r for r in self.rows[1:]}
        text = MD_PATH.read_text(encoding="utf-8")
        for row in gen.EMULATOR_ROWS:
            self.assertEqual(csv_rows.get(row[0]), list(row), row[0])
            md_line = "| " + " | ".join(gen.md_cell(x) for x in row[:8]) + " |"
            self.assertTrue(row_is_in_matrix(text, md_line), row[0] + ": row missing or different INSIDE the MATRIX markers")
        self.assertTrue(CSV_PATH.read_bytes().count(b"\r\n") >= len(self.rows), "CSV keeps CRLF line endings")

    def test_a_correct_row_outside_the_markers_cannot_hide_a_corrupted_row_inside(self):
        # SHAI's review of 189c303: the first version searched the whole document. Round 3 by Lil Sibling (Grok Bot).
        good = "| EMU-06R | route | scenario | expected | actual | NOT RUN | NOT RUN | no |"
        bad = "| EMU-06R | route | scenario | expected | actual | NOT RUN | NOT RUN | no Combined candidate (...) |"
        header = "| id | route |\n|---|---|"
        corrupted = "intro\n" + good + "\n<!-- MATRIX:START -->\n" + header + "\n" + bad + "\n<!-- MATRIX:END -->\nend\n"
        self.assertIn("\n" + good + "\n", corrupted, "the whole-document search would have been fooled")
        self.assertFalse(row_is_in_matrix(corrupted, good))
        fine = "intro\n<!-- MATRIX:START -->\n" + header + "\n" + good + "\n<!-- MATRIX:END -->\nend\n"
        self.assertTrue(row_is_in_matrix(fine, good))
        self.assertFalse(row_is_in_matrix("no markers at all\n" + good + "\n", good))
        self.assertFalse(row_is_in_matrix(good + "\n", good), "a copied row elsewhere with no markers is not the matrix")

    def test_document_has_required_sections(self):
        text = MD_PATH.read_text(encoding="utf-8")
        for needle in ("Route map", "known gaps", "Device evidence checklist", "Result (fill in)",
                       "Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch"):
            self.assertIn(needle, text)

    def test_no_secret_looking_text(self):
        blob = CSV_PATH.read_text(encoding="utf-8") + MD_PATH.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"(ghp_|github_pat_|sk-[A-Za-z0-9]{20}|AKIA[0-9A-Z]{16}|-----BEGIN)", blob))
        self.assertNotIn("Sayed", blob)


if __name__ == "__main__":
    unittest.main()
