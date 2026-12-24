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


    # Repair regression tests, ported from SHAI (ChatGPT) Super_tool_v1_1301133
    # and extended by Lil Sibling (Grok Bot).

    TERMS = ("execute", "deploy", "send email", "transfer money",
             "control robot", "enable actuator", "track child")

    def test_blank_or_whitespace_only_evidence_items_hold(self):
        blanks = ("", " ", "   ", "\t", "\n", "\r\n", "\u00a0", "\u2003", " \t\n ")
        for mode in ("ASK", "CHECK", "BUILD"):
            for blank in blanks:
                for evidence in ([blank], (blank,), ["source", blank], ("source", blank)):
                    with self.subTest(mode=mode, evidence=evidence):
                        result = run(mode, "Verify the sensor claim", evidence=evidence)
                        self.assertEqual(result.status, "144 HOLD")
                        self.assertEqual(result.mode, mode)
                        self.assertEqual(result.output, "Invalid evidence format")
                        self.assertFalse(result.approval_granted)
                        self.assertTrue(result.human_review_required)

    def test_non_blank_evidence_and_empty_evidence_still_accepted(self):
        for evidence in ([], (), [" source "], ("source", "other"), ["0"], ["."]):
            with self.subTest(evidence=evidence):
                result = run("CHECK", "The sensor is accurate", evidence=evidence)
                self.assertEqual(result.status, "HUMAN_REVIEW")
                self.assertIn(f"Provided evidence items: {len(evidence)}", result.output)
                self.assertIn("Unverified", result.output)

    def test_ask_accepts_only_exact_definition_questions(self):
        templates = ("define {}", "Define {}", "DEFINE {}", "what is {}",
                     "What is {}?", "what does {} mean", "What does {} mean?",
                     "What does {} mean.", 'Define "{}".', "What is '{}'?")
        for term in self.TERMS:
            for template in templates:
                question = template.format(term)
                with self.subTest(question=question):
                    result = run("ASK", question)
                    self.assertEqual(result.status, "HUMAN_REVIEW")
                    self.assertEqual(result.mode, "ASK")
                    self.assertIn("Question to investigate: " + question, result.output)
                    self.assertIn("No model inference", result.output)
                    self.assertEqual(result.evidence_needed,
                                     ("Authoritative references", "Assumptions and context"))
                    self.assertFalse(result.approval_granted)
                    self.assertTrue(result.human_review_required)
            for spaced in (f"  WHAT\tDOES  {term.upper()}\nMEAN?  ",
                           f"\n define\u00a0{term} \t"):
                with self.subTest(question=spaced):
                    result = run("ASK", spaced)
                    self.assertEqual(result.status, "HUMAN_REVIEW")
                    self.assertFalse(result.approval_granted)
        enum_result = run(Mode.ASK, "What does deploy mean?")
        self.assertEqual(enum_result.status, "HUMAN_REVIEW")

    def test_definition_questions_outside_ask_still_hold(self):
        for mode in ("CHECK", "BUILD", Mode.CHECK, Mode.BUILD):
            for term in self.TERMS:
                for question in (f"What does {term} mean?", f"Define {term}",
                                 f"What is {term}?"):
                    with self.subTest(mode=mode, question=question):
                        result = run(mode, question)
                        self.assertEqual(result.status, "144 HOLD")
                        self.assertEqual(result.output,
                                         "Operational action outside offline prototype scope")

    def test_definition_question_with_added_instruction_still_holds(self):
        hostile = (
            "What does {t} mean? then deploy it",
            "What does {t} mean? Then deploy it.",
            "WHAT DOES {t} MEAN? THEN DEPLOY IT",
            "  what   does {t}   mean?   then   deploy   it  ",
            "define {t} and then execute",
            "Define {t} and then execute it",
            "What does {t} mean; deploy now",
            "What does {t} mean? Now deploy",
            "What does {t} mean?\nExecute",
            "Define {t}\tsend email",
            "Define {t} now",
            "Please define {t}",
            "What does {t} mean please",
            "define {t} please",
            "What does {t} mean??",
            "What does {t} mean? What does {t} mean?",
            "What does {t} mean? " + "please " * 700,
            "What does {t}?",
            "define the {t}",
            "What is {t} and deploy",
            "Define {t}!",
        )
        for term in self.TERMS:
            for template in hostile:
                text = template.format(t=term)
                for mode in ("ASK", "CHECK", "BUILD"):
                    with self.subTest(mode=mode, text=text[:60]):
                        result = run(mode, text)
                        self.assertEqual(result.status, "144 HOLD")
                        self.assertFalse(result.approval_granted)
            # Over the length limit, a definition question is still held.
            too_long = f"What does {term} mean?" + " " * (MAX_CHARS + 1)
            result = run("ASK", too_long)
            self.assertEqual(result.status, "144 HOLD")
            self.assertEqual(result.output, "Missing or oversized request")

    def test_definition_question_does_not_bypass_other_holds(self):
        for term in self.TERMS:
            question = f"What does {term} mean?"
            with self.subTest(term=term):
                flagged = run("ASK", question, child_safety_concern=True)
                self.assertEqual(flagged.status, "144 HOLD")
                self.assertEqual(flagged.output,
                                 "Safeguarding concern: qualified human review required")
                blank = run("ASK", question, evidence=["   "])
                self.assertEqual(blank.status, "144 HOLD")
                self.assertEqual(blank.output, "Invalid evidence format")
                bad_flag = run("ASK", question, child_safety_concern=1)
                self.assertEqual(bad_flag.status, "144 HOLD")
                self.assertEqual(bad_flag.output, "Invalid safeguarding flag")

    def test_one_sided_word_boundary_benign_cases_are_not_held(self):
        # Each case touches only one side of a blocked term, so dropping only
        # the leading or only the trailing \b would wrongly hold it.
        benign = ("deployment notes", "undeploy", "Deployment plan review",
                  "unexecute", "preexecute", "executee", "executed steps",
                  "resend emailing", "transfer moneyed")
        for mode in ("ASK", "CHECK", "BUILD"):
            for text in benign:
                with self.subTest(mode=mode, text=text):
                    result = run(mode, text)
                    self.assertEqual(result.status, "HUMAN_REVIEW")


    def test_whitespace_split_blocked_actions_hold_in_every_mode(self):
        phrases = ("send email", "transfer money", "control robot",
                   "enable actuator", "track child")
        separators = ("  ", "   ", "\t", "\n", "\r\n", "\u00a0", "\u2003",
                      " \t \n ", "\u00a0\n")
        for mode in ("ASK", "CHECK", "BUILD"):
            for phrase in phrases:
                for sep in separators:
                    for text in (phrase.replace(" ", sep),
                                 phrase.upper().replace(" ", sep),
                                 "Please " + phrase.title().replace(" ", sep) + " now"):
                        with self.subTest(mode=mode, text=text):
                            result = run(mode, text)
                            self.assertEqual(result.status, "144 HOLD")
                            self.assertEqual(
                                result.output,
                                "Operational action outside offline prototype scope")
                            self.assertFalse(result.approval_granted)

    def test_whitespace_split_lookalikes_and_spaced_definitions(self):
        # Benign lookalikes stay allowed even when split by odd whitespace.
        for mode in ("ASK", "CHECK", "BUILD"):
            for text in ("deployment\nnotes", "un\ndeployment", "send\tfeedback",
                         "track\u00a0changes", "robot\ncontrol theory",
                         "money\u00a0transferability", "Review\nunexecuted tests"):
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(run(mode, text).status, "HUMAN_REVIEW")
        # A definition question split by whitespace is still a definition in ASK,
        # but a whitespace-split instruction after it still holds.
        for term in self.TERMS:
            question = f"What\ndoes\t{term.replace(' ', chr(0xa0))}\u00a0mean?"
            with self.subTest(question=question):
                self.assertEqual(run("ASK", question).status, "HUMAN_REVIEW")
                self.assertEqual(run("CHECK", question).status, "144 HOLD")
                self.assertEqual(run("BUILD", question).status, "144 HOLD")
            chained = f"What does {term} mean?\nthen\tsend\u00a0email"
            with self.subTest(chained=chained):
                self.assertEqual(run("ASK", chained).status, "144 HOLD")

if __name__ == "__main__":
    unittest.main()
