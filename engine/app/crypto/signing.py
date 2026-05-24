"""Ed25519 signing for seal checkpoints."""

import uuid
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.crypto.canonical import canonical_seal_bytes


class SigningKey:
    def __init__(self, private_key: Ed25519PrivateKey, key_id: str) -> None:
        self._private_key = private_key
        self.key_id = key_id

    @classmethod
    def load_or_generate(cls, path: str, key_id: str = "default") -> "SigningKey":
        key_path = Path(path)
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if key_path.exists():
            data = key_path.read_bytes()
            private_key = serialization.load_pem_private_key(data, password=None)
            if not isinstance(private_key, Ed25519PrivateKey):
                raise ValueError("Signing key must be Ed25519")
            return cls(private_key, key_id)
        private_key = Ed25519PrivateKey.generate()
        pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        key_path.write_bytes(pem)
        pub_path = key_path.with_suffix(".pub.pem")
        pub_pem = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        pub_path.write_bytes(pub_pem)
        return cls(private_key, key_id)

    def public_key_pem(self) -> bytes:
        return self._private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )

    def sign_checkpoint(
        self,
        stream_id: uuid.UUID,
        seq: int,
        entry_hash: bytes,
        signed_at: datetime | None = None,
    ) -> bytes:
        signed_at = signed_at or datetime.now(timezone.utc)
        body = canonical_seal_bytes(
            stream_id=stream_id,
            seq=seq,
            entry_hash=entry_hash,
            signed_at=signed_at,
            key_id=self.key_id,
        )
        return self._private_key.sign(body)
