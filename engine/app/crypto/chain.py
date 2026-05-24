"""Hash chain computation."""

import hashlib
import uuid


GENESIS_PREFIX = "AUDITLOG-GENESIS-v1:"


def genesis_hash(stream_id: uuid.UUID) -> bytes:
    return hashlib.sha256(f"{GENESIS_PREFIX}{stream_id}".encode()).digest()


def compute_entry_hash(canonical_bytes: bytes, prev_hash: bytes) -> bytes:
    return hashlib.sha256(canonical_bytes + prev_hash).digest()
