import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { useAppStore } from "../stores/useAppStore";

export function TasksPage() {
  const { tasks, sendInstruction } = useAppStore();
  const [filter, setFilter] = useState<string>("all");

  const filtered = filter === "all" ? tasks : tasks.filter((t) => t.status === filter);

  return (
    <div className="stack">
      <div className="between">
        <div>
          <h2 style={{ margin: 0 }}>Task Manager</h2>
          <div className="muted">Persisted local SQLite task queue and execution summaries</div>
        </div>
        <div className="row">
          {["all", "pending", "active", "completed", "failed", "cancelled"].map((s) => (
            <button key={s} className={`btn ${filter === s ? "btn-primary" : ""}`} onClick={() => setFilter(s)}>
              {s}
            </button>
          ))}
        </div>
      </div>

      <div className="card stack">
        {filtered.length === 0 ? (
          <div className="muted">No tasks match filter '{filter}'.</div>
        ) : (
          filtered.map((t) => (
            <div key={t.id} className="between" style={{ padding: "10px 0", borderBottom: "1px solid var(--border-color)" }}>
              <div>
                <div style={{ fontWeight: 600 }}>{t.instruction}</div>
                <div className="muted">
                  ID: {t.id} · Mode: {t.mode} · {new Date(t.created_at * 1000).toLocaleString()}
                </div>
                <div style={{ fontSize: 13, marginTop: 4 }}>{t.result_summary || t.error}</div>
              </div>
              <div className="row">
                <span className={`badge ${t.status === "completed" ? "badge-ok" : t.status === "failed" ? "badge-err" : "badge-warn"}`}>
                  {t.status}
                </span>
                <button className="btn" onClick={() => sendInstruction(t.instruction, t.mode)}>
                  <RotateCcw size={14} /> Retry
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
