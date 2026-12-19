import { useState } from "react";
import { CheckCircle2, Key, RefreshCw, XCircle } from "lucide-react";
import { api, tauriInvoke } from "../services/api";
import { useAppStore } from "../stores/useAppStore";

export function ModelsPage() {
  const { providers, models, refreshAll } = useAppStore();
  const [testResults, setTestResults] = useState<Record<string, { ok: boolean; message: string; models: string[] }>>({});
  const [keyInputs, setKeyInputs] = useState<Record<string, string>>({});

  const testProvider = async (id: string) => {
    const res = await api.testProvider(id);
    setTestResults((prev) => ({ ...prev, [id]: res }));
  };

  const saveSecret = async (providerId: string) => {
    const secret = keyInputs[providerId];
    if (!secret?.trim()) return;
    await tauriInvoke("native_store_secret", { provider: providerId, secret: secret.trim() });
    setKeyInputs((prev) => ({ ...prev, [providerId]: "" }));
    await refreshAll();
  };

  const updateRoleModel = async (role: string, provider_id: string, model_name: string) => {
    await api.setModel({ role, provider_id, model_name, temperature: 0.2, max_requests_per_min: 60 });
    await refreshAll();
  };

  return (
    <div className="stack">
      <div>
        <h2 style={{ margin: 0 }}>AI Models & Free Providers</h2>
        <div className="muted">
          Use 100% free local models (Ollama, LM Studio, vLLM) or free-tier cloud keys (Google Gemini AI Studio, OpenRouter `:free`) stored in Windows Credential Manager
        </div>
      </div>

      <div className="card stack">
        <div style={{ fontWeight: 600 }}>Role Assignments</div>
        <div className="grid-2">
          {models.map((m) => (
            <div key={m.role} className="between" style={{ padding: 10, background: "var(--bg-subtle)", borderRadius: 8 }}>
              <div>
                <div style={{ fontWeight: 600, textTransform: "capitalize" }}>{m.role} Model</div>
                <div className="muted">
                  {m.provider_id} : {m.model_name}
                </div>
              </div>
              <button
                className="btn"
                onClick={() => {
                  const next = prompt(`Enter model name for ${m.role} (${m.provider_id}):`, m.model_name);
                  if (next) updateRoleModel(m.role, m.provider_id, next);
                }}
              >
                Change
              </button>
            </div>
          ))}
        </div>
      </div>

      <div className="grid-2">
        {providers.map((p) => {
          const tr = testResults[p.id];
          return (
            <div key={p.id} className="card stack">
              <div className="between">
                <div>
                  <div style={{ fontWeight: 700 }}>{p.name}</div>
                  <div className="muted">{p.base_url}</div>
                </div>
                <span className={`badge ${p.is_local ? "badge-ok" : ""}`}>{p.is_local ? "Local" : "Cloud"}</span>
              </div>

              {!p.is_local && (
                <div className="row">
                  <input
                    className="input"
                    type="password"
                    placeholder="Store API key in Windows Credential Manager..."
                    value={keyInputs[p.id] || ""}
                    onChange={(e) => setKeyInputs((prev) => ({ ...prev, [p.id]: e.target.value }))}
                  />
                  <button className="btn" onClick={() => saveSecret(p.id)}>
                    <Key size={14} /> Save
                  </button>
                </div>
              )}

              <div className="between">
                <button className="btn" onClick={() => testProvider(p.id)}>
                  <RefreshCw size={14} /> Test Connection
                </button>
                {tr && (
                  <span className={`badge ${tr.ok ? "badge-ok" : "badge-err"}`}>
                    {tr.ok ? <CheckCircle2 size={13} /> : <XCircle size={13} />} {tr.message}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
