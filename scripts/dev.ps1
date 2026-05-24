# Dev helper for Windows PowerShell (when `make` is not installed).
param(
    [Parameter(Position = 0)]
    [string]$Command = "help"
)

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

function Ensure-SqliteEnv {
    if (-not (Test-Path "engine\.env")) {
        Copy-Item "engine\.env.sqlite.example" "engine\.env"
        Write-Host "Created engine\.env from .env.sqlite.example"
    }
    New-Item -ItemType Directory -Force -Path "engine\data" | Out-Null
}

switch ($Command) {
    "install" {
        Set-Location engine; pip install -e ".[dev]"
        Set-Location "$Root\verifier"; pip install -e .
        Set-Location "$Root\sdk-python"; pip install -e .
        Write-Host "Done. Run: .\scripts\dev.ps1 dev-sqlite"
    }
    "dev-sqlite" {
        Ensure-SqliteEnv
        Set-Location engine
        python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8080
    }
    "dev-postgres" {
        if (-not (Test-Path "engine\.env")) {
            Copy-Item "engine\.env.postgres.example" "engine\.env"
            Write-Host "Created engine\.env from .env.postgres.example"
        }
        New-Item -ItemType Directory -Force -Path "engine\data" | Out-Null
        docker compose up -d postgres
        Start-Sleep -Seconds 3
        Set-Location engine
        $env:DATABASE_URL = "postgresql://auditlog_admin:auditlog_admin@localhost:5432/auditlog"
        alembic upgrade head
        python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8080
    }
    "bootstrap" {
        Set-Location engine
        python scripts/bootstrap.py
    }
    "smoke" {
        Set-Location engine
        python scripts/smoke_test.py @args
    }
    "migrate" {
        Set-Location engine
        $env:DATABASE_URL = "postgresql://auditlog_admin:auditlog_admin@localhost:5432/auditlog"
        alembic upgrade head
    }
    "test" {
        Set-Location engine
        pytest -v
    }
    default {
        Write-Host @"
Usage: .\scripts\dev.ps1 <command>

Commands:
  install       Install engine, verifier, sdk-python
  dev-sqlite    Start engine with SQLite (recommended on Windows)
  dev-postgres  Start Postgres in Docker + engine on host
  bootstrap     Create tenant and API keys
  smoke         Run end-to-end smoke test
  migrate       Run Alembic migrations (Postgres)
  test          Run pytest

Quick start:
  .\scripts\dev.ps1 install
  .\scripts\dev.ps1 dev-sqlite          # terminal 1
  .\scripts\dev.ps1 bootstrap           # terminal 2
"@
    }
}
