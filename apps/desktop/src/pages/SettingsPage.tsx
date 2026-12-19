import { useEffect, useState } from "react";
import { Moon, Plus, Shield, Sun, Trash2 } from "lucide-react";
import { api } from "../services/api";
import { useAppStore } from "../stores/useAppStore";
import type { PreferenceRecord } from "../types";

export function SettingsPage() {
  const { theme, setTheme, refreshAll } = useAppStore();
  const [settings, setSettings] = useState<Record<string, string>>({});
  const [prefs, setPrefs] = useState<PreferenceRecord[]>([]);
  const [prefKey, setPrefKey] = useState("");
  const [prefNotes, setPrefNotes] = useState("");
  const [voiceLang, setVoiceLang] = useState("auto");
  const [languages, setLanguages] = useState<Array<{ code: string; name: string }>>([
    { code: "auto", name: "Auto-Detect (Google / Multilingual)" },
    { code: "en-IN", name: "English (India)" },
    { code: "te-IN", name: "Telugu (తెలుగు)" },
    { code: "hi-IN", name: "Hindi (हिन्दी)" },
    { code: "ta-IN", name: "Tamil (தமிழ்)" },
  ]);

  const loadPrefs = () => api.listPreferences().then(setPrefs).catch(() => {});

  useEffect(() => {
    api.getSettings().then(setSettings).catch(() => {});
    api.voiceStatus().then((v) => {
      setVoiceLang(v.language);
      if (v.supported_languages?.length) setLanguages(v.supported_languages);
    }).catch(() => {});
    loadPrefs();
  }, []);

  const update = async (key: string, value: string) => {
    setSettings((s) => ({ ...s, [key]: value }));
    await api.setSetting(key, value);
    await refreshAll();
  };

  const addPref = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prefKey.trim() || !prefNotes.trim()) return;
    await api.setPreference(prefKey.trim(), prefNotes.trim());
    setPrefKey("");
    setPrefNotes("");
    loadPrefs();
  };

  return (
    <div className="stack">
      <div>
        <h2 style={{ margin: 0 }}>Settings, Privacy & Custom Instructions</h2>
        <div className="muted">Apple Liquid Glass appearance, No-Cloud mode, consent controls, and persistent preferences</div>
      </div>

      <div className="card stack">
        <div className="between">
          <div>
            <div style={{ fontWeight: 600 }}>Theme</div>
            <div className="muted">macOS Liquid Glass Light (default) or Dark theme</div>
          </div>
          <button className="btn" onClick={() => setTheme(theme === "light" ? "dark" : "light")}>
            {theme === "light" ? <Moon size={15} /> : <Sun size={15} />}
            Switch to {theme === "light" ? "Dark" : "Light"}
          </button>
        </div>

        <div className="between">
          <div>
            <div style={{ fontWeight: 600 }}>No-Cloud / Offline Mode</div>
            <div className="muted">Reject all cloud AI/voice requests and operate strictly locally</div>
          </div>
          <button
            className={`btn ${settings.no_cloud === "true" ? "btn-primary" : ""}`}
            onClick={() => update("no_cloud", settings.no_cloud === "true" ? "false" : "true")}
          >
            <Shield size={15} />
            {settings.no_cloud === "true" ? "No-Cloud ON" : "No-Cloud OFF"}
          </button>
        </div>

        <div className="between">
          <div>
            <div style={{ fontWeight: 600 }}>Voice & Understanding Language</div>
            <div className="muted">Multi-language recognition (English, Telugu, Hindi, Tamil, Auto-Detect)</div>
          </div>
          <select
            className="select"
            style={{ maxWidth: 260 }}
            value={voiceLang}
            onChange={async (e) => {
              const lang = e.target.value;
              setVoiceLang(lang);
              await api.setVoiceLanguage(lang).catch(() => {});
            }}
          >
            {languages.map((l) => (
              <option key={l.code} value={l.code}>
                {l.name}
              </option>
            ))}
          </select>
        </div>

        <div className="between">
          <div>
            <div style={{ fontWeight: 600 }}>Cloud Transmission Consent</div>
            <div className="muted">Required before sending screen frames or audio to hosted providers</div>
          </div>
          <button
            className={`btn ${settings.cloud_consent === "true" ? "btn-primary" : ""}`}
            onClick={() => update("cloud_consent", settings.cloud_consent === "true" ? "false" : "true")}
          >
            {settings.cloud_consent === "true" ? "Consented" : "Not Consented"}
          </button>
        </div>
      </div>

      <div className="card stack">
        <div style={{ fontWeight: 600 }}>Custom Instructions & App Memory</div>
        <form className="row" onSubmit={addPref}>
          <input
            className="input"
            style={{ maxWidth: 200 }}
            placeholder="App / Scope (e.g. global, chrome)"
            value={prefKey}
            onChange={(e) => setPrefKey(e.target.value)}
          />
          <input
            className="input"
            placeholder="Preference or custom instruction..."
            value={prefNotes}
            onChange={(e) => setPrefNotes(e.target.value)}
          />
          <button className="btn btn-primary" type="submit">
            <Plus size={14} /> Save
          </button>
        </form>

        {prefs.length === 0 ? (
          <div className="muted">No saved custom instructions yet.</div>
        ) : (
          prefs.map((p) => (
            <div key={p.app_name} className="between" style={{ padding: "8px 0", borderBottom: "1px solid var(--border-hairline)" }}>
              <div>
                <span className="badge" style={{ marginRight: 8 }}>{p.app_name}</span>
                <span style={{ fontSize: 13.5 }}>{p.notes}</span>
              </div>
              <button
                className="btn"
                onClick={async () => {
                  await api.deletePreference(p.app_name);
                  loadPrefs();
                }}
              >
                <Trash2 size={13} />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
