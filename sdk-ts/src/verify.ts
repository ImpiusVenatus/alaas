/** Client-side chain verification (mirrors verifier logic). */

export interface VerifyEvent {
  id: string;
  stream_id: string;
  seq: number;
  server_ts: string;
  client_ts?: string | null;
  actor: Record<string, unknown>;
  action: string;
  resource: Record<string, unknown>;
  data: Record<string, unknown>;
  entry_hash: string;
}

export interface VerifySeal {
  stream_id: string;
  seq: number;
  entry_hash: string;
  signed_at: string;
  signature: string;
  key_id: string;
}

export interface VerificationResult {
  ok: boolean;
  errors: string[];
  eventsChecked: number;
  sealsChecked: number;
}

const GENESIS_PREFIX = "AUDITLOG-GENESIS-v1:";

async function sha256(data: Uint8Array): Promise<Uint8Array> {
  const hash = await crypto.subtle.digest("SHA-256", data);
  return new Uint8Array(hash);
}

function hexToBytes(hex: string): Uint8Array {
  const bytes = new Uint8Array(hex.length / 2);
  for (let i = 0; i < hex.length; i += 2) {
    bytes[i / 2] = parseInt(hex.slice(i, i + 2), 16);
  }
  return bytes;
}

function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function canonicalJson(obj: unknown): string {
  return JSON.stringify(sortKeys(obj));
}

function sortKeys(obj: unknown): unknown {
  if (obj === null || typeof obj !== "object" || Array.isArray(obj)) {
    return obj;
  }
  const sorted: Record<string, unknown> = {};
  for (const key of Object.keys(obj as Record<string, unknown>).sort()) {
    sorted[key] = sortKeys((obj as Record<string, unknown>)[key]);
  }
  return sorted;
}

export async function verifyChain(
  events: VerifyEvent[],
  seals: VerifySeal[],
  _publicKeyPem: string
): Promise<VerificationResult> {
  const result: VerificationResult = {
    ok: true,
    errors: [],
    eventsChecked: 0,
    sealsChecked: 0,
  };

  if (events.length === 0) {
    result.ok = false;
    result.errors.push("No events to verify");
    return result;
  }

  const sorted = [...events].sort((a, b) => a.seq - b.seq);
  const streamId = sorted[0].stream_id;
  const genesis = await sha256(new TextEncoder().encode(`${GENESIS_PREFIX}${streamId}`));
  let prevHash = genesis;
  let expectedSeq = 1;

  for (const event of sorted) {
    if (event.seq !== expectedSeq) {
      result.ok = false;
      result.errors.push(`Gap at seq ${event.seq}: expected ${expectedSeq}`);
      return result;
    }
    const payload = {
      action: event.action,
      actor: event.actor,
      client_ts: event.client_ts ?? null,
      data: event.data ?? {},
      id: event.id,
      resource: event.resource,
      seq: event.seq,
      server_ts: event.server_ts,
      stream_id: event.stream_id,
    };
    const canonical = new TextEncoder().encode(canonicalJson(payload));
    const combined = new Uint8Array(canonical.length + prevHash.length);
    combined.set(canonical);
    combined.set(prevHash, canonical.length);
    const entryHash = await sha256(combined);

    if (bytesToHex(entryHash) !== event.entry_hash) {
      result.ok = false;
      result.errors.push(`Hash mismatch at seq ${event.seq}`);
      return result;
    }
    prevHash = entryHash;
    expectedSeq++;
    result.eventsChecked++;
  }

  const hashBySeq = new Map(sorted.map((e) => [e.seq, e.entry_hash]));
  for (const seal of seals.sort((a, b) => a.seq - b.seq)) {
    result.sealsChecked++;
    const eventHash = hashBySeq.get(seal.seq);
    if (!eventHash || eventHash !== seal.entry_hash) {
      result.ok = false;
      result.errors.push(`Seal hash mismatch at seq ${seal.seq}`);
    }
  }

  return result;
}
