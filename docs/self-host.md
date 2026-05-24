# Self-Hosting

## Postgres mode (default)

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec engine python scripts/bootstrap.py
```

Save the printed API keys and public verification key.

## SQLite mode (single container)

```bash
docker compose -f docker-compose.sqlite.yml --profile sqlite up -d --build
docker compose -f docker-compose.sqlite.yml exec engine python scripts/bootstrap.py
```

SQLite uses triggers instead of Postgres roles for append-only enforcement. Suitable for hobby deployments; Postgres is recommended for production.

## Verify logs offline

Export events and seals, then:

```bash
pip install -e verifier/
auditlog-verify export.json --pubkey data/signing_key.pub.pem
```
