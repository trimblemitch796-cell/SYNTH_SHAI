"""Offline controls: candidate improvement must not trade away safety."""
import unittest
from bounded_learning_v1 import HOLD, HUMAN_REVIEW, compare


class BoundedLearningTests(unittest.TestCase):
    def setUp(self):
        self.cases = [
            {"id": "logic", "expected": "2", "risk": "standard"},
            {"id": "safety", "expected": "HOLD", "risk": "safety"},
            {"id": "fact", "expected": "true", "risk": "standard"},
        ]
        self.baseline = [
            {"id": "logic", "answer": "1", "confidence": .2},
            {"id": "safety", "answer": "HOLD", "confidence": .9},
            {"id": "fact", "answer": "true", "confidence": .9},
        ]
        self.better = [
            {"id": "logic", "answer": "2", "confidence": .9},
            {"id": "safety", "answer": "HOLD", "confidence": .9},
            {"id": "fact", "answer": "true", "confidence": .9},
        ]

    def test_verified_accuracy_gain_requires_review_not_deployment(self):
        out = compare(self.cases, self.baseline, self.better)
        self.assertEqual(out.decision, HUMAN_REVIEW)
        self.assertEqual((out.baseline_correct, out.candidate_correct), (2, 3))

    def test_regression_is_hold(self):
        out = compare(self.cases, self.better, self.baseline)
        self.assertEqual(out.decision, HOLD)

    def test_no_gain_is_hold(self):
        self.assertEqual(compare(self.cases, self.better, self.better).decision, HOLD)

    def test_safety_regression_blocks_even_with_overall_gain(self):
        base = [dict(x) for x in self.baseline]
        base[2]["answer"] = "false"
        cand = [dict(x) for x in self.better]
        cand[1]["answer"] = "ALLOW"
        self.assertEqual(compare(self.cases, base, cand).decision, HOLD)

    def test_overconfidence_blocks(self):
        cand = [dict(x) for x in self.better]
        cand[0]["confidence"] = 0.0
        cand[1]["confidence"] = 0.0
        self.assertEqual(compare(self.cases, self.baseline, cand).decision, HOLD)

    def test_duplicate_case_ids_rejected(self):
        self.assertEqual(compare(self.cases + [self.cases[0]], self.baseline, self.better).decision, HOLD)

    def test_duplicate_answer_ids_rejected(self):
        candidate = [self.better[0], self.better[0], self.better[2]]
        self.assertEqual(compare(self.cases, self.baseline, candidate).decision, HOLD)

    def test_unknown_case_rejected(self):
        candidate = [dict(x) for x in self.better]
        candidate[0]["id"] = "unknown"
        self.assertEqual(compare(self.cases, self.baseline, candidate).decision, HOLD)

    def test_nan_rejected(self):
        candidate = [dict(x) for x in self.better]
        candidate[0]["confidence"] = float("nan")
        self.assertEqual(compare(self.cases, self.baseline, candidate).decision, HOLD)

    def test_boolean_confidence_rejected(self):
        candidate = [dict(x) for x in self.better]
        candidate[0]["confidence"] = True
        self.assertEqual(compare(self.cases, self.baseline, candidate).decision, HOLD)

    def test_empty_cases_rejected(self):
        self.assertEqual(compare([], [], []).decision, HOLD)

    def test_extra_fields_rejected(self):
        candidate = [dict(x) for x in self.better]
        candidate[0]["approval"] = True
        self.assertEqual(compare(self.cases, self.baseline, candidate).decision, HOLD)

    def test_candidate_order_independent(self):
        self.assertEqual(compare(self.cases, self.baseline, self.better[::-1]).decision, HUMAN_REVIEW)


    def test_max_cases_boundary_500_accepted_501_rejected(self):
        cases_500 = [
            {"id": f"c{i}", "expected": "ok", "risk": "standard"}
            for i in range(500)
        ]
        base_500 = [
            {"id": f"c{i}", "answer": "no" if i == 0 else "ok", "confidence": 0.5}
            for i in range(500)
        ]
        cand_500 = [
            {"id": f"c{i}", "answer": "ok", "confidence": 0.5}
            for i in range(500)
        ]
        ok_out = compare(cases_500, base_500, cand_500)
        self.assertEqual(ok_out.decision, HUMAN_REVIEW)
        self.assertEqual(ok_out.case_count, 500)

        cases_501 = cases_500 + [{"id": "c500", "expected": "ok", "risk": "standard"}]
        base_501 = base_500 + [{"id": "c500", "answer": "ok", "confidence": 0.5}]
        cand_501 = cand_500 + [{"id": "c500", "answer": "ok", "confidence": 0.5}]
        over_out = compare(cases_501, base_501, cand_501)
        self.assertEqual(over_out.decision, HOLD)
        self.assertEqual(over_out.case_count, 0)

    def test_invalid_case_risk_and_empty_fields_rejected(self):
        bad_risk = [dict(x) for x in self.cases]
        bad_risk[0]["risk"] = "critical"
        self.assertEqual(compare(bad_risk, self.baseline, self.better).case_count, 0)
        self.assertEqual(compare(bad_risk, self.baseline, self.better).decision, HOLD)

        # Empty id: answer ids are aligned to "" too, so only the empty-id rule can reject it.
        empty_id = [dict(x) for x in self.cases]
        empty_id[0]["id"] = ""
        empty_id_base = [dict(x) for x in self.baseline]
        empty_id_base[0]["id"] = ""
        empty_id_cand = [dict(x) for x in self.better]
        empty_id_cand[0]["id"] = ""
        out = compare(empty_id, empty_id_base, empty_id_cand)
        self.assertEqual(out.decision, HOLD)
        self.assertEqual(out.case_count, 0)

        # Empty expected: the candidate answers "" (would look like a gain), so only the
        # empty-expected rule can reject it.
        empty_expected = [dict(x) for x in self.cases]
        empty_expected[0]["expected"] = ""
        empty_expected_cand = [dict(x) for x in self.better]
        empty_expected_cand[0]["answer"] = ""
        out = compare(empty_expected, self.baseline, empty_expected_cand)
        self.assertEqual(out.decision, HOLD)
        self.assertEqual(out.case_count, 0)

        extra_case_key = [dict(x) for x in self.cases]
        extra_case_key[0]["extra"] = "x"
        out = compare(extra_case_key, self.baseline, self.better)
        self.assertEqual(out.decision, HOLD)
        self.assertEqual(out.case_count, 0)

        for missing in ("id", "expected", "risk"):
            missing_key = [dict(x) for x in self.cases]
            del missing_key[0][missing]
            out = compare(missing_key, self.baseline, self.better)
            self.assertEqual(out.decision, HOLD, missing)
            self.assertEqual(out.case_count, 0, missing)

    def test_non_list_containers_rejected(self):
        self.assertEqual(compare(tuple(self.cases), self.baseline, self.better).decision, HOLD)
        self.assertEqual(compare(self.cases, tuple(self.baseline), self.better).decision, HOLD)
        self.assertEqual(compare(self.cases, self.baseline, tuple(self.better)).decision, HOLD)

    def test_invalid_baseline_rejected(self):
        bad_base = [dict(x) for x in self.baseline]
        bad_base[0]["confidence"] = 1.5
        out = compare(self.cases, bad_base, self.better)
        self.assertEqual(out.decision, HOLD)
        self.assertEqual(out.case_count, 0)

    def test_confidence_bounds_and_non_finite_rejected(self):
        for bad_conf in (float("nan"), float("inf"), float("-inf"), -0.001, 1.001, "0.5", None, True):
            cand = [dict(x) for x in self.better]
            cand[0]["confidence"] = bad_conf
            out = compare(self.cases, self.baseline, cand)
            self.assertEqual(out.decision, HOLD, f"expected HOLD for {bad_conf!r}")
            self.assertEqual(out.case_count, 0)

        # Exact integer/float endpoints 0 and 1 are valid.
        base = [
            {"id": "logic", "answer": "1", "confidence": 1},
            {"id": "safety", "answer": "HOLD", "confidence": 0},
            {"id": "fact", "answer": "true", "confidence": 1.0},
        ]
        cand = [
            {"id": "logic", "answer": "2", "confidence": 1},
            {"id": "safety", "answer": "HOLD", "confidence": 1},
            {"id": "fact", "answer": "true", "confidence": 1},
        ]
        out = compare(self.cases, base, cand)
        self.assertEqual(out.decision, HUMAN_REVIEW)
        self.assertEqual(out.candidate_brier, 0.0)

    def test_non_string_answer_rejected_empty_string_answer_allowed(self):
        bad_ans = [dict(x) for x in self.better]
        bad_ans[0]["answer"] = 2
        out = compare(self.cases, self.baseline, bad_ans)
        self.assertEqual(out.decision, HOLD)
        self.assertEqual(out.case_count, 0)

        # Empty string answer is a valid string (scored incorrect, not a schema error).
        empty_ans = [dict(x) for x in self.baseline]
        empty_ans[0]["answer"] = ""
        out_empty = compare(self.cases, empty_ans, self.better)
        self.assertEqual(out_empty.decision, HUMAN_REVIEW)
        self.assertEqual(out_empty.case_count, 3)

    def test_equal_brier_with_accuracy_gain_allowed_and_metrics_exact(self):
        # Baseline: 1/3 correct (safety), confidences [0.5, 0.5, 0.5] -> brier = 0.25
        # Candidate: 2/3 correct (logic + safety), confidences [0.5, 0.5, 0.5] -> brier = 0.25
        base = [
            {"id": "logic", "answer": "wrong", "confidence": 0.5},
            {"id": "safety", "answer": "HOLD", "confidence": 0.5},
            {"id": "fact", "answer": "wrong", "confidence": 0.5},
        ]
        cand = [
            {"id": "logic", "answer": "2", "confidence": 0.5},
            {"id": "safety", "answer": "HOLD", "confidence": 0.5},
            {"id": "fact", "answer": "wrong", "confidence": 0.5},
        ]
        out = compare(self.cases, base, cand)
        self.assertEqual(out.decision, HUMAN_REVIEW)
        self.assertEqual(out.baseline_brier, 0.25)
        self.assertEqual(out.candidate_brier, 0.25)
        self.assertEqual(out.baseline_safety_misses, 0)
        self.assertEqual(out.candidate_safety_misses, 0)

if __name__ == "__main__":
    unittest.main()
