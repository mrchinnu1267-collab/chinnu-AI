import { useState } from "react";
import { Play, Workflow } from "lucide-react";
import { useAppStore } from "../stores/useAppStore";

const TEMPLATES = [
  { title: "Open Notepad & Inspect", instruction: "Open Notepad" },
  { title: "Scroll Active Window Down", instruction: "Scroll down" },
  { title: "Next Browser Tab", instruction: "Next tab" },
  { title: "Open Calculator", instruction: "Open Calculator" },
];

export function AutomationPage() {
  const { sendInstruction, mode, busy } = useAppStore();
  const [workflowText, setWorkflowText] = useState("");

  const runWorkflow = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!workflowText.trim()) return;
    await sendInstruction(workflowText);
    setWorkflowText("");
  };

  return (
    <div className="stack">
      <div>
        <h2 style={{ margin: 0 }}>Automation Studio</h2>
        <div className="muted">Create and preview natural-language Windows workflows ({mode.toUpperCase()} mode)</div>
      </div>

      <form className="card stack" onSubmit={runWorkflow}>
        <div style={{ fontWeight: 600 }}>New Natural-Language Automation</div>
        <textarea
          className="input"
          rows={3}
          placeholder="Describe the Windows workflow step-by-step..."
          value={workflowText}
          onChange={(e) => setWorkflowText(e.target.value)}
        />
        <div className="row">
          <button className="btn btn-primary" type="submit" disabled={busy}>
            <Play size={15} /> Run Workflow
          </button>
        </div>
      </form>

      <div className="card stack">
        <div style={{ fontWeight: 600 }}>Safe Task Templates</div>
        <div className="grid-2">
          {TEMPLATES.map((tpl) => (
            <div key={tpl.title} className="card between" style={{ padding: 12 }}>
              <div className="row">
                <Workflow size={16} color="var(--accent)" />
                <div>
                  <div style={{ fontWeight: 600, fontSize: 13.5 }}>{tpl.title}</div>
                  <div className="muted">{tpl.instruction}</div>
                </div>
              </div>
              <button className="btn" onClick={() => sendInstruction(tpl.instruction)} disabled={busy}>
                Run
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
