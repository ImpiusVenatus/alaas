"""Alembic migrations."""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text

from app.storage.schema import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

db_url = os.getenv(
    "DATABASE_URL",
    "postgresql://auditlog_admin:auditlog_admin@localhost:5432/auditlog",
).replace("+asyncpg", "")
config.set_main_option("sqlalchemy.url", db_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        _apply_roles(connection)


def _apply_roles(connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    connection.execute(text("""
        DO $$ BEGIN
            CREATE ROLE auditlog_admin LOGIN PASSWORD 'auditlog_admin';
        EXCEPTION WHEN duplicate_object THEN NULL; END $$;
    """))
    connection.execute(text("""
        DO $$ BEGIN
            CREATE ROLE auditlog_engine LOGIN PASSWORD 'auditlog_engine';
        EXCEPTION WHEN duplicate_object THEN NULL; END $$;
    """))
    connection.execute(text("GRANT USAGE ON SCHEMA public TO auditlog_admin, auditlog_engine"))
    connection.execute(text("GRANT ALL ON ALL TABLES IN SCHEMA public TO auditlog_admin"))
    connection.execute(text("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO auditlog_admin"))
    connection.execute(text("GRANT SELECT, INSERT ON events, seals TO auditlog_engine"))
    connection.execute(text("GRANT SELECT, INSERT, UPDATE ON streams, tenants, api_keys, tenant_usage, ingest_batches TO auditlog_engine"))
    connection.execute(text("GRANT SELECT ON events, seals, streams, tenants, api_keys, tenant_usage TO auditlog_engine"))
    connection.execute(text("""
        CREATE OR REPLACE FUNCTION prevent_event_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'events table is append-only';
        END;
        $$ LANGUAGE plpgsql;
    """))
    connection.execute(text("DROP TRIGGER IF EXISTS events_append_only ON events"))
    connection.execute(text("""
        CREATE TRIGGER events_append_only
        BEFORE UPDATE OR DELETE ON events
        FOR EACH ROW EXECUTE FUNCTION prevent_event_mutation();
    """))
    connection.execute(text("DROP TRIGGER IF EXISTS seals_append_only ON seals"))
    connection.execute(text("""
        CREATE TRIGGER seals_append_only
        BEFORE UPDATE OR DELETE ON seals
        FOR EACH ROW EXECUTE FUNCTION prevent_event_mutation();
    """))
    connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
