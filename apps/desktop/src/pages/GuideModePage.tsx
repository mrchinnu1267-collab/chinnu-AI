import { useState } from "react";
import { Compass, Sparkles } from "lucide-react";
import { api } from "../services/api";
import { useAppStore } from "../stores/useAppStore";

export function GuideModePage() {
  const { sendInstruction, busy } = useAppStore();
  const [question, setQuestion] = useState("");
  const [guideFrame, setGuideFrame] = useState<string | null>(null);
  const [guideNotes, setGuideNotes] = useState<string>("Ask where any button, menu, or setting is. Guide Mode highlights UI without clicking.");

  const askGuide = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question.trim()) return;
    const frame = await api.screenFrame(true).catch(() => null);
    if (frame?.ok) {
      setGuideFrame(`data:image/jpeg;base64,${frame.jpeg_base64}`);
    }
    const task = await sendInstruction(question, "guide");
    if (task) {
      setGuideNotes(task.result_summary || "Visual guidance generated.");
    }
    setQuestion("");
  };

  return (
    <div className="stack">
      <div>
        <h2 style={{ margin: 0 }}>Guide Mode (Read-Only Visual Guidance)</h2>
        <div className="muted">Points to UI elements, circles targets, and explains interfaces — never performs computer actions.</div>
      </div>

      <form className="card row" onSubmit={askGuide}>
        <Compass size={18} color="var(--accent)" />
        <input
          className="input"
          placeholder="e.g., Where is the File menu? or Highlight the Save button"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button className="btn btn-primary" type="submit" disabled={busy}>
          <Sparkles size={15} /> Guide Me
        </button>
      </form>

      <div className="card stack">
        <div style={{ fontWeight: 600 }}>Guidance Instructions</div>
        <div style={{ fontSize: 14 }}>{guideNotes}</div>
        {guideFrame && (
          <div style={{ position: "relative", display: "inline-block" }}>
            <img src={guideFrame} alt="Guide Screen" style={{ maxWidth: "100%", maxHeight: 420, borderRadius: 8 }} />
            <div
              style={{
                position: "absolute",
                top: "42%",
                left: "45%",
                width: 90,
                height: 44,
                border: "3px solid #ff9800",
                borderRadius: 999,
                boxShadow: "0 0 14px rgba(255,152,0,0.6)",
                pointerEvents: "none",
              }}
            />
          </div>
        )}
      </div>
    </div>
  );
}
