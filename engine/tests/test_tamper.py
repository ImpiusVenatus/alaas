import uuid
from datetime import datetime, timezone

import pytest

from auditlog_verify.verify import verify_chain


def _make_event(seq: int, stream_id: str, entry_hash: str, data: dict | None = None):
    return {
        "id": str(uuid.uuid4()),
        "stream_id": stream_id,
        "seq": seq,
        "server_ts": datetime.now(timezone.utc).isoformat(),
        "client_ts": None,
        "actor": {"type": "user", "id": "u1"},
        "action": "test",
        "resource": {"type": "r", "id": "1"},
        "data": data or {},
        "entry_hash": entry_hash,
    }


@pytest.fixture
def pubkey_pem(tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization

    key = Ed25519PrivateKey.generate()
    path = tmp_path / "pub.pem"
    path.write_bytes(
        key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return path.read_bytes(), key


def test_detects_gap(pubkey_pem):
    pub_bytes, _ = pubkey_pem
    sid = str(uuid.uuid4())
    from app.crypto.chain import genesis_hash, compute_entry_hash
    from app.crypto.canonical import canonical_event_bytes

    stream_uuid = uuid.UUID(sid)
    eid = uuid.uuid4()
    ts = datetime.now(timezone.utc)
    canonical = canonical_event_bytes(
        event_id=eid,
        stream_id=stream_uuid,
        seq=1,
        server_ts=ts,
        client_ts=None,
        actor={"type": "user", "id": "u1"},
        action="test",
        resource={"type": "r", "id": "1"},
        data={},
    )
    entry_hash = compute_entry_hash(canonical, genesis_hash(stream_uuid))
    events = [
        {
            "id": str(eid),
            "stream_id": sid,
            "seq": 1,
            "server_ts": ts.isoformat(),
            "client_ts": None,
            "actor": {"type": "user", "id": "u1"},
            "action": "test",
            "resource": {"type": "r", "id": "1"},
            "data": {},
            "entry_hash": entry_hash.hex(),
        },
        {
            "id": str(uuid.uuid4()),
            "stream_id": sid,
            "seq": 3,
            "server_ts": ts.isoformat(),
            "client_ts": None,
            "actor": {"type": "user", "id": "u1"},
            "action": "test",
            "resource": {"type": "r", "id": "1"},
            "data": {},
            "entry_hash": "00" * 32,
        },
    ]

    result = verify_chain(events, [], pub_bytes)
    assert not result.ok
    assert "Gap" in result.errors[0]


def test_detects_seal_rewrite(pubkey_pem):
    from auditlog_verify.verify import canonical_seal_bytes

    pub_bytes, private_key = pubkey_pem
    sid = str(uuid.uuid4())

    # Build a minimal valid chain manually using engine crypto
    from app.crypto.chain import genesis_hash, compute_entry_hash
    from app.crypto.canonical import canonical_event_bytes

    stream_uuid = uuid.UUID(sid)
    prev = genesis_hash(stream_uuid)
    events = []
    for seq in range(1, 4):
        eid = uuid.uuid4()
        ts = datetime.now(timezone.utc)
        canonical = canonical_event_bytes(
            event_id=eid,
            stream_id=stream_uuid,
            seq=seq,
            server_ts=ts,
            client_ts=None,
            actor={"type": "user", "id": "u1"},
            action="test",
            resource={"type": "r", "id": "1"},
            data={},
        )
        entry_hash = compute_entry_hash(canonical, prev)
        events.append(
            {
                "id": str(eid),
                "stream_id": sid,
                "seq": seq,
                "server_ts": ts.isoformat(),
                "client_ts": None,
                "actor": {"type": "user", "id": "u1"},
                "action": "test",
                "resource": {"type": "r", "id": "1"},
                "data": {},
                "entry_hash": entry_hash.hex(),
            }
        )
        prev = entry_hash

    signed_at = datetime.now(timezone.utc)
    seal_body = {
        "stream_id": sid,
        "seq": 3,
        "entry_hash": events[2]["entry_hash"],
        "signed_at": signed_at.isoformat(),
        "key_id": "test",
    }
    sig = private_key.sign(canonical_seal_bytes(seal_body))
    seals = [{**seal_body, "signature": sig.hex()}]

    # Rewrite tail event data but keep old seal
    events[2]["data"] = {"hacked": True}
    # recompute would change hash - we keep stale entry_hash to simulate rewrite
    result = verify_chain(events, seals, pub_bytes)
    assert not result.ok
