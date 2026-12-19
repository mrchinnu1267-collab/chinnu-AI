import { create } from "zustand";
import { api } from "../services/api";
import type {
  ChatMessage,
  HealthStatus,
  ModelConfig,
  NavTab,
  OperatingMode,
  PendingConfirm,
  ProviderRecord,
  TaskRecord,
  TelemetryData,
} from "../types";

interface AppState {
  tab: NavTab;
  theme: "light" | "dark";
  mode: OperatingMode;
  agentRunning: boolean;
  health: HealthStatus | null;
  tasks: TaskRecord[];
  providers: ProviderRecord[];
  models: ModelConfig[];
  pendingConfirms: PendingConfirm[];
  telemetry: TelemetryData | null;
  messages: ChatMessage[];
  busy: boolean;
  setTab: (tab: NavTab) => void;
  setTheme: (theme: "light" | "dark") => void;
  setMode: (mode: OperatingMode) => Promise<void>;
  refreshAll: () => Promise<void>;
  sendInstruction: (instruction: string, overrideMode?: OperatingMode) => Promise<TaskRecord | null>;
  triggerEmergencyStop: () => Promise<void>;
  clearEmergencyStop: () => Promise<void>;
  resolveConfirm: (stepId: string, approved: boolean) => Promise<void>;
  clearMessages: () => void;
}

export const useAppStore = create<AppState>((set, get) => ({
  tab: "home",
  theme: "light",
  mode: "dry-run",
  agentRunning: true,
  health: null,
  tasks: [],
  providers: [],
  models: [],
  pendingConfirms: [],
  telemetry: null,
  messages: [
    {
      id: "welcome",
      role: "assistant",
      content:
        "AI WINDOWS is ready. Select an operating mode (Dry-Run, Background, Drive, or Guide) and enter an instruction or use Push-to-Talk.",
      ts: Date.now(),
    },
  ],
  busy: false,

  setTab: (tab) => set({ tab }),
  setTheme: (theme) => {
    document.documentElement.setAttribute("data-theme", theme);
    set({ theme });
    api.setSetting("theme", theme).catch(() => {});
  },

  setMode: async (mode) => {
    set({ mode });
    await api.setSetting("mode", mode).catch(() => {});
  },

  refreshAll: async () => {
    try {
      const [health, tasks, providers, models, pendingConfirms, telemetry, settings] = await Promise.all([
        api.health(),
        api.listTasks(),
        api.listProviders(),
        api.getModels(),
        api.pendingConfirms(),
        api.telemetry(),
        api.getSettings(),
      ]);
      const theme = settings.theme === "dark" ? "dark" : "light";
      document.documentElement.setAttribute("data-theme", theme);
      set({
        health,
        mode: (health.mode as OperatingMode) || "dry-run",
        theme,
        tasks,
        providers,
        models,
        pendingConfirms,
        telemetry,
      });
    } catch {
      set({ health: null });
    }
  },

  sendInstruction: async (instruction, overrideMode) => {
    const trimmed = instruction.trim();
    if (!trimmed || get().busy) return null;
    const activeMode = overrideMode || get().mode;
    const idem = `ui_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const userMsg: ChatMessage = { id: `u_${Date.now()}`, role: "user", content: trimmed, ts: Date.now() };
    set((s) => ({ messages: [...s.messages, userMsg], busy: true }));
    try {
      if (get().health?.emergency_stopped) {
        await api.clearEmergencyStop();
      }
      const task = await api.runTask(trimmed, activeMode, "", idem);
      if (task.status === "deduplicated") {
        set({ busy: false });
        return null;
      }
      const aiMsg: ChatMessage = {
        id: `a_${Date.now()}`,
        role: "assistant",
        content: task.result_summary || task.error || `Task ${task.status}`,
        task,
        ts: Date.now(),
      };
      set((s) => ({ messages: [...s.messages, aiMsg], busy: false }));
      await get().refreshAll();
      return task;
    } catch (err) {
      const errMsg: ChatMessage = {
        id: `e_${Date.now()}`,
        role: "system",
        content: `Error: ${err instanceof Error ? err.message : String(err)}`,
        ts: Date.now(),
      };
      set((s) => ({ messages: [...s.messages, errMsg], busy: false }));
      return null;
    }
  },

  triggerEmergencyStop: async () => {
    await api.emergencyStop().catch(() => {});
    await get().refreshAll();
  },

  clearEmergencyStop: async () => {
    await api.clearEmergencyStop().catch(() => {});
    await get().refreshAll();
  },

  resolveConfirm: async (stepId, approved) => {
    await api.confirmStep(stepId, approved);
    await get().refreshAll();
  },

  clearMessages: () => set({ messages: [] }),
}));
