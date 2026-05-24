import { exportStream, verifyExport } from "./api";

export interface VerificationResult {
  ok: boolean;
  errors: string[];
  events_checked: number;
  seals_checked: number;
  key_id: string;
}

export async function verifyStreamExport(
  stream: string,
  exportOverride?: { events: unknown[]; seals: unknown[] }
): Promise<VerificationResult> {
  const exportData = exportOverride ?? (await exportStream(stream));
  const events = exportData.events as unknown[];
  const seals = (exportData.seals ?? []) as unknown[];
  const result = await verifyExport(events, seals);
  return {
    ok: result.ok,
    errors: result.errors ?? [],
    events_checked: result.events_checked,
    seals_checked: result.seals_checked,
    key_id: result.key_id,
  };
}

export function formatVerifyResult(result: VerificationResult): string {
  if (result.ok) {
    return `OK: ${result.events_checked} events verified, ${result.seals_checked} seals checked (key: ${result.key_id})`;
  }
  return `FAILED: ${result.errors.join("; ")}`;
}

export async function fetchExportJson(stream: string): Promise<string> {
  const data = await exportStream(stream);
  return JSON.stringify(data, null, 2);
}

export async function verifyExportJson(jsonText: string): Promise<VerificationResult> {
  const parsed = JSON.parse(jsonText);
  const events = parsed.events ?? [];
  const seals = parsed.seals ?? [];
  return verifyStreamExport("", { events, seals });
}
