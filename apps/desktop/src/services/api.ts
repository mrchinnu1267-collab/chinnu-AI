import type {
  HealthStatus,
  ModelConfig,
  OperatingMode,
  PendingConfirm,
  PreferenceRecord,
  ProviderRecord,
  SessionRecord,
  TaskRecord,
  TelemetryData,
} from "../types";

const BASE = "http://127.0.0.1:8765";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => req<HealthStatus>("/health"),
  getSettings: () => req<Record<string, string>>("/api/settings"),
  setSetting: (key: string, value: string) =>
    req<{ ok: boolean }>("/api/settings", { method: "POST", body: JSON.stringify({ key, value }) }),
  listProviders: () => req<ProviderRecord[]>("/api/providers"),
  testProvider: (id: string) =>
    req<{ ok: boolean; models: string[]; message: string }>(`/api/providers/${id}/test`, { method: "POST" }),
  getModels: () => req<ModelConfig[]>("/api/models"),
  setModel: (cfg: ModelConfig) =>
    req<{ ok: boolean }>("/api/models", { method: "POST", body: JSON.stringify(cfg) }),
  runTask: (instruction: string, mode?: OperatingMode, active_window = "", idempotency_key?: string) =>
    req<TaskRecord>("/api/tasks/run", {
      method: "POST",
      body: JSON.stringify({
        instruction,
        mode,
        active_window,
        source: "text",
        idempotency_key: idempotency_key || `ui_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
      }),
    }),
  listTasks: (status?: string) => req<TaskRecord[]>(`/api/tasks${status ? `?status=${status}` : ""}`),
  getTask: (id: string) => req<TaskRecord>(`/api/tasks/${id}`),
  pendingConfirms: () => req<PendingConfirm[]>("/api/confirm/pending"),
  confirmStep: (step_id: string, approved: boolean) =>
    req<{ ok: boolean; task: TaskRecord }>("/api/confirm", {
      method: "POST",
      body: JSON.stringify({ step_id, approved }),
    }),
  emergencyStop: () => req<{ ok: boolean; emergency_stopped: boolean }>("/api/emergency-stop", { method: "POST" }),
  clearEmergencyStop: () =>
    req<{ ok: boolean; emergency_stopped: boolean }>("/api/emergency-stop/clear", { method: "POST" }),
  screenFrame: (force = true) =>
    req<{
      ok: boolean;
      seq: number;
      width: number;
      height: number;
      changed: boolean;
      diff_score: number;
      jpeg_base64: string;
      paused: boolean;
    }>(`/api/screen/frame?force=${force}`),
  pauseScreen: (paused: boolean) =>
    req<{ ok: boolean; paused: boolean }>(`/api/screen/pause?paused=${paused}`, { method: "POST" }),
  historyLogs: () =>
    req<Array<{ id: string; task_id: string | null; event_type: string; message: string; created_at: number }>>(
      "/api/history/logs"
    ),
  clearHistory: () => req<{ ok: boolean }>("/api/history", { method: "DELETE" }),
  telemetry: () => req<TelemetryData>("/api/telemetry"),
  speak: (text: string) => req<{ ok: boolean; message: string }>("/api/voice/speak", { method: "POST", body: JSON.stringify({ text }) }),
  interruptVoice: () => req<{ ok: boolean }>("/api/voice/interrupt", { method: "POST" }),
  voiceStatus: () =>
    req<{
      assistant_name: string;
      is_listening: boolean;
      is_speaking: boolean;
      state: "idle" | "listening" | "thinking" | "speaking";
      audio_level: number;
      language: string;
      supported_languages: Array<{ code: string; name: string }>;
      last_heard: string;
      last_response: string;
    }>("/api/voice/status"),
  startWake: () => req<{ ok: boolean; is_listening: boolean }>("/api/voice/wake/start", { method: "POST" }),
  stopWake: () => req<{ ok: boolean; is_listening: boolean }>("/api/voice/wake/stop", { method: "POST" }),
  setVoiceLanguage: (lang: string) =>
    req<{ ok: boolean; language: string }>("/api/voice/language", {
      method: "POST",
      body: JSON.stringify({ key: "voice_language", value: lang }),
    }),
  mcpInfo: () => req<{ endpoint: string; token: string; loopback_only: boolean }>("/api/mcp/info"),
  listSessions: () => req<SessionRecord[]>("/api/sessions"),
  createSession: (title: string) =>
    req<SessionRecord>("/api/sessions", { method: "POST", body: JSON.stringify({ title }) }),
  deleteSession: (id: string) => req<{ ok: boolean }>(`/api/sessions/${id}`, { method: "DELETE" }),
  listPreferences: () => req<PreferenceRecord[]>("/api/preferences"),
  setPreference: (key: string, notes: string) =>
    req<{ ok: boolean }>("/api/preferences", { method: "POST", body: JSON.stringify({ key, notes }) }),
  deletePreference: (key: string) => req<{ ok: boolean }>(`/api/preferences/${key}`, { method: "DELETE" }),
};

export async function tauriInvoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T | null> {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    return await invoke<T>(cmd, args);
  } catch {
    return null;
  }
}
