import { useCallback, useEffect, useState } from 'react';
import { DashboardApiClient } from './api/client';
import type { BackendState, MemoryEntry } from './types/api';

type Tab = 'overview' | 'approvals' | 'devices' | 'memory' | 'security';

export function App() {
  const [tokenInput, setTokenInput] = useState('');
  const [activeToken, setActiveToken] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('overview');
  const [state, setState] = useState<BackendState | null>(null);
  const [memory, setMemory] = useState<MemoryEntry[]>([]);
  const [prompt, setPrompt] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [voiceActive, setVoiceActive] = useState(false);

  const refresh = useCallback(async (token: string) => {
    try {
      const client = new DashboardApiClient(token);
      const [st, mem] = await Promise.all([client.fetchState(), client.listMemory()]);
      setState(st);
      setMemory(mem.entries);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to connect to backend');
    }
  }, []);

  useEffect(() => {
    if (!activeToken) return;
    void refresh(activeToken);
  }, [activeToken, refresh]);

  const handleConnect = (e: React.FormEvent) => {
    e.preventDefault();
    if (!tokenInput.trim()) return;
    setActiveToken(tokenInput.trim());
  };

  const handleSubmitTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeToken || !prompt.trim()) return;
    try {
      await new DashboardApiClient(activeToken).submitTask(prompt.trim());
      setPrompt('');
      await refresh(activeToken);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Task submission failed');
    }
  };

  const handleApproval = async (actionId: string, approved: boolean) => {
    if (!activeToken) return;
    await new DashboardApiClient(activeToken).decideApproval(actionId, approved);
    await refresh(activeToken);
  };

  const handleEmergencyStop = async () => {
    if (!activeToken) return;
    await new DashboardApiClient(activeToken).emergencyStop();
    await refresh(activeToken);
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      <header className="border-b border-slate-800 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">ASTA Control Dashboard</h1>
          <p className="text-xs text-slate-400">
            {state ? `Protocol ${state.protocol_version} · Mode: ${state.execution_mode}` : 'Unauthenticated'}
          </p>
        </div>
        {activeToken && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void refresh(activeToken)}
              className="px-3 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-xs font-medium"
            >
              Refresh
            </button>
            <button
              type="button"
              onClick={() => void handleEmergencyStop()}
              className="px-3 py-1.5 rounded bg-red-600 hover:bg-red-500 text-xs font-semibold text-white"
            >
              EMERGENCY STOP
            </button>
          </div>
        )}
      </header>

      {!activeToken ? (
        <main className="flex-1 flex items-center justify-center p-4">
          <form
            onSubmit={handleConnect}
            className="w-full max-w-md rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4"
          >
            <h2 className="text-base font-semibold">Authenticate Local Session</h2>
            <p className="text-xs text-slate-400">
              Enter the ephemeral loopback Bearer token issued by the Brain service. Tokens are kept in memory only.
            </p>
            <input
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="Session Bearer token"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
            <button
              type="submit"
              className="w-full rounded bg-indigo-600 hover:bg-indigo-500 py-2 text-sm font-medium"
            >
              Connect
            </button>
          </form>
        </main>
      ) : (
        <div className="flex-1 flex flex-col md:flex-row">
          <nav className="border-b md:border-b-0 md:border-r border-slate-800 p-2 md:w-52 flex md:flex-col gap-1 overflow-x-auto">
            {(['overview', 'approvals', 'devices', 'memory', 'security'] as Tab[]).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTab(t)}
                className={`px-3 py-2 rounded text-left text-xs font-medium capitalize whitespace-nowrap ${
                  tab === t ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-900'
                }`}
              >
                {t}
              </button>
            ))}
          </nav>

          <main className="flex-1 p-4 space-y-4 overflow-y-auto">
            {error && (
              <div className="rounded border border-red-700 bg-red-950/60 px-3 py-2 text-xs text-red-200">
                {error}
              </div>
            )}

            {tab === 'overview' && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3">
                  <h2 className="text-sm font-semibold">Chat &amp; Voice Controls</h2>
                  <form onSubmit={handleSubmitTask} className="flex gap-2">
                    <input
                      value={prompt}
                      onChange={(e) => setPrompt(e.target.value)}
                      placeholder="Describe a task..."
                      className="flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm"
                    />
                    <button type="submit" className="px-3 py-1.5 rounded bg-indigo-600 text-xs font-medium">
                      Send
                    </button>
                  </form>
                  <button
                    type="button"
                    onClick={() => setVoiceActive((v) => !v)}
                    className={`px-3 py-1.5 rounded text-xs font-medium ${
                      voiceActive ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-300'
                    }`}
                  >
                    {voiceActive ? 'Mic Armed (Push-to-Confirm)' : 'Mic Muted'}
                  </button>
                </section>

                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-2">
                  <h2 className="text-sm font-semibold">Active Tasks ({state?.tasks.length ?? 0})</h2>
                  {state?.tasks.length ? (
                    <ul className="space-y-1 text-xs">
                      {state.tasks.map((t) => (
                        <li key={t.task_id} className="flex justify-between rounded bg-slate-950 px-2 py-1.5">
                          <span>{t.task_id}</span>
                          <span className="font-mono text-indigo-300">{t.state}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-400">No active tasks.</p>
                  )}
                </section>
              </div>
            )}

            {tab === 'approvals' && (
              <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3">
                <h2 className="text-sm font-semibold">
                  Pending Action Approvals ({state?.pending_approvals.length ?? 0})
                </h2>
                {state?.pending_approvals.length ? (
                  state.pending_approvals.map((a) => (
                    <div key={a.action_id} className="rounded border border-amber-700/60 bg-slate-950 p-3 space-y-2">
                      <div className="flex justify-between text-xs">
                        <span className="font-semibold">{a.action_type}</span>
                        <span className="text-amber-300">{a.risk_category}</span>
                      </div>
                      <p className="text-xs text-slate-400 break-all">Digest: {a.action_digest}</p>
                      <div className="flex gap-2">
                        <button
                          type="button"
                          onClick={() => void handleApproval(a.action_id, true)}
                          className="px-3 py-1 rounded bg-emerald-600 text-xs font-medium"
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleApproval(a.action_id, false)}
                          className="px-3 py-1 rounded bg-red-600 text-xs font-medium"
                        >
                          Deny
                        </button>
                      </div>
                    </div>
                  ))
                ) : (
                  <p className="text-xs text-slate-400">No actions awaiting approval.</p>
                )}
              </section>
            )}

            {tab === 'devices' && (
              <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-2">
                <h2 className="text-sm font-semibold">Connected Devices ({state?.devices.length ?? 0})</h2>
                {state?.devices.length ? (
                  <ul className="space-y-1 text-xs">
                    {state.devices.map((d) => (
                      <li key={d.device_id} className="flex justify-between rounded bg-slate-950 px-3 py-2">
                        <span>{d.device_id} ({d.platform})</span>
                        <span className="text-emerald-400">{d.pairing_state}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-slate-400">No devices currently connected.</p>
                )}
              </section>
            )}

            {tab === 'memory' && (
              <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-2">
                <h2 className="text-sm font-semibold">Stored Memory ({memory.length})</h2>
                {memory.length ? (
                  memory.map((m) => (
                    <div key={m.memory_id} className="flex justify-between items-center rounded bg-slate-950 px-3 py-2 text-xs">
                      <span>[{m.scope}] {m.content}</span>
                      <button
                        type="button"
                        onClick={async () => {
                          await new DashboardApiClient(activeToken).deleteMemory(m.memory_id);
                          await refresh(activeToken);
                        }}
                        className="text-red-400 hover:underline"
                      >
                        Delete
                      </button>
                    </div>
                  ))
                ) : (
                  <p className="text-xs text-slate-400">No memory entries stored.</p>
                )}
              </section>
            )}

            {tab === 'security' && (
              <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-2">
                <h2 className="text-sm font-semibold">Recent Audit Events ({state?.audit_events.length ?? 0})</h2>
                <ul className="space-y-1 text-xs font-mono">
                  {state?.audit_events.map((ev, i) => (
                    <li key={i} className="rounded bg-slate-950 px-2 py-1 text-slate-300">
                      {ev.timestamp} · {ev.event_type}
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </main>
        </div>
      )}
    </div>
  );
}
