import { useEffect, useState } from "react";
import { Download, Trash2 } from "lucide-react";
import { api } from "../services/api";
import { useAppStore } from "../stores/useAppStore";

export function HistoryPage() {
  const { telemetry } = useAppStore();
  const [logs, setLogs] = useState<Array<{ id: string; task_id: string | null; event_type: string; message: string; created_at: number }>>([]);
  const [search, setSearch] = useState("");

  const load = () => api.historyLogs().then(setLogs).catch(() => {});
  useEffect(() => { load(); }, []);

  const filtered = logs.filter(
    (l) =>
      l.message.toLowerCase().includes(search.toLowerCase()) ||
      l.event_type.toLowerCase().includes(search.toLowerCase())
  );

  const exportLogs = () => {
    const blob = new Blob([JSON.stringify(filtered, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "ai-windows-history.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="stack">
      <div className="between">
        <div>
          <h2 style={{ margin: 0 }}>Activity History & Telemetry</h2>
          <div className="muted">
            Capture {telemetry?.capture_ms ?? 0}ms · Inference {telemetry?.inference_ms ?? 0}ms · Safety{" "}
            {telemetry?.safety_ms ?? 0}ms · Dispatch {telemetry?.dispatch_ms ?? 0}ms
          </div>
        </div>
        <div className="row">
          <button className="btn" onClick={exportLogs}>
            <Download size={14} /> Export JSON
          </button>
          <button
            className="btn btn-danger"
            onClick={async () => {
              await api.clearHistory();
              load();
            }}
          >
            <Trash2 size={14} /> Clear History
          </button>
        </div>
      </div>

      <input
        className="input"
        placeholder="Search audit logs and execution events..."
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />

      <div className="card stack">
        {filtered.length === 0 ? (
          <div className="muted">No matching log entries.</div>
        ) : (
          filtered.map((l) => (
            <div key={l.id} className="between" style={{ padding: "8px 0", borderBottom: "1px solid var(--border-color)" }}>
              <div>
                <span className="badge" style={{ marginRight: 8 }}>
                  {l.event_type}
                </span>
                <span style={{ fontSize: 13.5 }}>{l.message}</span>
              </div>
              <span className="muted">{new Date(l.created_at * 1000).toLocaleTimeString()}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
