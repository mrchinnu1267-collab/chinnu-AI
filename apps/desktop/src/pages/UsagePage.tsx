import { Activity, Cpu, Gauge, Server } from "lucide-react";
import { useAppStore } from "../stores/useAppStore";

export function UsagePage() {
  const { health, telemetry, models } = useAppStore();
  const planner = models.find((m) => m.role === "planner");

  return (
    <div className="stack">
      <div>
        <h2 style={{ margin: 0 }}>Usage & Performance Monitor</h2>
        <div className="muted">Real-time system resources, task counts, and pipeline latencies</div>
      </div>

      <div className="grid-4">
        <div className="card">
          <div className="between">
            <span className="muted">Active Model</span>
            <Server size={16} color="var(--accent)" />
          </div>
          <div style={{ fontSize: 16, fontWeight: 700, marginTop: 8 }}>
            {planner ? `${planner.provider_id}:${planner.model_name}` : "local:fallback"}
          </div>
          <div className="muted" style={{ marginTop: 4 }}>
            Backend: {health?.ok ? "Connected" : "Offline"}
          </div>
        </div>

        <div className="card">
          <div className="between">
            <span className="muted">Total Requests / Tasks</span>
            <Activity size={16} color="var(--accent)" />
          </div>
          <div style={{ fontSize: 22, fontWeight: 700, marginTop: 8 }}>{telemetry?.tasks_total ?? 0}</div>
          <div className="muted" style={{ marginTop: 4 }}>
            {telemetry?.tasks_completed ?? 0} Completed · {telemetry?.tasks_failed ?? 0} Failed
          </div>
        </div>

        <div className="card">
          <div className="between">
            <span className="muted">System Resources</span>
            <Cpu size={16} color="var(--accent)" />
          </div>
          <div style={{ fontSize: 20, fontWeight: 700, marginTop: 8 }}>
            CPU {health?.cpu_percent ?? 0}%
          </div>
          <div className="muted" style={{ marginTop: 4 }}>
            RAM {health?.memory_percent ?? 0}%
          </div>
        </div>

        <div className="card">
          <div className="between">
            <span className="muted">Total Pipeline Latency</span>
            <Gauge size={16} color="var(--accent)" />
          </div>
          <div style={{ fontSize: 22, fontWeight: 700, marginTop: 8 }}>
            {telemetry?.total_ms ?? 0} ms
          </div>
          <div className="muted" style={{ marginTop: 4 }}>
            Last executed task
          </div>
        </div>
      </div>

      <div className="card stack">
        <div style={{ fontWeight: 600 }}>Stage Breakdown (Latest Execution)</div>
        <div className="grid-4">
          <div className="badge" style={{ justifyContent: "space-between", padding: "10px 14px" }}>
            <span>Screen Capture</span>
            <strong>{telemetry?.capture_ms ?? 0} ms</strong>
          </div>
          <div className="badge" style={{ justifyContent: "space-between", padding: "10px 14px" }}>
            <span>AI Inference</span>
            <strong>{telemetry?.inference_ms ?? 0} ms</strong>
          </div>
          <div className="badge" style={{ justifyContent: "space-between", padding: "10px 14px" }}>
            <span>Safety Gate</span>
            <strong>{telemetry?.safety_ms ?? 0} ms</strong>
          </div>
          <div className="badge" style={{ justifyContent: "space-between", padding: "10px 14px" }}>
            <span>Action Dispatch</span>
            <strong>{telemetry?.dispatch_ms ?? 0} ms</strong>
          </div>
        </div>
      </div>
    </div>
  );
}
