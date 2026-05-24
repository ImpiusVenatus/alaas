# Tamper-Evident Audit Log Service

Record tamper-evident audit events from your application. Events are hash-chained and periodically sealed with Ed25519 signatures so any alteration is cryptographically detectable.

## Local development

Run the engine directly with Python (no Docker engine container):

```bash
make install && make dev-sqlite      # Linux/macOS
# Windows (no make):
bash scripts/dev.sh install && bash scripts/dev.sh dev-sqlite
```

Bootstrap keys (second terminal):

```bash
make bootstrap
# or: bash scripts/dev.sh bootstrap
```

Smoke test (engine must be running):

```bash
export AUDITLOG_WRITE_KEY="..."
export AUDITLOG_READ_KEY="..."
make smoke
```

Full manual testing guide: [docs/local-dev.md](docs/local-dev.md)

## Quickstart (< 15 minutes)

### 1. Start the stack

```bash
cp .env.example .env
docker compose up -d --build
```

### 2. Bootstrap tenant and keys

```bash
docker compose exec engine python scripts/bootstrap.py
```

Save the **Write Key**, **Read Key**, and **Public Key** path shown in output.

### 3. Emit an event (Python SDK)

```bash
pip install -e sdk-python/
```

```python
from auditlog import AuditLogClient

client = AuditLogClient(
    endpoint="http://localhost:8080",
    api_key="YOUR_WRITE_KEY",
    stream="default",
)
client.log(
    actor={"type": "user", "id": "u_123"},
    action="invoice.delete",
    resource={"type": "invoice", "id": "inv_88"},
    data={"reason": "duplicate"},
)
client.close()
```

### 4. Browse and verify (Console)

```bash
docker compose --profile console up -d console
```

Open http://localhost:5173, enter your **Read Key**, and click **Verify Chain**.

### 5. Offline verification

```bash
pip install -e verifier/
auditlog-verify export.json --pubkey engine/data/signing_key.pub.pem
```

## Architecture

- **engine/** — FastAPI server (ingest, chain, seal, read API)
- **verifier/** — Standalone offline verifier CLI
- **sdk-python/**, **sdk-ts/** — Client SDKs (fire-and-forget async batching)
- **console/** — React dashboard

## API

OpenAPI docs: http://localhost:8080/docs

Key endpoints:

| Method | Path | Scope | Description |
|---|---|---|---|
| POST | `/v1/events:batch` | write | Ingest event batch |
| GET | `/v1/events` | read | Query events |
| GET | `/v1/seals` | read | List seals for stream |
| GET | `/v1/keys/verify` | public | Get verification public key |
| GET | `/v1/export` | read | Export events + seals for offline verify |
| GET | `/v1/usage` | read | Usage and quotas |

## Security layers

1. TLS + bearer API keys (write/read/admin separation)
2. Append-only DB privileges + triggers
3. Per-stream hash chaining (SHA-256)
4. External Ed25519 seal export
5. Independent offline verification

## Development

```bash
make install
cd engine && pytest -v
```

## License

MIT
