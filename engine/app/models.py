import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class Stream(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    created_at: datetime
    head_seq: int = 0
    head_hash: bytes | None = None


class EventInput(BaseModel):
    client_event_id: uuid.UUID
    client_ts: datetime | None = None
    actor: dict[str, Any]
    action: str
    resource: dict[str, Any]
    data: dict[str, Any] = Field(default_factory=dict)


class CommittedEvent(BaseModel):
    id: uuid.UUID
    stream_id: uuid.UUID
    seq: int
    server_ts: datetime
    client_ts: datetime | None
    actor: dict[str, Any]
    action: str
    resource: dict[str, Any]
    data: dict[str, Any]
    prev_hash: bytes | None
    entry_hash: bytes | None
    ingest_id: uuid.UUID


class Seal(BaseModel):
    id: uuid.UUID
    stream_id: uuid.UUID
    seq: int
    entry_hash: bytes
    signed_at: datetime
    signature: bytes
    key_id: str


class ApiKeyRecord(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    prefix: str
    hash: bytes
    scopes: list[str]
    created_at: datetime
    revoked_at: datetime | None = None


class Tenant(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    max_events_per_day: int
    max_streams: int
    max_batch_size: int


class EventFilters(BaseModel):
    stream: str | None = None
    actor_id: str | None = None
    action: str | None = None
    from_ts: datetime | None = None
    to_ts: datetime | None = None
    cursor: str | None = None
    limit: int = 50


class Page(BaseModel):
    items: list[Any]
    next_cursor: str | None = None
