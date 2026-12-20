"""Tests for MSTC-001 (Multi-Mode Synth Token Credit Share - Atomic Transfer Engine).

Simulation only. 144 HOLD preserved. Standard library only.
"""

import dataclasses
import hashlib
import hmac
import threading
import unittest

import mstc_transfer_engine as m
import synth_token_credit as stc


def baseline(**kw):
    return m.MSTCTransferEngine.from_v10_baseline(**kw)


def sign(e, signer, tx, mode, s, r, amt):
    return e.sign(signer, tx, mode, s, r, amt)


def online(e, s, r, amt, tx, auth="auto"):
    if auth == "auto":
        auth = e.sign(s, tx, "ONLINE", s, r, amt)
    return e.transfer_online(s, r, amt, tx_id=tx, auth_token=auth)


def alloc(e, a, amt, tx):
    return e.allocate_offline_allowance(a, amt, tx_id=tx, auth_token=e.sign(a, tx, "ALLOWANCE", a, "", amt))


def offline(e, s, r, amt, tx, device=None):
    if device is None:
        return e.submit_offline_transfer(s, r, amt, tx_id=tx, auth_token=e.sign(s, tx, "OFFLINE", s, r, amt))
    return e.record_device_offline_transfer(
        s, r, amt, tx_id=tx, auth_token=e.sign(s, tx, "OFFLINE_DEVICE", s, r, amt), device_id=device)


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
        forged = sign(e, "sim_user_2", "ALLOC-3", "ALLOWANCE", "sim_user_1", "", 1)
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
                                                     auth_token=connected_sig, device_id="phone_a"))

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
        self.assertRejectedUnchanged(m.OfflineAllowanceError,
                                     lambda: offline(e, "sim_user_1", "sim_user_3", 1, "OFF-R", device="phone_b"))
        # and it cannot be released back to online spending
        self.assertRejectedUnchanged(
            m.OfflineAllowanceError,
            lambda: e.release_offline_allowance("sim_user_1", 1, tx_id="REL-1",
                                                auth_token=sign(e, "sim_user_1", "REL-1", "ALLOWANCE",
                                                                "sim_user_1", "", 1)))
        # nor spent online (reserved)
        self.assertRejectedUnchanged(m.InsufficientBalanceError, lambda: online(e, "sim_user_1", "sim_user_2", 26, "ON-P"))
        self.assertEqual(e.get_balance_nu("sim_user_1"), 35_000)  # pending: nothing moved yet
        self.assertEqual(len(e.pending_offline()), 1)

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
            self.assertRejectedUnchanged(m.MSTCError,
                                         lambda: e.resolve_quarantine("DEV-A", decision="cancel", **kw))
        self.assertRejectedUnchanged(m.MSTCError, lambda: e.resolve_quarantine(
            "DEV-A", decision="drop", human_approved=True, approved_by="Mitch"))

    def test_quarantine_resolution_cancel_then_settle(self):
        e = self.e
        offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
        offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
        e.reconcile_offline_transfers()
        # settling DEV-B while DEV-A is still held would exceed the 10 STC allowance
        self.assertRejectedUnchanged(m.OfflineAllowanceError, lambda: e.resolve_quarantine(
            "DEV-B", decision="settle", human_approved=True, approved_by="Mitch"))
        e.resolve_quarantine("DEV-A", decision="cancel", human_approved=True, approved_by="Mitch")
        self.assertTrue(e.verify_audit_log()["ok"])
        e.resolve_quarantine("DEV-B", decision="settle", human_approved=True, approved_by="Mitch")
        self.assertEqual(e.quarantined(), ())
        self.assertEqual(e.all_balances_nu(), {"sim_user_1": 28_000, "sim_user_2": 40_000, "sim_user_3": 32_000})
        self.assertEqual(e.total_supply_nu(), 100_000)
        self.assertTrue(e.verify_audit_log()["ok"])
        self.assertRejectedUnchanged(m.MSTCError, lambda: e.resolve_quarantine(
            "DEV-B", decision="cancel", human_approved=True, approved_by="Mitch"))

    def test_release_unused_allowance(self):
        e = self.e
        e.release_offline_allowance("sim_user_1", 4, tx_id="REL-OK",
                                    auth_token=sign(e, "sim_user_1", "REL-OK", "ALLOWANCE", "sim_user_1", "", 4))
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


if __name__ == "__main__":
    unittest.main()
