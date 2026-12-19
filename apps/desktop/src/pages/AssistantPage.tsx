import { useEffect, useRef, useState } from "react";
import { Check, Mic, MicOff, Send, Trash2, Volume2, X } from "lucide-react";
import { api } from "../services/api";
import { useAppStore } from "../stores/useAppStore";

export function AssistantPage() {
  const { messages, busy, mode, pendingConfirms, sendInstruction, resolveConfirm, clearMessages } = useAppStore();
  const [input, setInput] = useState("");
  const [pttActive, setPttActive] = useState(true);
  const recRef = useRef<{ stop: () => void } | null>(null);

  useEffect(() => {
    let mounted = true;
    const sync = async () => {
      try {
        const vs = await api.voiceStatus();
        if (!vs.is_listening) {
          await api.startWake();
        }
        if (mounted) setPttActive(true);
      } catch {
        // backend offline
      }
    };
    sync();
    const timer = setInterval(async () => {
      try {
        const vs = await api.voiceStatus();
        if (mounted) setPttActive(Boolean(vs.is_listening));
      } catch {
        // ignore
      }
    }, 1000);
    return () => {
      mounted = false;
      clearInterval(timer);
    };
  }, []);

  const toggleVoiceInput = async () => {
    if (pttActive) {
      recRef.current?.stop();
      await api.stopWake().catch(() => {});
      setPttActive(false);
      return;
    }
    // Use centralized backend wake/voice listener so voice input never double-triggers
    const res = await api.startWake().catch(() => ({ ok: false, is_listening: false }));
    setPttActive(Boolean(res.is_listening));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || busy) return;
    const txt = input;
    setInput("");
    await sendInstruction(txt);
  };

  return (
    <div className="stack" style={{ height: "100%" }}>
      <div className="between">
        <div>
          <h2 style={{ margin: 0 }}>AI Assistant</h2>
          <div className="muted">Conversational computer control in {mode.toUpperCase()} mode</div>
        </div>
        <div className="row">
          <button
            className={`btn ${pttActive ? "btn-danger" : ""}`}
            onClick={toggleVoiceInput}
            title="Toggle Voice Command Recognition"
          >
            {pttActive ? <Mic size={15} /> : <MicOff size={15} />}
            {pttActive ? "Push-to-Talk: Always ON" : "Push-to-Talk: Paused"}
          </button>
          <button className="btn" onClick={clearMessages}>
            <Trash2 size={15} /> Clear
          </button>
        </div>
      </div>

      {pendingConfirms.length > 0 && (
        <div
          className="card"
          role="alertdialog"
          aria-labelledby="guardian-card-title"
          aria-live="assertive"
          style={{ borderColor: "var(--warning)", background: "rgba(202, 80, 16, 0.08)" }}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              pendingConfirms.forEach((c) => void resolveConfirm(c.step_id, false));
            }
          }}
        >
          <div id="guardian-card-title" style={{ fontWeight: 700, marginBottom: 8 }}>
            Action Confirmation Required
          </div>
          {pendingConfirms.map((c) => (
            <div key={c.step_id} className="between" style={{ padding: "6px 0" }}>
              <div>
                <div style={{ fontWeight: 600 }}>{String(c.command.action)}</div>
                <div className="muted">{c.reason}</div>
              </div>
              <div className="row">
                <button
                  className="btn btn-primary"
                  aria-label={`Approve ${String(c.command.action)}: ${c.reason}`}
                  onClick={() => resolveConfirm(c.step_id, true)}
                >
                  <Check size={14} /> Approve
                </button>
                <button
                  className="btn btn-danger"
                  aria-label={`Deny ${String(c.command.action)}: ${c.reason}`}
                  onClick={() => resolveConfirm(c.step_id, false)}
                >
                  <X size={14} /> Deny
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="card stack" style={{ flex: 1, overflowY: "auto", minHeight: 360 }}>
        {messages.map((m) => (
          <div
            key={m.id}
            style={{
              alignSelf: m.role === "user" ? "flex-end" : "flex-start",
              maxWidth: "82%",
              background: m.role === "user" ? "var(--accent)" : "var(--bg-subtle)",
              color: m.role === "user" ? "#fff" : "var(--text-primary)",
              padding: "10px 14px",
              borderRadius: 12,
            }}
          >
            <div style={{ fontSize: 13.5, whiteSpace: "pre-wrap" }}>{m.content}</div>
            {m.role === "assistant" && (
              <div className="row" style={{ marginTop: 6 }}>
                <button
                  className="btn"
                  style={{ padding: "3px 8px", fontSize: 11 }}
                  onClick={() => api.speak(m.content)}
                >
                  <Volume2 size={12} /> Speak
                </button>
                {m.task && <span className="badge">{m.task.status}</span>}
              </div>
            )}
          </div>
        ))}
      </div>

      <form className="row" onSubmit={handleSubmit}>
        <input
          className="input"
          placeholder="Ask AI WINDOWS to observe, guide, or act on your Windows desktop..."
          value={input}
          onChange={(e) => setInput(e.target.value)}
        />
        <button className="btn btn-primary" type="submit" disabled={busy}>
          <Send size={15} /> Send
        </button>
      </form>
    </div>
  );
}
