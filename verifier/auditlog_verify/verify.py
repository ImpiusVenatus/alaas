"""Verification logic — mirrors engine canonicalization."""

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import canonicaljson
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

GENESIS_PREFIX = "AUDITLOG-GENESIS-v1:"


def _iso_ts(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_ts(s: str | None) -> datetime | None:
    if s is None:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def canonical_event_bytes(event: dict[str, Any]) -> bytes:
    payload = {
        "action": event["action"],
        "actor": event["actor"],
        "client_ts": _iso_ts(_parse_ts(event.get("client_ts")) if isinstance(event.get("client_ts"), str) else event.get("client_ts")),
        "data": event.get("data", {}),
        "id": str(event["id"]),
        "resource": event["resource"],
        "seq": event["seq"],
        "server_ts": _iso_ts(_parse_ts(event["server_ts"]) if isinstance(event["server_ts"], str) else event["server_ts"]),
        "stream_id": str(event["stream_id"]),
    }
    return canonicaljson.encode_canonical_json(payload)


def canonical_seal_bytes(seal: dict[str, Any]) -> bytes:
    payload = {
        "entry_hash": seal["entry_hash"] if isinstance(seal["entry_hash"], str) else seal["entry_hash"].hex(),
        "key_id": seal["key_id"],
        "seq": seal["seq"],
        "signed_at": _iso_ts(_parse_ts(seal["signed_at"]) if isinstance(seal["signed_at"], str) else seal["signed_at"]),
        "stream_id": str(seal["stream_id"]),
    }
    return canonicaljson.encode_canonical_json(payload)


def genesis_hash(stream_id: uuid.UUID | str) -> bytes:
    return hashlib.sha256(f"{GENESIS_PREFIX}{stream_id}".encode()).digest()


def compute_entry_hash(canonical_bytes: bytes, prev_hash: bytes) -> bytes:
    return hashlib.sha256(canonical_bytes + prev_hash).digest()


@dataclass
class VerificationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    events_checked: int = 0
    seals_checked: int = 0


def verify_chain(
    events: list[dict[str, Any]],
    seals: list[dict[str, Any]],
    public_key_pem: bytes | str,
) -> VerificationResult:
    result = VerificationResult(ok=True)
    if not events:
        result.ok = False
        result.errors.append("No events to verify")
        return result

    sorted_events = sorted(events, key=lambda e: e["seq"])
    stream_id = sorted_events[0]["stream_id"]
    prev_hash = genesis_hash(stream_id)
    expected_seq = 1

    for event in sorted_events:
        seq = event["seq"]
        if seq != expected_seq:
            result.ok = False
            result.errors.append(f"Gap or duplicate at seq {seq}: expected {expected_seq}")
            return result

        canonical = canonical_event_bytes(event)
        entry_hash = compute_entry_hash(canonical, prev_hash)
        stored_hash = event.get("entry_hash")
        if isinstance(stored_hash, str):
            stored_hash = bytes.fromhex(stored_hash)

        if stored_hash != entry_hash:
            result.ok = False
            result.errors.append(f"Hash mismatch at seq {seq}: chain tampered")
            return result

        prev_hash = entry_hash
        expected_seq += 1
        result.events_checked += 1

    if isinstance(public_key_pem, str):
        public_key_pem = public_key_pem.encode()

    public_key = serialization.load_pem_public_key(public_key_pem)
    if not isinstance(public_key, Ed25519PublicKey):
        result.ok = False
        result.errors.append("Public key must be Ed25519")
        return result

    hash_by_seq = {e["seq"]: e.get("entry_hash") for e in sorted_events}
    for seal in sorted(seals, key=lambda s: s["seq"]):
        result.seals_checked += 1
        body = canonical_seal_bytes(seal)
        sig = seal["signature"]
        if isinstance(sig, str):
            sig = bytes.fromhex(sig)
        try:
            public_key.verify(sig, body)
        except Exception:
            result.ok = False
            result.errors.append(f"Invalid seal signature at seq {seal['seq']}")
            continue

        sealed_hash = seal["entry_hash"]
        if isinstance(sealed_hash, str):
            sealed_hash = sealed_hash if len(sealed_hash) == 64 else sealed_hash
            sealed_hash_bytes = bytes.fromhex(sealed_hash)
        else:
            sealed_hash_bytes = sealed_hash

        event_hash = hash_by_seq.get(seal["seq"])
        if event_hash is None:
            result.ok = False
            result.errors.append(f"Seal at seq {seal['seq']} references missing event")
            continue
        if isinstance(event_hash, str):
            event_hash = bytes.fromhex(event_hash)
        if sealed_hash_bytes != event_hash:
            result.ok = False
            result.errors.append(
                f"Seal hash mismatch at seq {seal['seq']}: chain rewritten after sealing"
            )

    return result
