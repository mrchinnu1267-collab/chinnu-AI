import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  type LucideIcon,
  Activity,
  BarChart3,
  Bot,
  Compass,
  Cpu,
  History,
  Home,
  ListChecks,
  Mic,
  MicOff,
  Monitor,
  Plug,
  Settings,
  ShieldAlert,
  Workflow,
} from "lucide-react";
import { api } from "./services/api";
import { VoiceOrb, type VoiceOrbState } from "./components/VoiceOrb";
import { useAppStore } from "./stores/useAppStore";
import type { NavTab, OperatingMode } from "./types";
import { FloatingAssistant } from "./components/FloatingAssistant";
import { HomePage } from "./pages/HomePage";
import { AssistantPage } from "./pages/AssistantPage";
import { LiveScreenPage } from "./pages/LiveScreenPage";
import { AutomationPage } from "./pages/AutomationPage";
import { TasksPage } from "./pages/TasksPage";
import { GuideModePage } from "./pages/GuideModePage";
import { ModelsPage } from "./pages/ModelsPage";
import { McpPage } from "./pages/McpPage";
import { HistoryPage } from "./pages/HistoryPage";
import { UsagePage } from "./pages/UsagePage";
import { SettingsPage } from "./pages/SettingsPage";

const NAV_ITEMS: Array<{ id: NavTab; label: string; icon: LucideIcon }> = [
  { id: "home", label: "Home", icon: Home },
  { id: "assistant", label: "AI Assistant", icon: Bot },
  { id: "live-screen", label: "Live Screen", icon: Monitor },
  { id: "automation", label: "Automation", icon: Workflow },
  { id: "tasks", label: "Tasks", icon: ListChecks },
  { id: "guide", label: "Guide Mode", icon: Compass },
  { id: "models", label: "AI Models", icon: Cpu },
  { id: "mcp", label: "MCP Connections", icon: Plug },
  { id: "history", label: "Session History", icon: History },
  { id: "usage", label: "Usage & Metrics", icon: BarChart3 },
  { id: "settings", label: "Settings", icon: Settings },
];

const MODES: Array<{ id: OperatingMode; label: string }> = [
  { id: "dry-run", label: "DRY-RUN" },
  { id: "background", label: "BACKGROUND" },
  { id: "drive", label: "DRIVE" },
  { id: "guide", label: "GUIDE" },
];

export function App() {
  const { tab, setTab, mode, setMode, health, refreshAll, triggerEmergencyStop } = useAppStore();
  const [wakeListening, setWakeListening] = useState(true);
  const [voiceState, setVoiceState] = useState<VoiceOrbState>("idle");
  const [audioLevel, setAudioLevel] = useState(0);

  useEffect(() => {
    const vt = setInterval(async () => {
      try {
        const vs = await api.voiceStatus();
        setWakeListening(vs.is_listening);
        setVoiceState(vs.state || "idle");
        setAudioLevel(vs.audio_level || 0);
      } catch {
        // ignore
      }
    }, 450);
    return () => clearInterval(vt);
  }, []);

  const toggleWake = async () => {
    if (wakeListening) {
      await api.stopWake().catch(() => {});
      setWakeListening(false);
    } else {
      const res = await api.startWake().catch(() => ({ ok: false, is_listening: false }));
      setWakeListening(Boolean(res.is_listening));
    }
  };

  useEffect(() => {
    refreshAll();
    const timer = setInterval(refreshAll, 5000);
    return () => clearInterval(timer);
  }, [refreshAll]);

  const renderPage = () => {
    switch (tab) {
      case "home": return <HomePage />;
      case "assistant": return <AssistantPage />;
      case "live-screen": return <LiveScreenPage />;
      case "automation": return <AutomationPage />;
      case "tasks": return <TasksPage />;
      case "guide": return <GuideModePage />;
      case "models": return <ModelsPage />;
      case "mcp": return <McpPage />;
      case "history": return <HistoryPage />;
      case "usage": return <UsagePage />;
      case "settings": return <SettingsPage />;
    }
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="mac-traffic-lights" aria-hidden="true">
          <span className="mac-dot red" />
          <span className="mac-dot yellow" />
          <span className="mac-dot green" />
        </div>
        <div className="brand">
          <div className="brand-title">
            <Activity size={18} color="var(--accent)" /> Chinnu AI
          </div>
          <div className="brand-sub">AI WINDOWS · Liquid Glass</div>
        </div>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              className={`nav-item ${tab === item.id ? "active" : ""}`}
              onClick={() => setTab(item.id)}
            >
              <Icon size={16} />
              <span>{item.label}</span>
            </button>
          );
        })}
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="row">
            <span className={`badge ${health?.ok ? "badge-ok" : "badge-err"}`}>
              {health?.ok ? "Chinnu Connected" : "Chinnu Offline"}
            </span>
            <VoiceOrb state={voiceState} audioLevel={audioLevel} size="sm" />
            <button
              className={`btn ${wakeListening ? "btn-primary" : ""}`}
              style={{ padding: "5px 12px", fontSize: 12 }}
              onClick={toggleWake}
            >
              {wakeListening ? <Mic size={13} /> : <MicOff size={13} />}
              {wakeListening ? "Chinnu: Always ON" : "Chinnu: Paused"}
            </button>
            {health?.no_cloud && <span className="badge badge-warn">NO-CLOUD</span>}
          </div>

          <div className="mode-pills" role="group" aria-label="Operating Mode">
            {MODES.map((m) => (
              <button
                key={m.id}
                className={`mode-pill ${mode === m.id ? "active" : ""}`}
                onClick={() => setMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>

          <button className="btn btn-danger" onClick={triggerEmergencyStop}>
            <ShieldAlert size={14} /> STOP (Esc×2)
          </button>
        </header>

        <main className="content">
          <AnimatePresence mode="wait">
            <motion.div
              key={tab}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.16, ease: "easeOut" }}
              style={{ height: "100%" }}
            >
              {renderPage()}
            </motion.div>
          </AnimatePresence>
        </main>
      </div>

      <FloatingAssistant />
    </div>
  );
}

export default App;
