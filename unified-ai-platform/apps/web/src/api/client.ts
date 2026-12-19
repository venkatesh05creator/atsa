import type { BackendState, MemoryEntry } from '../types/api';

const DEFAULT_BASE_URL = 'http://127.0.0.1:8000';

export class DashboardApiClient {
  private readonly baseUrl: string;
  private readonly token: string;

  constructor(token: string, baseUrl: string = DEFAULT_BASE_URL) {
    this.token = token;
    this.baseUrl = baseUrl;
  }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${this.token}`,
        ...(init?.headers ?? {}),
      },
    });
    if (!res.ok) {
      const detail = await res.text();
      throw new Error(`HTTP ${res.status}: ${detail}`);
    }
    return (await res.json()) as T;
  }

  fetchState(): Promise<BackendState> {
    return this.request<BackendState>('/api/state');
  }

  submitTask(prompt: string): Promise<{ task_id: string; state: string }> {
    return this.request('/api/tasks', {
      method: 'POST',
      body: JSON.stringify({ prompt }),
    });
  }

  decideApproval(actionId: string, approved: boolean): Promise<{ action_id: string; approved: boolean }> {
    return this.request(`/api/approvals/${encodeURIComponent(actionId)}/decide`, {
      method: 'POST',
      body: JSON.stringify({ approved, approved_by: 'web_dashboard' }),
    });
  }

  listMemory(): Promise<{ entries: MemoryEntry[] }> {
    return this.request('/api/memory');
  }

  deleteMemory(memoryId: string): Promise<{ deleted: boolean }> {
    return this.request(`/api/memory/${encodeURIComponent(memoryId)}`, { method: 'DELETE' });
  }

  emergencyStop(): Promise<{ status: string; interrupted_tasks: string[] }> {
    return this.request('/api/emergency-stop', { method: 'POST' });
  }
}
