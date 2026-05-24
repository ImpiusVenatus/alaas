import { useState } from "react";
import { formatVerifyResult, verifyStreamExport } from "./verify";

interface VerifyPanelProps {
  stream: string;
  exportOverride?: { events: unknown[]; seals: unknown[] };
  buttonLabel?: string;
}

export default function VerifyPanel({
  stream,
  exportOverride,
  buttonLabel = "Verify Chain",
}: VerifyPanelProps) {
  const [result, setResult] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function verify() {
    setLoading(true);
    setResult(null);
    try {
      const verification = await verifyStreamExport(stream, exportOverride);
      setResult(formatVerifyResult(verification));
    } catch (e) {
      setResult(`Error: ${e instanceof Error ? e.message : String(e)}`);
    }
    setLoading(false);
  }

  return (
    <div>
      <button onClick={verify} disabled={loading}>
        {loading ? "Verifying..." : buttonLabel}
      </button>
      {result && (
        <p className={result.startsWith("OK") ? "ok" : "fail"}>{result}</p>
      )}
    </div>
  );
}
