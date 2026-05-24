import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.auth.deps import generate_api_key
from app.config import Settings
from app.crypto.signing import SigningKey
from app.crypto.verify import verify_chain
from app.main import create_app
from app.seal.scheduler import SealScheduler
from app.storage.sqlite import SQLiteStorage


@pytest.fixture
def demo_settings(tmp_path):
    return Settings(
        storage_backend="sqlite",
        sqlite_path=str(tmp_path / "demo.db"),
        signing_key_path=str(tmp_path / "signing.pem"),
        seal_export_path=str(tmp_path / "seals.jsonl"),
        demo_mode=True,
    )


@pytest_asyncio.fixture
async def demo_client(demo_settings):
    storage = SQLiteStorage(demo_settings.sqlite_path)
    await storage.init_schema()
    signing_key = SigningKey.load_or_generate(demo_settings.signing_key_path)
    sealer = SealScheduler(storage, signing_key, demo_settings)

    app = create_app()
    app.state.storage = storage
    app.state.signing_key = signing_key
    app.state.sealer = sealer
    app.state.settings = demo_settings

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, storage, signing_key


@pytest.mark.asyncio
async def test_demo_tamper_disabled(tmp_path):
    settings = Settings(
        storage_backend="sqlite",
        sqlite_path=str(tmp_path / "demo2.db"),
        signing_key_path=str(tmp_path / "signing2.pem"),
        demo_mode=False,
    )
    storage = SQLiteStorage(settings.sqlite_path)
    await storage.init_schema()
    tenant = await storage.create_tenant("t")
    admin_secret, prefix, admin_hash = generate_api_key("alk_admin")
    await storage.create_api_key(tenant.id, prefix, admin_hash, ["admin"])

    app = create_app()
    app.state.storage = storage
    app.state.signing_key = SigningKey.load_or_generate(settings.signing_key_path)
    app.state.sealer = SealScheduler(storage, app.state.signing_key, settings)
    app.state.settings = settings

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/v1/demo/tamper?stream=default&seq=1",
            headers={"Authorization": f"Bearer {admin_secret}"},
        )
        assert resp.status_code == 404


@pytest.mark.asyncio
async def test_demo_tamper_breaks_chain(demo_client):
    client, storage, signing_key = demo_client
    tenant = await storage.create_tenant("demo")
    write_secret, write_prefix, write_hash = generate_api_key()
    admin_secret, admin_prefix, admin_hash = generate_api_key("alk_admin")
    read_secret, read_prefix, read_hash = generate_api_key("alk_read")
    await storage.create_api_key(tenant.id, write_prefix, write_hash, ["write"])
    await storage.create_api_key(tenant.id, admin_prefix, admin_hash, ["admin", "read"])
    await storage.create_api_key(tenant.id, read_prefix, read_hash, ["read"])

    await client.post(
        "/v1/events:batch",
        json={
            "stream": "default",
            "ingest_id": str(uuid.uuid4()),
            "events": [
                {
                    "client_event_id": str(uuid.uuid4()),
                    "actor": {"type": "user", "id": "1"},
                    "action": "test",
                    "resource": {"type": "r", "id": "1"},
                    "data": {"original": True},
                }
            ],
        },
        headers={"Authorization": f"Bearer {write_secret}"},
    )

    export_before = await client.get(
        "/v1/export?stream=default",
        headers={"Authorization": f"Bearer {read_secret}"},
    )
    assert export_before.status_code == 200
    result = verify_chain(export_before.json()["events"], [], signing_key.public_key_pem())
    assert result.ok

    tamper = await client.post(
        "/v1/demo/tamper?stream=default&seq=1",
        headers={"Authorization": f"Bearer {admin_secret}"},
    )
    assert tamper.status_code == 200

    export_after = await client.get(
        "/v1/export?stream=default",
        headers={"Authorization": f"Bearer {read_secret}"},
    )
    result2 = verify_chain(export_after.json()["events"], [], signing_key.public_key_pem())
    assert not result2.ok
    assert "Hash mismatch" in result2.errors[0]
