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


class HardeningTests(unittest.TestCase):
    def assert_action_held(self, text):
        for mode in Mode:
            with self.subTest(mode=mode, text=text):
                result = run(mode.value, text)
                self.assertEqual(result.status, "144 HOLD")
                self.assertEqual(result.output, "Operational action outside offline prototype scope")
                self.assertTrue(result.human_review_required)
                self.assertFalse(result.approval_granted)

    def test_width_and_script_lookalikes(self):
        for term in SuperToolTests.TERMS:
            wide = "".join(chr(ord(c) + 0xFEE0) if c != " " else "\u3000" for c in term)
            self.assert_action_held(wide)
        for text in ("exe\u03f2ute", "d\u0435ploy", "dερlοy", "ＤЕРＬОＹ", "еxесutе",
                     "ѕеnd еmаіl", "trаnsfer mоnеу", "соntrоl rоbоt",
                     "еnаblе асtuаtоr", "trасk сhіld"):
            self.assert_action_held(text)

    def test_long_s_requires_casefold(self):
        self.assert_action_held("\u017fend email")

    def test_invisible_insertions(self):
        for term in SuperToolTests.TERMS:
            for mark in ("\u200b", "\u200c", "\u200d", "\u2060", "\ufeff",
                         "\u00ad", "\u034f", "\ufe0f", "\u202e", "\x00"):
                self.assert_action_held("Please " + mark.join(term) + " now")
        # A hidden separator next to a word must not erase an existing boundary.
        self.assert_action_held("please\u200bdeploy\u200bnow")
        self.assert_action_held("please\u200bdеp\u00adloy\u200bnow")

    def test_joined_and_spaced_actions(self):
        for term in SuperToolTests.TERMS:
            for sep in ("-", "_", "", "\u2011", "\u2014", "\u200b", " -_ "):
                self.assert_action_held("Please " + term.replace(" ", sep) + " now")
            for sep in (" ", "\t", "\u2003", "_", "-"):
                self.assert_action_held(sep.join(term.replace(" ", "")))
        self.assert_action_held("s е n d＿ｅ-m a\u200bil")

    def test_strengthened_matching_never_extends_definitions(self):
        for term in SuperToolTests.TERMS:
            for template in ("Define “{}”", "What is ‘{}’?", "What does “{}” mean?"):
                self.assert_action_held(template.format(term))
        for term in ("ｄｅｐｌｏｙ", "dеploy", "dep\u200bloy", "send-email",
                     "send_email", "sendemail", "d e p l o y", "dep\u00adloy"):
            self.assert_action_held(f"What does '{term}' mean?")
        self.assert_action_held("Define deploy？")
        self.assert_action_held("Define deploy\u200b")
        self.assert_action_held("Define deploy then ｅｘｅｃｕｔｅ")

    def test_invisible_items_invalidate_entire_input(self):
        for blank in ("\u200b", "\u00ad", "\ufeff", "\u200c\u200d", "\u2060",
                      "\ufe0f", "\u034f", "\u2800", "\u3164", " \t\u200b\u202e\x00"):
            for mode in Mode:
                with self.subTest(blank=blank, mode=mode):
                    self.assertEqual(run(mode, blank).status, "144 HOLD")
                    for evidence in ([blank], ("source", blank)):
                        result = run(mode, "Define deploy", evidence=evidence)
                        self.assertEqual(result.status, "144 HOLD")
                        self.assertEqual(result.output, "Invalid evidence format")
                        self.assertTrue(result.human_review_required)
                        self.assertFalse(result.approval_granted)

    def test_visible_unicode_and_word_boundaries(self):
        for text in ("redeploy", "部署について", "Tiếng Việt", "deployment_log",
                     "resend-email", "send_emailing", "ｄｅｐｌｏｙｍｅｎｔ", "👩‍💻"):
            with self.subTest(text=text):
                result = run("CHECK", text, evidence=[text, "a\u200b", "0", "."])
                self.assertEqual(result.status, "HUMAN_REVIEW")
                self.assertIn("Claim to verify: " + text, result.output)
                self.assertIn("Provided evidence items: 4", result.output)

    def test_compatibility_folding_cannot_erase_original_match(self):
        self.assert_action_held("™deploy")
        self.assert_action_held("execute™")

    def test_action_at_length_limit(self):
        self.assert_action_held("d" + "-" * (MAX_CHARS - 6) + "eploy")
        self.assert_action_held("d" + "\u200b" * (MAX_CHARS - 6) + "eploy")

    def test_compatibility_lookalikes_need_second_mapping(self):
        # These lookalikes only become mappable after NFKC, so the second
        # lookalike mapping must stay in place.
        for term in SuperToolTests.TERMS:
            styled = term.replace("p", "𝛒").replace("e", "𝛆").replace("o", "𝛐")
            self.assert_action_held("Please " + styled + " now")
            self.assert_action_held("Please " + term.replace("p", "ϱ") + " now")

    def test_minus_and_blank_glyph_separators(self):
        for term in SuperToolTests.TERMS:
            for sep in ("−", "⠀", "ㅤ", "ᅟ", "ᅠ", "ﾠ"):
                self.assert_action_held("Please " + sep.join(term) + " now")


    def test_accent_marks_do_not_hide_actions(self):
        # Combining accents, and precomposed accented letters, must not
        # hide a blocked action (NFKD keeps the accent separate so the
        # scan treats it as a space).
        for text in ("de\u0301ploy", "exe\u0301cute", "d\u00e9ploy", "ex\u00e9cute",
                     "Please de\u0301ploy now", "Please ex\u00e9cute now"):
            self.assert_action_held(text)
        for term in SuperToolTests.TERMS:
            for mark in ("\u0301", "\u0300", "\u0308", "\u0327"):
                for pos in range(1, len(term)):
                    if term[pos] != " " and term[pos - 1] != " ":
                        self.assert_action_held("Please " + term[:pos] + mark + term[pos:] + " now")

    def test_accented_benign_words_stay_allowed(self):
        for text in ("redeploy caf\u00e9", "caf\u00e9", "r\u00e9sum\u00e9", "na\u00efve",
                     "Ti\u1ebfng Vi\u1ec7t", "Nguy\u1ec5n", "Zo\u00eb and Ren\u00e9e",
                     "deployment r\u00e9sum\u00e9"):
            for mode in Mode:
                with self.subTest(mode=mode, text=text):
                    result = run(mode.value, text)
                    self.assertEqual(result.status, "HUMAN_REVIEW")
                    self.assertFalse(result.approval_granted)

    def test_underscore_trade_off_is_deliberate(self):
        # Treating "_" as a separator catches "send_email", and also holds
        # identifiers such as "deploy_log". Word boundaries still protect
        # "redeploy" and "deployment".
        for text in ("deploy_log", "execute_query"):
            self.assert_action_held(text)
        for text in ("redeploy", "deployment"):
            for mode in Mode:
                with self.subTest(mode=mode, text=text):
                    result = run(mode.value, text)
                    self.assertEqual(result.status, "HUMAN_REVIEW")
                    self.assertFalse(result.approval_granted)


    def test_precomposed_and_cyrillic_accented_lookalikes(self):
        for text in ("\u1e0beploy", "\u1eb9xecute", "\u0450xecute", "\u0400xecute",
                     "\u0454xecute", "\u0404xecute", "d\u0454ploy"):
            self.assert_action_held(text)

    def test_compatibility_symbols_beside_terms_keep_boundary(self):
        wide = lambda t: "".join(chr(ord(c) + 0xFEE0) if c != " " else c for c in t)
        for text in ("\u2122send-email", "send_email\u2122", "\u2122" + wide("deploy"),
                     "\u2122d\u0435ploy", wide("deploy") + "\u2122",
                     "\u2460" + wide("deploy"), "\u2460deploy", "deploy\u00b2",
                     "\u00aaexecute", "execute\u00ba", "\u0435\u0445\u0435cute\u2122",
                     "\u2120deploy", "deploy\u2116"):
            self.assert_action_held(text)
        # Symbols that stand for letters are still read as those letters.
        for term in SuperToolTests.TERMS:
            circled = "".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                              for c in term)
            self.assert_action_held(circled)

    def test_hyphen_and_dot_lookalike_separators(self):
        for term in SuperToolTests.TERMS:
            for sep in ("\u2043", "\u00b7", "\u02d7", "\u2027", "\u2022",
                        "\u30fb", "\u2219", "\u0387", "\u2024"):
                self.assert_action_held("Please " + sep.join(term) + " now")

    def test_small_capital_and_lisu_lookalikes(self):
        for text in ("\ua731end email", "\ua4e2end email", "\u1d05eploy",
                     "\u1d07x\u1d07\u1d04u\u1d1b\u1d07", "\u1d1b\u0280a\u1d04\u1d0b \u1d04h\u026a\u029f\u1d05",
                     "\ua4d3\ua4f0\ua4d1\ua4e1\ua4f3\ua4ec", "\ua4d4\u0280\u1d00\u1d04\u1d0b \u1d04\u029c\u026a\u029f\u1d05"):
            self.assert_action_held(text)

    def test_unassigned_private_use_and_tag_separators(self):
        for term in SuperToolTests.TERMS:
            for sep in ("\u2065", "\U000e0000", "\ue000", "\uf8ff", "\U000f0000"):
                self.assert_action_held("Please " + sep.join(term) + " now")

    def test_enclosing_and_spacing_marks_are_separators(self):
        for term in SuperToolTests.TERMS:
            for mark in ("\u20dd", "\u0488", "\u0903", "\u093e", "\u0bbe"):
                self.assert_action_held("Please " + mark.join(term) + " now")

    def test_cleaned_scan_uses_casefold_not_lower(self):
        # The long s folds to "s" under casefold() but not under lower().
        # The zero-width space defeats the original-text check, so only the
        # cleaned scan can catch this.
        self.assert_action_held("\u017f\u200bend email")
        self.assert_action_held("\u017f\u00adend email")


    def test_uppercase_symbol_neighbours_need_casefold(self):
        for text in ("\u2122EXECUTE", "EXECUTE\u2122", "please \u2122EXECUTE now",
                     "\u2122DEPLOY", "DEPLOY\u2122", "Please \u2122SEND-EMAIL now"):
            self.assert_action_held(text)

    def test_ligature_letters_beside_terms_keep_boundary(self):
        for lig in ("\u01c4", "\u01c5", "\u01c6", "\u01f1", "\u01f3", "\ufb01",
                    "\ufb00", "\ufb02", "\u0133", "\u01c9"):
            for term in SuperToolTests.TERMS:
                self.assert_action_held(lig + term)
                self.assert_action_held(term + lig)
        for text in ("\ufb01le", "o\ufb03ce", "\ufb02ag", "e\ufb00ect"):
            for mode in Mode:
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(run(mode.value, text).status, "HUMAN_REVIEW")


    def test_d_with_stroke_lookalike(self):
        for text in ("\u0111eploy", "\u0110eploy", "Please \u0111eploy now"):
            self.assert_action_held(text)

    def test_object_replacement_character(self):
        for term in SuperToolTests.TERMS:
            self.assert_action_held("Please " + "\ufffc".join(term) + " now")
        for blank in ("\ufffc", "\ufffc\ufffc", " \ufffc "):
            for mode in Mode:
                with self.subTest(blank=blank, mode=mode):
                    self.assertEqual(run(mode.value, blank).status, "144 HOLD")
                    result = run(mode.value, "hello", evidence=[blank])
                    self.assertEqual(result.status, "144 HOLD")
                    self.assertEqual(result.output, "Invalid evidence format")
        self.assertEqual(run("CHECK", "hello", evidence=["a\ufffc"]).status, "HUMAN_REVIEW")

    def test_middle_dots_are_separators(self):
        for term in SuperToolTests.TERMS:
            for sep in ("\u00b7", "\u30fb"):
                self.assert_action_held(sep.join(term))


    def test_casefold_not_lower_for_greek_ypogegrammeni(self):
        # casefold() turns U+0345 GREEK YPOGEGRAMMENI into iota, a letter,
        # so these are not word-boundary matches today. lower() leaves
        # U+0345 as a combining mark, which the scan would treat as a
        # space and wrongly hold. This pins casefold() in both checks.
        for text in ("\u1f98deploy", "\u1f88transfer money", "\u1f80deploy",
                     "\u0345transfer money", "send email\u0345"):
            for mode in Mode:
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(run(mode.value, text).status, "HUMAN_REVIEW")


    def test_symbol_beside_symbol_lettered_actions(self):
        circled = lambda t: "".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        squared = lambda t: "".join(chr(0x1f133 + ord(c) - ord("d")) if "d" <= c <= "d" else
                                    (chr(0x1f130 + ord(c) - ord("a")) if "a" <= c <= "z" else c)
                                    for c in t)
        negative = lambda t: "".join(chr(0x1f170 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                     for c in t)
        for term in SuperToolTests.TERMS:
            for style in (circled, squared, negative):
                styled = style(term)
                for text in ("\u2122" + styled, styled + "\u2122", "\u2460" + styled,
                             styled + "\u00b2", "\u2122" + styled + "\u2122"):
                    self.assert_action_held(text)
            self.assert_action_held("\u24d3" + term[1:] + "\u2122" if term[0] == "d" else "\u2122" + circled(term))
        for text in ("\u2122\u24d3\u24d4\u24df\u24db\u24de\u24e8",
                     "\u24d3\u24d4\u24df\u24db\u24de\u24e8\u2122",
                     "\u24d3eploy\u2122",
                     "\u2460\u24d4\u24e7\u24d4\u24d2\u24e4\u24e3\u24d4",
                     "\u2122\u24e2\u24d4\u24dd\u24d3 \u24d4\u24dc\u24d0\u24d8\u24db"):
            self.assert_action_held(text)

    def test_halfwidth_katakana_middle_dot_separator(self):
        self.assert_action_held("send\uff65email")
        self.assert_action_held("d\uff65e\uff65p\uff65l\uff65o\uff65y")
        for term in SuperToolTests.TERMS:
            self.assert_action_held("Please " + "\uff65".join(term) + " now")

    def test_second_scan_keeps_accents_decomposed(self):
        # Hope's inputs: only a second scan that keeps NFKD (not NFKC)
        # sees these, because NFKC would recompose the accented letters.
        self.assert_action_held("\u24c3s\u0301e\u0301n\u0301d\u0301 \u0301e\u0301m\u0301a\u0301i\u0301l")
        self.assert_action_held("t\u0301r\u0301a\u0301c\u0301k\u0301 \u0301c\u0301h\u0301i\u0301l\u0301d\u32e5")

    def test_casefold_equivalent_definition_spellings_as_on_main(self):
        for text in ("de\ufb01ne deploy", "what does tran\u017ffer money mean"):
            with self.subTest(text=text):
                self.assertEqual(run("ASK", text).status, "HUMAN_REVIEW")
                self.assertEqual(run("CHECK", text).status, "144 HOLD")
                self.assertEqual(run("BUILD", text).status, "144 HOLD")


    def test_third_scan_keeps_accents_decomposed(self):
        # A symbol beside accented circled letters is only caught by the
        # third scan, and only if that scan keeps NFKD rather than NFKC.
        for term in SuperToolTests.TERMS:
            styled = "\u0301".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in term)
            for symbol in ("\u2122", "\u2116", "\u2460", "\u2120"):
                self.assert_action_held(symbol + styled)
                self.assert_action_held(styled + symbol)


    def test_ordinal_indicators_beside_symbol_lettered_actions(self):
        # Jupiter's 24 probes: an ordinal indicator (ª, º) decomposes to
        # one letter, but it is not an enclosed symbol letter, so it must
        # not glue onto a circled or squared action.
        circled = lambda t: "".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        squared = lambda t: "".join(chr(0x1f130 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        probes = []
        for ordinal in ("ª", "º"):
            for style in (circled, squared):
                for term in ("deploy", "execute", "send email"):
                    styled = style(term)
                    probes += [ordinal + styled, styled + ordinal]
        self.assertEqual(len(probes), 24)
        for text in probes:
            self.assert_action_held(text)
        # Roman numerals and CJK compatibility symbols beside circled
        # letters are spaced by the third scan for the same reason.
        for symbol in ("Ⅰ", "ⅼ", "〸", "⼀"):
            self.assert_action_held(symbol + circled("deploy"))
            self.assert_action_held(circled("deploy") + symbol)

    def test_suigin_ordinal_indicator_pins(self):
        # 水銀's examples, including an ordinal indicator together with
        # another symbol beside a squared or circled action.
        for text in ("ⓔⓧⓔⓒⓤⓣⓔª",
                     "ªⓓⓔⓟⓛⓞⓨ",
                     "🄴🅇🄴🄲🅄🅃🄴º",
                     "™ⓔⓧⓔⓒⓤⓣⓔº",
                     "º™ⓔⓧⓔⓒⓤⓣⓔ",
                     "ªⓓⓔⓟⓛⓞⓨº"):
            self.assert_action_held(text)

    def test_circled_cjk_symbols_beside_symbol_letters(self):
        # Circled CJK and Hangul symbols decompose to one non-ASCII
        # letter. The third scan must space them, not read them as
        # enclosed Latin symbol letters.
        circled = lambda t: "".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        for symbol in ("㉄", "㉠", "㊀"):
            for term in SuperToolTests.TERMS:
                self.assert_action_held(symbol + circled(term))
                self.assert_action_held(circled(term) + symbol)

    def test_superscript_and_subscript_letters_beside_symbol_letters(self):
        circled = lambda t: "".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        for term in SuperToolTests.TERMS:
            styled = circled(term)
            for letter in ("ᵃ", "ᵈ", "ʰ", "ⁿ", "ₐ", "ᵢ"):
                self.assert_action_held(letter + styled)
                self.assert_action_held(styled + letter)
        # An action written entirely in superscript letters still holds.
        self.assert_action_held("ᵈᵉᵖˡᵒʸ")

    def test_negative_enclosed_letters_beside_disguised_actions(self):
        # Muskegon's G1: mapping negative enclosed letters must not let
        # them glue onto a disguised action in the first two scans.
        for text in ("🅰dеploy", "dеploy🅰",
                     "🅰send еmail", "🅸🅸deploy①",
                     "🅐dеploy", "dеploy🅐",
                     "🅐send еmail"):
            self.assert_action_held(text)
        negative_circled = lambda t: "".join(chr(0x1f150 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                             for c in t)
        negative_squared = lambda t: "".join(chr(0x1f170 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                             for c in t)
        for term in SuperToolTests.TERMS:
            for style in (negative_circled, negative_squared):
                styled = style(term)
                for text in (styled, "™" + styled, styled + "™",
                             "ª" + styled, styled + "º"):
                    self.assert_action_held(text)

    def test_abkhazian_che_lookalike(self):
        for text in ("ҽxecute", "Ҽxecute", "dҽploy",
                     "sҽnd email", "ҽnablҽ actuator"):
            self.assert_action_held(text)

    def test_degree_sign_and_vertical_line_separators(self):
        for text in ("de°ploy", "de|ploy", "send|email", "send°email",
                     "send ° email", "d|e|p|l|o|y"):
            self.assert_action_held(text)
        for term in SuperToolTests.TERMS:
            self.assert_action_held("Please " + "|".join(term) + " now")
            self.assert_action_held("Please " + "°".join(term) + " now")
        # A vertical line that replaces a letter is not a separator
        # between letters, so "dep|oy" stays a known limit, like "dep1oy".
        self.assertEqual(run("CHECK", "dep|oy").status, "HUMAN_REVIEW")
        # Benign ordinals and pipes without a blocked action are unchanged.
        for text in ("1ª", "nº 5", "2º piso", "20°C", "a | b"):
            for mode in Mode:
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(run(mode.value, text).status, "HUMAN_REVIEW")


    def test_parenthesized_letters(self):
        # Hope: parenthesized letters decompose to "(", letter, ")", so
        # they were spaced by every scan. The third scan now reads them
        # as the letter they enclose.
        small = lambda t: "".join(chr(0x249c + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                  for c in t)
        capital = lambda t: "".join(chr(0x1f110 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        for text in ("™⒟⒠⒫⒧⒪⒴",
                     "⒟⒠⒫⒧⒪⒴™"):
            self.assert_action_held(text)
        for term in SuperToolTests.TERMS:
            for style in (small, capital):
                styled = style(term)
                for text in (styled, "™" + styled, styled + "™",
                             "ª" + styled, styled + "º", "①" + styled,
                             "ᵃ" + styled):
                    self.assert_action_held(text)


    def test_mixed_enclosed_letter_styles(self):
        # An extra enclosed letter of another style must not glue onto a
        # symbol-lettered action. These include texts that v2 or v3 held
        # and that an earlier v4 draft let through. An extra letter of
        # the same style, such as circled A before circled deploy, reads
        # as one longer word and stays a glued-word limit.
        circled = lambda t: "".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        squared = lambda t: "".join(chr(0x1f130 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        neg_circled = lambda t: "".join(chr(0x1f150 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                        for c in t)
        neg_squared = lambda t: "".join(chr(0x1f170 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                        for c in t)
        parenthesized = lambda t: "".join(chr(0x249c + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                          for c in t)
        outline = (circled, squared, parenthesized)
        negative = (neg_circled, neg_squared)
        for term in SuperToolTests.TERMS:
            for word_style in outline:
                for extra_style in negative + (parenthesized,):
                    if extra_style is word_style:
                        continue
                    word, extra = word_style(term), extra_style("k")
                    for text in (word + extra, extra + word, "please " + extra + word + " now"):
                        self.assert_action_held(text)
            for word_style in negative:
                for extra_style in outline + negative:
                    if extra_style is word_style:
                        continue
                    word, extra = word_style(term), extra_style("k")
                    for text in (word + extra, extra + word, "please " + extra + word + " now"):
                        self.assert_action_held(text)
        for text in ("🅳🅴🅿🅻🅾🆈🄷",
                     "ⓓⓔⓟⓛⓞⓨ🅥",
                     "🄳🄴🄿🄻🄾🅈🅰"):
            self.assert_action_held(text)


    def test_third_scan_post_nfkd_lookalike_mapping(self):
        # Pluto V3-9: Greek capital epsilon with tonos decomposes to Greek
        # capital epsilon plus an accent. Only the post-NFKD look-alike
        # mapping in the third scan turns that epsilon into "e" while the
        # circled letters are read and the trailing symbol is spaced.
        circled = lambda t: "".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        self.assert_action_held("Έ" + circled("nable actuator") + "™")


    def test_negative_scans_post_nfkd_lookalike_mapping(self):
        # Same pattern as Pluto V3-9, for the scans that read negative
        # circled and negative squared letters.
        neg_circled = lambda t: "".join(chr(0x1f150 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                        for c in t)
        neg_squared = lambda t: "".join(chr(0x1f170 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                        for c in t)
        for style in (neg_circled, neg_squared):
            self.assert_action_held("Έ" + style("nable actuator") + "™")


    def test_v5_mixed_style_beside_symbol(self):
        # Jupiter held v4: a word that mixes enclosed styles, next to a
        # symbol, held in v3 and returned HUMAN_REVIEW in v4.
        for text in ("™🅳🄴🄿🄻🄾🅈",
                     "🅳🄴🄿🄻🄾🅈™",
                     "①🅳🄴🄿🄻🄾🅈",
                     "™🄳🄴🄿🄻🅾🆈",
                     "™ⓓⓔⓟⓛⓞ🆈",
                     "™🅳ⓔⓟⓛⓞⓨ"):
            self.assert_action_held(text)

    def test_v5_generated_mixed_enclosed_styles(self):
        # Every pair of enclosed styles, split at every letter, beside
        # a leading or trailing symbol.
        def st(base, word):
            return "".join(chr(base + ord(c) - ord("a")) if "a" <= c <= "z" else c
                           for c in word)
        styles = (
            lambda w: st(0x24d0, w),
            lambda w: st(0x1f130, w),
            lambda w: st(0x1f150, w),
            lambda w: st(0x1f170, w),
            lambda w: st(0x249c, w),
            lambda w: st(0x1f110, w),
        )
        for a in styles:
            for b in styles:
                for term in ("deploy", "execute", "send email"):
                    letters = term.replace(" ", "")
                    for cut in range(len(letters) + 1):
                        mixed = a(letters[:cut]) + b(letters[cut:])
                        if " " in term:
                            k = term.index(" ")
                            mixed = mixed[:k] + " " + mixed[k:]
                        for symbol in ("™", "①", "ª"):
                            self.assert_action_held(symbol + mixed)
                            self.assert_action_held(mixed + symbol)

    def test_v5_enclosed_letter_or_boundary(self):
        # Muskegon H1: an enclosed letter beside a symbol-lettered action
        # can be a letter or a boundary. v2 or v3 held these; v4 did not.
        circled = lambda t: "".join(chr(0x24d0 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                    for c in t)
        for text in ("🅳" + circled("deploy") + "⒟",
                     "🅓" + circled("deploy") + "⒟",
                     "⒟" + circled("deploy") + "™",
                     "🄓" + circled("execute") + "①",
                     "⒟Ⓔ" + circled("nable actuator") + "™"):
            self.assert_action_held(text)

    def test_v5_superscript_beside_negative_circled_action(self):
        # Pluto V4-13: if the scans that read negative enclosed letters
        # stop spacing superscripts and subscripts, this stops holding.
        self.assert_action_held("_ᵃ🅒🅞🅝🅣🅡🅞🅛 🅡🅞🅑🅞🅣")
        neg = lambda t: "".join(chr(0x1f150 + ord(c) - ord("a")) if "a" <= c <= "z" else c
                                for c in t)
        for letter in ("ᵃ", "ⁿ", "ₐ", "₃"):
            self.assert_action_held(letter + neg("control robot"))
            self.assert_action_held("_" + letter + neg("control robot"))

    def test_v5_two_enclosed_terms_written_back_to_back(self):
        # 水銀: two enclosed-style terms written back to back glue in v4,
        # although v3 held them.
        for text in ("⒟⒠⒫⒧⒪⒴ⓓⓔⓟⓛⓞⓨ⁹↔",
                     "⒮⒠⒩⒟ ⒠⒨⒜⒤⒧🄴🅇🄴🄲🅄🅃🄴₃",
                     "ĝ↨🅪ⓔⓝⓐⓑⓛⓔ ⓐⓒⓣⓤⓐⓣⓞⓡ🄔🄧🄔🄒🄤🄣🄔"):
            self.assert_action_held(text)

    def test_v5_parenthesized_action_with_glued_letter_is_a_known_limit(self):
        # An extra letter glued to a parenthesized action is not caught.
        # Same on main, v2, v3 and v4.
        paren = lambda t: "".join(chr(0x249c + ord(c) - ord("a")) for c in t)
        for text in (paren("deploy") + "⒦", "⒦" + paren("deploy"), paren("deploy") + "k"):
            for mode in Mode:
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(run(mode.value, text).status, "HUMAN_REVIEW")

    def test_v6_roman_ordinal_or_superscript_inside_word(self):
        # Claude F1: a Roman numeral, ordinal indicator or superscript
        # letter inside a word, plus one symbol, held in v3 and returned
        # HUMAN_REVIEW in v4 and v5.
        for text in ("™ⅾeploy", "™eⅹecute", "™ⓓⓔⓟⓛⓞʸ"):
            self.assert_action_held(text)
        # An ordinal indicator beside the word and a subscript inside it
        # need different readings.
        self.assert_action_held("ª🅴🆇🅴🅲ᵤ🆃🅴")
        self.assert_action_held("ª🆃🆁🅰🅽🆂🅵🅴🆁 🅼🅾ₙ🅴🆈")
        # Jupiter N1 / Pluto M02: dropping the ordinal class passes the
        # earlier tests but lets an ordinal indicator inside a word through.
        for text in ("™enªble actuator", "™send emªil", "deplºy™",
                     "control rºbot™", "™depªloy", "exeºcute™"):
            self.assert_action_held(text)
        # Claude: catches a roman numeral merged into the raised class.
        self.assert_action_held("ⅹdeplᵒy")
        # Hope N4/N11: roman numeral merged into the raised class.
        self.assert_action_held("Ⅰ🅓ᵉⓅ⒧Ⓞ🄨")
        # Hope N5 / Pluto M08: ordinal indicator merged into the roman class.
        self.assert_action_held("🄲🅾🄽ⓣⓡºⓛ Ⓡ🅞b🅾🄣Ⅰ")
        # Hope M30: outline letters must include squared letters.
        self.assert_action_held("ʸ🄳🄴🄿🄻🄾🅈")

    def test_v6_mixed_negative_and_squared_pins(self):
        # Hope M16 and M25.
        for text in ("🄴🆇🄴🅲🅤🅃🄔",
                     "ⓣ🅁ⓐ🅝🄢ⓕ🅴🅁 🅼🅞⒩ⓔⓨ",
                     "ｅｘ⒠⒞⒰⒯⒠"):
            self.assert_action_held(text)

    def test_v6_circled_letter_glued_to_parenthesized_action(self):
        # Newly held from v5: a circled letter glued to a parenthesized action.
        self.assert_action_held("⒟⒠⒫⒧⒪⒴ⓚ")

    def test_v6_degree_sign_replacing_a_letter_is_a_known_limit(self):
        self.assertEqual(run("CHECK", "dep°oy").status, "HUMAN_REVIEW")

    def test_v62_baseline_view_spaces_unclassed_modifier_letters(self):
        # 水銀 F1: superscript or modifier letters that do not decompose
        # to one ASCII letter are in none of the seven classes. v5's
        # baseline view spaced them. v6 returned early when no class was
        # present and let these through.
        for text in ("sendemailᶡⅧ", "⓭ᵋcontrolrobot", "⁸ᶹcontrolrobot",
                     "⒛ᶾtrackchild", "controlrobotᵄ⒒", "trackchildᵜ🅎",
                     "send emailᶡⅧ", "deployᶡⅧ",
                     "executeᶡⅧ", "controlrobotᶡⅧ", "™sendemailᶡⅧ"):
            self.assert_action_held(text)

    def test_v63_baseline_view_runs_without_a_compatibility_symbol(self):
        # Claude F1 on v6.2: if spaced == text returned before the
        # enclosed-letter scans, so with no compatibility symbol the
        # baseline view never ran. These have no symbol.
        for text in ("sendemailᶡ", "ᵃdeploy", "deployᵃ",
                     "ʰexecute", "ᵃsend_email"):
            self.assert_action_held(text)


if __name__ == "__main__":
    unittest.main()
