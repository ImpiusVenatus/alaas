# Retention Policy

Audit logs are append-only. **Silent deletion is never permitted.**

When retention limits apply:

1. A sealed tombstone event is appended to the stream documenting the archived seq range
2. The tombstone itself is hash-chained and sealed like any other event
3. Physical archival (moving old rows to cold storage) may occur only after tombstone sealing

This preserves tamper-evident integrity while allowing operational storage management.
