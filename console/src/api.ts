const DEFAULT_API_URL = import.meta.env.VITE_API_URL || "http://localhost:8080";
const API_URL_KEY = "auditlog_api_url";
const WRITE_KEY_KEY = "auditlog_write_key";
const ADMIN_KEY_KEY = "auditlog_admin_key";

export function getApiUrl(): string {
  return sessionStorage.getItem(API_URL_KEY) || DEFAULT_API_URL;
}

export function setApiUrl(url: string) {
  sessionStorage.setItem(API_URL_KEY, url.replace(/\/$/, ""));
}

export function getApiKey(): string | null {
  return sessionStorage.getItem("auditlog_api_key");
}

export function setApiKey(key: string) {
  sessionStorage.setItem("auditlog_api_key", key);
}

export function getWriteKey(): string | null {
  return sessionStorage.getItem(WRITE_KEY_KEY);
}

export function setWriteKey(key: string) {
  sessionStorage.setItem(WRITE_KEY_KEY, key);
}

export function getAdminKey(): string | null {
  return sessionStorage.getItem(ADMIN_KEY_KEY);
}

export function setAdminKey(key: string) {
  sessionStorage.setItem(ADMIN_KEY_KEY, key);
}

export function clearApiKey() {
  sessionStorage.removeItem("auditlog_api_key");
  sessionStorage.removeItem(WRITE_KEY_KEY);
  sessionStorage.removeItem(ADMIN_KEY_KEY);
  sessionStorage.removeItem(API_URL_KEY);
}

async function apiFetch(path: string, options: RequestInit = {}, token?: string | null) {
  const key = token ?? getApiKey();
  const resp = await fetch(`${getApiUrl()}${path}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${key}`,
      "Content-Type": "application/json",
      ...options.headers,
    },
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || resp.statusText);
  }
  if (resp.status === 204) return null;
  return resp.json();
}

export async function listEvents(params: Record<string, string>) {
  const qs = new URLSearchParams(params).toString();
  return apiFetch(`/v1/events?${qs}`);
}

export async function listStreams() {
  return apiFetch("/v1/streams");
}

export async function listSeals(stream: string) {
  return apiFetch(`/v1/seals?stream=${encodeURIComponent(stream)}`);
}

export async function getVerifyKey() {
  const resp = await fetch(`${getApiUrl()}/v1/keys/verify`);
  return resp.json();
}

export async function listKeys() {
  return apiFetch("/v1/keys", {}, getAdminKey() || getApiKey());
}

export async function revokeKey(keyId: string) {
  return apiFetch(`/v1/keys/${keyId}`, { method: "DELETE" }, getAdminKey() || getApiKey());
}

export async function getUsage() {
  return apiFetch("/v1/usage");
}

export async function exportStream(stream: string) {
  return apiFetch(`/v1/export?stream=${encodeURIComponent(stream)}`);
}

export interface BatchEventPayload {
  client_event_id: string;
  client_ts?: string;
  actor: Record<string, unknown>;
  action: string;
  resource: Record<string, unknown>;
  data?: Record<string, unknown>;
}

export async function ingestEvents(stream: string, events: BatchEventPayload[], ingestId: string) {
  const writeKey = getWriteKey();
  if (!writeKey) throw new Error("Write API key required");
  return apiFetch(
    "/v1/events:batch",
    {
      method: "POST",
      body: JSON.stringify({ stream, ingest_id: ingestId, events }),
    },
    writeKey
  );
}

export async function verifyExport(events: unknown[], seals: unknown[]) {
  return apiFetch("/v1/verify/check", {
    method: "POST",
    body: JSON.stringify({ events, seals }),
  });
}

export async function demoTamper(stream: string, seq: number) {
  const adminKey = getAdminKey();
  if (!adminKey) throw new Error("Admin API key required for database tamper demo");
  return apiFetch(
    `/v1/demo/tamper?stream=${encodeURIComponent(stream)}&seq=${seq}`,
    { method: "POST" },
    adminKey
  );
}

export { DEFAULT_API_URL as API_URL };
