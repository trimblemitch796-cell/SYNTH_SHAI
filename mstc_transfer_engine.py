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

Device read views (single-engine simulation of disconnected devices):
  * pending_transfers(): authoritative reconciliation view (everything pending).
  * device_pending_transfers() / device_visible_pending_nu(): SINGLE-ENGINE
    DEVICE-SCOPED FILTERING only. The caller passes device_id without proving
    device identity, so this is NOT authenticated device isolation.
  * authenticated_device_pending_transfers() /
    authenticated_device_visible_pending_nu(): same filtered view, but the caller
    must present the registered device's simulation device_token (possession of
    the token, not hardware-backed remote attestation).
"""

import hashlib
import hmac
import errno
import json
import os
import tempfile
from pathlib import Path
import re
import secrets
import time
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


class ApprovalError(AuthenticationError):
    """Raised when a human approval token is missing, forged, expired, reused or mismatched."""


class ReservedTransactionIdError(DuplicateTransactionError):
    """Raised when a user-supplied tx_id uses the reserved derived-ID namespace (S-/Q-/R- + 32 hex)."""


class CheckpointError(AuditIntegrityError):
    """Raised when the ledger does not match an independently signed audit checkpoint."""


class CheckpointDurabilityError(CheckpointError):
    """Raised by save_checkpoint_file() when os.replace() already succeeded but the
    containing directory could not be fsynced, so crash-durability of the rename is
    not confirmed.

    Attributes: replaced (True: the new checkpoint is on disk at path and the prior
    checkpoint is no longer at that path) and path (the checkpoint file path).
    A failure raised BEFORE os.replace() propagates as the original exception and
    leaves the prior checkpoint intact.
    """

    def __init__(self, message, *, path, replaced=True):
        super().__init__(message)
        self.path = path
        self.replaced = replaced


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


def _device_bound_message(kind, tx_id, sender, receiver, amount_nu, device_id):
    """Canonical bytes for OFFLINE_DEVICE signatures; device_id is bound into the payload."""
    canonical = json.dumps(
        {"kind": kind, "tx_id": tx_id, "mode": "OFFLINE_DEVICE", "sender": sender, "receiver": receiver,
         "amount_nu": amount_nu, "device_id": device_id},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    )
    return canonical.encode("utf-8")


def _compute_device_owner_auth(secret, tx_id, sender, receiver, amount_nu, device_id):
    """Account owner's authorisation of an OFFLINE_DEVICE transfer (binds device_id)."""
    return hmac.new(secret, _device_bound_message("MSTC-OWNER-DEVICE-AUTH", tx_id, sender, receiver,
                                                  amount_nu, device_id), "sha256").hexdigest()


def _compute_device_auth(device_secret, tx_id, sender, receiver, amount_nu, device_id):
    """Registered device's own signature of an OFFLINE_DEVICE transfer (binds device_id)."""
    return hmac.new(device_secret, _device_bound_message("MSTC-DEVICE-AUTH", tx_id, sender, receiver,
                                                         amount_nu, device_id), "sha256").hexdigest()


def _is_reserved_tx_id(tx_id):
    """True for the reserved derived-ID namespace: S-, Q- or R- followed by 32 lowercase hex chars."""
    return type(tx_id) is str and re.fullmatch(r"\A[SQR]-[0-9a-f]{32}\Z", tx_id) is not None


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
    device_auth_token: str
    approval_id: str
    approved_by: str
    approval_expires_at: int
    approval_signature: str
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
    device_auth_token: str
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
    device_auth_token: str
    reason: str


def _canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


@dataclass(frozen=True)
class HumanApprovalToken:
    """A frozen, signed human approval for exactly one quarantine decision.

    Bound to (approval_id, tx_id, decision, operator_id, expires_at_epoch) by an
    HMAC-SHA256 signature made by the separate ApprovalAuthority.
    """

    approval_id: str
    tx_id: str
    decision: str
    operator_id: str
    expires_at_epoch: int
    signature: str

    def signed_fields(self):
        return {
            "kind": "MSTC-HUMAN-APPROVAL",
            "approval_id": self.approval_id,
            "tx_id": self.tx_id,
            "decision": self.decision,
            "operator_id": self.operator_id,
            "expires_at_epoch": self.expires_at_epoch,
        }


def _enrolment_message(operator_id):
    return _canonical({"kind": "OPERATOR_ENROLMENT", "operator_id": operator_id})


class ApprovalAuthority:
    """SIMULATION-GRADE TRUSTED TEST AUTHORITY for human approvals.

    This is NOT live external human identity: an "operator" here is a simulation
    label, and the authority only proves that an approval was issued by whoever
    holds this authority's keys. It has its own HMAC-SHA256 signing key (for
    approval tokens) and a separate enrolment_secret (for enrolling operators).
    Both live outside MSTCTransferEngine's account-key map and mutable state.
    A real deployment would keep these keys in an HSM or other external storage
    and require real operator authentication before enrolling or approving.
    """

    def __init__(self, signing_key=None, clock=None, enrolment_secret=None, initial_operators=()):
        assert_safety_invariants()
        if signing_key is None:
            key = secrets.token_bytes(32)
        else:
            key = _require_secret(signing_key)
        if enrolment_secret is None:
            enrol = secrets.token_bytes(32)
        elif type(enrolment_secret) is not bytes:
            raise AuthenticationError(
                f"enrolment_secret must be bytes, got {type(enrolment_secret).__name__}.")
        elif len(enrolment_secret) < 16:
            raise AuthenticationError("enrolment_secret must be at least 16 bytes long.")
        else:
            enrol = enrolment_secret
        if hmac.compare_digest(enrol, key):
            raise AuthenticationError("enrolment_secret must be different from signing_key.")
        if clock is not None and not callable(clock):
            raise MSTCError("clock must be callable or None.")
        if type(initial_operators) is not tuple and type(initial_operators) is not set                 and type(initial_operators) is not frozenset:
            raise MSTCError("initial_operators must be a plain tuple, set or frozenset.")
        operators = set()
        for op in initial_operators:
            _require_id(op, "initial operator_id")
            operators.add(op)
        self.__signing_key = key
        self.__enrolment_secret = enrol
        self._operators = operators
        self._clock = time.time if clock is None else clock
        self._counter = 0

    def now(self):
        assert_safety_invariants()
        value = self._clock()
        if type(value) is not int and type(value) is not float:
            raise MSTCError("clock must return a number.")
        return value

    @staticmethod
    def sign_operator_enrolment(enrolment_secret, operator_id):
        """Simulation helper: HMAC-SHA256 enrolment proof for operator_id made with enrolment_secret."""
        assert_safety_invariants()
        if type(enrolment_secret) is not bytes or len(enrolment_secret) == 0:
            raise AuthenticationError("enrolment_secret must be non-empty bytes.")
        _require_id(operator_id, "operator_id")
        return hmac.new(enrolment_secret, _enrolment_message(operator_id), "sha256").hexdigest()

    def register_operator(self, operator_id, enrolment_proof=None):
        """Enrol operator_id, only with a valid enrolment proof made with this authority's enrolment_secret."""
        assert_safety_invariants()
        _require_id(operator_id, "operator_id")
        if type(enrolment_proof) is not str or re.fullmatch(r"\A[0-9a-f]{64}\Z", enrolment_proof) is None:
            raise AuthenticationError("operator enrolment needs a valid enrolment_proof (64 lowercase hex).")
        expected = hmac.new(self.__enrolment_secret, _enrolment_message(operator_id), "sha256").hexdigest()
        if not hmac.compare_digest(expected, enrolment_proof):
            raise AuthenticationError("operator enrolment proof does not verify (unauthenticated enrolment).")
        if type(self._operators) is not set:
            raise ApprovalError("operator registry is not a plain set.")
        if operator_id in self._operators:
            raise ApprovalError(f"operator {operator_id!r} is already enrolled.")
        self._operators.add(operator_id)
        return True

    def operators(self):
        assert_safety_invariants()
        return tuple(sorted(self._operators)) if type(self._operators) is set else ()

    def _signature(self, token):
        return hmac.new(self.__signing_key, _canonical(HumanApprovalToken.signed_fields(token)), "sha256").hexdigest()

    def issue_approval(self, operator_id, tx_id, decision, ttl_seconds=300, approval_id=None):
        """Issue a single-use approval for operator_id to apply decision to the quarantined tx_id."""
        assert_safety_invariants()
        if type(self._operators) is not set:
            raise ApprovalError("operator registry is not a plain set.")
        _require_id(operator_id, "operator_id")
        if operator_id not in self._operators:
            raise ApprovalError(f"operator {operator_id!r} is not registered.")
        _require_id(tx_id, "tx_id")
        if type(decision) is not str or decision not in ("settle", "cancel"):
            raise MSTCError('decision must be "settle" or "cancel".')
        _require_positive_int(ttl_seconds, "ttl_seconds")
        if approval_id is None:
            self._counter += 1
            approval_id = f"APPR-{self._counter}-{secrets.token_hex(8)}"
        _require_id(approval_id, "approval_id")
        expires = int(self.now()) + ttl_seconds
        draft = HumanApprovalToken(approval_id, tx_id, decision, operator_id, expires, "")
        return HumanApprovalToken(approval_id, tx_id, decision, operator_id, expires, self._signature(draft))

    def verify_approval(self, token, tx_id, decision):
        """Verify an approval token for this exact tx_id and decision. Returns the operator_id."""
        assert_safety_invariants()
        if type(token) is not HumanApprovalToken:
            raise ApprovalError(
                f"approval must be an exact HumanApprovalToken issued by the ApprovalAuthority, "
                f"got {type(token).__name__}.")
        for name in ("approval_id", "tx_id", "operator_id"):
            if not _is_valid_id(getattr(token, name)):
                raise ApprovalError(f"approval {name} is invalid.")
        if type(token.decision) is not str or token.decision not in ("settle", "cancel"):
            raise ApprovalError("approval decision is invalid.")
        if type(token.expires_at_epoch) is not int:
            raise ApprovalError("approval expiry must be a whole number.")
        if not _is_hash(token.signature):
            raise ApprovalError("approval signature is malformed.")
        if not hmac.compare_digest(self._signature(token), token.signature):
            raise ApprovalError("approval signature does not verify (forged or tampered approval).")
        if type(self._operators) is not set or token.operator_id not in self._operators:
            raise ApprovalError(f"approving operator {token.operator_id!r} is not registered.")
        if token.tx_id != tx_id:
            raise ApprovalError("approval is bound to a different tx_id.")
        if token.decision != decision:
            raise ApprovalError("approval is bound to a different decision.")
        if not (self.now() <= token.expires_at_epoch):
            raise ApprovalError("approval has expired.")
        return token.operator_id


@dataclass(frozen=True)
class AuditCheckpoint:
    """A frozen, independently signed anchor: (record_count, head_hash, total_supply_nu)."""

    record_count: int
    head_hash: str
    total_supply_nu: int
    signature: str


class AuditCheckpointAnchor:
    """Independent signed audit checkpoint anchor with its own signing key.

    Simulation-grade external anchor pattern: the key is held outside the
    MSTCTransferEngine's mutable state, so an in-memory rewrite of the whole
    ledger history (or a rollback to an earlier state) cannot also forge a new
    checkpoint. A real deployment would store the anchor key and the checkpoints
    in an HSM or external append-only storage.

    Durable checkpoint storage and recovery procedure (simulation-grade):
      1. Keep the anchor signing key OUTSIDE the engine process memory (separate
         file, HSM or external service), never inside MSTCTransferEngine.
      2. After a verified state, call checkpoint(engine) and persist it with
         save_checkpoint_file(path), where path is OUTSIDE the engine's mutable
         memory (a separate file, ideally on external or append-only storage).
      3. On restart or suspected tampering, call verify_engine_against_file(engine, path)
         (or load_checkpoint_file(path) then verify_engine()). Resume operations only
         if it returns ok; otherwise stop and restore the ledger from a trusted copy.
      4. After new verified work, write a new checkpoint file.
    The persisted file catches a full in-memory history rewrite or rollback even
    when the in-memory checkpoint object was discarded, as long as the file and
    the anchor key were not both rewritten by the attacker.
    """

    def __init__(self, signing_key=None):
        assert_safety_invariants()
        self.__signing_key = secrets.token_bytes(32) if signing_key is None else _require_secret(signing_key)

    def sign_checkpoint(self, record_count, head_hash, total_supply_nu):
        assert_safety_invariants()
        _require_non_negative_int(record_count, "record_count")
        if not _is_hash(head_hash):
            raise CheckpointError("head_hash must be a 64-character lowercase hex SHA-256.")
        _require_non_negative_int(total_supply_nu, "total_supply_nu")
        sig = hmac.new(self.__signing_key, _canonical({
            "kind": "MSTC-AUDIT-CHECKPOINT", "record_count": record_count,
            "head_hash": head_hash, "total_supply_nu": total_supply_nu}), "sha256").hexdigest()
        return AuditCheckpoint(record_count, head_hash, total_supply_nu, sig)

    def _check_signature(self, checkpoint):
        if type(checkpoint) is not AuditCheckpoint:
            raise CheckpointError("checkpoint must be an exact AuditCheckpoint.")
        if (type(checkpoint.record_count) is not int or checkpoint.record_count < 0
                or not _is_hash(checkpoint.head_hash) or type(checkpoint.total_supply_nu) is not int
                or not _is_hash(checkpoint.signature)):
            raise CheckpointError("checkpoint fields are malformed.")
        expected = hmac.new(self.__signing_key, _canonical({
            "kind": "MSTC-AUDIT-CHECKPOINT", "record_count": checkpoint.record_count,
            "head_hash": checkpoint.head_hash, "total_supply_nu": checkpoint.total_supply_nu}),
            "sha256").hexdigest()
        if not hmac.compare_digest(expected, checkpoint.signature):
            raise CheckpointError("checkpoint signature does not verify.")

    def checkpoint(self, engine):
        """Sign the engine's current (record_count, head_hash, total_supply_nu)."""
        assert_safety_invariants()
        if type(engine) is not MSTCTransferEngine:
            raise CheckpointError("engine must be an exact MSTCTransferEngine.")
        with engine._lock:
            engine.verify_audit_log()
            records = engine._records
            head = records[-1].record_hash if records else "0" * 64
            return self.sign_checkpoint(len(records), head, sum(engine._balances_nu.values()))

    def verify_engine(self, engine, checkpoint):
        """Check that engine still contains the signed checkpoint as a prefix of its history."""
        assert_safety_invariants()
        if type(engine) is not MSTCTransferEngine:
            raise CheckpointError("engine must be an exact MSTCTransferEngine.")
        self._check_signature(checkpoint)
        with engine._lock:
            engine.verify_audit_log()
            records = engine._records
            if len(records) < checkpoint.record_count:
                raise CheckpointError(
                    f"ledger has {len(records)} records but the checkpoint anchors {checkpoint.record_count}: "
                    "history was rolled back.")
            if checkpoint.record_count == 0:
                head = "0" * 64
                supply = 0
            else:
                head = records[checkpoint.record_count - 1].record_hash
                supply = sum(r.amount_nu for r in records[:checkpoint.record_count] if r.action == "SEED")
            if head != checkpoint.head_hash:
                raise CheckpointError("ledger history does not match the checkpoint head hash (rewritten).")
            if supply != checkpoint.total_supply_nu:
                raise CheckpointError("supply at the checkpoint does not match.")
        return {"ok": True, "record_count": checkpoint.record_count}


    @staticmethod
    def _checkpoint_path(path):
        if type(path) is str:
            if path == "":
                raise CheckpointError("checkpoint path must not be empty.")
            return Path(path)
        if type(path) is type(Path()):
            return path
        raise CheckpointError(f"checkpoint path must be an exact str or Path, got {type(path).__name__}.")

    @staticmethod
    def _fsync_directory(parent_dir):
        """Best-effort fsync of a directory so a completed os.replace() survives a crash.

        Opens the directory read-only (with O_DIRECTORY where available), fsyncs it and
        always closes the descriptor. Platforms or filesystems that do not support
        directory fsync (AttributeError, or OSError with EINVAL, EBADF, ENOTSUP,
        EOPNOTSUPP or ENOSYS) are skipped cleanly. Permission errors (EPERM, EACCES,
        which surface as PermissionError) and any other I/O error propagate, so the
        caller can tell a real failure from an unsupported platform.
        Returns True if the directory was fsynced, False if unsupported.
        """
        unsupported = {errno.EINVAL, errno.EBADF, errno.ENOTSUP,
                       getattr(errno, "EOPNOTSUPP", errno.EINVAL),
                       getattr(errno, "ENOSYS", errno.EINVAL)}
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        try:
            dir_fd = os.open(str(parent_dir), flags)
        except AttributeError:
            return False
        except OSError as exc:
            if exc.errno in unsupported:
                return False
            raise
        try:
            os.fsync(dir_fd)
        except AttributeError:
            return False
        except OSError as exc:
            if exc.errno in unsupported:
                return False
            raise
        finally:
            os.close(dir_fd)
        return True

    def save_checkpoint_file(self, path, checkpoint):
        """Atomically persist a signed checkpoint as canonical JSON.

        Writes a temp file in the same directory, flushes and fsyncs it, replaces the
        target with os.replace(), then fsyncs the containing directory (see
        _fsync_directory).

        Failure distinction: if writing, the temp file's fsync or os.replace() fails,
        that error (for example OSError) propagates, the previous checkpoint file
        stays intact at path and the temp file is removed. If os.replace() succeeds
        but the directory fsync raises OSError (including PermissionError for EPERM
        or EACCES), CheckpointDurabilityError is raised (chained from that OSError)
        with replaced=True and path=target: the NEW checkpoint is already on disk at
        path and the prior checkpoint is no longer at that path, but containing-
        directory crash-durability could not be confirmed.

        Durability limits: on POSIX, the directory fsync makes the rename durable;
        some filesystems, network mounts and Windows do not support directory fsync
        (then only the file's own fsync applies), and hardware disk write caches can
        still lose recently written data on power loss. The anchor signing key must
        be persisted separately from the engine process.
        """
        assert_safety_invariants()
        target = self._checkpoint_path(path)
        self._check_signature(checkpoint)
        data = _canonical({
            "kind": "MSTC-AUDIT-CHECKPOINT-FILE", "schema_version": 1,
            "record_count": checkpoint.record_count, "head_hash": checkpoint.head_hash,
            "total_supply_nu": checkpoint.total_supply_nu, "signature": checkpoint.signature,
        })
        directory = target.parent if str(target.parent) != "" else Path(".")
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(directory))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, str(target))
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        try:
            self._fsync_directory(directory)
        except OSError as exc:
            raise CheckpointDurabilityError(
                f"checkpoint was replaced on disk at {target} (new checkpoint present, prior "
                f"checkpoint no longer at that path), but containing-directory fsync failed, "
                f"so crash-durability is not confirmed: {exc}",
                path=target, replaced=True) from exc
        return str(target)

    def load_checkpoint_file(self, path):
        """Load and verify a persisted checkpoint file. Any tampering raises CheckpointError."""
        assert_safety_invariants()
        target = self._checkpoint_path(path)
        try:
            raw = target.read_bytes()
        except OSError as exc:
            raise CheckpointError(f"checkpoint file could not be read: {exc}")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise CheckpointError(f"checkpoint file is not valid JSON: {exc}")
        keys = {"kind", "schema_version", "record_count", "head_hash", "total_supply_nu", "signature"}
        if type(data) is not dict or set(data) != keys:
            raise CheckpointError("checkpoint file has missing or unknown fields")
        if type(data["kind"]) is not str or data["kind"] != "MSTC-AUDIT-CHECKPOINT-FILE":
            raise CheckpointError("checkpoint file kind is wrong")
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise CheckpointError("checkpoint file schema_version is wrong")
        if (type(data["record_count"]) is not int or type(data["total_supply_nu"]) is not int
                or type(data["head_hash"]) is not str or type(data["signature"]) is not str):
            raise CheckpointError("checkpoint file fields have the wrong types")
        checkpoint = AuditCheckpoint(data["record_count"], data["head_hash"], data["total_supply_nu"],
                                     data["signature"])
        self._check_signature(checkpoint)
        if _canonical(data) != raw:
            raise CheckpointError("checkpoint file is not in canonical form")
        return checkpoint

    def verify_engine_against_file(self, engine, path):
        """Load the persisted checkpoint file and verify engine against it."""
        assert_safety_invariants()
        checkpoint = self.load_checkpoint_file(path)
        return self.verify_engine(engine, checkpoint)


class MSTCTransferEngine:
    """Simulation-only MSTC-001 transfer engine.

    Offline devices are a SINGLE-ENGINE SIMULATION of disconnected devices: all
    devices' pending transfers live in this one engine. pending_transfers() is the
    authoritative reconciliation view (everything pending). device_pending_transfers()
    and device_visible_pending_nu() are SINGLE-ENGINE DEVICE-SCOPED FILTERING, not
    authenticated device isolation (the caller passes device_id without proving
    device identity). authenticated_device_pending_transfers() and
    authenticated_device_visible_pending_nu() additionally require the registered
    device's simulation device_token.

    All state-changing operations run under one re-entrant lock, verify the
    whole ledger first, validate everything before touching state, and roll
    back completely if anything goes wrong.
    """

    def __init__(self, approval_authority=None):
        assert_safety_invariants()
        self._lock = threading.RLock()
        if approval_authority is not None and type(approval_authority) is not ApprovalAuthority:
            raise MSTCError("approval_authority must be an exact ApprovalAuthority or None.")
        self._approval_authority = approval_authority
        self._accounts = {}          # account_id -> secret key (bytes)
        self._devices = {}           # (account_id, device_id) -> device secret key (bytes)
        self._balances_nu = {}       # account_id -> balance in NU
        self._allowances_nu = {}     # account_id -> reserved offline allowance in NU
        self._pending = []           # list of _PendingOffline
        self._quarantine = []        # list of _Quarantined
        self._records = []           # list of MSTCTransferRecord
        self._tx_ids = set()         # every tx_id ever used
        self._used_approval_ids = set()  # single-use human approval ids already consumed
        self._seeded_nu = 0          # total NU seeded (the supply transfers must conserve)
        self._fault_after_debit = None  # test-only crash hook (callable or None)

    # ---------------- verified authoritative reads ----------------
    # Every authoritative read takes the engine lock and verifies the whole ledger
    # first, so corrupted live state raises AuditIntegrityError instead of
    # returning corrupted figures.

    def _verified_account(self, account_id):
        self.verify_audit_log()
        _require_id(account_id, "account_id")
        if account_id not in self._balances_nu:
            raise InvalidAccountError(f"unknown account {account_id!r}")

    def balance_nu(self, account_id):
        assert_safety_invariants()
        with self._lock:
            self._verified_account(account_id)
            return self._balances_nu[account_id]

    def balance_stc(self, account_id):
        assert_safety_invariants()
        return format_nu_as_stc(self.balance_nu(account_id))

    def available_balance_nu(self, account_id):
        """Balance the account may spend online: balance minus reserved offline allowance."""
        assert_safety_invariants()
        with self._lock:
            self._verified_account(account_id)
            return self._balances_nu[account_id] - self._allowances_nu.get(account_id, 0)

    def offline_allowance_nu(self, account_id):
        """Offline allowance still reserved for this account (NU)."""
        assert_safety_invariants()
        with self._lock:
            self._verified_account(account_id)
            return self._allowances_nu.get(account_id, 0)

    def total_supply_nu(self):
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            return sum(self._balances_nu.values())

    def total_supply_stc(self):
        assert_safety_invariants()
        return format_nu_as_stc(self.total_supply_nu())

    def pending_transfers(self):
        """Authoritative reconciliation view: every pending offline transfer (single-engine simulation)."""
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            return tuple(self._pending)

    def device_pending_transfers(self, account_id, device_id):
        """SINGLE-ENGINE DEVICE-SCOPED FILTERING (not authenticated device isolation).

        The caller passes device_id without proving device identity, so this only
        filters the single engine's pending list; it does not authenticate the device.
        Use authenticated_device_pending_transfers() when the caller must prove
        possession of the registered device's simulation token.

        Device-scoped view: pending transfers of account_id visible to its registered device_id.

        Returns only connected pending transfers of account_id plus pending transfers
        submitted by this specific device_id. Never returns another disconnected
        device's pending transfers.
        """
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            self._require_account(account_id, "account_id")
            _require_id(device_id, "device_id")
            if (account_id, device_id) not in self._devices:
                raise AuthenticationError(f"device {device_id!r} is not registered for {account_id!r}.")
            return tuple(p for p in self._pending
                         if p.sender == account_id and (p.connected is True or p.device_id == device_id))

    def device_visible_pending_nu(self, account_id, device_id):
        """SINGLE-ENGINE DEVICE-SCOPED FILTERING (not authenticated device isolation).

        Total NU of the pending transfers returned by device_pending_transfers().
        The caller passes device_id without proving device identity.
        """
        assert_safety_invariants()
        return sum(p.amount_nu for p in self.device_pending_transfers(account_id, device_id))

    def _device_read_token(self, account_id, device_id):
        key = self._devices.get((account_id, device_id))
        if type(key) is not bytes:
            return None
        return hmac.new(key, _canonical({"kind": "MSTC-DEVICE-READ-TOKEN", "account_id": account_id,
                                         "device_id": device_id}), "sha256").hexdigest()

    def device_read_token(self, account_id, device_id, device_secret):
        """Simulation helper: the device's read token, issued only to a caller holding device_secret."""
        assert_safety_invariants()
        with self._lock:
            self._require_account(account_id, "account_id")
            _require_id(device_id, "device_id")
            key = self._devices.get((account_id, device_id))
            if type(key) is not bytes:
                raise AuthenticationError(f"device {device_id!r} is not registered for {account_id!r}.")
            try:
                given = _require_secret(device_secret)
            except AuthenticationError:
                raise AuthenticationError("device_secret is missing or invalid.")
            if not hmac.compare_digest(given, key):
                raise AuthenticationError("device_secret does not match the registered device.")
            return self._device_read_token(account_id, device_id)

    def _authenticated_device_view(self, account_id, device_id, device_token):
        self.verify_audit_log()
        if type(account_id) is not str:
            raise InvalidAccountError("account_id must be text.")
        if type(device_id) is not str:
            raise InvalidAccountError("device_id must be text.")
        self._require_account(account_id, "account_id")
        _require_id(device_id, "device_id")
        expected = self._device_read_token(account_id, device_id)
        if expected is None:
            raise AuthenticationError(f"device {device_id!r} is not registered for {account_id!r}.")
        if type(device_token) is not str or re.fullmatch(r"\A[0-9a-f]{64}\Z", device_token) is None:
            raise AuthenticationError("device_token is missing or malformed.")
        if not hmac.compare_digest(expected, device_token):
            raise AuthenticationError("device_token does not match this registered device.")
        return tuple(p for p in self._pending
                     if p.sender == account_id and (p.connected is True or p.device_id == device_id))

    def authenticated_device_pending_transfers(self, account_id, device_id, device_token):
        """Authenticated device-bound read of the device-scoped pending transfers.

        Binds single-engine read access to the simulation device_token issued for the
        registered device (device_read_token()): it proves possession of that token,
        not hardware-backed remote attestation. Wrong, foreign, malformed or
        non-text tokens raise AuthenticationError (the same error type used for
        invalid device authentication on offline device transfers).
        """
        assert_safety_invariants()
        with self._lock:
            return self._authenticated_device_view(account_id, device_id, device_token)

    def authenticated_device_visible_pending_nu(self, account_id, device_id, device_token):
        """Authenticated device-bound read: total NU visible to the registered device.

        Binds single-engine read access to the simulation device_token (possession of
        the token, not hardware-backed remote attestation).
        """
        assert_safety_invariants()
        with self._lock:
            return sum(p.amount_nu for p in self._authenticated_device_view(account_id, device_id, device_token))

    def quarantined_transfers(self):
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            return tuple(self._quarantine)

    def audit_records(self):
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            return tuple(self._records)

    def accounts(self):
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            return tuple(sorted(self._accounts))

    def registered_devices(self):
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            return tuple(sorted(self._devices))

    # v1 read names kept as verified aliases
    @property
    def records(self):
        """Read-only verified view of the audit log (a tuple)."""
        assert_safety_invariants()
        return self.audit_records()

    def all_balances_nu(self):
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            return dict(self._balances_nu)

    def get_balance_nu(self, account_id):
        assert_safety_invariants()
        return self.balance_nu(account_id)

    def get_balance_stc(self, account_id):
        assert_safety_invariants()
        return self.balance_stc(account_id)

    def get_allowance_nu(self, account_id):
        assert_safety_invariants()
        return self.offline_allowance_nu(account_id)

    def get_available_nu(self, account_id):
        assert_safety_invariants()
        return self.available_balance_nu(account_id)

    def pending_offline(self):
        assert_safety_invariants()
        return self.pending_transfers()

    def quarantined(self):
        assert_safety_invariants()
        return self.quarantined_transfers()

    # ---------------- internal helpers ----------------

    def _check_state_types(self):
        """Exact container types for every internal container (subclasses/tuples rejected)."""
        for name, value, expected in (
            ("accounts", self._accounts, dict),
            ("devices", self._devices, dict),
            ("balances", self._balances_nu, dict),
            ("allowances", self._allowances_nu, dict),
            ("pending offline list", self._pending, list),
            ("quarantine ledger", self._quarantine, list),
            ("audit log", self._records, list),
            ("tx_id index", self._tx_ids, set),
            ("used approval id set", self._used_approval_ids, set),
        ):
            if type(value) is not expected:
                raise AuditIntegrityError(f"{name} is not a plain {expected.__name__}")

    def _snapshot(self):
        return (
            dict(self._accounts), dict(self._devices), dict(self._balances_nu), dict(self._allowances_nu),
            list(self._pending), list(self._quarantine), list(self._records),
            set(self._tx_ids), set(self._used_approval_ids), self._seeded_nu,
        )

    def _restore(self, snap):
        (accounts, devices, balances, allowances, pending, quarantine, records, tx_ids, used, seeded) = snap
        self._accounts = accounts
        self._devices = devices
        self._used_approval_ids = used
        self._balances_nu = balances
        self._allowances_nu = allowances
        self._pending = pending
        self._quarantine = quarantine
        self._records = records
        self._tx_ids = tx_ids
        self._seeded_nu = seeded

    def _append_record(self, tx_id, action, mode, sender, receiver, device_id, amount_nu, auth_token,
                       ref_tx_id="", device_auth_token="", approval_id="", approved_by="",
                       approval_expires_at=0, approval_signature=""):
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
            device_auth_token=device_auth_token,
            approval_id=approval_id,
            approved_by=approved_by,
            approval_expires_at=approval_expires_at,
            approval_signature=approval_signature,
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
        if _is_reserved_tx_id(tx_id):
            raise ReservedTransactionIdError(
                f"tx_id {tx_id!r} is reserved for settlement/quarantine/resolution records; nothing was changed."
            )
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
        assert_safety_invariants()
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

    def register_device(self, account_id, device_id, device_secret):
        """Register a device credential for account_id, separate from the account owner's secret.

        OFFLINE_DEVICE transfers must carry both the owner's device-bound authorisation and
        a signature made with this device credential.
        """
        assert_safety_invariants()
        with self._lock:
            self.verify_audit_log()
            self._require_account(account_id, "account_id")
            _require_id(device_id, "device_id")
            key = _require_secret(device_secret)
            if (account_id, device_id) in self._devices:
                raise InvalidAccountError(f"device {device_id!r} is already registered for {account_id!r}")
            if any(hmac.compare_digest(k, key) for k in self._accounts.values() if type(k) is bytes):
                raise AuthenticationError("device_secret must be different from every account secret.")
            if any(hmac.compare_digest(k, key) for k in self._devices.values() if type(k) is bytes):
                raise AuthenticationError("device_secret is already used by another device.")
            self._devices[(account_id, device_id)] = key
            try:
                self.verify_audit_log()
            except BaseException:
                del self._devices[(account_id, device_id)]
                raise
            return True

    @classmethod
    def from_v10_baseline(cls, secret_keys=None, approval_authority=None):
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
        engine = cls(approval_authority=approval_authority)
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

    def sign(self, signer, tx_id, mode, sender, receiver, amount_stc, device_id=None):
        """Simulation helper: make signer's HMAC-SHA256 token for a transfer (amount in whole STC).

        Modes: ONLINE, OFFLINE, OFFLINE_DEVICE (requires device_id, which is bound into the
        signed payload), ALLOWANCE_ALLOCATE and ALLOWANCE_RELEASE (separate domains).
        """
        assert_safety_invariants()
        with self._lock:
            self._require_account(signer, "signer")
            _require_id(tx_id, "tx_id")
            if type(mode) is not str or mode not in (
                    "ONLINE", "OFFLINE", "OFFLINE_DEVICE", "ALLOWANCE_ALLOCATE", "ALLOWANCE_RELEASE"):
                raise MSTCError(
                    "mode must be ONLINE, OFFLINE, OFFLINE_DEVICE, ALLOWANCE_ALLOCATE or ALLOWANCE_RELEASE.")
            _require_id(sender, "sender")
            if type(receiver) is not str:
                raise InvalidAccountError("receiver must be text.")
            if receiver != "":
                _require_id(receiver, "receiver")
            amount_nu = stc_to_nu(amount_stc)
            if mode == "OFFLINE_DEVICE":
                _require_id(device_id, "device_id")
                return _compute_device_owner_auth(self._accounts[signer], tx_id, sender, receiver,
                                                  amount_nu, device_id)
            if device_id is not None:
                raise MSTCError("device_id is only used with mode OFFLINE_DEVICE.")
            return _compute_auth(self._accounts[signer], tx_id, mode, sender, receiver, amount_nu)

    def sign_device(self, account_id, device_id, tx_id, sender, receiver, amount_stc):
        """Simulation helper: make the registered device's HMAC-SHA256 token for an OFFLINE_DEVICE transfer."""
        assert_safety_invariants()
        with self._lock:
            self._require_account(account_id, "account_id")
            _require_id(device_id, "device_id")
            _require_id(tx_id, "tx_id")
            _require_id(sender, "sender")
            _require_id(receiver, "receiver")
            amount_nu = stc_to_nu(amount_stc)
            key = self._devices.get((account_id, device_id))
            if type(key) is not bytes:
                raise AuthenticationError(f"device {device_id!r} is not registered for {account_id!r}.")
            return _compute_device_auth(key, tx_id, sender, receiver, amount_nu, device_id)

    # ---------------- online authoritative transfer ----------------

    def share_credit(self, sender, receiver, amount, *, tx_id, auth_token):
        """Online atomic transfer of whole STC from sender to receiver (see transfer_online)."""
        assert_safety_invariants()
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
            self._verify_auth(account_id, auth_token, tx_id, "ALLOWANCE_ALLOCATE", account_id, "", amount_nu)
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
            self._verify_auth(account_id, auth_token, tx_id, "ALLOWANCE_RELEASE", account_id, "", amount_nu)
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

    def _verify_device_auth(self, account_id, device_id, device_auth_token, tx_id, sender, receiver, amount_nu):
        """Check the registered device's HMAC-SHA256 token (device_id bound into the payload)."""
        key = self._devices.get((account_id, device_id))
        if type(key) is not bytes:
            raise AuthenticationError(f"device {device_id!r} is not registered for {account_id!r}.")
        if type(device_auth_token) is not str:
            raise AuthenticationError(
                f"device authentication token must be text, got {type(device_auth_token).__name__}.")
        if re.fullmatch(r"\A[0-9a-f]{64}\Z", device_auth_token) is None:
            raise AuthenticationError("device authentication token is not a 64-character lowercase hex HMAC.")
        expected = _compute_device_auth(key, tx_id, sender, receiver, amount_nu, device_id)
        if not hmac.compare_digest(expected, device_auth_token):
            raise AuthenticationError("device authentication failed: token does not match this device/transfer.")
        return True

    def _submit_offline(self, sender, receiver, amount, tx_id, auth_token, device_id, connected,
                        device_auth_token=""):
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
            if connected:
                if device_auth_token != "":
                    raise AuthenticationError("device_auth_token is only used for OFFLINE_DEVICE transfers.")
                self._verify_auth(sender, auth_token, tx_id, "OFFLINE", sender, receiver, amount_nu)
            else:
                # Device-bound: the owner's authorisation binds device_id, AND the registered
                # device must sign with its own separate credential.
                if type(auth_token) is not str or re.fullmatch(r"\A[0-9a-f]{64}\Z", auth_token) is None:
                    raise AuthenticationError("authentication token is missing or malformed.")
                expected = _compute_device_owner_auth(self._accounts[sender], tx_id, sender, receiver,
                                                      amount_nu, device_id)
                if not hmac.compare_digest(expected, auth_token):
                    raise AuthenticationError("authentication failed: token does not match this device transfer.")
                self._verify_device_auth(sender, device_id, device_auth_token, tx_id, sender, receiver, amount_nu)

            allowance = self._allowances_nu.get(sender, 0)
            balance = self._balances_nu[sender]
            if connected:
                # Connected submission: the authoritative ledger sees every pending transfer.
                remaining = allowance - self._pending_nu_for(sender) - self._quarantined_nu_for(sender)
                if remaining < amount_nu:
                    raise OfflineAllowanceError(
                        f"{sender} has {max(0, remaining)} NU of offline allowance left but tried to send "
                        f"{amount_nu} NU offline; nothing was changed."
                    )
                if balance < self._pending_nu_for(sender) + amount_nu:
                    raise InsufficientBalanceError(f"{sender} balance cannot back this offline transfer.")
            else:
                # Disconnected device: strict local visibility. It sees only its own pending
                # transfers on this device, never those of other disconnected devices.
                # Aggregate checks across devices happen only in reconcile_offline_transfers().
                own_pending = self._pending_nu_for(sender, device_id)
                if own_pending + amount_nu > allowance:
                    raise OfflineAllowanceError(
                        f"{sender} device {device_id} has {max(0, allowance - own_pending)} NU of offline "
                        f"allowance left locally but tried to send {amount_nu} NU; nothing was changed."
                    )
                if own_pending + amount_nu > balance:
                    raise InsufficientBalanceError(
                        f"{sender} balance cannot back this offline transfer on device {device_id}.")

            snap = self._snapshot()
            try:
                self._pending.append(_PendingOffline(
                    tx_id=tx_id, sender=sender, receiver=receiver, device_id=device_id,
                    amount_nu=amount_nu, auth_token=auth_token, device_auth_token=device_auth_token,
                    connected=connected,
                ))
                record = self._append_record(
                    tx_id, "OFFLINE_PENDING", mode, sender, receiver, device_id, amount_nu, auth_token,
                    device_auth_token=device_auth_token,
                )
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return record

    def submit_offline_transfer(self, sender, receiver, amount, *, tx_id, auth_token, device_id="local"):
        """Record a signed offline transfer while connected to the authoritative ledger (pending)."""
        assert_safety_invariants()
        return self._submit_offline(sender, receiver, amount, tx_id, auth_token, device_id, True)

    def record_device_offline_transfer(self, sender, receiver, amount, *, tx_id, auth_token, device_id,
                                       device_auth_token):
        """Record a signed offline transfer made by a disconnected, registered device (pending).

        Requires the owner's device-bound authorisation (auth_token) and the registered
        device's own signature (device_auth_token). The device can only check its own
        local spending against the allowance and balance, so two disconnected devices may
        together exceed them. reconcile_offline_transfers() detects that and quarantines
        the conflicting transfers.
        """
        assert_safety_invariants()
        return self._submit_offline(sender, receiver, amount, tx_id, auth_token, device_id, False,
                                    device_auth_token)

    def _settle_pending(self, p, new_tx_id):
        self._balances_nu[p.sender] -= p.amount_nu
        self._balances_nu[p.receiver] += p.amount_nu
        self._allowances_nu[p.sender] -= p.amount_nu
        self._pending.remove(p)
        return self._append_record(
            new_tx_id, "OFFLINE_SETTLED", "OFFLINE", p.sender, p.receiver, p.device_id, p.amount_nu, p.auth_token,
            ref_tx_id=p.tx_id, device_auth_token=p.device_auth_token,
        )

    def _quarantine_pending(self, p, new_tx_id, reason):
        self._pending.remove(p)
        self._quarantine.append(_Quarantined(
            tx_id=p.tx_id, sender=p.sender, receiver=p.receiver, device_id=p.device_id,
            amount_nu=p.amount_nu, auth_token=p.auth_token, device_auth_token=p.device_auth_token,
            reason=reason,
        ))
        return self._append_record(
            new_tx_id, "OFFLINE_QUARANTINED", "OFFLINE", p.sender, p.receiver, p.device_id, p.amount_nu,
            p.auth_token, ref_tx_id=p.tx_id, device_auth_token=p.device_auth_token,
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

    def resolve_quarantine(self, tx_id, decision=None, approval=None, **caller_asserted):
        """Human decision on a quarantined offline transfer: "settle" or "cancel".

        Needs an authenticated, transaction-bound, single-use HumanApprovalToken issued by
        the separate ApprovalAuthority registered with this engine. Caller-asserted flags
        such as human_approved=True / approved_by="..." are rejected.
        The approval_id and verified operator_id are written into the audit record.
        Settling still requires the transfer to fit the sender's allowance and balance.
        """
        assert_safety_invariants()
        with self._lock:
            if caller_asserted:
                raise ApprovalError(
                    "caller-asserted approval (e.g. human_approved/approved_by) is not accepted; "
                    "pass a signed HumanApprovalToken as approval=.")
            self.verify_audit_log()
            if type(decision) is not str or decision not in ("settle", "cancel"):
                raise MSTCError('decision must be "settle" or "cancel".')
            _require_id(tx_id, "tx_id")
            authority = self._approval_authority
            if type(authority) is not ApprovalAuthority:
                raise ApprovalError("no ApprovalAuthority is registered with this engine.")
            operator_id = ApprovalAuthority.verify_approval(authority, approval, tx_id, decision)
            if approval.approval_id in self._used_approval_ids:
                raise ApprovalError(f"approval {approval.approval_id!r} was already used (single-use).")
            match = [q for q in self._quarantine if q.tx_id == tx_id]
            if not match:
                raise MSTCError(f"no quarantined offline transfer with tx_id {tx_id!r}")
            q = match[0]
            new_id = self._derived_id("R", q.tx_id)
            if new_id in self._tx_ids:
                raise MSTCError("quarantined transfer was already resolved")
            evidence = dict(device_auth_token=q.device_auth_token, approval_id=approval.approval_id,
                            approved_by=operator_id, approval_expires_at=approval.expires_at_epoch,
                            approval_signature=approval.signature)
            snap = self._snapshot()
            try:
                self._used_approval_ids.add(approval.approval_id)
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
                                        q.device_id, q.amount_nu, q.auth_token, ref_tx_id=q.tx_id, **evidence)
                else:
                    self._quarantine.remove(q)
                    self._append_record(new_id, "OFFLINE_CANCELLED", "OFFLINE", q.sender, q.receiver,
                                        q.device_id, q.amount_nu, q.auth_token, ref_tx_id=q.tx_id, **evidence)
                self.verify_audit_log()
            except BaseException:
                self._restore(snap)
                raise
            return new_id

    def verify_against_checkpoint(self, checkpoint, anchor):
        """Verify this ledger still contains the independently signed checkpoint (see AuditCheckpointAnchor)."""
        assert_safety_invariants()
        if type(anchor) is not AuditCheckpointAnchor:
            raise CheckpointError("anchor must be an exact AuditCheckpointAnchor.")
        return AuditCheckpointAnchor.verify_engine(anchor, self, checkpoint)

    # ---------------- audit verification ----------------

    def verify_audit_log(self):
        """Replay every audit record in order and check everything. Raises on failure.

        Fail-closed: any corrupted in-memory state ends in AuditIntegrityError,
        never an uncaught TypeError/AttributeError.
        Holds the engine's re-entrant lock, so a concurrent reader never sees a
        half-finished (torn) transfer.
        """
        assert_safety_invariants()
        with self._lock:
            return self._verify_audit_log_locked()

    def _verify_audit_log_locked(self):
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
            ("devices", self._devices, dict),
            ("balances", self._balances_nu, dict),
            ("allowances", self._allowances_nu, dict),
            ("pending offline list", self._pending, list),
            ("quarantine ledger", self._quarantine, list),
            ("audit log", self._records, list),
            ("tx_id index", self._tx_ids, set),
            ("used approval id set", self._used_approval_ids, set),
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
        for pair, key in self._devices.items():
            if (type(pair) is not tuple or len(pair) != 2 or not _is_valid_id(pair[0])
                    or not _is_valid_id(pair[1])):
                errors.append("devices: invalid (account_id, device_id) key")
            elif pair[0] not in accounts:
                errors.append("devices: device registered for an unknown account")
            if type(key) is not bytes or len(key) < 16:
                errors.append("devices: bad device key")
        approvals_seen = set()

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
                    entry["auth_token"], entry["device_auth_token"]) == (
                rec.sender, rec.receiver, rec.device_id, rec.amount_nu, rec.auth_token, rec.device_auth_token)

        def auth_ok(rec, signed_tx_id, mode):
            key = accounts.get(rec.sender)
            if type(key) is not bytes or not _is_hash(rec.auth_token) or type(signed_tx_id) is not str:
                return False
            if mode == "OFFLINE_DEVICE":
                if type(rec.device_id) is not str:
                    return False
                expected = _compute_device_owner_auth(key, signed_tx_id, rec.sender, rec.receiver,
                                                      rec.amount_nu, rec.device_id)
            else:
                expected = _compute_auth(key, signed_tx_id, mode, rec.sender, rec.receiver, rec.amount_nu)
            return hmac.compare_digest(expected, rec.auth_token)

        def device_auth_ok(rec, signed_tx_id):
            key = self._devices.get((rec.sender, rec.device_id))
            if type(key) is not bytes or not _is_hash(rec.device_auth_token) or type(signed_tx_id) is not str:
                return False
            expected = _compute_device_auth(key, signed_tx_id, rec.sender, rec.receiver, rec.amount_nu,
                                            rec.device_id)
            return hmac.compare_digest(expected, rec.device_auth_token)

        def approval_problem(rec, resolution):
            """Check the human-approval evidence recorded on a resolution record."""
            if not resolution:
                if (rec.approval_id != "" or rec.approved_by != "" or rec.approval_expires_at != 0
                        or rec.approval_signature != ""):
                    return "unexpected human-approval evidence"
                return None
            if not _is_valid_id(rec.approval_id) or not _is_valid_id(rec.approved_by):
                return "resolution record lacks valid approval_id / approved_by"
            if rec.approval_id in approvals_seen:
                return "approval_id reused"
            approvals_seen.add(rec.approval_id)
            authority = self._approval_authority
            if type(authority) is not ApprovalAuthority:
                return "no ApprovalAuthority registered to verify the recorded approval"
            decision = "cancel" if rec.action == "OFFLINE_CANCELLED" else "settle"
            token = HumanApprovalToken(rec.approval_id, rec.ref_tx_id, decision, rec.approved_by,
                                       rec.approval_expires_at, rec.approval_signature)
            try:
                expected = ApprovalAuthority._signature(authority, token)
            except Exception:
                return "recorded approval could not be checked"
            if not _is_hash(rec.approval_signature) or not hmac.compare_digest(expected, rec.approval_signature):
                return "recorded approval signature does not verify"
            if type(authority._operators) is not set or rec.approved_by not in authority._operators:
                return "recorded approving operator is not registered"
            return None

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
                          "auth_token", "device_auth_token", "approval_id", "approved_by",
                          "approval_signature", "timestamp_utc"):
                if type(getattr(rec, fname)) is not str:
                    errors.append(f"{where}: {fname} must be text")
                    text_ok = False
            if type(rec.approval_expires_at) is not int:
                errors.append(f"{where}: approval_expires_at must be a whole number")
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
                if type(rec.tx_id) is str and not _is_reserved_tx_id(rec.tx_id):
                    errors.append(f"{where}: derived record tx_id is outside the reserved namespace")
            else:
                if rec.ref_tx_id != "":
                    errors.append(f"{where}: ref_tx_id must be empty for {action}")
                if _is_reserved_tx_id(rec.tx_id):
                    errors.append(f"{where}: user record uses a reserved derived tx_id")

            # device signature only on OFFLINE_DEVICE pending records and records derived from them
            if rec.device_auth_token != "" and not _is_hash(rec.device_auth_token):
                errors.append(f"{where}: device_auth_token is malformed")
            if action not in ("OFFLINE_PENDING", "OFFLINE_SETTLED", "OFFLINE_QUARANTINED",
                              "OFFLINE_CANCELLED") and rec.device_auth_token != "":
                errors.append(f"{where}: unexpected device_auth_token")
            if action == "OFFLINE_PENDING" and rec.mode == "OFFLINE" and rec.device_auth_token != "":
                errors.append(f"{where}: connected OFFLINE record must not carry a device_auth_token")
            if action == "OFFLINE_PENDING" and rec.mode == "OFFLINE_DEVICE" and rec.device_auth_token == "":
                errors.append(f"{where}: OFFLINE_DEVICE record is missing its device_auth_token")

            if not derived or action == "OFFLINE_QUARANTINED":
                problem = approval_problem(rec, False)
                if problem:
                    errors.append(f"{where}: {problem}")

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
                if not auth_ok(rec, rec.tx_id, action):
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
                    if remaining < rec.amount_nu:
                        errors.append(f"{where}: offline transfer exceeds the offline allowance")
                        continue
                    if balances[rec.sender] < pend_sum(rec.sender) + rec.amount_nu:
                        errors.append(f"{where}: offline transfer is not backed by the sender balance")
                        continue
                else:
                    # strict local visibility: only this device's own pending transfers
                    own = pend_sum(rec.sender, rec.device_id)
                    if own + rec.amount_nu > allowances[rec.sender]:
                        errors.append(f"{where}: offline transfer exceeds the offline allowance")
                        continue
                    if own + rec.amount_nu > balances[rec.sender]:
                        errors.append(f"{where}: offline transfer is not backed by the sender balance")
                        continue
                    if not device_auth_ok(rec, rec.tx_id):
                        errors.append(f"{where}: device authentication token does not verify")
                entry = {"tx_id": rec.tx_id, "sender": rec.sender, "receiver": rec.receiver,
                         "device_id": rec.device_id, "amount_nu": rec.amount_nu,
                         "auth_token": rec.auth_token, "device_auth_token": rec.device_auth_token,
                         "connected": rec.mode == "OFFLINE",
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
                if entry["mode"] == "OFFLINE_DEVICE":
                    if not device_auth_ok(rec, rec.ref_tx_id):
                        errors.append(f"{where}: device authentication token does not verify")
                elif rec.device_auth_token != "":
                    errors.append(f"{where}: unexpected device_auth_token")
                problem = approval_problem(rec, False)
                if problem:
                    errors.append(f"{where}: {problem}")
                pending.remove(entry)
                quarantine.append(entry)

            elif action == "OFFLINE_SETTLED":
                if rec.mode != "OFFLINE":
                    errors.append(f"{where}: malformed OFFLINE_SETTLED mode")
                entry = originals.get(rec.ref_tx_id)
                if entry is None or not same_transfer(entry, rec):
                    errors.append(f"{where}: OFFLINE_SETTLED without a matching offline transfer")
                    continue
                resolution = False
                if entry in pending:
                    if rec.tx_id != MSTCTransferEngine._derived_id("S", rec.ref_tx_id):
                        errors.append(f"{where}: settlement tx_id is not derived from ref_tx_id")
                    pending.remove(entry)
                elif entry in quarantine:
                    resolution = True
                    if rec.tx_id != MSTCTransferEngine._derived_id("R", rec.ref_tx_id):
                        errors.append(f"{where}: resolution tx_id is not derived from ref_tx_id")
                    quarantine.remove(entry)
                else:
                    errors.append(f"{where}: offline transfer was already settled or cancelled")
                    continue
                if not auth_ok(rec, rec.ref_tx_id, entry["mode"]):
                    errors.append(f"{where}: authentication token does not verify")
                if entry["mode"] == "OFFLINE_DEVICE":
                    if not device_auth_ok(rec, rec.ref_tx_id):
                        errors.append(f"{where}: device authentication token does not verify")
                elif rec.device_auth_token != "":
                    errors.append(f"{where}: unexpected device_auth_token")
                problem = approval_problem(rec, resolution)
                if problem:
                    errors.append(f"{where}: {problem}")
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
                if entry["mode"] == "OFFLINE_DEVICE":
                    if not device_auth_ok(rec, rec.ref_tx_id):
                        errors.append(f"{where}: device authentication token does not verify")
                elif rec.device_auth_token != "":
                    errors.append(f"{where}: unexpected device_auth_token")
                problem = approval_problem(rec, True)
                if problem:
                    errors.append(f"{where}: {problem}")
                quarantine.remove(entry)

        # ---- compare replay with live state ----
        for name, live in (("balances", self._balances_nu), ("allowances", self._allowances_nu)):
            for k, v in live.items():
                if not _is_valid_id(k):
                    errors.append(f"{name}: invalid account id")
                if type(v) is not int or v < 0:
                    errors.append(f"{name}: value for {k!r} must be a whole number >= 0")
        if any(type(a) is not str for a in self._used_approval_ids):
            errors.append("used approval id set contains a non-text id")
        elif approvals_seen != self._used_approval_ids:
            errors.append("used approval ids do not match the audit log")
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
                    or any(type(x) is not str for x in (p.tx_id, p.sender, p.receiver, p.device_id, p.auth_token,
                                                       p.device_auth_token))):
                errors.append("pending offline entry has a field of the wrong type")
                continue
            live_pending.append({"tx_id": p.tx_id, "sender": p.sender, "receiver": p.receiver,
                                 "device_id": p.device_id, "amount_nu": p.amount_nu,
                                 "auth_token": p.auth_token, "device_auth_token": p.device_auth_token,
                                 "connected": p.connected})
        replay_pending = [{k: p[k] for k in ("tx_id", "sender", "receiver", "device_id", "amount_nu",
                                             "auth_token", "device_auth_token", "connected")} for p in pending]
        if live_pending != replay_pending:
            errors.append("pending offline transfers do not match the audit log")
        live_quar = []
        for q in self._quarantine:
            if type(q) is not _Quarantined:
                errors.append("quarantine ledger contains a non-exact entry")
                continue
            if (type(q.amount_nu) is not int
                    or any(type(x) is not str for x in (q.tx_id, q.sender, q.receiver, q.device_id,
                                                       q.auth_token, q.device_auth_token, q.reason))):
                errors.append("quarantine entry has a field of the wrong type")
                continue
            live_quar.append((q.tx_id, q.sender, q.receiver, q.device_id, q.amount_nu, q.auth_token,
                              q.device_auth_token))
        replay_quar = [(q["tx_id"], q["sender"], q["receiver"], q["device_id"], q["amount_nu"], q["auth_token"],
                        q["device_auth_token"])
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
                                     auth_token=e.sign("sim_user_1", "ALLOC", "ALLOWANCE_ALLOCATE", "sim_user_1", "", amount))
        return e

    def offline(e, s, r, amt, tx, device=None):
        if device is None:
            auth = e.sign(s, tx, "OFFLINE", s, r, amt)
            return e.submit_offline_transfer(s, r, amt, tx_id=tx, auth_token=auth)
        if (s, device) not in e._devices:
            e.register_device(s, device, f"self-check device secret for {s}/{device}")
        auth = e.sign(s, tx, "OFFLINE_DEVICE", s, r, amt, device_id=device)
        dev = e.sign_device(s, device, tx, s, r, amt)
        return e.record_device_offline_transfer(s, r, amt, tx_id=tx, auth_token=auth, device_id=device,
                                                device_auth_token=dev)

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
