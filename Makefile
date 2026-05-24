.PHONY: up down migrate bootstrap test lint install dev-sqlite dev-postgres smoke up-sqlite

up:
	docker compose up -d --build

down:
	docker compose down

migrate:
	cd engine && DATABASE_URL=postgresql://auditlog_admin:auditlog_admin@localhost:5432/auditlog alembic upgrade head

bootstrap:
	cd engine && python scripts/bootstrap.py

test:
	cd engine && pytest -v

lint:
	cd engine && ruff check .

up-sqlite:
	docker compose -f docker-compose.sqlite.yml --profile sqlite up -d --build

install:
	cd engine && pip install -e ".[dev]"
	cd verifier && pip install -e .
	cd sdk-python && pip install -e .

dev-sqlite:
	@if [ ! -f engine/.env ]; then cp engine/.env.sqlite.example engine/.env; echo "Created engine/.env from .env.sqlite.example"; fi
	@mkdir -p engine/data
	cd engine && python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8080

dev-postgres:
	@if [ ! -f engine/.env ]; then cp engine/.env.postgres.example engine/.env; echo "Created engine/.env from .env.postgres.example"; fi
	@mkdir -p engine/data
	docker compose up -d postgres
	@echo "Waiting for Postgres..."
	@sleep 3
	$(MAKE) migrate
	cd engine && python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8080

smoke:
	cd engine && python scripts/smoke_test.py
