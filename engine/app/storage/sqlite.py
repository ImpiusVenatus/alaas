"""SQLite storage backend for tiny self-host deployments."""

import asyncio
import uuid
from collections import defaultdict
from datetime import date
from pathlib import Path

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.crypto.canonical import canonical_event_bytes
from app.crypto.chain import compute_entry_hash, genesis_hash
from app.models import (
    ApiKeyRecord,
    CommittedEvent,
    EventFilters,
    EventInput,
    Page,
    Seal,
    Stream,
    Tenant,
)
from app.storage.schema import (
    ApiKeyRow,
    Base,
    EventRow,
    IngestBatchRow,
    SealRow,
    StreamRow,
    TenantRow,
    TenantUsageRow,
)
from app.storage.postgres import (
    _row_to_api_key,
    _row_to_event,
    _row_to_seal,
    _row_to_stream,
    _utcnow,
)


def _row_to_tenant(row: TenantRow) -> Tenant:
    return Tenant(
        id=row.id,
        name=row.name,
        created_at=row.created_at,
        max_events_per_day=row.max_events_per_day,
        max_streams=row.max_streams,
        max_batch_size=row.max_batch_size,
    )


def _install_append_only_triggers(sync_conn) -> None:
    sync_conn.execute(text(
        "CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events "
        "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END"
    ))
    sync_conn.execute(text(
        "CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events "
        "BEGIN SELECT RAISE(ABORT, 'events are append-only'); END"
    ))
    sync_conn.execute(text(
        "CREATE TRIGGER IF NOT EXISTS seals_no_update BEFORE UPDATE ON seals "
        "BEGIN SELECT RAISE(ABORT, 'seals are append-only'); END"
    ))
    sync_conn.execute(text(
        "CREATE TRIGGER IF NOT EXISTS seals_no_delete BEFORE DELETE ON seals "
        "BEGIN SELECT RAISE(ABORT, 'seals are append-only'); END"
    ))


class SQLiteStorage:
    _stream_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def __init__(self, sqlite_path: str) -> None:
        path = Path(sqlite_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite+aiosqlite:///{path}"
        self._engine = create_async_engine(url, pool_pre_ping=True)
        self._session_factory = async_sessionmaker(self._engine, expire_on_commit=False)

    async def init_schema(self) -> None:
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.run_sync(_install_append_only_triggers)

    async def close(self) -> None:
        await self._engine.dispose()

    async def healthcheck(self) -> bool:
        async with self._engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True

    async def find_stream_by_name(self, name: str) -> list[Stream]:
        async with self._session_factory() as session:
            result = await session.execute(select(StreamRow).where(StreamRow.name == name))
            return [_row_to_stream(r) for r in result.scalars().all()]

    async def create_tenant(self, name: str, **limits: int) -> Tenant:
        async with self._session_factory() as session:
            row = TenantRow(name=name, **limits)
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _row_to_tenant(row)

    async def get_tenant(self, tenant_id: uuid.UUID) -> Tenant | None:
        async with self._session_factory() as session:
            row = await session.get(TenantRow, tenant_id)
            return _row_to_tenant(row) if row else None

    async def create_api_key(
        self, tenant_id: uuid.UUID, prefix: str, secret_hash: bytes, scopes: list[str]
    ) -> ApiKeyRecord:
        async with self._session_factory() as session:
            row = ApiKeyRow(tenant_id=tenant_id, prefix=prefix, hash=secret_hash, scopes=scopes)
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _row_to_api_key(row)

    async def get_api_key_by_secret_hash(self, secret_hash: bytes) -> ApiKeyRecord | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(ApiKeyRow).where(
                    ApiKeyRow.hash == secret_hash, ApiKeyRow.revoked_at.is_(None)
                )
            )
            row = result.scalar_one_or_none()
            return _row_to_api_key(row) if row else None

    async def list_api_keys(self, tenant_id: uuid.UUID) -> list[ApiKeyRecord]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(ApiKeyRow).where(ApiKeyRow.tenant_id == tenant_id)
            )
            return [_row_to_api_key(r) for r in result.scalars().all()]

    async def revoke_api_key(self, key_id: uuid.UUID, tenant_id: uuid.UUID) -> bool:
        async with self._session_factory() as session:
            result = await session.execute(
                update(ApiKeyRow)
                .where(ApiKeyRow.id == key_id, ApiKeyRow.tenant_id == tenant_id)
                .values(revoked_at=_utcnow())
            )
            await session.commit()
            return result.rowcount > 0

    async def get_or_create_stream(self, tenant_id: uuid.UUID, name: str) -> Stream:
        async with self._session_factory() as session:
            result = await session.execute(
                select(StreamRow).where(StreamRow.tenant_id == tenant_id, StreamRow.name == name)
            )
            row = result.scalar_one_or_none()
            if row:
                return _row_to_stream(row)
            row = StreamRow(tenant_id=tenant_id, name=name)
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _row_to_stream(row)

    async def list_streams(self, tenant_id: uuid.UUID) -> list[Stream]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(StreamRow).where(StreamRow.tenant_id == tenant_id)
            )
            return [_row_to_stream(r) for r in result.scalars().all()]

    async def count_streams(self, tenant_id: uuid.UUID) -> int:
        async with self._session_factory() as session:
            result = await session.execute(
                select(StreamRow).where(StreamRow.tenant_id == tenant_id)
            )
            return len(result.scalars().all())

    async def get_committed_by_ingest(
        self, stream_id: uuid.UUID, ingest_id: uuid.UUID
    ) -> list[CommittedEvent]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(EventRow)
                .where(EventRow.stream_id == stream_id, EventRow.ingest_id == ingest_id)
                .order_by(EventRow.seq)
            )
            return [_row_to_event(r) for r in result.scalars().all()]

    async def append_events(
        self,
        tenant_id: uuid.UUID,
        stream_name: str,
        events: list[EventInput],
        ingest_id: uuid.UUID,
        *,
        with_chaining: bool = True,
    ) -> list[CommittedEvent]:
        lock_key = f"{tenant_id}:{stream_name}"
        async with self._stream_locks[lock_key]:
            return await self._append_events_locked(
                tenant_id, stream_name, events, ingest_id, with_chaining=with_chaining
            )

    async def _append_events_locked(
        self,
        tenant_id: uuid.UUID,
        stream_name: str,
        events: list[EventInput],
        ingest_id: uuid.UUID,
        *,
        with_chaining: bool = True,
    ) -> list[CommittedEvent]:
        if not events:
            return []

        async with self._session_factory() as session:
            async with session.begin():
                stream_result = await session.execute(
                    select(StreamRow)
                    .where(StreamRow.tenant_id == tenant_id, StreamRow.name == stream_name)
                )
                stream_row = stream_result.scalar_one_or_none()
                if not stream_row:
                    stream_row = StreamRow(tenant_id=tenant_id, name=stream_name)
                    session.add(stream_row)
                    await session.flush()

                existing = await session.execute(
                    select(EventRow)
                    .where(EventRow.stream_id == stream_row.id, EventRow.ingest_id == ingest_id)
                    .order_by(EventRow.seq)
                )
                existing_rows = existing.scalars().all()
                if existing_rows:
                    return [_row_to_event(r) for r in existing_rows]

                batch_check = await session.execute(
                    select(IngestBatchRow).where(
                        IngestBatchRow.stream_id == stream_row.id,
                        IngestBatchRow.ingest_id == ingest_id,
                    )
                )
                if batch_check.scalar_one_or_none():
                    existing = await session.execute(
                        select(EventRow)
                        .where(EventRow.stream_id == stream_row.id, EventRow.ingest_id == ingest_id)
                        .order_by(EventRow.seq)
                    )
                    return [_row_to_event(r) for r in existing.scalars().all()]

                prev_hash = stream_row.head_hash
                if with_chaining and stream_row.head_seq == 0:
                    prev_hash = genesis_hash(stream_row.id)

                committed: list[CommittedEvent] = []
                head_seq = stream_row.head_seq

                for event_input in events:
                    head_seq += 1
                    event_id = event_input.client_event_id
                    server_ts = _utcnow()

                    if with_chaining:
                        canonical = canonical_event_bytes(
                            event_id=event_id,
                            stream_id=stream_row.id,
                            seq=head_seq,
                            server_ts=server_ts,
                            client_ts=event_input.client_ts,
                            actor=event_input.actor,
                            action=event_input.action,
                            resource=event_input.resource,
                            data=event_input.data,
                        )
                        entry_hash = compute_entry_hash(
                            canonical, prev_hash or genesis_hash(stream_row.id)
                        )
                    else:
                        entry_hash = None

                    row = EventRow(
                        id=event_id,
                        stream_id=stream_row.id,
                        seq=head_seq,
                        server_ts=server_ts,
                        client_ts=event_input.client_ts,
                        actor=event_input.actor,
                        action=event_input.action,
                        resource=event_input.resource,
                        data=event_input.data,
                        prev_hash=prev_hash if with_chaining else None,
                        entry_hash=entry_hash,
                        ingest_id=ingest_id,
                    )
                    session.add(row)
                    committed.append(_row_to_event(row))
                    prev_hash = entry_hash

                stream_row.head_seq = head_seq
                stream_row.head_hash = prev_hash

                session.add(IngestBatchRow(stream_id=stream_row.id, ingest_id=ingest_id))

            return committed

    async def list_events(self, tenant_id: uuid.UUID, filters: EventFilters) -> Page:
        async with self._session_factory() as session:
            query = (
                select(EventRow)
                .join(StreamRow, EventRow.stream_id == StreamRow.id)
                .where(StreamRow.tenant_id == tenant_id)
            )
            if filters.stream:
                query = query.where(StreamRow.name == filters.stream)
            if filters.action:
                query = query.where(EventRow.action == filters.action)
            if filters.from_ts:
                query = query.where(EventRow.server_ts >= filters.from_ts)
            if filters.to_ts:
                query = query.where(EventRow.server_ts <= filters.to_ts)
            if filters.cursor:
                cursor_seq = int(filters.cursor)
                query = query.where(EventRow.seq > cursor_seq)

            query = query.order_by(EventRow.seq).limit(filters.limit + 1)
            result = await session.execute(query)
            rows = list(result.scalars().all())

            next_cursor = None
            if len(rows) > filters.limit:
                rows = rows[: filters.limit]
                next_cursor = str(rows[-1].seq)

            return Page(items=[_row_to_event(r) for r in rows], next_cursor=next_cursor)

    async def insert_seal(self, seal: Seal) -> Seal:
        async with self._session_factory() as session:
            row = SealRow(
                id=seal.id,
                stream_id=seal.stream_id,
                seq=seal.seq,
                entry_hash=seal.entry_hash,
                signed_at=seal.signed_at,
                signature=seal.signature,
                key_id=seal.key_id,
            )
            session.add(row)
            await session.execute(
                update(StreamRow)
                .where(StreamRow.id == seal.stream_id)
                .values(last_sealed_seq=seal.seq, last_sealed_at=seal.signed_at)
            )
            await session.commit()
            return seal

    async def list_seals(self, stream_id: uuid.UUID) -> list[Seal]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(SealRow).where(SealRow.stream_id == stream_id).order_by(SealRow.seq)
            )
            return [_row_to_seal(r) for r in result.scalars().all()]

    async def get_latest_seal(self, stream_id: uuid.UUID) -> Seal | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(SealRow)
                .where(SealRow.stream_id == stream_id)
                .order_by(SealRow.seq.desc())
                .limit(1)
            )
            row = result.scalar_one_or_none()
            return _row_to_seal(row) if row else None

    async def increment_usage(self, tenant_id: uuid.UUID, event_count: int) -> int:
        today = date.today()
        async with self._session_factory() as session:
            result = await session.execute(
                select(TenantUsageRow).where(
                    TenantUsageRow.tenant_id == tenant_id,
                    TenantUsageRow.usage_date == today,
                )
            )
            row = result.scalar_one_or_none()
            if row:
                row.event_count += event_count
                total = row.event_count
            else:
                row = TenantUsageRow(tenant_id=tenant_id, usage_date=today, event_count=event_count)
                session.add(row)
                total = event_count
            await session.commit()
            return total

    async def get_usage_today(self, tenant_id: uuid.UUID) -> int:
        today = date.today()
        async with self._session_factory() as session:
            result = await session.execute(
                select(TenantUsageRow).where(
                    TenantUsageRow.tenant_id == tenant_id,
                    TenantUsageRow.usage_date == today,
                )
            )
            row = result.scalar_one_or_none()
            return row.event_count if row else 0

    async def demo_tamper_event(self, stream_id: uuid.UUID, seq: int) -> bool:
        tampered = {"tampered": True, "demo": "database_tamper"}

        def _tamper(sync_conn) -> bool:
            sync_conn.execute(text("DROP TRIGGER IF EXISTS events_no_update"))
            sync_conn.execute(text("DROP TRIGGER IF EXISTS events_no_delete"))
            result = sync_conn.execute(
                update(EventRow)
                .where(EventRow.stream_id == stream_id, EventRow.seq == seq)
                .values(data=tampered)
            )
            _install_append_only_triggers(sync_conn)
            return result.rowcount > 0

        async with self._engine.begin() as conn:
            return await conn.run_sync(_tamper)
