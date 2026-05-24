import asyncio
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.auth.deps import generate_api_key
from app.config import Settings
from app.main import create_app
from app.models import EventInput
from app.storage.sqlite import SQLiteStorage


@pytest.fixture
def settings(tmp_path):
    db_path = tmp_path / "test.db"
    return Settings(
        storage_backend="sqlite",
        sqlite_path=str(db_path),
        signing_key_path=str(tmp_path / "signing.pem"),
        seal_export_path=str(tmp_path / "seals.jsonl"),
    )


@pytest_asyncio.fixture
async def storage(settings):
    s = SQLiteStorage(settings.sqlite_path)
    await s.init_schema()
    yield s
    await s.close()


@pytest_asyncio.fixture
async def tenant_with_keys(storage, settings):
    tenant = await storage.create_tenant("test")
    write_secret, write_prefix, write_hash = generate_api_key()
    read_secret, read_prefix, read_hash = generate_api_key("alk_read")
    admin_secret, admin_prefix, admin_hash = generate_api_key("alk_admin")
    await storage.create_api_key(tenant.id, write_prefix, write_hash, ["write"])
    await storage.create_api_key(tenant.id, read_prefix, read_hash, ["read"])
    await storage.create_api_key(tenant.id, admin_prefix, admin_hash, ["admin", "read", "write"])
    return {
        "tenant": tenant,
        "write_key": write_secret,
        "read_key": read_secret,
        "admin_key": admin_secret,
    }


@pytest_asyncio.fixture
async def client(settings, storage):
    app = create_app()
    app.state.storage = storage
    from app.crypto.signing import SigningKey
    from app.seal.scheduler import SealScheduler

    signing_key = SigningKey.load_or_generate(settings.signing_key_path)
    app.state.signing_key = signing_key
    app.state.sealer = SealScheduler(storage, signing_key, settings)
    app.state.settings = settings

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_healthz(client):
    resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_write_and_read(client, tenant_with_keys):
    write_key = tenant_with_keys["write_key"]
    read_key = tenant_with_keys["read_key"]
    event_id = str(uuid.uuid4())
    ingest_id = str(uuid.uuid4())

    resp = await client.post(
        "/v1/events:batch",
        json={
            "stream": "default",
            "ingest_id": ingest_id,
            "events": [
                {
                    "client_event_id": event_id,
                    "client_ts": datetime.now(timezone.utc).isoformat(),
                    "actor": {"type": "user", "id": "u1"},
                    "action": "test.action",
                    "resource": {"type": "test", "id": "1"},
                    "data": {"foo": "bar"},
                }
            ],
        },
        headers={"Authorization": f"Bearer {write_key}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["events"][0]["seq"] == 1
    assert data["events"][0]["entry_hash"] is not None

    resp = await client.get(
        "/v1/events?stream=default",
        headers={"Authorization": f"Bearer {read_key}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()["items"]) == 1

    resp = await client.get(
        "/v1/events?stream=default",
        headers={"Authorization": f"Bearer {write_key}"},
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_idempotency(client, tenant_with_keys):
    write_key = tenant_with_keys["write_key"]
    event_id = str(uuid.uuid4())
    ingest_id = str(uuid.uuid4())
    body = {
        "stream": "default",
        "ingest_id": ingest_id,
        "events": [
            {
                "client_event_id": event_id,
                "actor": {"type": "user", "id": "u1"},
                "action": "test.action",
                "resource": {"type": "test", "id": "1"},
                "data": {},
            }
        ],
    }
    r1 = await client.post(
        "/v1/events:batch", json=body, headers={"Authorization": f"Bearer {write_key}"}
    )
    r2 = await client.post(
        "/v1/events:batch", json=body, headers={"Authorization": f"Bearer {write_key}"}
    )
    assert r1.json()["events"][0]["seq"] == r2.json()["events"][0]["seq"]


@pytest.mark.asyncio
async def test_chain_verification(storage, tenant_with_keys, tmp_path):
    from auditlog_verify.verify import verify_chain
    from app.crypto.signing import SigningKey

    tenant = tenant_with_keys["tenant"]
    events_input = [
        EventInput(
            client_event_id=uuid.uuid4(),
            actor={"type": "user", "id": f"u{i}"},
            action=f"action.{i}",
            resource={"type": "r", "id": str(i)},
            data={"i": i},
        )
        for i in range(5)
    ]
    committed = await storage.append_events(
        tenant.id, "default", events_input, uuid.uuid4(), with_chaining=True
    )

    export_events = [
        {
            "id": str(c.id),
            "stream_id": str(c.stream_id),
            "seq": c.seq,
            "server_ts": c.server_ts.isoformat(),
            "client_ts": None,
            "actor": c.actor,
            "action": c.action,
            "resource": c.resource,
            "data": c.data,
            "entry_hash": c.entry_hash.hex(),
        }
        for c in committed
    ]

    key_path = str(tmp_path / "signing.pem")
    key = SigningKey.load_or_generate(key_path)
    result = verify_chain(export_events, [], key.public_key_pem())
    assert result.ok
    assert result.events_checked == 5


@pytest.mark.asyncio
async def test_tamper_detection(storage, tenant_with_keys, tmp_path):
    from auditlog_verify.verify import verify_chain
    from app.crypto.signing import SigningKey

    tenant = tenant_with_keys["tenant"]
    committed = await storage.append_events(
        tenant.id,
        "default",
        [
            EventInput(
                client_event_id=uuid.uuid4(),
                actor={"type": "user", "id": "u1"},
                action="test",
                resource={"type": "r", "id": "1"},
                data={"original": True},
            )
        ],
        uuid.uuid4(),
        with_chaining=True,
    )

    export_events = [
        {
            "id": str(c.id),
            "stream_id": str(c.stream_id),
            "seq": c.seq,
            "server_ts": c.server_ts.isoformat(),
            "client_ts": None,
            "actor": c.actor,
            "action": c.action,
            "resource": c.resource,
            "data": {"tampered": True},
            "entry_hash": c.entry_hash.hex(),
        }
        for c in committed
    ]

    key = SigningKey.load_or_generate(str(tmp_path / "signing.pem"))
    result = verify_chain(export_events, [], key.public_key_pem())
    assert not result.ok
    assert "Hash mismatch" in result.errors[0]


@pytest.mark.asyncio
async def test_concurrent_appends(storage, tenant_with_keys):
    tenant = tenant_with_keys["tenant"]

    async def append_batch(i: int):
        return await storage.append_events(
            tenant.id,
            "concurrent",
            [
                EventInput(
                    client_event_id=uuid.uuid4(),
                    actor={"type": "user", "id": f"u{i}"},
                    action="concurrent.test",
                    resource={"type": "r", "id": str(i)},
                    data={"batch": i},
                )
            ],
            uuid.uuid4(),
            with_chaining=True,
        )

    results = await asyncio.gather(*[append_batch(i) for i in range(20)])
    all_seqs = sorted(c.seq for batch in results for c in batch)
    assert all_seqs == list(range(1, 21))


@pytest.mark.asyncio
async def test_tenant_isolation(client, storage):
    t1 = await storage.create_tenant("tenant1")
    t2 = await storage.create_tenant("tenant2")
    w1, p1, h1 = generate_api_key()
    w2, p2, h2 = generate_api_key()
    r1, rp1, rh1 = generate_api_key("alk_read")
    await storage.create_api_key(t1.id, p1, h1, ["write"])
    await storage.create_api_key(t2.id, p2, h2, ["write"])
    await storage.create_api_key(t1.id, rp1, rh1, ["read"])

    await client.post(
        "/v1/events:batch",
        json={
            "stream": "secret",
            "ingest_id": str(uuid.uuid4()),
            "events": [
                {
                    "client_event_id": str(uuid.uuid4()),
                    "actor": {"type": "user", "id": "1"},
                    "action": "secret.action",
                    "resource": {"type": "x", "id": "1"},
                    "data": {},
                }
            ],
        },
        headers={"Authorization": f"Bearer {w2}"},
    )

    resp = await client.get(
        "/v1/events?stream=secret",
        headers={"Authorization": f"Bearer {r1}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()["items"]) == 0


@pytest.mark.asyncio
async def test_quota_enforcement(client, storage):
    tenant = await storage.create_tenant("quota", max_events_per_day=2, max_streams=10, max_batch_size=10)
    w, p, h = generate_api_key()
    await storage.create_api_key(tenant.id, p, h, ["write"])

    body = {
        "stream": "default",
        "ingest_id": str(uuid.uuid4()),
        "events": [
            {
                "client_event_id": str(uuid.uuid4()),
                "actor": {"type": "user", "id": "1"},
                "action": "test",
                "resource": {"type": "r", "id": "1"},
                "data": {},
            }
        ],
    }
    assert (await client.post("/v1/events:batch", json=body, headers={"Authorization": f"Bearer {w}"})).status_code == 200
    body["ingest_id"] = str(uuid.uuid4())
    body["events"][0]["client_event_id"] = str(uuid.uuid4())
    assert (await client.post("/v1/events:batch", json=body, headers={"Authorization": f"Bearer {w}"})).status_code == 200
    body["ingest_id"] = str(uuid.uuid4())
    body["events"][0]["client_event_id"] = str(uuid.uuid4())
    resp = await client.post("/v1/events:batch", json=body, headers={"Authorization": f"Bearer {w}"})
    assert resp.status_code == 429


@pytest.mark.asyncio
async def test_usage_endpoint(client, tenant_with_keys):
    read_key = tenant_with_keys["read_key"]
    resp = await client.get("/v1/usage", headers={"Authorization": f"Bearer {read_key}"})
    assert resp.status_code == 200
    data = resp.json()
    assert "events_today" in data
    assert "max_events_per_day" in data


@pytest.mark.asyncio
async def test_export_and_verify(client, tenant_with_keys, tmp_path):
    from auditlog_verify.verify import verify_chain
    from app.crypto.signing import SigningKey

    write_key = tenant_with_keys["write_key"]
    read_key = tenant_with_keys["read_key"]

    await client.post(
        "/v1/events:batch",
        json={
            "stream": "default",
            "ingest_id": str(uuid.uuid4()),
            "events": [
                {
                    "client_event_id": str(uuid.uuid4()),
                    "actor": {"type": "user", "id": "export_test"},
                    "action": "export.test",
                    "resource": {"type": "test", "id": "1"},
                    "data": {},
                }
            ],
        },
        headers={"Authorization": f"Bearer {write_key}"},
    )

    resp = await client.get(
        "/v1/export?stream=default",
        headers={"Authorization": f"Bearer {read_key}"},
    )
    assert resp.status_code == 200
    export = resp.json()
    assert export["metadata"]["event_count"] >= 1
    assert "events" in export
    assert "seals" in export

    key = SigningKey.load_or_generate(str(tmp_path / "signing.pem"))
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
    result = verify_chain(events, export["seals"], key.public_key_pem())
    assert result.ok


@pytest.mark.asyncio
async def test_sqlite_append_only(storage, tenant_with_keys):
    from sqlalchemy import text

    tenant = tenant_with_keys["tenant"]
    await storage.append_events(
        tenant.id,
        "default",
        [
            EventInput(
                client_event_id=uuid.uuid4(),
                actor={"type": "user", "id": "1"},
                action="test",
                resource={"type": "r", "id": "1"},
                data={},
            )
        ],
        uuid.uuid4(),
    )

    async with storage._session_factory() as session:
        with pytest.raises(Exception):
            await session.execute(text("UPDATE events SET action = 'hacked'"))
            await session.commit()
