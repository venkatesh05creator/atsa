export interface DeviceStatus {
  device_id: string;
  platform: string;
  pairing_state: string;
  authenticated: boolean;
}

export interface TaskSummary {
  task_id: string;
  session_id: string;
  state: string;
  updated_at: string;
  summary?: string | null;
}

export interface PendingApproval {
  action_id: string;
  action_type: string;
  target_application: string | null;
  risk_category: string;
  action_digest: string;
  expiry: string;
}

export interface AuditEvent {
  timestamp: string;
  event_type: string;
  details: Record<string, unknown>;
}

export interface BackendState {
  protocol_version: string;
  execution_mode: 'dry_run' | 'live';
  screen_capture_authorized?: boolean;
  devices: DeviceStatus[];
  tasks: TaskSummary[];
  pending_approvals: PendingApproval[];
  audit_events: AuditEvent[];
}

export interface MemoryEntry {
  memory_id: string;
  scope: string;
  category: string;
  content: string;
  approved_by_user: boolean;
}

export interface ProviderInfo {
  provider_id: string;
  kind: 'gemini' | 'openai_compatible';
  model_id: string;
  is_free_tier: boolean;
  authenticated: boolean;
  requests_used: number;
  request_limit: number;
  exhausted: boolean;
}

export interface TaskSubmitResponse {
  task_id: string;
  state: string;
  summary: string;
  provider_id?: string | null;
  model_id?: string | null;
  screen_shared?: boolean;
  active_window?: string;
}

export interface AgentStepRecord {
  step_index: number;
  thought: string;
  action_type: string;
  parameters: Record<string, unknown>;
  status: string;
  observation: string;
}

export interface AgentRunResponse {
  task_id: string;
  state: string;
  execution_mode: 'dry_run' | 'live';
  summary: string;
  steps: AgentStepRecord[];
}

export interface ScreenPreview {
  authorized: boolean;
  window_title: string;
  process_name: string;
  dpi_scale: number;
  element_count: number;
  redacted_password_count: number;
  is_black?: boolean;
  capture_backend?: string;
  image_data_url: string;
  captured_at: string;
}
