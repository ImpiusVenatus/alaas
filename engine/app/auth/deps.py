import hashlib
import secrets
import uuid
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.storage.base import Storage


security = HTTPBearer(auto_error=False)

SCOPE_WRITE = "write"
SCOPE_READ = "read"
SCOPE_ADMIN = "admin"


@dataclass
class AuthContext:
    tenant_id: uuid.UUID
    api_key_id: uuid.UUID
    scopes: list[str]


def hash_api_key_secret(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def generate_api_key(prefix: str = "alk_live") -> tuple[str, str, bytes]:
    """Return (full_secret, display_prefix, hash)."""
    token = secrets.token_urlsafe(24)
    full = f"{prefix}_{token}"
    display = full[:16] + "…"
    return full, display, hash_api_key_secret(full)


async def get_storage(request: Request) -> Storage:
    return request.app.state.storage


async def authenticate(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    storage: Storage = Depends(get_storage),
) -> AuthContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    secret_hash = hash_api_key_secret(credentials.credentials)
    record = await storage.get_api_key_by_secret_hash(secret_hash)
    if record is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
    return AuthContext(tenant_id=record.tenant_id, api_key_id=record.id, scopes=record.scopes)


def require_scope(scope: str):
    async def _dep(auth: AuthContext = Depends(authenticate)) -> AuthContext:
        if scope not in auth.scopes and SCOPE_ADMIN not in auth.scopes:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Scope '{scope}' required")
        return auth

    return _dep
