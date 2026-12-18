import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertCircle,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  History,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ShieldCheck,
  Sliders,
  Square,
  Terminal,
  Trash2,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { useRegisteredModels, useRegisteredProviders } from '@/hooks/useRegistryData';
import { API_BASE_URL, getSessionToken } from '@/services/apiClient';
import { fetchRequests } from '@/services/observabilityService';

type MainView = 'workbench' | 'history';
type InspectorTab = 'request' | 'response' | 'routing' | 'headers' | 'usage';
type ExecutionState = 'idle' | 'connecting' | 'streaming' | 'completed' | 'interrupted' | 'failed';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  model?: string;
  provider?: string;
  finishReason?: string;
}

interface ExecutionMeta {
  provider: string;
  model: string;
  finishReason: string;
  requestId: string;
  correlationId: string;
  httpStatus: number;
  latencyMs: number;
  ttftMs: number | null;
  promptTokens: number | null;
  completionTokens: number | null;
  totalTokens: number | null;
  estimatedCostUsd: number | null;
  streaming: boolean;
  chunksCount: number;
  routingMode: 'auto' | 'pinned';
  safeHeaders: Record<string, string>;
  rawResponse: unknown;
}

interface ErrorDetails {
  title: string;
  message: string;
  httpStatus?: number;
  requestId?: string;
  nextAction: string;
}

interface HistoryItem {
  request_id: string;
  requested_model: string;
  selected_provider: string | null;
  status: string;
  http_status_code: number;
  total_tokens: number | null;
  is_streaming: boolean;
  requested_at: string;
}

export function PlaygroundPage() {
  const [mainView, setMainView] = useState<MainView>('workbench');
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('routing');

  const providersQuery = useRegisteredProviders();
  const modelsQuery = useRegisteredModels({ status: 'available', include_deprecated: false });

  const allProviders = providersQuery.data?.items ?? [];
  const eligibleProviders = useMemo(
    () =>
      allProviders.filter(
        (p) => !p.requires_billing && p.free_tier_eligible && p.slug !== 'huggingface',
      ),
    [allProviders],
  );
  const availableModels = useMemo(
    () => (modelsQuery.data?.items ?? []).filter((m) => m.is_available),
    [modelsQuery.data],
  );

  // Model selector & configuration
  const [modelSearch, setModelSearch] = useState('');
  const [providerFilter, setProviderFilter] = useState<string>('all');
  const [selectedModel, setSelectedModel] = useState('');
  const [routingMode, setRoutingMode] = useState<'auto' | 'pinned'>('auto');
  const [pinnedProvider, setPinnedProvider] = useState('');
  const [temperature, setTemperature] = useState('0.2');
  const [maxTokens, setMaxTokens] = useState('256');
  const [stream, setStream] = useState(true);
  const [showAdvanced, setShowAdvanced] = useState(false);

  // Conversation & execution
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prompt, setPrompt] = useState('Reply with one short sentence confirming the gateway works.');
  const [execState, setExecState] = useState<ExecutionState>('idle');
  const [meta, setMeta] = useState<ExecutionMeta | null>(null);
  const [lastPayload, setLastPayload] = useState<Record<string, unknown> | null>(null);
  const [errorDetails, setErrorDetails] = useState<ErrorDetails | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // History
  const [historyItems, setHistoryItems] = useState<HistoryItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historySearch, setHistorySearch] = useState('');

  const abortRef = useRef<AbortController | null>(null);

  const filteredModels = useMemo(() => {
    return availableModels.filter((m) => {
      if (providerFilter !== 'all' && m.provider_slug !== providerFilter) return false;
      if (!modelSearch.trim()) return true;
      const q = modelSearch.toLowerCase();
      return (
        m.model_id.toLowerCase().includes(q) ||
        (m.display_name ?? '').toLowerCase().includes(q) ||
        m.provider_slug.toLowerCase().includes(q)
      );
    });
  }, [availableModels, modelSearch, providerFilter]);

  useEffect(() => {
    if (availableModels.length === 0) return;
    setSelectedModel((prev) => {
      if (prev && availableModels.some((m) => m.model_id === prev)) {
        return prev;
      }
      const preferred = availableModels.find((m) => m.model_id === 'qwen2.5:0.5b');
      return preferred ? preferred.model_id : availableModels[0].model_id;
    });
  }, [availableModels]);

  const loadHistory = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const data = await fetchRequests({ limit: 30, offset: 0 });
      setHistoryItems(data.items ?? []);
    } catch (err) {
      setHistoryItems([]);
      setHistoryError(
        err instanceof Error ? err.message : 'Failed to load persisted request history.',
      );
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    if (mainView === 'history') {
      void loadHistory();
    }
  }, [mainView, loadHistory]);

  function copyText(text: string, id: string) {
    void navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 1500);
  }

  function resetConfig() {
    setRoutingMode('auto');
    setPinnedProvider('');
    setTemperature('0.2');
    setMaxTokens('256');
    setStream(true);
  }

  function handleStop() {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
      setExecState('interrupted');
    }
  }

  async function handleSend(e?: React.FormEvent) {
    if (e) e.preventDefault();
    if (!prompt.trim() || !selectedModel.trim() || execState === 'connecting' || execState === 'streaming') {
      return;
    }

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: prompt.trim(),
    };
    const assistantId = `assistant-${Date.now()}`;
    const nextMessages = [...messages, userMsg];
    setMessages([...nextMessages, { id: assistantId, role: 'assistant', content: '' }]);
    setPrompt('');
    setErrorDetails(null);
    setExecState('connecting');

    const controller = new AbortController();
    abortRef.current = controller;

    const tempNum = Math.min(2, Math.max(0, Number(temperature) || 0.2));
    const maxTokNum = Math.min(4096, Math.max(1, Number(maxTokens) || 256));

    const payload: Record<string, unknown> = {
      model: selectedModel.trim(),
      messages: nextMessages.map((m) => ({ role: m.role, content: m.content })),
      temperature: tempNum,
      max_tokens: maxTokNum,
      stream,
    };
    if (routingMode === 'pinned' && pinnedProvider) {
      payload.provider = pinnedProvider;
    }
    setLastPayload(payload);

    const token = getSessionToken();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    const startedAt = performance.now();
    let ttftMs: number | null = null;

    try {
      const response = await fetch(`${API_BASE_URL}/v1/chat/completions`, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
        signal: controller.signal,
      });

      const safeHeaders: Record<string, string> = {};
      ['content-type', 'x-request-id', 'x-correlation-id', 'x-gateway-provider'].forEach((h) => {
        const val = response.headers.get(h);
        if (val) safeHeaders[h] = val;
      });
      const reqId = safeHeaders['x-request-id'] ?? 'n/a';
      const corrId = safeHeaders['x-correlation-id'] ?? 'n/a';

      if (!response.ok) {
        let errMsg = `HTTP ${response.status} ${response.statusText}`;
        try {
          const errJson = (await response.json()) as {
            error?: { message?: string; code?: string };
            detail?: string;
          };
          errMsg = errJson.error?.message ?? errJson.detail ?? errMsg;
        } catch {
          // keep status text
        }
        setMessages(nextMessages);
        setExecState('failed');
        setErrorDetails({
          title: response.status === 401 ? 'Authentication Failure' : response.status === 429 ? 'Rate Limit or Quota Exceeded' : 'Gateway Request Failed',
          message: errMsg,
          httpStatus: response.status,
          requestId: reqId,
          nextAction:
            response.status === 401
              ? 'Sign in or configure a valid Gateway API key.'
              : 'Verify model availability, provider health, or retry after cooldown.',
        });
        return;
      }

      if (!stream) {
        const data = (await response.json()) as {
          model?: string;
          provider?: string;
          choices?: Array<{ message?: { content?: string }; finish_reason?: string }>;
          usage?: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number };
        };
        const content = data.choices?.[0]?.message?.content ?? '';
        const finishReason = data.choices?.[0]?.finish_reason ?? 'stop';
        const latencyMs = Math.round(performance.now() - startedAt);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, content, model: data.model ?? selectedModel, provider: data.provider ?? 'gateway', finishReason }
              : m,
          ),
        );
        setMeta({
          provider: data.provider ?? safeHeaders['x-gateway-provider'] ?? 'gateway',
          model: data.model ?? selectedModel,
          finishReason,
          requestId: reqId,
          correlationId: corrId,
          httpStatus: response.status,
          latencyMs,
          ttftMs: null,
          promptTokens: data.usage?.prompt_tokens ?? null,
          completionTokens: data.usage?.completion_tokens ?? null,
          totalTokens: data.usage?.total_tokens ?? null,
          estimatedCostUsd: 0,
          streaming: false,
          chunksCount: 1,
          routingMode,
          safeHeaders,
          rawResponse: data,
        });
        setExecState('completed');
        return;
      }

      // Real SSE streaming
      setExecState('streaming');
      const reader = response.body?.getReader();
      if (!reader) {
        throw new Error('ReadableStream not supported by browser.');
      }
      const decoder = new TextDecoder();
      let buffer = '';
      let fullText = '';
      let chunksCount = 0;
      let finishReason = 'stop';
      let finalUsage: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number } | null = null;
      let resolvedModel = selectedModel;
      let resolvedProvider = safeHeaders['x-gateway-provider'] ?? 'gateway';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() ?? '';

        for (const rawLine of lines) {
          const line = rawLine.trim();
          if (!line.startsWith('data:')) continue;
          const dataStr = line.slice(5).trim();
          if (dataStr === '[DONE]') continue;
          try {
            const parsed = JSON.parse(dataStr) as {
              model?: string;
              provider?: string;
              choices?: Array<{ delta?: { content?: string }; finish_reason?: string | null }>;
              usage?: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number };
            };
            if (parsed.model) resolvedModel = parsed.model;
            if (parsed.provider) resolvedProvider = parsed.provider;
            const delta = parsed.choices?.[0]?.delta?.content ?? '';
            if (delta) {
              if (ttftMs === null) {
                ttftMs = Math.round(performance.now() - startedAt);
              }
              fullText += delta;
              chunksCount += 1;
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? { ...m, content: fullText, model: resolvedModel, provider: resolvedProvider }
                    : m,
                ),
              );
            }
            if (parsed.choices?.[0]?.finish_reason) {
              finishReason = parsed.choices[0].finish_reason;
            }
            if (parsed.usage) {
              finalUsage = parsed.usage;
            }
          } catch {
            // ignore malformed partial chunk safely
          }
        }
      }

      const latencyMs = Math.round(performance.now() - startedAt);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId ? { ...m, finishReason } : m,
        ),
      );
      setMeta({
        provider: resolvedProvider,
        model: resolvedModel,
        finishReason,
        requestId: reqId,
        correlationId: corrId,
        httpStatus: response.status,
        latencyMs,
        ttftMs,
        promptTokens: finalUsage?.prompt_tokens ?? null,
        completionTokens: finalUsage?.completion_tokens ?? null,
        totalTokens: finalUsage?.total_tokens ?? null,
        estimatedCostUsd: 0,
        streaming: true,
        chunksCount,
        routingMode,
        safeHeaders,
        rawResponse: { streaming: true, chunksCount, finishReason, usage: finalUsage },
      });
      setExecState('completed');
    } catch (err) {
      if ((err as Error).name === 'AbortError') {
        setExecState('interrupted');
        return;
      }
      setMessages(nextMessages);
      setExecState('failed');
      setErrorDetails({
        title: 'Network or Stream Error',
        message: err instanceof Error ? err.message : 'Request failed.',
        nextAction: 'Check gateway connectivity and retry.',
      });
    } finally {
      abortRef.current = null;
    }
  }

  const filteredHistory = useMemo(() => {
    if (!historySearch.trim()) return historyItems;
    const q = historySearch.toLowerCase();
    return historyItems.filter(
      (h) =>
        h.requested_model.toLowerCase().includes(q) ||
        (h.selected_provider ?? '').toLowerCase().includes(q) ||
        h.request_id.toLowerCase().includes(q),
    );
  }, [historyItems, historySearch]);

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-[#E5EBE7] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#172B26]">
            Live Chat Playground
          </h1>
          <p className="mt-1 text-sm text-[#68756F]">
            Test real AI model requests through your gateway, inspect routing decisions and debug
            streaming responses.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant={mainView === 'workbench' ? 'primary' : 'secondary'}
            onClick={() => setMainView('workbench')}
          >
            <Terminal className="mr-1.5 h-4 w-4" />
            Workbench
          </Button>
          <Button
            size="sm"
            variant={mainView === 'history' ? 'primary' : 'secondary'}
            onClick={() => setMainView('history')}
          >
            <History className="mr-1.5 h-4 w-4" />
            Request History
          </Button>
        </div>
      </div>

      {mainView === 'history' ? (
        <Card>
          <div className="flex flex-col gap-3 border-b border-[#E5EBE7] px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-base font-semibold text-[#172B26]">Persisted Request History</h2>
              <p className="text-xs text-[#68756F]">
                Recent gateway executions recorded in PostgreSQL.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[#68756F]" />
                <input
                  type="text"
                  value={historySearch}
                  onChange={(e) => setHistorySearch(e.target.value)}
                  placeholder="Search model, provider, ID..."
                  className="rounded-md border border-[#E5EBE7] py-1.5 pl-8 pr-3 text-xs text-[#172B26]"
                />
              </div>
              <Button size="sm" variant="secondary" onClick={() => void loadHistory()}>
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
          <CardContent>
            {historyLoading ? (
              <Skeleton className="h-32 w-full" />
            ) : historyError ? (
              <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 p-4 text-xs text-red-800">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>{historyError}</span>
              </div>
            ) : filteredHistory.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-6 text-center text-xs text-[#68756F]">
                No persisted gateway requests found.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#E5EBE7] text-[#68756F]">
                      <th className="py-2 pr-3 font-medium">Request ID</th>
                      <th className="py-2 pr-3 font-medium">Model</th>
                      <th className="py-2 pr-3 font-medium">Provider</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                      <th className="py-2 pr-3 font-medium">Tokens</th>
                      <th className="py-2 font-medium">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5EBE7]">
                    {filteredHistory.map((h) => {
                      const rid = h.request_id;
                      return (
                        <tr key={rid}>
                          <td className="py-2 pr-3 font-mono">
                            <button
                              type="button"
                              onClick={() => copyText(rid, rid)}
                              className="flex items-center gap-1 hover:text-[#16835D]"
                              title="Copy Request ID"
                            >
                              {rid.slice(0, 12)}…
                              {copiedId === rid ? (
                                <Check className="h-3 w-3 text-[#16835D]" />
                              ) : (
                                <Copy className="h-3 w-3 text-[#68756F]" />
                              )}
                            </button>
                          </td>
                          <td className="py-2 pr-3 font-mono">{h.requested_model}</td>
                          <td className="py-2 pr-3">{h.selected_provider ?? '—'}</td>
                          <td className="py-2 pr-3">
                            <Badge tone={h.status === 'succeeded' ? 'success' : 'warning'}>
                              {h.status} ({h.http_status_code})
                            </Badge>
                          </td>
                          <td className="py-2 pr-3">
                            {h.total_tokens != null ? `${h.total_tokens}` : '—'}
                          </td>
                          <td className="py-2 text-[#68756F]">
                            {new Date(h.requested_at).toLocaleString()}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      ) : (
        /* 3-PART DEVELOPER WORKBENCH */
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* LEFT: CONFIGURATION (3 cols) */}
          <Card className="lg:col-span-3">
            <div className="flex items-center justify-between border-b border-[#E5EBE7] px-4 py-3">
              <div className="flex items-center gap-1.5 text-sm font-semibold text-[#172B26]">
                <Sliders className="h-4 w-4 text-[#16835D]" />
                Configuration
              </div>
              <button
                type="button"
                onClick={resetConfig}
                className="flex items-center gap-1 text-xs text-[#68756F] hover:text-[#172B26]"
                title="Reset configuration"
              >
                <RotateCcw className="h-3 w-3" />
                Reset
              </button>
            </div>
            <CardContent className="space-y-4">
              {/* Model Selector */}
              <div>
                <div className="flex items-center justify-between">
                  <label className="text-xs font-medium text-[#172B26]">
                    Model ({availableModels.length} available)
                  </label>
                  <button
                    type="button"
                    onClick={() => void modelsQuery.refetch()}
                    className="text-xs text-[#16835D] hover:underline"
                  >
                    Refresh
                  </button>
                </div>
                <div className="mt-1.5 flex gap-1.5">
                  <input
                    type="text"
                    value={modelSearch}
                    onChange={(e) => setModelSearch(e.target.value)}
                    placeholder="Search models..."
                    className="w-full rounded-md border border-[#E5EBE7] px-2.5 py-1.5 text-xs text-[#172B26]"
                  />
                  <select
                    value={providerFilter}
                    onChange={(e) => setProviderFilter(e.target.value)}
                    className="rounded-md border border-[#E5EBE7] px-2 py-1.5 text-xs text-[#172B26]"
                  >
                    <option value="all">All</option>
                    {eligibleProviders.map((p) => (
                      <option key={p.slug} value={p.slug}>
                        {p.slug}
                      </option>
                    ))}
                  </select>
                </div>

                {modelsQuery.isLoading ? (
                  <Skeleton className="mt-2 h-9 w-full" />
                ) : filteredModels.length === 0 ? (
                  <div className="mt-2 rounded-md border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-3 text-xs text-[#68756F]">
                    0 Available Model(s). Run Model Discovery or verify Ollama/Groq connectivity.
                  </div>
                ) : (
                  <select
                    value={selectedModel}
                    onChange={(e) => setSelectedModel(e.target.value)}
                    className="mt-2 w-full rounded-md border border-[#E5EBE7] bg-white px-2.5 py-2 font-mono text-xs text-[#172B26]"
                  >
                    {filteredModels.map((m) => (
                      <option key={m.model_id} value={m.model_id}>
                        {m.model_id} ({m.provider_slug})
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {/* Provider Routing Mode */}
              <div>
                <label className="block text-xs font-medium text-[#172B26]">Provider Routing</label>
                <div className="mt-1.5 grid grid-cols-2 gap-1.5">
                  <button
                    type="button"
                    onClick={() => setRoutingMode('auto')}
                    className={`rounded-md border px-2.5 py-1.5 text-xs font-medium ${
                      routingMode === 'auto'
                        ? 'border-[#16835D] bg-[#EAF5EF] text-[#16835D]'
                        : 'border-[#E5EBE7] text-[#68756F]'
                    }`}
                  >
                    Auto Policy
                  </button>
                  <button
                    type="button"
                    onClick={() => setRoutingMode('pinned')}
                    className={`rounded-md border px-2.5 py-1.5 text-xs font-medium ${
                      routingMode === 'pinned'
                        ? 'border-[#16835D] bg-[#EAF5EF] text-[#16835D]'
                        : 'border-[#E5EBE7] text-[#68756F]'
                    }`}
                  >
                    Pin Provider
                  </button>
                </div>
                {routingMode === 'pinned' && (
                  <select
                    value={pinnedProvider}
                    onChange={(e) => setPinnedProvider(e.target.value)}
                    className="mt-2 w-full rounded-md border border-[#E5EBE7] px-2.5 py-1.5 text-xs text-[#172B26]"
                  >
                    <option value="">Select eligible provider...</option>
                    {eligibleProviders.map((p) => (
                      <option key={p.slug} value={p.slug}>
                        {p.display_name} ({p.slug})
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {/* Streaming Toggle */}
              <div className="flex items-center justify-between rounded-md border border-[#E5EBE7] px-3 py-2">
                <span className="text-xs font-medium text-[#172B26]">SSE Streaming</span>
                <input
                  type="checkbox"
                  checked={stream}
                  onChange={(e) => setStream(e.target.checked)}
                  className="h-4 w-4 rounded border-[#E5EBE7] text-[#16835D]"
                />
              </div>

              {/* Advanced Settings Accordion */}
              <div className="border-t border-[#E5EBE7] pt-3">
                <button
                  type="button"
                  onClick={() => setShowAdvanced(!showAdvanced)}
                  className="flex w-full items-center justify-between text-xs font-medium text-[#172B26]"
                >
                  <span>Parameters</span>
                  {showAdvanced ? (
                    <ChevronUp className="h-3.5 w-3.5" />
                  ) : (
                    <ChevronDown className="h-3.5 w-3.5" />
                  )}
                </button>
                {showAdvanced && (
                  <div className="mt-3 space-y-3">
                    <div>
                      <label className="block text-xs text-[#68756F]">Temperature (0.0 – 2.0)</label>
                      <input
                        type="number"
                        step="0.1"
                        min="0"
                        max="2"
                        value={temperature}
                        onChange={(e) => setTemperature(e.target.value)}
                        className="mt-1 w-full rounded-md border border-[#E5EBE7] px-2.5 py-1.5 text-xs"
                      />
                    </div>
                    <div>
                      <label className="block text-xs text-[#68756F]">Max Tokens (1 – 4096)</label>
                      <input
                        type="number"
                        min="1"
                        max="4096"
                        value={maxTokens}
                        onChange={(e) => setMaxTokens(e.target.value)}
                        className="mt-1 w-full rounded-md border border-[#E5EBE7] px-2.5 py-1.5 text-xs"
                      />
                    </div>
                  </div>
                )}
              </div>

              <div className="rounded-md border border-[#E5EBE7] bg-[#F8FAF9] p-2.5 text-[11px] text-[#68756F]">
                <ShieldCheck className="mr-1 inline h-3.5 w-3.5 text-[#16835D]" />
                Zero-Paid Policy active: paid providers remain blocked server-side.
              </div>
            </CardContent>
          </Card>

          {/* CENTER: CONVERSATION & COMPOSER (5 cols) */}
          <Card className="flex flex-col lg:col-span-5">
            <div className="flex items-center justify-between border-b border-[#E5EBE7] px-4 py-3">
              <div className="flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-[#16835D]" />
                <span className="text-sm font-semibold text-[#172B26]">Conversation</span>
                <Badge
                  tone={
                    execState === 'completed'
                      ? 'success'
                      : execState === 'failed'
                        ? 'error'
                        : execState === 'streaming' || execState === 'connecting'
                          ? 'warning'
                          : 'neutral'
                  }
                >
                  {execState}
                </Badge>
              </div>
              {messages.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setMessages([]);
                    setMeta(null);
                    setErrorDetails(null);
                    setExecState('idle');
                  }}
                  className="flex items-center gap-1 text-xs text-[#68756F] hover:text-red-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Clear
                </button>
              )}
            </div>

            <CardContent className="flex flex-1 flex-col justify-between gap-4">
              {errorDetails && (
                <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900">
                  <div className="flex items-center gap-1.5 font-semibold">
                    <AlertCircle className="h-4 w-4" />
                    {errorDetails.title}
                    {errorDetails.httpStatus && ` (HTTP ${errorDetails.httpStatus})`}
                  </div>
                  <p className="mt-1">{errorDetails.message}</p>
                  <p className="mt-1 text-red-700">Next action: {errorDetails.nextAction}</p>
                </div>
              )}

              <div className="min-h-[280px] max-h-[420px] space-y-3 overflow-y-auto pr-1">
                {messages.length === 0 ? (
                  <div className="flex h-64 flex-col items-center justify-center rounded-lg border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-6 text-center">
                    <Terminal className="h-6 w-6 text-[#68756F]" />
                    <p className="mt-2 text-sm font-medium text-[#172B26]">
                      Ready for live gateway execution
                    </p>
                    <p className="mt-1 text-xs text-[#68756F]">
                      Requests execute against <code className="font-mono">POST /v1/chat/completions</code>.
                    </p>
                  </div>
                ) : (
                  messages.map((m) => (
                    <div
                      key={m.id}
                      className={`rounded-lg border p-3 text-sm ${
                        m.role === 'user'
                          ? 'border-[#E5EBE7] bg-[#F8FAF9]'
                          : 'border-[#CBE6D6] bg-white'
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between text-xs text-[#68756F]">
                        <span className="font-semibold text-[#172B26]">
                          {m.role === 'user'
                            ? 'You'
                            : `Assistant (${m.provider ?? 'gateway'}${m.model ? ` · ${m.model}` : ''})`}
                        </span>
                        {m.role === 'assistant' && m.content && (
                          <button
                            type="button"
                            onClick={() => copyText(m.content, m.id)}
                            className="flex items-center gap-1 hover:text-[#16835D]"
                          >
                            {copiedId === m.id ? (
                              <Check className="h-3 w-3" />
                            ) : (
                              <Copy className="h-3 w-3" />
                            )}
                            Copy
                          </button>
                        )}
                      </div>
                      <div className="whitespace-pre-wrap text-[#172B26]">
                        {m.content || (execState === 'streaming' || execState === 'connecting' ? '…' : '')}
                      </div>
                    </div>
                  ))
                )}
              </div>

              <form onSubmit={handleSend} className="space-y-2 border-t border-[#E5EBE7] pt-3">
                <textarea
                  rows={3}
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  onKeyDown={(e) => {
                    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                      void handleSend();
                    }
                  }}
                  placeholder="Enter your prompt (Ctrl+Enter to send)..."
                  className="w-full rounded-md border border-[#E5EBE7] p-2.5 text-sm text-[#172B26] focus:border-[#16835D] focus:outline-none"
                />
                <div className="flex items-center justify-between">
                  <span className="text-[11px] text-[#68756F]">
                    {prompt.length} chars
                  </span>
                  <div className="flex items-center gap-2">
                    {(execState === 'connecting' || execState === 'streaming') && (
                      <Button type="button" size="sm" variant="secondary" onClick={handleStop}>
                        <Square className="mr-1.5 h-3.5 w-3.5 text-red-600" />
                        Stop Generation
                      </Button>
                    )}
                    <Button
                      type="submit"
                      size="sm"
                      variant="primary"
                      disabled={
                        !selectedModel ||
                        !prompt.trim() ||
                        execState === 'connecting' ||
                        execState === 'streaming'
                      }
                    >
                      <Send className="mr-1.5 h-3.5 w-3.5" />
                      Send Request
                    </Button>
                  </div>
                </div>
              </form>
            </CardContent>
          </Card>

          {/* RIGHT: INSPECTOR (4 cols) */}
          <Card className="lg:col-span-4">
            <div className="border-b border-[#E5EBE7] px-4 pt-3">
              <div className="flex items-center gap-1.5 text-sm font-semibold text-[#172B26]">
                <Activity className="h-4 w-4 text-[#16835D]" />
                Request Inspector
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {(['routing', 'request', 'response', 'headers', 'usage'] as InspectorTab[]).map(
                  (tab) => (
                    <button
                      key={tab}
                      type="button"
                      onClick={() => setInspectorTab(tab)}
                      className={`border-b-2 px-2.5 py-1.5 text-xs font-medium capitalize ${
                        inspectorTab === tab
                          ? 'border-[#16835D] text-[#16835D]'
                          : 'border-transparent text-[#68756F] hover:text-[#172B26]'
                      }`}
                    >
                      {tab}
                    </button>
                  ),
                )}
              </div>
            </div>
            <CardContent className="text-xs">
              {inspectorTab === 'routing' && (
                <div className="space-y-2.5">
                  <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                    <span className="text-[#68756F]">Requested Model</span>
                    <span className="font-mono text-[#172B26]">{selectedModel || '—'}</span>
                  </div>
                  <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                    <span className="text-[#68756F]">Routing Mode</span>
                    <span className="text-[#172B26]">
                      {routingMode === 'auto' ? 'Auto Policy / Fallback' : `Pinned (${pinnedProvider || 'none'})`}
                    </span>
                  </div>
                  <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                    <span className="text-[#68756F]">Selected Provider</span>
                    <span className="font-mono text-[#172B26]">{meta?.provider ?? '—'}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[#68756F]">Finish Reason</span>
                    <span className="font-mono text-[#172B26]">{meta?.finishReason ?? '—'}</span>
                  </div>
                </div>
              )}

              {inspectorTab === 'request' && (
                <pre className="max-h-80 overflow-auto rounded bg-[#F8FAF9] p-3 font-mono text-[11px] text-[#172B26]">
                  {lastPayload ? JSON.stringify(lastPayload, null, 2) : 'No request sent yet.'}
                </pre>
              )}

              {inspectorTab === 'response' && (
                <pre className="max-h-80 overflow-auto rounded bg-[#F8FAF9] p-3 font-mono text-[11px] text-[#172B26]">
                  {meta?.rawResponse
                    ? JSON.stringify(meta.rawResponse, null, 2)
                    : 'No response recorded yet.'}
                </pre>
              )}

              {inspectorTab === 'headers' && (
                <pre className="max-h-80 overflow-auto rounded bg-[#F8FAF9] p-3 font-mono text-[11px] text-[#172B26]">
                  {meta?.safeHeaders
                    ? JSON.stringify(meta.safeHeaders, null, 2)
                    : 'No response headers captured yet.'}
                </pre>
              )}

              {inspectorTab === 'usage' && (
                <div className="space-y-2.5">
                  <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                    <span className="text-[#68756F]">Duration</span>
                    <span className="font-mono text-[#172B26]">
                      {meta ? `${meta.latencyMs} ms` : '—'}
                    </span>
                  </div>
                  <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                    <span className="text-[#68756F]">Time to First Token</span>
                    <span className="font-mono text-[#172B26]">
                      {meta?.ttftMs != null ? `${meta.ttftMs} ms` : '—'}
                    </span>
                  </div>
                  <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                    <span className="text-[#68756F]">Prompt / Completion Tokens</span>
                    <span className="font-mono text-[#172B26]">
                      {meta?.promptTokens != null
                        ? `${meta.promptTokens} / ${meta.completionTokens ?? 0}`
                        : 'Not reported'}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[#68756F]">Estimated Cost</span>
                    <span className="font-mono text-[#16835D]">
                      ${(meta?.estimatedCostUsd ?? 0).toFixed(2)}
                    </span>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
