import asyncio
import random
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

import httpx


@dataclass
class AuditEvent:
    actor: dict[str, Any]
    action: str
    resource: dict[str, Any]
    data: dict[str, Any] = field(default_factory=dict)
    client_ts: datetime | None = None
    client_event_id: uuid.UUID = field(default_factory=uuid.uuid4)


BufferPolicy = Literal["drop-oldest", "block-with-timeout"]


class AuditLogClient:
    def __init__(
        self,
        endpoint: str,
        api_key: str,
        stream: str = "default",
        flush_interval_ms: int = 2000,
        batch_size: int = 50,
        buffer_max: int = 1000,
        buffer_policy: BufferPolicy = "drop-oldest",
        block_timeout_ms: int = 100,
        spool_path: str | None = None,
    ) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._api_key = api_key
        self._stream = stream
        self._flush_interval = flush_interval_ms / 1000
        self._batch_size = batch_size
        self._buffer_max = buffer_max
        self._buffer_policy = buffer_policy
        self._block_timeout = block_timeout_ms / 1000
        self._buffer: list[AuditEvent] = []
        self._lock = threading.Lock()
        self._dropped = 0
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @property
    def dropped_events(self) -> int:
        return self._dropped

    def log(
        self,
        actor: dict[str, Any],
        action: str,
        resource: dict[str, Any],
        data: dict[str, Any] | None = None,
    ) -> None:
        """Fire-and-forget — never raises for transport reasons."""
        event = AuditEvent(
            actor=actor,
            action=action,
            resource=resource,
            data=data or {},
            client_ts=datetime.now(timezone.utc),
        )
        try:
            with self._lock:
                if len(self._buffer) >= self._buffer_max:
                    if self._buffer_policy == "drop-oldest":
                        self._buffer.pop(0)
                        self._dropped += 1
                    else:
                        deadline = time.monotonic() + self._block_timeout
                        while len(self._buffer) >= self._buffer_max and time.monotonic() < deadline:
                            self._lock.release()
                            time.sleep(0.01)
                            self._lock.acquire()
                        if len(self._buffer) >= self._buffer_max:
                            self._dropped += 1
                            return
                self._buffer.append(event)
        except Exception:
            self._dropped += 1

    def flush(self) -> None:
        self._flush_once()

    def close(self) -> None:
        self._running = False
        self._thread.join(timeout=5)
        self._flush_once()

    def _loop(self) -> None:
        while self._running:
            time.sleep(self._flush_interval)
            self._flush_once()

    def _flush_once(self) -> None:
        with self._lock:
            if not self._buffer:
                return
            batch = self._buffer[: self._batch_size]
            self._buffer = self._buffer[self._batch_size :]

        payload = {
            "stream": self._stream,
            "ingest_id": str(uuid.uuid4()),
            "events": [
                {
                    "client_event_id": str(e.client_event_id),
                    "client_ts": e.client_ts.isoformat() if e.client_ts else None,
                    "actor": e.actor,
                    "action": e.action,
                    "resource": e.resource,
                    "data": e.data,
                }
                for e in batch
            ],
        }

        backoff = 1.0
        for attempt in range(6):
            try:
                resp = httpx.post(
                    f"{self._endpoint}/v1/events:batch",
                    json=payload,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    timeout=10,
                )
                if resp.status_code < 500:
                    if resp.status_code >= 400:
                        self._dropped += len(batch)
                    return
            except Exception:
                pass
            time.sleep(backoff + random.uniform(0, 0.5))
            backoff = min(backoff * 2, 30)
        self._dropped += len(batch)
