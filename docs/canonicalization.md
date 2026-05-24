# Tamper-Evident Audit Log — Canonical Event Format

Events are hashed using **JCS (RFC 8785)** canonical JSON over a fixed field set.

## Fields included in hash

| Field | Type | Notes |
|---|---|---|
| `id` | string (UUID) | Event identifier |
| `stream_id` | string (UUID) | Stream identifier |
| `seq` | integer | Monotonic sequence within stream |
| `server_ts` | string (ISO 8601 UTC) | Server-assigned timestamp |
| `client_ts` | string or null | Untrusted client timestamp |
| `actor` | object | Who performed the action |
| `action` | string | Action identifier |
| `resource` | object | Target resource |
| `data` | object | Customer payload |

## Hash computation

```
genesis = SHA256("AUDITLOG-GENESIS-v1:" + stream_id)
entry_hash = SHA256(JCS(event_fields) || prev_hash)
```

For `seq=1`, `prev_hash = genesis`.

## Seal body (signed separately)

| Field | Type |
|---|---|
| `stream_id` | string (UUID) |
| `seq` | integer |
| `entry_hash` | string (hex) |
| `signed_at` | string (ISO 8601 UTC) |
| `key_id` | string |

**Do not change this format without versioning.** Verification of historical logs depends on byte-exact reproduction.
