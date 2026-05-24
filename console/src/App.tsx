import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  clearApiKey,
  getApiKey,
  getApiUrl,
  getUsage,
  listEvents,
  listStreams,
  setAdminKey as saveAdminKey,
  setApiKey,
  setApiUrl,
  setWriteKey as saveWriteKey,
} from "./api";
import VerifyPanel from "./VerifyPanel";
import Demo from "./Demo";
import KeyManagement from "./KeyManagement";

interface EventItem {
  id: string;
  seq: number;
  server_ts: string;
  action: string;
  actor: { id?: string; type?: string };
  entry_hash: string | null;
}

function Login({ onLogin }: { onLogin: () => void }) {
  const [readKey, setReadKey] = useState("");
  const [writeKey, setWriteKey] = useState("");
  const [adminKey, setAdminKey] = useState("");
  const [apiUrl, setApiUrlLocal] = useState(getApiUrl());

  return (
    <div className="login-form card">
      <h1>Audit Log Console</h1>
      <label>API URL</label>
      <input value={apiUrl} onChange={(e) => setApiUrlLocal(e.target.value)} />
      <label>Read API Key</label>
      <input
        type="password"
        value={readKey}
        onChange={(e) => setReadKey(e.target.value)}
        placeholder="alk_read_..."
      />
      <label>Write API Key (for Demo tab)</label>
      <input
        type="password"
        value={writeKey}
        onChange={(e) => setWriteKey(e.target.value)}
        placeholder="alk_live_..."
      />
      <label>Admin API Key (for DB tamper demo)</label>
      <input
        type="password"
        value={adminKey}
        onChange={(e) => setAdminKey(e.target.value)}
        placeholder="alk_admin_..."
      />
      <button
        onClick={() => {
          setApiUrl(apiUrl);
          setApiKey(readKey);
          if (writeKey) saveWriteKey(writeKey);
          if (adminKey) saveAdminKey(adminKey);
          onLogin();
        }}
      >
        Connect
      </button>
    </div>
  );
}

export default function App() {
  const [loggedIn, setLoggedIn] = useState(!!getApiKey());
  const [stream, setStream] = useState("default");
  const [actionFilter, setActionFilter] = useState("");
  const [tab, setTab] = useState<"events" | "demo" | "keys">("demo");

  const { data: streams } = useQuery({
    queryKey: ["streams"],
    queryFn: listStreams,
    enabled: loggedIn,
  });

  const { data: events, isLoading } = useQuery({
    queryKey: ["events", stream, actionFilter],
    queryFn: () =>
      listEvents({
        stream,
        ...(actionFilter ? { action: actionFilter } : {}),
        limit: "100",
      }),
    enabled: loggedIn && tab === "events",
  });

  const { data: usage } = useQuery({
    queryKey: ["usage"],
    queryFn: getUsage,
    enabled: loggedIn,
  });

  if (!loggedIn) {
    return <Login onLogin={() => setLoggedIn(true)} />;
  }

  return (
    <div className="app">
      <header>
        <h1>Audit Log Console</h1>
        <div>
          {usage && (
            <span style={{ marginRight: "1rem", fontSize: "0.875rem" }}>
              {usage.events_today}/{usage.max_events_per_day} events today
            </span>
          )}
          <button
            className="secondary"
            onClick={() => {
              clearApiKey();
              setLoggedIn(false);
            }}
          >
            Logout
          </button>
        </div>
      </header>

      <div className="filters">
        <button className={tab === "demo" ? "" : "secondary"} onClick={() => setTab("demo")}>
          Demo
        </button>
        <button className={tab === "events" ? "" : "secondary"} onClick={() => setTab("events")}>
          Events
        </button>
        <button className={tab === "keys" ? "" : "secondary"} onClick={() => setTab("keys")}>
          Keys
        </button>
      </div>

      {tab === "keys" && <KeyManagement />}
      {tab === "demo" && <Demo stream={stream} />}
      {tab === "events" && (
        <>
          <VerifyPanel stream={stream} />
          <div className="card">
            <div className="filters">
              <select value={stream} onChange={(e) => setStream(e.target.value)}>
                {(streams || [{ name: "default" }]).map((s: { name: string }) => (
                  <option key={s.name} value={s.name}>
                    {s.name}
                  </option>
                ))}
              </select>
              <input
                placeholder="Filter by action"
                value={actionFilter}
                onChange={(e) => setActionFilter(e.target.value)}
              />
            </div>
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
                      <td>{e.actor?.id || e.actor?.type || "—"}</td>
                      <td style={{ fontFamily: "monospace", fontSize: "0.75rem" }}>
                        {e.entry_hash?.slice(0, 16)}…
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </div>
  );
}
