import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from slowapi import Limiter

from app.auth.deps import (
    AuthContext,
    SCOPE_ADMIN,
    SCOPE_READ,
    SCOPE_WRITE,
    get_storage,
    require_scope,
)
from app.models import EventFilters, EventInput
from app.storage.base import Storage


def get_limiter(request: Request) -> Limiter:
    return request.app.state.limiter


router = APIRouter(prefix="/v1")


class BatchEventItem(BaseModel):
    client_event_id: uuid.UUID
    client_ts: datetime | None = None
    actor: dict[str, Any]
    action: str
    resource: dict[str, Any]
    data: dict[str, Any] = Field(default_factory=dict)


class BatchRequest(BaseModel):
    stream: str = "default"
    events: list[BatchEventItem]
    ingest_id: uuid.UUID


class CommittedEventResponse(BaseModel):
    client_event_id: uuid.UUID
    seq: int
    entry_hash: str | None
    server_ts: datetime


class BatchResponse(BaseModel):
    stream: str
    events: list[CommittedEventResponse]


class EventResponse(BaseModel):
    id: uuid.UUID
    stream_id: uuid.UUID
    seq: int
    server_ts: datetime
    client_ts: datetime | None
    actor: dict[str, Any]
    action: str
    resource: dict[str, Any]
    data: dict[str, Any]
    prev_hash: str | None
    entry_hash: str | None
    ingest_id: uuid.UUID


class EventsListResponse(BaseModel):
    items: list[EventResponse]
    next_cursor: str | None


class StreamResponse(BaseModel):
    id: uuid.UUID
    name: str
    head_seq: int
    created_at: datetime


class SealResponse(BaseModel):
    id: uuid.UUID
    stream_id: uuid.UUID
    seq: int
    entry_hash: str
    signed_at: datetime
    signature: str
    key_id: str


class VerifyKeyResponse(BaseModel):
    key_id: str
    public_key_pem: str


class ApiKeyResponse(BaseModel):
    id: uuid.UUID
    prefix: str
    scopes: list[str]
    created_at: datetime
    revoked_at: datetime | None


class CreateTenantRequest(BaseModel):
    name: str


class CreateKeyRequest(BaseModel):
    scopes: list[str]


class UsageResponse(BaseModel):
    events_today: int
    max_events_per_day: int
    stream_count: int
    max_streams: int


class ExportMetadata(BaseModel):
    stream: str
    stream_id: uuid.UUID
    exported_at: datetime
    event_count: int
    seal_count: int


class ExportResponse(BaseModel):
    metadata: ExportMetadata
    events: list[EventResponse]
    seals: list[SealResponse]


class VerifyCheckRequest(BaseModel):
    events: list[dict[str, Any]]
    seals: list[dict[str, Any]] = Field(default_factory=list)


class VerifyCheckResponse(BaseModel):
    ok: bool
    errors: list[str]
    events_checked: int
    seals_checked: int
    key_id: str


def _hex(b: bytes | None) -> str | None:
    return b.hex() if b else None


async def _audit_read(
    storage: Storage,
    auth: AuthContext,
    action_detail: dict[str, Any],
) -> None:
    """Log read operations to engine-audit stream."""
    try:
        await storage.append_events(
            auth.tenant_id,
            "engine-audit",
            [
                EventInput(
                    client_event_id=uuid.uuid4(),
                    actor={"type": "api_key", "id": str(auth.api_key_id)},
                    action="audit.read",
                    resource={"type": "query", "id": "events"},
                    data=action_detail,
                )
            ],
            uuid.uuid4(),
        )
    except Exception:
        pass  # Never block reads on audit failure


def _event_to_response(e) -> EventResponse:
    return EventResponse(
        id=e.id,
        stream_id=e.stream_id,
        seq=e.seq,
        server_ts=e.server_ts,
        client_ts=e.client_ts,
        actor=e.actor,
        action=e.action,
        resource=e.resource,
        data=e.data,
        prev_hash=_hex(e.prev_hash),
        entry_hash=_hex(e.entry_hash),
        ingest_id=e.ingest_id,
    )


def _seal_to_response(seal) -> SealResponse:
    return SealResponse(
        id=seal.id,
        stream_id=seal.stream_id,
        seq=seal.seq,
        entry_hash=seal.entry_hash.hex(),
        signed_at=seal.signed_at,
        signature=seal.signature.hex(),
        key_id=seal.key_id,
    )


@router.post("/events:batch", response_model=BatchResponse)
async def ingest_batch(
    request: Request,
    body: BatchRequest,
    auth: AuthContext = Depends(require_scope(SCOPE_WRITE)),
    storage: Storage = Depends(get_storage),
):
    tenant = await storage.get_tenant(auth.tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tenant not found")

    if len(body.events) > tenant.max_batch_size:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Batch size exceeds limit of {tenant.max_batch_size}",
        )

    usage = await storage.get_usage_today(auth.tenant_id)
    if usage + len(body.events) > tenant.max_events_per_day:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Daily event quota exceeded")

    streams = await storage.list_streams(auth.tenant_id)
    stream_names = {s.name for s in streams}
    if body.stream not in stream_names and len(streams) >= tenant.max_streams:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Stream quota exceeded")

    events = [
        EventInput(
            client_event_id=e.client_event_id,
            client_ts=e.client_ts,
            actor=e.actor,
            action=e.action,
            resource=e.resource,
            data=e.data,
        )
        for e in body.events
    ]

    committed = await storage.append_events(
        auth.tenant_id, body.stream, events, body.ingest_id, with_chaining=True
    )
    await storage.increment_usage(auth.tenant_id, len(committed))

    # Notify sealer of new events
    if hasattr(request.app.state, "sealer"):
        for ev in committed:
            await request.app.state.sealer.on_event_appended(body.stream, ev.seq, ev.entry_hash)

    return BatchResponse(
        stream=body.stream,
        events=[
            CommittedEventResponse(
                client_event_id=c.id,
                seq=c.seq,
                entry_hash=_hex(c.entry_hash),
                server_ts=c.server_ts,
            )
            for c in committed
        ],
    )


@router.get("/events", response_model=EventsListResponse)
async def list_events(
    stream: str | None = Query(None),
    actor_id: str | None = Query(None),
    action: str | None = Query(None),
    from_ts: datetime | None = Query(None),
    to_ts: datetime | None = Query(None),
    cursor: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    auth: AuthContext = Depends(require_scope(SCOPE_READ)),
    storage: Storage = Depends(get_storage),
):
    filters = EventFilters(
        stream=stream,
        actor_id=actor_id,
        action=action,
        from_ts=from_ts,
        to_ts=to_ts,
        cursor=cursor,
        limit=limit,
    )
    page = await storage.list_events(auth.tenant_id, filters)
    await _audit_read(storage, auth, {"endpoint": "list_events", "filters": filters.model_dump()})

    return EventsListResponse(
        items=[_event_to_response(e) for e in page.items],
        next_cursor=page.next_cursor,
    )


@router.get("/export", response_model=ExportResponse)
async def export_stream(
    stream: str = Query(...),
    limit: int = Query(10_000, ge=1, le=50_000),
    auth: AuthContext = Depends(require_scope(SCOPE_READ)),
    storage: Storage = Depends(get_storage),
):
    stream_row = await storage.get_or_create_stream(auth.tenant_id, stream)
    all_events = []
    cursor = None
    page_limit = min(500, limit)

    while len(all_events) < limit:
        filters = EventFilters(stream=stream, cursor=cursor, limit=page_limit)
        page = await storage.list_events(auth.tenant_id, filters)
        all_events.extend(page.items)
        if page.next_cursor is None or len(all_events) >= limit:
            break
        cursor = page.next_cursor

    all_events = all_events[:limit]
    seals = await storage.list_seals(stream_row.id)
    await _audit_read(
        storage,
        auth,
        {"endpoint": "export", "stream": stream, "event_count": len(all_events)},
    )

    return ExportResponse(
        metadata=ExportMetadata(
            stream=stream,
            stream_id=stream_row.id,
            exported_at=datetime.now(timezone.utc),
            event_count=len(all_events),
            seal_count=len(seals),
        ),
        events=[_event_to_response(e) for e in all_events],
        seals=[_seal_to_response(s) for s in seals],
    )


@router.get("/streams", response_model=list[StreamResponse])
async def list_streams(
    auth: AuthContext = Depends(require_scope(SCOPE_READ)),
    storage: Storage = Depends(get_storage),
):
    streams = await storage.list_streams(auth.tenant_id)
    await _audit_read(storage, auth, {"endpoint": "list_streams"})
    return [
        StreamResponse(id=s.id, name=s.name, head_seq=s.head_seq, created_at=s.created_at)
        for s in streams
    ]


@router.get("/seals", response_model=list[SealResponse])
async def list_seals(
    stream: str = Query(...),
    auth: AuthContext = Depends(require_scope(SCOPE_READ)),
    storage: Storage = Depends(get_storage),
):
    s = await storage.get_or_create_stream(auth.tenant_id, stream)
    seals = await storage.list_seals(s.id)
    await _audit_read(storage, auth, {"endpoint": "list_seals", "stream": stream})
    return [_seal_to_response(seal) for seal in seals]


@router.get("/keys/verify", response_model=VerifyKeyResponse)
async def get_verify_key(request: Request):
    signing_key = request.app.state.signing_key
    return VerifyKeyResponse(
        key_id=signing_key.key_id,
        public_key_pem=signing_key.public_key_pem().decode(),
    )


@router.get("/keys", response_model=list[ApiKeyResponse])
async def list_keys(
    auth: AuthContext = Depends(require_scope(SCOPE_ADMIN)),
    storage: Storage = Depends(get_storage),
):
    keys = await storage.list_api_keys(auth.tenant_id)
    return [
        ApiKeyResponse(
            id=k.id,
            prefix=k.prefix,
            scopes=k.scopes,
            created_at=k.created_at,
            revoked_at=k.revoked_at,
        )
        for k in keys
    ]


@router.delete("/keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_key(
    key_id: uuid.UUID,
    auth: AuthContext = Depends(require_scope(SCOPE_ADMIN)),
    storage: Storage = Depends(get_storage),
):
    ok = await storage.revoke_api_key(key_id, auth.tenant_id)
    if not ok:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Key not found")


@router.post("/tenants", response_model=dict, status_code=status.HTTP_201_CREATED)
async def create_tenant(
    body: CreateTenantRequest,
    auth: AuthContext = Depends(require_scope(SCOPE_ADMIN)),
    storage: Storage = Depends(get_storage),
):
    tenant = await storage.create_tenant(body.name)
    return {"id": str(tenant.id), "name": tenant.name}


@router.post("/tenants/{tenant_id}/keys", response_model=dict, status_code=status.HTTP_201_CREATED)
async def create_tenant_key(
    tenant_id: uuid.UUID,
    body: CreateKeyRequest,
    auth: AuthContext = Depends(require_scope(SCOPE_ADMIN)),
    storage: Storage = Depends(get_storage),
):
    from app.auth.deps import generate_api_key

    if auth.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot create keys for other tenants")
    secret, prefix, secret_hash = generate_api_key()
    record = await storage.create_api_key(tenant_id, prefix, secret_hash, body.scopes)
    return {"id": str(record.id), "prefix": prefix, "secret": secret, "scopes": body.scopes}


@router.get("/usage", response_model=UsageResponse)
async def get_usage(
    auth: AuthContext = Depends(require_scope(SCOPE_READ)),
    storage: Storage = Depends(get_storage),
):
    tenant = await storage.get_tenant(auth.tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tenant not found")
    return UsageResponse(
        events_today=await storage.get_usage_today(auth.tenant_id),
        max_events_per_day=tenant.max_events_per_day,
        stream_count=await storage.count_streams(auth.tenant_id),
        max_streams=tenant.max_streams,
    )


@router.post("/verify/check", response_model=VerifyCheckResponse)
async def verify_check(
    body: VerifyCheckRequest,
    request: Request,
    auth: AuthContext = Depends(require_scope(SCOPE_READ)),
    storage: Storage = Depends(get_storage),
):
    from app.crypto.verify import verify_chain

    signing_key = request.app.state.signing_key
    pubkey = signing_key.public_key_pem()
    result = verify_chain(body.events, body.seals, pubkey)
    await _audit_read(storage, auth, {"endpoint": "verify_check", "event_count": len(body.events)})
    return VerifyCheckResponse(
        ok=result.ok,
        errors=result.errors,
        events_checked=result.events_checked,
        seals_checked=result.seals_checked,
        key_id=signing_key.key_id,
    )


@router.post("/demo/tamper")
async def demo_tamper(
    request: Request,
    stream: str = Query("default"),
    seq: int = Query(1, ge=1),
    auth: AuthContext = Depends(require_scope(SCOPE_ADMIN)),
    storage: Storage = Depends(get_storage),
):
    settings = request.app.state.settings
    if not settings.demo_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Demo mode disabled")

    stream_row = await storage.get_or_create_stream(auth.tenant_id, stream)
    ok = await storage.demo_tamper_event(stream_row.id, seq)
    if not ok:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No event at seq {seq}")
    return {"tampered": True, "stream": stream, "seq": seq}
