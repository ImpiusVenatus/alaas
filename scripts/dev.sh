#!/usr/bin/env bash
# Cross-platform dev helper (use when `make` is not installed — common on Windows Git Bash).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

cmd="${1:-help}"

case "$cmd" in
  install)
    cd engine && pip install -e ".[dev]"
    cd "$ROOT/verifier" && pip install -e .
    cd "$ROOT/sdk-python" && pip install -e .
    echo "Done. Run: scripts/dev.sh dev-sqlite"
    ;;
  dev-sqlite)
    if [ ! -f engine/.env ]; then
      cp engine/.env.sqlite.example engine/.env
      echo "Created engine/.env from .env.sqlite.example"
    fi
    mkdir -p engine/data
    cd engine && python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8080
    ;;
  dev-postgres)
    if [ ! -f engine/.env ]; then
      cp engine/.env.postgres.example engine/.env
      echo "Created engine/.env from .env.postgres.example"
    fi
    mkdir -p engine/data
    docker compose up -d postgres
    echo "Waiting for Postgres..."
    sleep 3
    bash "$ROOT/scripts/dev.sh" migrate
    cd engine && python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8080
    ;;
  migrate)
    cd engine && DATABASE_URL=postgresql://auditlog_admin:auditlog_admin@localhost:5432/auditlog alembic upgrade head
    ;;
  bootstrap)
    cd engine && python scripts/bootstrap.py
    ;;
  smoke)
    cd engine && python scripts/smoke_test.py "${@:2}"
    ;;
  test)
    cd engine && pytest -v
    ;;
  help|*)
    echo "Usage: scripts/dev.sh <command>"
    echo ""
    echo "Commands:"
    echo "  install       Install engine, verifier, sdk-python"
    echo "  dev-sqlite    Start engine with SQLite (recommended on Windows)"
    echo "  dev-postgres  Start Postgres in Docker + engine on host"
    echo "  bootstrap     Create tenant and API keys"
    echo "  smoke         Run end-to-end smoke test"
    echo "  migrate       Run Alembic migrations (Postgres)"
    echo "  test          Run pytest"
    echo ""
    echo "Quick start:"
    echo "  scripts/dev.sh install"
    echo "  scripts/dev.sh dev-sqlite          # terminal 1"
    echo "  scripts/dev.sh bootstrap           # terminal 2"
    ;;
esac
