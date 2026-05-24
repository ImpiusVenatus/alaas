#!/usr/bin/env python3
"""Bootstrap a tenant with write/read/admin API keys."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth.deps import generate_api_key
from app.config import get_settings
from app.crypto.signing import SigningKey
from app.storage.factory import create_storage


async def main() -> None:
    settings = get_settings()
    storage = create_storage(settings)
    if settings.storage_backend == "sqlite":
        await storage.init_schema()

    tenant_name = sys.argv[1] if len(sys.argv) > 1 else "default"
    tenant = await storage.create_tenant(
        tenant_name,
        max_events_per_day=settings.default_max_events_per_day,
        max_streams=settings.default_max_streams,
        max_batch_size=settings.default_max_batch_size,
    )

    write_secret, write_prefix, write_hash = generate_api_key()
    read_secret, read_prefix, read_hash = generate_api_key("alk_read")
    admin_secret, admin_prefix, admin_hash = generate_api_key("alk_admin")

    await storage.create_api_key(tenant.id, write_prefix, write_hash, ["write"])
    await storage.create_api_key(tenant.id, read_prefix, read_hash, ["read"])
    await storage.create_api_key(tenant.id, admin_prefix, admin_hash, ["admin", "read", "write"])

    signing_key = SigningKey.load_or_generate(settings.signing_key_path)
    pub_path = Path(settings.signing_key_path).with_suffix(".pub.pem")

    print("=== Audit Log Bootstrap ===")
    print(f"Tenant ID:   {tenant.id}")
    print(f"Tenant Name: {tenant.name}")
    print()
    print(f"Write Key:   {write_secret}")
    print(f"Read Key:    {read_secret}")
    print(f"Admin Key:   {admin_secret}")
    print()
    print(f"Signing Key: {settings.signing_key_path}")
    print(f"Public Key:  {pub_path}")
    print(f"Key ID:      {signing_key.key_id}")
    print()
    print("Store these secrets securely — they will not be shown again.")

    await storage.close()


if __name__ == "__main__":
    asyncio.run(main())
