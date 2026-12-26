import { useCallback, useEffect, useRef, useState } from 'react';
import { DashboardApiClient } from './api/client';
import type {
  ActionReceipt,
  AgentStepRecord,
  AlarmRecord,
  AppRecipe,
  BackendState,
  DesktopWindow,
  MemoryEntry,
  ProviderInfo,
  ScreenPreview,
  SupportedSkills,
  TimerRecord,
  TodoRecord,
} from './types/api';

type Tab = 'overview' | 'tasks' | 'screen' | 'approvals' | 'providers' | 'devices' | 'memory' | 'security';
type ConnStatus = 'disconnected' | 'connecting' | 'connected';
type ComposerMode = 'chat' | 'agent';

interface ChatEntry {
  id: string;
  taskId?: string;
  role: 'user' | 'assistant' | 'system';
  text: string;
  state?: string;
  providerBadge?: string;
  screenShared?: boolean;
  steps?: AgentStepRecord[];
  receipts?: ActionReceipt[];
  timestamp: string;
}

function cleanAssistantText(text: string): string {
  // Strip any legacy "[provider/model] " prefix so replies always read naturally
  return text.replace(/^\[[^/\]]+\/[^\]]+\]\s*/, '');
}

function upsertChatByTaskId(prev: ChatEntry[], next: ChatEntry): ChatEntry[] {
  if (!next.taskId) return [...prev, next];
  const idx = prev.findIndex((m) => m.taskId === next.taskId);
  if (idx === -1) return [...prev, next];
  const existing = prev[idx];
  const merged: ChatEntry = {
    ...existing,
    ...next,
    id: existing.id,
    providerBadge: next.providerBadge ?? existing.providerBadge,
    screenShared: next.screenShared ?? existing.screenShared,
    steps: next.steps ?? existing.steps,
    receipts: next.receipts ?? existing.receipts,
  };
  const copy = prev.slice();
  copy[idx] = merged;
  return copy;
}

function formatRemaining(endsAtIso: string, nowMs: number): string {
  const diff = Math.max(0, Math.floor((new Date(endsAtIso).getTime() - nowMs) / 1000));
  if (diff === 0) return 'Done!';
  const m = Math.floor(diff / 60);
  const s = diff % 60;
  return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m ${s}s` : m > 0 ? `${m}m ${s}s` : `${s}s`;
}

export function App() {
  const [activeToken, setActiveToken] = useState<string | null>(null);
  const [booting, setBooting] = useState(true);
  const [bootError, setBootError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('overview');
  const [state, setState] = useState<BackendState | null>(null);
  const [memory, setMemory] = useState<MemoryEntry[]>([]);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [timers, setTimers] = useState<TimerRecord[]>([]);
  const [alarms, setAlarms] = useState<AlarmRecord[]>([]);
  const [todos, setTodos] = useState<TodoRecord[]>([]);
  const [recipes, setRecipes] = useState<AppRecipe[]>([]);
  const [supported, setSupported] = useState<SupportedSkills | null>(null);
  const [windowsList, setWindowsList] = useState<DesktopWindow[]>([]);
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [voiceAutoSend, setVoiceAutoSend] = useState(false);
  const [continuousLoop, setContinuousLoop] = useState(false);
  const [newTodoTitle, setNewTodoTitle] = useState('');
  const [newTimerMin, setNewTimerMin] = useState('5');
  const [newTimerLabel, setNewTimerLabel] = useState('');
  const [newAlarmTime, setNewAlarmTime] = useState('07:30');
  const [newAlarmLabel, setNewAlarmLabel] = useState('');
  const [nowMs, setNowMs] = useState(() => Date.now());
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
  const [composerMode, setComposerMode] = useState<ComposerMode>('chat');
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voiceActive, setVoiceActive] = useState(false);
  const [connStatus, setConnStatus] = useState<ConnStatus>('disconnected');
  const [chat, setChat] = useState<ChatEntry[]>([]);
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const seenTaskIdsRef = useRef<Set<string>>(new Set());
  const sendTextRef = useRef<((text: string) => Promise<void>) | null>(null);
  const recognitionRef = useRef<{ stop: () => void } | null>(null);
  const continuousLoopRef = useRef(false);
  const ttsSpeakingRef = useRef(false);
  const startVoiceRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    continuousLoopRef.current = continuousLoop;
  }, [continuousLoop]);

  const speakText = useCallback(
    (text: string) => {
      if (!ttsEnabled || typeof window === 'undefined' || !('speechSynthesis' in window)) return;
      const clean = text.replace(/\bDONE\b/g, '').replace(/[*_`#]+/g, '').trim();
      if (!clean) return;
      try {
        // Echo guard: pause mic while ASTA is speaking
        ttsSpeakingRef.current = true;
        try {
          recognitionRef.current?.stop();
        } catch {
          // Ignore stop errors
        }
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(clean.slice(0, 400));
        utter.rate = 1.02;
        const resume = () => {
          ttsSpeakingRef.current = false;
          if (continuousLoopRef.current) {
            window.setTimeout(() => startVoiceRef.current?.(), 300);
          }
        };
        utter.onend = resume;
        utter.onerror = resume;
        window.speechSynthesis.speak(utter);
      } catch {
        ttsSpeakingRef.current = false;
      }
    },
    [ttsEnabled],
  );

  const stopVoice = useCallback(() => {
    try {
      recognitionRef.current?.stop();
    } catch {
      // Ignore stop errors if recognition already ended
    }
    try {
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }
    } catch {
      // Ignore cancel errors
    }
    recognitionRef.current = null;
    setVoiceActive(false);
  }, []);

  const startVoiceSession = useCallback(() => {
    if (ttsSpeakingRef.current || recognitionRef.current) return;
    const win = window as unknown as {
      SpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        continuous: boolean;
        onresult: (ev: {
          resultIndex: number;
          results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>;
        }) => void;
        onerror: (ev: { error: string }) => void;
        onend: () => void;
        start: () => void;
        stop: () => void;
      };
      webkitSpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        continuous: boolean;
        onresult: (ev: {
          resultIndex: number;
          results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>;
        }) => void;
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
    rec.continuous = continuousLoopRef.current;
    rec.onresult = (ev) => {
      let phrase = '';
      let isFinal = false;
      const startIdx = typeof ev.resultIndex === 'number' ? ev.resultIndex : 0;
      for (let i = startIdx; i < ev.results.length; i += 1) {
        phrase += ev.results[i][0].transcript;
        if (ev.results[i].isFinal) isFinal = true;
      }
      const cleaned = phrase.trim();
      setPrompt(cleaned);
      if (isFinal && cleaned) {
        const low = cleaned.toLowerCase().replace(/[^a-z\s]/g, '').trim();
        if (low === 'stop listening' || low === 'stop voice') {
          setContinuousLoop(false);
          continuousLoopRef.current = false;
          setVoiceNote('Hands-free voice stopped.');
          stopVoice();
          return;
        }
        if (voiceAutoSend || continuousLoopRef.current) {
          setVoiceNote(`Voice sent: "${cleaned}"`);
          if (!continuousLoopRef.current) {
            stopVoice();
          }
          void sendTextRef.current?.(cleaned);
        } else {
          setVoiceNote('Review transcript and click Send to confirm.');
        }
      }
    };
    rec.onerror = (ev) => {
      if (ev.error === 'no-speech' && continuousLoopRef.current) return;
      setVoiceNote(`Voice error: ${ev.error}`);
      stopVoice();
    };
    rec.onend = () => {
      recognitionRef.current = null;
      if (continuousLoopRef.current && !ttsSpeakingRef.current) {
        // Keep continuous hands-free session alive across browser timeouts
        window.setTimeout(() => startVoiceRef.current?.(), 300);
      } else {
        setVoiceActive(false);
      }
    };
    recognitionRef.current = rec;
    setVoiceNote(
      continuousLoopRef.current
        ? 'Hands-free listening active — say "stop listening" to stop.'
        : 'Listening... speak now.',
    );
    setVoiceActive(true);
    try {
      rec.start();
    } catch {
      recognitionRef.current = null;
      setVoiceActive(false);
    }
  }, [voiceAutoSend, stopVoice]);

  useEffect(() => {
    startVoiceRef.current = startVoiceSession;
  }, [startVoiceSession]);

  const toggleVoice = useCallback(() => {
    if (voiceActive) {
      setContinuousLoop(false);
      continuousLoopRef.current = false;
      stopVoice();
      return;
    }
    startVoiceSession();
  }, [voiceActive, stopVoice, startVoiceSession]);

  const refresh = useCallback(async (token: string) => {
    try {
      const client = new DashboardApiClient(token);
      const [st, mem, prov, tmrs, alms, tds, wins, rcps, sup] = await Promise.all([
        client.fetchState(),
        client.listMemory(),
        client.listProviders(),
        client.listTimers(),
        client.listAlarms(),
        client.listTodos(),
        client.listWindows(),
        client.listRecipes(),
        client.listSupportedSkills(),
      ]);
      setState(st);
      if (typeof st.screen_capture_authorized === 'boolean') {
        setScreenAuthorized(st.screen_capture_authorized);
        if (!st.screen_capture_authorized) {
          setScreenPreview(null);
          setLiveFeed(false);
        }
      }
      setMemory(mem.entries);
      setProviders(prov.providers);
      setTimers(tmrs.timers);
      setAlarms(alms.alarms);
      setTodos(tds.todos);
      setWindowsList(wins.windows);
      setRecipes(rcps.recipes);
      setSupported(sup);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to connect to backend');
    }
  }, []);

  const connectLocal = useCallback(async () => {
    setBooting(true);
    setBootError(null);
    try {
      const res = await fetch('http://127.0.0.1:8000/api/local-session');
      if (!res.ok) {
        throw new Error(`Could not connect to local Brain (${res.status}). Start scripts\\dev.ps1 and retry.`);
      }
      const data = (await res.json()) as { token?: string };
      if (!data.token) {
        throw new Error('Local Brain did not return a session token.');
      }
      setActiveToken(data.token);
    } catch (err) {
      setBootError(
        err instanceof Error
          ? err.message
          : 'Could not reach local Brain at http://127.0.0.1:8000.',
      );
    } finally {
      setBooting(false);
    }
  }, []);

  useEffect(() => {
    void connectLocal();
  }, [connectLocal]);

  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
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
          const tid = msg.payload?.task_id;
          const rawText =
            msg.payload?.reason || `Task ${tid ?? ''} -> ${msg.payload?.state ?? ''}`;
          setChat((prev) =>
            upsertChatByTaskId(prev, {
              id: crypto.randomUUID(),
              taskId: tid,
              role: 'assistant',
              text: cleanAssistantText(rawText),
              state: msg.payload?.state,
              timestamp: msg.timestamp,
            }),
          );
          if (tid) seenTaskIdsRef.current.add(tid);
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

  const handleToggleScreen = async () => {
    if (!activeToken) return;
    const next = !screenAuthorized;
    try {
      const res = await new DashboardApiClient(activeToken).setScreenPermission(next);
      setScreenAuthorized(res.authorized);
      if (!res.authorized) {
        setScreenPreview(null);
        setLiveFeed(false);
      } else {
        const frame = await new DashboardApiClient(activeToken).fetchScreenPreview();
        setScreenPreview(frame);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Screen permission update failed');
    }
  };

  const handleCaptureFrame = async () => {
    if (!activeToken || !screenAuthorized) return;
    try {
      const frame = await new DashboardApiClient(activeToken).fetchScreenPreview();
      setScreenPreview(frame);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Capture failed');
    }
  };

  const sendMessageText = useCallback(
    async (rawText: string) => {
      const text = rawText.trim();
      if (!activeToken || !text || isSending) return;
      setPrompt('');
      setIsSending(true);
      setChat((prev) => [
        ...prev,
        { id: crypto.randomUUID(), role: 'user', text, timestamp: new Date().toISOString() },
      ]);
      try {
        const client = new DashboardApiClient(activeToken);
        if (composerMode === 'agent') {
          const res = await client.runAgent(text, 5, screenAuthorized);
          seenTaskIdsRef.current.add(res.task_id);
          setChat((prev) =>
            upsertChatByTaskId(prev, {
              id: crypto.randomUUID(),
              taskId: res.task_id,
              role: 'assistant',
              text: cleanAssistantText(res.summary),
              state: res.state,
              providerBadge: `agent · ${res.execution_mode}`,
              screenShared: screenAuthorized,
              steps: res.steps,
              timestamp: new Date().toISOString(),
            }),
          );
          speakText(cleanAssistantText(res.summary));
        } else {
          const res = await client.submitTask(text);
          seenTaskIdsRef.current.add(res.task_id);
          const badge =
            res.provider_id && res.model_id ? `${res.provider_id} · ${res.model_id}` : undefined;
          setChat((prev) =>
            upsertChatByTaskId(prev, {
              id: crypto.randomUUID(),
              taskId: res.task_id,
              role: 'assistant',
              text: cleanAssistantText(res.summary),
              state: res.state,
              providerBadge: badge,
              screenShared: res.screen_shared,
              receipts: res.receipts,
              timestamp: new Date().toISOString(),
            }),
          );
          speakText(cleanAssistantText(res.summary));
        }
        setError(null);
        await refresh(activeToken);
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Request failed';
        setError(msg);
        setChat((prev) => [
          ...prev,
          {
            id: crypto.randomUUID(),
            role: 'system',
            text: msg,
            state: 'ERROR',
            timestamp: new Date().toISOString(),
          },
        ]);
      } finally {
        setIsSending(false);
      }
    },
    [activeToken, composerMode, isSending, refresh, screenAuthorized, speakText],
  );

  useEffect(() => {
    sendTextRef.current = sendMessageText;
  }, [sendMessageText]);

  const handleSubmitTask = async (e: React.FormEvent) => {
    e.preventDefault();
    await sendMessageText(prompt);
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
              className={`px-2 py-1 rounded text-[11px] font-medium ${connStatus === 'connected'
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
              className={`px-2.5 py-1.5 rounded text-xs font-semibold border ${state?.execution_mode === 'live'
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
          <div className="w-full max-w-md rounded-xl border border-slate-800 bg-slate-900 p-6 space-y-4 text-center">
            <h2 className="text-base font-semibold">
              {booting ? 'Connecting to ASTA Brain...' : 'Waiting for ASTA Brain'}
            </h2>
            <p className="text-xs text-slate-400">
              {bootError ?? 'Opening your local loopback session automatically.'}
            </p>
            {!booting && (
              <button
                type="button"
                onClick={() => void connectLocal()}
                className="w-full rounded bg-indigo-600 hover:bg-indigo-500 py-2 text-sm font-medium"
              >
                Retry Connection
              </button>
            )}
          </div>
        </main>
      ) : (
        <div className="flex-1 flex flex-col md:flex-row">
          <nav className="border-b md:border-b-0 md:border-r border-slate-800 p-2 md:w-48 flex md:flex-col gap-1 overflow-x-auto">
            {(
              [
                { id: 'overview', label: 'Assistant' },
                { id: 'tasks', label: 'Tasks & Apps' },
                { id: 'approvals', label: 'Approvals' },
                { id: 'providers', label: 'Settings' },
              ] as Array<{ id: Tab; label: string }>
            ).map((item) => {
              const isSettingsGroup =
                item.id === 'providers' &&
                ['screen', 'providers', 'devices', 'memory', 'security'].includes(tab);
              const active = tab === item.id || isSettingsGroup;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className={`px-3 py-2 rounded text-left text-xs font-medium whitespace-nowrap flex items-center justify-between ${active ? 'bg-indigo-600 text-white' : 'text-slate-300 hover:bg-slate-900'
                    }`}
                >
                  <span>{item.label}</span>
                  {item.id === 'approvals' && pendingCount > 0 && (
                    <span className="ml-2 rounded-full bg-amber-500 text-slate-950 px-1.5 py-0.5 text-[10px] font-bold">
                      {pendingCount}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <main className="flex-1 p-4 space-y-4 overflow-y-auto">
            {error && (
              <div className="rounded border border-red-700 bg-red-950/60 px-3 py-2 text-xs text-red-200">
                {error}
              </div>
            )}

            {['screen', 'providers', 'devices', 'memory', 'security'].includes(tab) && (
              <div className="flex flex-wrap gap-1.5 border-b border-slate-800 pb-2">
                {(['providers', 'screen', 'memory', 'devices', 'security'] as Tab[]).map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setTab(st)}
                    className={`px-3 py-1 rounded text-xs font-medium capitalize ${tab === st ? 'bg-slate-700 text-white' : 'bg-slate-900 text-slate-400 hover:text-slate-200'
                      }`}
                  >
                    {st}
                  </button>
                ))}
              </div>
            )}

            {tab === 'overview' && (
              <div className="space-y-4">
                <section className="rounded-lg border border-slate-800 bg-slate-900 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    {screenPreview ? (
                      <img
                        src={screenPreview.image_data_url}
                        alt="Live screen thumbnail"
                        onClick={() => setTab('screen')}
                        className="h-14 w-24 rounded border border-slate-700 object-cover bg-black cursor-pointer shrink-0"
                        title="Open full Screen tab"
                      />
                    ) : (
                      <div className="h-14 w-24 rounded border border-dashed border-slate-700 bg-slate-950 flex items-center justify-center text-[10px] text-slate-500 shrink-0">
                        {screenAuthorized ? 'No frame' : 'Screen off'}
                      </div>
                    )}
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          className={`inline-block h-2 w-2 rounded-full ${screenAuthorized ? 'bg-emerald-400' : 'bg-slate-600'
                            }`}
                        />
                        <span className="text-xs font-semibold">
                          {screenAuthorized ? 'Screen Sharing: ON' : 'Screen Sharing: OFF'}
                        </span>
                        {screenAuthorized && liveFeed && (
                          <span className="rounded bg-amber-900/60 border border-amber-700 px-1.5 py-0.5 text-[10px] text-amber-200">
                            LIVE
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-400 truncate max-w-md">
                        {screenAuthorized
                          ? screenPreview
                            ? `${screenPreview.window_title || 'Active desktop'} · ${screenPreview.element_count} UI elements · ${screenPreview.redacted_password_count} passwords redacted`
                            : 'Authorized — click Snap or send a message to share your screen with ASTA.'
                          : 'Turn on screen sharing so ASTA can see your screen and help directly.'}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void handleToggleScreen()}
                      className={`px-3 py-1.5 rounded text-xs font-medium ${screenAuthorized
                        ? 'bg-emerald-600 hover:bg-emerald-500 text-white'
                        : 'bg-indigo-600 hover:bg-indigo-500 text-white'
                        }`}
                    >
                      {screenAuthorized ? 'Stop Sharing' : 'Share Screen: ON'}
                    </button>
                    <button
                      type="button"
                      disabled={!screenAuthorized}
                      onClick={() => setLiveFeed((v) => !v)}
                      className={`px-2.5 py-1.5 rounded text-xs font-medium disabled:opacity-40 ${liveFeed ? 'bg-amber-600 text-white' : 'bg-slate-800 text-slate-200 hover:bg-slate-700'
                        }`}
                    >
                      {liveFeed ? 'Live: ON' : 'Live Feed'}
                    </button>
                    <button
                      type="button"
                      disabled={!screenAuthorized}
                      onClick={() => void handleCaptureFrame()}
                      className="px-2.5 py-1.5 rounded bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-xs font-medium"
                    >
                      Snap
                    </button>
                  </div>
                </section>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 flex flex-col gap-3 min-h-[400px]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h2 className="text-sm font-semibold">Chat &amp; Voice Controls</h2>
                      <div className="flex items-center gap-2">
                        <div className="inline-flex rounded border border-slate-700 bg-slate-950 p-0.5 text-[11px]">
                          <button
                            type="button"
                            onClick={() => setComposerMode('chat')}
                            className={`px-2 py-0.5 rounded font-medium ${composerMode === 'chat' ? 'bg-indigo-600 text-white' : 'text-slate-400 hover:text-slate-200'
                              }`}
                          >
                            Chat
                          </button>
                          <button
                            type="button"
                            onClick={() => setComposerMode('agent')}
                            className={`px-2 py-0.5 rounded font-medium ${composerMode === 'agent' ? 'bg-amber-600 text-white' : 'text-slate-400 hover:text-slate-200'
                              }`}
                          >
                            Agent
                          </button>
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            const next = !ttsEnabled;
                            setTtsEnabled(next);
                            if (next && typeof window !== 'undefined' && 'speechSynthesis' in window) {
                              // Unlock browser speech synthesis inside user gesture
                              window.speechSynthesis.cancel();
                              const u = new SpeechSynthesisUtterance('Voice reply on.');
                              window.speechSynthesis.speak(u);
                            }
                          }}
                          className={`px-2.5 py-1 rounded text-[11px] font-medium ${ttsEnabled ? 'bg-indigo-600 text-white' : 'bg-slate-800 text-slate-300'
                            }`}
                          title="Speak ASTA replies aloud"
                        >
                          {ttsEnabled ? 'Voice Reply: ON' : 'Voice Reply: OFF'}
                        </button>
                        <button
                          type="button"
                          onClick={() => setVoiceAutoSend((v) => !v)}
                          className={`px-2.5 py-1 rounded text-[11px] font-medium ${voiceAutoSend ? 'bg-amber-600 text-white' : 'bg-slate-800 text-slate-300'
                            }`}
                          title="Automatically send voice commands when you finish speaking"
                        >
                          {voiceAutoSend ? 'Auto-Send: ON' : 'Auto-Send: OFF'}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            const next = !continuousLoop;
                            setContinuousLoop(next);
                            continuousLoopRef.current = next;
                            if (next) {
                              setVoiceAutoSend(true);
                              if (!voiceActive) startVoiceSession();
                            } else {
                              stopVoice();
                            }
                          }}
                          className={`px-2.5 py-1 rounded text-[11px] font-medium ${continuousLoop ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-300'
                            }`}
                          title="Keep listening continuously for multi-turn voice commands"
                        >
                          {continuousLoop ? 'Hands-Free: ON' : 'Hands-Free: OFF'}
                        </button>
                        <button
                          type="button"
                          onClick={toggleVoice}
                          className={`px-2.5 py-1 rounded text-[11px] font-medium ${voiceActive ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-300'
                            }`}
                        >
                          {voiceActive ? 'Listening (Stop)' : 'Voice Input'}
                        </button>
                      </div>
                    </div>
                    {voiceNote && <p className="text-[11px] text-amber-300">{voiceNote}</p>}

                    <div className="flex-1 rounded border border-slate-800 bg-slate-950 p-3 space-y-2.5 overflow-y-auto max-h-80 text-xs">
                      {chat.length === 0 ? (
                        <p className="text-slate-500">
                          Turn on <strong>Share Screen</strong> above and ask &quot;What&apos;s on my screen?&quot;,
                          or switch to <strong>Agent</strong> mode for step-by-step desktop tasks.
                        </p>
                      ) : (
                        chat.map((entry) => (
                          <div
                            key={entry.id}
                            className={`rounded px-3 py-2 ${entry.role === 'user'
                              ? 'bg-indigo-950/70 border border-indigo-800/60 text-indigo-100'
                              : entry.role === 'system'
                                ? 'bg-red-950/60 border border-red-800/60 text-red-200'
                                : 'bg-slate-900 border border-slate-800 text-slate-100'
                              }`}
                          >
                            <div className="flex flex-wrap justify-between items-center gap-1 text-[10px] text-slate-400 mb-1">
                              <div className="flex items-center gap-1.5">
                                <span className="uppercase font-semibold">
                                  {entry.role === 'assistant' ? 'ASTA' : entry.role}
                                </span>
                                {entry.screenShared && (
                                  <span className="rounded bg-emerald-950 border border-emerald-800 px-1.5 py-0.5 text-emerald-300">
                                    screen shared
                                  </span>
                                )}
                                {entry.providerBadge && (
                                  <span className="text-slate-500">{entry.providerBadge}</span>
                                )}
                              </div>
                              {entry.state && <span className="font-mono text-indigo-300">{entry.state}</span>}
                            </div>
                            <p className="whitespace-pre-wrap leading-relaxed">{entry.text}</p>
                            {entry.receipts && entry.receipts.length > 0 && (
                              <div className="mt-2 flex flex-wrap gap-1.5 border-t border-slate-800 pt-2">
                                {entry.receipts.map((r, ri) => (
                                  <span
                                    key={ri}
                                    className={`rounded px-1.5 py-0.5 text-[10px] border ${r.status === 'rejected'
                                      ? 'bg-red-950/60 border-red-800 text-red-300'
                                      : 'bg-emerald-950/60 border-emerald-800 text-emerald-300'
                                      }`}
                                  >
                                    {r.kind}: {r.status}
                                  </span>
                                ))}
                              </div>
                            )}
                            {entry.steps &&
                              entry.steps.filter((s) => !(s.action_type === 'DONE' || s.action_type === 'ASK_USER')).length > 0 && (
                                <ol className="mt-2 space-y-1 border-t border-slate-800 pt-2 text-[11px]">
                                  {entry.steps
                                    .filter((s) => !(s.action_type === 'DONE' || s.action_type === 'ASK_USER'))
                                    .map((s) => (
                                      <li key={s.step_index} className="rounded bg-slate-950 px-2 py-1 border border-slate-800/80">
                                        <div className="flex justify-between">
                                          <span className="font-mono text-amber-300">
                                            #{s.step_index} {s.action_type}
                                          </span>
                                          <span className="text-slate-400">{s.status}</span>
                                        </div>
                                        {s.observation && <p className="text-slate-300 mt-0.5">{s.observation}</p>}
                                      </li>
                                    ))}
                                </ol>
                              )}
                          </div>
                        ))
                      )}
                      {isSending && (
                        <div className="rounded bg-slate-900 border border-slate-800 px-3 py-2 text-slate-400 italic">
                          {composerMode === 'agent'
                            ? 'Observing screen and running agent steps...'
                            : screenAuthorized
                              ? 'Looking at your screen and thinking...'
                              : 'Thinking...'}
                        </div>
                      )}
                    </div>

                    <form onSubmit={handleSubmitTask} className="flex gap-2">
                      <input
                        value={prompt}
                        onChange={(e) => setPrompt(e.target.value)}
                        placeholder={
                          composerMode === 'agent'
                            ? 'Describe a desktop task for Agent mode...'
                            : screenAuthorized
                              ? 'Ask anything about your screen or chat naturally...'
                              : 'Message ASTA...'
                        }
                        className="flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm"
                      />
                      <button
                        type="submit"
                        disabled={isSending}
                        className={`px-4 py-1.5 rounded text-xs font-medium disabled:opacity-50 ${composerMode === 'agent'
                          ? 'bg-amber-600 hover:bg-amber-500 text-white'
                          : 'bg-indigo-600 hover:bg-indigo-500 text-white'
                          }`}
                      >
                        {isSending ? 'Working...' : composerMode === 'agent' ? 'Run' : 'Send'}
                      </button>
                    </form>
                  </section>

                  <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-2">
                    <h2 className="text-sm font-semibold">Live Task Timeline ({state?.tasks.length ?? 0})</h2>
                    {state?.tasks.length ? (
                      <ul className="space-y-2 text-xs max-h-96 overflow-y-auto">
                        {state.tasks.map((t) => (
                          <li key={t.task_id} className="rounded bg-slate-950 border border-slate-800 px-3 py-2 space-y-1">
                            <div className="flex justify-between items-center">
                              <span className="font-medium">{t.task_id}</span>
                              <span className="font-mono text-indigo-300">{t.state}</span>
                            </div>
                            {t.summary && (
                              <p className="text-slate-300 whitespace-pre-wrap">{cleanAssistantText(t.summary)}</p>
                            )}
                            <p className="text-[10px] text-slate-500">{t.updated_at}</p>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-xs text-slate-400">No tasks yet.</p>
                    )}
                  </section>
                </div>
              </div>
            )}

            {tab === 'tasks' && (
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3">
                  <h2 className="text-sm font-semibold">Timers ({timers.length})</h2>
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      const mins = Math.max(1, Number(newTimerMin) || 5);
                      await new DashboardApiClient(activeToken).createTimer(
                        newTimerLabel.trim() || `${mins}m timer`,
                        mins * 60,
                      );
                      setNewTimerLabel('');
                      await refresh(activeToken);
                    }}
                    className="flex gap-2 text-xs"
                  >
                    <input
                      value={newTimerLabel}
                      onChange={(e) => setNewTimerLabel(e.target.value)}
                      placeholder="Label (e.g. Tea)"
                      className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1.5"
                    />
                    <input
                      type="number"
                      min={1}
                      max={1440}
                      value={newTimerMin}
                      onChange={(e) => setNewTimerMin(e.target.value)}
                      className="w-16 rounded border border-slate-700 bg-slate-950 px-2 py-1.5"
                    />
                    <button type="submit" className="px-3 py-1.5 rounded bg-indigo-600 text-white font-medium">
                      Start
                    </button>
                  </form>
                  <div className="space-y-1.5 text-xs">
                    {timers.length ? (
                      timers.map((tm) => (
                        <div key={tm.timer_id} className="flex justify-between items-center rounded bg-slate-950 border border-slate-800 px-3 py-2">
                          <div>
                            <p className="font-medium">{tm.label}</p>
                            <p className="text-[11px] font-mono text-amber-300">
                              {tm.status === 'running' ? formatRemaining(tm.ends_at, nowMs) : tm.status}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={async () => {
                              await new DashboardApiClient(activeToken).deleteTimer(tm.timer_id);
                              await refresh(activeToken);
                            }}
                            className="text-red-400 hover:underline"
                          >
                            Remove
                          </button>
                        </div>
                      ))
                    ) : (
                      <p className="text-slate-400">Try: &quot;set a 5 minute timer for tea&quot;.</p>
                    )}
                  </div>
                </section>

                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3">
                  <h2 className="text-sm font-semibold">Alarms ({alarms.length})</h2>
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      if (!newAlarmTime) return;
                      await new DashboardApiClient(activeToken).createAlarm(
                        newAlarmLabel.trim() || `Alarm ${newAlarmTime}`,
                        newAlarmTime,
                        'daily',
                      );
                      setNewAlarmLabel('');
                      await refresh(activeToken);
                    }}
                    className="flex gap-2 text-xs"
                  >
                    <input
                      type="time"
                      value={newAlarmTime}
                      onChange={(e) => setNewAlarmTime(e.target.value)}
                      className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5"
                    />
                    <input
                      value={newAlarmLabel}
                      onChange={(e) => setNewAlarmLabel(e.target.value)}
                      placeholder="Label"
                      className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1.5"
                    />
                    <button type="submit" className="px-3 py-1.5 rounded bg-indigo-600 text-white font-medium">
                      Add
                    </button>
                  </form>
                  <div className="space-y-1.5 text-xs">
                    {alarms.length ? (
                      alarms.map((a) => (
                        <div key={a.alarm_id} className="flex justify-between items-center rounded bg-slate-950 border border-slate-800 px-3 py-2">
                          <div>
                            <p className="font-mono font-semibold">{a.time_hhmm} · {a.label}</p>
                            <p className="text-[10px] text-slate-400">{a.recurrence}</p>
                          </div>
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={async () => {
                                await new DashboardApiClient(activeToken).toggleAlarm(a.alarm_id, !a.enabled);
                                await refresh(activeToken);
                              }}
                              className={a.enabled ? 'text-emerald-400' : 'text-slate-500'}
                            >
                              {a.enabled ? 'ON' : 'OFF'}
                            </button>
                            <button
                              type="button"
                              onClick={async () => {
                                await new DashboardApiClient(activeToken).deleteAlarm(a.alarm_id);
                                await refresh(activeToken);
                              }}
                              className="text-red-400 hover:underline"
                            >
                              Delete
                            </button>
                          </div>
                        </div>
                      ))
                    ) : (
                      <p className="text-slate-400">Try: &quot;set an alarm for 7:30 am&quot;.</p>
                    )}
                  </div>
                </section>

                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3">
                  <h2 className="text-sm font-semibold">Daily Tasks ({todos.length})</h2>
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      if (!newTodoTitle.trim()) return;
                      await new DashboardApiClient(activeToken).createTodo(newTodoTitle.trim());
                      setNewTodoTitle('');
                      await refresh(activeToken);
                    }}
                    className="flex gap-2 text-xs"
                  >
                    <input
                      value={newTodoTitle}
                      onChange={(e) => setNewTodoTitle(e.target.value)}
                      placeholder="Add a daily task..."
                      className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1.5"
                    />
                    <button type="submit" className="px-3 py-1.5 rounded bg-indigo-600 text-white font-medium">
                      Add
                    </button>
                  </form>
                  <div className="space-y-1.5 text-xs">
                    {todos.length ? (
                      todos.map((td) => (
                        <div key={td.todo_id} className="flex justify-between items-center rounded bg-slate-950 border border-slate-800 px-3 py-2 gap-2">
                          <label className="flex items-center gap-2 min-w-0 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={td.completed}
                              onChange={async () => {
                                await new DashboardApiClient(activeToken).toggleTodo(td.todo_id, !td.completed);
                                await refresh(activeToken);
                              }}
                            />
                            <span className={td.completed ? 'line-through text-slate-500 truncate' : 'truncate'}>
                              {td.title}
                            </span>
                          </label>
                          <button
                            type="button"
                            onClick={async () => {
                              await new DashboardApiClient(activeToken).deleteTodo(td.todo_id);
                              await refresh(activeToken);
                            }}
                            className="text-red-400 hover:underline shrink-0"
                          >
                            Delete
                          </button>
                        </div>
                      ))
                    ) : (
                      <p className="text-slate-400">Try: &quot;add finish report to daily tasks&quot;.</p>
                    )}
                  </div>
                </section>

                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3 lg:col-span-3">
                  <h2 className="text-sm font-semibold">Learned App Recipes ({recipes.length})</h2>
                  {recipes.length ? (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs">
                      {recipes.map((r) => (
                        <div key={r.recipe_id} className="rounded bg-slate-950 border border-slate-800 p-3 space-y-1">
                          <div className="flex justify-between items-center gap-2">
                            <span className="font-semibold truncate">{r.app_name} · {r.goal_pattern}</span>
                            <button
                              type="button"
                              onClick={async () => {
                                await new DashboardApiClient(activeToken).deleteRecipe(r.recipe_id);
                                await refresh(activeToken);
                              }}
                              className="text-red-400 hover:underline shrink-0"
                            >
                              Delete
                            </button>
                          </div>
                          <p className="text-[11px] text-slate-400">
                            <span className="text-emerald-400">{r.success_count} ok</span> ·{' '}
                            <span className="text-red-400">{r.failure_count} fail</span>
                          </p>
                          {r.steps.length > 0 && (
                            <p className="text-[11px] font-mono text-indigo-300 truncate">{r.steps.join(' -> ')}</p>
                          )}
                          {r.last_error && <p className="text-[10px] text-amber-300 truncate">Last error: {r.last_error}</p>}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-slate-400">
                      No learned recipes yet. Successful multi-step agent runs are recorded here so ASTA reuses what works.
                    </p>
                  )}
                </section>

                <section className="rounded-lg border border-slate-800 bg-slate-900 p-4 space-y-3 lg:col-span-3">
                  <h2 className="text-sm font-semibold">Supported Apps &amp; Websites (Direct Launch)</h2>
                  {supported ? (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                      <div className="rounded bg-slate-950 border border-slate-800 p-3 space-y-1.5">
                        <h3 className="font-semibold text-emerald-300">Built-in Apps ({supported.apps.length})</h3>
                        <p className="text-slate-300 leading-relaxed">{supported.apps.join(', ')}</p>
                      </div>
                      <div className="rounded bg-slate-950 border border-slate-800 p-3 space-y-1.5">
                        <h3 className="font-semibold text-indigo-300">Websites ({supported.websites.length})</h3>
                        <p className="text-slate-300 leading-relaxed">{supported.websites.join(', ')} (+ any https:// URL or domain)</p>
                      </div>
                      <div className="rounded bg-slate-950 border border-slate-800 p-3 space-y-1.5">
                        <h3 className="font-semibold text-amber-300">
                          Installed PC Apps ({supported.installed_apps?.length ?? 0})
                        </h3>
                        <p className="text-slate-300 leading-relaxed max-h-28 overflow-y-auto">
                          {supported.installed_apps?.length
                            ? supported.installed_apps.join(', ')
                            : 'No Start Menu shortcuts discovered.'}
                        </p>
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-slate-400">Loading supported apps &amp; websites...</p>
                  )}
                  <p className="text-[11px] text-slate-500">
                    Try &quot;open instagram&quot;, &quot;search cats on youtube&quot;, or &quot;google fastapi&quot;. Unsafe schemes (file://, javascript:) and admin shells stay blocked.
                  </p>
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
                      className={`px-3 py-1.5 rounded text-xs font-medium ${screenAuthorized ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-300'
                        }`}
                    >
                      {screenAuthorized ? 'Screen Capture: ON' : 'Screen Capture: OFF'}
                    </button>
                    <button
                      type="button"
                      disabled={!screenAuthorized}
                      onClick={() => setLiveFeed((v) => !v)}
                      className={`px-3 py-1.5 rounded text-xs font-medium disabled:opacity-40 ${liveFeed ? 'bg-amber-600 text-white' : 'bg-slate-800 text-slate-200 hover:bg-slate-700'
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
                    {windowsList.length > 0 && (
                      <div className="rounded bg-slate-950 border border-slate-800 p-3 space-y-1.5">
                        <h3 className="text-xs font-semibold text-slate-300">
                          Visible Open Windows ({windowsList.length})
                        </h3>
                        <ul className="max-h-36 overflow-y-auto space-y-1 text-[11px] text-slate-400">
                          {windowsList.map((w) => (
                            <li key={w.hwnd} className="truncate">
                              • {w.title}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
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
                      setProvModel(next === 'gemini' ? 'gemini-2.0-flash' : 'openrouter/free');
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

                <div className="space-y-1.5 text-xs">
                  {providers.length ? (
                    providers.map((p) => (
                      <div key={p.provider_id} className="flex flex-wrap justify-between items-center gap-2 rounded bg-slate-950 border border-slate-800 px-3 py-2">
                        <div className="min-w-0">
                          <span className="font-medium">{p.provider_id}</span>{' '}
                          <span className="text-slate-400">· {p.model_id}</span>
                          {p.last_error && (
                            <p className="text-[10px] text-amber-300 truncate max-w-md">{p.last_error}</p>
                          )}
                        </div>
                        <div className="flex items-center gap-3">
                          {typeof p.last_latency_ms === 'number' && p.last_latency_ms > 0 && (
                            <span className="text-[10px] font-mono text-slate-400">{p.last_latency_ms}ms</span>
                          )}
                          {typeof p.tokens_used === 'number' && p.tokens_used > 0 && (
                            <span className="text-[10px] font-mono text-slate-400">{p.tokens_used} tok</span>
                          )}
                          <span
                            className={
                              p.status === 'auth_failed' || p.exhausted
                                ? 'text-red-400'
                                : p.status === 'cooldown'
                                  ? 'text-amber-300'
                                  : 'text-emerald-400'
                            }
                          >
                            {p.status && p.status !== 'healthy'
                              ? p.status
                              : `${p.requests_used}/${p.request_limit} reqs`}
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
