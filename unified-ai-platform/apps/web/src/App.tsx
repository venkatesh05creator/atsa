import { useCallback, useEffect, useRef, useState } from 'react';
import { DashboardApiClient } from './api/client';
import type { BackendState, MemoryEntry, ProviderInfo, ScreenPreview } from './types/api';

type Tab = 'overview' | 'screen' | 'approvals' | 'providers' | 'devices' | 'memory' | 'security';
type ConnStatus = 'disconnected' | 'connecting' | 'connected';

interface ChatEntry {
  id: string;
  role: 'user' | 'assistant' | 'system';
  text: string;
  state?: string;
  timestamp: string;
}

export function App() {
  const [tokenInput, setTokenInput] = useState('');
  const [activeToken, setActiveToken] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('overview');
  const [state, setState] = useState<BackendState | null>(null);
  const [memory, setMemory] = useState<MemoryEntry[]>([]);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [provKind, setProvKind] = useState<'gemini' | 'openai_compatible'>('gemini');
  const [provId, setProvId] = useState('gemini-free');
  const [provModel, setProvModel] = useState('gemini-2.0-flash');
  const [provBaseUrl, setProvBaseUrl] = useState('https://openrouter.ai/api/v1');
  const [provKey, setProvKey] = useState('');
  const [screenAuthorized, setScreenAuthorized] = useState(false);
  const [screenPreview, setScreenPreview] = useState<ScreenPreview | null>(null);
  const [liveFeed, setLiveFeed] = useState(false);
  const [showLiveModal, setShowLiveModal] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [voiceActive, setVoiceActive] = useState(false);
  const [connStatus, setConnStatus] = useState<ConnStatus>('disconnected');
  const [chat, setChat] = useState<ChatEntry[]>([]);
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const recognitionRef = useRef<{ stop: () => void } | null>(null);

  const stopVoice = useCallback(() => {
    try {
      recognitionRef.current?.stop();
    } catch {
      // Ignore stop errors if recognition already ended
    }
    recognitionRef.current = null;
    setVoiceActive(false);
  }, []);

  const toggleVoice = useCallback(() => {
    if (voiceActive) {
      stopVoice();
      return;
    }
    const win = window as unknown as {
      SpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        continuous: boolean;
        onresult: (ev: { results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void;
        onerror: (ev: { error: string }) => void;
        onend: () => void;
        start: () => void;
        stop: () => void;
      };
      webkitSpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        continuous: boolean;
        onresult: (ev: { results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void;
        onerror: (ev: { error: string }) => void;
        onend: () => void;
        start: () => void;
        stop: () => void;
      };
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) {
      setVoiceNote('Browser Web Speech API is unavailable here. Use Chrome/Edge or type directly.');
      return;
    }
    const rec = new SpeechRec();
    rec.lang = 'en-US';
    rec.interimResults = true;
    rec.continuous = false;
    rec.onresult = (ev) => {
      let transcript = '';
      for (let i = 0; i < ev.results.length; i += 1) {
        transcript += ev.results[i][0].transcript;
      }
      // Push-to-confirm: place transcript into input box, never auto-submit
      setPrompt(transcript.trim());
      setVoiceNote('Review transcript and click Send to confirm.');
    };
    rec.onerror = (ev) => {
      setVoiceNote(`Voice error: ${ev.error}`);
      stopVoice();
    };
    rec.onend = () => {
      setVoiceActive(false);
      recognitionRef.current = null;
    };
    recognitionRef.current = rec;
    setVoiceNote('Listening... speak now (will not auto-submit).');
    setVoiceActive(true);
    rec.start();
  }, [voiceActive, stopVoice]);

  const refresh = useCallback(async (token: string) => {
    try {
      const client = new DashboardApiClient(token);
      const [st, mem, prov] = await Promise.all([
        client.fetchState(),
        client.listMemory(),
        client.listProviders(),
      ]);
      setState(st);
      setMemory(mem.entries);
      setProviders(prov.providers);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to connect to backend');
    }
  }, []);

  useEffect(() => {
    if (!activeToken) {
      setConnStatus('disconnected');
      return;
    }
    void refresh(activeToken);

    setConnStatus('connecting');
    const ws = new WebSocket('ws://127.0.0.1:8000/ws');
    wsRef.current = ws;

    ws.onopen = () => {
      ws.send(
        JSON.stringify({
          message_id: crypto.randomUUID(),
          protocol_version: '1.0.0',
          message_type: 'AUTH_HELLO',
          session_id: 'unauthenticated',
          device_id: 'web-dashboard',
          correlation_id: crypto.randomUUID(),
          timestamp: new Date().toISOString(),
          payload: {
            token: activeToken,
            platform: 'WEB',
            supported_actions: ['INSPECT_SCREEN', 'GET_ACTIVE_WINDOW'],
          },
        }),
      );
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(String(ev.data)) as {
          message_type: string;
          timestamp: string;
          payload?: { task_id?: string; state?: string; reason?: string; message?: string };
        };
        if (msg.message_type === 'AUTH_ACK') {
          setConnStatus('connected');
          return;
        }
        if (msg.message_type === 'TASK_STATE_UPDATE' && msg.payload) {
          setChat((prev) => [
            ...prev,
            {
              id: crypto.randomUUID(),
              role: 'assistant',
              text: msg.payload?.reason || `Task ${msg.payload?.task_id ?? ''} -> ${msg.payload?.state ?? ''}`,
              state: msg.payload?.state,
              timestamp: msg.timestamp,
            },
          ]);
          void refresh(activeToken);
        }
      } catch {
        // Ignore malformed event frames
      }
    };

    ws.onclose = () => {
      setConnStatus('disconnected');
    };
    ws.onerror = () => {
      setConnStatus('disconnected');
    };

    return () => {
      ws.close();
      wsRef.current = null;
    };
  }, [activeToken, refresh]);

  useEffect(() => {
    if (!activeToken || !screenAuthorized || !liveFeed) return;
    const id = window.setInterval(() => {
      void new DashboardApiClient(activeToken)
        .fetchScreenPreview()
        .then((frame) => {
          setScreenPreview(frame);
          setError(null);
        })
        .catch((err) => {
          setError(err instanceof Error ? err.message : 'Live screen feed error');
          setLiveFeed(false);
        });
    }, 1500);
    return () => window.clearInterval(id);
  }, [activeToken, screenAuthorized, liveFeed]);

  const handleConnect = (e: React.FormEvent) => {
    e.preventDefault();
    if (!tokenInput.trim()) return;
    setActiveToken(tokenInput.trim());
  };

  const handleSubmitTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeToken || !prompt.trim()) return;
    const text = prompt.trim();
    setPrompt('');
    setChat((prev) => [
      ...prev,
      { id: crypto.randomUUID(), role: 'user', text, timestamp: new Date().toISOString() },
    ]);
    try {
      const res = await new DashboardApiClient(activeToken).submitTask(text);
      if (connStatus !== 'connected') {
        setChat((prev) => [
          ...prev,
          {
            id: crypto.randomUUID(),
            role: 'assistant',
            text: `Task ${res.task_id}: ${res.state}`,
            state: res.state,
            timestamp: new Date().toISOString(),
          },
        ]);
      }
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
    stopVoice();
    await new DashboardApiClient(activeToken).emergencyStop();
    setScreenAuthorized(false);
    setScreenPreview(null);
    setLiveFeed(false);
    setChat((prev) => [
      ...prev,
      {
        id: crypto.randomUUID(),
        role: 'system',
        text: 'EMERGENCY STOP activated — active tasks interrupted and pending approvals cancelled.',
        state: 'INTERRUPTED',
        timestamp: new Date().toISOString(),
      },
    ]);
    await refresh(activeToken);
  };

  const pendingCount = state?.pending_approvals.length ?? 0;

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
            <span
              className={`px-2 py-1 rounded text-[11px] font-medium ${
                connStatus === 'connected'
                  ? 'bg-emerald-900/60 text-emerald-300 border border-emerald-700'
                  : connStatus === 'connecting'
                    ? 'bg-amber-900/60 text-amber-300 border border-amber-700'
                    : 'bg-slate-800 text-slate-400 border border-slate-700'
              }`}
            >
              WS: {connStatus}
            </span>
            <button
              type="button"
              onClick={async () => {
                if (!activeToken || !state) return;
                if (state.execution_mode === 'dry_run') {
                  setShowLiveModal(true);
                } else {
                  await new DashboardApiClient(activeToken).setExecutionMode('dry_run', true);
                  await refresh(activeToken);
                }
              }}
              className={`px-2.5 py-1.5 rounded text-xs font-semibold border ${
                state?.execution_mode === 'live'
                  ? 'bg-amber-600 border-amber-400 text-white'
                  : 'bg-slate-800 border-slate-700 text-slate-200 hover:bg-slate-700'
              }`}
            >
              {state?.execution_mode === 'live' ? 'MODE: LIVE' : 'MODE: DRY RUN'}
            </button>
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
            {(['overview', 'screen', 'approvals', 'providers', 'devices', 'memory', 'security'] as Tab[]).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTab(t)}
                className={`px-3 py-2 rounded text-left text-xs font-medium capitalize whitespace-nowrap flex items-center justify-between ${
                  tab === t ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-900'
                }`}
              >
                <span>{t}</span>
                {t === 'approvals' && pendingCount > 0 && (
                  <span className="ml-2 rounded-full bg-amber-500 text-slate-950 px-1.5 py-0.5 text-[10px] font-bold">
                    {pendingCount}
                  </span>
                )}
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
                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 flex flex-col gap-3 min-h-[380px]">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-semibold">Chat &amp; Voice Controls</h2>
                    <button
                      type="button"
                      onClick={toggleVoice}
                      className={`px-2.5 py-1 rounded text-[11px] font-medium ${
                        voiceActive ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-300'
                      }`}
                    >
                      {voiceActive ? 'Listening (Stop)' : 'Voice Input'}
                    </button>
                  </div>
                  {voiceNote && <p className="text-[11px] text-amber-300">{voiceNote}</p>}

                  <div className="flex-1 rounded border border-slate-800 bg-slate-950 p-3 space-y-2 overflow-y-auto max-h-72 text-xs">
                    {chat.length === 0 ? (
                      <p className="text-slate-500">
                        Try: &quot;What is my active window?&quot; or &quot;Send email to team&quot;.
                      </p>
                    ) : (
                      chat.map((entry) => (
                        <div
                          key={entry.id}
                          className={`rounded px-2.5 py-1.5 ${
                            entry.role === 'user'
                              ? 'bg-indigo-950/70 border border-indigo-800/60 text-indigo-100'
                              : entry.role === 'system'
                                ? 'bg-red-950/60 border border-red-800/60 text-red-200'
                                : 'bg-slate-900 border border-slate-800 text-slate-200'
                          }`}
                        >
                          <div className="flex justify-between text-[10px] text-slate-400 mb-0.5">
                            <span className="uppercase font-semibold">{entry.role}</span>
                            {entry.state && <span className="font-mono text-indigo-300">{entry.state}</span>}
                          </div>
                          <p>{entry.text}</p>
                        </div>
                      ))
                    )}
                  </div>

                  <form onSubmit={handleSubmitTask} className="flex gap-2">
                    <input
                      value={prompt}
                      onChange={(e) => setPrompt(e.target.value)}
                      placeholder="Describe a task..."
                      className="flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm"
                    />
                    <button type="submit" className="px-4 py-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-xs font-medium">
                      Send
                    </button>
                  </form>
                </section>

                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-2">
                  <h2 className="text-sm font-semibold">Live Task Timeline ({state?.tasks.length ?? 0})</h2>
                  {state?.tasks.length ? (
                    <ul className="space-y-2 text-xs max-h-80 overflow-y-auto">
                      {state.tasks.map((t) => (
                        <li key={t.task_id} className="rounded bg-slate-950 border border-slate-800 px-3 py-2 space-y-1">
                          <div className="flex justify-between items-center">
                            <span className="font-medium">{t.task_id}</span>
                            <span className="font-mono text-indigo-300">{t.state}</span>
                          </div>
                          {t.summary && <p className="text-slate-300">{t.summary}</p>}
                          <p className="text-[10px] text-slate-500">{t.updated_at}</p>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-400">No tasks yet.</p>
                  )}
                </section>
              </div>
            )}

            {tab === 'screen' && (
              <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold">Live Screen Session (Permission-Gated)</h2>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={async () => {
                        if (!activeToken) return;
                        const next = !screenAuthorized;
                        try {
                          const res = await new DashboardApiClient(activeToken).setScreenPermission(next);
                          setScreenAuthorized(res.authorized);
                          if (!res.authorized) setScreenPreview(null);
                          setError(null);
                        } catch (err) {
                          setError(err instanceof Error ? err.message : 'Permission update failed');
                        }
                      }}
                      className={`px-3 py-1.5 rounded text-xs font-medium ${
                        screenAuthorized ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-300'
                      }`}
                    >
                      {screenAuthorized ? 'Screen Capture: ON' : 'Screen Capture: OFF'}
                    </button>
                    <button
                      type="button"
                      disabled={!screenAuthorized}
                      onClick={() => setLiveFeed((v) => !v)}
                      className={`px-3 py-1.5 rounded text-xs font-medium disabled:opacity-40 ${
                        liveFeed ? 'bg-amber-600 text-white' : 'bg-slate-800 text-slate-200 hover:bg-slate-700'
                      }`}
                    >
                      {liveFeed ? 'Live Feed: ON (Stop)' : 'Live Feed: OFF'}
                    </button>
                    <button
                      type="button"
                      disabled={!screenAuthorized}
                      onClick={async () => {
                        if (!activeToken) return;
                        try {
                          const frame = await new DashboardApiClient(activeToken).fetchScreenPreview();
                          setScreenPreview(frame);
                          setError(null);
                        } catch (err) {
                          setError(err instanceof Error ? err.message : 'Capture failed');
                        }
                      }}
                      className="px-3 py-1.5 rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-xs font-medium"
                    >
                      Capture Frame
                    </button>
                  </div>
                </div>

                {screenPreview ? (
                  <div className="space-y-3">
                    {screenPreview.is_black && (
                      <div className="rounded border border-amber-600 bg-amber-950/60 px-3 py-2 text-xs text-amber-200">
                        Captured frame appears blank/black (backend: {screenPreview.capture_backend ?? 'unknown'}).
                        Check if the screen is locked, on a UAC secure desktop, or showing DRM-protected video.
                      </div>
                    )}
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
                      <div className="rounded bg-slate-950 p-2">
                        <span className="text-slate-400 block">Window</span>
                        <span className="font-medium truncate block">{screenPreview.window_title || '—'}</span>
                      </div>
                      <div className="rounded bg-slate-950 p-2">
                        <span className="text-slate-400 block">Process / DPI</span>
                        <span className="font-mono">{screenPreview.process_name || '—'} · {screenPreview.dpi_scale}x</span>
                      </div>
                      <div className="rounded bg-slate-950 p-2">
                        <span className="text-slate-400 block">UIA Elements</span>
                        <span className="font-mono">{screenPreview.element_count}</span>
                      </div>
                      <div className="rounded bg-slate-950 p-2">
                        <span className="text-slate-400 block">Redacted Passwords</span>
                        <span className="font-mono text-emerald-400">{screenPreview.redacted_password_count}</span>
                      </div>
                    </div>
                    <img
                      src={screenPreview.image_data_url}
                      alt="Authorized screen preview"
                      className="w-full rounded border border-slate-800 max-h-[480px] object-contain bg-black"
                    />
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">
                    Turn <strong>Screen Capture: ON</strong> and click <strong>Capture Frame</strong> to inspect your active window safely (never stored to disk).
                  </p>
                )}
              </section>
            )}

            {tab === 'approvals' && (
              <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3">
                <h2 className="text-sm font-semibold">
                  Pending Action Approvals ({pendingCount})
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

            {tab === 'providers' && (
              <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-4">
                <h2 className="text-sm font-semibold">AI Providers (Memory-Only API Keys)</h2>
                <form
                  onSubmit={async (e) => {
                    e.preventDefault();
                    if (!activeToken || !provId.trim() || !provModel.trim()) return;
                    try {
                      await new DashboardApiClient(activeToken).registerProvider({
                        provider_id: provId.trim(),
                        kind: provKind,
                        model_id: provModel.trim(),
                        base_url: provKind === 'openai_compatible' ? provBaseUrl.trim() : '',
                        api_key: provKey.trim(),
                        is_free_tier: true,
                      });
                      setProvKey('');
                      await refresh(activeToken);
                    } catch (err) {
                      setError(err instanceof Error ? err.message : 'Failed to register provider');
                    }
                  }}
                  className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs"
                >
                  <select
                    value={provKind}
                    onChange={(e) => {
                      const next = e.target.value as 'gemini' | 'openai_compatible';
                      setProvKind(next);
                      setProvId(next === 'gemini' ? 'gemini-free' : 'openrouter-free');
                      setProvModel(next === 'gemini' ? 'gemini-2.0-flash' : 'meta-llama/llama-3.1-8b-instruct:free');
                    }}
                    className="rounded border border-slate-700 bg-slate-950 px-3 py-2"
                  >
                    <option value="gemini">Google Gemini (Free Tier)</option>
                    <option value="openai_compatible">OpenAI-Compatible (OpenRouter / Groq / Ollama)</option>
                  </select>
                  <input
                    value={provId}
                    onChange={(e) => setProvId(e.target.value)}
                    placeholder="Provider ID"
                    className="rounded border border-slate-700 bg-slate-950 px-3 py-2"
                  />
                  <input
                    value={provModel}
                    onChange={(e) => setProvModel(e.target.value)}
                    placeholder="Model ID"
                    className="rounded border border-slate-700 bg-slate-950 px-3 py-2"
                  />
                  {provKind === 'openai_compatible' && (
                    <input
                      value={provBaseUrl}
                      onChange={(e) => setProvBaseUrl(e.target.value)}
                      placeholder="Base URL (e.g. https://openrouter.ai/api/v1)"
                      className="rounded border border-slate-700 bg-slate-950 px-3 py-2"
                    />
                  )}
                  <input
                    type="password"
                    value={provKey}
                    onChange={(e) => setProvKey(e.target.value)}
                    placeholder="API key (never stored on disk)"
                    className="rounded border border-slate-700 bg-slate-950 px-3 py-2"
                  />
                  <button type="submit" className="rounded bg-indigo-600 hover:bg-indigo-500 px-3 py-2 font-medium">
                    Add Provider
                  </button>
                </form>

                <div className="space-y-1 text-xs">
                  {providers.length ? (
                    providers.map((p) => (
                      <div key={p.provider_id} className="flex justify-between items-center rounded bg-slate-950 px-3 py-2">
                        <span>{p.provider_id} · {p.model_id} ({p.kind})</span>
                        <div className="flex items-center gap-3">
                          <span className={p.exhausted ? 'text-red-400' : 'text-emerald-400'}>
                            {p.requests_used}/{p.request_limit} reqs
                          </span>
                          <button
                            type="button"
                            onClick={async () => {
                              if (!activeToken) return;
                              await new DashboardApiClient(activeToken).deleteProvider(p.provider_id);
                              await refresh(activeToken);
                            }}
                            className="text-red-400 hover:underline"
                          >
                            Remove
                          </button>
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="text-slate-400">No providers configured yet.</p>
                  )}
                </div>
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

      {showLiveModal && activeToken && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-md rounded-xl border border-amber-700 bg-slate-900 p-6 space-y-4">
            <h2 className="text-base font-semibold text-amber-300">Enable LIVE Control Mode?</h2>
            <p className="text-xs text-slate-300">
              LIVE mode allows explicitly approved actions to send real mouse and keyboard input on this computer.
              Sensitive actions still require manual approval, and <strong>EMERGENCY STOP</strong> immediately reverts to DRY RUN.
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowLiveModal(false)}
                className="px-3 py-1.5 rounded bg-slate-800 text-xs font-medium"
              >
                Stay in DRY RUN
              </button>
              <button
                type="button"
                onClick={async () => {
                  await new DashboardApiClient(activeToken).setExecutionMode('live', true);
                  setShowLiveModal(false);
                  await refresh(activeToken);
                }}
                className="px-3 py-1.5 rounded bg-amber-600 hover:bg-amber-500 text-xs font-semibold text-white"
              >
                Confirm LIVE Mode
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
