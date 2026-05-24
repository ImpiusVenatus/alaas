"""Chain verification using engine canonicalization (mirrors auditlog_verify)."""

from dataclasses import dataclass, field
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.crypto.canonical import canonical_event_bytes, canonical_seal_bytes
from app.crypto.chain import compute_entry_hash, genesis_hash


@dataclass
class VerificationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    events_checked: int = 0
    seals_checked: int = 0


def _parse_ts(value: str | None):
    from datetime import datetime

    if value is None:
        return None
    if isinstance(value, str):
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        return datetime.fromisoformat(value)
    return value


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

        from uuid import UUID

        canonical = canonical_event_bytes(
            event_id=UUID(str(event["id"])),
            stream_id=UUID(str(event["stream_id"])),
            seq=seq,
            server_ts=_parse_ts(event["server_ts"]),
            client_ts=_parse_ts(event.get("client_ts")),
            actor=event["actor"],
            action=event["action"],
            resource=event["resource"],
            data=event.get("data", {}),
        )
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
        body = canonical_seal_bytes(
            stream_id=__import__("uuid").UUID(str(seal["stream_id"])),
            seq=seal["seq"],
            entry_hash=bytes.fromhex(seal["entry_hash"])
            if isinstance(seal["entry_hash"], str)
            else seal["entry_hash"],
            signed_at=_parse_ts(seal["signed_at"]),
            key_id=seal["key_id"],
        )
        sig = seal["signature"]
        if isinstance(sig, str):
            sig = bytes.fromhex(sig)
        try:
            public_key.verify(sig, body)
        except Exception:
            result.ok = False
            result.errors.append(f"Invalid seal signature at seq {seal['seq']}")
            continue

        event_hash = hash_by_seq.get(seal["seq"])
        if event_hash is None:
            result.ok = False
            result.errors.append(f"Seal at seq {seal['seq']} references missing event")
            continue
        if isinstance(event_hash, str):
            event_hash = bytes.fromhex(event_hash)
        sealed_hash = (
            bytes.fromhex(seal["entry_hash"])
            if isinstance(seal["entry_hash"], str)
            else seal["entry_hash"]
        )
        if sealed_hash != event_hash:
            result.ok = False
            result.errors.append(
                f"Seal hash mismatch at seq {seal['seq']}: chain rewritten after sealing"
            )

    return result
