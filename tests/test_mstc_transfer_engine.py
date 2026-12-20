"""Tests for MSTC-001 (Multi-Mode Synth Token Credit Share - Atomic Transfer Engine).

Simulation only. 144 HOLD preserved. Standard library only.
"""

import dataclasses
import hashlib
import hmac
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

import mstc_transfer_engine as m
import synth_token_credit as stc


ENROL_SECRET = b"test enrolment secret 0123456789"
AUTHORITY = m.ApprovalAuthority(enrolment_secret=ENROL_SECRET)


def enrol(authority, operator_id, secret=ENROL_SECRET):
    return authority.register_operator(
        operator_id, m.ApprovalAuthority.sign_operator_enrolment(secret, operator_id))


enrol(AUTHORITY, "Mitch")


def baseline(**kw):
    kw.setdefault("approval_authority", AUTHORITY)
    return m.MSTCTransferEngine.from_v10_baseline(**kw)


def approve(tx, decision, authority=None):
    return (AUTHORITY if authority is None else authority).issue_approval("Mitch", tx, decision)


def sign(e, signer, tx, mode, s, r, amt):
    return e.sign(signer, tx, mode, s, r, amt)


def online(e, s, r, amt, tx, auth="auto"):
    if auth == "auto":
        auth = e.sign(s, tx, "ONLINE", s, r, amt)
    return e.transfer_online(s, r, amt, tx_id=tx, auth_token=auth)


def alloc(e, a, amt, tx):
    return e.allocate_offline_allowance(a, amt, tx_id=tx, auth_token=e.sign(a, tx, "ALLOWANCE_ALLOCATE", a, "", amt))


def offline(e, s, r, amt, tx, device=None):
    if device is None:
        return e.submit_offline_transfer(s, r, amt, tx_id=tx, auth_token=e.sign(s, tx, "OFFLINE", s, r, amt))
    if (s, device) not in e._devices:
        e.register_device(s, device, f"test device secret for {s}/{device}")
    return e.record_device_offline_transfer(
        s, r, amt, tx_id=tx, auth_token=e.sign(s, tx, "OFFLINE_DEVICE", s, r, amt, device_id=device),
        device_id=device, device_auth_token=e.sign_device(s, device, tx, s, r, amt))


def state(e):
    """Everything a rejected operation must leave unchanged."""
    return (
        e.all_balances_nu(), e.records, dict(e._allowances_nu), e.pending_offline(), e.quarantined(),
        set(e._tx_ids), e.total_supply_nu(), e._seeded_nu,
    )


class EvilInt(int):
    pass


class EvilStr(str):
    pass


class EvilDict(dict):
    pass


class EvilList(list):
    pass


class EvilSet(set):
    pass


class MSTCBase(unittest.TestCase):
    def setUp(self):
        self.e = baseline()

    def assertRejectedUnchanged(self, error, func, engine=None):
        engine = self.e if engine is None else engine
        before = state(engine)
        with self.assertRaises(error):
            func()
        self.assertEqual(state(engine), before)


# ----------------------------------------------------------------------
# MSTC-001 specification tests T01-T14
# ----------------------------------------------------------------------

class SpecT01ValidTransfer(MSTCBase):
    def test_t01_valid_transfer_of_10(self):
        e = self.e
        s_before, r_before = e.get_balance_nu("sim_user_1"), e.get_balance_nu("sim_user_2")
        supply_before = e.total_supply_nu()
        rec = e.share_credit("sim_user_1", "sim_user_2", 10, tx_id="T01",
                             auth_token=sign(e, "sim_user_1", "T01", "ONLINE", "sim_user_1", "sim_user_2", 10))
        s_after, r_after = e.get_balance_nu("sim_user_1"), e.get_balance_nu("sim_user_2")
        self.assertEqual(supply_before, e.total_supply_nu())            # S_before == S_after
        self.assertEqual(s_before + r_before, s_after + r_after)        # B_sender + B_receiver constant
        self.assertEqual(s_before - s_after, r_after - r_before)        # D_sender == C_receiver
        self.assertEqual(s_before - s_after, 10_000)
        self.assertEqual((s_after, r_after), (25_000, 50_000))
        self.assertEqual(e.get_balance_nu("sim_user_3"), 25_000)
        self.assertEqual(rec.action, "TRANSFER_ONLINE")
        self.assertIn("T01", e._tx_ids)
        self.assertTrue(e.verify_audit_log()["ok"])


class SpecT02toT08Rejections(MSTCBase):
    def test_t02_zero_amount_rejected(self):
        self.assertRejectedUnchanged(m.InvalidAmountError,
                                     lambda: self.e.transfer_online("sim_user_1", "sim_user_2", 0,
                                                                    tx_id="T02", auth_token="0" * 64))

    def test_t03_negative_amount_rejected(self):
        for amt in (-1, -10, -10_000):
            self.assertRejectedUnchanged(m.InvalidAmountError,
                                         lambda: self.e.transfer_online("sim_user_1", "sim_user_2", amt,
                                                                        tx_id="T03", auth_token="0" * 64))

    def test_t04_boolean_amount_rejected(self):
        for amt in (True, False):
            self.assertRejectedUnchanged(m.InvalidAmountError,
                                         lambda: self.e.transfer_online("sim_user_1", "sim_user_2", amt,
                                                                        tx_id="T04", auth_token="0" * 64))

    def test_t04_float_and_str_amount_rejected(self):
        for amt in (10.0, "10", None, 10 + 0j):
            self.assertRejectedUnchanged(m.InvalidAmountError,
                                         lambda: self.e.transfer_online("sim_user_1", "sim_user_2", amt,
                                                                        tx_id="T04b", auth_token="0" * 64))

    def test_t05_insufficient_balance_rejected(self):
        self.assertRejectedUnchanged(m.InsufficientBalanceError, lambda: online(self.e, "sim_user_1", "sim_user_2", 36, "T05"))
        # exactly the balance is allowed (boundary)
        online(self.e, "sim_user_1", "sim_user_2", 35, "T05-ok")
        self.assertEqual(self.e.get_balance_nu("sim_user_1"), 0)

    def test_t06_sender_equals_receiver_rejected(self):
        self.assertRejectedUnchanged(m.InvalidRecipientError, lambda: online(self.e, "sim_user_1", "sim_user_1", 5, "T06"))

    def test_t07_invalid_authentication_rejected(self):
        e = self.e
        good = sign(e, "sim_user_1", "T07", "ONLINE", "sim_user_1", "sim_user_2", 5)
        wrong_signer = sign(e, "sim_user_2", "T07", "ONLINE", "sim_user_1", "sim_user_2", 5)
        other_amount = sign(e, "sim_user_1", "T07", "ONLINE", "sim_user_1", "sim_user_2", 6)
        other_receiver = sign(e, "sim_user_1", "T07", "ONLINE", "sim_user_1", "sim_user_3", 5)
        offline_mode = sign(e, "sim_user_1", "T07", "OFFLINE", "sim_user_1", "sim_user_2", 5)
        for bad in (None, b"0" * 64, 123, True, "", "zz", "0" * 64, good.upper(), good[:-1],
                    wrong_signer, other_amount, other_receiver, offline_mode):
            self.assertRejectedUnchanged(
                m.AuthenticationError,
                lambda: e.transfer_online("sim_user_1", "sim_user_2", 5, tx_id="T07", auth_token=bad))
        # the correct token still works afterwards
        online(e, "sim_user_1", "sim_user_2", 5, "T07")

    def test_t07_str_subclass_token_rejected(self):
        e = self.e
        good = sign(e, "sim_user_1", "T07s", "ONLINE", "sim_user_1", "sim_user_2", 5)
        self.assertRejectedUnchanged(
            m.AuthenticationError,
            lambda: e.transfer_online("sim_user_1", "sim_user_2", 5, tx_id="T07s", auth_token=EvilStr(good)))

    def test_t08_duplicate_transaction_id_rejected(self):
        online(self.e, "sim_user_1", "sim_user_2", 5, "T08")
        self.assertRejectedUnchanged(m.DuplicateTransactionError,
                                     lambda: online(self.e, "sim_user_1", "sim_user_2", 5, "T08"))
        self.assertRejectedUnchanged(m.DuplicateTransactionError,
                                     lambda: online(self.e, "sim_user_2", "sim_user_3", 1, "T08"))
        # seed tx ids are reserved too
        self.assertRejectedUnchanged(m.DuplicateTransactionError,
                                     lambda: online(self.e, "sim_user_2", "sim_user_3", 1, "MSTC-SEED-sim_user_1"))


class SpecT09CrashRollback(MSTCBase):
    def test_t09_crash_after_debit_full_rollback(self):
        e = self.e
        before = state(e)

        def crash():
            # at this moment the debit has happened
            self.assertEqual(e._balances_nu["sim_user_1"], 30_000)
            raise m.SimulatedCrashError("simulated crash after debit")

        e.set_fault_hook_for_tests(crash)
        with self.assertRaises(m.SimulatedCrashError):
            online(e, "sim_user_1", "sim_user_2", 5, "T09")
        self.assertEqual(state(e), before)
        self.assertNotIn("T09", e._tx_ids)
        e.set_fault_hook_for_tests(None)
        online(e, "sim_user_1", "sim_user_2", 5, "T09")  # same tx_id usable again: nothing was recorded
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_t09_arbitrary_exception_and_base_exception_roll_back(self):
        for exc in (RuntimeError("boom"), KeyboardInterrupt(), MemoryError()):
            e = baseline()
            before = state(e)

            def crash(exc=exc):
                raise exc

            e.set_fault_hook_for_tests(crash)
            with self.assertRaises(type(exc)):
                online(e, "sim_user_1", "sim_user_2", 5, "T09x")
            self.assertEqual(state(e), before)

    def test_t09_fault_hook_must_be_callable(self):
        with self.assertRaises(m.MSTCError):
            self.e.set_fault_hook_for_tests("nope")


class SpecT10Concurrency(unittest.TestCase):
    def test_t10_two_simultaneous_transfers_no_overspending(self):
        for _round in range(25):
            e = baseline()
            barrier = threading.Barrier(2)
            outcomes = []
            lock = threading.Lock()

            def worker(tx):
                auth = sign(e, "sim_user_1", tx, "ONLINE", "sim_user_1", "sim_user_2", 21)  # 60% of 35 STC
                barrier.wait()
                try:
                    e.transfer_online("sim_user_1", "sim_user_2", 21, tx_id=tx, auth_token=auth)
                    result = "ok"
                except m.InsufficientBalanceError:
                    result = "rejected"
                with lock:
                    outcomes.append(result)

            threads = [threading.Thread(target=worker, args=(f"RACE-{n}",)) for n in (1, 2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=30)
            self.assertEqual(sorted(outcomes), ["ok", "rejected"])
            self.assertEqual(e.get_balance_nu("sim_user_1"), 14_000)
            self.assertEqual(e.get_balance_nu("sim_user_2"), 61_000)
            self.assertEqual(e.total_supply_nu(), 100_000)
            self.assertTrue(e.verify_audit_log()["ok"])

    def test_t10_many_threads_never_overspend(self):
        e = baseline()  # sim_user_2 has 40 STC
        n = 10
        barrier = threading.Barrier(n)
        ok = []

        def worker(i):
            tx = f"MANY-{i}"
            auth = sign(e, "sim_user_2", tx, "ONLINE", "sim_user_2", "sim_user_3", 7)
            barrier.wait()
            try:
                e.transfer_online("sim_user_2", "sim_user_3", 7, tx_id=tx, auth_token=auth)
                ok.append(tx)
            except m.InsufficientBalanceError:
                pass

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(len(ok), 5)  # 5 * 7 = 35 <= 40; 6 * 7 = 42 > 40
        self.assertEqual(e.get_balance_nu("sim_user_2"), 5_000)
        self.assertEqual(e.total_supply_nu(), 100_000)
        self.assertTrue(e.verify_audit_log()["ok"])


class SpecT11toT13Offline(MSTCBase):
    def setUp(self):
        super().setUp()
        alloc(self.e, "sim_user_1", 10, "ALLOC-1")

    def test_allowance_reserves_online_spending(self):
        e = self.e
        self.assertEqual(e.get_allowance_nu("sim_user_1"), 10_000)
        self.assertEqual(e.get_available_nu("sim_user_1"), 25_000)
        self.assertRejectedUnchanged(m.InsufficientBalanceError,
                                     lambda: online(e, "sim_user_1", "sim_user_2", 26, "ON-1"))
        online(e, "sim_user_1", "sim_user_2", 25, "ON-2")
        self.assertEqual(e.get_balance_nu("sim_user_1"), 10_000)
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_allowance_cannot_exceed_available_balance(self):
        self.assertRejectedUnchanged(m.InsufficientBalanceError, lambda: alloc(self.e, "sim_user_1", 26, "ALLOC-2"))

    def test_allowance_needs_owner_authentication(self):
        e = self.e
        forged = sign(e, "sim_user_2", "ALLOC-3", "ALLOWANCE_ALLOCATE", "sim_user_1", "", 1)
        self.assertRejectedUnchanged(
            m.AuthenticationError,
            lambda: e.allocate_offline_allowance("sim_user_1", 1, tx_id="ALLOC-3", auth_token=forged))

    def test_t11_offline_allowance_exceeded_rejected(self):
        e = self.e
        self.assertRejectedUnchanged(m.OfflineAllowanceError, lambda: offline(e, "sim_user_1", "sim_user_2", 11, "OFF-X"))
        offline(e, "sim_user_1", "sim_user_2", 6, "OFF-1")
        # 6 pending + 5 = 11 > 10 allowance
        self.assertRejectedUnchanged(m.OfflineAllowanceError, lambda: offline(e, "sim_user_1", "sim_user_3", 5, "OFF-2"))
        offline(e, "sim_user_1", "sim_user_3", 4, "OFF-3")  # exactly fills the allowance

    def test_t11_offline_without_allowance_rejected(self):
        self.assertRejectedUnchanged(m.OfflineAllowanceError, lambda: offline(self.e, "sim_user_2", "sim_user_1", 1, "OFF-N"))

    def test_t12_duplicate_offline_transfer_rejected(self):
        e = self.e
        offline(e, "sim_user_1", "sim_user_2", 4, "OFF-D")
        self.assertRejectedUnchanged(m.DuplicateTransactionError, lambda: offline(e, "sim_user_1", "sim_user_2", 4, "OFF-D"))
        self.assertRejectedUnchanged(m.DuplicateTransactionError,
                                     lambda: offline(e, "sim_user_1", "sim_user_2", 4, "OFF-D", device="phone_a"))
        self.assertRejectedUnchanged(m.DuplicateTransactionError, lambda: online(e, "sim_user_2", "sim_user_3", 1, "OFF-D"))

    def test_offline_requires_valid_local_authentication(self):
        e = self.e
        bad = sign(e, "sim_user_3", "OFF-A", "OFFLINE", "sim_user_1", "sim_user_2", 4)
        self.assertRejectedUnchanged(
            m.AuthenticationError,
            lambda: e.submit_offline_transfer("sim_user_1", "sim_user_2", 4, tx_id="OFF-A", auth_token=bad))
        connected_sig = sign(e, "sim_user_1", "OFF-B", "OFFLINE", "sim_user_1", "sim_user_2", 4)
        self.assertRejectedUnchanged(
            m.AuthenticationError,
            lambda: e.record_device_offline_transfer("sim_user_1", "sim_user_2", 4, tx_id="OFF-B",
                                                     auth_token=connected_sig, device_id="phone_a",
                                                     device_auth_token=e.sign_device(
                                                         "sim_user_1", "phone_a", "OFF-B", "sim_user_1",
                                                         "sim_user_2", 4)))

    def test_offline_self_transfer_and_unknown_receiver_rejected(self):
        e = self.e
        self.assertRejectedUnchanged(m.InvalidRecipientError, lambda: offline(e, "sim_user_1", "sim_user_1", 1, "OFF-S"))
        self.assertRejectedUnchanged(
            m.InvalidAccountError,
            lambda: e.submit_offline_transfer("sim_user_1", "ghost", 1, tx_id="OFF-G", auth_token="0" * 64))

    def test_pending_offline_funds_cannot_be_respent_before_reconciliation(self):
        e = self.e
        offline(e, "sim_user_1", "sim_user_2", 10, "OFF-P")
        # the whole allowance is pending: no more offline spending
        self.assertRejectedUnchanged(m.OfflineAllowanceError, lambda: offline(e, "sim_user_1", "sim_user_3", 1, "OFF-Q"))
        # v2 (A1): a disconnected device sees only its own local pending transfers, so its
        # submission is recorded; the aggregate conflict is caught at reconciliation.
        offline(e, "sim_user_1", "sim_user_3", 1, "OFF-R", device="phone_b")
        before = e.all_balances_nu()
        result = e.reconcile_offline_transfers()
        self.assertEqual(result["settled"], [])
        self.assertEqual(sorted(result["quarantined"]), ["OFF-P", "OFF-R"])
        self.assertEqual(e.all_balances_nu(), before)
        self.assertEqual(e.total_supply_nu(), 100_000)
        self.assertTrue(e.verify_audit_log()["ok"])
        # and it cannot be released back to online spending
        self.assertRejectedUnchanged(
            m.OfflineAllowanceError,
            lambda: e.release_offline_allowance("sim_user_1", 1, tx_id="REL-1",
                                                auth_token=sign(e, "sim_user_1", "REL-1", "ALLOWANCE_RELEASE",
                                                                "sim_user_1", "", 1)))
        # nor spent online (reserved)
        self.assertRejectedUnchanged(m.InsufficientBalanceError, lambda: online(e, "sim_user_1", "sim_user_2", 26, "ON-P"))
        self.assertEqual(e.get_balance_nu("sim_user_1"), 35_000)  # pending: nothing moved yet
        self.assertEqual(len(e.pending_offline()), 0)
        self.assertEqual(len(e.quarantined()), 2)

    def test_reconcile_settles_valid_pending_transfers(self):
        e = self.e
        offline(e, "sim_user_1", "sim_user_2", 4, "OFF-1")
        offline(e, "sim_user_1", "sim_user_3", 3, "OFF-2")
        result = e.reconcile_offline_transfers()
        self.assertEqual(result, {"settled": ["OFF-1", "OFF-2"], "quarantined": []})
        self.assertEqual(e.all_balances_nu(), {"sim_user_1": 28_000, "sim_user_2": 44_000, "sim_user_3": 28_000})
        self.assertEqual(e.get_allowance_nu("sim_user_1"), 3_000)
        self.assertEqual(e.pending_offline(), ())
        self.assertEqual(e.total_supply_nu(), 100_000)
        self.assertTrue(e.verify_audit_log()["ok"])
        self.assertEqual(e.reconcile_offline_transfers(), {"settled": [], "quarantined": []})

    def test_t13_reconnection_conflict_quarantined(self):
        e = self.e
        offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
        offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
        self.assertEqual(len(e.pending_offline()), 2)
        before = e.all_balances_nu()
        result = e.reconcile_offline_transfers()
        self.assertEqual(result["settled"], [])
        self.assertEqual(sorted(result["quarantined"]), ["DEV-A", "DEV-B"])
        self.assertEqual(e.all_balances_nu(), before)             # no balance corruption
        self.assertEqual(e.total_supply_nu(), 100_000)             # no supply inflation
        self.assertEqual(len(e.quarantined()), 2)
        self.assertEqual(e.pending_offline(), ())
        self.assertEqual([r.action for r in e.records[-2:]], ["OFFLINE_QUARANTINED"] * 2)
        self.assertTrue(e.verify_audit_log()["ok"])
        # quarantined amount stays reserved: cannot be spent offline or released
        self.assertRejectedUnchanged(m.OfflineAllowanceError,
                                     lambda: offline(e, "sim_user_1", "sim_user_2", 1, "OFF-AFTER"))

    def test_t13_other_senders_still_settle(self):
        e = self.e
        alloc(e, "sim_user_2", 5, "ALLOC-2")
        offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
        offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
        offline(e, "sim_user_2", "sim_user_3", 5, "OK-2")
        result = e.reconcile_offline_transfers()
        self.assertEqual(result["settled"], ["OK-2"])
        self.assertEqual(sorted(result["quarantined"]), ["DEV-A", "DEV-B"])
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_quarantine_resolution_needs_human_approval(self):
        e = self.e
        offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
        offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
        e.reconcile_offline_transfers()
        for kw in (dict(human_approved=False, approved_by="Mitch"), dict(human_approved=1, approved_by="Mitch"),
                   dict(human_approved=True, approved_by=""), dict(human_approved=True, approved_by=EvilStr("Mitch"))):
            self.assertRejectedUnchanged(m.ApprovalError,
                                         lambda: e.resolve_quarantine("DEV-A", decision="cancel", **kw))
        self.assertRejectedUnchanged(m.ApprovalError, lambda: e.resolve_quarantine("DEV-A", "cancel"))
        self.assertRejectedUnchanged(m.MSTCError, lambda: e.resolve_quarantine(
            "DEV-A", "drop", approve("DEV-A", "cancel")))

    def test_quarantine_resolution_cancel_then_settle(self):
        e = self.e
        offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
        offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
        e.reconcile_offline_transfers()
        # settling DEV-B while DEV-A is still held would exceed the 10 STC allowance
        self.assertRejectedUnchanged(m.OfflineAllowanceError, lambda: e.resolve_quarantine(
            "DEV-B", "settle", approve("DEV-B", "settle")))
        e.resolve_quarantine("DEV-A", "cancel", approve("DEV-A", "cancel"))
        self.assertTrue(e.verify_audit_log()["ok"])
        e.resolve_quarantine("DEV-B", "settle", approve("DEV-B", "settle"))
        self.assertEqual(e.quarantined(), ())
        self.assertEqual(e.all_balances_nu(), {"sim_user_1": 28_000, "sim_user_2": 40_000, "sim_user_3": 32_000})
        self.assertEqual(e.total_supply_nu(), 100_000)
        self.assertTrue(e.verify_audit_log()["ok"])
        self.assertRejectedUnchanged(m.MSTCError, lambda: e.resolve_quarantine(
            "DEV-B", "cancel", approve("DEV-B", "cancel")))

    def test_release_unused_allowance(self):
        e = self.e
        e.release_offline_allowance("sim_user_1", 4, tx_id="REL-OK",
                                    auth_token=sign(e, "sim_user_1", "REL-OK", "ALLOWANCE_RELEASE", "sim_user_1", "", 4))
        self.assertEqual(e.get_allowance_nu("sim_user_1"), 6_000)
        self.assertEqual(e.get_available_nu("sim_user_1"), 29_000)
        self.assertTrue(e.verify_audit_log()["ok"])


class SpecT14AuditTamper(MSTCBase):
    def setUp(self):
        super().setUp()
        online(self.e, "sim_user_1", "sim_user_2", 10, "T14")
        alloc(self.e, "sim_user_2", 5, "T14-AL")
        offline(self.e, "sim_user_2", "sim_user_3", 2, "T14-OFF")

    def tamper(self, idx, **changes):
        self.e._records[idx] = dataclasses.replace(self.e._records[idx], **changes)

    def test_t14_field_alterations_detected(self):
        idx = [r.tx_id for r in self.e.records].index("T14")
        original = self.e._records[idx]
        cases = (
            {"amount_nu": 11_000, "amount_stc": 11}, {"amount_nu": 11_000}, {"amount_stc": 11},
            {"sender": "sim_user_3"}, {"receiver": "sim_user_3"}, {"record_hash": "f" * 64},
            {"prev_hash": "f" * 64}, {"tx_id": "T14-CHANGED"}, {"auth_token": "a" * 64},
            {"mode": "OFFLINE"}, {"action": "SEED"}, {"index": 99}, {"device_id": "phone_a"},
            {"timestamp_utc": "2000-01-01T00:00:00Z"}, {"ref_tx_id": "T14"},
        )
        for changes in cases:
            e = baseline()
            online(e, "sim_user_1", "sim_user_2", 10, "T14")
            e._records[idx] = dataclasses.replace(original, **changes)
            with self.assertRaises(m.AuditIntegrityError, msg=str(changes)):
                e.verify_audit_log()
            # operations refuse to build on a corrupted ledger
            with self.assertRaises(m.AuditIntegrityError, msg=str(changes)):
                online(e, "sim_user_2", "sim_user_3", 1, "AFTER")

    def test_t14_rehashed_alteration_detected_by_replay_or_chain(self):
        # attacker recomputes the record hash but cannot fix the next record's prev_hash
        idx = [r.tx_id for r in self.e.records].index("T14")
        rec = dataclasses.replace(self.e._records[idx], amount_nu=1_000, amount_stc=1)
        rec = dataclasses.replace(rec, record_hash=rec.compute_hash())
        self.e._records[idx] = rec
        with self.assertRaises(m.AuditIntegrityError):
            self.e.verify_audit_log()

    def test_t14_fully_rehashed_chain_with_forged_amount_detected(self):
        # attacker rewrites the whole chain after changing the transfer amount and balances
        recs = list(self.e._records)
        idx = [r.tx_id for r in recs].index("T14")
        recs[idx] = dataclasses.replace(recs[idx], amount_nu=20_000, amount_stc=20)
        prev = "0" * 64
        for i, r in enumerate(recs):
            r = dataclasses.replace(r, prev_hash=prev, record_hash="")
            r = dataclasses.replace(r, record_hash=r.compute_hash())
            recs[i] = r
            prev = r.record_hash
        self.e._records = recs
        self.e._balances_nu["sim_user_1"] -= 10_000
        self.e._balances_nu["sim_user_2"] += 10_000
        with self.assertRaises(m.AuditIntegrityError):
            self.e.verify_audit_log()

    def test_t14_deleted_reordered_or_duplicated_records_detected(self):
        for mutate in (lambda rs: rs[:-1], lambda rs: rs[1:], lambda rs: rs[::-1],
                       lambda rs: rs + [rs[-1]], lambda rs: [rs[0], rs[2], rs[1]] + rs[3:]):
            e = baseline()
            online(e, "sim_user_1", "sim_user_2", 10, "T14")
            e._records = mutate(list(e._records))
            with self.assertRaises(m.AuditIntegrityError):
                e.verify_audit_log()

    def test_t14_balance_and_supply_tampering_detected(self):
        for mutate in (
            lambda e: e._balances_nu.__setitem__("sim_user_1", 99_000),
            lambda e: e._balances_nu.__setitem__("sim_user_1", -1),
            lambda e: e._balances_nu.__setitem__("intruder", 1_000),
            lambda e: e._allowances_nu.__setitem__("sim_user_2", 6_000),
            lambda e: setattr(e, "_seeded_nu", 200_000),
            lambda e: e._tx_ids.add("GHOST"),
            lambda e: e._tx_ids.discard("T14"),
            lambda e: e._pending.clear(),
        ):
            e = baseline()
            online(e, "sim_user_1", "sim_user_2", 10, "T14")
            alloc(e, "sim_user_2", 5, "T14-AL")
            offline(e, "sim_user_2", "sim_user_3", 2, "T14-OFF")
            mutate(e)
            with self.assertRaises(m.AuditIntegrityError):
                e.verify_audit_log()

    def test_t14_container_and_record_subclass_swaps_detected(self):
        class RecordSub(m.MSTCTransferRecord):
            def compute_hash(self):
                return self.record_hash

        class PendingSub(m._PendingOffline):
            pass

        swaps = (
            ("_records", lambda v: tuple(v)), ("_records", EvilList),
            ("_tx_ids", lambda v: frozenset(v)), ("_tx_ids", EvilSet),
            ("_balances_nu", EvilDict), ("_allowances_nu", EvilDict), ("_accounts", EvilDict),
            ("_pending", tuple), ("_pending", EvilList), ("_quarantine", tuple),
        )
        for attr, conv in swaps:
            e = baseline()
            online(e, "sim_user_1", "sim_user_2", 10, "T14")
            setattr(e, attr, conv(getattr(e, attr)))
            with self.assertRaises(m.AuditIntegrityError, msg=attr):
                e.verify_audit_log()
            with self.assertRaises(m.AuditIntegrityError, msg=attr):
                online(e, "sim_user_2", "sim_user_3", 1, "AFTER")

        e = baseline()
        online(e, "sim_user_1", "sim_user_2", 10, "T14")
        last = e._records[-1]
        e._records[-1] = RecordSub(**dataclasses.asdict(last))
        with self.assertRaises(m.AuditIntegrityError):
            e.verify_audit_log()

        e = baseline()
        alloc(e, "sim_user_2", 5, "AL")
        offline(e, "sim_user_2", "sim_user_3", 2, "OFF")
        e._pending[0] = PendingSub(**dataclasses.asdict(e._pending[0]))
        with self.assertRaises(m.AuditIntegrityError):
            e.verify_audit_log()

    def test_t14_non_record_entries_fail_closed(self):
        for junk in (None, "record", 5, {}, object()):
            e = baseline()
            online(e, "sim_user_1", "sim_user_2", 10, "T14")
            e._records[-1] = junk
            with self.assertRaises(m.AuditIntegrityError):
                e.verify_audit_log()

    def test_t14_wrong_field_types_fail_closed(self):
        for field, value in (("tx_id", ["T14"]), ("tx_id", None), ("amount_nu", "10000"), ("amount_nu", True),
                             ("amount_nu", 10_000.0), ("sender", None), ("index", True), ("record_hash", None),
                             ("prev_hash", 7), ("auth_token", b"x"), ("ref_tx_id", None)):
            e = baseline()
            online(e, "sim_user_1", "sim_user_2", 10, "T14")
            e._records[-1] = dataclasses.replace(e._records[-1], **{field: value})
            with self.assertRaises(m.AuditIntegrityError, msg=field):
                e.verify_audit_log()


# ----------------------------------------------------------------------
# Accounts, seeding, v10 baseline preservation
# ----------------------------------------------------------------------

class BaselineSeedingTests(unittest.TestCase):
    def test_seeded_from_verified_v10_baseline(self):
        e = baseline()
        self.assertEqual(e.all_balances_nu(), {"sim_user_1": 35_000, "sim_user_2": 40_000, "sim_user_3": 25_000})
        self.assertEqual(e.total_supply_nu(), 100_000)
        self.assertEqual([r.action for r in e.records], ["SEED"] * 3)
        self.assertEqual(e.get_balance_stc("sim_user_1"), "35.000 STC")
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_v10_module_untouched_and_still_verifies(self):
        with open(stc.__file__, "rb") as fh:
            digest_before = hashlib.sha256(fh.read()).hexdigest()
        e = baseline()
        online(e, "sim_user_1", "sim_user_2", 10, "T01")
        v10 = stc.CreditGenerator()
        v10.generate("sim_user_1", 100, human_approved=True, approved_by="Mitch", tx_id="TX-GEN-0001")
        v10.distribute("sim_user_1", "sim_user_2", 40, human_approved=True, approved_by="Mitch", tx_id="TX-DIST-0001")
        v10.distribute("sim_user_1", "sim_user_3", 25, human_approved=True, approved_by="Mitch", tx_id="TX-DIST-0002")
        self.assertEqual(v10.all_balances_nu(), {"sim_user_1": 35_000, "sim_user_2": 40_000, "sim_user_3": 25_000})
        self.assertEqual(v10.total_supply_nu(), 100_000)
        self.assertEqual(len(v10.records), 3)
        self.assertTrue(v10.verify_audit_log()["ok"])
        with open(stc.__file__, "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), digest_before)
        self.assertEqual(digest_before, "08e0d54e737d928656ebcf7371defb2fffb6fcc71a5553e9add1a27611227e06")

    def test_custom_secret_keys(self):
        keys = {"sim_user_1": b"k" * 32, "sim_user_2": "another secret key!"}
        e = baseline(secret_keys=keys)
        token = sign(e, "sim_user_1", "K1", "ONLINE", "sim_user_1", "sim_user_2", 1)
        expected = hmac.new(b"k" * 32, m._auth_message("K1", "ONLINE", "sim_user_1", "sim_user_2", 1000),
                            "sha256").hexdigest()
        self.assertEqual(token, expected)
        online(e, "sim_user_1", "sim_user_2", 1, "K1")

    def test_register_account_rules(self):
        e = m.MSTCTransferEngine()
        e.register_account("alice", 5, secret_key=b"a" * 16)
        e.register_account("bob")
        self.assertEqual(e.all_balances_nu(), {"alice": 5_000, "bob": 0})
        with self.assertRaises(m.InvalidAccountError):
            e.register_account("alice")
        for bad in (-1, True, 1.5, "5"):
            with self.assertRaises(m.InvalidAmountError):
                e.register_account("carol", bad)
        for bad in ("", "bad id", "-lead", "x" * 65, "nl\n", EvilStr("dave"), 5, None):
            with self.assertRaises(m.InvalidAccountError):
                e.register_account(bad)
        for bad in (b"short", "tiny", 12345, True):
            with self.assertRaises(m.AuthenticationError):
                e.register_account("erin", 0, secret_key=bad)
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_unknown_accounts_rejected(self):
        e = baseline()
        before = state(e)
        with self.assertRaises(m.InvalidAccountError):
            e.transfer_online("ghost", "sim_user_2", 1, tx_id="U1", auth_token="0" * 64)
        with self.assertRaises(m.InvalidAccountError):
            e.transfer_online("sim_user_1", "ghost", 1, tx_id="U2", auth_token="0" * 64)
        with self.assertRaises(m.InvalidAccountError):
            e.get_balance_nu("ghost")
        self.assertEqual(state(e), before)

    def test_invalid_ids_rejected(self):
        e = baseline()
        for bad in ("sim_user_1\n", "bad id", "", EvilStr("sim_user_1"), None, 3):
            before = state(e)
            with self.assertRaises(m.InvalidAccountError):
                e.transfer_online(bad, "sim_user_2", 1, tx_id="I1", auth_token="0" * 64)
            with self.assertRaises(m.InvalidAccountError):
                e.transfer_online("sim_user_1", "sim_user_2", 1, tx_id=bad, auth_token="0" * 64)
            self.assertEqual(state(e), before)


# ----------------------------------------------------------------------
# Adversarial hardening
# ----------------------------------------------------------------------

class GlobalMutationTests(MSTCBase):
    MUTATIONS = {
        "UNITS_PER_CREDIT": 1,
        "GENESIS_HASH": "f" * 64,
        "SCHEMA_VERSION": 99,
        "MODE_ONLINE": "OFFLINE",
        "MODE_OFFLINE": "ONLINE",
        "MODE_ALLOWANCE": "ONLINE",
        "ACTION_TRANSFER_ONLINE": "SEED",
        "ACTION_SEED": "TRANSFER_ONLINE",
        "_ID_PATTERN": __import__("re").compile(r".*"),
        "_HASH_PATTERN": __import__("re").compile(r".*"),
        "TOKEN_SYMBOL": "XXX",
    }

    def with_mutation(self, name, value, func):
        old = getattr(m, name)
        setattr(m, name, value)
        try:
            return func()
        finally:
            setattr(m, name, old)

    def test_mutated_constants_do_not_change_behaviour(self):
        for name, value in self.MUTATIONS.items():
            def run():
                e = baseline()
                online(e, "sim_user_1", "sim_user_2", 10, "G1")
                self.assertEqual(e.get_balance_nu("sim_user_1"), 25_000, name)
                self.assertEqual(e.records[0].prev_hash, "0" * 64, name)
                self.assertEqual(e.records[-1].amount_nu, 10_000, name)
                with self.assertRaises(m.InvalidAccountError, msg=name):
                    e.transfer_online("sim user 1", "sim_user_2", 1, tx_id="G2", auth_token="0" * 64)
                with self.assertRaises(m.InvalidAccountError, msg=name):
                    e.transfer_online("sim_user_1\n", "sim_user_2", 1, tx_id="G3", auth_token="0" * 64)
                e._records[-1] = dataclasses.replace(e._records[-1], record_hash="not-a-hash")
                with self.assertRaises(m.AuditIntegrityError, msg=name):
                    e.verify_audit_log()
            self.with_mutation(name, value, run)

    def test_mutated_id_pattern_does_not_admit_bad_ids_in_audit(self):
        def run():
            e = baseline()
            online(e, "sim_user_1", "sim_user_2", 10, "G1")
            e._records[-1] = dataclasses.replace(e._records[-1], tx_id="bad id")
            with self.assertRaises(m.AuditIntegrityError):
                e.verify_audit_log()
        self.with_mutation("_ID_PATTERN", __import__("re").compile(r".*"), run)

    def test_safety_flags_block_every_operation(self):
        flags = {"HOLD_144": False, "SIMULATION_ONLY": False, "REAL_MONEY_ENABLED": True,
                 "EXTERNAL_TRANSFERS_ENABLED": True, "REDEMPTION_ENABLED": True,
                 "HOLD_144_int": None}
        for name, value in flags.items():
            attr = "HOLD_144" if name == "HOLD_144_int" else name
            value = 1 if name == "HOLD_144_int" else value
            old = getattr(m, attr)
            setattr(m, attr, value)
            try:
                e = self.e
                for func in (
                    lambda: online(e, "sim_user_1", "sim_user_2", 1, "S1"),
                    lambda: alloc(e, "sim_user_1", 1, "S2"),
                    lambda: e.register_account("zed"),
                    lambda: m.MSTCTransferEngine(),
                    lambda: baseline(),
                    lambda: e.verify_audit_log(),
                    lambda: e.reconcile_offline_transfers(),
                    lambda: sign(e, "sim_user_1", "S3", "ONLINE", "sim_user_1", "sim_user_2", 1),
                ):
                    with self.assertRaises(m.SafetyViolationError, msg=name):
                        func()
            finally:
                setattr(m, attr, old)
        self.assertTrue(self.e.verify_audit_log()["ok"])


class SubclassAttackTests(MSTCBase):
    def test_int_subclass_amounts_rejected(self):
        e = self.e
        self.assertRejectedUnchanged(m.InvalidAmountError, lambda: e.transfer_online(
            "sim_user_1", "sim_user_2", EvilInt(5), tx_id="E1", auth_token="0" * 64))
        self.assertRejectedUnchanged(m.InvalidAmountError, lambda: e.submit_offline_transfer(
            "sim_user_1", "sim_user_2", EvilInt(5), tx_id="E2", auth_token="0" * 64))
        self.assertRejectedUnchanged(m.InvalidAmountError, lambda: e.allocate_offline_allowance(
            "sim_user_1", EvilInt(5), tx_id="E3", auth_token="0" * 64))
        self.assertRejectedUnchanged(m.InvalidAmountError, lambda: e.register_account("newbie", EvilInt(5)))

    def test_str_subclass_ids_and_modes_rejected(self):
        e = self.e
        self.assertRejectedUnchanged(m.InvalidAccountError, lambda: e.transfer_online(
            EvilStr("sim_user_1"), "sim_user_2", 1, tx_id="E4", auth_token="0" * 64))
        self.assertRejectedUnchanged(m.InvalidAccountError, lambda: e.transfer_online(
            "sim_user_1", EvilStr("sim_user_2"), 1, tx_id="E5", auth_token="0" * 64))
        self.assertRejectedUnchanged(m.InvalidAccountError, lambda: e.transfer_online(
            "sim_user_1", "sim_user_2", 1, tx_id=EvilStr("E6"), auth_token="0" * 64))
        with self.assertRaises(m.MSTCError):
            e.sign("sim_user_1", "E7", EvilStr("ONLINE"), "sim_user_1", "sim_user_2", 1)

    def test_engine_subclass_cannot_skip_checks_through_overrides_of_records(self):
        class LyingRecord(m.MSTCTransferRecord):
            def compute_hash(self):
                return self.record_hash

        e = baseline()
        online(e, "sim_user_1", "sim_user_2", 10, "L1")
        forged = LyingRecord(**{**dataclasses.asdict(e._records[-1]), "amount_nu": 30_000, "amount_stc": 30})
        e._records[-1] = forged
        with self.assertRaises(m.AuditIntegrityError):
            e.verify_audit_log()

    def test_bytes_subclass_secret_rejected(self):
        class EvilBytes(bytes):
            pass

        e = m.MSTCTransferEngine()
        with self.assertRaises(m.AuthenticationError):
            e.register_account("alice", 1, secret_key=EvilBytes(b"x" * 32))


class InvariantTests(MSTCBase):
    def test_supply_conserved_across_mixed_operations(self):
        e = self.e
        online(e, "sim_user_1", "sim_user_2", 5, "M1")
        online(e, "sim_user_2", "sim_user_3", 12, "M2")
        alloc(e, "sim_user_3", 10, "M3")
        offline(e, "sim_user_3", "sim_user_1", 4, "M4")
        e.reconcile_offline_transfers()
        offline(e, "sim_user_3", "sim_user_1", 6, "M5", device="d1")
        offline(e, "sim_user_3", "sim_user_2", 6, "M6", device="d2")
        result = e.reconcile_offline_transfers()
        self.assertEqual(result["settled"], [])
        self.assertEqual(sorted(result["quarantined"]), ["M5", "M6"])
        self.assertEqual(sum(e.all_balances_nu().values()), 100_000)
        self.assertEqual(e.total_supply_nu(), 100_000)
        self.assertTrue(all(v >= 0 for v in e.all_balances_nu().values()))
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_hash_chain_links(self):
        e = self.e
        online(e, "sim_user_1", "sim_user_2", 5, "H1")
        recs = e.records
        self.assertEqual(recs[0].prev_hash, "0" * 64)
        for i, r in enumerate(recs):
            self.assertEqual(r.index, i)
            self.assertEqual(r.record_hash, r.compute_hash())
            if i:
                self.assertEqual(r.prev_hash, recs[i - 1].record_hash)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            recs[0].amount_nu = 1

    def test_records_view_is_tuple(self):
        self.assertIs(type(self.e.records), tuple)

    def test_self_check_passes(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ok = m.run_self_check()
        self.assertTrue(ok)
        self.assertIn("14/14", buf.getvalue())

    def test_production_code_has_no_isinstance(self):
        import pathlib
        src = pathlib.Path(m.__file__).read_text(encoding="utf-8")
        self.assertNotIn("isinstance(", src)

    def test_standard_library_only(self):
        import ast
        import pathlib
        import sys
        tree = ast.parse(pathlib.Path(m.__file__).read_text(encoding="utf-8"))
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                mods.add(node.module.split(".")[0])
        self.assertTrue(mods <= set(sys.stdlib_module_names) | {"synth_token_credit"}, mods)




# ----------------------------------------------------------------------
# MSTC-001 v2 - Round 1 review fixes (regression tests)
# ----------------------------------------------------------------------

RESERVED = {p + "-" + "a" * 32 for p in "SQR"} | {p + "-" + "0" * 32 for p in "SQR"}


def alice_engine(authority=None):
    e = m.MSTCTransferEngine(approval_authority=AUTHORITY if authority is None else authority)
    e.register_account("alice", 10, secret_key=b"alice owner secret 0123456789")
    e.register_account("bob", 0, secret_key=b"bob owner secret 0123456789ab")
    e.register_account("carol", 0, secret_key=b"carol owner secret 0123456789")
    return e


def quarantined_pair():
    """Baseline engine where DEV-A and DEV-B (7 + 7 STC vs 10 STC allowance) are quarantined."""
    e = baseline()
    alloc(e, "sim_user_1", 10, "ALLOC-1")
    offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
    offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
    e.reconcile_offline_transfers()
    return e


class V2A1DisconnectedVisibilityTests(unittest.TestCase):
    def test_a1_muskegon_repro_alice_two_devices(self):
        e = alice_engine()
        alloc(e, "alice", 10, "AL-1")
        self.assertEqual(e.offline_allowance_nu("alice"), e.balance_nu("alice"))  # allowance == balance
        offline(e, "alice", "bob", 7, "PA-1", device="phone_a")
        offline(e, "alice", "carol", 7, "PB-1", device="phone_b")
        self.assertEqual(sorted(p.tx_id for p in e.pending_transfers()), ["PA-1", "PB-1"])
        before = e.all_balances_nu()
        result = e.reconcile_offline_transfers()
        self.assertEqual(result["settled"], [])
        self.assertEqual(sorted(result["quarantined"]), ["PA-1", "PB-1"])
        self.assertEqual(e.all_balances_nu(), before)
        self.assertEqual(e.total_supply_nu(), 10_000)
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_a1_device_local_limit_still_enforced_per_device(self):
        e = alice_engine()
        alloc(e, "alice", 10, "AL-1")
        offline(e, "alice", "bob", 7, "PA-1", device="phone_a")
        before = state(e)
        with self.assertRaises(m.OfflineAllowanceError):
            offline(e, "alice", "bob", 4, "PA-2", device="phone_a")  # 7 + 4 > 10 on the same device
        self.assertEqual(state(e), before)
        offline(e, "alice", "bob", 3, "PA-3", device="phone_a")  # 7 + 3 == 10 locally ok

    def test_a1_device_submission_sees_only_own_device_pending(self):
        # a connected pending transfer does not block a disconnected device locally either;
        # reconcile decides on the aggregate.
        e = alice_engine()
        alloc(e, "alice", 10, "AL-1")
        offline(e, "alice", "bob", 7, "CONN-1")
        offline(e, "alice", "carol", 7, "PB-1", device="phone_b")
        result = e.reconcile_offline_transfers()
        self.assertEqual(sorted(result["quarantined"]), ["CONN-1", "PB-1"])
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_a1_replay_accepts_device_records_beyond_aggregate(self):
        e = alice_engine()
        alloc(e, "alice", 10, "AL-1")
        offline(e, "alice", "bob", 7, "PA-1", device="phone_a")
        offline(e, "alice", "carol", 7, "PB-1", device="phone_b")
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_a1_connected_rejection_message_not_negative(self):
        e = alice_engine()
        alloc(e, "alice", 10, "AL-1")
        offline(e, "alice", "bob", 7, "PA-1", device="phone_a")
        offline(e, "alice", "carol", 7, "PB-1", device="phone_b")
        with self.assertRaises(m.OfflineAllowanceError) as ctx:
            offline(e, "alice", "bob", 1, "CONN-X")
        self.assertIn("has 0 NU of offline allowance left", str(ctx.exception))
        self.assertNotIn("-", str(ctx.exception).split("tried")[0])


class V2Muskegon2VerifyLockTests(unittest.TestCase):
    def test_verify_blocks_until_transfer_commits(self):
        e = baseline()
        entered = threading.Event()
        release = threading.Event()

        def pause():
            entered.set()
            release.wait(10)

        e.set_fault_hook_for_tests(pause)
        auth = sign(e, "sim_user_1", "LOCK-1", "ONLINE", "sim_user_1", "sim_user_2", 5)
        errors = []

        def do_transfer():
            try:
                e.transfer_online("sim_user_1", "sim_user_2", 5, tx_id="LOCK-1", auth_token=auth)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        t1 = threading.Thread(target=do_transfer)
        t1.start()
        self.assertTrue(entered.wait(10))  # debit done, credit not yet: torn state
        results = []
        started = threading.Event()

        def do_verify():
            started.set()
            try:
                results.append(e.verify_audit_log())
            except Exception as exc:
                results.append(exc)

        t2 = threading.Thread(target=do_verify)
        t2.start()
        started.wait(5)
        t2.join(0.5)
        self.assertTrue(t2.is_alive(), "verify_audit_log() must block while a transfer is in progress")
        release.set()
        t1.join(10)
        t2.join(10)
        e.set_fault_hook_for_tests(None)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 1)
        self.assertIs(type(results[0]), dict, results)
        self.assertIs(results[0]["ok"], True)
        self.assertEqual(e.balance_nu("sim_user_1"), 30_000)

    def test_verify_blocks_until_transfer_rolls_back(self):
        e = baseline()
        entered = threading.Event()
        release = threading.Event()

        def pause_then_crash():
            entered.set()
            release.wait(10)
            raise m.SimulatedCrashError("crash after debit")

        e.set_fault_hook_for_tests(pause_then_crash)
        auth = sign(e, "sim_user_1", "LOCK-2", "ONLINE", "sim_user_1", "sim_user_2", 5)
        t1 = threading.Thread(target=lambda: self._swallow(
            lambda: e.transfer_online("sim_user_1", "sim_user_2", 5, tx_id="LOCK-2", auth_token=auth)))
        t1.start()
        self.assertTrue(entered.wait(10))
        results = []
        t2 = threading.Thread(target=lambda: results.append(self._capture(e.verify_audit_log)))
        t2.start()
        t2.join(0.5)
        self.assertTrue(t2.is_alive())
        release.set()
        t1.join(10)
        t2.join(10)
        e.set_fault_hook_for_tests(None)
        self.assertEqual(len(results), 1)
        self.assertIs(type(results[0]), dict, results)
        self.assertIs(results[0]["ok"], True)
        self.assertEqual(e.balance_nu("sim_user_1"), 35_000)

    @staticmethod
    def _swallow(fn):
        try:
            fn()
        except m.MSTCError:
            pass

    @staticmethod
    def _capture(fn):
        try:
            return fn()
        except Exception as exc:
            return exc


class V2B1F2ApprovalTests(unittest.TestCase):
    def test_caller_asserted_bool_and_string_rejected(self):
        e = quarantined_pair()
        for kw in (dict(human_approved=True, approved_by="Mitch"), dict(human_approved=True),
                   dict(approved_by="Mitch")):
            before = state(e)
            with self.assertRaises(m.ApprovalError):
                e.resolve_quarantine("DEV-A", "cancel", **kw)
            self.assertEqual(state(e), before)
        for bad in (True, "Mitch", {"approved_by": "Mitch"}, None, ("APPR",)):
            before = state(e)
            with self.assertRaises(m.ApprovalError):
                e.resolve_quarantine("DEV-A", "cancel", bad)
            self.assertEqual(state(e), before)

    def test_no_authority_registered_rejected(self):
        e = m.MSTCTransferEngine.from_v10_baseline()
        alloc(e, "sim_user_1", 10, "ALLOC-1")
        offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
        offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
        e.reconcile_offline_transfers()
        before = state(e)
        with self.assertRaises(m.ApprovalError):
            e.resolve_quarantine("DEV-A", "cancel", approve("DEV-A", "cancel"))
        self.assertEqual(state(e), before)

    def test_forged_or_tampered_approval_rejected(self):
        e = quarantined_pair()
        good = approve("DEV-A", "cancel")
        other = m.ApprovalAuthority(initial_operators=("Mitch",))
        other
        forged = other.issue_approval("Mitch", "DEV-A", "cancel")
        cases = (
            forged,
            dataclasses.replace(good, signature="0" * 64),
            dataclasses.replace(good, operator_id="Mallory"),
            dataclasses.replace(good, expires_at_epoch=good.expires_at_epoch + 10_000),
            dataclasses.replace(good, signature=good.signature.upper()),
        )
        for bad in cases:
            before = state(e)
            with self.assertRaises(m.ApprovalError):
                e.resolve_quarantine("DEV-A", "cancel", bad)
            self.assertEqual(state(e), before)

        class TokenSub(m.HumanApprovalToken):
            pass

        sub = TokenSub(**dataclasses.asdict(good))
        before = state(e)
        with self.assertRaises(m.ApprovalError):
            e.resolve_quarantine("DEV-A", "cancel", sub)
        self.assertEqual(state(e), before)

    def test_unregistered_operator_cannot_issue(self):
        with self.assertRaises(m.ApprovalError):
            AUTHORITY.issue_approval("Mallory", "DEV-A", "cancel")

    def test_wrong_tx_id_or_decision_rejected(self):
        e = quarantined_pair()
        before = state(e)
        with self.assertRaises(m.ApprovalError):
            e.resolve_quarantine("DEV-A", "cancel", approve("DEV-B", "cancel"))
        with self.assertRaises(m.ApprovalError):
            e.resolve_quarantine("DEV-A", "cancel", approve("DEV-A", "settle"))
        self.assertEqual(state(e), before)

    def test_expired_approval_rejected(self):
        clock = [1_000_000.0]
        authority = m.ApprovalAuthority(clock=lambda: clock[0], initial_operators=("Mitch",))
        authority
        e = quarantined_pair_with(authority)
        token = authority.issue_approval("Mitch", "DEV-A", "cancel", ttl_seconds=60)
        clock[0] += 61
        before = state(e)
        with self.assertRaises(m.ApprovalError):
            e.resolve_quarantine("DEV-A", "cancel", token)
        self.assertEqual(state(e), before)
        clock[0] -= 61
        e.resolve_quarantine("DEV-A", "cancel", token)  # still valid before expiry
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_reused_approval_rejected(self):
        e = quarantined_pair()
        token = AUTHORITY.issue_approval("Mitch", "DEV-A", "cancel", approval_id="APPR-REUSE-1")
        e.resolve_quarantine("DEV-A", "cancel", token)
        # same approval id re-issued for another tx cannot be used again
        replay = AUTHORITY.issue_approval("Mitch", "DEV-B", "cancel", approval_id="APPR-REUSE-1")
        before = state(e)
        with self.assertRaises(m.ApprovalError):
            e.resolve_quarantine("DEV-B", "cancel", replay)
        self.assertEqual(state(e), before)
        before = state(e)
        with self.assertRaises(m.ApprovalError):
            e.resolve_quarantine("DEV-A", "cancel", token)
        self.assertEqual(state(e), before)

    def test_valid_approval_recorded_and_verified_in_audit(self):
        e = quarantined_pair()
        token = approve("DEV-A", "cancel")
        new_id = e.resolve_quarantine("DEV-A", "cancel", token)
        rec = [r for r in e.audit_records() if r.tx_id == new_id][0]
        self.assertEqual(rec.action, "OFFLINE_CANCELLED")
        self.assertEqual(rec.approval_id, token.approval_id)
        self.assertEqual(rec.approved_by, "Mitch")
        self.assertEqual(rec.approval_signature, token.signature)
        self.assertIn(token.approval_id, e._used_approval_ids)
        self.assertTrue(e.verify_audit_log()["ok"])
        # approval evidence is part of the record hash
        for field, value in (("approval_id", "APPR-OTHER"), ("approved_by", "Mallory"),
                             ("approval_signature", "f" * 64), ("approval_expires_at", 1)):
            e2 = quarantined_pair()
            nid = e2.resolve_quarantine("DEV-A", "cancel", approve("DEV-A", "cancel"))
            idx = [r.tx_id for r in e2._records].index(nid)
            e2._records[idx] = dataclasses.replace(e2._records[idx], **{field: value})
            with self.assertRaises(m.AuditIntegrityError, msg=field):
                e2.verify_audit_log()

    def test_rehashed_approval_tamper_detected(self):
        e = quarantined_pair()
        nid = e.resolve_quarantine("DEV-A", "cancel", approve("DEV-A", "cancel"))
        idx = [r.tx_id for r in e._records].index(nid)
        rec = dataclasses.replace(e._records[idx], approved_by="Mallory")
        e._records[idx] = dataclasses.replace(rec, record_hash=rec.compute_hash())
        with self.assertRaises(m.AuditIntegrityError):
            e.verify_audit_log()

    def test_used_approval_rolled_back_on_crash(self):
        e = quarantined_pair()
        token = approve("DEV-B", "settle")
        before = state(e)
        with self.assertRaises(m.OfflineAllowanceError):
            e.resolve_quarantine("DEV-B", "settle", token)  # fails after approval consumed
        self.assertEqual(state(e), before)
        self.assertNotIn(token.approval_id, e._used_approval_ids)
        e.resolve_quarantine("DEV-A", "cancel", approve("DEV-A", "cancel"))
        e.resolve_quarantine("DEV-B", "settle", token)  # same token still usable: it was rolled back
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_approval_authority_exact_types(self):
        class AuthSub(m.ApprovalAuthority):
            pass

        with self.assertRaises(m.MSTCError):
            m.MSTCTransferEngine(approval_authority=AuthSub())
        with self.assertRaises(m.MSTCError):
            m.MSTCTransferEngine(approval_authority=object())


def quarantined_pair_with(authority):
    e = baseline(approval_authority=authority)
    alloc(e, "sim_user_1", 10, "ALLOC-1")
    offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
    offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
    e.reconcile_offline_transfers()
    return e


class V2E1DeviceBoundAuthTests(unittest.TestCase):
    def setUp(self):
        self.e = alice_engine()
        e = self.e
        alloc(e, "alice", 10, "AL-1")
        e.register_device("alice", "phone_a", b"alice phone_a device secret")
        e.register_device("bob", "phone_b", b"bob phone_b device secret 1")

    def dev_call(self, device, tx, owner_token=None, device_token=None, sender="alice", receiver="bob", amt=3):
        e = self.e
        if owner_token is None:
            owner_token = e.sign(sender, tx, "OFFLINE_DEVICE", sender, receiver, amt, device_id=device)
        return e.record_device_offline_transfer(sender, receiver, amt, tx_id=tx, auth_token=owner_token,
                                                device_id=device, device_auth_token=device_token)

    def test_valid_device_transfer(self):
        e = self.e
        rec = self.dev_call("phone_a", "D-OK", device_token=e.sign_device("alice", "phone_a", "D-OK", "alice", "bob", 3))
        self.assertEqual(rec.mode, "OFFLINE_DEVICE")
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_unregistered_device_rejected(self):
        e = self.e
        before = state(e)
        with self.assertRaises(m.AuthenticationError):
            self.dev_call("phone_z", "D-U", device_token="0" * 64)
        self.assertEqual(state(e), before)

    def test_missing_or_forged_device_token_rejected(self):
        e = self.e
        good = e.sign_device("alice", "phone_a", "D-F", "alice", "bob", 3)
        for bad in (None, "", b"x", "0" * 64, good.upper(), EvilStr(good),
                    e.sign("alice", "D-F", "OFFLINE_DEVICE", "alice", "bob", 3, device_id="phone_a")):
            before = state(e)
            with self.assertRaises(m.AuthenticationError, msg=repr(bad)):
                self.dev_call("phone_a", "D-F", device_token=bad)
            self.assertEqual(state(e), before)

    def test_mismatched_device_id_between_signature_and_call_rejected(self):
        e = self.e
        e.register_device("alice", "phone_c", b"alice phone_c device secret")
        # owner signed for phone_c, call claims phone_a
        owner_c = e.sign("alice", "D-M", "OFFLINE_DEVICE", "alice", "bob", 3, device_id="phone_c")
        before = state(e)
        with self.assertRaises(m.AuthenticationError):
            self.dev_call("phone_a", "D-M", owner_token=owner_c,
                          device_token=e.sign_device("alice", "phone_a", "D-M", "alice", "bob", 3))
        # device token signed for phone_c, call claims phone_a
        with self.assertRaises(m.AuthenticationError):
            self.dev_call("phone_a", "D-M",
                          device_token=e.sign_device("alice", "phone_c", "D-M", "alice", "bob", 3))
        self.assertEqual(state(e), before)

    def test_cross_account_device_rejected(self):
        e = self.e
        # phone_b is registered to bob, not alice
        before = state(e)
        with self.assertRaises(m.AuthenticationError):
            self.dev_call("phone_b", "D-X", device_token="0" * 64)
        self.assertEqual(state(e), before)

    def test_owner_token_without_device_binding_rejected(self):
        e = self.e
        unbound = e.sign("alice", "D-N", "OFFLINE", "alice", "bob", 3)
        before = state(e)
        with self.assertRaises(m.AuthenticationError):
            self.dev_call("phone_a", "D-N", owner_token=unbound,
                          device_token=e.sign_device("alice", "phone_a", "D-N", "alice", "bob", 3))
        self.assertEqual(state(e), before)

    def test_register_device_rules(self):
        e = self.e
        with self.assertRaises(m.InvalidAccountError):
            e.register_device("alice", "phone_a", b"another device secret 123")
        with self.assertRaises(m.InvalidAccountError):
            e.register_device("ghost", "phone_a", b"another device secret 123")
        with self.assertRaises(m.AuthenticationError):
            e.register_device("alice", "phone_q", b"alice owner secret 0123456789")  # == account secret
        with self.assertRaises(m.AuthenticationError):
            e.register_device("alice", "phone_q", b"alice phone_a device secret")  # reused device secret
        for bad in (EvilStr("phone_q"), "bad id", None):
            with self.assertRaises(m.InvalidAccountError):
                e.register_device("alice", bad, b"another device secret 123")
        with self.assertRaises(m.AuthenticationError):
            e.register_device("alice", "phone_q", b"short")

    def test_replay_detects_device_token_tamper_and_removed_device(self):
        e = self.e
        self.dev_call("phone_a", "D-T", device_token=e.sign_device("alice", "phone_a", "D-T", "alice", "bob", 3))
        idx = len(e._records) - 1
        saved = e._records[idx]
        e._records[idx] = dataclasses.replace(saved, device_auth_token="a" * 64)
        with self.assertRaises(m.AuditIntegrityError):
            e.verify_audit_log()
        e._records[idx] = saved
        key = e._devices.pop(("alice", "phone_a"))
        with self.assertRaises(m.AuditIntegrityError):
            e.verify_audit_log()
        e._devices[("alice", "phone_a")] = key
        self.assertTrue(e.verify_audit_log()["ok"])
        e.reconcile_offline_transfers()
        self.assertTrue(e.verify_audit_log()["ok"])
        settled = e._records[-1]
        self.assertEqual(settled.action, "OFFLINE_SETTLED")
        self.assertEqual(settled.device_auth_token, saved.device_auth_token)


class V2F1CheckpointTests(unittest.TestCase):
    def rechain(self, records):
        prev = "0" * 64
        out = []
        for i, r in enumerate(records):
            r = dataclasses.replace(r, index=i, prev_hash=prev, record_hash="")
            r = dataclasses.replace(r, record_hash=r.compute_hash())
            out.append(r)
            prev = r.record_hash
        return out

    def test_valid_checkpoint_passes(self):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        cp = anchor.checkpoint(e)
        self.assertEqual(cp.record_count, 3)
        self.assertTrue(anchor.verify_engine(e, cp)["ok"])
        online(e, "sim_user_1", "sim_user_2", 5, "CP-1")
        self.assertTrue(e.verify_against_checkpoint(cp, anchor)["ok"])  # history grew, prefix intact

    def test_rollback_to_earlier_state_fails(self):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        early_records = list(e._records)
        early_balances = dict(e._balances_nu)
        early_tx = set(e._tx_ids)
        online(e, "sim_user_1", "sim_user_2", 5, "CP-1")
        cp = anchor.checkpoint(e)
        e._records, e._balances_nu, e._tx_ids = early_records, early_balances, early_tx
        self.assertTrue(e.verify_audit_log()["ok"])  # internally consistent, but rolled back
        with self.assertRaises(m.CheckpointError):
            e.verify_against_checkpoint(cp, anchor)

    def test_full_rewrite_and_rehash_fails(self):
        e = baseline()
        online(e, "sim_user_1", "sim_user_2", 5, "CP-1")
        anchor = m.AuditCheckpointAnchor()
        cp = anchor.checkpoint(e)
        idx = [r.tx_id for r in e._records].index("CP-1")
        recs = list(e._records)
        recs[idx] = dataclasses.replace(recs[idx], timestamp_utc="1999-01-01T00:00:00Z")
        e._records = self.rechain(recs)
        self.assertTrue(e.verify_audit_log()["ok"])  # rewritten chain is internally consistent
        with self.assertRaises(m.CheckpointError):
            e.verify_against_checkpoint(cp, anchor)

    def test_forged_checkpoint_or_other_anchor_fails(self):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        cp = anchor.checkpoint(e)
        for bad in (dataclasses.replace(cp, record_count=1), dataclasses.replace(cp, signature="0" * 64),
                    dataclasses.replace(cp, head_hash="f" * 64), None, dataclasses.asdict(cp)):
            with self.assertRaises(m.CheckpointError):
                e.verify_against_checkpoint(bad, anchor)
        with self.assertRaises(m.CheckpointError):
            e.verify_against_checkpoint(cp, m.AuditCheckpointAnchor())
        with self.assertRaises(m.CheckpointError):
            e.verify_against_checkpoint(cp, object())


SAFETY_MUTATIONS = (("HOLD_144", False), ("REAL_MONEY_ENABLED", True), ("EXTERNAL_TRANSFERS_ENABLED", True),
                    ("REDEMPTION_ENABLED", True), ("SIMULATION_ONLY", False))


class V2G1D1SafetyFirstTests(unittest.TestCase):
    def engine_calls(self, e, anchor, cp, token):
        bad = None
        return {
            "balance_nu": lambda: e.balance_nu(bad),
            "balance_stc": lambda: e.balance_stc(bad),
            "available_balance_nu": lambda: e.available_balance_nu(bad),
            "offline_allowance_nu": lambda: e.offline_allowance_nu(bad),
            "total_supply_nu": lambda: e.total_supply_nu(),
            "total_supply_stc": lambda: e.total_supply_stc(),
            "pending_transfers": lambda: e.pending_transfers(),
            "quarantined_transfers": lambda: e.quarantined_transfers(),
            "audit_records": lambda: e.audit_records(),
            "accounts": lambda: e.accounts(),
            "registered_devices": lambda: e.registered_devices(),
            "device_pending_transfers": lambda: e.device_pending_transfers(bad, bad),
            "device_read_token": lambda: e.device_read_token(bad, bad, bad),
            "authenticated_device_pending_transfers": lambda: e.authenticated_device_pending_transfers(bad, bad, bad),
            "authenticated_device_visible_pending_nu": lambda: e.authenticated_device_visible_pending_nu(bad, bad, bad),
            "device_visible_pending_nu": lambda: e.device_visible_pending_nu(bad, bad),
            "records": lambda: e.records,
            "all_balances_nu": lambda: e.all_balances_nu(),
            "get_balance_nu": lambda: e.get_balance_nu(bad),
            "get_balance_stc": lambda: e.get_balance_stc(bad),
            "get_allowance_nu": lambda: e.get_allowance_nu(bad),
            "get_available_nu": lambda: e.get_available_nu(bad),
            "pending_offline": lambda: e.pending_offline(),
            "quarantined": lambda: e.quarantined(),
            "set_fault_hook_for_tests": lambda: e.set_fault_hook_for_tests("not callable"),
            "register_account": lambda: e.register_account(bad),
            "register_device": lambda: e.register_device(bad, bad, bad),
            "from_v10_baseline": lambda: m.MSTCTransferEngine.from_v10_baseline(secret_keys=bad),
            "sign": lambda: e.sign(bad, bad, bad, bad, bad, bad),
            "sign_device": lambda: e.sign_device(bad, bad, bad, bad, bad, bad),
            "share_credit": lambda: e.share_credit(bad, bad, bad, tx_id=bad, auth_token=bad),
            "transfer_online": lambda: e.transfer_online(bad, bad, bad, tx_id=bad, auth_token=bad),
            "allocate_offline_allowance": lambda: e.allocate_offline_allowance(bad, bad, tx_id=bad, auth_token=bad),
            "release_offline_allowance": lambda: e.release_offline_allowance(bad, bad, tx_id=bad, auth_token=bad),
            "submit_offline_transfer": lambda: e.submit_offline_transfer(bad, bad, bad, tx_id=bad, auth_token=bad),
            "record_device_offline_transfer": lambda: e.record_device_offline_transfer(
                bad, bad, bad, tx_id=bad, auth_token=bad, device_id=bad, device_auth_token=bad),
            "reconcile_offline_transfers": lambda: e.reconcile_offline_transfers(),
            "resolve_quarantine": lambda: e.resolve_quarantine(bad, bad, token),
            "verify_audit_log": lambda: e.verify_audit_log(),
            "verify_against_checkpoint": lambda: e.verify_against_checkpoint(cp, anchor),
            "__init__": lambda: m.MSTCTransferEngine(approval_authority=bad),
        }

    def test_every_public_entry_point_checks_safety_first(self):
        import inspect
        e = quarantined_pair()
        anchor = m.AuditCheckpointAnchor()
        cp = anchor.checkpoint(e)
        token = approve("DEV-A", "cancel")
        authority_calls = {
            "now": lambda: AUTHORITY.now(),
            "register_operator": lambda: AUTHORITY.register_operator(None),
            "sign_operator_enrolment": lambda: m.ApprovalAuthority.sign_operator_enrolment(None, None),
            "operators": lambda: AUTHORITY.operators(),
            "issue_approval": lambda: AUTHORITY.issue_approval(None, None, None),
            "verify_approval": lambda: AUTHORITY.verify_approval(None, None, None),
            "__init__": lambda: m.ApprovalAuthority(signing_key=b"short"),
        }
        anchor_calls = {
            "sign_checkpoint": lambda: anchor.sign_checkpoint(None, None, None),
            "checkpoint": lambda: anchor.checkpoint(None),
            "verify_engine": lambda: anchor.verify_engine(None, None),
            "save_checkpoint_file": lambda: anchor.save_checkpoint_file(None, None),
            "load_checkpoint_file": lambda: anchor.load_checkpoint_file(None),
            "verify_engine_against_file": lambda: anchor.verify_engine_against_file(None, None),
            "__init__": lambda: m.AuditCheckpointAnchor(signing_key=b"short"),
        }
        # every public method is covered by this test
        for cls, calls in ((m.MSTCTransferEngine, self.engine_calls(e, anchor, cp, token)),
                           (m.ApprovalAuthority, authority_calls), (m.AuditCheckpointAnchor, anchor_calls)):
            public = {n for n, _ in inspect.getmembers(cls, callable) if not n.startswith("_")} | {"__init__"}
            self.assertTrue(public <= set(calls), (cls.__name__, public - set(calls)))
        for flag, value in SAFETY_MUTATIONS:
            old = getattr(m, flag)
            setattr(m, flag, value)
            try:
                calls = self.engine_calls(e, anchor, cp, token)
                for group in (calls, authority_calls, anchor_calls):
                    for name, fn in group.items():
                        with self.assertRaises(m.SafetyViolationError, msg=f"{flag}={value} {name}"):
                            fn()
            finally:
                setattr(m, flag, old)
        self.assertTrue(e.verify_audit_log()["ok"])


class V2F3VerifiedReadsTests(unittest.TestCase):
    def readers(self, e):
        return {
            "balance_nu": lambda: e.balance_nu("sim_user_1"),
            "balance_stc": lambda: e.balance_stc("sim_user_1"),
            "available_balance_nu": lambda: e.available_balance_nu("sim_user_1"),
            "offline_allowance_nu": lambda: e.offline_allowance_nu("sim_user_1"),
            "total_supply_nu": lambda: e.total_supply_nu(),
            "total_supply_stc": lambda: e.total_supply_stc(),
            "pending_transfers": lambda: e.pending_transfers(),
            "quarantined_transfers": lambda: e.quarantined_transfers(),
            "audit_records": lambda: e.audit_records(),
            "accounts": lambda: e.accounts(),
            "all_balances_nu": lambda: e.all_balances_nu(),
            "get_balance_nu": lambda: e.get_balance_nu("sim_user_1"),
            "records": lambda: e.records,
        }

    def test_reads_return_values_when_valid(self):
        e = baseline()
        self.assertEqual(e.balance_nu("sim_user_1"), 35_000)
        self.assertEqual(e.balance_stc("sim_user_1"), "35.000 STC")
        self.assertEqual(e.total_supply_nu(), 100_000)
        self.assertEqual(e.total_supply_stc(), "100.000 STC")
        self.assertEqual(len(e.audit_records()), 3)

    def test_corrupted_balances_make_every_read_raise(self):
        for mutate in (lambda e: e._balances_nu.__setitem__("sim_user_1", 99_000),
                       lambda e: e._balances_nu.__setitem__("sim_user_2", -5),
                       lambda e: e._records.pop()):
            for name in self.readers(baseline()):
                e = baseline()
                mutate(e)
                with self.assertRaises(m.AuditIntegrityError, msg=name):
                    self.readers(e)[name]()


class V2Hope1ReservedTxIdTests(unittest.TestCase):
    def calls(self, e, tx):
        z = "0" * 64
        return {
            "register_account": lambda: e.register_account("newbie", 1, tx_id=tx),
            "transfer_online": lambda: e.transfer_online("sim_user_1", "sim_user_2", 1, tx_id=tx, auth_token=z),
            "share_credit": lambda: e.share_credit("sim_user_1", "sim_user_2", 1, tx_id=tx, auth_token=z),
            "allocate_offline_allowance": lambda: e.allocate_offline_allowance(
                "sim_user_1", 1, tx_id=tx, auth_token=z),
            "release_offline_allowance": lambda: e.release_offline_allowance(
                "sim_user_1", 1, tx_id=tx, auth_token=z),
            "submit_offline_transfer": lambda: e.submit_offline_transfer(
                "sim_user_1", "sim_user_2", 1, tx_id=tx, auth_token=z),
            "record_device_offline_transfer": lambda: e.record_device_offline_transfer(
                "sim_user_1", "sim_user_2", 1, tx_id=tx, auth_token=z, device_id="phone_a", device_auth_token=z),
        }

    def test_reserved_ids_rejected_on_all_public_apis(self):
        for tx in sorted(RESERVED):
            for name in self.calls(baseline(), tx):
                e = baseline()
                before = state(e)
                with self.assertRaises(m.ReservedTransactionIdError, msg=f"{name} {tx}"):
                    self.calls(e, tx)[name]()
                self.assertEqual(state(e), before)

    def test_similar_but_unreserved_ids_allowed(self):
        e = baseline()
        for tx in ("S-" + "a" * 31, "S-" + "a" * 33, "X-" + "a" * 32, "S-" + "g" * 32, "s-" + "a" * 32):
            online(e, "sim_user_1", "sim_user_2", 1, tx)
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_squatting_cannot_strand_reconcile_or_resolve(self):
        e = baseline()
        alloc(e, "sim_user_1", 10, "ALLOC-1")
        squat_s = e._derived_id("S", "OFF-1")
        with self.assertRaises(m.ReservedTransactionIdError):
            online(e, "sim_user_2", "sim_user_3", 1, squat_s)
        offline(e, "sim_user_1", "sim_user_2", 4, "OFF-1")
        self.assertEqual(e.reconcile_offline_transfers()["settled"], ["OFF-1"])
        offline(e, "sim_user_1", "sim_user_2", 5, "DEV-A", device="phone_a")
        offline(e, "sim_user_1", "sim_user_3", 5, "DEV-B", device="phone_b")
        for squat in (e._derived_id("Q", "DEV-A"), e._derived_id("R", "DEV-A")):
            with self.assertRaises(m.ReservedTransactionIdError):
                online(e, "sim_user_2", "sim_user_3", 1, squat)
        self.assertEqual(sorted(e.reconcile_offline_transfers()["quarantined"]), ["DEV-A", "DEV-B"])
        e.resolve_quarantine("DEV-A", "cancel", approve("DEV-A", "cancel"))
        self.assertTrue(e.verify_audit_log()["ok"])

    def test_audit_rejects_user_record_with_reserved_id(self):
        e = baseline()
        online(e, "sim_user_1", "sim_user_2", 1, "OK-1")
        rec = dataclasses.replace(e._records[-1], tx_id="S-" + "a" * 32)
        rec = dataclasses.replace(rec, record_hash=rec.compute_hash())
        e._records[-1] = rec
        e._tx_ids.discard("OK-1")
        e._tx_ids.add(rec.tx_id)
        with self.assertRaises(m.AuditIntegrityError) as ctx:
            e.verify_audit_log()
        self.assertIn("reserved", str(ctx.exception))


class V2Suigin3AllowanceDomainTests(unittest.TestCase):
    def test_allocate_token_rejected_by_release_and_vice_versa(self):
        e = baseline()
        alloc_tok = sign(e, "sim_user_1", "AL-D", "ALLOWANCE_ALLOCATE", "sim_user_1", "", 5)
        e.allocate_offline_allowance("sim_user_1", 5, tx_id="AL-D", auth_token=alloc_tok)
        replay = sign(e, "sim_user_1", "REL-D", "ALLOWANCE_ALLOCATE", "sim_user_1", "", 2)
        before = state(e)
        with self.assertRaises(m.AuthenticationError):
            e.release_offline_allowance("sim_user_1", 2, tx_id="REL-D", auth_token=replay)
        self.assertEqual(state(e), before)
        rel_tok = sign(e, "sim_user_1", "REL-D", "ALLOWANCE_RELEASE", "sim_user_1", "", 2)
        e.release_offline_allowance("sim_user_1", 2, tx_id="REL-D", auth_token=rel_tok)
        replay2 = sign(e, "sim_user_1", "AL-E", "ALLOWANCE_RELEASE", "sim_user_1", "", 1)
        before = state(e)
        with self.assertRaises(m.AuthenticationError):
            e.allocate_offline_allowance("sim_user_1", 1, tx_id="AL-E", auth_token=replay2)
        self.assertEqual(state(e), before)
        with self.assertRaises(m.MSTCError):
            e.sign("sim_user_1", "AL-F", "ALLOWANCE", "sim_user_1", "", 1)
        self.assertTrue(e.verify_audit_log()["ok"])




# ----------------------------------------------------------------------
# MSTC-001 v3 - SHAI Round 2 repairs (regression tests)
# ----------------------------------------------------------------------

class V3B1OperatorEnrolmentTests(unittest.TestCase):
    def setUp(self):
        self.secret = b"v3 enrolment secret 0123456789ab"
        self.auth = m.ApprovalAuthority(signing_key=b"v3 approval signing key 01234567",
                                        enrolment_secret=self.secret)

    def test_unauthenticated_enrolment_rejected(self):
        for proof in (None, "", "0" * 64, b"0" * 64, 5, True, EvilStr("0" * 64)):
            with self.assertRaises(m.AuthenticationError, msg=repr(proof)):
                self.auth.register_operator("Mallory", proof)
        with self.assertRaises(m.AuthenticationError):
            self.auth.register_operator("Mallory")  # proof is required
        self.assertEqual(self.auth.operators(), ())
        with self.assertRaises(m.ApprovalError):
            self.auth.issue_approval("Mallory", "DEV-A", "cancel")

    def test_wrong_key_or_wrong_operator_proof_rejected(self):
        wrong_key = m.ApprovalAuthority.sign_operator_enrolment(b"some other enrolment secret!!", "Mallory")
        with self.assertRaises(m.AuthenticationError):
            self.auth.register_operator("Mallory", wrong_key)
        signing_key_proof = m.ApprovalAuthority.sign_operator_enrolment(b"v3 approval signing key 01234567", "Mallory")
        with self.assertRaises(m.AuthenticationError):
            self.auth.register_operator("Mallory", signing_key_proof)
        # a proof issued for another operator cannot be reused for Mallory
        reused = m.ApprovalAuthority.sign_operator_enrolment(self.secret, "Mitch")
        with self.assertRaises(m.AuthenticationError):
            self.auth.register_operator("Mallory", reused)
        self.assertEqual(self.auth.operators(), ())

    def test_authenticated_enrolment_succeeds(self):
        proof = m.ApprovalAuthority.sign_operator_enrolment(self.secret, "Mitch")
        self.assertTrue(self.auth.register_operator("Mitch", proof))
        self.assertEqual(self.auth.operators(), ("Mitch",))
        token = self.auth.issue_approval("Mitch", "DEV-A", "cancel")
        self.assertEqual(self.auth.verify_approval(token, "DEV-A", "cancel"), "Mitch")
        with self.assertRaises(m.ApprovalError):
            self.auth.register_operator("Mitch", proof)  # already enrolled

    def test_enrolment_secret_rules(self):
        key = b"v3 approval signing key 01234567"
        for bad in (key, b"short", "v3 enrolment secret 0123456789ab"):
            with self.assertRaises(m.AuthenticationError, msg=repr(bad)):
                m.ApprovalAuthority(signing_key=key, enrolment_secret=bad)

        class BytesSub(bytes):
            pass
        with self.assertRaises(m.AuthenticationError):
            m.ApprovalAuthority(signing_key=key, enrolment_secret=BytesSub(b"x" * 32))

    def test_initial_operators_pre_enrolled(self):
        auth = m.ApprovalAuthority(initial_operators=("Mitch", "Hope"))
        self.assertEqual(auth.operators(), ("Hope", "Mitch"))
        with self.assertRaises(m.MSTCError):
            m.ApprovalAuthority(initial_operators=["Mitch"])
        with self.assertRaises(m.InvalidAccountError):
            m.ApprovalAuthority(initial_operators=("bad id",))

    def test_docstring_labels_simulation_grade_test_authority(self):
        doc = m.ApprovalAuthority.__doc__
        self.assertIn("SIMULATION-GRADE TRUSTED TEST AUTHORITY", doc)
        self.assertIn("NOT live external human identity", doc)


class V3F1CheckpointFileTests(unittest.TestCase):
    def rechain(self, records):
        prev = "0" * 64
        out = []
        for i, r in enumerate(records):
            r = dataclasses.replace(r, index=i, prev_hash=prev, record_hash="")
            r = dataclasses.replace(r, record_hash=r.compute_hash())
            out.append(r)
            prev = r.record_hash
        return out

    def test_save_load_verify_passes(self):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "checkpoint.json"
            cp = anchor.checkpoint(e)
            anchor.save_checkpoint_file(path, cp)
            anchor.save_checkpoint_file(str(path), cp)  # str path also accepted
            loaded = anchor.load_checkpoint_file(path)
            self.assertIs(type(loaded), m.AuditCheckpoint)
            self.assertEqual(loaded, cp)
            del cp  # in-memory checkpoint discarded
            online(e, "sim_user_1", "sim_user_2", 5, "F-1")
            self.assertTrue(anchor.verify_engine_against_file(e, path)["ok"])
            self.assertEqual([f.name for f in Path(d).iterdir()], ["checkpoint.json"])  # no temp files left

    def test_rollback_caught_by_file(self):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        early = (list(e._records), dict(e._balances_nu), set(e._tx_ids))
        online(e, "sim_user_1", "sim_user_2", 5, "F-1")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "checkpoint.json"
            anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            e._records, e._balances_nu, e._tx_ids = early
            self.assertTrue(e.verify_audit_log()["ok"])
            with self.assertRaises(m.AuditIntegrityError):
                anchor.verify_engine_against_file(e, path)

    def test_full_rewrite_caught_by_file(self):
        e = baseline()
        online(e, "sim_user_1", "sim_user_2", 5, "F-1")
        anchor = m.AuditCheckpointAnchor()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "checkpoint.json"
            anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            idx = [r.tx_id for r in e._records].index("F-1")
            recs = list(e._records)
            recs[idx] = dataclasses.replace(recs[idx], timestamp_utc="1999-01-01T00:00:00Z")
            e._records = self.rechain(recs)
            self.assertTrue(e.verify_audit_log()["ok"])
            with self.assertRaises(m.AuditIntegrityError):
                anchor.verify_engine_against_file(e, path)

    def test_tampered_truncated_or_missing_file_rejected(self):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "checkpoint.json"
            anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            good = path.read_bytes()
            data = json.loads(good)
            variants = []
            for key, value in (("record_count", 1), ("head_hash", "f" * 64), ("total_supply_nu", 5),
                               ("signature", "0" * 64), ("schema_version", 2), ("kind", "OTHER"),
                               ("record_count", True), ("head_hash", 5)):
                tampered = dict(data)
                tampered[key] = value
                variants.append(json.dumps(tampered, sort_keys=True, separators=(",", ":")).encode())
            extra = dict(data)
            extra["extra"] = 1
            variants.append(json.dumps(extra, sort_keys=True, separators=(",", ":")).encode())
            variants += [good[: len(good) // 2], b"", b"not json", b"[]", good + b" ",
                         json.dumps(data, indent=2).encode()]
            for raw in variants:
                path.write_bytes(raw)
                with self.assertRaises(m.AuditIntegrityError, msg=repr(raw[:60])):
                    anchor.load_checkpoint_file(path)
                with self.assertRaises(m.AuditIntegrityError):
                    anchor.verify_engine_against_file(e, path)
            path.write_bytes(good)
            with self.assertRaises(m.AuditIntegrityError):
                m.AuditCheckpointAnchor().load_checkpoint_file(path)  # different anchor key
            path.unlink()
            with self.assertRaises(m.AuditIntegrityError):
                anchor.load_checkpoint_file(path)

    def test_path_and_checkpoint_types(self):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        cp = anchor.checkpoint(e)

        class PathSub(type(Path())):
            pass

        class StrSub(str):
            pass
        with tempfile.TemporaryDirectory() as d:
            for bad in (None, 5, StrSub(str(Path(d) / "c.json")), PathSub(Path(d) / "c.json"), b"c.json", ""):
                with self.assertRaises(m.CheckpointError, msg=repr(bad)):
                    anchor.save_checkpoint_file(bad, cp)
                with self.assertRaises(m.CheckpointError, msg=repr(bad)):
                    anchor.load_checkpoint_file(bad)
            with self.assertRaises(m.CheckpointError):
                anchor.save_checkpoint_file(Path(d) / "c.json", dataclasses.replace(cp, signature="0" * 64))
            with self.assertRaises(m.CheckpointError):
                anchor.save_checkpoint_file(Path(d) / "c.json", dataclasses.asdict(cp))

    def test_recovery_procedure_documented(self):
        doc = m.AuditCheckpointAnchor.__doc__
        for phrase in ("recovery procedure", "save_checkpoint_file", "verify_engine_against_file",
                       "OUTSIDE the engine process memory"):
            self.assertIn(phrase, doc)


class V3A1DeviceScopedReadTests(unittest.TestCase):
    def setUp(self):
        self.e = alice_engine()
        e = self.e
        alloc(e, "alice", 10, "AL-1")
        offline(e, "alice", "bob", 7, "PA-1", device="phone_a")
        offline(e, "alice", "carol", 7, "PB-1", device="phone_b")

    def test_device_sees_only_its_own_pending(self):
        e = self.e
        self.assertEqual([p.tx_id for p in e.device_pending_transfers("alice", "phone_a")], ["PA-1"])
        self.assertEqual([p.tx_id for p in e.device_pending_transfers("alice", "phone_b")], ["PB-1"])
        self.assertEqual(e.device_visible_pending_nu("alice", "phone_a"), 7_000)
        self.assertEqual(sorted(p.tx_id for p in e.pending_transfers()), ["PA-1", "PB-1"])

    def test_device_sees_connected_pending_but_not_other_devices(self):
        e = self.e
        e.register_device("alice", "phone_c", b"alice phone_c device secret 1")
        self.assertEqual(e.device_pending_transfers("alice", "phone_c"), ())
        # connected submissions are impossible while devices are over the allowance, so reconcile first
        e.reconcile_offline_transfers()
        self.assertEqual(e.device_pending_transfers("alice", "phone_a"), ())

    def test_connected_pending_visible_to_each_device(self):
        e = alice_engine()
        alloc(e, "alice", 10, "AL-1")
        offline(e, "alice", "bob", 2, "CONN-1")
        offline(e, "alice", "carol", 3, "PA-1", device="phone_a")
        offline(e, "alice", "bob", 3, "PB-1", device="phone_b")
        self.assertEqual([p.tx_id for p in e.device_pending_transfers("alice", "phone_a")], ["CONN-1", "PA-1"])
        self.assertEqual([p.tx_id for p in e.device_pending_transfers("alice", "phone_b")], ["CONN-1", "PB-1"])

    def test_unregistered_cross_account_and_bad_ids_rejected(self):
        e = self.e
        e.register_device("bob", "bob_phone", b"bob bob_phone device secret 1")
        with self.assertRaises(m.AuthenticationError):
            e.device_pending_transfers("alice", "phone_z")  # unregistered
        with self.assertRaises(m.AuthenticationError):
            e.device_pending_transfers("alice", "bob_phone")  # registered to bob, not alice
        with self.assertRaises(m.AuthenticationError):
            e.device_visible_pending_nu("bob", "phone_a")
        with self.assertRaises(m.InvalidAccountError):
            e.device_pending_transfers("ghost", "phone_a")
        for bad in (None, "bad id", EvilStr("phone_a"), 3):
            with self.assertRaises(m.InvalidAccountError):
                e.device_pending_transfers("alice", bad)

    def test_corrupted_state_raises_on_device_read(self):
        e = self.e
        e._balances_nu["alice"] = 99_000
        with self.assertRaises(m.AuditIntegrityError):
            e.device_pending_transfers("alice", "phone_a")

    def test_single_engine_simulation_documented(self):
        self.assertIn("SINGLE-ENGINE SIMULATION", m.MSTCTransferEngine.__doc__)
        self.assertIn("device_pending_transfers()", m.MSTCTransferEngine.__doc__)
        self.assertIn("Authoritative reconciliation view", m.MSTCTransferEngine.pending_transfers.__doc__)




# ----------------------------------------------------------------------
# MSTC-001 v4 - SHAI Round 3 repairs + Hope/Pluto nits (regression tests)
# ----------------------------------------------------------------------

import errno
from unittest import mock


class V4F1CheckpointDurabilityTests(unittest.TestCase):
    def setup_saved(self, d):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        path = Path(d) / "checkpoint.json"
        anchor.save_checkpoint_file(path, anchor.checkpoint(e))
        return e, anchor, path

    def assertIntact(self, anchor, path, original, d):
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(anchor.load_checkpoint_file(path).record_count, 3)
        self.assertEqual(sorted(f.name for f in Path(d).iterdir()), ["checkpoint.json"])

    def test_write_failure_keeps_original_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as d:
            e, anchor, path = self.setup_saved(d)
            original = path.read_bytes()
            online(e, "sim_user_1", "sim_user_2", 1, "D-1")
            real_fdopen = os.fdopen

            class FailingWriter:
                def __init__(self, fh):
                    self.fh = fh

                def write(self, data):
                    self.fh.write(data[:5])
                    raise OSError(errno.EIO, "injected write failure")

                def __getattr__(self, name):
                    return getattr(self.fh, name)

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    self.fh.close()
                    return False

            with mock.patch("os.fdopen", lambda fd, mode: FailingWriter(real_fdopen(fd, mode))):
                with self.assertRaises(OSError):
                    anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            self.assertIntact(anchor, path, original, d)

    def test_temp_fsync_failure_keeps_original_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as d:
            e, anchor, path = self.setup_saved(d)
            original = path.read_bytes()
            online(e, "sim_user_1", "sim_user_2", 1, "D-1")

            def failing_fsync(fd):
                raise OSError(errno.EIO, "injected fsync failure")

            with mock.patch("os.fsync", failing_fsync):
                with self.assertRaises(OSError):
                    anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            self.assertIntact(anchor, path, original, d)

    def test_replace_failure_keeps_original_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as d:
            e, anchor, path = self.setup_saved(d)
            original = path.read_bytes()
            online(e, "sim_user_1", "sim_user_2", 1, "D-1")

            def failing_replace(src, dst):
                raise OSError(errno.EIO, "injected replace failure")

            with mock.patch("os.replace", failing_replace):
                with self.assertRaises(OSError):
                    anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            self.assertIntact(anchor, path, original, d)

    def test_directory_fsync_runs_after_replace(self):
        with tempfile.TemporaryDirectory() as d:
            e = baseline()
            anchor = m.AuditCheckpointAnchor()
            path = Path(d) / "checkpoint.json"
            events = []
            real_replace, real_dir = os.replace, m.AuditCheckpointAnchor._fsync_directory

            def spy_replace(src, dst):
                events.append("replace")
                return real_replace(src, dst)

            def spy_dir(parent):
                events.append(("dir_fsync", str(parent)))
                return real_dir(parent)

            with mock.patch("os.replace", spy_replace), \
                    mock.patch.object(m.AuditCheckpointAnchor, "_fsync_directory", staticmethod(spy_dir)):
                anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            self.assertEqual(events, ["replace", ("dir_fsync", d)])
            self.assertTrue(anchor.verify_engine_against_file(e, path)["ok"])

    @staticmethod
    def directory_fsync_supported(d):
        if os.name != "posix" or not hasattr(os, "O_DIRECTORY") or not hasattr(os, "fsync"):
            return False
        try:
            return m.AuditCheckpointAnchor._fsync_directory(Path(d)) is True
        except OSError:
            raise

    def test_directory_fsync_really_fsyncs_a_directory_fd(self):
        import stat
        with tempfile.TemporaryDirectory() as d:
            seen = []
            real_fsync = os.fsync

            def spy(fd):
                seen.append(stat.S_ISDIR(os.fstat(fd).st_mode))
                return real_fsync(fd)

            supported = self.directory_fsync_supported(d)
            with mock.patch("os.fsync", spy):
                result = m.AuditCheckpointAnchor._fsync_directory(Path(d))
            if supported:
                self.assertIs(result, True)
                self.assertEqual(seen, [True])
            else:
                self.assertIs(result, False)

    def test_simulated_unsupported_platform_falls_back_cleanly(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(os, "name", "nt"):
                self.assertIs(self.directory_fsync_supported(d), False)
            real_open = os.open
            calls = []

            def no_directory_open(*a, **k):
                if len(a) > 1 and a[1] & getattr(os, "O_DIRECTORY", 0) and getattr(os, "O_DIRECTORY", 0):
                    calls.append(a)
                    raise AttributeError("no directory fsync on this platform")
                return real_open(*a, **k)
            with mock.patch("os.open", no_directory_open):
                self.assertIs(m.AuditCheckpointAnchor._fsync_directory(Path(d)), False)
            self.assertEqual(len(calls), 1)
            for code in (errno.EINVAL, errno.EBADF, errno.ENOTSUP,
                         getattr(errno, "EOPNOTSUPP", errno.EINVAL),
                         getattr(errno, "ENOSYS", errno.EINVAL)):
                def unsupported_open(*a, code=code, **k):
                    if len(a) > 1 and a[1] & getattr(os, "O_DIRECTORY", 0) and getattr(os, "O_DIRECTORY", 0):
                        raise OSError(code, "unsupported")
                    return real_open(*a, **k)
                with mock.patch("os.open", unsupported_open):
                    self.assertIs(m.AuditCheckpointAnchor._fsync_directory(Path(d)), False)
            # The engine save path still works on an unsupported platform.
            e = baseline()
            anchor = m.AuditCheckpointAnchor()
            path = Path(d) / "checkpoint.json"
            with mock.patch("os.open", no_directory_open):
                anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            self.assertTrue(anchor.verify_engine_against_file(e, path)["ok"])

    def test_unsupported_directory_fsync_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            for code in (errno.EINVAL, errno.EBADF, errno.ENOTSUP,
                         getattr(errno, "EOPNOTSUPP", errno.EINVAL),
                         getattr(errno, "ENOSYS", errno.EINVAL)):
                def failing(fd, code=code):
                    raise OSError(code, "unsupported")
                with mock.patch("os.fsync", failing):
                    self.assertIs(m.AuditCheckpointAnchor._fsync_directory(Path(d)), False)

    def test_unexpected_directory_fsync_error_propagates_and_closes_fd(self):
        with tempfile.TemporaryDirectory() as d:
            closed = []
            real_close = os.close

            def failing(fd):
                raise OSError(errno.EIO, "disk error")

            def spy_close(fd):
                closed.append(fd)
                return real_close(fd)
            with mock.patch("os.fsync", failing), mock.patch("os.close", spy_close):
                with self.assertRaises(OSError):
                    m.AuditCheckpointAnchor._fsync_directory(Path(d))
            self.assertEqual(len(closed), 1)

    def test_durability_limits_documented(self):
        doc = m.AuditCheckpointAnchor.save_checkpoint_file.__doc__
        for phrase in ("Durability limits", "Windows", "write caches", "separately"):
            self.assertIn(phrase, doc)


class V4F1RecoveryWithNewAnchorTests(unittest.TestCase):
    def test_new_anchor_with_preserved_key_recovers_checkpoint(self):
        preserved_key = b"preserved anchor signing key 0123"
        e = baseline()
        early = (list(e._records), dict(e._balances_nu), set(e._tx_ids))  # 3 seed records
        online(e, "sim_user_1", "sim_user_2", 5, "R-NEW")
        anchor = m.AuditCheckpointAnchor(signing_key=preserved_key)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "checkpoint.json"
            anchor.save_checkpoint_file(path, anchor.checkpoint(e))  # anchors 4 records
            del anchor
            online(e, "sim_user_2", "sim_user_3", 5, "R-NEW-2")
            fresh = m.AuditCheckpointAnchor(signing_key=preserved_key)
            loaded = fresh.load_checkpoint_file(path)
            self.assertEqual(loaded.record_count, 4)
            self.assertTrue(fresh.verify_engine_against_file(e, path)["ok"])
            with self.assertRaises(m.CheckpointError):
                m.AuditCheckpointAnchor(signing_key=b"a different anchor key 0123456").load_checkpoint_file(path)

            # rollback to before the checkpoint, detected by the new anchor
            saved = (list(e._records), dict(e._balances_nu), set(e._tx_ids))
            e._records, e._balances_nu, e._tx_ids = early
            self.assertTrue(e.verify_audit_log()["ok"])
            with self.assertRaises(m.CheckpointError):
                fresh.verify_engine_against_file(e, path)
            e._records, e._balances_nu, e._tx_ids = saved

            # rewrite inside the checkpointed prefix, detected by the new anchor
            idx = [r.tx_id for r in e._records].index("R-NEW")
            recs = list(e._records)
            recs[idx] = dataclasses.replace(recs[idx], timestamp_utc="1999-01-01T00:00:00Z")
            prev = "0" * 64
            for i, r in enumerate(recs):
                r = dataclasses.replace(r, index=i, prev_hash=prev, record_hash="")
                r = dataclasses.replace(r, record_hash=r.compute_hash())
                recs[i] = r
                prev = r.record_hash
            e._records = recs
            self.assertTrue(e.verify_audit_log()["ok"])
            with self.assertRaises(m.CheckpointError):
                fresh.verify_engine_against_file(e, path)


class V4A1AuthenticatedDeviceReadTests(unittest.TestCase):
    DEVICES = {
        ("alice", "phone_a"): b"alice phone_a device secret",
        ("alice", "phone_b"): b"alice phone_b device secret",
        ("bob", "bob_phone"): b"bob bob_phone device secret 1",
    }

    def setUp(self):
        e = self.e = alice_engine()
        alloc(e, "alice", 10, "AL-1")
        for (acct, dev), secret in self.DEVICES.items():
            e.register_device(acct, dev, secret)
        offline(e, "alice", "bob", 7, "PA-1", device="phone_a")
        offline(e, "alice", "carol", 7, "PB-1", device="phone_b")
        self.tok_a = e.device_read_token("alice", "phone_a", self.DEVICES[("alice", "phone_a")])
        self.tok_b = e.device_read_token("alice", "phone_b", self.DEVICES[("alice", "phone_b")])
        self.tok_bob = e.device_read_token("bob", "bob_phone", self.DEVICES[("bob", "bob_phone")])

    def test_positive_authenticated_reads(self):
        e = self.e
        self.assertEqual([p.tx_id for p in e.authenticated_device_pending_transfers("alice", "phone_a", self.tok_a)],
                         ["PA-1"])
        self.assertEqual([p.tx_id for p in e.authenticated_device_pending_transfers("alice", "phone_b", self.tok_b)],
                         ["PB-1"])
        self.assertEqual(e.authenticated_device_visible_pending_nu("alice", "phone_a", self.tok_a), 7_000)
        self.assertEqual(e.authenticated_device_pending_transfers("alice", "phone_a", self.tok_a),
                         e.device_pending_transfers("alice", "phone_a"))

    def test_cannot_request_other_devices_view(self):
        e = self.e
        with self.assertRaises(m.AuthenticationError):
            e.authenticated_device_pending_transfers("alice", "phone_b", self.tok_a)
        with self.assertRaises(m.AuthenticationError):
            e.authenticated_device_visible_pending_nu("alice", "phone_b", self.tok_a)

    def test_wrong_cross_account_forged_and_bad_type_tokens_rejected(self):
        e = self.e
        tampered = ("0" if self.tok_a[0] != "0" else "1") + self.tok_a[1:]
        bad_tokens = (self.tok_b, self.tok_bob, tampered, "0" * 64, "", self.tok_a.upper(), self.tok_a[:-1],
                      None, b"0" * 64, 5, EvilStr(self.tok_a),
                      e.sign_device("alice", "phone_a", "PA-1", "alice", "bob", 7))
        for tok in bad_tokens:
            with self.assertRaises(m.AuthenticationError, msg=repr(tok)):
                e.authenticated_device_pending_transfers("alice", "phone_a", tok)
            with self.assertRaises(m.AuthenticationError, msg=repr(tok)):
                e.authenticated_device_visible_pending_nu("alice", "phone_a", tok)

    def test_unregistered_and_invalid_ids_rejected(self):
        e = self.e
        with self.assertRaises(m.AuthenticationError):
            e.authenticated_device_pending_transfers("alice", "phone_z", self.tok_a)
        with self.assertRaises(m.AuthenticationError):
            e.authenticated_device_pending_transfers("bob", "phone_a", self.tok_a)
        for bad in (None, 3, EvilStr("alice"), "bad id"):
            with self.assertRaises(m.InvalidAccountError):
                e.authenticated_device_pending_transfers(bad, "phone_a", self.tok_a)
            with self.assertRaises(m.InvalidAccountError):
                e.authenticated_device_pending_transfers("alice", bad, self.tok_a)

    def test_device_read_token_requires_device_secret(self):
        e = self.e
        for secret in (self.DEVICES[("alice", "phone_b")], b"wrong secret wrong secret", None, "text"):
            with self.assertRaises(m.AuthenticationError, msg=repr(secret)):
                e.device_read_token("alice", "phone_a", secret)
        with self.assertRaises(m.AuthenticationError):
            e.device_read_token("alice", "phone_z", self.DEVICES[("alice", "phone_a")])

    def test_safety_violation_rejected(self):
        e = self.e
        for flag, value in SAFETY_MUTATIONS:
            old = getattr(m, flag)
            setattr(m, flag, value)
            try:
                with self.assertRaises(m.SafetyViolationError):
                    e.authenticated_device_pending_transfers("alice", "phone_a", self.tok_a)
                with self.assertRaises(m.SafetyViolationError):
                    e.authenticated_device_visible_pending_nu("alice", "phone_a", self.tok_a)
                with self.assertRaises(m.SafetyViolationError):
                    e.device_read_token("alice", "phone_a", self.DEVICES[("alice", "phone_a")])
            finally:
                setattr(m, flag, old)

    def test_corrupted_ledger_rejected(self):
        e = self.e
        e._balances_nu["alice"] = 1
        with self.assertRaises(m.AuditIntegrityError):
            e.authenticated_device_pending_transfers("alice", "phone_a", self.tok_a)

    def test_filtering_vs_authenticated_reads_documented(self):
        for doc in (m.__doc__, m.MSTCTransferEngine.device_pending_transfers.__doc__,
                    m.MSTCTransferEngine.device_visible_pending_nu.__doc__):
            self.assertIn("SINGLE-ENGINE", doc)
            self.assertIn("DEVICE-SCOPED FILTERING", doc)
        self.assertIn("NOT authenticated device isolation", m.__doc__)
        self.assertIn("SINGLE-ENGINE SIMULATION", m.MSTCTransferEngine.__doc__)
        for doc in (m.MSTCTransferEngine.authenticated_device_pending_transfers.__doc__,
                    m.MSTCTransferEngine.authenticated_device_visible_pending_nu.__doc__):
            self.assertIn("not hardware-backed remote attestation", doc)
        self.assertIn("raises CheckpointError", m.AuditCheckpointAnchor.load_checkpoint_file.__doc__)


# ----------------------------------------------------------------------
# MSTC-001 v5 - SHAI Round 4 repairs (regression tests)
# ----------------------------------------------------------------------


class V5CheckpointDurabilitySemanticsTests(unittest.TestCase):
    def setup_saved(self, d):
        e = baseline()
        anchor = m.AuditCheckpointAnchor()
        path = Path(d) / "checkpoint.json"
        anchor.save_checkpoint_file(path, anchor.checkpoint(e))
        online(e, "sim_user_1", "sim_user_2", 1, "V5-1")
        return e, anchor, path

    def assert_new_present(self, e, anchor, path, d, new_count):
        self.assertEqual(anchor.load_checkpoint_file(path).record_count, new_count)
        self.assertTrue(anchor.verify_engine_against_file(e, path)["ok"])
        self.assertEqual(sorted(f.name for f in Path(d).iterdir()), ["checkpoint.json"])

    def test_durability_error_is_checkpoint_error_subclass(self):
        self.assertTrue(issubclass(m.CheckpointDurabilityError, m.CheckpointError))

    def test_post_replace_directory_eio_raises_durability_error_new_checkpoint_present(self):
        with tempfile.TemporaryDirectory() as d:
            e, anchor, path = self.setup_saved(d)
            new_cp = anchor.checkpoint(e)
            real_replace, real_fsync = os.replace, os.fsync
            state = {"replaced": False}

            def spy_replace(src, dst):
                out = real_replace(src, dst)
                state["replaced"] = True
                return out

            def dir_eio(fd):
                if state["replaced"]:
                    raise OSError(errno.EIO, "injected directory fsync failure")
                return real_fsync(fd)

            with mock.patch("os.replace", spy_replace), mock.patch("os.fsync", dir_eio):
                with self.assertRaises(m.CheckpointDurabilityError) as ctx:
                    anchor.save_checkpoint_file(path, new_cp)
            err = ctx.exception
            self.assertIs(err.replaced, True)
            self.assertEqual(str(err.path), str(path))
            self.assertIs(type(err.__cause__), OSError)
            self.assertEqual(err.__cause__.errno, errno.EIO)
            self.assertIn("replaced on disk", str(err))
            self.assert_new_present(e, anchor, path, d, new_cp.record_count)

    def test_pre_replace_eio_is_not_durability_error_original_intact(self):
        with tempfile.TemporaryDirectory() as d:
            e = baseline()
            anchor = m.AuditCheckpointAnchor()
            path = Path(d) / "checkpoint.json"
            anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            original = path.read_bytes()
            online(e, "sim_user_1", "sim_user_2", 1, "V5-2")

            def failing_replace(src, dst):
                raise OSError(errno.EIO, "injected replace failure")
            with mock.patch("os.replace", failing_replace):
                with self.assertRaises(OSError) as ctx:
                    anchor.save_checkpoint_file(path, anchor.checkpoint(e))
            self.assertNotIsInstance(ctx.exception, m.CheckpointDurabilityError)
            self.assertEqual(path.read_bytes(), original)

    def test_unsupported_errnos_return_false(self):
        with tempfile.TemporaryDirectory() as d:
            for code in (errno.EINVAL, errno.EBADF, errno.ENOTSUP,
                         getattr(errno, "EOPNOTSUPP", errno.EINVAL),
                         getattr(errno, "ENOSYS", errno.EINVAL)):
                def failing(fd, code=code):
                    raise OSError(code, "unsupported")
                with mock.patch("os.fsync", failing):
                    self.assertIs(m.AuditCheckpointAnchor._fsync_directory(Path(d)), False)

    def test_permission_errors_propagate_from_directory_fsync_and_close_fd(self):
        for code in (errno.EPERM, errno.EACCES):
            for where in ("open", "fsync"):
                with tempfile.TemporaryDirectory() as d:
                    closed = []
                    real_close = os.close

                    def spy_close(fd):
                        closed.append(fd)
                        return real_close(fd)

                    def denied(*a, **k):
                        raise OSError(code, "permission denied")
                    target = "os.open" if where == "open" else "os.fsync"
                    with mock.patch(target, denied), mock.patch("os.close", spy_close):
                        with self.assertRaises(PermissionError):
                            m.AuditCheckpointAnchor._fsync_directory(Path(d))
                    self.assertEqual(len(closed), 1 if where == "fsync" else 0)

    def test_permission_errors_after_replace_become_durability_error(self):
        for code in (errno.EPERM, errno.EACCES):
            for where in ("open", "fsync"):
                with tempfile.TemporaryDirectory() as d:
                    e, anchor, path = self.setup_saved(d)
                    new_cp = anchor.checkpoint(e)
                    real_replace, real_fsync, real_open = os.replace, os.fsync, os.open
                    state = {"replaced": False}

                    def spy_replace(src, dst):
                        out = real_replace(src, dst)
                        state["replaced"] = True
                        return out

                    def denied_fsync(fd):
                        if state["replaced"]:
                            raise OSError(code, "permission denied")
                        return real_fsync(fd)

                    def denied_open(*a, **k):
                        if state["replaced"]:
                            raise OSError(code, "permission denied")
                        return real_open(*a, **k)
                    target, fn = ("os.fsync", denied_fsync) if where == "fsync" else ("os.open", denied_open)
                    with mock.patch("os.replace", spy_replace), mock.patch(target, fn):
                        with self.assertRaises(m.CheckpointDurabilityError) as ctx:
                            anchor.save_checkpoint_file(path, new_cp)
                    self.assertIs(ctx.exception.replaced, True)
                    self.assertIs(type(ctx.exception.__cause__), PermissionError)
                    self.assertEqual(ctx.exception.__cause__.errno, code)
                    self.assert_new_present(e, anchor, path, d, new_cp.record_count)

    def test_durability_semantics_documented(self):
        doc = m.AuditCheckpointAnchor.save_checkpoint_file.__doc__
        for phrase in ("CheckpointDurabilityError", "replaced=True", "intact", "NEW checkpoint"):
            self.assertIn(phrase, doc)


if __name__ == "__main__":
    unittest.main()
