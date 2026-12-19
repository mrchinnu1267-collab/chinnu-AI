import { useEffect, useState } from "react";
import { Copy, Plug, ShieldCheck } from "lucide-react";
import { api } from "../services/api";

export function McpPage() {
  const [info, setInfo] = useState<{ endpoint: string; token: string; loopback_only: boolean } | null>(null);
  const [tools, setTools] = useState<string[]>([]);

  useEffect(() => {
    api.mcpInfo().then(async (d) => {
      setInfo(d);
      const res = await fetch(`${d.endpoint}/tools`, {
        headers: { Authorization: `Bearer ${d.token}` },
      });
      if (res.ok) {
        const j = await res.json();
        setTools(j.tools || []);
      }
    }).catch(() => {});
  }, []);

  return (
    <div className="stack">
      <div>
        <h2 style={{ margin: 0 }}>MCP Connections</h2>
        <div className="muted">Authenticated loopback-only Model Context Protocol server for external AI clients</div>
      </div>

      <div className="card stack">
        <div className="row">
          <Plug size={18} color="var(--accent)" />
          <div style={{ fontWeight: 600 }}>Local MCP Endpoint</div>
          <span className="badge badge-ok">
            <ShieldCheck size={13} /> Loopback Only
          </span>
        </div>
        <div className="muted">Endpoint: <code>{info?.endpoint || "http://127.0.0.1:8765/mcp"}</code></div>
        <div className="row">
          <input className="input" readOnly value={info?.token || ""} type="password" />
          <button
            className="btn"
            onClick={() => info?.token && navigator.clipboard.writeText(info.token)}
          >
            <Copy size={14} /> Copy Token
          </button>
        </div>
      </div>

      <div className="card stack">
        <div style={{ fontWeight: 600 }}>Exposed MCP Tools (Safety-Gated)</div>
        <div className="row" style={{ flexWrap: "wrap" }}>
          {tools.map((t) => (
            <span key={t} className="badge">
              {t}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
