export type OperatingMode = "dry-run" | "background" | "drive" | "guide";

export type NavTab =
  | "home"
  | "assistant"
  | "live-screen"
  | "automation"
  | "tasks"
  | "guide"
  | "models"
  | "mcp"
  | "history"
  | "usage"
  | "settings";

export interface HealthStatus {
  ok: boolean;
  service: string;
  version: string;
  mode: OperatingMode;
  no_cloud: boolean;
  emergency_stopped: boolean;
  cpu_percent: number;
  memory_percent: number;
  mcp_token_configured: boolean;
}

export interface TaskStep {
  id: string;
  task_id: string;
  step_index: number;
  action: string;
  target: string | null;
  params: string;
  safety_verdict: string;
  status: string;
  result: string | null;
  latency_ms: number;
}

export interface TaskRecord {
  id: string;
  instruction: string;
  mode: OperatingMode;
  status: string;
  priority: number;
  provider_id: string;
  model_name: string;
  result_summary: string | null;
  error: string | null;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  steps?: TaskStep[];
}

export interface ProviderRecord {
  id: string;
  name: string;
  kind: string;
  base_url: string;
  enabled: boolean;
  is_local: boolean;
  has_credential: boolean;
  capabilities: Record<string, boolean>;
}

export interface ModelConfig {
  role: string;
  provider_id: string;
  model_name: string;
  temperature: number;
  max_requests_per_min: number;
  fallback_provider_id?: string | null;
  fallback_model_name?: string | null;
}

export interface PendingConfirm {
  step_id: string;
  task_id: string;
  command: Record<string, unknown>;
  reason: string;
  mode: OperatingMode;
}

export interface TelemetryData {
  capture_ms: number;
  inference_ms: number;
  safety_ms: number;
  dispatch_ms: number;
  total_ms: number;
  tasks_completed: number;
  tasks_failed: number;
  tasks_total: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  task?: TaskRecord;
  ts: number;
}

export interface SessionRecord {
  id: string;
  title: string;
  created_at: number;
  updated_at: number;
}

export interface PreferenceRecord {
  app_name: string;
  notes: string;
  updated_at: number;
}
