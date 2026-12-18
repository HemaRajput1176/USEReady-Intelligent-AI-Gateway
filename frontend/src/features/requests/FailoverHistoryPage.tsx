import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  GitBranch,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { useFailoversList } from '@/hooks/useObservabilityData';
import type { ProviderAttempt } from '@/types/observability';

const PAGE_SIZE = 30;

interface RecoverySequence {
  requestId: string;
  attempts: ProviderAttempt[];
  recovered: boolean;
  fallbackTriggered: boolean;
  startedAt: string;
}

export function FailoverHistoryPage() {
  const [offset, setOffset] = useState(0);
  const [searchTerm, setSearchTerm] = useState('');
  const [providerFilter, setProviderFilter] = useState('all');
  const [outcomeFilter, setOutcomeFilter] = useState<'all' | 'succeeded' | 'failed'>('all');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [selectedAttempt, setSelectedAttempt] = useState<ProviderAttempt | null>(null);

  const failoversQuery = useFailoversList(PAGE_SIZE, offset);
  const rawItems = useMemo(() => failoversQuery.data?.items ?? [], [failoversQuery.data]);
  const total = failoversQuery.data?.total ?? 0;

  const providers = useMemo(
    () => Array.from(new Set(rawItems.map((i) => i.provider_slug))).sort(),
    [rawItems],
  );
  const categories = useMemo(
    () =>
      Array.from(
        new Set(rawItems.map((i) => i.failure_category).filter((c): c is string => Boolean(c))),
      ).sort(),
    [rawItems],
  );

  const filteredItems = useMemo(() => {
    return rawItems.filter((item) => {
      if (providerFilter !== 'all' && item.provider_slug !== providerFilter) return false;
      if (outcomeFilter === 'succeeded' && !item.succeeded) return false;
      if (outcomeFilter === 'failed' && item.succeeded) return false;
      if (categoryFilter !== 'all' && item.failure_category !== categoryFilter) return false;
      if (searchTerm.trim()) {
        const q = searchTerm.toLowerCase();
        if (
          !item.request_id.toLowerCase().includes(q) &&
          !item.model_id.toLowerCase().includes(q) &&
          !item.provider_slug.toLowerCase().includes(q)
        ) {
          return false;
        }
      }
      return true;
    });
  }, [rawItems, providerFilter, outcomeFilter, categoryFilter, searchTerm]);

  const sequences: RecoverySequence[] = useMemo(() => {
    const grouped = new Map<string, ProviderAttempt[]>();
    for (const item of filteredItems) {
      const list = grouped.get(item.request_id) ?? [];
      list.push(item);
      grouped.set(item.request_id, list);
    }
    return Array.from(grouped.entries()).map(([requestId, attempts]) => {
      const sorted = [...attempts].sort((a, b) => a.attempt_sequence - b.attempt_sequence);
      const recovered = sorted.some((a) => a.succeeded);
      const fallbackTriggered = sorted.some((a) => a.fallback_triggered);
      return {
        requestId,
        attempts: sorted,
        recovered,
        fallbackTriggered,
        startedAt: sorted[0]?.attempted_at ?? '',
      };
    });
  }, [filteredItems]);

  const summary = useMemo(() => {
    const recordedFailures = filteredItems.filter((a) => !a.succeeded).length;
    const fallbackExecutions = sequences.filter((s) => s.fallbackTriggered).length;
    const successfulRecoveries = sequences.filter(
      (s) => s.recovered && s.attempts.some((a) => !a.succeeded),
    ).length;
    const unrecoveredFailures = sequences.filter((s) => !s.recovered).length;
    return {
      recordedFailures,
      fallbackExecutions,
      successfulRecoveries,
      unrecoveredFailures,
    };
  }, [filteredItems, sequences]);

  function resetFilters() {
    setSearchTerm('');
    setProviderFilter('all');
    setOutcomeFilter('all');
    setCategoryFilter('all');
    setOffset(0);
  }

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-[#E5EBE7] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[#172B26]">
            Failover History
          </h1>
          <p className="mt-1 text-xs text-[#68756F]">
            Provider reliability, failure sequences, and automatic fallback recovery console.
          </p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => void failoversQuery.refetch()}
        >
          <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
          Refresh
        </Button>
      </div>

      {/* Compact Reliability Summary Bar */}
      <div className="grid grid-cols-2 divide-y divide-[#E5EBE7] rounded-lg border border-[#E5EBE7] bg-white lg:grid-cols-4 lg:divide-x lg:divide-y-0">
        <div className="px-4 py-3">
          <p className="text-xs font-medium text-[#68756F]">Recorded Provider Failures</p>
          <p className="mt-0.5 text-lg font-semibold text-[#172B26]">{summary.recordedFailures}</p>
        </div>
        <div className="px-4 py-3">
          <p className="text-xs font-medium text-[#68756F]">Fallback Executions</p>
          <p className="mt-0.5 text-lg font-semibold text-[#172B26]">
            {summary.fallbackExecutions}
          </p>
        </div>
        <div className="px-4 py-3">
          <p className="text-xs font-medium text-[#68756F]">Successful Recoveries</p>
          <p className="mt-0.5 text-lg font-semibold text-[#16835D]">
            {summary.successfulRecoveries}
          </p>
        </div>
        <div className="px-4 py-3">
          <p className="text-xs font-medium text-[#68756F]">Unrecovered Failures</p>
          <p className="mt-0.5 text-lg font-semibold text-red-700">
            {summary.unrecoveredFailures}
          </p>
        </div>
      </div>

      {/* Compact Filter Bar */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[#68756F]" />
          <input
            type="text"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Search Request ID, model, or provider..."
            className="h-8 w-full rounded-md border border-[#E5EBE7] bg-white pl-8 pr-3 text-xs text-[#172B26] focus:border-[#16835D] focus:outline-none"
          />
        </div>
        <select
          value={providerFilter}
          onChange={(e) => setProviderFilter(e.target.value)}
          className="h-8 rounded-md border border-[#E5EBE7] bg-white px-2.5 text-xs text-[#172B26]"
        >
          <option value="all">All Providers</option>
          {providers.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
        <select
          value={outcomeFilter}
          onChange={(e) => setOutcomeFilter(e.target.value as 'all' | 'succeeded' | 'failed')}
          className="h-8 rounded-md border border-[#E5EBE7] bg-white px-2.5 text-xs text-[#172B26]"
        >
          <option value="all">All Outcomes</option>
          <option value="succeeded">Succeeded</option>
          <option value="failed">Failed</option>
        </select>
        <select
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="h-8 rounded-md border border-[#E5EBE7] bg-white px-2.5 text-xs text-[#172B26]"
        >
          <option value="all">All Categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <Button size="sm" variant="ghost" onClick={resetFilters}>
          <RotateCcw className="mr-1 h-3.5 w-3.5" />
          Reset
        </Button>
      </div>

      {/* Main Content */}
      {failoversQuery.isLoading ? (
        <div className="space-y-3">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : failoversQuery.isError ? (
        <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">
          <AlertCircle className="h-4 w-4" />
          Failed to load failover history from PostgreSQL.
        </div>
      ) : sequences.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-[#E5EBE7] bg-white px-6 py-14 text-center">
          <ShieldCheck className="h-8 w-8 text-[#16835D]" />
          <h2 className="mt-3 text-base font-semibold text-[#172B26]">
            No failover events recorded
          </h2>
          <p className="mt-1 max-w-md text-xs text-[#68756F]">
            Provider failures and automatic recovery attempts will appear here when recorded by the
            gateway. Normal successful provider requests do not create failover events.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Recovery Execution Timeline (8 cols) */}
          <div className="space-y-3 lg:col-span-8">
            {sequences.map((seq) => (
              <div
                key={seq.requestId}
                className="rounded-lg border border-[#E5EBE7] bg-white p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5EBE7] pb-2.5">
                  <div className="flex items-center gap-2">
                    <GitBranch className="h-4 w-4 text-[#16835D]" />
                    <span className="font-mono text-xs font-semibold text-[#172B26]">
                      {seq.requestId}
                    </span>
                    <span className="text-[11px] text-[#68756F]">
                      {new Date(seq.startedAt).toLocaleString()}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge tone={seq.recovered ? 'success' : 'error'}>
                      {seq.recovered ? 'Recovered via Fallback' : 'Unrecovered Failure'}
                    </Badge>
                    <Link
                      to="/requests"
                      className="text-xs font-medium text-[#16835D] hover:underline"
                    >
                      View Trace →
                    </Link>
                  </div>
                </div>

                <div className="mt-3 flex flex-col gap-2">
                  {seq.attempts.map((att, idx) => {
                    const isSelected =
                      selectedAttempt?.request_id === att.request_id &&
                      selectedAttempt?.attempt_sequence === att.attempt_sequence;
                    return (
                      <button
                        key={`${att.request_id}-${att.attempt_sequence}`}
                        type="button"
                        onClick={() => setSelectedAttempt(att)}
                        className={`flex items-center justify-between rounded-md border px-3 py-2 text-left text-xs transition-colors ${
                          isSelected
                            ? 'border-[#16835D] bg-[#EAF5EF]/50'
                            : 'border-[#E5EBE7] bg-[#F8FAF9] hover:bg-white'
                        }`}
                      >
                        <div className="flex items-center gap-2.5">
                          {att.succeeded ? (
                            <CheckCircle2 className="h-4 w-4 text-[#16835D]" />
                          ) : (
                            <XCircle className="h-4 w-4 text-red-600" />
                          )}
                          <div>
                            <div className="font-medium text-[#172B26]">
                              Attempt #{att.attempt_sequence}
                              {idx > 0 && att.fallback_triggered ? ' (Fallback)' : ''} —{' '}
                              <span className="font-mono">{att.provider_slug}</span> /{' '}
                              <span className="font-mono">{att.model_id}</span>
                            </div>
                            <div className="text-[11px] text-[#68756F]">
                              {att.failure_category
                                ? `${att.failure_category}${att.sanitized_failure_reason ? `: ${att.sanitized_failure_reason}` : ''}`
                                : att.status}
                            </div>
                          </div>
                        </div>
                        <div className="text-right font-mono text-[11px] text-[#68756F]">
                          {att.duration_ms != null ? `${Math.round(att.duration_ms)} ms` : '—'}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}

            <div className="flex items-center justify-between pt-2 text-xs text-[#68756F]">
              <span>
                Showing {sequences.length} request sequences ({total} total attempts)
              </span>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset + PAGE_SIZE >= total}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          </div>

          {/* Attempt Inspector (4 cols) */}
          <div className="rounded-lg border border-[#E5EBE7] bg-white p-4 lg:col-span-4">
            <div className="flex items-center gap-1.5 border-b border-[#E5EBE7] pb-2.5 text-xs font-semibold text-[#172B26]">
              <Activity className="h-4 w-4 text-[#16835D]" />
              Attempt Inspector
            </div>
            {!selectedAttempt ? (
              <p className="mt-4 text-xs text-[#68756F]">
                Select any attempt in the recovery timeline to inspect its failure category,
                duration, and fallback decision.
              </p>
            ) : (
              <div className="mt-3 space-y-2.5 text-xs">
                <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                  <span className="text-[#68756F]">Request ID</span>
                  <span className="font-mono text-[#172B26]">
                    {selectedAttempt.request_id.slice(0, 14)}…
                  </span>
                </div>
                <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                  <span className="text-[#68756F]">Attempt Sequence</span>
                  <span className="font-mono text-[#172B26]">
                    #{selectedAttempt.attempt_sequence}
                  </span>
                </div>
                <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                  <span className="text-[#68756F]">Provider / Model</span>
                  <span className="font-mono text-[#172B26]">
                    {selectedAttempt.provider_slug} / {selectedAttempt.model_id}
                  </span>
                </div>
                <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                  <span className="text-[#68756F]">Outcome</span>
                  <Badge tone={selectedAttempt.succeeded ? 'success' : 'error'}>
                    {selectedAttempt.status}
                    {selectedAttempt.http_status_code
                      ? ` (${selectedAttempt.http_status_code})`
                      : ''}
                  </Badge>
                </div>
                <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                  <span className="text-[#68756F]">Duration</span>
                  <span className="font-mono text-[#172B26]">
                    {selectedAttempt.duration_ms != null
                      ? `${Math.round(selectedAttempt.duration_ms)} ms`
                      : '—'}
                  </span>
                </div>
                <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
                  <span className="text-[#68756F]">Failure Category</span>
                  <span className="text-[#172B26]">
                    {selectedAttempt.failure_category ?? 'None'}
                  </span>
                </div>
                <div>
                  <span className="text-[#68756F]">Sanitized Reason</span>
                  <p className="mt-1 rounded bg-[#F8FAF9] p-2 text-[11px] text-[#172B26]">
                    {selectedAttempt.sanitized_failure_reason ?? 'No error reason recorded.'}
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
