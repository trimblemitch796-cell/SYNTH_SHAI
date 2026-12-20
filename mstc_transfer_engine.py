"""
SYNTH_SHAI - MSTC-001 Multi-Mode Synth Token Credit Share: Atomic Transfer Engine.

Simulation-only credit sharing for offline testing and learning. Not money, not
cryptocurrency, no real-money execution, no external transfers, no redemption.
144 HOLD preserved. Human authority remains final.

What MSTC-001 does (beginner summary):
  * Keeps simulated accounts whose balances are whole integer nanounits
    (1 STC = 1,000 NU). No floats are ever used.
  * Moves simulated credits between accounts ONLINE with an atomic transfer:
    every check (including the balance check) happens while holding one lock,
    and if anything fails, everything is rolled back exactly as it was.
  * Lets an account reserve a preallocated OFFLINE spending allowance, record
    signed pending offline transfers against it, and settle or quarantine them
    when connectivity returns (reconcile).
  * Writes every event to a frozen SHA-256 hash-chained audit log that can be
    replayed and checked by verify_audit_log().

Kept separate from MSTC-002 (credit classification) on purpose: this engine
only moves credits; it never creates or classifies them.
Standard library only.
"""

import hashlib
import hmac
import json
import re
import secrets
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

PROJECT_NAME = "SYNTH_SHAI"
TOKEN_NAME = "Synth Token Credit"
TOKEN_SYMBOL = "STC"
ENGINE_NAME = "MSTC-001 Atomic Transfer Engine"
UNITS_PER_CREDIT = 1000

HOLD_144 = True
REAL_MONEY_ENABLED = False
EXTERNAL_TRANSFERS_ENABLED = False
REDEMPTION_ENABLED = False
SIMULATION_ONLY = True

GENESIS_HASH = "0" * 64
SCHEMA_VERSION = 1

MODE_ONLINE = "ONLINE"
MODE_OFFLINE = "OFFLINE"
MODE_OFFLINE_DEVICE = "OFFLINE_DEVICE"
MODE_ALLOWANCE = "ALLOWANCE"
MODE_INTERNAL = "INTERNAL"

ACTION_SEED = "SEED"
ACTION_TRANSFER_ONLINE = "TRANSFER_ONLINE"
ACTION_ALLOWANCE_ALLOCATE = "ALLOWANCE_ALLOCATE"
ACTION_ALLOWANCE_RELEASE = "ALLOWANCE_RELEASE"
ACTION_OFFLINE_PENDING = "OFFLINE_PENDING"
ACTION_OFFLINE_SETTLED = "OFFLINE_SETTLED"
ACTION_OFFLINE_QUARANTINED = "OFFLINE_QUARANTINED"
ACTION_OFFLINE_CANCELLED = "OFFLINE_CANCELLED"

_ID_PATTERN = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_HASH_PATTERN = re.compile(r"\A[0-9a-f]{64}\Z")


# ------------------------------------------------------------------
# Errors
# ------------------------------------------------------------------

class MSTCError(Exception):
    """Base error for the MSTC simulation."""


class SafetyViolationError(MSTCError):
    """Raised when a safety invariant (144 HOLD, simulation only, no real money) is broken."""


class InvalidAmountError(MSTCError, ValueError):
    """Raised for non-integer, boolean, float, zero, negative or otherwise invalid amounts."""


class InvalidAccountError(MSTCError):
    """Raised for malformed account/tx IDs, unknown accounts or duplicate accounts."""


class InvalidRecipientError(MSTCError, ValueError):
    """Raised when the sender and the receiver are the same account."""


class AuthenticationError(MSTCError):
    """Raised when a transfer's authentication token is missing, malformed or forged."""


class InsufficientBalanceError(MSTCError):
    """Raised when the sender's available (unreserved) balance is too small."""


class DuplicateTransactionError(MSTCError):
    """Raised when a tx_id has already been used (replay protection)."""


class OfflineAllowanceError(MSTCError):
    """Raised when an offline allowance is exceeded or cannot be allocated/released."""


class SimulatedCrashError(MSTCError):
    """Raised by the test-only crash hook to prove that a failed transfer rolls back."""


class AuditIntegrityError(MSTCError):
    """Raised by verify_audit_log() when the ledger or its audit log does not check out."""


# ------------------------------------------------------------------
# Safety boundary
# ------------------------------------------------------------------

def assert_safety_invariants():
    """Stop everything unless every safety flag is exactly as defined (checked on each operation)."""
    if HOLD_144 is not True:
        raise SafetyViolationError("HOLD_144 must be True: 144 HOLD preserved.")
    if SIMULATION_ONLY is not True:
        raise SafetyViolationError("SIMULATION_ONLY must be True: MSTC is simulation only.")
    if REAL_MONEY_ENABLED is not False:
        raise SafetyViolationError("REAL_MONEY_ENABLED must be False: MSTC is not money.")
    if EXTERNAL_TRANSFERS_ENABLED is not False:
        raise SafetyViolationError("EXTERNAL_TRANSFERS_ENABLED must be False: no external transfers.")
    if REDEMPTION_ENABLED is not False:
        raise SafetyViolationError("REDEMPTION_ENABLED must be False: redemption is disabled.")
    return True


# ------------------------------------------------------------------
# Validation helpers (exact types only; literal patterns)
# ------------------------------------------------------------------

def _require_positive_int(value, name):
    # bool is a subclass of int in Python, so the exact-type check rejects it.
    if type(value) is not int:
        raise InvalidAmountError(f"{name} must be a whole number (int), got {type(value).__name__}.")
    if value <= 0:
        raise InvalidAmountError(f"{name} must be greater than zero, got {value}.")
    return value


def _require_non_negative_int(value, name):
    if type(value) is not int:
        raise InvalidAmountError(f"{name} must be a whole number (int), got {type(value).__name__}.")
    if value < 0:
        raise InvalidAmountError(f"{name} cannot be negative, got {value}.")
    return value


def stc_to_nu(amount_stc):
    """Convert whole STC to NU exactly: 1 STC = 1,000 NU (literal scale)."""
    _require_positive_int(amount_stc, "amount_stc")
    return amount_stc * 1000


def format_nu_as_stc(amount_nu):
    """Show an NU amount as STC with 3 decimals, using integers only (e.g. 1500 -> '1.500 STC')."""
    if type(amount_nu) is not int:
        raise InvalidAmountError("amount_nu must be a whole number (int).")
    if amount_nu < 0:
        raise InvalidAmountError("amount_nu cannot be negative.")
    whole, part = divmod(amount_nu, 1000)
    return f"{whole}.{part:03d} STC"


def _require_id(value, name):
    # The pattern is written as a literal here so reassigning the module global
    # _ID_PATTERN cannot loosen ID validation.
    if type(value) is not str or re.fullmatch(r"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z", value) is None:
        raise InvalidAccountError(
            f"{name} must be 1-64 characters: letters, digits, '_', '.' or '-', starting with a letter or digit."
        )
    return value


def _is_valid_id(value):
    return type(value) is str and re.fullmatch(r"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z", value) is not None


def _is_hash(value):
    return type(value) is str and re.fullmatch(r"\A[0-9a-f]{64}\Z", value) is not None


def _require_secret(secret_key):
    if type(secret_key) is bytes:
        key = secret_key
    elif type(secret_key) is str:
        key = secret_key.encode("utf-8")
    else:
        raise AuthenticationError(
            f"secret_key must be bytes or text, got {type(secret_key).__name__}."
        )
    if len(key) < 16:
        raise AuthenticationError("secret_key must be at least 16 bytes long.")
    return key


def _utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _auth_message(tx_id, mode, sender, receiver, amount_nu):
    """Canonical bytes that an authentication token signs: (tx_id, mode, sender, receiver, amount_nu)."""
    canonical = json.dumps(
        {"tx_id": tx_id, "mode": mode, "sender": sender, "receiver": receiver, "amount_nu": amount_nu},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    )
    return canonical.encode("utf-8")


def _compute_auth(secret, tx_id, mode, sender, receiver, amount_nu):
    return hmac.new(secret, _auth_message(tx_id, mode, sender, receiver, amount_nu), "sha256").hexdigest()


# ------------------------------------------------------------------
# Audit record
# ------------------------------------------------------------------

@dataclass(frozen=True)
class MSTCTransferRecord:
    """One immutable, auditable entry in the hash-chained MSTC audit log.

    sender / receiver / device_id are "" when an action does not use them
    (for example a SEED record has no sender).
    """

    index: int
    tx_id: str
    action: str
    mode: str
    sender: str
    receiver: str
    device_id: str
    ref_tx_id: str
    amount_stc: int
    amount_nu: int
    auth_token: str
    timestamp_utc: str
    prev_hash: str
    record_hash: str

    def hashed_fields(self):
        data = asdict(self)
        data.pop("record_hash")
        return data

    def compute_hash(self):
        canonical = json.dumps(
            self.hashed_fields(), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()



@dataclass(frozen=True)
class _PendingOffline:
    """A signed offline transfer waiting for reconciliation."""

    tx_id: str
    sender: str
    receiver: str
    device_id: str
    amount_nu: int
    auth_token: str
    connected: bool


@dataclass(frozen=True)
class _Quarantined:
    """An offline transfer held for reconciliation after a conflict."""

    tx_id: str
    sender: str
    receiver: str
    device_id: str
    amount_nu: int
    auth_token: str
    reason: str


class MSTCTransferEngine:
    """Simulation-only MSTC-001 transfer engine.

    All state-changing operations run under one re-entrant lock, verify the
    whole ledger first, validate everything before touching state, and roll
    back completely if anything goes wrong.
    """

    def __init__(self):
        assert_safety_invariants()
        self._lock = threading.RLock()
        self._accounts = {}          # account_id -> secret key (bytes)
        self._balances_nu = {}       # account_id -> balance in NU
        self._allowances_nu = {}     # account_id -> reserved offline allowance in NU
        self._pending = []           # list of _PendingOffline
        self._quarantine = []        # list of _Quarantined
        self._records = []           # list of MSTCTransferRecord
        self._tx_ids = set()         # every tx_id ever used
        self._seeded_nu = 0          # total NU seeded (the supply transfers must conserve)
        self._fault_after_debit = None  # test-only crash hook (callable or None)

    # ---------------- read-only views ----------------

    @property
    def records(self):
        """Read-only view of the audit log (a tuple)."""
        with self._lock:
            return tuple(self._records) if type(self._records) is list else self._records

    def accounts(self):
        with self._lock:
            return tuple(sorted(self._accounts)) if type(self._accounts) is dict else ()

    def all_balances_nu(self):
        with self._lock:
            return dict(self._balances_nu)

    def get_balance_nu(self, account_id):
        _require_id(account_id, "account_id")
        with self._lock:
            if account_id not in self._balances_nu:
                raise InvalidAccountError(f"unknown account {account_id!r}")
            return self._balances_nu[account_id]

    def get_balance_stc(self, account_id):
        return format_nu_as_stc(self.get_balance_nu(account_id))

    def get_allowance_nu(self, account_id):
        """Offline allowance still reserved for this account (NU)."""
        _require_id(account_id, "account_id")
        with self._lock:
            if account_id not in self._balances_nu:
                raise InvalidAccountError(f"unknown account {account_id!r}")
            return self._allowances_nu.get(account_id, 0)

    def get_available_nu(self, account_id):
        """Balance the account may spend online: balance minus reserved offline allowance."""
        _require_id(account_id, "account_id")
        with self._lock:
            if account_id not in self._balances_nu:
                raise InvalidAccountError(f"unknown account {account_id!r}")
            return self._balances_nu[account_id] - self._allowances_nu.get(account_id, 0)

    def total_supply_nu(self):
        with self._lock:
            return sum(self._balances_nu.values())

    def pending_offline(self):
        with self._lock:
            return tuple(self._pending)

    def quarantined(self):
        with self._lock:
            return tuple(self._quarantine)

    # ---------------- internal helpers ----------------

    def _check_state_types(self):
        """Exact container types for every internal container (subclasses/tuples rejected)."""
        for name, value, expected in (
            ("accounts", self._accounts, dict),
            ("balances", self._balances_nu, dict),
            ("allowances", self._allowances_nu, dict),
            ("pending offline list", self._pending, list),
            ("quarantine ledger", self._quarantine, list),
            ("audit log", self._records, list),
            ("tx_id index", self._tx_ids, set),
        ):
            if type(value) is not expected:
                raise AuditIntegrityError(f"{name} is not a plain {expected.__name__}")

    def _snapshot(self):
        return (
            dict(self._accounts), dict(self._balances_nu), dict(self._allowances_nu),
            list(self._pending), list(self._quarantine), list(self._records),
            set(self._tx_ids), self._seeded_nu,
        )

    def _restore(self, snap):
        (accounts, balances, allowances, pending, quarantine, records, tx_ids, seeded) = snap
        self._accounts = accounts
        self._balances_nu = balances
        self._allowances_nu = allowances
        self._pending = pending
        self._quarantine = quarantine
        self._records = records
        self._tx_ids = tx_ids
        self._seeded_nu = seeded

    def _append_record(self, tx_id, action, mode, sender, receiver, device_id, amount_nu, auth_token,
                       ref_tx_id=""):
        prev_hash = self._records[-1].record_hash if self._records else "0" * 64
        fields = dict(
            index=len(self._records),
            tx_id=tx_id,
            action=action,
            mode=mode,
            sender=sender,
            receiver=receiver,
            device_id=device_id,
            ref_tx_id=ref_tx_id,
            amount_stc=amount_nu // 1000,
            amount_nu=amount_nu,
            auth_token=auth_token,
            timestamp_utc=_utc_now_iso(),
            prev_hash=prev_hash,
        )
        draft = MSTCTransferRecord(record_hash="", **fields)
        record = MSTCTransferRecord(record_hash=draft.compute_hash(), **fields)
        self._records.append(record)
        self._tx_ids.add(tx_id)
        return record

    def _verify_auth(self, signer, auth_token, tx_id, mode, sender, receiver, amount_nu):
        """Check the HMAC-SHA256 token made with signer's secret. Constant-time compare."""
        if type(auth_token) is not str:
            raise AuthenticationError(
                f"authentication token must be text, got {type(auth_token).__name__}."
            )
        if re.fullmatch(r"\A[0-9a-f]{64}\Z", auth_token) is None:
            raise AuthenticationError("authentication token is not a 64-character lowercase hex HMAC.")
        secret = self._accounts.get(signer)
        if type(secret) is not bytes:
            raise AuthenticationError(f"no authentication key for {signer!r}.")
        expected = _compute_auth(secret, tx_id, mode, sender, receiver, amount_nu)
        if not hmac.compare_digest(expected, auth_token):
            raise AuthenticationError("authentication failed: token does not match this transfer.")
        return True

    def _require_account(self, account_id, name):
        _require_id(account_id, name)
        if account_id not in self._accounts:
            raise InvalidAccountError(f"unknown {name} {account_id!r}")
        return account_id

    def _require_unused_tx(self, tx_id):
        _require_id(tx_id, "tx_id")
        if tx_id in self._tx_ids:
            raise DuplicateTransactionError(f"tx_id {tx_id!r} already exists; nothing was changed.")
        return tx_id

    def _pending_nu_for(self, sender, device_id=None):
        total = 0
        for p in self._pending:
            if p.sender == sender and (device_id is None or p.device_id == device_id):
                total += p.amount_nu
        return total

    def _quarantined_nu_for(self, sender):
        return sum(q.amount_nu for q in self._quarantine if q.sender == sender)

    def set_fault_hook_for_tests(self, hook):
        """TEST ONLY: call hook() right after the debit, to prove full rollback on a crash."""
        if hook is not None and not callable(hook):
            raise MSTCError("fault hook must be callable or None.")
        with self._lock:
            self._fault_after_debit = hook

    # ---------------- account layer ----------------

    def register_account(self, account_id, initial_balance_stc=0, secret_key=None, tx_id=None):
        """Create a simulated account holding initial_balance_stc seeded credits.

        Seeding adds to the simulated supply and is recorded as a SEED audit event.
        If secret_key is None a random 32-byte simulation key is created.
        """
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            _require_id(account_id, "account_id")
            _require_non_negative_int(initial_balance_stc, "initial_balance_stc")
            if account_id in self._accounts:
                raise InvalidAccountError(f"account {account_id!r} already exists")
            if tx_id is None:
                tx_id = f"SEED-{account_id}"
                if len(tx_id) > 64:
                    tx_id = "SEED-" + hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:32]
            self._require_unused_tx(tx_id)
            key = secrets.token_bytes(32) if secret_key is None else _require_secret(secret_key)
            amount_nu = initial_balance_stc * 1000
            snap = self._snapshot()
            try:
                self._accounts[account_id] = key
                self._balances_nu[account_id] = amount_nu
                self._allowances_nu[account_id] = 0
                self._seeded_nu += amount_nu
                record = self._append_record(
                    tx_id, "SEED", "INTERNAL", "", account_id, "", amount_nu, ""
                )
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return record

    @classmethod
    def from_v10_baseline(cls, secret_keys=None):
        """Seed a new engine from the verified STC v10 baseline (100 STC / 100,000 NU).

        Rebuilds the v10 ledger exactly as the v10 Step 2/3 demos do (read-only use of
        synth_token_credit.py), verifies it, and checks the baseline figures before seeding:
        sim_user_1 35 STC, sim_user_2 40 STC, sim_user_3 25 STC, total 100,000 NU.
        secret_keys: optional dict account_id -> secret for the three accounts.
        """
        assert_safety_invariants()
        import synth_token_credit as stc

        v10 = stc.CreditGenerator()
        v10.generate("sim_user_1", 100, human_approved=True, approved_by="Mitch", tx_id="TX-GEN-0001",
                     reason="Step 2 milestone: first simulated generation")
        for tx_id, recipient, amount in (("TX-DIST-0001", "sim_user_2", 40), ("TX-DIST-0002", "sim_user_3", 25)):
            v10.distribute("sim_user_1", recipient, amount, human_approved=True, approved_by="Mitch",
                           tx_id=tx_id, reason="Step 3 experiment: simulated distribution")
        v10.verify_audit_log()
        balances = v10.all_balances_nu()
        expected = {"sim_user_1": 35 * 1000, "sim_user_2": 40 * 1000, "sim_user_3": 25 * 1000}
        if type(balances) is not dict or balances != expected or v10.total_supply_nu() != 100_000:
            raise AuditIntegrityError("v10 baseline does not match 100 STC / 100,000 NU (35/40/25)")
        if secret_keys is None:
            secret_keys = {}
        if type(secret_keys) is not dict:
            raise MSTCError("secret_keys must be a plain dict")
        engine = cls()
        for account_id in ("sim_user_1", "sim_user_2", "sim_user_3"):
            engine.register_account(
                account_id,
                initial_balance_stc=balances[account_id] // 1000,
                secret_key=secret_keys.get(account_id),
                tx_id=f"MSTC-SEED-{account_id}",
            )
        if engine.total_supply_nu() != 100_000:
            raise AuditIntegrityError("seeded MSTC supply does not equal the v10 baseline 100,000 NU")
        engine.verify_audit_log()
        return engine

    def sign(self, signer, tx_id, mode, sender, receiver, amount_stc):
        """Simulation helper: make signer's HMAC-SHA256 token for a transfer (amount in whole STC)."""
        assert_safety_invariants()
        with self._lock:
            self._require_account(signer, "signer")
            _require_id(tx_id, "tx_id")
            if type(mode) is not str or mode not in ("ONLINE", "OFFLINE", "OFFLINE_DEVICE", "ALLOWANCE"):
                raise MSTCError("mode must be ONLINE, OFFLINE, OFFLINE_DEVICE or ALLOWANCE.")
            _require_id(sender, "sender")
            if type(receiver) is not str:
                raise InvalidAccountError("receiver must be text.")
            if receiver != "":
                _require_id(receiver, "receiver")
            amount_nu = stc_to_nu(amount_stc)
            return _compute_auth(self._accounts[signer], tx_id, mode, sender, receiver, amount_nu)

    # ---------------- online authoritative transfer ----------------

    def share_credit(self, sender, receiver, amount, *, tx_id, auth_token):
        """Online atomic transfer of whole STC from sender to receiver (see transfer_online)."""
        return self.transfer_online(sender, receiver, amount, tx_id=tx_id, auth_token=auth_token)

    def transfer_online(self, sender, receiver, amount, *, tx_id, auth_token):
        """Move amount (whole STC) from sender to receiver, atomically, under the engine lock.

        The balance check runs INSIDE the lock, so two transfers at the same moment
        are handled one after the other and can never both spend the same credits.
        Returns the audit record on success; raises an MSTCError and leaves the
        ledger exactly as it was on any failure.
        """
        assert_safety_invariants()
        with self._lock:
            # Never build on a corrupted ledger.
            self.verify_audit_log()

            # ---- validation (no state changes yet) ----
            self._require_account(sender, "sender")
            self._require_account(receiver, "receiver")
            if sender == receiver:
                raise InvalidRecipientError("sender and receiver must be different (no self-transfers).")
            amount_nu = stc_to_nu(amount)
            self._require_unused_tx(tx_id)
            self._verify_auth(sender, auth_token, tx_id, "ONLINE", sender, receiver, amount_nu)

            supply_before = sum(self._balances_nu.values())
            sender_before = self._balances_nu[sender]
            receiver_before = self._balances_nu[receiver]
            available = sender_before - self._allowances_nu.get(sender, 0)
            if available < amount_nu:
                raise InsufficientBalanceError(
                    f"{sender} has {available} NU available online but tried to send {amount_nu} NU; "
                    "nothing was changed."
                )

            # ---- atomic section with full rollback ----
            snap = self._snapshot()
            try:
                self._balances_nu[sender] = sender_before - amount_nu          # debit
                hook = self._fault_after_debit
                if hook is not None:
                    hook()                                                      # test-only crash point
                self._balances_nu[receiver] = self._balances_nu[receiver] + amount_nu  # credit

                # Accounting invariants, checked before commit.
                supply_after = sum(self._balances_nu.values())
                sender_after = self._balances_nu[sender]
                receiver_after = self._balances_nu[receiver]
                debit = sender_before - sender_after
                credit = receiver_after - receiver_before
                if not (supply_before == supply_after):
                    raise AuditIntegrityError("invariant failed: total supply changed")
                if not (sender_before + receiver_before == sender_after + receiver_after):
                    raise AuditIntegrityError("invariant failed: sender + receiver balances changed")
                if not (debit == credit == amount_nu):
                    raise AuditIntegrityError("invariant failed: debit does not equal credit")
                if sender_after < 0 or receiver_after < 0:
                    raise AuditIntegrityError("invariant failed: negative balance")

                record = self._append_record(
                    tx_id, "TRANSFER_ONLINE", "ONLINE", sender, receiver, "", amount_nu, auth_token
                )
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return record

    # ---------------- offline restricted mode ----------------

    def allocate_offline_allowance(self, account_id, amount, *, tx_id, auth_token):
        """Reserve amount (whole STC) of account_id's available balance for offline spending."""
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            self._require_account(account_id, "account_id")
            amount_nu = stc_to_nu(amount)
            self._require_unused_tx(tx_id)
            self._verify_auth(account_id, auth_token, tx_id, "ALLOWANCE", account_id, "", amount_nu)
            available = self._balances_nu[account_id] - self._allowances_nu.get(account_id, 0)
            if available < amount_nu:
                raise InsufficientBalanceError(
                    f"{account_id} has {available} NU available but tried to reserve {amount_nu} NU offline."
                )
            snap = self._snapshot()
            try:
                self._allowances_nu[account_id] = self._allowances_nu.get(account_id, 0) + amount_nu
                record = self._append_record(
                    tx_id, "ALLOWANCE_ALLOCATE", "ALLOWANCE", account_id, "", "", amount_nu, auth_token
                )
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return record

    def release_offline_allowance(self, account_id, amount, *, tx_id, auth_token):
        """Give back unused offline allowance (not pending or quarantined) to online spending."""
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            self._require_account(account_id, "account_id")
            amount_nu = stc_to_nu(amount)
            self._require_unused_tx(tx_id)
            self._verify_auth(account_id, auth_token, tx_id, "ALLOWANCE", account_id, "", amount_nu)
            free = (self._allowances_nu.get(account_id, 0) - self._pending_nu_for(account_id)
                    - self._quarantined_nu_for(account_id))
            if free < amount_nu:
                raise OfflineAllowanceError(
                    f"{account_id} has only {free} NU of unused offline allowance to release."
                )
            snap = self._snapshot()
            try:
                self._allowances_nu[account_id] -= amount_nu
                record = self._append_record(
                    tx_id, "ALLOWANCE_RELEASE", "ALLOWANCE", account_id, "", "", amount_nu, auth_token
                )
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return record

    def _submit_offline(self, sender, receiver, amount, tx_id, auth_token, device_id, connected):
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            self._require_account(sender, "sender")
            self._require_account(receiver, "receiver")
            if sender == receiver:
                raise InvalidRecipientError("sender and receiver must be different (no self-transfers).")
            amount_nu = stc_to_nu(amount)
            _require_id(device_id, "device_id")
            self._require_unused_tx(tx_id)
            mode = "OFFLINE" if connected else "OFFLINE_DEVICE"
            self._verify_auth(sender, auth_token, tx_id, mode, sender, receiver, amount_nu)

            allowance = self._allowances_nu.get(sender, 0)
            if connected:
                # Connected submission: the authoritative ledger sees every pending transfer.
                remaining = allowance - self._pending_nu_for(sender) - self._quarantined_nu_for(sender)
            else:
                # Disconnected device: it only knows its own local pending transfers, so it
                # can only enforce its own local limit. Conflicts with other devices are
                # detected later, at reconciliation.
                # It does see transfers already recorded while connected (and its own), but not
                # transfers made by other disconnected devices.
                visible = sum(p.amount_nu for p in self._pending
                              if p.sender == sender and (p.connected or p.device_id == device_id))
                remaining = allowance - visible - self._quarantined_nu_for(sender)
            if remaining < amount_nu:
                raise OfflineAllowanceError(
                    f"{sender} has {remaining} NU of offline allowance left but tried to send "
                    f"{amount_nu} NU offline; nothing was changed."
                )
            # The reserved allowance is backed by the balance (checked by the audit replay too).
            if self._balances_nu[sender] < self._pending_nu_for(sender) + amount_nu:
                raise InsufficientBalanceError(f"{sender} balance cannot back this offline transfer.")

            snap = self._snapshot()
            try:
                self._pending.append(_PendingOffline(
                    tx_id=tx_id, sender=sender, receiver=receiver, device_id=device_id,
                    amount_nu=amount_nu, auth_token=auth_token, connected=connected,
                ))
                record = self._append_record(
                    tx_id, "OFFLINE_PENDING", mode, sender, receiver, device_id, amount_nu, auth_token
                )
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return record

    def submit_offline_transfer(self, sender, receiver, amount, *, tx_id, auth_token, device_id="local"):
        """Record a signed offline transfer while connected to the authoritative ledger (pending)."""
        return self._submit_offline(sender, receiver, amount, tx_id, auth_token, device_id, True)

    def record_device_offline_transfer(self, sender, receiver, amount, *, tx_id, auth_token, device_id):
        """Record a signed offline transfer made by a disconnected device (pending).

        The device can only check its own local spending against the allowance, so
        two disconnected devices may together exceed it. reconcile_offline_transfers()
        detects that and quarantines the conflicting transfers.
        """
        _require_id(device_id, "device_id")
        return self._submit_offline(sender, receiver, amount, tx_id, auth_token, device_id, False)

    def _settle_pending(self, p, new_tx_id):
        self._balances_nu[p.sender] -= p.amount_nu
        self._balances_nu[p.receiver] += p.amount_nu
        self._allowances_nu[p.sender] -= p.amount_nu
        self._pending.remove(p)
        return self._append_record(
            new_tx_id, "OFFLINE_SETTLED", "OFFLINE", p.sender, p.receiver, p.device_id, p.amount_nu, p.auth_token,
            ref_tx_id=p.tx_id,
        )

    def _quarantine_pending(self, p, new_tx_id, reason):
        self._pending.remove(p)
        self._quarantine.append(_Quarantined(
            tx_id=p.tx_id, sender=p.sender, receiver=p.receiver, device_id=p.device_id,
            amount_nu=p.amount_nu, auth_token=p.auth_token, reason=reason,
        ))
        return self._append_record(
            new_tx_id, "OFFLINE_QUARANTINED", "OFFLINE", p.sender, p.receiver, p.device_id, p.amount_nu,
            p.auth_token, ref_tx_id=p.tx_id,
        )

    @staticmethod
    def _derived_id(prefix, ref_tx_id):
        """Deterministic tx_id for a settlement/quarantine/resolution record of ref_tx_id."""
        return prefix + "-" + hashlib.sha256((prefix + ":" + ref_tx_id).encode("utf-8")).hexdigest()[:32]

    def reconcile_offline_transfers(self):
        """Reconnection: settle valid pending offline transfers; quarantine conflicts.

        For each sender, if all pending offline transfers together fit inside the
        reserved allowance (and the balance), they settle in submission order.
        Otherwise the conflicting ones are quarantined for reconciliation: nothing
        moves, no supply changes, and the quarantined amount stays reserved.
        Returns {"settled": [...tx_ids...], "quarantined": [...tx_ids...]}.
        """
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            snap = self._snapshot()
            settled, quarantined = [], []
            try:
                supply_before = sum(self._balances_nu.values())
                senders = []
                for p in self._pending:
                    if p.sender not in senders:
                        senders.append(p.sender)
                for sender in senders:
                    group = [p for p in self._pending if p.sender == sender]
                    allowance = self._allowances_nu.get(sender, 0) - self._quarantined_nu_for(sender)
                    total = sum(p.amount_nu for p in group)
                    devices = set(p.device_id for p in group)
                    conflict = total > allowance or total > self._balances_nu[sender]
                    if conflict:
                        reason = (
                            f"offline transfers from {len(devices)} device(s) total {total} NU, "
                            f"above the reserved allowance of {allowance} NU"
                        )
                        for p in group:
                            self._quarantine_pending(p, self._derived_id("Q", p.tx_id), reason)
                            quarantined.append(p.tx_id)
                    else:
                        for p in group:
                            self._settle_pending(p, self._derived_id("S", p.tx_id))
                            settled.append(p.tx_id)
                if sum(self._balances_nu.values()) != supply_before:
                    raise AuditIntegrityError("invariant failed: reconciliation changed total supply")
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return {"settled": settled, "quarantined": quarantined}

    def resolve_quarantine(self, tx_id, *, decision, human_approved, approved_by):
        """Human decision on a quarantined offline transfer: "settle" or "cancel".

        Needs explicit human approval (human_approved=True and a non-empty approved_by).
        Settling still requires the transfer to fit the sender's allowance and balance.
        """
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            if human_approved is not True:
                raise MSTCError("Resolving quarantine needs human_approved=True.")
            if type(approved_by) is not str or not approved_by.strip():
                raise MSTCError("Resolving quarantine needs a non-empty approved_by.")
            if type(decision) is not str or decision not in ("settle", "cancel"):
                raise MSTCError('decision must be "settle" or "cancel".')
            _require_id(tx_id, "tx_id")
            match = [q for q in self._quarantine if q.tx_id == tx_id]
            if not match:
                raise MSTCError(f"no quarantined offline transfer with tx_id {tx_id!r}")
            q = match[0]
            new_id = self._derived_id("R", q.tx_id)
            if new_id in self._tx_ids:
                raise MSTCError("quarantined transfer was already resolved")
            snap = self._snapshot()
            try:
                if decision == "settle":
                    others_held = self._pending_nu_for(q.sender) + self._quarantined_nu_for(q.sender) - q.amount_nu
                    if (self._allowances_nu.get(q.sender, 0) - others_held < q.amount_nu
                            or self._balances_nu[q.sender] < q.amount_nu):
                        raise OfflineAllowanceError("quarantined transfer does not fit the allowance.")
                    self._quarantine.remove(q)
                    self._balances_nu[q.sender] -= q.amount_nu
                    self._balances_nu[q.receiver] += q.amount_nu
                    self._allowances_nu[q.sender] -= q.amount_nu
                    self._append_record(new_id, "OFFLINE_SETTLED", "OFFLINE", q.sender, q.receiver,
                                        q.device_id, q.amount_nu, q.auth_token, ref_tx_id=q.tx_id)
                else:
                    self._quarantine.remove(q)
                    self._append_record(new_id, "OFFLINE_CANCELLED", "OFFLINE", q.sender, q.receiver,
                                        q.device_id, q.amount_nu, q.auth_token, ref_tx_id=q.tx_id)
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return new_id

    # ---------------- audit verification ----------------

    def verify_audit_log(self):
        """Replay every audit record in order and check everything. Raises on failure.

        Fail-closed: any corrupted in-memory state ends in AuditIntegrityError,
        never an uncaught TypeError/AttributeError.
        """
        assert_safety_invariants()
        try:
            errors = self._audit_errors()
        except Exception as exc:  # last-resort guard
            errors = [f"audit log could not be checked: {type(exc).__name__}: {exc}"]
        if errors:
            raise AuditIntegrityError("; ".join(errors))
        return {"ok": True, "records_checked": len(self._records), "errors": []}

    def _audit_errors(self):
        errors = []
        for name, value, expected in (
            ("accounts", self._accounts, dict),
            ("balances", self._balances_nu, dict),
            ("allowances", self._allowances_nu, dict),
            ("pending offline list", self._pending, list),
            ("quarantine ledger", self._quarantine, list),
            ("audit log", self._records, list),
            ("tx_id index", self._tx_ids, set),
        ):
            if type(value) is not expected:
                errors.append(f"{name} is not a plain {expected.__name__}")
        if errors:
            return errors

        accounts = self._accounts
        for acc, key in accounts.items():
            if not _is_valid_id(acc):
                errors.append("accounts: invalid account id")
            if type(key) is not bytes or len(key) < 16:
                errors.append(f"accounts: bad key for {acc!r}")

        balances = {}
        allowances = {}
        pending = []       # offline transfers waiting for reconciliation (replayed)
        quarantine = []    # offline transfers held for reconciliation (replayed)
        originals = {}     # original offline tx_id -> entry, for every offline transfer ever submitted
        seeded = 0
        seen = set()
        expected_prev = "0" * 64

        def pend_sum(sender, device=None):
            return sum(p["amount_nu"] for p in pending
                       if p["sender"] == sender and (device is None or p["device_id"] == device))

        def quar_sum(sender):
            return sum(q["amount_nu"] for q in quarantine if q["sender"] == sender)

        def same_transfer(entry, rec):
            return (entry["sender"], entry["receiver"], entry["device_id"], entry["amount_nu"],
                    entry["auth_token"]) == (rec.sender, rec.receiver, rec.device_id, rec.amount_nu,
                                             rec.auth_token)

        def auth_ok(rec, signed_tx_id, mode):
            key = accounts.get(rec.sender)
            if type(key) is not bytes or not _is_hash(rec.auth_token) or type(signed_tx_id) is not str:
                return False
            expected = _compute_auth(key, signed_tx_id, mode, rec.sender, rec.receiver, rec.amount_nu)
            return hmac.compare_digest(expected, rec.auth_token)

        for i, rec in enumerate(self._records):
            if type(rec) is not MSTCTransferRecord:
                errors.append(f"record {i}: not an exact MSTCTransferRecord")
                expected_prev = None
                continue
            tx_label = rec.tx_id if type(rec.tx_id) is str else f"<{type(rec.tx_id).__name__}>"
            where = f"record {i} ({tx_label})"

            if type(rec.index) is not int or rec.index != i:
                errors.append(f"{where}: index is not {i}")

            # hash chain
            if not _is_hash(rec.prev_hash):
                errors.append(f"{where}: prev_hash is not a 64-character lowercase hex SHA-256")
            if expected_prev is None or rec.prev_hash != expected_prev:
                errors.append(f"{where}: prev_hash does not match the previous record")
            if not _is_hash(rec.record_hash):
                errors.append(f"{where}: record_hash is not a 64-character lowercase hex SHA-256")
            else:
                try:
                    recomputed = MSTCTransferRecord.compute_hash(rec)
                except Exception:
                    recomputed = None
                if recomputed != rec.record_hash:
                    errors.append(f"{where}: record_hash does not match the record contents")
            expected_prev = rec.record_hash if type(rec.record_hash) is str else None

            # tx_id (validate before using it in a set)
            if not _is_valid_id(rec.tx_id):
                errors.append(f"{where}: invalid tx_id")
            else:
                if rec.tx_id in seen:
                    errors.append(f"{where}: duplicate tx_id")
                seen.add(rec.tx_id)

            # field types
            text_ok = True
            for fname in ("action", "mode", "sender", "receiver", "device_id", "ref_tx_id",
                          "auth_token", "timestamp_utc"):
                if type(getattr(rec, fname)) is not str:
                    errors.append(f"{where}: {fname} must be text")
                    text_ok = False
            amount_ok = type(rec.amount_nu) is int and type(rec.amount_stc) is int
            if not amount_ok:
                errors.append(f"{where}: amounts must be whole numbers")
            elif rec.amount_nu < 0 or rec.amount_nu != rec.amount_stc * 1000:
                errors.append(f"{where}: amount_nu must be >= 0 and equal amount_stc * 1000")
                amount_ok = False
            if not text_ok or not amount_ok:
                continue

            action = rec.action
            if action not in ("SEED", "TRANSFER_ONLINE", "ALLOWANCE_ALLOCATE", "ALLOWANCE_RELEASE",
                              "OFFLINE_PENDING", "OFFLINE_SETTLED", "OFFLINE_QUARANTINED",
                              "OFFLINE_CANCELLED"):
                errors.append(f"{where}: unknown action {action!r}")
                continue
            if action != "SEED" and rec.amount_nu <= 0:
                errors.append(f"{where}: amount must be greater than zero")
                continue
            derived = action in ("OFFLINE_SETTLED", "OFFLINE_QUARANTINED", "OFFLINE_CANCELLED")
            if derived:
                if not _is_valid_id(rec.ref_tx_id):
                    errors.append(f"{where}: invalid ref_tx_id")
                    continue
            elif rec.ref_tx_id != "":
                errors.append(f"{where}: ref_tx_id must be empty for {action}")

            if action == "SEED":
                if rec.mode != "INTERNAL" or rec.sender != "" or rec.device_id != "" or rec.auth_token != "":
                    errors.append(f"{where}: malformed SEED record")
                if not _is_valid_id(rec.receiver) or rec.receiver in balances:
                    errors.append(f"{where}: SEED receiver invalid or already seeded")
                    continue
                if rec.receiver not in accounts:
                    errors.append(f"{where}: SEED for an unknown account")
                balances[rec.receiver] = rec.amount_nu
                allowances[rec.receiver] = 0
                seeded += rec.amount_nu
                continue

            if rec.sender not in balances:
                errors.append(f"{where}: unknown sender")
                continue

            if action == "TRANSFER_ONLINE":
                if rec.mode != "ONLINE" or rec.device_id != "":
                    errors.append(f"{where}: malformed TRANSFER_ONLINE record")
                if rec.receiver not in balances:
                    errors.append(f"{where}: unknown receiver")
                    continue
                if rec.sender == rec.receiver:
                    errors.append(f"{where}: self-transfer")
                    continue
                if not auth_ok(rec, rec.tx_id, "ONLINE"):
                    errors.append(f"{where}: authentication token does not verify")
                if balances[rec.sender] - allowances[rec.sender] < rec.amount_nu:
                    errors.append(f"{where}: sender available balance would go negative")
                    continue
                balances[rec.sender] -= rec.amount_nu
                balances[rec.receiver] += rec.amount_nu

            elif action in ("ALLOWANCE_ALLOCATE", "ALLOWANCE_RELEASE"):
                if rec.mode != "ALLOWANCE" or rec.receiver != "" or rec.device_id != "":
                    errors.append(f"{where}: malformed allowance record")
                if not auth_ok(rec, rec.tx_id, "ALLOWANCE"):
                    errors.append(f"{where}: authentication token does not verify")
                if action == "ALLOWANCE_ALLOCATE":
                    if balances[rec.sender] - allowances[rec.sender] < rec.amount_nu:
                        errors.append(f"{where}: allowance exceeds available balance")
                        continue
                    allowances[rec.sender] += rec.amount_nu
                else:
                    free = allowances[rec.sender] - pend_sum(rec.sender) - quar_sum(rec.sender)
                    if free < rec.amount_nu:
                        errors.append(f"{where}: release exceeds unused allowance")
                        continue
                    allowances[rec.sender] -= rec.amount_nu

            elif action == "OFFLINE_PENDING":
                if rec.mode not in ("OFFLINE", "OFFLINE_DEVICE"):
                    errors.append(f"{where}: malformed OFFLINE_PENDING mode")
                    continue
                if rec.receiver not in balances:
                    errors.append(f"{where}: unknown receiver")
                    continue
                if rec.sender == rec.receiver:
                    errors.append(f"{where}: self-transfer")
                    continue
                if not _is_valid_id(rec.device_id):
                    errors.append(f"{where}: invalid device_id")
                    continue
                if not auth_ok(rec, rec.tx_id, rec.mode):
                    errors.append(f"{where}: authentication token does not verify")
                if rec.mode == "OFFLINE":
                    remaining = allowances[rec.sender] - pend_sum(rec.sender) - quar_sum(rec.sender)
                else:
                    visible = sum(p["amount_nu"] for p in pending if p["sender"] == rec.sender
                                  and (p["connected"] or p["device_id"] == rec.device_id))
                    remaining = allowances[rec.sender] - visible - quar_sum(rec.sender)
                if remaining < rec.amount_nu:
                    errors.append(f"{where}: offline transfer exceeds the offline allowance")
                    continue
                if balances[rec.sender] < pend_sum(rec.sender) + rec.amount_nu:
                    errors.append(f"{where}: offline transfer is not backed by the sender balance")
                    continue
                entry = {"tx_id": rec.tx_id, "sender": rec.sender, "receiver": rec.receiver,
                         "device_id": rec.device_id, "amount_nu": rec.amount_nu,
                         "auth_token": rec.auth_token, "connected": rec.mode == "OFFLINE",
                         "mode": rec.mode}
                pending.append(entry)
                originals[rec.tx_id] = entry

            elif action == "OFFLINE_QUARANTINED":
                if rec.mode != "OFFLINE":
                    errors.append(f"{where}: malformed OFFLINE_QUARANTINED mode")
                entry = originals.get(rec.ref_tx_id)
                if entry is None or entry not in pending or not same_transfer(entry, rec):
                    errors.append(f"{where}: OFFLINE_QUARANTINED without a matching pending offline transfer")
                    continue
                if rec.tx_id != MSTCTransferEngine._derived_id("Q", rec.ref_tx_id):
                    errors.append(f"{where}: quarantine tx_id is not derived from ref_tx_id")
                # the original signature (made over the original offline tx_id and its mode)
                if not auth_ok(rec, rec.ref_tx_id, entry["mode"]):
                    errors.append(f"{where}: authentication token does not verify")
                pending.remove(entry)
                quarantine.append(entry)

            elif action == "OFFLINE_SETTLED":
                if rec.mode != "OFFLINE":
                    errors.append(f"{where}: malformed OFFLINE_SETTLED mode")
                entry = originals.get(rec.ref_tx_id)
                if entry is None or not same_transfer(entry, rec):
                    errors.append(f"{where}: OFFLINE_SETTLED without a matching offline transfer")
                    continue
                if entry in pending:
                    if rec.tx_id != MSTCTransferEngine._derived_id("S", rec.ref_tx_id):
                        errors.append(f"{where}: settlement tx_id is not derived from ref_tx_id")
                    pending.remove(entry)
                elif entry in quarantine:
                    if rec.tx_id != MSTCTransferEngine._derived_id("R", rec.ref_tx_id):
                        errors.append(f"{where}: resolution tx_id is not derived from ref_tx_id")
                    quarantine.remove(entry)
                else:
                    errors.append(f"{where}: offline transfer was already settled or cancelled")
                    continue
                if not auth_ok(rec, rec.ref_tx_id, entry["mode"]):
                    errors.append(f"{where}: authentication token does not verify")
                if rec.receiver not in balances:
                    errors.append(f"{where}: unknown receiver")
                    continue
                if allowances[rec.sender] - quar_sum(rec.sender) < rec.amount_nu \
                        or balances[rec.sender] < rec.amount_nu:
                    errors.append(f"{where}: settlement exceeds allowance or balance")
                    continue
                balances[rec.sender] -= rec.amount_nu
                balances[rec.receiver] += rec.amount_nu
                allowances[rec.sender] -= rec.amount_nu

            elif action == "OFFLINE_CANCELLED":
                if rec.mode != "OFFLINE":
                    errors.append(f"{where}: malformed OFFLINE_CANCELLED mode")
                entry = originals.get(rec.ref_tx_id)
                if entry is None or entry not in quarantine or not same_transfer(entry, rec):
                    errors.append(f"{where}: OFFLINE_CANCELLED without a matching quarantined transfer")
                    continue
                if rec.tx_id != MSTCTransferEngine._derived_id("R", rec.ref_tx_id):
                    errors.append(f"{where}: resolution tx_id is not derived from ref_tx_id")
                if not auth_ok(rec, rec.ref_tx_id, entry["mode"]):
                    errors.append(f"{where}: authentication token does not verify")
                quarantine.remove(entry)

        # ---- compare replay with live state ----
        for name, live in (("balances", self._balances_nu), ("allowances", self._allowances_nu)):
            for k, v in live.items():
                if not _is_valid_id(k):
                    errors.append(f"{name}: invalid account id")
                if type(v) is not int or v < 0:
                    errors.append(f"{name}: value for {k!r} must be a whole number >= 0")
        if any(type(t) is not str for t in self._tx_ids):
            errors.append("tx_id index contains a non-text tx_id")
        elif seen != self._tx_ids:
            errors.append("tx_id index does not match the audit log")
        if type(self._seeded_nu) is not int or self._seeded_nu != seeded:
            errors.append("seeded supply does not match the audit log")
        if set(balances) != set(accounts):
            errors.append("accounts do not match seeded accounts in the audit log")
        if self._balances_nu != balances:
            errors.append("balances do not match the audit log")
        if self._allowances_nu != allowances:
            errors.append("offline allowances do not match the audit log")
        if all(type(v) is int for v in self._balances_nu.values()):
            if sum(self._balances_nu.values()) != seeded:
                errors.append("total supply does not equal seeded supply (conservation of supply)")
        for acc in balances:
            if allowances.get(acc, 0) > balances.get(acc, 0):
                errors.append(f"offline allowance for {acc!r} exceeds its balance")

        live_pending = []
        for p in self._pending:
            if type(p) is not _PendingOffline:
                errors.append("pending offline list contains a non-exact entry")
                continue
            if (type(p.amount_nu) is not int or type(p.connected) is not bool
                    or any(type(x) is not str for x in (p.tx_id, p.sender, p.receiver, p.device_id, p.auth_token))):
                errors.append("pending offline entry has a field of the wrong type")
                continue
            live_pending.append({"tx_id": p.tx_id, "sender": p.sender, "receiver": p.receiver,
                                 "device_id": p.device_id, "amount_nu": p.amount_nu,
                                 "auth_token": p.auth_token, "connected": p.connected})
        replay_pending = [{k: p[k] for k in ("tx_id", "sender", "receiver", "device_id", "amount_nu",
                                             "auth_token", "connected")} for p in pending]
        if live_pending != replay_pending:
            errors.append("pending offline transfers do not match the audit log")
        live_quar = []
        for q in self._quarantine:
            if type(q) is not _Quarantined:
                errors.append("quarantine ledger contains a non-exact entry")
                continue
            if (type(q.amount_nu) is not int
                    or any(type(x) is not str for x in (q.tx_id, q.sender, q.receiver, q.device_id,
                                                       q.auth_token, q.reason))):
                errors.append("quarantine entry has a field of the wrong type")
                continue
            live_quar.append((q.tx_id, q.sender, q.receiver, q.device_id, q.amount_nu, q.auth_token))
        replay_quar = [(q["tx_id"], q["sender"], q["receiver"], q["device_id"], q["amount_nu"], q["auth_token"])
                       for q in quarantine]
        if live_quar != replay_quar:
            errors.append("quarantine ledger does not match the audit log")
        return errors


# ------------------------------------------------------------------
# Self-check: MSTC-001 T01-T14 (simulation only)
# ------------------------------------------------------------------

def _rejected(func, error_type):
    try:
        func()
    except error_type:
        return True
    except MSTCError:
        return False
    return False


def run_self_check():
    """Run the 14 MSTC-001 specification checks T01-T14 on fresh simulated engines."""
    print("SYNTH_SHAI - MSTC-001 ATOMIC TRANSFER ENGINE (simulation only)")
    print("144 HOLD:", HOLD_144, "| Simulation only:", SIMULATION_ONLY, "| Real money:", REAL_MONEY_ENABLED,
          "| External transfers:", EXTERNAL_TRANSFERS_ENABLED, "| Redemption:", REDEMPTION_ENABLED)
    print("Seeded from the verified STC v10 baseline: 100 STC / 100,000 NU")
    results = []

    def fresh():
        return MSTCTransferEngine.from_v10_baseline()

    def state(e):
        return (e.all_balances_nu(), e.records, dict(e._allowances_nu), e.pending_offline(), e.quarantined())

    def check(label, ok):
        results.append(bool(ok))
        print(f"  {label}: {'PASS' if ok else 'FAIL'}")

    def online(e, s, r, amt, tx, auth=None):
        if auth is None:
            auth = e.sign(s, tx, "ONLINE", s, r, amt) if type(amt) is int and amt > 0 else "0" * 64
        return e.transfer_online(s, r, amt, tx_id=tx, auth_token=auth)

    # T01
    e = fresh()
    sb, rb, supply = e.get_balance_nu("sim_user_1"), e.get_balance_nu("sim_user_2"), e.total_supply_nu()
    rec = online(e, "sim_user_1", "sim_user_2", 10, "T01")
    sa, ra = e.get_balance_nu("sim_user_1"), e.get_balance_nu("sim_user_2")
    check("T01 valid transfer of 10 STC", sb - sa == ra - rb == 10_000 and supply == e.total_supply_nu()
          and sb + rb == sa + ra and e.verify_audit_log()["ok"] and rec.action == "TRANSFER_ONLINE")

    for label, amt in (("T02 zero amount", 0), ("T03 negative amount", -5),
                       ("T04 boolean amount", True), ("T05 insufficient balance", 36)):
        e = fresh()
        before = state(e)
        check(label + " rejected, unchanged", _rejected(lambda: online(e, "sim_user_1", "sim_user_2", amt, "TX"),
                                                     (InsufficientBalanceError if amt == 36 else InvalidAmountError))
              and state(e) == before)

    e = fresh()
    before = state(e)
    check("T06 sender equals receiver rejected, unchanged",
          _rejected(lambda: online(e, "sim_user_1", "sim_user_1", 5, "TX"), InvalidRecipientError)
          and state(e) == before)

    e = fresh()
    before = state(e)
    forged = e.sign("sim_user_2", "TX", "ONLINE", "sim_user_1", "sim_user_2", 5)
    check("T07 invalid authentication rejected, unchanged",
          _rejected(lambda: online(e, "sim_user_1", "sim_user_2", 5, "TX", forged), AuthenticationError)
          and _rejected(lambda: e.transfer_online("sim_user_1", "sim_user_2", 5, tx_id="TX", auth_token=None),
                        AuthenticationError)
          and state(e) == before)

    e = fresh()
    online(e, "sim_user_1", "sim_user_2", 5, "DUP")
    before = state(e)
    check("T08 duplicate transaction ID rejected, unchanged",
          _rejected(lambda: online(e, "sim_user_1", "sim_user_2", 5, "DUP"), DuplicateTransactionError)
          and state(e) == before)

    e = fresh()
    before = state(e)

    def crash():
        raise SimulatedCrashError("simulated crash after debit")
    e.set_fault_hook_for_tests(crash)
    crashed = _rejected(lambda: online(e, "sim_user_1", "sim_user_2", 5, "CRASH"), SimulatedCrashError)
    e.set_fault_hook_for_tests(None)
    check("T09 crash after debit fully rolled back",
          crashed and state(e) == before and "CRASH" not in e._tx_ids)

    e = fresh()
    barrier = threading.Barrier(2)
    outcomes = []

    def worker(tx):
        auth = e.sign("sim_user_1", tx, "ONLINE", "sim_user_1", "sim_user_2", 21)  # 60% of 35 STC
        barrier.wait()
        try:
            e.transfer_online("sim_user_1", "sim_user_2", 21, tx_id=tx, auth_token=auth)
            outcomes.append("ok")
        except InsufficientBalanceError:
            outcomes.append("rejected")
    threads = [threading.Thread(target=worker, args=(f"RACE-{n}",)) for n in (1, 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    check("T10 two simultaneous transfers: no overspending",
          sorted(outcomes) == ["ok", "rejected"] and e.get_balance_nu("sim_user_1") == 14_000
          and e.total_supply_nu() == 100_000 and e.verify_audit_log()["ok"])

    def with_allowance(amount=10):
        e = fresh()
        e.allocate_offline_allowance("sim_user_1", amount, tx_id="ALLOC",
                                     auth_token=e.sign("sim_user_1", "ALLOC", "ALLOWANCE", "sim_user_1", "", amount))
        return e

    def offline(e, s, r, amt, tx, device=None):
        mode = "OFFLINE" if device is None else "OFFLINE_DEVICE"
        auth = e.sign(s, tx, mode, s, r, amt)
        if device is None:
            return e.submit_offline_transfer(s, r, amt, tx_id=tx, auth_token=auth)
        return e.record_device_offline_transfer(s, r, amt, tx_id=tx, auth_token=auth, device_id=device)

    e = with_allowance(10)
    before = state(e)
    check("T11 offline allowance exceeded rejected, unchanged",
          _rejected(lambda: offline(e, "sim_user_1", "sim_user_2", 11, "OFF-1"), OfflineAllowanceError)
          and state(e) == before)

    e = with_allowance(10)
    offline(e, "sim_user_1", "sim_user_2", 4, "OFF-1")
    before = state(e)
    check("T12 duplicate offline transfer rejected, unchanged",
          _rejected(lambda: offline(e, "sim_user_1", "sim_user_2", 4, "OFF-1"), DuplicateTransactionError)
          and state(e) == before)

    e = with_allowance(10)
    offline(e, "sim_user_1", "sim_user_2", 7, "DEV-A", device="phone_a")
    offline(e, "sim_user_1", "sim_user_3", 7, "DEV-B", device="phone_b")
    before_bal = e.all_balances_nu()
    result = e.reconcile_offline_transfers()
    check("T13 reconnection conflict quarantined, no balance/supply change",
          sorted(result["quarantined"]) == ["DEV-A", "DEV-B"] and result["settled"] == []
          and e.all_balances_nu() == before_bal and e.total_supply_nu() == 100_000
          and len(e.quarantined()) == 2 and e.verify_audit_log()["ok"])

    import dataclasses
    detected = []
    for field, value in (("amount_nu", 99_000), ("amount_stc", 99), ("sender", "sim_user_3"),
                         ("receiver", "sim_user_3"), ("record_hash", "f" * 64)):
        e = fresh()
        online(e, "sim_user_1", "sim_user_2", 10, "T14")
        idx = len(e._records) - 1
        e._records[idx] = dataclasses.replace(e._records[idx], **{field: value})
        detected.append(_rejected(e.verify_audit_log, AuditIntegrityError))
    check("T14 audit record alteration detected (integrity failure)", all(detected))

    passed = sum(results)
    print(f"MSTC-001 self-check: {passed}/{len(results)} checks passed")
    return passed == len(results) == 14


if __name__ == "__main__":
    import sys
    sys.exit(0 if run_self_check() else 1)
