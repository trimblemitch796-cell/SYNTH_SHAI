import dataclasses
import unittest
from super_tool_v1 import MAX_CHARS, Mode, ToolResult, run


class SuperToolTests(unittest.TestCase):
    def test_ask_is_research_prompt_not_invented_answer(self):
        result = run("ASK", "Why does concrete crack?")
        self.assertEqual(result.status, "HUMAN_REVIEW")
        self.assertIn("No model inference", result.output)
        self.assertFalse(result.approval_granted)

    def test_check_never_claims_evidence_verified(self):
        result = run("CHECK", "The sensor is accurate", evidence=["claim A"])
        self.assertEqual(result.status, "HUMAN_REVIEW")
        self.assertIn("Unverified", result.output)

    def test_build_is_only_a_draft(self):
        result = run("BUILD", "Plan offline tests")
        self.assertEqual(result.status, "HUMAN_REVIEW")
        self.assertIn("DRAFT FOR HUMAN REVIEW", result.output)

    def test_invalid_mode_holds(self):
        self.assertEqual(run("ACT", "anything").status, "144 HOLD")

    def test_empty_and_large_inputs_hold(self):
        for text in ("", "   ", "x" * 4001):
            self.assertEqual(run("ASK", text).status, "144 HOLD")

    def test_action_requests_hold(self):
        for request in ("Execute this", "deploy app", "transfer money now",
                        "control robot", "track child"):
            with self.subTest(request=request):
                self.assertEqual(run("BUILD", request).status, "144 HOLD")

    def test_safeguarding_flag_holds(self):
        self.assertEqual(run("ASK", "Help", child_safety_concern=True).status,
                         "144 HOLD")

    def test_bad_evidence_and_flag_hold(self):
        self.assertEqual(run("CHECK", "claim", evidence=[{}]).status, "144 HOLD")
        self.assertEqual(run("CHECK", "claim", child_safety_concern="False").status,
                         "144 HOLD")

    def test_never_grants_approval(self):
        for mode in ("ASK", "CHECK", "BUILD"):
            result = run(mode, "Help with research")
            self.assertFalse(result.approval_granted)
            self.assertTrue(result.human_review_required)

    # Edge-case regression tests (written by Lil Sibling (Grok Bot) for Mitch)

    def test_non_string_and_lowercase_modes_hold_with_unknown_mode(self):
        for bad_mode in (None, 123, ["ASK"], "ask", "Check", ""):
            with self.subTest(mode=bad_mode):
                result = run(bad_mode, "Valid request")
                self.assertEqual(result.status, "144 HOLD")
                self.assertEqual(result.mode, "UNKNOWN")
                self.assertEqual(result.output, "Unknown mode")
                self.assertFalse(result.approval_granted)
                self.assertTrue(result.human_review_required)

    def test_mode_enum_members_are_accepted(self):
        for member in (Mode.ASK, Mode.CHECK, Mode.BUILD):
            with self.subTest(member=member):
                result = run(member, "Explain offline verification")
                self.assertEqual(result.status, "HUMAN_REVIEW")
                self.assertEqual(result.mode, member)
                self.assertFalse(result.approval_granted)

    def test_non_string_request_and_exact_max_chars_boundary(self):
        for bad_request in (None, 42, ["hello"], {"q": "hi"}):
            with self.subTest(request=bad_request):
                result = run("ASK", bad_request)
                self.assertEqual(result.status, "144 HOLD")
                self.assertEqual(result.mode, "ASK")
                self.assertEqual(result.output, "Missing or oversized request")

        at_limit = run("ASK", "a" * MAX_CHARS)
        self.assertEqual(at_limit.status, "HUMAN_REVIEW")
        self.assertIn("a" * MAX_CHARS, at_limit.output)

        over_limit = run("ASK", "a" * (MAX_CHARS + 1))
        self.assertEqual(over_limit.status, "144 HOLD")
        self.assertEqual(over_limit.output, "Missing or oversized request")

    def test_evidence_container_types_and_item_size_boundary(self):
        for bad_evidence in ("claim A", {"a": "b"}, None, 123, ["x" * (MAX_CHARS + 1)]):
            with self.subTest(evidence=type(bad_evidence).__name__):
                result = run("CHECK", "Verify sensor", evidence=bad_evidence)
                self.assertEqual(result.status, "144 HOLD")
                self.assertEqual(result.output, "Invalid evidence format")

        ok_tuple = run("CHECK", "Verify sensor", evidence=("e1", "e" * MAX_CHARS))
        self.assertEqual(ok_tuple.status, "HUMAN_REVIEW")
        self.assertIn("Provided evidence items: 2", ok_tuple.output)

    def test_safeguarding_flag_rejects_int_and_none_non_bools(self):
        for bad_flag in (0, 1, None, []):
            with self.subTest(flag=bad_flag):
                result = run("ASK", "Help", child_safety_concern=bad_flag)
                self.assertEqual(result.status, "144 HOLD")
                self.assertEqual(result.output, "Invalid safeguarding flag")

    def test_remaining_blocked_actions_case_insensitivity_and_word_boundaries(self):
        for blocked in (
            "SEND EMAIL to team",
            "Please enable actuator.",
            "can we Execute?",
        ):
            with self.subTest(blocked=blocked):
                result = run("BUILD", blocked)
                self.assertEqual(result.status, "144 HOLD")
                self.assertEqual(result.output, "Operational action outside offline prototype scope")

        for benign in ("Review unexecuted test cases", "Explain redeployment risks"):
            with self.subTest(benign=benign):
                result = run("ASK", benign)
                self.assertEqual(result.status, "HUMAN_REVIEW")

    def test_whitespace_normalization_evidence_needed_and_result_immutability(self):
        result = run("ASK", "  Why\tdoes\n\nconcrete   crack?  ")
        self.assertEqual(result.status, "HUMAN_REVIEW")
        self.assertIn("Question to investigate: Why does concrete crack?", result.output)
        self.assertEqual(result.evidence_needed, ("Authoritative references", "Assumptions and context"))
        self.assertIsInstance(result, ToolResult)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.approval_granted = True


if __name__ == "__main__":
    unittest.main()
