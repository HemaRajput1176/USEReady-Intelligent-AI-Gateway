import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertCircle,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  GitBranch,
  Play,
  RefreshCw,
  Search,
  Terminal,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { useRequestDetail, useRequestsList } from '@/hooks/useObservabilityData';
import type { GatewayRequestSummary } from '@/types/observability';

const PAGE_SIZE = 20;
type InspectorTab = 'overview' | 'provider' | 'usage' | 'error' | 'metadata';
type MobileRegion = 'explorer' | 'timeline' | 'inspector';

interface TraceSpan {
  id: string;
  label: string;
  detail: string;
  status: 'ok' | 'warn' | 'error';
  durationMs: number | null;
  timestamp: string;
}

export function RequestsLogsPage() {
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [offset, setOffset] = useState(0);
  const [selectedRequestId, setSelectedRequestId] = useState<string | null>(null);
  const [selectedSpanId, setSelectedSpanId] = useState<string>('received');
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('overview');
  const [mobileRegion, setMobileRegion] = useState<MobileRegion>('explorer');
  const [copiedId, setCopiedId] = useState(false);

  const requestsQuery = useRequestsList({
    model: searchTerm.trim() || undefined,
    status: statusFilter || undefined,
    limit: PAGE_SIZE,
    offset,
  });

  const items = useMemo(() => requestsQuery.data?.items ?? [], [requestsQuery.data]);
  const total = requestsQuery.data?.total ?? 0;

  useEffect(() => {
    if (items.length > 0 && !selectedRequestId) {
      setSelectedRequestId(items[0].request_id);
    }
  }, [items, selectedRequestId]);

  const detailQuery = useRequestDetail(selectedRequestId);
  const activeSummary: GatewayRequestSummary | undefined = useMemo(
    () => items.find((i) => i.request_id === selectedRequestId) ?? items[0],
    [items, selectedRequestId],
  );
  const detail = activeSummary;
  const firstAttempt = detailQuery.data?.item?.attempts?.[0] ?? null;
  const resolvedProviderLabel =
    detail?.selected_provider ??
    (firstAttempt ? `${firstAttempt.provider_slug} (attempted)` : null);

  const traceSpans: TraceSpan[] = useMemo(() => {
    if (!detail) return [];
    const ts = new Date(detail.requested_at).toLocaleTimeString();
    const isFailed = detail.status !== 'succeeded';
    const spans: TraceSpan[] = [
      {
        id: 'received',
        label: 'Gateway Request Received',
        detail: `${detail.is_streaming ? 'SSE Stream' : 'Standard'} request for ${detail.requested_model}`,
        status: 'ok',
        durationMs: null,
        timestamp: ts,
      },
      {
        id: 'auth',
        label: 'Authentication & Validation',
        detail: detail.http_status_code === 401 ? 'Authentication rejected (401)' : 'Tenant & zero-paid policy validated',
        status: detail.http_status_code === 401 ? 'error' : 'ok',
        durationMs: null,
        timestamp: ts,
      },
      {
        id: 'routing',
        label: 'Routing & Policy Decision',
        detail: detail.selected_provider
          ? `Selected provider: ${detail.selected_provider}`
          : firstAttempt
            ? `Attempted provider: ${firstAttempt.provider_slug} (${firstAttempt.failure_category ?? firstAttempt.status})`
            : 'No eligible provider selected',
        status: detail.selected_provider || firstAttempt ? 'ok' : 'error',
        durationMs: null,
        timestamp: ts,
      },
      {
        id: 'provider',
        label: 'Provider Execution',
        detail: `${detail.selected_provider ?? firstAttempt?.provider_slug ?? 'unselected'} / ${detail.requested_model}`,
        status: isFailed ? 'error' : 'ok',
        durationMs: null,
        timestamp: ts,
      },
    ];
    if (detail.fallback_triggered) {
      spans.push({
        id: 'fallback',
        label: 'Fallback Attempt',
        detail: 'Primary provider failed; fallback chain evaluated',
        status: isFailed ? 'warn' : 'ok',
        durationMs: null,
        timestamp: ts,
      });
    }
    spans.push({
      id: 'final',
      label: 'Final Response',
      detail: `HTTP ${detail.http_status_code} (${detail.status})`,
      status: isFailed ? 'error' : 'ok',
      durationMs: null,
      timestamp: ts,
    });
    return spans;
  }, [detail]);

  function copyRequestId(id: string) {
    void navigator.clipboard.writeText(id);
    setCopiedId(true);
    setTimeout(() => setCopiedId(false), 1500);
  }

  return (
    <div className="space-y-4">
      {/* Compact Top Observability Toolbar */}
      <div className="flex flex-col gap-3 border-b border-[#E5EBE7] pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[#172B26]">
            Requests &amp; Logs
          </h1>
          <p className="text-xs text-[#68756F]">
            Distributed request trace explorer for gateway routing, provider attempts, and usage.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[#68756F]" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => {
                setSearchTerm(e.target.value);
                setOffset(0);
              }}
              placeholder="Filter by model..."
              className="h-8 rounded-md border border-[#E5EBE7] bg-white pl-8 pr-3 text-xs text-[#172B26] focus:border-[#16835D] focus:outline-none"
            />
          </div>
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setOffset(0);
            }}
            className="h-8 rounded-md border border-[#E5EBE7] bg-white px-2.5 text-xs text-[#172B26]"
          >
            <option value="">All Statuses</option>
            <option value="succeeded">Succeeded</option>
            <option value="failed">Failed</option>
            <option value="rejected">Rejected</option>
          </select>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => void requestsQuery.refetch()}
          >
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            Refresh
          </Button>
          <span className="rounded bg-[#F3F6F4] px-2.5 py-1 text-xs font-medium text-[#172B26]">
            {total} traces
          </span>
        </div>
      </div>

      {/* Empty State */}
      {!requestsQuery.isLoading && items.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-[#E5EBE7] bg-white px-6 py-14 text-center">
          <div className="flex items-center gap-2 rounded-full border border-[#E5EBE7] bg-[#F8FAF9] px-3 py-1.5 text-xs text-[#68756F]">
            <Terminal className="h-3.5 w-3.5 text-[#16835D]" />
            <span>Gateway</span>
            <span>→</span>
            <GitBranch className="h-3.5 w-3.5 text-[#16835D]" />
            <span>Router</span>
            <span>→</span>
            <Activity className="h-3.5 w-3.5 text-[#16835D]" />
            <span>Provider</span>
          </div>
          <h2 className="mt-4 text-base font-semibold text-[#172B26]">No gateway traces yet.</h2>
          <p className="mt-1 max-w-md text-xs text-[#68756F]">
            Execute a request through the gateway to inspect its execution lifecycle, routing
            decisions and provider attempts.
          </p>
          <Link to="/playground" className="mt-4">
            <Button size="sm" variant="primary">
              <Play className="mr-1.5 h-3.5 w-3.5" />
              Open Playground
            </Button>
          </Link>
        </div>
      ) : (
        <>
          {/* Mobile / Tablet Region Switcher */}
          <div className="flex gap-1 border-b border-[#E5EBE7] pb-2 lg:hidden">
            {(['explorer', 'timeline', 'inspector'] as MobileRegion[]).map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => setMobileRegion(r)}
                className={`rounded-md px-3 py-1.5 text-xs font-medium capitalize ${
                  mobileRegion === r
                    ? 'bg-[#EAF5EF] text-[#16835D]'
                    : 'text-[#68756F] hover:bg-[#F8FAF9]'
                }`}
              >
                {r}
              </button>
            ))}
          </div>

          {/* 3-Region Observability Workspace */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* LEFT: Request Explorer (3 cols) */}
            <div
              className={`rounded-lg border border-[#E5EBE7] bg-white lg:col-span-3 ${
                mobileRegion !== 'explorer' ? 'hidden lg:block' : ''
              }`}
            >
              <div className="border-b border-[#E5EBE7] px-3 py-2.5 text-xs font-semibold text-[#172B26]">
                Request Explorer
              </div>
              {requestsQuery.isLoading ? (
                <div className="space-y-2 p-3">
                  <Skeleton className="h-12 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : (
                <div className="max-h-[540px] divide-y divide-[#E5EBE7] overflow-y-auto">
                  {items.map((item) => {
                    const selected = item.request_id === (detail?.request_id ?? selectedRequestId);
                    return (
                      <button
                        key={item.request_id}
                        type="button"
                        onClick={() => {
                          setSelectedRequestId(item.request_id);
                          setMobileRegion('timeline');
                        }}
                        className={`w-full px-3 py-2.5 text-left transition-colors hover:bg-[#F8FAF9] ${
                          selected ? 'bg-[#EAF5EF]/60' : ''
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-[11px] font-semibold text-[#172B26]">
                            {item.request_id.slice(0, 10)}…
                          </span>
                          <Badge
                            tone={
                              item.status === 'succeeded'
                                ? 'success'
                                : item.status === 'rejected'
                                  ? 'warning'
                                  : 'error'
                            }
                          >
                            {item.http_status_code}
                          </Badge>
                        </div>
                        <div className="mt-1 truncate font-mono text-xs text-[#4B5853]">
                          {item.requested_model}
                        </div>
                        <div className="mt-1 flex justify-between text-[10px] text-[#68756F]">
                          <span>{new Date(item.requested_at).toLocaleTimeString()}</span>
                          <span>{item.total_tokens != null ? `${item.total_tokens} tok` : '—'}</span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
              <div className="flex items-center justify-between border-t border-[#E5EBE7] px-3 py-2 text-xs">
                <button
                  type="button"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                  className="flex items-center gap-1 text-[#68756F] disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" /> Prev
                </button>
                <button
                  type="button"
                  disabled={offset + PAGE_SIZE >= total}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                  className="flex items-center gap-1 text-[#68756F] disabled:opacity-40"
                >
                  Next <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {/* CENTER: Trace Timeline (5 cols) */}
            <div
              className={`rounded-lg border border-[#E5EBE7] bg-white lg:col-span-5 ${
                mobileRegion !== 'timeline' ? 'hidden lg:block' : ''
              }`}
            >
              {detail ? (
                <>
                  <div className="border-b border-[#E5EBE7] px-4 py-3">
                    <div className="flex items-center justify-between">
                      <button
                        type="button"
                        onClick={() => copyRequestId(detail.request_id)}
                        className="flex items-center gap-1.5 font-mono text-xs font-semibold text-[#172B26] hover:text-[#16835D]"
                      >
                        {detail.request_id}
                        {copiedId ? (
                          <Check className="h-3.5 w-3.5 text-[#16835D]" />
                        ) : (
                          <Copy className="h-3.5 w-3.5 text-[#68756F]" />
                        )}
                      </button>
                      <Badge tone={detail.status === 'succeeded' ? 'success' : 'error'}>
                        {detail.status} ({detail.http_status_code})
                      </Badge>
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-3 text-[11px] text-[#68756F]">
                      <span>Model: {detail.requested_model}</span>
                      <span>Provider: {resolvedProviderLabel ?? 'unselected'}</span>
                      <span>Tokens: {detail.total_tokens ?? '—'}</span>
                    </div>
                  </div>
                  <div className="space-y-2 p-4">
                    {traceSpans.map((span) => {
                      const active = selectedSpanId === span.id;
                      return (
                        <button
                          key={span.id}
                          type="button"
                          onClick={() => {
                            setSelectedSpanId(span.id);
                            setMobileRegion('inspector');
                          }}
                          className={`flex w-full items-center justify-between rounded-md border px-3 py-2.5 text-left transition-colors ${
                            active
                              ? 'border-[#16835D] bg-[#EAF5EF]/50'
                              : span.status === 'error'
                                ? 'border-red-200 bg-red-50/40 hover:bg-red-50'
                                : 'border-[#E5EBE7] bg-white hover:bg-[#F8FAF9]'
                          }`}
                        >
                          <div>
                            <div className="flex items-center gap-2 text-xs font-semibold text-[#172B26]">
                              {span.status === 'error' && (
                                <AlertCircle className="h-3.5 w-3.5 text-red-600" />
                              )}
                              {span.label}
                            </div>
                            <div className="mt-0.5 text-[11px] text-[#68756F]">{span.detail}</div>
                          </div>
                          <div className="text-right text-[11px] text-[#68756F]">
                            <div>{span.durationMs != null ? `${span.durationMs} ms` : span.timestamp}</div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </>
              ) : (
                <div className="p-6 text-center text-xs text-[#68756F]">
                  Select a request from the explorer to view its execution trace.
                </div>
              )}
            </div>

            {/* RIGHT: Context Inspector (4 cols) */}
            <div
              className={`rounded-lg border border-[#E5EBE7] bg-white lg:col-span-4 ${
                mobileRegion !== 'inspector' ? 'hidden lg:block' : ''
              }`}
            >
              <div className="border-b border-[#E5EBE7] px-4 pt-3">
                <div className="text-xs font-semibold text-[#172B26]">Context Inspector</div>
                <div className="mt-2 flex flex-wrap gap-1">
                  {(['overview', 'provider', 'usage', 'error', 'metadata'] as InspectorTab[]).map(
                    (tab) => (
                      <button
                        key={tab}
                        type="button"
                        onClick={() => setInspectorTab(tab)}
                        className={`border-b-2 px-2 py-1.5 text-xs font-medium capitalize ${
                          inspectorTab === tab
                            ? 'border-[#16835D] text-[#16835D]'
                            : 'border-transparent text-[#68756F]'
                        }`}
                      >
                        {tab}
                      </button>
                    ),
                  )}
                </div>
              </div>
              <div className="p-4 text-xs">
                {!detail ? (
                  <p className="text-[#68756F]">No trace selected.</p>
                ) : (
                  <div className="space-y-2.5">
                    {inspectorTab === 'overview' && (
                      <>
                        <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                          <span className="text-[#68756F]">Request ID</span>
                          <span className="font-mono text-[#172B26]">{detail.request_id.slice(0, 14)}…</span>
                        </div>
                        <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                          <span className="text-[#68756F]">Status</span>
                          <span className="text-[#172B26]">{detail.status} ({detail.http_status_code})</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-[#68756F]">Streaming</span>
                          <span className="text-[#172B26]">{detail.is_streaming ? 'Yes (SSE)' : 'No'}</span>
                        </div>
                      </>
                    )}
                    {inspectorTab === 'provider' && (
                      <>
                        <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                          <span className="text-[#68756F]">
                            {detail.selected_provider ? 'Selected Provider' : 'Attempted Provider'}
                          </span>
                          <span className="font-mono text-[#172B26]">{resolvedProviderLabel ?? '—'}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-[#68756F]">Fallback Triggered</span>
                          <span className="text-[#172B26]">{detail.fallback_triggered ? 'Yes' : 'No'}</span>
                        </div>
                      </>
                    )}
                    {inspectorTab === 'usage' && (
                      <>
                        <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                          <span className="text-[#68756F]">HTTP Status</span>
                          <span className="font-mono text-[#172B26]">
                            {detail.http_status_code}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-[#68756F]">Total Tokens</span>
                          <span className="font-mono text-[#172B26]">{detail.total_tokens ?? '—'}</span>
                        </div>
                      </>
                    )}
                    {inspectorTab === 'error' && (
                      <div className="text-[#68756F]">
                        {detail.status === 'succeeded'
                          ? 'No errors recorded for this request.'
                          : `Request ended with status "${detail.status}" (HTTP ${detail.http_status_code}).`}
                      </div>
                    )}
                    {inspectorTab === 'metadata' && (
                      <div className="space-y-1.5">
                        <div className="flex justify-between">
                          <span className="text-[#68756F]">Timestamp</span>
                          <span className="text-[#172B26]">{new Date(detail.requested_at).toLocaleString()}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-[#68756F]">Selected Span</span>
                          <span className="font-mono text-[#172B26]">{selectedSpanId}</span>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
