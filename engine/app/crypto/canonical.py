"""Canonical JSON (JCS-style) serialization for hash chaining."""

import uuid
from datetime import datetime, timezone
from typing import Any

import canonicaljson


def _iso_ts(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def canonical_event_bytes(
    *,
    event_id: uuid.UUID,
    stream_id: uuid.UUID,
    seq: int,
    server_ts: datetime,
    client_ts: datetime | None,
    actor: dict[str, Any],
    action: str,
    resource: dict[str, Any],
    data: dict[str, Any],
) -> bytes:
    """Produce deterministic UTF-8 bytes for hashing."""
    payload = {
        "action": action,
        "actor": actor,
        "client_ts": _iso_ts(client_ts),
        "data": data,
        "id": str(event_id),
        "resource": resource,
        "seq": seq,
        "server_ts": _iso_ts(server_ts),
        "stream_id": str(stream_id),
    }
    return canonicaljson.encode_canonical_json(payload)


def canonical_seal_bytes(
    *,
    stream_id: uuid.UUID,
    seq: int,
    entry_hash: bytes,
    signed_at: datetime,
    key_id: str,
) -> bytes:
    payload = {
        "entry_hash": entry_hash.hex(),
        "key_id": key_id,
        "seq": seq,
        "signed_at": _iso_ts(signed_at),
        "stream_id": str(stream_id),
    }
    return canonicaljson.encode_canonical_json(payload)
