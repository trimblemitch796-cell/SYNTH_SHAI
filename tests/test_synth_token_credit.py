"""Tests for synth_token_credit.py: Step 1 (DEFINE) and Step 2 (GENERATE). Offline, unittest."""
import contextlib
import tempfile
import os
import json
import dataclasses
import io
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import synth_token_credit as stc  # noqa: E402


def run_status():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        stc.status()
    return buf.getvalue()


class Step1DefineTests(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(stc.PROJECT_NAME, "SYNTH_SHAI")
        self.assertEqual(stc.TOKEN_NAME, "Synth Token Credit")
        self.assertEqual(stc.TOKEN_SYMBOL, "STC")
        self.assertEqual(stc.UNITS_PER_CREDIT, 1000)
        self.assertIs(stc.REAL_MONEY_ENABLED, False)
        self.assertIs(stc.EXTERNAL_TRANSFERS_ENABLED, False)
        self.assertIs(stc.HOLD_144, True)

    def test_status_output(self):
        expected = (
            "SYNTH_SHAI TOKEN ECONOMY\n"
            "Project: SYNTH_SHAI\n"
            "Token: Synth Token Credit\n"
            "Symbol: STC\n"
            "Units per credit: 1000\n"
            "Real money: False\n"
            "External transfers: False\n"
            "144 HOLD: True\n"
        )
        self.assertEqual(run_status(), expected)

    def test_script_runs_status_then_step2_demo(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "synth_token_credit.py")],
            capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertTrue(proc.stdout.startswith(run_status()))
        self.assertIn("Milestone balance == 100,000 NU: True", proc.stdout)


class ConversionTests(unittest.TestCase):
    def test_stc_to_nu(self):
        self.assertEqual(stc.stc_to_nu(1), 1000)
        self.assertEqual(stc.stc_to_nu(100), 100_000)

    def test_stc_to_nu_rejects_bad_amounts(self):
        for bad in (0, -1, -100, 1.0, 0.5, True, False, "100", None, float("nan")):
            with self.subTest(bad=bad):
                with self.assertRaises(stc.InvalidAmountError):
                    stc.stc_to_nu(bad)

    def test_format_nu_as_stc(self):
        self.assertEqual(stc.format_nu_as_stc(0), "0.000 STC")
        self.assertEqual(stc.format_nu_as_stc(1), "0.001 STC")
        self.assertEqual(stc.format_nu_as_stc(999), "0.999 STC")
        self.assertEqual(stc.format_nu_as_stc(1000), "1.000 STC")
        self.assertEqual(stc.format_nu_as_stc(1500), "1.500 STC")
        self.assertEqual(stc.format_nu_as_stc(100_000), "100.000 STC")

    def test_format_rejects_bad_values(self):
        for bad in (-1, 1.5, True, "5", None):
            with self.subTest(bad=bad):
                with self.assertRaises(stc.InvalidAmountError):
                    stc.format_nu_as_stc(bad)


class GenerateTestBase(unittest.TestCase):
    def setUp(self):
        self.engine = stc.CreditGenerator()

    def gen(self, tx_id="TX-1", recipient="sim_user_1", amount=100, **kw):
        kw.setdefault("human_approved", True)
        kw.setdefault("approved_by", "Mitch")
        return self.engine.generate(recipient, amount, tx_id=tx_id, **kw)

    def snapshot(self):
        return (self.engine.records, dict(self.engine._balances_nu), set(self.engine._tx_ids))


class MilestoneTests(GenerateTestBase):
    def test_generate_100_stc_gives_100000_nu(self):
        rec = self.gen(tx_id="TX-GEN-0001", amount=100)
        self.assertEqual(self.engine.get_balance_nu("sim_user_1"), 100_000)
        self.assertEqual(self.engine.get_balance_stc("sim_user_1"), "100.000 STC")
        self.assertEqual(rec.tx_id, "TX-GEN-0001")
        self.assertEqual(rec.action, "GENERATE")
        self.assertEqual(rec.recipient, "sim_user_1")
        self.assertEqual(rec.amount_stc, 100)
        self.assertEqual(rec.amount_nu, 100_000)
        self.assertEqual(rec.approved_by, "Mitch")
        self.assertTrue(rec.timestamp_utc.endswith("Z"))
        self.assertEqual(rec.prev_hash, "0" * 64)
        self.assertEqual(rec.record_hash, rec.compute_hash())
        self.assertEqual(len(rec.record_hash), 64)
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_record_is_immutable(self):
        rec = self.gen()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            rec.amount_stc = 999

    def test_records_view_is_read_only(self):
        self.gen()
        self.assertIsInstance(self.engine.records, tuple)

    def test_hash_chain_links_records(self):
        first = self.gen(tx_id="TX-1")
        second = self.gen(tx_id="TX-2", recipient="sim_user_2", amount=5)
        self.assertEqual(second.prev_hash, first.record_hash)
        self.assertEqual(self.engine.get_balance_nu("sim_user_1"), 100_000)
        self.assertEqual(self.engine.get_balance_nu("sim_user_2"), 5_000)
        self.assertEqual(self.engine.verify_audit_log()["records_checked"], 2)

    def test_unknown_user_balance_is_zero(self):
        self.assertEqual(self.engine.get_balance_nu("nobody"), 0)

    def test_demo_runs(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            stc.run_step2_demo()
        out = buf.getvalue()
        self.assertIn("Balance (NU): 100000", out)
        self.assertIn("Milestone balance == 100,000 NU: True", out)
        self.assertIn("Audit log verified: True", out)


class AuthorizationTests(GenerateTestBase):
    def test_not_approved_rejected(self):
        for flag in (False, None, 1, "True", "yes"):
            with self.subTest(flag=flag):
                before = self.snapshot()
                with self.assertRaises(stc.UnauthorizedGenerationError):
                    self.gen(human_approved=flag)
                self.assertEqual(self.snapshot(), before)

    def test_blank_approved_by_rejected(self):
        for who in ("", "   ", None, 5):
            with self.subTest(who=who):
                before = self.snapshot()
                with self.assertRaises(stc.UnauthorizedGenerationError):
                    self.gen(approved_by=who)
                self.assertEqual(self.snapshot(), before)

    def test_bad_recipient_or_tx_id_rejected(self):
        for bad in ("", " has space", "../x", None, 7, "a" * 65):
            with self.subTest(bad=bad):
                with self.assertRaises(stc.STCError):
                    self.gen(recipient=bad)
                with self.assertRaises(stc.STCError):
                    self.gen(tx_id=bad)
        self.assertEqual(self.engine.records, ())


class AmountAndCapTests(GenerateTestBase):
    def test_zero_negative_float_bool_rejected(self):
        for bad in (0, -1, -100, 1.5, 100.0, True, False, "100", None):
            with self.subTest(bad=bad):
                before = self.snapshot()
                with self.assertRaises(stc.InvalidAmountError):
                    self.gen(amount=bad)
                self.assertEqual(self.snapshot(), before)

    def test_over_per_generation_cap_rejected(self):
        before = self.snapshot()
        with self.assertRaises(stc.SupplyCapExceededError):
            self.gen(amount=stc.MAX_GENERATION_STC + 1)
        with self.assertRaises(stc.SupplyCapExceededError):
            self.gen(amount=10**18)  # "unlimited" style request
        self.assertEqual(self.snapshot(), before)

    def test_at_per_generation_cap_allowed(self):
        self.gen(amount=stc.MAX_GENERATION_STC)
        self.assertEqual(self.engine.get_balance_nu("sim_user_1"), stc.MAX_GENERATION_STC * 1000)

    def test_total_supply_cap_enforced(self):
        engine = stc.CreditGenerator(max_generation_stc=10, max_total_supply_stc=15)
        engine.generate("a", 10, human_approved=True, approved_by="Mitch", tx_id="T1")
        with self.assertRaises(stc.SupplyCapExceededError):
            engine.generate("b", 6, human_approved=True, approved_by="Mitch", tx_id="T2")
        engine.generate("b", 5, human_approved=True, approved_by="Mitch", tx_id="T3")
        self.assertEqual(engine.total_generated_nu, 15_000)
        self.assertTrue(engine.verify_audit_log()["ok"])

    def test_caps_must_be_positive_ints(self):
        for bad in (0, -5, 1.5, True, None):
            with self.subTest(bad=bad):
                with self.assertRaises(stc.InvalidAmountError):
                    stc.CreditGenerator(max_generation_stc=bad)
                with self.assertRaises(stc.InvalidAmountError):
                    stc.CreditGenerator(max_total_supply_stc=bad)


class DuplicateTests(GenerateTestBase):
    def test_duplicate_tx_id_rejected_without_state_change(self):
        self.gen(tx_id="TX-GEN-0001", amount=100)
        before = self.snapshot()
        with self.assertRaises(stc.DuplicateTransactionError):
            self.gen(tx_id="TX-GEN-0001", amount=50)
        with self.assertRaises(stc.DuplicateTransactionError):
            self.gen(tx_id="TX-GEN-0001", recipient="sim_user_2", amount=7)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.engine.get_balance_nu("sim_user_1"), 100_000)
        self.assertEqual(self.engine.get_balance_nu("sim_user_2"), 0)
        self.assertTrue(self.engine.verify_audit_log()["ok"])


class SafetyFlagTests(GenerateTestBase):
    FLAGS = (("REAL_MONEY_ENABLED", True), ("EXTERNAL_TRANSFERS_ENABLED", True), ("HOLD_144", False))

    def _tamper(self, name, value):
        original = getattr(stc, name)
        setattr(stc, name, value)
        self.addCleanup(setattr, stc, name, original)

    def test_tampered_flags_block_generation_and_verification(self):
        self.gen(tx_id="TX-1")
        for name, value in self.FLAGS:
            with self.subTest(flag=name):
                original = getattr(stc, name)
                setattr(stc, name, value)
                try:
                    before = self.snapshot()
                    with self.assertRaises(stc.SafetyViolationError):
                        stc.assert_safety_invariants()
                    with self.assertRaises(stc.SafetyViolationError):
                        stc.CreditGenerator()
                    with self.assertRaises(stc.SafetyViolationError):
                        self.gen(tx_id="TX-2")
                    with self.assertRaises(stc.SafetyViolationError):
                        self.engine.verify_audit_log()
                    self.assertEqual(self.snapshot(), before)
                finally:
                    setattr(stc, name, original)
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_truthy_or_falsy_lookalikes_rejected(self):
        for name, value in (("REAL_MONEY_ENABLED", 0), ("EXTERNAL_TRANSFERS_ENABLED", None), ("HOLD_144", 1)):
            with self.subTest(flag=name):
                original = getattr(stc, name)
                setattr(stc, name, value)
                try:
                    with self.assertRaises(stc.SafetyViolationError):
                        stc.assert_safety_invariants()
                finally:
                    setattr(stc, name, original)


class AuditVerificationTests(GenerateTestBase):
    def setUp(self):
        super().setUp()
        self.gen(tx_id="TX-1", amount=100)
        self.gen(tx_id="TX-2", recipient="sim_user_2", amount=20)
        self.gen(tx_id="TX-3", amount=3)

    def replace(self, index, **changes):
        rec = self.engine._records[index]
        self.engine._records[index] = dataclasses.replace(rec, **changes)

    def assert_caught(self):
        with self.assertRaises(stc.AuditIntegrityError):
            self.engine.verify_audit_log()

    def test_clean_log_passes(self):
        result = self.engine.verify_audit_log()
        self.assertTrue(result["ok"])
        self.assertEqual(result["records_checked"], 3)

    def test_mutated_amount_caught(self):
        self.replace(1, amount_stc=2000)
        self.assert_caught()

    def test_mutated_amount_nu_caught(self):
        self.replace(0, amount_nu=999_999)
        self.assert_caught()

    def test_mutated_reason_or_approver_caught(self):
        self.replace(2, reason="changed")
        self.assert_caught()

    def test_mutated_recipient_caught(self):
        self.replace(1, recipient="sim_user_1")
        self.assert_caught()

    def test_forged_hash_caught(self):
        self.replace(1, amount_stc=40, amount_nu=40_000)
        forged = self.engine._records[1]
        self.replace(1, record_hash=forged.compute_hash())
        # Re-hashing the changed record still breaks the next record's prev_hash link.
        self.assert_caught()

    def test_deleted_record_caught(self):
        del self.engine._records[1]
        self.assert_caught()

    def test_reordered_records_caught(self):
        self.engine._records[0], self.engine._records[1] = self.engine._records[1], self.engine._records[0]
        self.assert_caught()

    def test_balance_tampering_caught(self):
        self.engine._balances_nu["sim_user_1"] += 1
        self.assert_caught()

    def test_duplicate_record_inserted_caught(self):
        self.engine._records.append(self.engine._records[-1])
        self.assert_caught()


# ========================================================
# STEP 3 - DISTRIBUTE
# ========================================================


class DistributeTestBase(unittest.TestCase):
    def setUp(self):
        self.engine = stc.CreditGenerator()
        self.engine.generate("sim_user_1", 100, human_approved=True, approved_by="Mitch", tx_id="TX-GEN-0001")

    def dist(self, sender="sim_user_1", recipient="sim_user_2", amount=40, tx_id="TX-DIST-0001", **kw):
        kw.setdefault("human_approved", True)
        kw.setdefault("approved_by", "Mitch")
        return self.engine.distribute(sender, recipient, amount, tx_id=tx_id, **kw)

    def snapshot(self):
        return (self.engine.records, self.engine.all_balances_nu(), set(self.engine._tx_ids))

    def assert_rejected_unchanged(self, error, *args, **kw):
        before = self.snapshot()
        with self.assertRaises(error):
            self.dist(*args, **kw)
        self.assertEqual(self.snapshot(), before)


class DistributeHappyPathTests(DistributeTestBase):
    def test_distribute_40_stc(self):
        rec = self.dist(amount=40)
        self.assertEqual(rec.action, "DISTRIBUTE")
        self.assertEqual(rec.sender, "sim_user_1")
        self.assertEqual(rec.recipient, "sim_user_2")
        self.assertEqual(rec.amount_stc, 40)
        self.assertEqual(rec.amount_nu, 40_000)
        self.assertEqual(rec.approved_by, "Mitch")
        self.assertEqual(rec.prev_hash, self.engine.records[0].record_hash)
        self.assertEqual(rec.record_hash, rec.compute_hash())
        self.assertEqual(self.engine.get_balance_nu("sim_user_1"), 60_000)
        self.assertEqual(self.engine.get_balance_nu("sim_user_2"), 40_000)
        self.assertEqual(self.engine.get_balance_stc("sim_user_1"), "60.000 STC")
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_step3_experiment_balances(self):
        self.dist(recipient="sim_user_2", amount=40, tx_id="TX-DIST-0001")
        self.dist(recipient="sim_user_3", amount=25, tx_id="TX-DIST-0002")
        self.assertEqual(self.engine.all_balances_nu(),
                         {"sim_user_1": 35_000, "sim_user_2": 40_000, "sim_user_3": 25_000})
        self.assertEqual(self.engine.verify_audit_log()["records_checked"], 3)

    def test_multi_step_chain_distribution(self):
        self.dist(recipient="sim_user_2", amount=40, tx_id="D1")
        self.dist(sender="sim_user_2", recipient="sim_user_3", amount=15, tx_id="D2")
        self.dist(sender="sim_user_3", recipient="sim_user_1", amount=5, tx_id="D3")
        self.assertEqual(self.engine.all_balances_nu(),
                         {"sim_user_1": 65_000, "sim_user_2": 25_000, "sim_user_3": 10_000})
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_sender_can_spend_entire_balance_to_zero(self):
        self.dist(amount=100)
        self.assertEqual(self.engine.get_balance_nu("sim_user_1"), 0)
        self.assertEqual(self.engine.get_balance_nu("sim_user_2"), 100_000)
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_conservation_of_total_supply(self):
        supply = self.engine.total_supply_nu()
        self.assertEqual(supply, 100_000)
        self.dist(recipient="sim_user_2", amount=40, tx_id="D1")
        self.dist(recipient="sim_user_3", amount=25, tx_id="D2")
        self.dist(sender="sim_user_2", recipient="sim_user_3", amount=10, tx_id="D3")
        self.engine.generate("sim_user_4", 5, human_approved=True, approved_by="Mitch", tx_id="G2")
        self.assertEqual(self.engine.total_supply_nu(), 105_000)
        self.assertEqual(sum(self.engine.all_balances_nu().values()), 105_000)

    def test_all_balances_is_a_copy(self):
        balances = self.engine.all_balances_nu()
        balances["sim_user_1"] = 0
        self.assertEqual(self.engine.get_balance_nu("sim_user_1"), 100_000)

    def test_generate_record_has_no_sender(self):
        self.assertIsNone(self.engine.records[0].sender)

    def test_sender_is_part_of_record_hash(self):
        rec = self.dist()
        changed = dataclasses.replace(rec, sender="sim_user_9")
        self.assertNotEqual(changed.compute_hash(), rec.record_hash)

    def test_step3_demo_output(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            stc.run_step3_demo()
        out = buf.getvalue()
        for line in (
            "sim_user_1: 35000 NU (35.000 STC)",
            "sim_user_2: 40000 NU (40.000 STC)",
            "sim_user_3: 25000 NU (25.000 STC)",
            "Conservation holds (all == 100,000 NU): True",
            "InsufficientBalanceError",
            "DuplicateTransactionError",
            "Balances and audit log unchanged after rejected attempts: True",
            "Audit log verified: True (3 records checked)",
        ):
            self.assertIn(line, out)

    def test_script_runs_all_three_steps(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "synth_token_credit.py")],
            capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertTrue(proc.stdout.startswith(run_status()))
        self.assertLess(proc.stdout.index("STEP 2 - GENERATE"), proc.stdout.index("STEP 3 - DISTRIBUTE"))
        self.assertIn("Audit log verified: True (3 records checked)", proc.stdout)


class DistributeRejectionTests(DistributeTestBase):
    def test_insufficient_balance_rejected(self):
        self.dist(recipient="sim_user_3", amount=25)
        self.assert_rejected_unchanged(stc.InsufficientBalanceError, "sim_user_3", "sim_user_1", 50, "TX-X")

    def test_unknown_sender_rejected(self):
        self.assert_rejected_unchanged(stc.InsufficientBalanceError, "ghost_user", "sim_user_1", 1, "TX-X")

    def test_self_transfer_rejected(self):
        self.assert_rejected_unchanged(ValueError, "sim_user_1", "sim_user_1", 10, "TX-X")

    def test_invalid_sender_or_recipient_rejected(self):
        for bad in ("", "   ", "has space", "../x", None, 7, "a" * 65):
            with self.subTest(bad=bad):
                self.assert_rejected_unchanged(stc.STCError, bad, "sim_user_2", 1, "TX-X")
                self.assert_rejected_unchanged(stc.STCError, "sim_user_1", bad, 1, "TX-X")

    def test_invalid_tx_id_rejected(self):
        for bad in ("", "  ", None, 3):
            with self.subTest(bad=bad):
                self.assert_rejected_unchanged(stc.STCError, tx_id=bad)

    def test_invalid_amounts_rejected(self):
        for bad in (0, -1, -40, 1.5, 40.0, True, False, "40", None):
            with self.subTest(bad=bad):
                self.assert_rejected_unchanged(stc.InvalidAmountError, amount=bad)

    def test_duplicate_tx_id_of_distribute_rejected(self):
        self.dist(tx_id="TX-DIST-0001")
        self.assert_rejected_unchanged(stc.DuplicateTransactionError, recipient="sim_user_3", amount=1,
                                       tx_id="TX-DIST-0001")

    def test_duplicate_tx_id_of_generate_rejected(self):
        self.assert_rejected_unchanged(stc.DuplicateTransactionError, tx_id="TX-GEN-0001")

    def test_generate_cannot_reuse_distribute_tx_id(self):
        self.dist(tx_id="TX-DIST-0001")
        before = self.snapshot()
        with self.assertRaises(stc.DuplicateTransactionError):
            self.engine.generate("sim_user_1", 1, human_approved=True, approved_by="Mitch", tx_id="TX-DIST-0001")
        self.assertEqual(self.snapshot(), before)

    def test_missing_or_invalid_approval_rejected(self):
        for flag in (False, None, 1, "True"):
            with self.subTest(flag=flag):
                self.assert_rejected_unchanged(stc.UnauthorizedOperationError, human_approved=flag)
        for who in ("", "   ", None, 5):
            with self.subTest(who=who):
                self.assert_rejected_unchanged(stc.UnauthorizedOperationError, approved_by=who)

    def test_step2_error_type_still_works(self):
        self.assertTrue(issubclass(stc.UnauthorizedGenerationError, stc.UnauthorizedOperationError))

    def test_non_string_reason_rejected(self):
        self.assert_rejected_unchanged(stc.STCError, reason=5)

    def test_safety_flag_tampering_blocks_distribution(self):
        for name, value in (("REAL_MONEY_ENABLED", True), ("EXTERNAL_TRANSFERS_ENABLED", True), ("HOLD_144", False)):
            with self.subTest(flag=name):
                original = getattr(stc, name)
                setattr(stc, name, value)
                try:
                    self.assert_rejected_unchanged(stc.SafetyViolationError)
                finally:
                    setattr(stc, name, original)
        self.assertTrue(self.engine.verify_audit_log()["ok"])


class DistributeAuditTamperTests(DistributeTestBase):
    def setUp(self):
        super().setUp()
        self.dist(recipient="sim_user_2", amount=40, tx_id="TX-DIST-0001")
        self.dist(recipient="sim_user_3", amount=25, tx_id="TX-DIST-0002")

    def replace(self, index, rehash=False, **changes):
        rec = dataclasses.replace(self.engine._records[index], **changes)
        if rehash:
            rec = dataclasses.replace(rec, record_hash=rec.compute_hash())
        self.engine._records[index] = rec

    def assert_caught(self, text=None):
        with self.assertRaises(stc.AuditIntegrityError) as ctx:
            self.engine.verify_audit_log()
        if text is not None:
            self.assertIn(text, str(ctx.exception))

    def rechain_from(self, start):
        """Recompute every hash from index start on, so only balance checks can catch the change."""
        for i in range(start, len(self.engine._records)):
            prev = self.engine._records[i - 1].record_hash if i else stc.GENESIS_HASH
            rec = dataclasses.replace(self.engine._records[i], prev_hash=prev)
            self.engine._records[i] = dataclasses.replace(rec, record_hash=rec.compute_hash())

    def test_clean_log_passes(self):
        result = self.engine.verify_audit_log()
        self.assertTrue(result["ok"])
        self.assertEqual(result["records_checked"], 3)

    def test_tampered_sender_caught(self):
        self.replace(1, sender="sim_user_3")
        self.assert_caught("record_hash")

    def test_tampered_sender_with_rehashed_chain_caught(self):
        self.replace(1, sender="sim_user_2")
        self.rechain_from(1)
        self.assert_caught("balances do not match")

    def test_tampered_distribute_amount_caught(self):
        self.replace(2, amount_stc=30, amount_nu=30_000)
        self.assert_caught()

    def test_tampered_distribute_amount_with_rehashed_chain_caught(self):
        self.replace(2, amount_stc=30, amount_nu=30_000)
        self.rechain_from(2)
        self.assert_caught("balances do not match")

    def test_negative_balance_history_caught(self):
        # Rewrite TX-DIST-0002 so sim_user_1 sends 70 STC while holding only 60 STC.
        self.replace(2, sender="sim_user_1", amount_stc=70, amount_nu=70_000)
        self.rechain_from(2)
        self.engine._balances_nu = {"sim_user_1": -10_000, "sim_user_2": 40_000, "sim_user_3": 70_000}
        self.assert_caught("negative")

    def test_self_transfer_record_caught(self):
        self.replace(2, recipient="sim_user_1")
        self.rechain_from(2)
        self.assert_caught("self-transfer")

    def test_missing_sender_on_distribute_caught(self):
        self.replace(1, sender=None)
        self.rechain_from(1)
        self.assert_caught("sender")

    def test_sender_on_generate_caught(self):
        self.replace(0, sender="sim_user_2")
        self.rechain_from(0)
        self.assert_caught("must not have a sender")

    def test_total_supply_mismatch_caught(self):
        self.engine._balances_nu["sim_user_2"] += 1_000
        self.assert_caught("balances do not match")

    def test_credits_created_by_distribution_caught(self):
        # Distribution gives sim_user_2 50 STC but only takes 40 STC from sim_user_1: 10 STC from nowhere.
        self.replace(1, amount_stc=40)
        rec = self.engine._records[1]
        self.engine._records[1] = dataclasses.replace(rec, amount_nu=50_000)
        self.rechain_from(1)
        self.engine._balances_nu["sim_user_2"] = 50_000
        self.assert_caught("amount_nu does not equal")

    def test_supply_added_outside_log_caught(self):
        self.engine._balances_nu["sim_user_4"] = 10_000
        self.assert_caught("conservation of supply")


# ========================================================
# STEP 4 - VERIFY
# ========================================================


class Step4Base(unittest.TestCase):
    def setUp(self):
        self.engine = stc.CreditGenerator()
        ok = dict(human_approved=True, approved_by="Mitch")
        self.engine.generate("sim_user_1", 100, tx_id="TX-GEN-0001", **ok)
        self.engine.distribute("sim_user_1", "sim_user_2", 40, tx_id="TX-DIST-0001", **ok)
        self.engine.distribute("sim_user_1", "sim_user_3", 25, tx_id="TX-DIST-0002", **ok)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ledger.json"

    def saved(self):
        self.engine.save_json(self.path)
        return json.loads(self.path.read_text(encoding="utf-8"))

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")


class CloneAndSnapshotTests(Step4Base):
    def test_clone_is_independent_copy(self):
        copy = self.engine.clone()
        self.assertIsNot(copy, self.engine)
        self.assertEqual(copy.records, self.engine.records)
        self.assertEqual(copy.all_balances_nu(), self.engine.all_balances_nu())
        copy._records[1] = dataclasses.replace(copy._records[1], amount_nu=1)
        with self.assertRaises(stc.AuditIntegrityError):
            copy.verify_audit_log()
        self.assertTrue(self.engine.verify_audit_log()["ok"])
        self.assertEqual(self.engine.all_balances_nu(),
                         {"sim_user_1": 35_000, "sim_user_2": 40_000, "sim_user_3": 25_000})

    def test_clone_broken_prev_hash(self):
        copy = self.engine.clone()
        copy._records[2] = dataclasses.replace(copy._records[2], prev_hash="f" * 64)
        with self.assertRaises(stc.AuditIntegrityError):
            copy.verify_audit_log()
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_to_dict_contents(self):
        d = self.engine.to_dict()
        self.assertEqual(d["schema_version"], 1)
        self.assertEqual(d["project_name"], "SYNTH_SHAI")
        self.assertEqual(d["token_name"], "Synth Token Credit")
        self.assertEqual(d["token_symbol"], "STC")
        self.assertEqual(d["units_per_credit"], 1000)
        self.assertEqual(d["safety"], {"real_money_enabled": False,
                                       "external_transfers_enabled": False, "hold_144": True})
        self.assertEqual(d["max_generation_stc"], stc.MAX_GENERATION_STC)
        self.assertEqual(d["max_total_supply_stc"], stc.MAX_TOTAL_SUPPLY_STC)
        self.assertEqual(list(d["balances_nu"]), ["sim_user_1", "sim_user_2", "sim_user_3"])
        self.assertEqual([r["tx_id"] for r in d["records"]],
                         ["TX-GEN-0001", "TX-DIST-0001", "TX-DIST-0002"])
        self.assertEqual(d, self.engine.to_dict())  # deterministic

    def test_to_dict_refuses_corrupt_ledger(self):
        self.engine._balances_nu["sim_user_1"] += 1
        with self.assertRaises(stc.AuditIntegrityError):
            self.engine.to_dict()
        with self.assertRaises(stc.AuditIntegrityError):
            self.engine.save_json(self.path)
        self.assertFalse(self.path.exists())

    def test_custom_caps_round_trip(self):
        e = stc.CreditGenerator(max_generation_stc=500, max_total_supply_stc=900)
        e.generate("a", 3, human_approved=True, approved_by="Mitch", tx_id="G")
        back = stc.CreditGenerator.from_dict(e.to_dict())
        self.assertEqual((back.max_generation_stc, back.max_total_supply_stc), (500, 900))


class PersistenceTests(Step4Base):
    def test_round_trip_save_and_load(self):
        self.engine.save_json(self.path)
        back = stc.CreditGenerator.load_json(self.path)
        self.assertEqual(back.records, self.engine.records)
        self.assertEqual(back.all_balances_nu(), self.engine.all_balances_nu())
        self.assertEqual(back.total_supply_nu(), 100_000)
        self.assertEqual(back.to_dict(), self.engine.to_dict())
        self.assertTrue(back.verify_audit_log()["ok"])

    def test_from_dict_round_trip(self):
        back = stc.CreditGenerator.from_dict(json.loads(json.dumps(self.engine.to_dict())))
        self.assertEqual(back.records, self.engine.records)

    def test_saved_file_is_utf8_json(self):
        self.engine.save_json(self.path)
        data = json.loads(self.path.read_bytes().decode("utf-8"))
        self.assertEqual(data["schema_version"], 1)

    def test_atomic_save_leaves_no_temp_files(self):
        self.engine.save_json(self.path)
        self.engine.save_json(self.path)  # overwrite existing
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["ledger.json"])

    def test_failed_replace_cleans_temp_file(self):
        target_dir = Path(self.tmp.name) / "as_dir.json"
        target_dir.mkdir()
        with self.assertRaises(OSError):
            self.engine.save_json(target_dir)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["as_dir.json"])

    def test_post_restart_replay_protection_and_new_tx(self):
        self.engine.save_json(self.path)
        back = stc.CreditGenerator.load_json(self.path)
        before = (back.records, back.all_balances_nu())
        with self.assertRaises(stc.DuplicateTransactionError):
            back.generate("sim_user_1", 100, human_approved=True, approved_by="Mitch", tx_id="TX-GEN-0001")
        with self.assertRaises(stc.DuplicateTransactionError):
            back.distribute("sim_user_1", "sim_user_2", 40, human_approved=True, approved_by="Mitch",
                            tx_id="TX-DIST-0001")
        self.assertEqual((back.records, back.all_balances_nu()), before)
        rec = back.distribute("sim_user_2", "sim_user_3", 5, human_approved=True, approved_by="Mitch",
                              tx_id="TX-DIST-0003")
        self.assertEqual(rec.prev_hash, self.engine.records[2].record_hash)
        self.assertEqual(back.all_balances_nu(),
                         {"sim_user_1": 35_000, "sim_user_2": 35_000, "sim_user_3": 30_000})
        self.assertEqual(back.total_supply_nu(), 100_000)
        self.assertEqual(back.verify_audit_log()["records_checked"], 4)


class CorruptSnapshotTests(Step4Base):
    def assert_load_rejected(self, error=stc.AuditIntegrityError):
        with self.assertRaises(error):
            stc.CreditGenerator.load_json(self.path)
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_altered_record_amount(self):
        d = self.saved()
        d["records"][1]["amount_stc"] = 41
        d["records"][1]["amount_nu"] = 41_000
        self.write(d)
        self.assert_load_rejected()

    def test_altered_prev_hash(self):
        d = self.saved()
        d["records"][2]["prev_hash"] = "a" * 64
        self.write(d)
        self.assert_load_rejected()

    def test_altered_sender(self):
        d = self.saved()
        d["records"][1]["sender"] = "sim_user_3"
        self.write(d)
        self.assert_load_rejected()

    def test_deleted_record(self):
        d = self.saved()
        del d["records"][1]
        self.write(d)
        self.assert_load_rejected()

    def test_reordered_records(self):
        d = self.saved()
        d["records"][1], d["records"][2] = d["records"][2], d["records"][1]
        self.write(d)
        self.assert_load_rejected()

    def test_duplicate_record(self):
        d = self.saved()
        d["records"].append(dict(d["records"][2]))
        self.write(d)
        self.assert_load_rejected()

    def test_altered_balances(self):
        d = self.saved()
        d["balances_nu"]["sim_user_2"] = 999_000
        self.write(d)
        self.assert_load_rejected()

    def test_negative_balance_in_snapshot(self):
        d = self.saved()
        d["balances_nu"]["sim_user_1"] = -1
        self.write(d)
        self.assert_load_rejected(stc.SnapshotFormatError)

    def test_tampered_safety_flags(self):
        for key, value in (("real_money_enabled", True), ("external_transfers_enabled", True),
                           ("hold_144", False), ("hold_144", 1), ("real_money_enabled", 0)):
            with self.subTest(flag=key, value=value):
                d = self.saved()
                d["safety"][key] = value
                self.write(d)
                self.assert_load_rejected(stc.SafetyViolationError)

    def test_malformed_json(self):
        for text in ("{not json", "", "[1, 2", '{"a": '):
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                self.assert_load_rejected(stc.SnapshotFormatError)

    def test_json_that_is_not_an_object(self):
        for text in ("[]", "null", "5", '"x"'):
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                self.assert_load_rejected(stc.SnapshotFormatError)

    def test_missing_file(self):
        self.assert_load_rejected(stc.SnapshotFormatError)

    def test_missing_required_fields(self):
        for key in sorted(self.engine.to_dict()):
            with self.subTest(missing=key):
                d = self.saved()
                del d[key]
                self.write(d)
                self.assert_load_rejected(stc.SnapshotFormatError)

    def test_missing_record_field(self):
        d = self.saved()
        del d["records"][0]["record_hash"]
        self.write(d)
        self.assert_load_rejected(stc.SnapshotFormatError)

    def test_unknown_extra_field(self):
        d = self.saved()
        d["bonus"] = 1
        self.write(d)
        self.assert_load_rejected(stc.SnapshotFormatError)

    def test_wrong_schema_version(self):
        for bad in (2, 0, "1", True, None):
            with self.subTest(bad=bad):
                d = self.saved()
                d["schema_version"] = bad
                self.write(d)
                self.assert_load_rejected(stc.SnapshotFormatError)

    def test_wrong_metadata(self):
        for key, bad in (("units_per_credit", 100), ("units_per_credit", 1000.0),
                         ("project_name", "OTHER"), ("token_symbol", "XYZ"), ("token_name", "x")):
            with self.subTest(key=key, bad=bad):
                d = self.saved()
                d[key] = bad
                self.write(d)
                self.assert_load_rejected(stc.SnapshotFormatError)

    def test_bad_caps(self):
        for key in ("max_generation_stc", "max_total_supply_stc"):
            for bad in (0, -1, 1.5, True, "10"):
                with self.subTest(key=key, bad=bad):
                    d = self.saved()
                    d[key] = bad
                    self.write(d)
                    self.assert_load_rejected(stc.SnapshotFormatError)

    def test_bad_record_types(self):
        for key, bad in (("amount_nu", "40000"), ("amount_stc", True), ("tx_id", 5),
                         ("sender", 7), ("reason", None)):
            with self.subTest(key=key, bad=bad):
                d = self.saved()
                d["records"][1][key] = bad
                self.write(d)
                self.assert_load_rejected(stc.SnapshotFormatError)

    def test_load_blocked_when_safety_flag_tampered_in_memory(self):
        self.engine.save_json(self.path)
        original = stc.HOLD_144
        stc.HOLD_144 = False
        try:
            with self.assertRaises(stc.SafetyViolationError):
                stc.CreditGenerator.load_json(self.path)
        finally:
            stc.HOLD_144 = original


class Step4DemoTests(Step4Base):
    def test_demo_output(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            stc.run_step4_demo(self.engine)
        out = buf.getvalue()
        for line in (
            "STEP 4 - VERIFY",
            "Original verify_audit_log(): True (3 records checked)",
            "Original balances unchanged (35 / 40 / 25 STC): True",
            "Live ledger unchanged: True",
            "sim_user_1: 35000 NU (35.000 STC)",
            "sim_user_2: 40000 NU (40.000 STC)",
            "sim_user_3: 25000 NU (25.000 STC)",
            "Total supply: 100000 NU",
            "Balances match original 100%: True",
            "All 3 audit records match original 100%: True",
            "Reloaded balances unchanged: True",
            "Live ledger 100% undamaged: True",
            "Step 4 all 6 tests passed: True",
        ):
            self.assertIn(line, out)
        self.assertEqual(out.count("rejected: True"), 6)
        self.assertNotIn("NOT rejected", out)
        self.assertNotIn("False (", out)

    def test_demo_does_not_change_live_ledger(self):
        before = (self.engine.records, self.engine.all_balances_nu())
        with contextlib.redirect_stdout(io.StringIO()):
            stc.run_step4_demo(self.engine)
        self.assertEqual((self.engine.records, self.engine.all_balances_nu()), before)

    def test_script_runs_all_four_steps(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "synth_token_credit.py")],
            capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertTrue(proc.stdout.startswith(run_status()))
        positions = [proc.stdout.index(s) for s in ("STEP 2 - GENERATE", "STEP 3 - DISTRIBUTE", "STEP 4 - VERIFY")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Step 4 all 6 tests passed: True", proc.stdout)


# ========================================================
# ROUND 1 REVIEW FIXES (v2): strict ID validation
# ========================================================


class IdValidationV2Tests(unittest.TestCase):
    BAD_TX_IDS = ("", "bad id!", "TX-1\n", "a" * 65)
    BAD_RECIPIENTS = ("bad recip!", "alice\n")

    def setUp(self):
        self.engine = stc.CreditGenerator()
        ok = dict(human_approved=True, approved_by="Mitch")
        self.engine.generate("sim_user_1", 100, tx_id="TX-GEN-0001", **ok)
        self.engine.distribute("sim_user_1", "sim_user_2", 40, tx_id="TX-DIST-0001", **ok)
        self.engine.distribute("sim_user_1", "sim_user_3", 25, tx_id="TX-DIST-0002", **ok)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ledger.json"

    def rechain(self, engine):
        for i, rec in enumerate(engine._records):
            prev = engine._records[i - 1].record_hash if i else stc.GENESIS_HASH
            rec = dataclasses.replace(rec, prev_hash=prev)
            engine._records[i] = dataclasses.replace(rec, record_hash=rec.compute_hash())

    def snapshot_with(self, index, **changes):
        """Snapshot of the good ledger with one record changed and the whole chain rehashed."""
        data = self.engine.to_dict()
        records = [stc.TransactionRecord(**r) for r in data["records"]]
        records[index] = dataclasses.replace(records[index], **changes)
        for i in range(index, len(records)):
            prev = records[i - 1].record_hash if i else stc.GENESIS_HASH
            rec = dataclasses.replace(records[i], prev_hash=prev)
            records[i] = dataclasses.replace(rec, record_hash=rec.compute_hash())
        data["records"] = [dataclasses.asdict(r) for r in records]
        return data

    def assert_snapshot_rejected(self, data):
        with self.assertRaises(stc.AuditIntegrityError):
            stc.CreditGenerator.from_dict(data)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(stc.AuditIntegrityError):
            stc.CreditGenerator.load_json(self.path)
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    # --- trailing newline IDs rejected at every entry point ---

    def test_pattern_rejects_trailing_newline(self):
        for bad in ("alice\n", "TX-1\n", "alice\n\n"):
            with self.subTest(bad=bad):
                self.assertIsNone(stc._ID_PATTERN.fullmatch(bad))
                with self.assertRaises(stc.STCError):
                    stc._require_id(bad, "id")
        self.assertIsNotNone(stc._ID_PATTERN.fullmatch("alice"))

    def test_generate_rejects_newline_ids(self):
        before = (self.engine.records, self.engine.all_balances_nu())
        with self.assertRaises(stc.STCError):
            self.engine.generate("alice\n", 1, human_approved=True, approved_by="Mitch", tx_id="TX-N1")
        with self.assertRaises(stc.STCError):
            self.engine.generate("alice", 1, human_approved=True, approved_by="Mitch", tx_id="TX-1\n")
        self.assertEqual((self.engine.records, self.engine.all_balances_nu()), before)

    def test_distribute_rejects_newline_ids(self):
        before = (self.engine.records, self.engine.all_balances_nu())
        attempts = (
            dict(sender="sim_user_1\n", recipient="sim_user_2", tx_id="TX-N0"),
            dict(sender="sim_user_1", recipient="bob\n", tx_id="TX-N2"),
            dict(sender="sim_user_1", recipient="sim_user_2", tx_id="TX-1\n"),
        )
        for kw in attempts:
            with self.subTest(**kw):
                with self.assertRaises(stc.STCError):
                    self.engine.distribute(kw["sender"], kw["recipient"], 1, human_approved=True,
                                           approved_by="Mitch", tx_id=kw["tx_id"])
        self.assertEqual((self.engine.records, self.engine.all_balances_nu()), before)

    def test_from_dict_rejects_newline_balance_keys(self):
        for key in ("sim_user_1\n", "bob\n"):
            with self.subTest(key=key):
                data = self.engine.to_dict()
                data["balances_nu"][key] = 0
                self.assert_snapshot_rejected(data)

    # --- crafted, rehashed records with invalid tx_id ---

    def test_invalid_tx_id_in_memory_rejected_by_verify(self):
        for index in (0, 1):
            for bad in self.BAD_TX_IDS:
                with self.subTest(index=index, bad=bad):
                    engine = self.engine.clone()
                    engine._records[index] = dataclasses.replace(engine._records[index], tx_id=bad)
                    self.rechain(engine)
                    engine._tx_ids = {r.tx_id for r in engine._records}
                    with self.assertRaises(stc.AuditIntegrityError):
                        engine.verify_audit_log()
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_invalid_tx_id_in_snapshot_rejected_by_load(self):
        for index in (0, 1):
            for bad in self.BAD_TX_IDS:
                with self.subTest(index=index, bad=bad):
                    self.assert_snapshot_rejected(self.snapshot_with(index, tx_id=bad))

    # --- crafted, rehashed GENERATE records with invalid recipient ---

    def test_invalid_generate_recipient_in_memory_rejected_by_verify(self):
        for bad in self.BAD_RECIPIENTS + ("", "a" * 65):
            with self.subTest(bad=bad):
                engine = self.engine.clone()
                engine._records[0] = dataclasses.replace(engine._records[0], recipient=bad)
                for i in (1, 2):
                    if engine._records[i].sender == "sim_user_1":
                        engine._records[i] = dataclasses.replace(engine._records[i], sender=bad)
                self.rechain(engine)
                engine._balances_nu[bad] = engine._balances_nu.pop("sim_user_1")
                with self.assertRaises(stc.AuditIntegrityError) as ctx:
                    engine.verify_audit_log()
                self.assertIn("recipient", str(ctx.exception))
        self.assertTrue(self.engine.verify_audit_log()["ok"])

    def test_invalid_generate_recipient_in_snapshot_rejected_by_load(self):
        for bad in self.BAD_RECIPIENTS + ("", "a" * 65):
            with self.subTest(bad=bad):
                data = self.engine.to_dict()
                records = [stc.TransactionRecord(**r) for r in data["records"]]
                records[0] = dataclasses.replace(records[0], recipient=bad)
                for i in (1, 2):
                    records[i] = dataclasses.replace(records[i], sender=bad)
                for i in range(len(records)):
                    prev = records[i - 1].record_hash if i else stc.GENESIS_HASH
                    rec = dataclasses.replace(records[i], prev_hash=prev)
                    records[i] = dataclasses.replace(rec, record_hash=rec.compute_hash())
                data["records"] = [dataclasses.asdict(r) for r in records]
                data["balances_nu"][bad] = data["balances_nu"].pop("sim_user_1")
                self.assert_snapshot_rejected(data)

    def test_invalid_distribute_sender_in_snapshot_rejected_by_load(self):
        self.assert_snapshot_rejected(self.snapshot_with(1, sender="sim_user_1\n"))

    def test_good_snapshot_still_loads(self):
        back = stc.CreditGenerator.from_dict(self.snapshot_with(2))
        self.assertEqual(back.records, self.engine.records)


# ========================================================
# SHAI REVIEW FIXES (v3): hard cap ceilings and strict hashes
# ========================================================


class ShaiReviewV3Tests(unittest.TestCase):
    def setUp(self):
        self.engine = stc.CreditGenerator()
        ok = dict(human_approved=True, approved_by="Mitch")
        self.engine.generate("sim_user_1", 100, tx_id="TX-GEN-0001", **ok)
        self.engine.distribute("sim_user_1", "sim_user_2", 40, tx_id="TX-DIST-0001", **ok)
        self.engine.distribute("sim_user_1", "sim_user_3", 25, tx_id="TX-DIST-0002", **ok)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ledger.json"

    # --- 1. hard cap ceilings ---

    def test_init_rejects_caps_above_ceiling(self):
        with self.assertRaises(ValueError):
            stc.CreditGenerator(max_generation_stc=stc.MAX_GENERATION_STC + 1)
        with self.assertRaises(ValueError):
            stc.CreditGenerator(max_total_supply_stc=stc.MAX_TOTAL_SUPPLY_STC + 1)
        with self.assertRaises(ValueError):
            stc.CreditGenerator(max_generation_stc=10**12, max_total_supply_stc=10**12)

    def test_init_rejects_generation_cap_above_total_cap(self):
        with self.assertRaises(ValueError):
            stc.CreditGenerator(max_generation_stc=500, max_total_supply_stc=100)

    def test_init_allows_lowered_and_ceiling_caps(self):
        e = stc.CreditGenerator(max_generation_stc=500, max_total_supply_stc=5000)
        self.assertEqual((e.max_generation_stc, e.max_total_supply_stc), (500, 5000))
        e = stc.CreditGenerator(max_generation_stc=stc.MAX_GENERATION_STC,
                                max_total_supply_stc=stc.MAX_TOTAL_SUPPLY_STC)
        self.assertEqual(e.max_generation_stc, stc.MAX_GENERATION_STC)
        e = stc.CreditGenerator(max_generation_stc=1, max_total_supply_stc=1)
        self.assertEqual(e.max_total_supply_stc, 1)

    def test_lowered_cap_is_enforced(self):
        e = stc.CreditGenerator(max_generation_stc=500, max_total_supply_stc=5000)
        with self.assertRaises(stc.SupplyCapExceededError):
            e.generate("a", 501, human_approved=True, approved_by="Mitch", tx_id="G1")

    def test_snapshots_with_caps_above_ceiling_rejected(self):
        cases = (
            {"max_generation_stc": stc.MAX_GENERATION_STC + 1},
            {"max_total_supply_stc": stc.MAX_TOTAL_SUPPLY_STC + 1},
            {"max_generation_stc": 10**9, "max_total_supply_stc": 10**9},
            {"max_generation_stc": 500, "max_total_supply_stc": 100},
        )
        for changes in cases:
            with self.subTest(**changes):
                data = self.engine.to_dict()
                data.update(changes)
                with self.assertRaises(stc.SnapshotFormatError):
                    stc.CreditGenerator.from_dict(data)
                self.path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(stc.AuditIntegrityError):
                    stc.CreditGenerator.load_json(self.path)

    def test_snapshot_with_lowered_caps_loads(self):
        e = stc.CreditGenerator(max_generation_stc=500, max_total_supply_stc=5000)
        e.generate("a", 100, human_approved=True, approved_by="Mitch", tx_id="G1")
        back = stc.CreditGenerator.from_dict(e.to_dict())
        self.assertEqual((back.max_generation_stc, back.max_total_supply_stc), (500, 5000))

    # --- 2. strict hash format ---

    def test_hash_pattern_rejects_trailing_newline(self):
        good = "a" * 64
        self.assertIsNotNone(stc._HASH_PATTERN.fullmatch(good))
        self.assertIsNone(stc._HASH_PATTERN.fullmatch(good + "\n"))

    def test_newline_record_hash_rejected_in_memory(self):
        engine = self.engine.clone()
        rec = engine._records[2]
        engine._records[2] = dataclasses.replace(rec, record_hash=rec.record_hash + "\n")
        with self.assertRaises(stc.AuditIntegrityError):
            engine.verify_audit_log()

    def test_newline_prev_hash_rejected_in_memory(self):
        for index in (0, 1):
            with self.subTest(index=index):
                engine = self.engine.clone()
                rec = engine._records[index]
                engine._records[index] = dataclasses.replace(rec, prev_hash=rec.prev_hash + "\n")
                # Recompute this record's own hash and relink later records, so only the
                # prev_hash format check can catch the change.
                changed = engine._records[index]
                engine._records[index] = dataclasses.replace(changed, record_hash=changed.compute_hash())
                for j in range(index + 1, len(engine._records)):
                    r = dataclasses.replace(engine._records[j], prev_hash=engine._records[j - 1].record_hash)
                    engine._records[j] = dataclasses.replace(r, record_hash=r.compute_hash())
                with self.assertRaises(stc.AuditIntegrityError) as ctx:
                    engine.verify_audit_log()
                self.assertIn("prev_hash is not a 64-character", str(ctx.exception))

    def test_newline_hashes_rejected_by_from_dict(self):
        for key in ("record_hash", "prev_hash"):
            for index in (0, 2):
                with self.subTest(key=key, index=index):
                    data = self.engine.to_dict()
                    data["records"][index][key] += "\n"
                    with self.assertRaises(stc.AuditIntegrityError):
                        stc.CreditGenerator.from_dict(data)
                    self.path.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(stc.AuditIntegrityError):
                        stc.CreditGenerator.load_json(self.path)

    def test_malformed_hashes_rejected_by_from_dict(self):
        for bad in ("", "abc", "A" * 64, "g" * 64, "a" * 63, "a" * 65):
            with self.subTest(bad=bad):
                data = self.engine.to_dict()
                data["records"][1]["record_hash"] = bad
                with self.assertRaises(stc.SnapshotFormatError):
                    stc.CreditGenerator.from_dict(data)

    # --- 3. non-string hashes ---

    def test_non_string_hashes_raise_audit_error_not_type_error(self):
        for key in ("record_hash", "prev_hash"):
            for bad in (None, 123, b"a" * 64, ["a"]):
                for index in (0, 2):
                    with self.subTest(key=key, bad=bad, index=index):
                        engine = self.engine.clone()
                        engine._records[index] = dataclasses.replace(engine._records[index], **{key: bad})
                        with self.assertRaises(stc.AuditIntegrityError):
                            engine.verify_audit_log()

    def test_non_string_hashes_rejected_by_from_dict(self):
        for key in ("record_hash", "prev_hash"):
            for bad in (None, 123):
                with self.subTest(key=key, bad=bad):
                    data = self.engine.to_dict()
                    data["records"][1][key] = bad
                    with self.assertRaises(stc.SnapshotFormatError):
                        stc.CreditGenerator.from_dict(data)

    def test_good_ledger_still_verifies(self):
        self.assertTrue(self.engine.verify_audit_log()["ok"])
        self.assertTrue(stc.CreditGenerator.from_dict(self.engine.to_dict()).verify_audit_log()["ok"])


# ========================================================
# SHAI REVIEW FIXES (v4): fail-closed verify_audit_log()
# ========================================================


class FailClosedVerifyV4Tests(unittest.TestCase):
    BAD_VALUES = (None, 123, 1.5, True, b"x", [])

    def setUp(self):
        self.engine = stc.CreditGenerator()
        ok = dict(human_approved=True, approved_by="Mitch")
        self.engine.generate("sim_user_1", 100, tx_id="TX-GEN-0001", reason="r", **ok)
        self.engine.distribute("sim_user_1", "sim_user_2", 40, tx_id="TX-DIST-0001", reason="r", **ok)
        self.engine.distribute("sim_user_1", "sim_user_3", 25, tx_id="TX-DIST-0002", reason="r", **ok)

    def corrupt(self, index, **changes):
        engine = self.engine.clone()
        engine._records[index] = dataclasses.replace(engine._records[index], **changes)
        return engine

    def assert_audit_error(self, engine):
        try:
            engine.verify_audit_log()
        except stc.AuditIntegrityError:
            return
        except Exception as exc:  # TypeError / AttributeError etc. are the defect
            self.fail(f"verify_audit_log() raised {type(exc).__name__}: {exc}")
        self.fail("verify_audit_log() accepted a corrupted record")

    def bad_values(self):
        return self.BAD_VALUES + ({},)

    def test_unhashable_and_non_string_tx_id(self):
        for index in (0, 1):
            for bad in self.bad_values():
                with self.subTest(index=index, bad=bad):
                    self.assert_audit_error(self.corrupt(index, tx_id=bad))

    def test_invalid_tx_id_not_added_to_seen(self):
        # Two records with the same invalid tx_id must not crash and must not be treated as valid.
        engine = self.engine.clone()
        engine._records[1] = dataclasses.replace(engine._records[1], tx_id=[])
        engine._records[2] = dataclasses.replace(engine._records[2], tx_id=[])
        self.assert_audit_error(engine)

    def test_unhashable_generate_recipient(self):
        for bad in self.bad_values():
            with self.subTest(bad=bad):
                self.assert_audit_error(self.corrupt(0, recipient=bad))

    def test_unhashable_distribute_sender_and_recipient(self):
        for field in ("sender", "recipient"):
            for bad in self.bad_values():
                for index in (1, 2):
                    with self.subTest(field=field, bad=bad, index=index):
                        self.assert_audit_error(self.corrupt(index, **{field: bad}))

    def test_invalid_action(self):
        for bad in (None, 123, [], {}, b"GENERATE", "UNKNOWN", "generate"):
            for index in (0, 1):
                with self.subTest(bad=bad, index=index):
                    self.assert_audit_error(self.corrupt(index, action=bad))

    def test_invalid_reason(self):
        # Snapshot loading only requires text, and generate()/distribute() allow reason="",
        # so "" and "   " stay valid; non-text values are rejected.
        for bad in (None, 123, [], {}, b"r"):
            for index in (0, 1):
                with self.subTest(bad=bad, index=index):
                    self.assert_audit_error(self.corrupt(index, reason=bad))

    def test_blank_reason_still_allowed_like_snapshots(self):
        e = stc.CreditGenerator()
        e.generate("a", 1, human_approved=True, approved_by="Mitch", tx_id="G")  # default reason=""
        self.assertTrue(e.verify_audit_log()["ok"])
        self.assertTrue(stc.CreditGenerator.from_dict(e.to_dict()).verify_audit_log()["ok"])

    def test_invalid_timestamp(self):
        for bad in (None, 123, [], {}, b"t"):
            for index in (0, 1):
                with self.subTest(bad=bad, index=index):
                    self.assert_audit_error(self.corrupt(index, timestamp_utc=bad))

    def test_every_field_with_every_bad_type(self):
        fields = ("action", "tx_id", "recipient", "sender", "amount_stc", "amount_nu",
                  "approved_by", "reason", "timestamp_utc", "prev_hash", "record_hash")
        bad_values = (None, [], {}, b"x", 123, 1.5, True, ("a",), object())
        for index in (0, 1):
            for field in fields:
                for bad in bad_values:
                    if index == 0 and field == "sender" and bad is None:
                        continue  # None is the correct sender for a GENERATE record
                    with self.subTest(index=index, field=field, bad=type(bad).__name__):
                        self.assert_audit_error(self.corrupt(index, **{field: bad}))

    def test_non_record_entries_in_log(self):
        for bad in (None, "x", 5, {}, []):
            with self.subTest(bad=bad):
                engine = self.engine.clone()
                engine._records[1] = bad
                self.assert_audit_error(engine)

    def test_corrupted_balances_and_tx_index(self):
        cases = (
            lambda e: e._balances_nu.__setitem__("sim_user_1", None),
            lambda e: e._balances_nu.__setitem__("sim_user_1", "35000"),
            lambda e: e._balances_nu.__setitem__("sim_user_1", []),
            lambda e: setattr(e, "_balances_nu", []),
            lambda e: setattr(e, "_balances_nu", None),
            lambda e: setattr(e, "_tx_ids", None),
            lambda e: setattr(e, "_tx_ids", []),
            lambda e: e._tx_ids.add(5),
            lambda e: setattr(e, "_records", None),
        )
        for n, mutate in enumerate(cases):
            with self.subTest(case=n):
                engine = self.engine.clone()
                mutate(engine)
                self.assert_audit_error(engine)

    def test_good_ledger_still_verifies(self):
        self.assertTrue(self.engine.verify_audit_log()["ok"])


# ========================================================
# SHAI REVIEW FIX (v5): runtime cap tampering
# ========================================================


class CapTamperV5Tests(unittest.TestCase):
    TAMPERS = (
        {"_max_generation_stc": 100_000},
        {"_max_total_supply_stc": 10_000_000},
        {"_max_generation_stc": 0},
        {"_max_generation_stc": -5},
        {"_max_generation_stc": True},
        {"_max_generation_stc": "100"},
        {"_max_total_supply_stc": None},
        {"_max_total_supply_stc": 1.5},
        {"_max_generation_stc": 500, "_max_total_supply_stc": 100},
    )

    def setUp(self):
        self.engine = stc.CreditGenerator()
        self.engine.generate("sim_user_1", 100, human_approved=True, approved_by="Mitch", tx_id="TX-GEN-0001")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ledger.json"

    def tampered(self, changes):
        engine = self.engine.clone()
        for name, value in changes.items():
            setattr(engine, name, value)
        return engine

    def state(self, engine):
        return (tuple(engine._records), dict(engine._balances_nu), set(engine._tx_ids))

    def test_public_caps_are_read_only(self):
        before = (self.engine.max_generation_stc, self.engine.max_total_supply_stc, self.state(self.engine))
        with self.assertRaises(AttributeError):
            self.engine.max_generation_stc = 100_000
        with self.assertRaises(AttributeError):
            self.engine.max_total_supply_stc = 10_000_000
        after = (self.engine.max_generation_stc, self.engine.max_total_supply_stc, self.state(self.engine))
        self.assertEqual(before, after)
        self.assertEqual(before[:2], (stc.MAX_GENERATION_STC, stc.MAX_TOTAL_SUPPLY_STC))

    def test_tampered_caps_block_generate_without_state_change(self):
        for changes in self.TAMPERS:
            with self.subTest(**changes):
                engine = self.tampered(changes)
                before = self.state(engine)
                with self.assertRaises(stc.AuditIntegrityError):
                    engine.generate("sim_user_2", 1, human_approved=True, approved_by="Mitch", tx_id="TX-G2")
                with self.assertRaises(stc.AuditIntegrityError):
                    engine.generate("sim_user_1", 50_000, human_approved=True, approved_by="Mitch", tx_id="TX-G3")
                self.assertEqual(self.state(engine), before)

    def test_tampered_caps_block_serialization_and_write_no_file(self):
        for changes in self.TAMPERS:
            with self.subTest(**changes):
                engine = self.tampered(changes)
                with self.assertRaises(stc.AuditIntegrityError):
                    engine.to_dict()
                with self.assertRaises(stc.AuditIntegrityError):
                    engine.save_json(self.path)
                with self.assertRaises(stc.AuditIntegrityError):
                    engine.clone()
                self.assertEqual(os.listdir(self.tmp.name), [])

    def test_tampered_caps_fail_verification(self):
        for changes in self.TAMPERS:
            with self.subTest(**changes):
                engine = self.tampered(changes)
                with self.assertRaises(stc.AuditIntegrityError) as ctx:
                    engine.verify_audit_log()
                self.assertIn("caps", str(ctx.exception))

    def test_raised_generation_cap_cannot_create_oversized_record(self):
        engine = self.engine.clone()
        engine._max_generation_stc = 100_000
        with self.assertRaises(stc.AuditIntegrityError):
            engine.generate("sim_user_1", 20_000, human_approved=True, approved_by="Mitch", tx_id="TX-BIG")
        self.assertEqual(engine.total_supply_nu(), 100_000)

    def test_untampered_engine_still_works(self):
        self.engine.generate("sim_user_2", 5, human_approved=True, approved_by="Mitch", tx_id="TX-G2")
        self.assertTrue(self.engine.verify_audit_log()["ok"])
        self.engine.save_json(self.path)
        self.assertEqual(os.listdir(self.tmp.name), ["ledger.json"])
        self.assertEqual(stc.CreditGenerator.load_json(self.path).records, self.engine.records)


# ========================================================
# SHAI REVIEW FIX (v6): valid-range private cap tampering
# ========================================================


class ConfiguredCapTamperV6Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ledger.json"

    def fresh(self):
        engine = stc.CreditGenerator(max_generation_stc=100, max_total_supply_stc=500)
        ok = dict(human_approved=True, approved_by="Mitch")
        engine.generate("sim_user_1", 100, tx_id="TX-GEN-0001", **ok)
        engine.generate("sim_user_2", 50, tx_id="TX-GEN-0002", **ok)
        return engine

    def state(self, engine):
        return (tuple(engine._records), dict(engine._balances_nu), set(engine._tx_ids))

    def assert_all_operations_rejected(self, changes):
        for name, value in changes.items():
            pass
        # generate 101, generate 50, distribute, verify, to_dict, save_json, clone
        ops = {
            "generate 101": lambda e: e.generate("sim_user_3", 101, human_approved=True, approved_by="Mitch", tx_id="TX-A"),
            "generate 50": lambda e: e.generate("sim_user_3", 50, human_approved=True, approved_by="Mitch", tx_id="TX-B"),
            "distribute": lambda e: e.distribute("sim_user_1", "sim_user_2", 10, human_approved=True,
                                                 approved_by="Mitch", tx_id="TX-C"),
            "verify_audit_log": lambda e: e.verify_audit_log(),
            "to_dict": lambda e: e.to_dict(),
            "save_json": lambda e: e.save_json(self.path),
            "clone": lambda e: e.clone(),
        }
        for label, op in ops.items():
            with self.subTest(op=label, **changes):
                engine = self.fresh()
                for n, v in changes.items():
                    setattr(engine, n, v)
                before = self.state(engine)
                with self.assertRaises(stc.AuditIntegrityError):
                    op(engine)
                self.assertEqual(self.state(engine), before)
                self.assertEqual(os.listdir(self.tmp.name), [])

    def test_raise_generation_cap_within_global_range(self):
        self.assert_all_operations_rejected({"_max_generation_stc": 101})

    def test_raise_total_cap_within_global_range(self):
        self.assert_all_operations_rejected({"_max_total_supply_stc": 501})

    def test_lower_generation_cap_within_valid_range(self):
        self.assert_all_operations_rejected({"_max_generation_stc": 99})

    def test_lower_total_cap_within_valid_range(self):
        self.assert_all_operations_rejected({"_max_total_supply_stc": 499})

    def test_distribute_rejects_out_of_range_or_wrong_type_caps(self):
        cases = (
            {"_max_generation_stc": 100_000},
            {"_max_total_supply_stc": 10_000_000},
            {"_max_generation_stc": 0},
            {"_max_generation_stc": True},
            {"_max_generation_stc": "100"},
            {"_max_total_supply_stc": None},
            {"_max_generation_stc": 500, "_max_total_supply_stc": 100},
        )
        for changes in cases:
            with self.subTest(**changes):
                engine = self.fresh()
                for n, v in changes.items():
                    setattr(engine, n, v)
                before = self.state(engine)
                with self.assertRaises(stc.AuditIntegrityError):
                    engine.distribute("sim_user_1", "sim_user_2", 10, human_approved=True,
                                      approved_by="Mitch", tx_id="TX-C")
                self.assertEqual(self.state(engine), before)

    def test_configured_caps_record_tampering_detected(self):
        mangled = "_CreditGenerator__configured_caps"
        cases = (
            None,
            (100, 500),
            stc._CapConfig(101, 500),
            stc._CapConfig(100, 501),
            stc._CapConfig("100", 500),
        )
        for replacement in cases:
            with self.subTest(replacement=replacement):
                engine = self.fresh()
                setattr(engine, mangled, replacement)
                before = self.state(engine)
                for op in (lambda e: e.verify_audit_log(),
                           lambda e: e.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="X"),
                           lambda e: e.distribute("sim_user_1", "sim_user_2", 1, human_approved=True,
                                                  approved_by="Mitch", tx_id="Y"),
                           lambda e: e.to_dict(),
                           lambda e: e.clone()):
                    with self.assertRaises(stc.AuditIntegrityError):
                        op(engine)
                self.assertEqual(self.state(engine), before)
        engine = self.fresh()
        delattr(engine, mangled)
        with self.assertRaises(stc.AuditIntegrityError):
            engine.verify_audit_log()

    def test_configured_caps_are_frozen(self):
        engine = self.fresh()
        configured = getattr(engine, "_CreditGenerator__configured_caps")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            configured.max_generation_stc = 101

    def test_loaded_and_cloned_engines_keep_configured_caps(self):
        engine = self.fresh()
        clone = engine.clone()
        self.assertEqual(getattr(clone, "_CreditGenerator__configured_caps"), stc._CapConfig(100, 500))
        engine.save_json(self.path)
        loaded = stc.CreditGenerator.load_json(self.path)
        self.assertEqual(getattr(loaded, "_CreditGenerator__configured_caps"), stc._CapConfig(100, 500))
        loaded._max_generation_stc = 101
        with self.assertRaises(stc.AuditIntegrityError):
            loaded.verify_audit_log()

    def test_untampered_lowered_caps_still_work(self):
        engine = self.fresh()
        engine.distribute("sim_user_1", "sim_user_2", 10, human_approved=True, approved_by="Mitch", tx_id="TX-D")
        with self.assertRaises(stc.SupplyCapExceededError):
            engine.generate("sim_user_3", 101, human_approved=True, approved_by="Mitch", tx_id="TX-E")
        self.assertTrue(engine.verify_audit_log()["ok"])


# ========================================================
# SHAI REVIEW FIX (v7): refuse to mutate a corrupted ledger
# ========================================================


class CorruptedStateV7Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def fresh(self, **caps):
        engine = stc.CreditGenerator(**caps)
        ok = dict(human_approved=True, approved_by="Mitch")
        engine.generate("sim_user_1", 100, tx_id="TX-001", **ok)
        engine.distribute("sim_user_1", "sim_user_2", 40, tx_id="TX-D01", **ok)
        return engine

    def state(self, engine):
        def snap(value):
            if isinstance(value, dict):
                return ("dict", dict(value))
            if isinstance(value, (list, tuple, set, frozenset)):
                return (type(value).__name__, list(value))
            return ("other", value)
        return (snap(engine._records), snap(engine._balances_nu), snap(engine._tx_ids))

    def assert_both_rejected(self, mutate):
        for op_name in ("generate", "distribute"):
            with self.subTest(op=op_name):
                engine = self.fresh()
                mutate(engine)
                before = self.state(engine)
                with self.assertRaises(stc.AuditIntegrityError):
                    if op_name == "generate":
                        engine.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="TX-NEW")
                    else:
                        engine.distribute("sim_user_1", "sim_user_2", 1, human_approved=True,
                                          approved_by="Mitch", tx_id="TX-NEW")
                self.assertEqual(self.state(engine), before)
                self.assertNotIn("TX-NEW", engine._tx_ids)

    def test_shai_reproduction_zeroed_balance_blocks_generation(self):
        engine = stc.CreditGenerator(max_generation_stc=100, max_total_supply_stc=100)
        engine.generate("sim_user_1", 100, human_approved=True, approved_by="Mitch", tx_id="TX-001")
        engine._balances_nu["sim_user_1"] = 0
        with self.assertRaises(stc.AuditIntegrityError):
            engine.generate("sim_user_2", 1, human_approved=True, approved_by="Mitch", tx_id="TX-002")
        self.assertEqual(len(engine._records), 1)
        self.assertEqual(engine._balances_nu, {"sim_user_1": 0})
        self.assertNotIn("TX-002", engine._tx_ids)

    def test_corrupted_balances_rejected(self):
        mutations = {
            "inflated": lambda e: e._balances_nu.__setitem__("sim_user_1", 10**9),
            "zeroed": lambda e: e._balances_nu.__setitem__("sim_user_1", 0),
            "phantom": lambda e: e._balances_nu.__setitem__("ghost", 5_000),
            "removed": lambda e: e._balances_nu.pop("sim_user_2"),
            "negative": lambda e: e._balances_nu.__setitem__("sim_user_2", -1),
            "wrong type": lambda e: e._balances_nu.__setitem__("sim_user_2", "40000"),
            "not a dict": lambda e: setattr(e, "_balances_nu", []),
        }
        for name, mutate in mutations.items():
            with self.subTest(mutation=name):
                self.assert_both_rejected(mutate)

    def test_corrupted_records_rejected(self):
        mutations = {
            "tampered hash": lambda e: e._records.__setitem__(
                1, dataclasses.replace(e._records[1], record_hash="f" * 64)),
            "altered amount": lambda e: e._records.__setitem__(
                1, dataclasses.replace(e._records[1], amount_stc=41, amount_nu=41_000)),
            "deleted": lambda e: e._records.pop(1),
            "reordered": lambda e: e._records.reverse(),
            "not a record": lambda e: e._records.__setitem__(0, None),
            "not a list": lambda e: setattr(e, "_records", None),
        }
        for name, mutate in mutations.items():
            with self.subTest(mutation=name):
                self.assert_both_rejected(mutate)

    def test_corrupted_tx_index_rejected(self):
        mutations = {
            "missing": lambda e: e._tx_ids.discard("TX-001"),
            "extra": lambda e: e._tx_ids.add("TX-BOGUS"),
            "non-text": lambda e: e._tx_ids.add(5),
            "not a set": lambda e: setattr(e, "_tx_ids", ["TX-001", "TX-D01"]),
        }
        for name, mutate in mutations.items():
            with self.subTest(mutation=name):
                self.assert_both_rejected(mutate)

    def test_valid_engine_keeps_existing_error_order(self):
        engine = self.fresh()
        with self.assertRaises(stc.DuplicateTransactionError):
            engine.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="TX-001")
        with self.assertRaises(stc.UnauthorizedGenerationError):
            engine.generate("sim_user_3", 1, human_approved=False, approved_by="Mitch", tx_id="TX-NEW")
        with self.assertRaises(stc.InsufficientBalanceError):
            engine.distribute("sim_user_2", "sim_user_1", 1000, human_approved=True,
                              approved_by="Mitch", tx_id="TX-NEW")
        engine.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="TX-NEW")
        self.assertTrue(engine.verify_audit_log()["ok"])

    def test_cap_config_docstring_does_not_claim_absolute_immutability(self):
        doc = stc._CapConfig.__doc__
        self.assertIn("object.__setattr__", doc)
        self.assertIn("same Python", doc)


# ========================================================
# PLUTO REVIEW FIX (v8): exact container types
# ========================================================


class _ListSub(list):
    pass


class _SetSub(set):
    pass


class _DictSub(dict):
    pass


class ExactContainerTypesV8Tests(unittest.TestCase):
    SWAPS = {
        "tx_ids frozenset": lambda e: setattr(e, "_tx_ids", frozenset(e._tx_ids)),
        "tx_ids set subclass": lambda e: setattr(e, "_tx_ids", _SetSub(e._tx_ids)),
        "records tuple": lambda e: setattr(e, "_records", tuple(e._records)),
        "records list subclass": lambda e: setattr(e, "_records", _ListSub(e._records)),
        "balances dict subclass": lambda e: setattr(e, "_balances_nu", _DictSub(e._balances_nu)),
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ledger.json"

    def fresh(self):
        engine = stc.CreditGenerator()
        ok = dict(human_approved=True, approved_by="Mitch")
        engine.generate("sim_user_1", 100, tx_id="TX-GEN-0001", **ok)
        engine.distribute("sim_user_1", "sim_user_2", 40, tx_id="TX-DIST-0001", **ok)
        return engine

    def state(self, engine):
        def snap(v):
            items = sorted(v.items()) if isinstance(v, dict) else list(v)
            return (type(v).__name__, items)
        return (snap(engine._records), snap(engine._balances_nu), snap(engine._tx_ids))

    def test_container_swaps_rejected_everywhere_without_state_change(self):
        ops = {
            "verify_audit_log": lambda e: e.verify_audit_log(),
            "generate": lambda e: e.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="TX-NEW"),
            "distribute": lambda e: e.distribute("sim_user_1", "sim_user_2", 1, human_approved=True,
                                                 approved_by="Mitch", tx_id="TX-NEW"),
            "to_dict": lambda e: e.to_dict(),
            "save_json": lambda e: e.save_json(self.path),
            "clone": lambda e: e.clone(),
        }
        for swap_name, swap in self.SWAPS.items():
            for op_name, op in ops.items():
                with self.subTest(swap=swap_name, op=op_name):
                    engine = self.fresh()
                    swap(engine)
                    before = self.state(engine)
                    with self.assertRaises(stc.AuditIntegrityError):
                        op(engine)
                    self.assertEqual(self.state(engine), before)
                    self.assertEqual(os.listdir(self.tmp.name), [])

    def test_plain_containers_still_accepted(self):
        engine = self.fresh()
        self.assertIs(type(engine._records), list)
        self.assertIs(type(engine._tx_ids), set)
        self.assertIs(type(engine._balances_nu), dict)
        self.assertTrue(engine.verify_audit_log()["ok"])
        engine.save_json(self.path)
        loaded = stc.CreditGenerator.load_json(self.path)
        self.assertIs(type(loaded._records), list)
        self.assertIs(type(loaded._tx_ids), set)
        self.assertIs(type(loaded._balances_nu), dict)
        loaded.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="TX-NEW")
        self.assertTrue(loaded.verify_audit_log()["ok"])


# ========================================================
# SHAI REVIEW FIX (v9): exact record and field types
# ========================================================


class _StrSub(str):
    pass


class _IntSub(int):
    pass


class ExactRecordTypesV9Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ledger.json"

    def fresh(self):
        engine = stc.CreditGenerator()
        ok = dict(human_approved=True, approved_by="Mitch")
        engine.generate("sim_user_1", 100, tx_id="TX-GEN-0001", **ok)
        engine.distribute("sim_user_1", "sim_user_2", 40, tx_id="TX-DIST-0001", **ok)
        return engine

    def state(self, engine):
        return (tuple(engine._records), dict(engine._balances_nu), set(engine._tx_ids))

    def assert_rejected_everywhere(self, mutate):
        ops = {
            "verify_audit_log": lambda e: e.verify_audit_log(),
            "generate": lambda e: e.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="TX-NEW"),
            "distribute": lambda e: e.distribute("sim_user_1", "sim_user_2", 1, human_approved=True,
                                                 approved_by="Mitch", tx_id="TX-NEW"),
            "to_dict": lambda e: e.to_dict(),
            "save_json": lambda e: e.save_json(self.path),
            "clone": lambda e: e.clone(),
        }
        for op_name, op in ops.items():
            with self.subTest(op=op_name):
                engine = self.fresh()
                mutate(engine)
                before = self.state(engine)
                with self.assertRaises(stc.AuditIntegrityError):
                    op(engine)
                self.assertEqual(self.state(engine), before)
                self.assertEqual(os.listdir(self.tmp.name), [])

    def forged(self, engine):
        class ForgedRecord(stc.TransactionRecord):
            def compute_hash(self):
                return self.record_hash

        original = engine._records[0]
        # Alter the GENERATE amount from 100 to 150 STC but keep the stored hash.
        forged = ForgedRecord(**{**dataclasses.asdict(original), "amount_stc": 150, "amount_nu": 150_000})
        engine._records[0] = forged
        # Make balances match the altered record: sim_user_1 had 60 STC, now 110 STC.
        engine._balances_nu["sim_user_1"] = 110_000

    def test_shai_forged_record_subclass_rejected(self):
        engine = self.fresh()
        self.forged(engine)
        self.assertIsInstance(engine._records[0], stc.TransactionRecord)
        self.assertIsNot(type(engine._records[0]), stc.TransactionRecord)
        with self.assertRaises(stc.AuditIntegrityError) as ctx:
            engine.verify_audit_log()
        self.assertIn("not an exact TransactionRecord", str(ctx.exception))
        self.assert_rejected_everywhere(self.forged)

    def test_str_subclass_record_fields_rejected(self):
        for field in ("tx_id", "action", "recipient", "sender", "approved_by", "reason",
                      "timestamp_utc", "prev_hash", "record_hash"):
            index = 1 if field == "sender" else 0
            def mutate(engine, field=field, index=index):
                rec = engine._records[index]
                engine._records[index] = dataclasses.replace(rec, **{field: _StrSub(getattr(rec, field))})
            with self.subTest(field=field):
                self.assert_rejected_everywhere(mutate)

    def test_int_subclass_amounts_and_balances_rejected(self):
        for field in ("amount_stc", "amount_nu"):
            def mutate(engine, field=field):
                rec = engine._records[0]
                engine._records[index_zero] = dataclasses.replace(rec, **{field: _IntSub(getattr(rec, field))})
            index_zero = 0
            with self.subTest(field=field):
                self.assert_rejected_everywhere(mutate)

        def balance_sub(engine):
            engine._balances_nu["sim_user_1"] = _IntSub(engine._balances_nu["sim_user_1"])
        self.assert_rejected_everywhere(balance_sub)

    def test_int_subclass_caps_rejected(self):
        for attr in ("_max_generation_stc", "_max_total_supply_stc"):
            def mutate(engine, attr=attr):
                setattr(engine, attr, _IntSub(getattr(engine, attr)))
            with self.subTest(attr=attr):
                self.assert_rejected_everywhere(mutate)
        with self.assertRaises(ValueError):
            stc.CreditGenerator(max_generation_stc=_IntSub(100))
        with self.assertRaises(stc.InvalidAmountError):
            stc.stc_to_nu(_IntSub(5))

    def test_str_subclass_inputs_rejected_by_operations(self):
        engine = self.fresh()
        before = self.state(engine)
        with self.assertRaises(stc.STCError):
            engine.generate(_StrSub("sim_user_3"), 1, human_approved=True, approved_by="Mitch", tx_id="TX-NEW")
        with self.assertRaises(stc.UnauthorizedGenerationError):
            engine.generate("sim_user_3", 1, human_approved=True, approved_by=_StrSub("Mitch"), tx_id="TX-NEW")
        with self.assertRaises(stc.STCError):
            engine.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="TX-NEW",
                            reason=_StrSub("r"))
        self.assertEqual(self.state(engine), before)

    def test_plain_types_still_verify(self):
        engine = self.fresh()
        self.assertTrue(engine.verify_audit_log()["ok"])
        self.assertTrue(engine.clone().verify_audit_log()["ok"])


# ========================================================
# SHAI REVIEW FIX (v10): hard ceilings independent of module globals
# ========================================================

@contextlib.contextmanager
def mutated_globals(**values):
    saved = {name: getattr(stc, name) for name in values}
    try:
        for name, value in values.items():
            setattr(stc, name, value)
        yield
    finally:
        for name, value in saved.items():
            setattr(stc, name, value)


INFLATED = dict(MAX_GENERATION_STC=1_000_000, MAX_TOTAL_SUPPLY_STC=2_000_000)


class ImmutableHardCeilingsV10Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ledger.json"

    def fresh(self):
        engine = stc.CreditGenerator()
        ok = dict(human_approved=True, approved_by="Mitch")
        engine.generate("sim_user_1", 100, tx_id="TX-GEN-0001", **ok)
        engine.distribute("sim_user_1", "sim_user_2", 40, tx_id="TX-DIST-0001", **ok)
        return engine

    def state(self, engine):
        return (tuple(engine._records), dict(engine._balances_nu), set(engine._tx_ids),
                engine._max_generation_stc, engine._max_total_supply_stc)

    def test_public_constants_still_defined(self):
        self.assertEqual(stc.MAX_GENERATION_STC, 10_000)
        self.assertEqual(stc.MAX_TOTAL_SUPPLY_STC, 1_000_000)
        self.assertEqual(stc.CreditGenerator.__init__.__defaults__, (10_000, 1_000_000))

    def test_inflated_constructor_rejected_while_globals_mutated(self):
        with mutated_globals(**INFLATED):
            with self.assertRaises(ValueError):
                stc.CreditGenerator(max_generation_stc=1_000_000, max_total_supply_stc=2_000_000)
            with self.assertRaises(ValueError):
                stc.CreditGenerator(max_generation_stc=10_001, max_total_supply_stc=1_000_001)
            default = stc.CreditGenerator()
            self.assertEqual((default.max_generation_stc, default.max_total_supply_stc), (10_000, 1_000_000))
        self.assertEqual((stc.MAX_GENERATION_STC, stc.MAX_TOTAL_SUPPLY_STC), (10_000, 1_000_000))

    def test_inflated_snapshots_rejected_while_globals_mutated(self):
        engine = self.fresh()
        snapshot = engine.to_dict()
        engine.save_json(self.path)
        inflated = dict(snapshot, max_generation_stc=1_000_000, max_total_supply_stc=2_000_000)
        inflated_path = Path(self.tmp.name) / "inflated.json"
        inflated_path.write_text(json.dumps(inflated), encoding="utf-8")
        with mutated_globals(**INFLATED):
            with self.assertRaises(stc.AuditIntegrityError):
                stc.CreditGenerator.from_dict(inflated)
            with self.assertRaises(stc.AuditIntegrityError):
                stc.CreditGenerator.load_json(inflated_path)
            # A legitimate snapshot still loads, with the default ceilings intact.
            loaded = stc.CreditGenerator.load_json(self.path)
            self.assertEqual((loaded.max_generation_stc, loaded.max_total_supply_stc), (10_000, 1_000_000))
            self.assertTrue(loaded.verify_audit_log()["ok"])

    def test_existing_engine_fails_closed_while_globals_mutated(self):
        engine = self.fresh()
        # Inflate the stored caps on the live engine (both private caps and the configured copy).
        engine._max_generation_stc = 1_000_000
        engine._max_total_supply_stc = 2_000_000
        engine._CreditGenerator__configured_caps = stc._CapConfig(1_000_000, 2_000_000)
        before = self.state(engine)
        with mutated_globals(**INFLATED):
            for op_name, op in {
                "verify_audit_log": lambda: engine.verify_audit_log(),
                "generate": lambda: engine.generate("sim_user_3", 20_000, human_approved=True,
                                                    approved_by="Mitch", tx_id="TX-BIG"),
                "distribute": lambda: engine.distribute("sim_user_1", "sim_user_2", 1, human_approved=True,
                                                        approved_by="Mitch", tx_id="TX-NEW"),
                "to_dict": lambda: engine.to_dict(),
                "save_json": lambda: engine.save_json(self.path),
                "clone": lambda: engine.clone(),
            }.items():
                with self.subTest(op=op_name):
                    with self.assertRaises(stc.AuditIntegrityError):
                        op()
                    self.assertEqual(self.state(engine), before)
            self.assertEqual(os.listdir(self.tmp.name), [])

    def test_uninflated_engine_still_enforces_ceilings_while_globals_mutated(self):
        engine = self.fresh()
        before = self.state(engine)
        with mutated_globals(**INFLATED):
            self.assertTrue(engine.verify_audit_log()["ok"])
            with self.assertRaises(stc.SupplyCapExceededError):
                engine.generate("sim_user_3", 10_001, human_approved=True, approved_by="Mitch", tx_id="TX-BIG")
            self.assertEqual(self.state(engine), before)

    def test_other_integrity_constants_mutation_does_not_change_behaviour(self):
        engine = self.fresh()
        snapshot = engine.to_dict()
        with mutated_globals(UNITS_PER_CREDIT=1, GENESIS_HASH="f" * 64, SCHEMA_VERSION=99,
                             ACTION_GENERATE="MINT", ACTION_DISTRIBUTE="MOVE",
                             PROJECT_NAME="OTHER", TOKEN_NAME="Other"):
            self.assertEqual(stc.stc_to_nu(2), 2000)
            self.assertEqual(stc.format_nu_as_stc(1500), "1.500 STC")
            self.assertTrue(engine.verify_audit_log()["ok"])
            rec = engine.generate("sim_user_3", 1, human_approved=True, approved_by="Mitch", tx_id="TX-U")
            self.assertEqual((rec.action, rec.amount_nu), ("GENERATE", 1000))
            rec = engine.distribute("sim_user_1", "sim_user_3", 1, human_approved=True,
                                    approved_by="Mitch", tx_id="TX-D")
            self.assertEqual((rec.action, rec.amount_nu), ("DISTRIBUTE", 1000))
            new = stc.CreditGenerator()
            first = new.generate("a", 1, human_approved=True, approved_by="Mitch", tx_id="TX-G")
            self.assertEqual(first.prev_hash, "0" * 64)
            self.assertTrue(new.verify_audit_log()["ok"])
            self.assertEqual(engine.to_dict()["schema_version"], 1)
            self.assertEqual(engine.to_dict()["units_per_credit"], 1000)
            self.assertEqual(engine.to_dict()["project_name"], "SYNTH_SHAI")
            self.assertTrue(stc.CreditGenerator.from_dict(snapshot).verify_audit_log()["ok"])
            with self.assertRaises(stc.SnapshotFormatError):
                stc.CreditGenerator.from_dict(dict(snapshot, schema_version=99))
            with self.assertRaises(stc.SnapshotFormatError):
                stc.CreditGenerator.from_dict(dict(snapshot, units_per_credit=1))

    def test_defaults_and_lower_caps_work_after_restore(self):
        with mutated_globals(**INFLATED):
            pass
        self.assertEqual((stc.MAX_GENERATION_STC, stc.MAX_TOTAL_SUPPLY_STC), (10_000, 1_000_000))
        default = stc.CreditGenerator()
        self.assertEqual((default.max_generation_stc, default.max_total_supply_stc), (10_000, 1_000_000))
        lower = stc.CreditGenerator(max_generation_stc=500, max_total_supply_stc=900)
        lower.generate("sim_user_1", 500, human_approved=True, approved_by="Mitch", tx_id="TX-L")
        self.assertTrue(lower.verify_audit_log()["ok"])
        self.assertEqual(stc.CreditGenerator.from_dict(lower.to_dict()).max_total_supply_stc, 900)
        with self.assertRaises(ValueError):
            stc.CreditGenerator(max_generation_stc=10_001)


if __name__ == "__main__":
    unittest.main()
