#!/usr/bin/env python3
"""End-to-end smoke test against a running engine."""

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> None:
    parser = argparse.ArgumentParser(description="Smoke test the audit log engine")
    parser.add_argument("--endpoint", default=os.getenv("AUDITLOG_ENDPOINT", "http://localhost:8080"))
    parser.add_argument("--write-key", default=os.getenv("AUDITLOG_WRITE_KEY"))
    parser.add_argument("--read-key", default=os.getenv("AUDITLOG_READ_KEY"))
    parser.add_argument(
        "--pubkey",
        default=os.getenv("AUDITLOG_PUBKEY", "./data/signing_key.pub.pem"),
        help="Path to Ed25519 public key PEM",
    )
    parser.add_argument("--stream", default="default")
    args = parser.parse_args()

    if not args.write_key or not args.read_key:
        print("Error: provide --write-key and --read-key (or AUDITLOG_WRITE_KEY / AUDITLOG_READ_KEY)")
        print("Run: make bootstrap   (or: cd engine && python scripts/bootstrap.py)")
        sys.exit(1)

    base = args.endpoint.rstrip("/")
    ingest_id = str(uuid.uuid4())
    event_id = str(uuid.uuid4())

    print(f"1. Health check ({base}/healthz)...")
    r = httpx.get(f"{base}/healthz", timeout=10)
    r.raise_for_status()
    assert r.json().get("status") == "ok", r.text
    print("   OK")

    print("2. Ingest event...")
    r = httpx.post(
        f"{base}/v1/events:batch",
        json={
            "stream": args.stream,
            "ingest_id": ingest_id,
            "events": [
                {
                    "client_event_id": event_id,
                    "client_ts": datetime.now(timezone.utc).isoformat(),
                    "actor": {"type": "user", "id": "smoke_test"},
                    "action": "smoke.test",
                    "resource": {"type": "test", "id": "1"},
                    "data": {"source": "smoke_test.py"},
                }
            ],
        },
        headers={"Authorization": f"Bearer {args.write_key}"},
        timeout=10,
    )
    r.raise_for_status()
    batch = r.json()
    assert batch["events"][0]["seq"] >= 1
    print(f"   OK seq={batch['events'][0]['seq']}")

    print("3. Idempotency replay...")
    r = httpx.post(
        f"{base}/v1/events:batch",
        json={
            "stream": args.stream,
            "ingest_id": ingest_id,
            "events": [
                {
                    "client_event_id": event_id,
                    "actor": {"type": "user", "id": "smoke_test"},
                    "action": "smoke.test",
                    "resource": {"type": "test", "id": "1"},
                    "data": {"source": "smoke_test.py"},
                }
            ],
        },
        headers={"Authorization": f"Bearer {args.write_key}"},
        timeout=10,
    )
    r.raise_for_status()
    assert r.json()["events"][0]["seq"] == batch["events"][0]["seq"]
    print("   OK")

    print("4. Read events (read key)...")
    r = httpx.get(
        f"{base}/v1/events",
        params={"stream": args.stream, "limit": 10},
        headers={"Authorization": f"Bearer {args.read_key}"},
        timeout=10,
    )
    r.raise_for_status()
    assert len(r.json()["items"]) >= 1
    print("   OK")

    print("5. Write key cannot read (expect 403)...")
    r = httpx.get(
        f"{base}/v1/events",
        params={"stream": args.stream},
        headers={"Authorization": f"Bearer {args.write_key}"},
        timeout=10,
    )
    assert r.status_code == 403
    print("   OK")

    print("6. Export stream...")
    r = httpx.get(
        f"{base}/v1/export",
        params={"stream": args.stream},
        headers={"Authorization": f"Bearer {args.read_key}"},
        timeout=30,
    )
    r.raise_for_status()
    export = r.json()
    assert export["metadata"]["event_count"] >= 1
    print(f"   OK {export['metadata']['event_count']} events, {export['metadata']['seal_count']} seals")

    pubkey_path = Path(args.pubkey)
    if pubkey_path.exists():
        print("7. Verify chain offline...")
        from auditlog_verify.verify import verify_chain

        events = [
            {
                "id": str(e["id"]),
                "stream_id": str(e["stream_id"]),
                "seq": e["seq"],
                "server_ts": e["server_ts"],
                "client_ts": e.get("client_ts"),
                "actor": e["actor"],
                "action": e["action"],
                "resource": e["resource"],
                "data": e.get("data", {}),
                "entry_hash": e["entry_hash"],
            }
            for e in export["events"]
        ]
        seals = [
            {
                "stream_id": str(s["stream_id"]),
                "seq": s["seq"],
                "entry_hash": s["entry_hash"],
                "signed_at": s["signed_at"],
                "signature": s["signature"],
                "key_id": s["key_id"],
            }
            for s in export["seals"]
        ]
        result = verify_chain(events, seals, pubkey_path.read_bytes())
        if not result.ok:
            print("   FAILED:", result.errors)
            sys.exit(1)
        print(f"   OK {result.events_checked} events verified")
    else:
        print(f"7. Skip offline verify (pubkey not found: {pubkey_path})")

    out = Path("smoke_export.json")
    out.write_text(json.dumps(export, indent=2, default=str), encoding="utf-8")
    print(f"\nAll checks passed. Export saved to {out}")


if __name__ == "__main__":
    main()
