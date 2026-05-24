# Local Development and Manual Testing

This guide covers running the engine **without full Docker** and manually verifying the tamper-evident pipeline.

For Docker-based deployment, see [self-host.md](self-host.md).

---

## Prerequisites

**Windows (Git Bash / PowerShell):** `make` is often not installed. Use the dev scripts instead:

```bash
# Git Bash
bash scripts/dev.sh install
bash scripts/dev.sh dev-sqlite
```

```powershell
# PowerShell
.\scripts\dev.ps1 install
.\scripts\dev.ps1 dev-sqlite
```

**Linux / macOS (or if you have make):**

```bash
make install
```

Installs the engine (with dev deps), verifier, and Python SDK.

---

## Starting the engine

### Option A — SQLite (fastest, zero extra services)

```bash
make dev-sqlite
# Windows without make:
bash scripts/dev.sh dev-sqlite
# or: .\scripts\dev.ps1 dev-sqlite
```

This will:
1. Copy `engine/.env.sqlite.example` → `engine/.env` (if missing)
2. Create `engine/data/`
3. Start `uvicorn` on **http://localhost:8080** with hot reload

SQLite schema is auto-created on startup. No Postgres required.

### Option B — Postgres (engine on host, DB in Docker)

```bash
make dev-postgres
```

This will:
1. Copy `engine/.env.postgres.example` → `engine/.env` (if missing)
2. Start only the `postgres` container
3. Run Alembic migrations
4. Start `uvicorn` on **http://localhost:8080**

### Option C — Full Docker stack

```bash
make up
docker compose exec engine python scripts/bootstrap.py
```

---

## Bootstrap (first time only)

In a **second terminal**, from the repo root (engine must already be running):

```bash
make bootstrap
# Windows without make:
bash scripts/dev.sh bootstrap
# or: .\scripts\dev.ps1 bootstrap
```

Save the output:
- **Write Key** — for ingesting events
- **Read Key** — for querying and export
- **Admin Key** — for key management in the console

Signing keys are written to `engine/data/signing_key.pem` and `engine/data/signing_key.pub.pem`.

---

## Manual test checklist

### 1. Health check

```bash
curl http://localhost:8080/healthz
```

Expected: `{"status":"ok","storage":true}`

### 2. Ingest an event

Replace `YOUR_WRITE_KEY`:

```bash
curl -X POST http://localhost:8080/v1/events:batch \
  -H "Authorization: Bearer YOUR_WRITE_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "stream": "default",
    "ingest_id": "550e8400-e29b-41d4-a716-446655440001",
    "events": [{
      "client_event_id": "550e8400-e29b-41d4-a716-446655440002",
      "client_ts": "2026-05-24T10:00:00Z",
      "actor": {"type": "user", "id": "u_123"},
      "action": "invoice.delete",
      "resource": {"type": "invoice", "id": "inv_88"},
      "data": {"reason": "duplicate"}
    }]
  }'
```

Expected: response includes `"seq": 1` and an `entry_hash`.

### 3. Idempotency (replay same batch)

Run the **exact same curl** again. You should get the same `seq` and `entry_hash` — no duplicate row.

### 4. Read events

```bash
curl "http://localhost:8080/v1/events?stream=default&limit=10" \
  -H "Authorization: Bearer YOUR_READ_KEY"
```

### 5. Scope check (write key must fail)

```bash
curl "http://localhost:8080/v1/events?stream=default" \
  -H "Authorization: Bearer YOUR_WRITE_KEY"
```

Expected: `403 Forbidden`

### 6. Export for offline verification

```bash
curl "http://localhost:8080/v1/export?stream=default" \
  -H "Authorization: Bearer YOUR_READ_KEY" \
  -o export.json
```

### 7. Offline verify

```bash
auditlog-verify export.json --pubkey engine/data/signing_key.pub.pem
```

Expected: `OK: N events, M seals verified`

### 8. Python SDK

```python
from auditlog import AuditLogClient

client = AuditLogClient(
    endpoint="http://localhost:8080",
    api_key="YOUR_WRITE_KEY",
)
client.log(
    actor={"type": "user", "id": "u_456"},
    action="user.login",
    resource={"type": "session", "id": "sess_1"},
    data={"ip": "127.0.0.1"},
)
client.close()
```

### 9. Console UI

```bash
cd console && npm install && npm run dev
```

Open http://localhost:5173, enter API URL `http://localhost:8080` and your **Read Key**. Use **Verify Chain** to check integrity.

For key management, use the **Admin Key**.

---

## Automated smoke test

With the engine running and keys from bootstrap:

```bash
export AUDITLOG_WRITE_KEY="alk_live_..."
export AUDITLOG_READ_KEY="alk_read_..."
make smoke
```

Or pass flags directly:

```bash
cd engine && python scripts/smoke_test.py \
  --write-key "YOUR_WRITE_KEY" \
  --read-key "YOUR_READ_KEY" \
  --pubkey ./data/signing_key.pub.pem
```

Runs: health → ingest → idempotency → read → scope check → export → offline verify.

---

## Interactive API docs

Open http://localhost:8080/docs (Swagger UI) to explore all endpoints interactively.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `Connection refused` on 8080 | Engine not running — start with `make dev-sqlite` |
| `Invalid API key` | Re-run bootstrap (`bash scripts/dev.sh bootstrap`) or check key copy/paste |
| Postgres migration fails | Ensure `docker compose up -d postgres` is healthy |
| Verifier finds no pubkey | Bootstrap first; key lives at `engine/data/signing_key.pub.pem` |
| Console can't reach API | Set API URL to `http://localhost:8080` on login screen |

---

## Live demo presentation (Console)

1. Start engine with demo mode: add `DEMO_MODE=true` to `engine/.env` (included in `.env.sqlite.example`)
2. Restart engine: `bash scripts/dev.sh dev-sqlite`
3. Bootstrap keys: `bash scripts/dev.sh bootstrap`
4. Start console: `cd console && npm run dev`
5. Open http://localhost:5173 — enter **Read**, **Write**, and **Admin** keys from bootstrap
6. Go to **Demo** tab:
   - Click event buttons (User Login, Delete Invoice, …)
   - Click **Verify Chain** — should show OK
   - **Mode A:** Load export JSON, edit a `data` field, verify tampered copy — should FAIL
   - **Mode B:** Simulate DB tamper → Verify after DB tamper — should FAIL

This replaces terminal commands for live presentations.
