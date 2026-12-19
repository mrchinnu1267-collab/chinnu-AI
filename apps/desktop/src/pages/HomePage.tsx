import { useState } from "react";
import { Activity, Cpu, Mic, Monitor, Pause, Play, Send, ShieldAlert, Square } from "lucide-react";
import { useAppStore } from "../stores/useAppStore";

export function HomePage() {
  const { health, mode, tasks, telemetry, models, sendInstruction, triggerEmergencyStop, clearEmergencyStop, busy } =
    useAppStore();
  const [quickCmd, setQuickCmd] = useState("");
  const [paused, setPaused] = useState(false);

  const plannerModel = models.find((m) => m.role === "planner");

  const handleRun = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!quickCmd.trim()) return;
    const cmd = quickCmd;
    setQuickCmd("");
    await sendInstruction(cmd);
  };

  return (
    <div className="stack">
      <div className="between">
        <div>
          <h2 style={{ margin: 0 }}>AI WINDOWS Dashboard</h2>
          <div className="muted">Your Windows. Your AI. Your Control.</div>
        </div>
        <div className="row">
          <button className="btn" onClick={() => setPaused((p) => !p)}>
            {paused ? <Play size={15} /> : <Pause size={15} />}
            {paused ? "Resume Agent" : "Pause Agent"}
          </button>
          {health?.emergency_stopped ? (
            <button className="btn btn-primary" onClick={clearEmergencyStop}>
              <Play size={15} /> Clear Emergency Stop
            </button>
          ) : (
            <button className="btn btn-danger" onClick={triggerEmergencyStop}>
              <Square size={15} /> Emergency Stop
            </button>
          )}
        </div>
      </div>

      <div className="grid-4">
        <div className="card">
          <div className="between">
            <span className="muted">Backend & Agent</span>
            <Activity size={16} color="var(--accent)" />
          </div>
          <div style={{ fontSize: 20, fontWeight: 700, marginTop: 8 }}>
            {health?.ok ? (paused ? "Paused" : "Connected") : "Offline"}
          </div>
          <div className="muted" style={{ marginTop: 4 }}>
            Mode: <strong>{mode.toUpperCase()}</strong>
          </div>
        </div>

        <div className="card">
          <div className="between">
            <span className="muted">Active Planner Model</span>
            <Cpu size={16} color="var(--accent)" />
          </div>
          <div style={{ fontSize: 17, fontWeight: 700, marginTop: 8 }}>
            {plannerModel ? `${plannerModel.provider_id}:${plannerModel.model_name}` : "local:fallback"}
          </div>
          <div className="muted" style={{ marginTop: 4 }}>
            CPU {health?.cpu_percent ?? 0}% · RAM {health?.memory_percent ?? 0}%
          </div>
        </div>

        <div className="card">
          <div className="between">
            <span className="muted">Screen & Voice</span>
            <Monitor size={16} color="var(--accent)" />
          </div>
          <div style={{ fontSize: 17, fontWeight: 700, marginTop: 8 }}>Screen Ready</div>
          <div className="muted row" style={{ marginTop: 4 }}>
            <Mic size={13} /> Push-to-Talk & SAPI Ready
          </div>
        </div>

        <div className="card">
          <div className="between">
            <span className="muted">Task Statistics</span>
            <ShieldAlert size={16} color="var(--accent)" />
          </div>
          <div style={{ fontSize: 20, fontWeight: 700, marginTop: 8 }}>
            {telemetry?.tasks_completed ?? 0} / {telemetry?.tasks_total ?? 0}
          </div>
          <div className="muted" style={{ marginTop: 4 }}>
            Completed · {telemetry?.tasks_failed ?? 0} Failed/Cancelled
          </div>
        </div>
      </div>

      <form className="card stack" onSubmit={handleRun}>
        <div style={{ fontWeight: 600 }}>Quick Command</div>
        <div className="row">
          <input
            className="input"
            placeholder="e.g., Open Notepad, Scroll down, or ask AI WINDOWS to inspect the active window..."
            value={quickCmd}
            onChange={(e) => setQuickCmd(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={busy}>
            <Send size={15} /> {busy ? "Running..." : "Execute"}
          </button>
        </div>
      </form>

      <div className="card stack">
        <div style={{ fontWeight: 600 }}>Recent Tasks</div>
        {tasks.length === 0 ? (
          <div className="muted">No tasks executed yet.</div>
        ) : (
          tasks.slice(0, 6).map((t) => (
            <div key={t.id} className="between" style={{ padding: "8px 0", borderBottom: "1px solid var(--border-color)" }}>
              <div>
                <div style={{ fontWeight: 600, fontSize: 13.5 }}>{t.instruction}</div>
                <div className="muted">{t.result_summary || t.error || "Pending"}</div>
              </div>
              <div className="row">
                <span className="badge">{t.mode}</span>
                <span className={`badge ${t.status === "completed" ? "badge-ok" : t.status === "failed" ? "badge-err" : "badge-warn"}`}>
                  {t.status}
                </span>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
