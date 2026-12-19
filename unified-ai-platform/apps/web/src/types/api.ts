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
