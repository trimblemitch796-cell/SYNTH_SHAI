"""
SYNTH_SHAI — Synth Token Credit (STC)

Simulation-only usage credits for offline testing and learning. Not money, not cryptocurrency, no real-money execution. 144 HOLD preserved.
"""

PROJECT_NAME = "SYNTH_SHAI"
TOKEN_NAME = "Synth Token Credit"
TOKEN_SYMBOL = "STC"
UNITS_PER_CREDIT = 1000

REAL_MONEY_ENABLED = False
EXTERNAL_TRANSFERS_ENABLED = False
HOLD_144 = True


def status():
    print("SYNTH_SHAI TOKEN ECONOMY")
    print("Project:", PROJECT_NAME)
    print("Token:", TOKEN_NAME)
    print("Symbol:", TOKEN_SYMBOL)
    print("Units per credit:", UNITS_PER_CREDIT)
    print("Real money:", REAL_MONEY_ENABLED)
    print("External transfers:", EXTERNAL_TRANSFERS_ENABLED)
    print("144 HOLD:", HOLD_144)


# ========================================================
# STEP 2 — GENERATE
# A local, simulation-only credit-generation engine.
# Standard library only. Offline. No money, no transfers.
# ========================================================

import hashlib
import json
import re
from dataclasses import asdict, dataclass
import dataclasses
from datetime import datetime, timezone

# Supply caps: credit creation is never unlimited.
# MAX_GENERATION_STC  = most STC one GENERATE transaction may create.
# MAX_TOTAL_SUPPLY_STC = most STC that may ever be generated in one engine.
MAX_GENERATION_STC = 10_000
MAX_TOTAL_SUPPLY_STC = 1_000_000

GENESIS_HASH = "0" * 64
ACTION_GENERATE = "GENERATE"
ACTION_DISTRIBUTE = "DISTRIBUTE"

_ID_PATTERN = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_HASH_PATTERN = re.compile(r"\A[0-9a-f]{64}\Z")


class STCError(Exception):
    """Base error for the STC simulation."""


class SafetyViolationError(STCError):
    """Raised when a safety invariant (no real money, no transfers, 144 HOLD) is broken."""


class UnauthorizedOperationError(STCError):
    """Raised when any operation lacks explicit human approval."""


class UnauthorizedGenerationError(UnauthorizedOperationError):
    """Raised when credit generation or distribution lacks explicit human approval."""


class InsufficientBalanceError(STCError):
    """Raised when a sender does not have enough NU (balances can never go negative)."""


class InvalidAmountError(STCError, ValueError):
    """Raised for non-integer, boolean, zero, negative or otherwise invalid amounts."""


class SupplyCapExceededError(STCError):
    """Raised when a generation would pass the per-generation or total supply cap."""


class DuplicateTransactionError(STCError):
    """Raised when a tx_id has already been recorded."""


class AuditIntegrityError(STCError):
    """Raised by verify_audit_log() when the audit log does not check out."""


def assert_safety_invariants():
    """Stop everything unless the three safety flags are exactly as defined in Step 1."""
    if REAL_MONEY_ENABLED is not False:
        raise SafetyViolationError("REAL_MONEY_ENABLED must be False: STC is not money.")
    if EXTERNAL_TRANSFERS_ENABLED is not False:
        raise SafetyViolationError("EXTERNAL_TRANSFERS_ENABLED must be False: no external transfers.")
    if HOLD_144 is not True:
        raise SafetyViolationError("HOLD_144 must be True: 144 HOLD preserved.")
    return True


def _require_positive_int(value, name):
    # bool is a subclass of int in Python, so reject it explicitly first.
    # Exact int only: bool and int subclasses are rejected.
    if type(value) is not int:
        raise InvalidAmountError(f"{name} must be a whole number (int), got {type(value).__name__}.")
    if value <= 0:
        raise InvalidAmountError(f"{name} must be greater than zero, got {value}.")
    return value


def stc_to_nu(amount_stc):
    """Convert whole STC to NU exactly: 1 STC = 1,000 NU. Rejects bool, float, zero, negatives."""
    _require_positive_int(amount_stc, "amount_stc")
    return amount_stc * 1000


def format_nu_as_stc(amount_nu):
    """Show an NU amount as STC with 3 decimals, using integers only (e.g. 1500 -> '1.500 STC')."""
    if type(amount_nu) is not int:
        raise InvalidAmountError("amount_nu must be a whole number (int).")
    if amount_nu < 0:
        raise InvalidAmountError("amount_nu cannot be negative.")
    whole, part = divmod(amount_nu, 1000)
    return f"{whole}.{part:03d} {TOKEN_SYMBOL}"


def _require_id(value, name):
    if type(value) is not str or not _ID_PATTERN.fullmatch(value):
        raise STCError(
            f"{name} must be 1-64 characters: letters, digits, '_', '.' or '-', starting with a letter or digit."
        )
    return value


def _utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class TransactionRecord:
    """One immutable, auditable entry in the hash-chained audit log."""

    tx_id: str
    action: str
    recipient: str
    amount_stc: int
    amount_nu: int
    approved_by: str
    reason: str
    timestamp_utc: str
    prev_hash: str
    record_hash: str
    sender: str | None = None  # None for GENERATE; the sending user ID for DISTRIBUTE

    def hashed_fields(self):
        data = asdict(self)
        data.pop("record_hash")
        return data

    def compute_hash(self):
        canonical = json.dumps(
            self.hashed_fields(), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _make_record(**fields):
    draft = TransactionRecord(record_hash="", **fields)
    return TransactionRecord(record_hash=draft.compute_hash(), **fields)



# ========================================================
# STEP 4 - VERIFY
# Offline JSON persistence, restart recovery and verification.
# ========================================================

import os
import tempfile
from pathlib import Path

SCHEMA_VERSION = 1

_SNAPSHOT_KEYS = frozenset((
    "schema_version", "project_name", "token_name", "token_symbol", "units_per_credit",
    "safety", "max_generation_stc", "max_total_supply_stc", "balances_nu", "records",
))
_SAFETY_KEYS = frozenset(("real_money_enabled", "external_transfers_enabled", "hold_144"))
_RECORD_KEYS = frozenset((
    "tx_id", "action", "recipient", "amount_stc", "amount_nu", "approved_by", "reason",
    "timestamp_utc", "prev_hash", "record_hash", "sender",
))


class SnapshotFormatError(AuditIntegrityError):
    """Raised when a saved ledger has the wrong shape, schema or metadata (a kind of integrity error)."""


def _snapshot_safety():
    return {
        "real_money_enabled": REAL_MONEY_ENABLED,
        "external_transfers_enabled": EXTERNAL_TRANSFERS_ENABLED,
        "hold_144": HOLD_144,
    }


def _check_snapshot_safety(safety):
    if type(safety) is not dict or set(safety) != _SAFETY_KEYS:
        raise SnapshotFormatError("snapshot safety block is missing or malformed")
    if safety["real_money_enabled"] is not False:
        raise SafetyViolationError("snapshot says real_money_enabled is not False")
    if safety["external_transfers_enabled"] is not False:
        raise SafetyViolationError("snapshot says external_transfers_enabled is not False")
    if safety["hold_144"] is not True:
        raise SafetyViolationError("snapshot says hold_144 is not True")


def _check_caps(max_generation_stc, max_total_supply_stc, error):
    """Caps may be lowered but never raised above the hard ceilings of 10_000 / 1_000_000 STC.

    The ceilings are written as literal integers here (the same values as the public
    MAX_GENERATION_STC / MAX_TOTAL_SUPPLY_STC constants), so reassigning those public
    module globals at runtime cannot raise the enforced limits.
    """
    for name, value in (("max_generation_stc", max_generation_stc), ("max_total_supply_stc", max_total_supply_stc)):
        if type(value) is not int:
            raise error(f"{name} must be a whole number (int), got {type(value).__name__}")
        if value <= 0:
            raise error(f"{name} must be greater than zero, got {value}")
    if max_generation_stc > 10_000:
        raise error(f"max_generation_stc {max_generation_stc} is above the hard ceiling of {10_000} STC")
    if max_total_supply_stc > 1_000_000:
        raise error(f"max_total_supply_stc {max_total_supply_stc} is above the hard ceiling of {1_000_000} STC")
    if max_generation_stc > max_total_supply_stc:
        raise error(
            f"max_generation_stc {max_generation_stc} cannot be above max_total_supply_stc {max_total_supply_stc}"
        )


@dataclass(frozen=True)
class _CapConfig:
    """The caps an engine was created with.

    frozen=True stops accidental assignment and simple tampering with the stored
    caps. It does NOT protect against hostile code running in the same Python
    process, which can bypass frozen dataclasses (for example with
    object.__setattr__()). This is an integrity check, not a security boundary.
    """

    max_generation_stc: int
    max_total_supply_stc: int


def _record_from_dict(item, index):
    if type(item) is not dict or set(item) != _RECORD_KEYS:
        raise SnapshotFormatError(f"record {index} is missing fields or has unknown fields")
    for key in ("tx_id", "action", "recipient", "approved_by", "reason", "timestamp_utc",
                "prev_hash", "record_hash"):
        if type(item[key]) is not str:
            raise SnapshotFormatError(f"record {index}: {key} must be text")
    if item["sender"] is not None and type(item["sender"]) is not str:
        raise SnapshotFormatError(f"record {index}: sender must be text or null")
    for key in ("amount_stc", "amount_nu"):
        if type(item[key]) is not int:
            raise SnapshotFormatError(f"record {index}: {key} must be a whole number")
    for key in ("prev_hash", "record_hash"):
        if not _HASH_PATTERN.fullmatch(item[key]):
            raise SnapshotFormatError(f"record {index}: {key} must be a 64-character lowercase hex SHA-256")
    for key in ("tx_id", "recipient"):
        try:
            _require_id(item[key], key)
        except STCError as exc:
            raise SnapshotFormatError(f"record {index}: {exc}") from exc
    if item["sender"] is not None:
        try:
            _require_id(item["sender"], "sender")
        except STCError as exc:
            raise SnapshotFormatError(f"record {index}: {exc}") from exc
    return TransactionRecord(**item)

class CreditGenerator:
    """Simulation-only credit generator with integer-NU balances and an append-only audit log."""

    def __init__(self, max_generation_stc=10_000, max_total_supply_stc=1_000_000):
        assert_safety_invariants()
        self._max_generation_stc = _require_positive_int(max_generation_stc, "max_generation_stc")
        self._max_total_supply_stc = _require_positive_int(max_total_supply_stc, "max_total_supply_stc")
        _check_caps(self._max_generation_stc, self._max_total_supply_stc, ValueError)
        # Remember the original caps so any later change, even within the valid range, is detected.
        self.__configured_caps = _CapConfig(self._max_generation_stc, self._max_total_supply_stc)
        self._balances_nu = {}
        self._records = []
        self._tx_ids = set()

    @property
    def max_generation_stc(self):
        """Read-only per-generation cap (set only at construction or load)."""
        return self._max_generation_stc

    @property
    def max_total_supply_stc(self):
        """Read-only total supply cap (set only at construction or load)."""
        return self._max_total_supply_stc

    def _verify_runtime_caps(self):
        """Raise AuditIntegrityError if the caps were changed after construction/load."""
        configured = getattr(self, "_CreditGenerator__configured_caps", None)
        if type(configured) is not _CapConfig:
            raise AuditIntegrityError("caps: original configured caps are missing or replaced")
        _check_caps(configured.max_generation_stc, configured.max_total_supply_stc, AuditIntegrityError)
        _check_caps(self._max_generation_stc, self._max_total_supply_stc, AuditIntegrityError)
        if (type(self._max_generation_stc) is not type(configured.max_generation_stc)
                or self._max_generation_stc != configured.max_generation_stc):
            raise AuditIntegrityError("caps: max_generation_stc was changed after configuration")
        if (type(self._max_total_supply_stc) is not type(configured.max_total_supply_stc)
                or self._max_total_supply_stc != configured.max_total_supply_stc):
            raise AuditIntegrityError("caps: max_total_supply_stc was changed after configuration")

    def _caps_valid(self):
        """Return None if the stored caps are valid and unchanged, else an error message."""
        try:
            self._verify_runtime_caps()
        except AuditIntegrityError as exc:
            return str(exc)
        except Exception as exc:
            return f"caps could not be checked: {type(exc).__name__}: {exc}"
        return None

    @property
    def records(self):
        """Read-only view of the audit log (a tuple, so callers cannot append or delete)."""
        return tuple(self._records)

    @property
    def total_generated_nu(self):
        return sum(self._balances_nu.values())

    def total_supply_nu(self):
        """Total NU currently held by all simulated users (equals all NU ever generated)."""
        return sum(self._balances_nu.values())

    def all_balances_nu(self):
        """Copy of every simulated user's balance in NU."""
        return dict(self._balances_nu)

    def generate(self, recipient, amount_stc, *, human_approved, approved_by, tx_id, reason=""):
        """Generate amount_stc simulation credits for recipient, only with explicit human approval."""
        assert_safety_invariants()
        self._verify_runtime_caps()
        # Refuse to build on a corrupted ledger (balances, records or tx_id index).
        self.verify_audit_log()

        approved_by = _require_human_approval(human_approved, approved_by, "Generation")

        _require_id(recipient, "recipient")
        _require_id(tx_id, "tx_id")
        if type(reason) is not str:
            raise STCError("reason must be a string.")

        amount_nu = stc_to_nu(amount_stc)
        if amount_stc > min(self._max_generation_stc, 10_000):
            raise SupplyCapExceededError(
                f"amount_stc {amount_stc} is over the per-generation cap of {self.max_generation_stc} STC."
            )
        if self.total_generated_nu + amount_nu > min(self._max_total_supply_stc, 1_000_000) * 1000:
            raise SupplyCapExceededError(
                f"Generating {amount_stc} STC would pass the total supply cap of {self.max_total_supply_stc} STC."
            )

        if tx_id in self._tx_ids:
            raise DuplicateTransactionError(f"tx_id {tx_id!r} already exists; nothing was changed.")

        prev_hash = self._records[-1].record_hash if self._records else "0" * 64
        record = _make_record(
            tx_id=tx_id,
            action="GENERATE",
            recipient=recipient,
            amount_stc=amount_stc,
            amount_nu=amount_nu,
            approved_by=approved_by,
            reason=reason,
            timestamp_utc=_utc_now_iso(),
            prev_hash=prev_hash,
        )
        # Commit only after every check passed.
        self._records.append(record)
        self._tx_ids.add(tx_id)
        self._balances_nu[recipient] = self._balances_nu.get(recipient, 0) + amount_nu
        return record

    def get_balance_nu(self, user_id):
        return self._balances_nu.get(user_id, 0)

    def get_balance_stc(self, user_id):
        return format_nu_as_stc(self.get_balance_nu(user_id))

    def distribute(self, sender, recipient, amount_stc, *, human_approved, approved_by, tx_id, reason=""):
        """Move existing simulation credits from sender to recipient inside this local ledger.

        Internal simulation only: nothing leaves the ledger, and the total supply stays the same.
        """
        assert_safety_invariants()
        self._verify_runtime_caps()
        # Refuse to build on a corrupted ledger (balances, records or tx_id index).
        self.verify_audit_log()
        approved_by = _require_human_approval(human_approved, approved_by, "Distribution")

        _require_id(sender, "sender")
        _require_id(recipient, "recipient")
        if sender == recipient:
            raise ValueError("sender and recipient must be different (no self-transfers).")
        _require_id(tx_id, "tx_id")
        if type(reason) is not str:
            raise STCError("reason must be a string.")

        amount_nu = stc_to_nu(amount_stc)

        if tx_id in self._tx_ids:
            raise DuplicateTransactionError(f"tx_id {tx_id!r} already exists; nothing was changed.")

        sender_balance = self._balances_nu.get(sender, 0)
        if sender_balance < amount_nu:
            raise InsufficientBalanceError(
                f"{sender} has {sender_balance} NU but tried to distribute {amount_nu} NU; nothing was changed."
            )

        prev_hash = self._records[-1].record_hash if self._records else "0" * 64
        record = _make_record(
            tx_id=tx_id,
            action="DISTRIBUTE",
            recipient=recipient,
            amount_stc=amount_stc,
            amount_nu=amount_nu,
            approved_by=approved_by,
            reason=reason,
            timestamp_utc=_utc_now_iso(),
            prev_hash=prev_hash,
            sender=sender,
        )
        # Commit only after every check passed.
        self._records.append(record)
        self._tx_ids.add(tx_id)
        self._balances_nu[sender] = sender_balance - amount_nu
        self._balances_nu[recipient] = self._balances_nu.get(recipient, 0) + amount_nu
        return record

    def verify_audit_log(self):
        """Replay GENERATE and DISTRIBUTE records in order and check everything. Raises on failure.

        Fail-closed: any corrupted in-memory field is recorded in errors and ends in
        AuditIntegrityError, never an uncaught TypeError/AttributeError.
        """
        assert_safety_invariants()
        try:
            errors = self._audit_errors()
        except Exception as exc:  # last-resort guard: never leak an unexpected crash
            errors = [f"audit log could not be checked: {type(exc).__name__}: {exc}"]
        if errors:
            raise AuditIntegrityError("; ".join(errors))
        return {"ok": True, "records_checked": len(self._records), "errors": []}

    def _audit_errors(self):
        errors = []
        expected_prev = "0" * 64
        seen = set()
        replay = {}
        generated_nu = 0
        caps_problem = self._caps_valid()
        caps_ok = caps_problem is None
        if not caps_ok:
            errors.append(f"caps: {caps_problem}")
        gen_cap_stc = min(self._max_generation_stc, 10_000) if caps_ok else 10_000
        total_cap_stc = min(self._max_total_supply_stc, 1_000_000) if caps_ok else 1_000_000

        records = self._records
        # Exact container types only: a tuple has no append(), and a frozenset has no add(),
        # so accepting them would let a later generate()/distribute() fail half-written.
        if type(records) is not list:
            errors.append("audit log is not a plain list of records")
            return errors
        for i, rec in enumerate(records):
            if type(rec) is not TransactionRecord:
                errors.append(f"record {i}: not an exact TransactionRecord")
                expected_prev = None
                continue
            tx_label = rec.tx_id if type(rec.tx_id) is str else f"<{type(rec.tx_id).__name__}>"
            where = f"record {i} ({tx_label})"

            # Hash links
            if type(rec.prev_hash) is not str:
                errors.append(f"{where}: prev_hash must be text")
            elif not _HASH_PATTERN.fullmatch(rec.prev_hash):
                errors.append(f"{where}: prev_hash is not a 64-character lowercase hex SHA-256")
            if expected_prev is None or rec.prev_hash != expected_prev:
                errors.append(f"{where}: prev_hash does not match the previous record")
            if type(rec.record_hash) is not str:
                errors.append(f"{where}: record_hash must be text")
            elif not _HASH_PATTERN.fullmatch(rec.record_hash):
                errors.append(f"{where}: record_hash does not match the record contents")
            else:
                try:
                    recomputed = rec.compute_hash()
                except Exception:
                    # A non-text or otherwise unserialisable field.
                    recomputed = None
                if recomputed != rec.record_hash:
                    errors.append(f"{where}: record_hash does not match the record contents")

            # tx_id: validate BEFORE touching the seen set (unhashable values would crash a set)
            tx_ok = True
            try:
                _require_id(rec.tx_id, "tx_id")
            except STCError as exc:
                errors.append(f"{where}: {exc}")
                tx_ok = False
            if tx_ok:
                if rec.tx_id in seen:
                    errors.append(f"{where}: duplicate tx_id")
                seen.add(rec.tx_id)

            # action, reason, timestamp_utc (same type rules as snapshot loading)
            action_ok = type(rec.action) is str and rec.action in ("GENERATE", "DISTRIBUTE")
            if not action_ok:
                errors.append(f"{where}: unknown action {rec.action!r}")
            if type(rec.reason) is not str:
                errors.append(f"{where}: reason must be text")
            if type(rec.timestamp_utc) is not str:
                errors.append(f"{where}: timestamp_utc must be text")

            # amounts
            amount_ok = True
            try:
                stc_to_nu(rec.amount_stc)
                if rec.amount_nu != rec.amount_stc * 1000:
                    errors.append(f"{where}: amount_nu does not equal amount_stc * {1000}")
                    amount_ok = False
                if rec.action == "GENERATE" and rec.amount_stc > gen_cap_stc:
                    errors.append(f"{where}: over the per-generation cap")
                if rec.action == "GENERATE" and rec.amount_nu > gen_cap_stc * 1000:
                    errors.append(f"{where}: amount_nu over the per-generation cap")
            except InvalidAmountError as exc:
                errors.append(f"{where}: {exc}")
                amount_ok = False
            if type(rec.amount_nu) is not int:
                amount_ok = False
            if type(rec.approved_by) is not str or not rec.approved_by.strip():
                errors.append(f"{where}: missing approved_by")

            if action_ok and rec.action == "GENERATE":
                if rec.sender is not None:
                    errors.append(f"{where}: GENERATE record must not have a sender")
                recipient_ok = True
                try:
                    _require_id(rec.recipient, "recipient")
                except STCError as exc:
                    errors.append(f"{where}: {exc}")
                    recipient_ok = False
                if amount_ok and recipient_ok:
                    replay[rec.recipient] = replay.get(rec.recipient, 0) + rec.amount_nu
                    generated_nu += rec.amount_nu
            elif action_ok and rec.action == "DISTRIBUTE":
                ids_ok = True
                try:
                    _require_id(rec.sender, "sender")
                except STCError as exc:
                    errors.append(f"{where}: {exc}")
                    ids_ok = False
                try:
                    _require_id(rec.recipient, "recipient")
                except STCError as exc:
                    errors.append(f"{where}: {exc}")
                    ids_ok = False
                if ids_ok and rec.sender == rec.recipient:
                    errors.append(f"{where}: self-transfer")
                    ids_ok = False
                if amount_ok and ids_ok:
                    sender_balance = replay.get(rec.sender, 0)
                    if sender_balance < rec.amount_nu:
                        errors.append(f"{where}: sender balance would go negative")
                    else:
                        replay[rec.sender] = sender_balance - rec.amount_nu
                        replay[rec.recipient] = replay.get(rec.recipient, 0) + rec.amount_nu
            expected_prev = rec.record_hash

        # Balances and totals
        balances = self._balances_nu
        if type(balances) is not dict:
            errors.append("balances are not a plain dict")
            balances = {}
        balances_ok = True
        for user, value in balances.items():
            try:
                _require_id(user, "balance user")
            except STCError as exc:
                errors.append(f"balances: {exc}")
                balances_ok = False
            if type(value) is not int:
                errors.append(f"balances: balance for {user!r} must be a whole number")
                balances_ok = False
        tx_index = self._tx_ids
        if type(tx_index) is not set:
            errors.append("tx_id index is not a plain set")
            tx_index = None
        elif any(type(t) is not str for t in tx_index):
            errors.append("tx_id index contains a non-text tx_id")
            tx_index = None

        if balances_ok:
            if any(v < 0 for v in replay.values()) or any(v < 0 for v in balances.values()):
                errors.append("a balance is negative")
            if replay != balances:
                errors.append("balances do not match the audit log")
            if sum(balances.values()) != generated_nu:
                errors.append("total supply does not equal total generated (conservation of supply)")
        if generated_nu > total_cap_stc * 1000:
            errors.append("total generated is over the total supply cap")
        if tx_index is not None and seen != tx_index:
            errors.append("tx_id index does not match the audit log")
        return errors

    # ---- Step 4: persistence ----

    def to_dict(self):
        """Return a clean snapshot dict. Refuses to serialize a ledger that fails verification."""
        self._verify_runtime_caps()
        self.verify_audit_log()
        return {
            "schema_version": 1,
            "project_name": "SYNTH_SHAI",
            "token_name": "Synth Token Credit",
            "token_symbol": "STC",
            "units_per_credit": 1000,
            "safety": _snapshot_safety(),
            "max_generation_stc": self._max_generation_stc,
            "max_total_supply_stc": self._max_total_supply_stc,
            "balances_nu": {k: self._balances_nu[k] for k in sorted(self._balances_nu)},
            "records": [asdict(rec) for rec in self._records],
        }

    def clone(self):
        """Return an independent verified copy, so experiments never touch the original."""
        self._verify_runtime_caps()
        return CreditGenerator.from_dict(self.to_dict())

    def save_json(self, path):
        """Write the verified ledger to a JSON file atomically (temp file + os.replace)."""
        data = self.to_dict()
        text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
        target = Path(path)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        return target

    @classmethod
    def from_dict(cls, data):
        """Rebuild a verified engine from a snapshot dict, or raise. Never returns a corrupted engine."""
        assert_safety_invariants()
        if type(data) is not dict or set(data) != _SNAPSHOT_KEYS:
            raise SnapshotFormatError("snapshot is not a ledger object with exactly the expected fields")
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise SnapshotFormatError(f"unsupported schema_version {data['schema_version']!r}")
        expected_meta = {
            "project_name": "SYNTH_SHAI",
            "token_name": "Synth Token Credit",
            "token_symbol": "STC",
            "units_per_credit": 1000,
        }
        for key, want in expected_meta.items():
            got = data[key]
            if type(got) is not type(want) or got != want:
                raise SnapshotFormatError(f"snapshot {key} {got!r} does not match {want!r}")
        _check_snapshot_safety(data["safety"])
        for key in ("max_generation_stc", "max_total_supply_stc"):
            if type(data[key]) is not int or data[key] <= 0:
                raise SnapshotFormatError(f"snapshot {key} must be a positive whole number")
        _check_caps(data["max_generation_stc"], data["max_total_supply_stc"], SnapshotFormatError)

        engine = cls(data["max_generation_stc"], data["max_total_supply_stc"])

        records = data["records"]
        if type(records) is not list:
            raise SnapshotFormatError("snapshot records must be a list")
        for i, item in enumerate(records):
            rec = _record_from_dict(item, i)
            engine._records.append(rec)
            engine._tx_ids.add(rec.tx_id)

        balances = data["balances_nu"]
        if type(balances) is not dict:
            raise SnapshotFormatError("snapshot balances_nu must be an object")
        for user, value in balances.items():
            try:
                _require_id(user, "balance user")
            except STCError as exc:
                raise SnapshotFormatError(str(exc)) from exc
            if type(value) is not int or value < 0:
                raise SnapshotFormatError(f"balance for {user} must be a whole number >= 0")
            engine._balances_nu[user] = value

        engine.verify_audit_log()
        return engine

    @classmethod
    def load_json(cls, path):
        """Load a ledger saved by save_json(). Rejects unreadable, malformed or tampered files."""
        assert_safety_invariants()
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SnapshotFormatError(f"cannot read ledger file {path}: {exc}") from exc
        return cls.from_dict(data)


def _require_human_approval(human_approved, approved_by, label):
    """Explicit human approval: human_approved must be exactly True and approved_by non-empty."""
    if human_approved is not True:
        raise UnauthorizedGenerationError(f"{label} needs human_approved=True (explicit human approval).")
    if type(approved_by) is not str or not approved_by.strip():
        raise UnauthorizedGenerationError(f"{label} needs a non-empty approved_by (who approved it).")
    return approved_by.strip()


def run_step2_demo():
    """Milestone: generate 100 STC for a simulated user, verify 100,000 NU, show the audit record."""
    print()
    print("STEP 2 - GENERATE (simulation only)")
    print("-----------------------------------")
    engine = CreditGenerator()
    record = engine.generate(
        "sim_user_1",
        100,
        human_approved=True,
        approved_by="Mitch",
        tx_id="TX-GEN-0001",
        reason="Step 2 milestone: first simulated generation",
    )
    balance_nu = engine.get_balance_nu("sim_user_1")
    print("Generated:", record.amount_stc, TOKEN_SYMBOL, "for", record.recipient)
    print("Approved by:", record.approved_by)
    print("Balance (NU):", balance_nu)
    print("Balance (STC):", engine.get_balance_stc("sim_user_1"))
    print("Milestone balance == 100,000 NU:", balance_nu == 100_000)
    print("Audit record:")
    for key, value in asdict(record).items():
        print(f"  {key}: {value}")
    result = engine.verify_audit_log()
    print("Audit log verified:", result["ok"], f"({result['records_checked']} record checked)")
    return engine


def _print_balances(engine, users):
    for user in users:
        nu = engine.get_balance_nu(user)
        print(f"  {user}: {nu} NU ({engine.get_balance_stc(user)})")


def run_step3_demo(engine=None):
    """Experiment: start from Step 2 (sim_user_1 has 100 STC) and distribute inside the simulation."""
    print()
    print("STEP 3 - DISTRIBUTE (internal simulation only)")
    print("----------------------------------------------")
    if engine is None:
        engine = CreditGenerator()
        engine.generate("sim_user_1", 100, human_approved=True, approved_by="Mitch", tx_id="TX-GEN-0001")
    users = ["sim_user_1", "sim_user_2", "sim_user_3"]
    print("Starting balances:")
    _print_balances(engine, users)

    for tx_id, recipient, amount in (("TX-DIST-0001", "sim_user_2", 40), ("TX-DIST-0002", "sim_user_3", 25)):
        rec = engine.distribute(
            "sim_user_1", recipient, amount,
            human_approved=True, approved_by="Mitch", tx_id=tx_id,
            reason="Step 3 experiment: simulated distribution",
        )
        print(f"Distributed {rec.amount_stc} {TOKEN_SYMBOL} ({rec.amount_nu} NU) "
              f"from {rec.sender} to {rec.recipient} [{rec.tx_id}], approved by {rec.approved_by}")
        print("Balances now:")
        _print_balances(engine, users)

    balances = engine.all_balances_nu()
    total = engine.total_supply_nu()
    generated = sum(r.amount_nu for r in engine.records if r.action == "GENERATE")
    print("Conservation check: sum of all balances =", sum(balances.values()),
          "NU; total supply =", total, "NU; total generated =", generated, "NU")
    print("Conservation holds (all == 100,000 NU):",
          sum(balances.values()) == total == generated == 100_000)

    print("Guardrail checks:")
    before = (engine.records, engine.all_balances_nu())
    try:
        engine.distribute("sim_user_3", "sim_user_1", 50, human_approved=True,
                          approved_by="Mitch", tx_id="TX-DIST-0003")
        print("  Over-balance attempt: NOT rejected (unexpected)")
    except InsufficientBalanceError as exc:
        print("  Over-balance attempt (sim_user_3 sends 50 STC, has 25 STC) rejected: InsufficientBalanceError:", exc)
    try:
        engine.distribute("sim_user_1", "sim_user_2", 1, human_approved=True,
                          approved_by="Mitch", tx_id="TX-DIST-0001")
        print("  Duplicate tx_id: NOT rejected (unexpected)")
    except DuplicateTransactionError as exc:
        print("  Duplicate tx_id (TX-DIST-0001) rejected: DuplicateTransactionError:", exc)
    unchanged = before == (engine.records, engine.all_balances_nu())
    print("  Balances and audit log unchanged after rejected attempts:", unchanged)

    result = engine.verify_audit_log()
    print("Audit log verified:", result["ok"], f"({result['records_checked']} records checked)")
    return engine


def _expect_rejection(label, func, error_type):
    """Run func, expecting error_type. Returns (rejected_correctly, message)."""
    try:
        func()
    except error_type as exc:
        return True, f"{error_type.__name__}: {exc}"
    except STCError as exc:
        return False, f"unexpected {type(exc).__name__}: {exc}"
    return False, "NOT rejected (unexpected)"


def run_step4_demo(engine):
    """Six verification tests on the live Step 3 ledger, without damaging it."""
    print()
    print("STEP 4 - VERIFY (simulation only)")
    print("---------------------------------")
    users = ["sim_user_1", "sim_user_2", "sim_user_3"]
    original_state = (engine.records, engine.all_balances_nu())

    def balances_text(e):
        return " / ".join(str(e.get_balance_nu(u) // 1000) for u in users) + " STC"

    # Test 1 - Hash tampering (non-destructive)
    copy1 = engine.clone()
    idx = next(i for i, r in enumerate(copy1._records) if r.tx_id == "TX-DIST-0001")
    rec = copy1._records[idx]
    copy1._records[idx] = dataclasses.replace(rec, amount_stc=rec.amount_stc + 10,
                                              amount_nu=rec.amount_nu + 10 * 1000)
    caught1, msg1 = _expect_rejection("t1", copy1.verify_audit_log, AuditIntegrityError)
    orig1 = engine.verify_audit_log()
    print("Test 1 - Hash tampering (on a clone):")
    print(f"  Changed TX-DIST-0001 amount on the copy: {rec.amount_stc} -> {rec.amount_stc + 10} STC")
    print(f"  Copy rejected: {caught1} ({msg1})")
    print(f"  Original verify_audit_log(): {orig1['ok']} ({orig1['records_checked']} records checked)")
    print(f"  Original balances unchanged ({balances_text(engine)}):",
          (engine.records, engine.all_balances_nu()) == original_state)

    # Test 2 - Hash-chain verification
    copy2 = engine.clone()
    idx2 = next(i for i, r in enumerate(copy2._records) if r.tx_id == "TX-DIST-0002")
    copy2._records[idx2] = dataclasses.replace(copy2._records[idx2], prev_hash="f" * 64)
    caught2, msg2 = _expect_rejection("t2", copy2.verify_audit_log, AuditIntegrityError)
    print("Test 2 - Hash-chain verification (on a clone):")
    print("  Broke prev_hash on record #3 (TX-DIST-0002)")
    print(f"  Copy rejected: {caught2} ({msg2})")

    # Test 3 - Authorisation
    before3 = (engine.records, engine.all_balances_nu())
    caught3a, msg3a = _expect_rejection("t3a", lambda: engine.generate(
        "sim_user_1", 5, human_approved=False, approved_by="Mitch", tx_id="TX-GEN-UNAUTH"),
        UnauthorizedGenerationError)
    caught3b, msg3b = _expect_rejection("t3b", lambda: engine.distribute(
        "sim_user_1", "sim_user_2", 1, human_approved=True, approved_by="", tx_id="TX-DIST-UNAUTH"),
        UnauthorizedGenerationError)
    print("Test 3 - Authorisation (on the live ledger):")
    print(f"  generate with human_approved=False rejected: {caught3a} ({msg3a})")
    print(f"  distribute with approved_by='' rejected: {caught3b} ({msg3b})")
    print("  Live ledger unchanged:", (engine.records, engine.all_balances_nu()) == before3)

    with tempfile.TemporaryDirectory() as tmp_dir:
        path = Path(tmp_dir) / "stc_ledger.json"

        # Test 4 - Persistence & restart recovery
        engine.save_json(path)
        reloaded = CreditGenerator.load_json(path)
        same_balances = all(reloaded.get_balance_nu(u) == engine.get_balance_nu(u) for u in users) \
            and reloaded.all_balances_nu() == engine.all_balances_nu()
        same_records = reloaded.records == engine.records
        print("Test 4 - Persistence & restart recovery:")
        print(f"  Saved to temporary JSON file ({path.name}), loaded into a new CreditGenerator")
        for u in users:
            print(f"  {u}: {reloaded.get_balance_nu(u)} NU ({reloaded.get_balance_stc(u)})")
        print(f"  Total supply: {reloaded.total_supply_nu()} NU")
        print(f"  Balances match original 100%: {same_balances}")
        print(f"  All {len(reloaded.records)} audit records match original 100%: {same_records}")
        rr = reloaded.verify_audit_log()
        print(f"  Reloaded ledger verified: {rr['ok']} ({rr['records_checked']} records checked)")

        # Test 5 - Post-restart replay protection
        before5 = (reloaded.records, reloaded.all_balances_nu())
        caught5a, msg5a = _expect_rejection("t5a", lambda: reloaded.generate(
            "sim_user_1", 100, human_approved=True, approved_by="Mitch", tx_id="TX-GEN-0001"),
            DuplicateTransactionError)
        caught5b, msg5b = _expect_rejection("t5b", lambda: reloaded.distribute(
            "sim_user_1", "sim_user_2", 40, human_approved=True, approved_by="Mitch", tx_id="TX-DIST-0001"),
            DuplicateTransactionError)
        print("Test 5 - Post-restart replay protection (on the reloaded ledger):")
        print(f"  Replay of TX-GEN-0001 rejected: {caught5a} ({msg5a})")
        print(f"  Replay of TX-DIST-0001 rejected: {caught5b} ({msg5b})")
        print("  Reloaded balances unchanged:", (reloaded.records, reloaded.all_balances_nu()) == before5)

        # Test 6 - Corrupted-file recovery
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["balances_nu"]["sim_user_2"] = 999_000
        path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        caught6, msg6 = _expect_rejection("t6", lambda: CreditGenerator.load_json(path), AuditIntegrityError)
        print("Test 6 - Corrupted-file recovery:")
        print("  Changed sim_user_2 balance in the saved JSON file to 999000 NU")
        print(f"  load_json() rejected the tampered file: {caught6} ({msg6})")

    final = engine.verify_audit_log()
    intact = (engine.records, engine.all_balances_nu()) == original_state
    all_passed = all((caught1, caught2, caught3a, caught3b, same_balances, same_records,
                      caught5a, caught5b, caught6, final["ok"], intact))
    print("Live ledger after Step 4:")
    _print_balances(engine, users)
    print(f"  Live ledger verified: {final['ok']} ({final['records_checked']} records checked)")
    print(f"  Live ledger 100% undamaged: {intact}")
    print(f"Step 4 all 6 tests passed: {all_passed}")
    return engine


if __name__ == "__main__":
    status()
    run_step4_demo(run_step3_demo(run_step2_demo()))
