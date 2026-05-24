import uuid
from typing import Protocol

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


class Storage(Protocol):
    async def healthcheck(self) -> bool: ...

    async def close(self) -> None: ...

    async def create_tenant(self, name: str, **limits: int) -> Tenant: ...

    async def get_tenant(self, tenant_id: uuid.UUID) -> Tenant | None: ...

    async def create_api_key(
        self, tenant_id: uuid.UUID, prefix: str, secret_hash: bytes, scopes: list[str]
    ) -> ApiKeyRecord: ...

    async def get_api_key_by_secret_hash(self, secret_hash: bytes) -> ApiKeyRecord | None: ...

    async def list_api_keys(self, tenant_id: uuid.UUID) -> list[ApiKeyRecord]: ...

    async def revoke_api_key(self, key_id: uuid.UUID, tenant_id: uuid.UUID) -> bool: ...

    async def get_or_create_stream(self, tenant_id: uuid.UUID, name: str) -> Stream: ...

    async def list_streams(self, tenant_id: uuid.UUID) -> list[Stream]: ...

    async def append_events(
        self,
        tenant_id: uuid.UUID,
        stream_name: str,
        events: list[EventInput],
        ingest_id: uuid.UUID,
        *,
        with_chaining: bool = True,
    ) -> list[CommittedEvent]: ...

    async def get_committed_by_ingest(
        self, stream_id: uuid.UUID, ingest_id: uuid.UUID
    ) -> list[CommittedEvent]: ...

    async def list_events(self, tenant_id: uuid.UUID, filters: EventFilters) -> Page: ...

    async def insert_seal(self, seal: Seal) -> Seal: ...

    async def list_seals(self, stream_id: uuid.UUID) -> list[Seal]: ...

    async def get_latest_seal(self, stream_id: uuid.UUID) -> Seal | None: ...

    async def increment_usage(self, tenant_id: uuid.UUID, event_count: int) -> int: ...

    async def get_usage_today(self, tenant_id: uuid.UUID) -> int: ...

    async def count_streams(self, tenant_id: uuid.UUID) -> int: ...

    async def demo_tamper_event(self, stream_id: uuid.UUID, seq: int) -> bool: ...
