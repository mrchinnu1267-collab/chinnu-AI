import { useEffect, useState } from "react";
import { Eye, EyeOff, Pause, Play, RefreshCw } from "lucide-react";
import { api, tauriInvoke } from "../services/api";

export function LiveScreenPage() {
  const [frameSrc, setFrameSrc] = useState<string | null>(null);
  const [meta, setMeta] = useState({ width: 0, height: 0, seq: 0, diff_score: 0, paused: false });
  const [privateMode, setPrivateMode] = useState(false);
  const [uiaElements, setUiaElements] = useState<Array<{ id: number; name: string; control_type: string; x: number; y: number }>>([]);

  const refreshFrame = async () => {
    try {
      const res = await api.screenFrame(true);
      if (res.ok) {
        setFrameSrc(`data:image/jpeg;base64,${res.jpeg_base64}`);
        setMeta({ width: res.width, height: res.height, seq: res.seq, diff_score: res.diff_score, paused: res.paused });
      }
    } catch {
      // ignore when backend offline
    }
  };

  const inspectUia = async () => {
    const els = await tauriInvoke<Array<{ id: number; name: string; control_type: string; x: number; y: number }>>(
      "native_inspect_uia",
      { maxElements: 30 }
    );
    if (els) setUiaElements(els);
  };

  useEffect(() => {
    refreshFrame();
  }, []);

  const togglePause = async () => {
    const next = !meta.paused;
    await api.pauseScreen(next);
    setMeta((m) => ({ ...m, paused: next }));
  };

  const togglePrivate = async () => {
    const next = !privateMode;
    setPrivateMode(next);
    await api.setSetting("private_mode", String(next));
  };

  return (
    <div className="stack">
      <div className="between">
        <div>
          <h2 style={{ margin: 0 }}>Live Screen Observation</h2>
          <div className="muted">
            Frame #{meta.seq} · {meta.width}x{meta.height} · Visual Diff {(meta.diff_score * 100).toFixed(1)}%
          </div>
        </div>
        <div className="row">
          <button className="btn" onClick={togglePrivate}>
            {privateMode ? <EyeOff size={15} /> : <Eye size={15} />}
            {privateMode ? "Private Mode ON" : "Private Mode OFF"}
          </button>
          <button className="btn" onClick={togglePause}>
            {meta.paused ? <Play size={15} /> : <Pause size={15} />}
            {meta.paused ? "Resume Capture" : "Pause Capture"}
          </button>
          <button className="btn" onClick={inspectUia}>
            Inspect UIA Tree
          </button>
          <button className="btn btn-primary" onClick={refreshFrame}>
            <RefreshCw size={15} /> Capture Frame
          </button>
        </div>
      </div>

      <div className="card" style={{ textAlign: "center", minHeight: 380 }}>
        {frameSrc ? (
          <img
            src={frameSrc}
            alt="Windows Desktop Preview"
            style={{ maxWidth: "100%", maxHeight: 500, borderRadius: 8, border: "1px solid var(--border-color)" }}
          />
        ) : (
          <div className="muted" style={{ padding: 60 }}>
            Click "Capture Frame" to observe the Windows desktop.
          </div>
        )}
      </div>

      {uiaElements.length > 0 && (
        <div className="card stack">
          <div style={{ fontWeight: 600 }}>Windows UI Automation Elements ({uiaElements.length})</div>
          <div className="grid-4">
            {uiaElements.slice(0, 12).map((el) => (
              <div key={el.id} className="badge" style={{ justifyContent: "space-between", padding: "6px 10px" }}>
                <span>
                  #{el.id} {el.name.slice(0, 24)}
                </span>
                <span className="muted">
                  ({el.x},{el.y})
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
