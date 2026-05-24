import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  fetchExportJson,
  formatVerifyResult,
  verifyExportJson,
  verifyStreamExport,
} from "./verify";
import { demoTamper, getWriteKey, ingestEvents, listEvents } from "./api";
import VerifyPanel from "./VerifyPanel";

interface EventItem {
  id: string;
  seq: number;
  server_ts: string;
  action: string;
  actor: { id?: string; type?: string };
  entry_hash: string | null;
}

const PRESET_EVENTS = [
  {
    label: "User Login",
    action: "user.login",
    actor: { type: "user", id: "u_demo" },
    resource: { type: "session", id: "s_1" },
    data: { ip: "192.168.1.10" },
  },
  {
    label: "Delete Invoice",
    action: "invoice.delete",
    actor: { type: "user", id: "u_demo" },
    resource: { type: "invoice", id: "inv_88" },
    data: { reason: "duplicate" },
  },
  {
    label: "Grant Admin",
    action: "permission.grant",
    actor: { type: "admin", id: "a_1" },
    resource: { type: "role", id: "admin" },
    data: { target: "u_demo" },
  },
  {
    label: "Export Data",
    action: "data.export",
    actor: { type: "user", id: "u_demo" },
    resource: { type: "report", id: "r_1" },
    data: { format: "csv" },
  },
  {
    label: "Failed Login",
    action: "user.login.failed",
    actor: { type: "user", id: "unknown" },
    resource: { type: "session", id: "s_x" },
    data: { attempts: 3 },
  },
];

export default function Demo({ stream }: { stream: string }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<string | null>(null);
  const [emitting, setEmitting] = useState(false);
  const [exportJson, setExportJson] = useState("");
  const [tamperResult, setTamperResult] = useState<string | null>(null);
  const [dbTamperResult, setDbTamperResult] = useState<string | null>(null);

  const { data: events, isLoading } = useQuery({
    queryKey: ["demo-events", stream],
    queryFn: () => listEvents({ stream, limit: "100" }),
  });

  async function emitEvent(preset: (typeof PRESET_EVENTS)[0]) {
    if (!getWriteKey()) {
      setStatus("Error: Write API key required. Log out and add your write key on login.");
      return;
    }
    setEmitting(true);
    setStatus(null);
    try {
      const resp = await ingestEvents(
        stream,
        [
          {
            client_event_id: crypto.randomUUID(),
            client_ts: new Date().toISOString(),
            actor: preset.actor,
            action: preset.action,
            resource: preset.resource,
            data: preset.data,
          },
        ],
        crypto.randomUUID()
      );
      setStatus(`Event logged: ${preset.action} (seq ${resp.events[0]?.seq})`);
      queryClient.invalidateQueries({ queryKey: ["demo-events", stream] });
      queryClient.invalidateQueries({ queryKey: ["events", stream] });
    } catch (e) {
      setStatus(`Error: ${e instanceof Error ? e.message : String(e)}`);
    }
    setEmitting(false);
  }

  async function loadExport() {
    try {
      setExportJson(await fetchExportJson(stream));
      setTamperResult(null);
    } catch (e) {
      setTamperResult(`Error: ${e instanceof Error ? e.message : String(e)}`);
    }
  }

  async function verifyTamperedExport() {
    setTamperResult(null);
    try {
      setTamperResult(formatVerifyResult(await verifyExportJson(exportJson)));
    } catch (e) {
      setTamperResult(`Error: ${e instanceof Error ? e.message : String(e)}`);
    }
  }

  async function tamperDatabase() {
    setDbTamperResult(null);
    try {
      await demoTamper(stream, 1);
      setDbTamperResult("Database tampered at seq 1. Click verify to see failure.");
      queryClient.invalidateQueries({ queryKey: ["demo-events", stream] });
    } catch (e) {
      setDbTamperResult(`Error: ${e instanceof Error ? e.message : String(e)}`);
    }
  }

  async function verifyAfterDbTamper() {
    setDbTamperResult(null);
    try {
      setDbTamperResult(formatVerifyResult(await verifyStreamExport(stream)));
    } catch (e) {
      setDbTamperResult(`Error: ${e instanceof Error ? e.message : String(e)}`);
    }
  }

  return (
    <div className="demo">
      <p className="demo-intro">
        <strong>Demo flow:</strong> (1) Emit a few events → (2) Verify Chain — should pass →
        (3) Tamper → (4) Verify again — should fail at the tampered sequence.
      </p>

      <div className="card demo-step">
        <h3>1. Emit events</h3>
        <div className="demo-buttons">
          {PRESET_EVENTS.map((preset) => (
            <button key={preset.action} onClick={() => emitEvent(preset)} disabled={emitting}>
              {preset.label}
            </button>
          ))}
        </div>
        {status && <p className={status.startsWith("Error") ? "fail" : "ok"}>{status}</p>}
      </div>

      <div className="card demo-step">
        <h3>2. Live log</h3>
        {isLoading ? (
          <p>Loading...</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Seq</th>
                <th>Time</th>
                <th>Action</th>
                <th>Actor</th>
                <th>Hash</th>
              </tr>
            </thead>
            <tbody>
              {(events?.items || []).map((e: EventItem) => (
                <tr key={e.id}>
                  <td>{e.seq}</td>
                  <td>{new Date(e.server_ts).toLocaleString()}</td>
                  <td>{e.action}</td>
                  <td>{e.actor?.id || "—"}</td>
                  <td style={{ fontFamily: "monospace", fontSize: "0.75rem" }}>
                    {e.entry_hash?.slice(0, 16)}…
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card demo-step">
        <h3>3. Verify integrity</h3>
        <VerifyPanel stream={stream} />
      </div>

      <div className="card demo-step tamper-panel">
        <h3>4. Tamper demo</h3>
        <h4>Mode A — Edit export JSON</h4>
        <p className="demo-hint">
          Load export, change a <code>data</code> field, then verify the tampered copy.
        </p>
        <button className="secondary" onClick={loadExport}>
          Load export JSON
        </button>
        {exportJson && (
          <>
            <textarea
              className="export-editor"
              value={exportJson}
              onChange={(e) => setExportJson(e.target.value)}
              rows={12}
            />
            <button onClick={verifyTamperedExport}>Verify tampered copy</button>
          </>
        )}
        {tamperResult && (
          <p className={tamperResult.startsWith("OK") ? "ok" : "fail"}>{tamperResult}</p>
        )}

        <h4 style={{ marginTop: "1.5rem" }}>Mode B — Tamper database</h4>
        <p className="demo-hint">
          Simulates a malicious admin with DB access (requires DEMO_MODE=true and admin key).
        </p>
        <button className="secondary" onClick={tamperDatabase}>
          Simulate DB tamper (seq 1)
        </button>
        <button onClick={verifyAfterDbTamper} style={{ marginLeft: "0.5rem" }}>
          Verify after DB tamper
        </button>
        {dbTamperResult && (
          <p
            className={
              dbTamperResult.startsWith("OK")
                ? "ok"
                : dbTamperResult.startsWith("Database tampered")
                  ? "fail"
                  : "fail"
            }
          >
            {dbTamperResult}
          </p>
        )}
      </div>
    </div>
  );
}
