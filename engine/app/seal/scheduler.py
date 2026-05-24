import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

from app.config import Settings
from app.crypto.signing import SigningKey
from app.models import Seal
from app.storage.base import Storage


class SealScheduler:
    def __init__(self, storage: Storage, signing_key: SigningKey, settings: Settings) -> None:
        self._storage = storage
        self._signing_key = signing_key
        self._settings = settings
        self._pending: dict[str, tuple[int, bytes | None]] = {}
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._time_loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def on_event_appended(
        self, stream_name: str, seq: int, entry_hash: bytes | None
    ) -> None:
        if entry_hash is None:
            return
        async with self._lock:
            self._pending[stream_name] = (seq, entry_hash)
            if seq % self._settings.seal_every_n_events == 0:
                await self._seal_stream(stream_name, seq, entry_hash)

    async def _time_loop(self) -> None:
        interval = self._settings.seal_every_minutes * 60
        while True:
            await asyncio.sleep(interval)
            async with self._lock:
                for stream_name, (seq, entry_hash) in list(self._pending.items()):
                    if entry_hash:
                        await self._seal_stream(stream_name, seq, entry_hash)

    async def _seal_stream(self, stream_name: str, seq: int, entry_hash: bytes) -> None:
        # Resolve stream by scanning tenants is expensive; store by name per tenant in pending
        # For MVP we seal using stream lookup from first tenant match - improved in production
        streams = await self._find_stream_by_name(stream_name)
        if not streams:
            return
        stream_id = streams[0].id

        signed_at = datetime.now(timezone.utc)
        signature = self._signing_key.sign_checkpoint(stream_id, seq, entry_hash, signed_at)
        seal = Seal(
            id=uuid.uuid4(),
            stream_id=stream_id,
            seq=seq,
            entry_hash=entry_hash,
            signed_at=signed_at,
            signature=signature,
            key_id=self._signing_key.key_id,
        )
        await self._storage.insert_seal(seal)
        await self._export_seal(seal, stream_name)
        self._pending.pop(stream_name, None)

    async def _find_stream_by_name(self, name: str):
        # Simple approach: list all streams matching name across tenants via storage
        if hasattr(self._storage, "find_stream_by_name"):
            return await self._storage.find_stream_by_name(name)
        return []

    async def _export_seal(self, seal: Seal, stream_name: str) -> None:
        record = {
            "stream_name": stream_name,
            "stream_id": str(seal.stream_id),
            "seq": seal.seq,
            "entry_hash": seal.entry_hash.hex(),
            "signed_at": seal.signed_at.isoformat(),
            "signature": seal.signature.hex(),
            "key_id": seal.key_id,
        }
        export_path = Path(self._settings.seal_export_path)
        export_path.parent.mkdir(parents=True, exist_ok=True)
        with export_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")

        if self._settings.seal_webhook_url:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    await client.post(self._settings.seal_webhook_url, json=record)
            except Exception:
                pass
