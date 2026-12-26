import type {
  AgentRunResponse,
  AlarmRecord,
  AppRecipe,
  BackendState,
  DesktopWindow,
  MemoryEntry,
  ProviderInfo,
  ScreenPreview,
  SupportedSkills,
  TaskSubmitResponse,
  TimerRecord,
  TodoRecord,
} from '../types/api';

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

  submitTask(prompt: string): Promise<TaskSubmitResponse> {
    return this.request<TaskSubmitResponse>('/api/tasks', {
      method: 'POST',
      body: JSON.stringify({ prompt }),
    });
  }

  runAgent(goal: string, maxSteps = 5, includeScreenshot = true): Promise<AgentRunResponse> {
    return this.request<AgentRunResponse>('/api/agent/run', {
      method: 'POST',
      body: JSON.stringify({ goal, max_steps: maxSteps, include_screenshot: includeScreenshot }),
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

  listProviders(): Promise<{ providers: ProviderInfo[] }> {
    return this.request('/api/providers');
  }

  registerProvider(body: {
    provider_id: string;
    kind: 'gemini' | 'openai_compatible';
    model_id: string;
    base_url?: string;
    api_key?: string;
    is_free_tier?: boolean;
  }): Promise<ProviderInfo> {
    return this.request('/api/providers', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  deleteProvider(providerId: string): Promise<{ deleted: boolean }> {
    return this.request(`/api/providers/${encodeURIComponent(providerId)}`, { method: 'DELETE' });
  }

  setScreenPermission(authorized: boolean): Promise<{ authorized: boolean }> {
    return this.request('/api/screen/permission', {
      method: 'POST',
      body: JSON.stringify({ authorized }),
    });
  }

  fetchScreenPreview(): Promise<ScreenPreview> {
    return this.request<ScreenPreview>('/api/screen/preview');
  }

  setExecutionMode(executionMode: 'dry_run' | 'live', confirmed: boolean): Promise<{ execution_mode: 'dry_run' | 'live' }> {
    return this.request('/api/mode', {
      method: 'POST',
      body: JSON.stringify({ execution_mode: executionMode, confirmed }),
    });
  }

  listWindows(): Promise<{ authorized: boolean; windows: DesktopWindow[] }> {
    return this.request('/api/windows');
  }

  listTimers(): Promise<{ timers: TimerRecord[] }> {
    return this.request('/api/skills/timers');
  }

  createTimer(label: string, durationSeconds: number): Promise<TimerRecord> {
    return this.request('/api/skills/timers', {
      method: 'POST',
      body: JSON.stringify({ label, duration_seconds: durationSeconds }),
    });
  }

  deleteTimer(timerId: string): Promise<{ deleted: boolean }> {
    return this.request(`/api/skills/timers/${encodeURIComponent(timerId)}`, { method: 'DELETE' });
  }

  listAlarms(): Promise<{ alarms: AlarmRecord[] }> {
    return this.request('/api/skills/alarms');
  }

  createAlarm(label: string, timeHhmm: string, recurrence: 'once' | 'daily' = 'once'): Promise<AlarmRecord> {
    return this.request('/api/skills/alarms', {
      method: 'POST',
      body: JSON.stringify({ label, time_hhmm: timeHhmm, recurrence }),
    });
  }

  toggleAlarm(alarmId: string, enabled: boolean): Promise<{ updated: boolean }> {
    return this.request(`/api/skills/alarms/${encodeURIComponent(alarmId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ enabled }),
    });
  }

  deleteAlarm(alarmId: string): Promise<{ deleted: boolean }> {
    return this.request(`/api/skills/alarms/${encodeURIComponent(alarmId)}`, { method: 'DELETE' });
  }

  listTodos(): Promise<{ todos: TodoRecord[] }> {
    return this.request('/api/skills/todos');
  }

  createTodo(title: string, priority: 'low' | 'normal' | 'high' = 'normal'): Promise<TodoRecord> {
    return this.request('/api/skills/todos', {
      method: 'POST',
      body: JSON.stringify({ title, priority }),
    });
  }

  toggleTodo(todoId: string, completed: boolean): Promise<{ updated: boolean }> {
    return this.request(`/api/skills/todos/${encodeURIComponent(todoId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ completed }),
    });
  }

  deleteTodo(todoId: string): Promise<{ deleted: boolean }> {
    return this.request(`/api/skills/todos/${encodeURIComponent(todoId)}`, { method: 'DELETE' });
  }

  listRecipes(): Promise<{ recipes: AppRecipe[] }> {
    return this.request('/api/skills/recipes');
  }

  deleteRecipe(recipeId: string): Promise<{ deleted: boolean }> {
    return this.request(`/api/skills/recipes/${encodeURIComponent(recipeId)}`, { method: 'DELETE' });
  }

  listSupportedSkills(): Promise<SupportedSkills> {
    return this.request('/api/skills/supported');
  }
}
