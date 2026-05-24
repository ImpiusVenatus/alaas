import { useQuery } from "@tanstack/react-query";
import { listKeys, revokeKey } from "./api";

export default function KeyManagement() {
  const { data: keys, refetch } = useQuery({ queryKey: ["keys"], queryFn: listKeys });

  return (
    <div className="card">
      <h3>API Keys</h3>
      <p className="demo-hint">Requires admin key. Log out and add your admin key to manage keys.</p>
      <table>
        <thead>
          <tr>
            <th>Prefix</th>
            <th>Scopes</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {(keys || []).map((k: { id: string; prefix: string; scopes: string[]; revoked_at: string | null }) => (
            <tr key={k.id}>
              <td>{k.prefix}</td>
              <td>{k.scopes.join(", ")}</td>
              <td>{k.revoked_at ? "Revoked" : "Active"}</td>
              <td>
                {!k.revoked_at && (
                  <button
                    className="secondary"
                    onClick={async () => {
                      await revokeKey(k.id);
                      refetch();
                    }}
                  >
                    Revoke
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
