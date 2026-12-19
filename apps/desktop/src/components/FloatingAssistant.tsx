import { useEffect, useState } from "react";
import { motion, AnimatePresence, useReducedMotion } from "framer-motion";
import { Maximize2, Mic, MicOff, Minimize2, Send, Square } from "lucide-react";
import { api } from "../services/api";
import { useAppStore } from "../stores/useAppStore";
import { VoiceOrb, type VoiceOrbState } from "./VoiceOrb";

export function FloatingAssistant() {
  const { mode, busy, sendInstruction, triggerEmergencyStop, health } = useAppStore();
  const prefersReducedMotion = useReducedMotion();
  const [expanded, setExpanded] = useState(false);
  const [listening, setListening] = useState(true);
  const [voiceState, setVoiceState] = useState<VoiceOrbState>("idle");
  const [audioLevel, setAudioLevel] = useState(0);
  const [lastHeard, setLastHeard] = useState("");
  const [lastResponse, setLastResponse] = useState("");
  const [quickInput, setQuickInput] = useState("");

  useEffect(() => {
    const t = setInterval(async () => {
      try {
        const vs = await api.voiceStatus();
        setListening(vs.is_listening);
        setVoiceState(vs.state || "idle");
        setAudioLevel(vs.audio_level || 0);
        if (vs.last_heard) setLastHeard(vs.last_heard);
        if (vs.last_response) setLastResponse(vs.last_response);
      } catch {
        // backend offline
      }
    }, 400);
    return () => clearInterval(t);
  }, []);

  const toggleMic = async () => {
    if (listening) {
      await api.stopWake().catch(() => {});
      setListening(false);
    } else {
      const r = await api.startWake().catch(() => ({ ok: false, is_listening: false }));
      setListening(Boolean(r.is_listening));
    }
  };

  const handleQuickSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!quickInput.trim() || busy) return;
    const text = quickInput;
    setQuickInput("");
    await sendInstruction(text);
  };

  return (
    <motion.div
      drag
      dragMomentum={false}
      role="region"
      aria-label="Chinnu capsule"
      tabIndex={0}
      className="floating-assistant"
      initial={prefersReducedMotion ? { opacity: 0 } : { opacity: 0, y: 24, scale: 0.95 }}
      animate={prefersReducedMotion ? { opacity: 1 } : { opacity: 1, y: 0, scale: 1 }}
      transition={prefersReducedMotion ? { duration: 0.15 } : { type: "spring", stiffness: 320, damping: 26 }}
      style={{ width: expanded ? 370 : "auto", padding: expanded ? 14 : "8px 14px" }}
    >
      <div className="between" style={{ gap: 10 }}>
        <div className="row" style={{ gap: 8, cursor: "grab" }}>
          <VoiceOrb state={busy ? "thinking" : voiceState} audioLevel={audioLevel} size="sm" />
          <span style={{ fontWeight: 700, fontSize: 13 }}>Chinnu</span>
          <span className="badge" style={{ fontSize: 10.5, padding: "2px 7px" }}>
            {mode.toUpperCase()}
          </span>
        </div>

        <div className="row" style={{ gap: 6 }}>
          <button
            className={`btn ${listening ? "btn-primary" : ""}`}
            style={{ padding: "5px 9px" }}
            onClick={toggleMic}
            aria-label="Toggle Hey Chinnu Wake Listener"
            aria-pressed={listening}
            title="Toggle Hey Chinnu Wake Listener"
          >
            {listening ? <Mic size={13} /> : <MicOff size={13} />}
          </button>
          <button
            className="btn btn-danger"
            style={{ padding: "5px 9px" }}
            onClick={triggerEmergencyStop}
            aria-label="Stop"
            title="Emergency Stop"
          >
            <Square size={12} />
          </button>
          <button
            className="btn"
            style={{ padding: "5px 9px" }}
            onClick={() => setExpanded((v) => !v)}
            aria-label={expanded ? "Collapse Assistant" : "Expand Assistant"}
            aria-expanded={expanded}
            title={expanded ? "Compact Mode" : "Expand Assistant"}
          >
            {expanded ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </button>
        </div>
      </div>

      <AnimatePresence>
        {expanded && (
          <motion.form
            onSubmit={handleQuickSend}
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            className="stack"
            style={{ marginTop: 10, overflow: "hidden" }}
          >
            <div style={{ display: "flex", justifyContent: "center", padding: "4px 0" }}>
              <VoiceOrb state={busy ? "thinking" : voiceState} audioLevel={audioLevel} size="lg" />
            </div>
            <div className="muted" style={{ fontSize: 12, textAlign: "center" }}>
              {health?.ok
                ? lastResponse || (listening ? 'Say "Hey Chinnu" or type a command' : "Wake listener paused")
                : "Backend offline"}
            </div>
            {lastHeard && (
              <div className="muted" style={{ fontSize: 11, textAlign: "center" }}>
                Heard: "{lastHeard}"
              </div>
            )}
            <div className="row">
              <input
                className="input"
                placeholder="Ask Chinnu anything..."
                value={quickInput}
                onChange={(e) => setQuickInput(e.target.value)}
              />
              <button className="btn btn-primary" type="submit" disabled={busy}>
                <Send size={13} />
              </button>
            </div>
          </motion.form>
        )}
      </AnimatePresence>
    </motion.div>
  );
}
