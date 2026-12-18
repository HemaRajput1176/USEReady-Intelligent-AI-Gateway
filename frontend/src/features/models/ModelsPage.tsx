import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Boxes,
  CheckCircle2,
  Cpu,
  History,
  RefreshCw,
  Search,
  ShieldCheck,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import {
  useDiscoveryHistory,
  useRegisteredModels,
  useTriggerDiscoveryRefresh,
} from '@/hooks/useRegistryData';

const STATUS_BADGE_MAP: Record<
  string,
  { label: string; tone: 'success' | 'warning' | 'error' | 'neutral' }
> = {
  available: { label: 'Available', tone: 'success' },
  verified: { label: 'Verified', tone: 'success' },
  unavailable: { label: 'Unavailable', tone: 'warning' },
  deprecated: { label: 'Deprecated', tone: 'error' },
  not_verified: { label: 'Not Verified', tone: 'neutral' },
  discovery_failed: { label: 'Discovery Failed', tone: 'error' },
};

const PAGE_SIZE = 10;

export function ModelsPage() {
  const modelsQuery = useRegisteredModels();
  const historyQuery = useDiscoveryHistory();
  const triggerSync = useTriggerDiscoveryRefresh();

  const [searchTerm, setSearchTerm] = useState('');
  const [providerFilter, setProviderFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [showDeprecated, setShowDeprecated] = useState(false);
  const [page, setPage] = useState(1);

  const models = modelsQuery.data?.items ?? [];
  const history = historyQuery.data?.items ?? [];

  const providers = useMemo(
    () => Array.from(new Set(models.map((m) => m.provider_slug))).sort(),
    [models],
  );

  const verifiedCount = useMemo(
    () =>
      models.filter(
        (m) => m.verification_status === 'available' || m.is_available,
      ).length,
    [models],
  );
  const deprecatedCount = useMemo(
    () => models.filter((m) => m.verification_status === 'deprecated' || m.is_deprecated).length,
    [models],
  );

  const filtered = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return models.filter((m) => {
      if (!showDeprecated && (m.verification_status === 'deprecated' || m.is_deprecated)) {
        return false;
      }
      if (providerFilter !== 'all' && m.provider_slug !== providerFilter) return false;
      if (statusFilter !== 'all' && m.verification_status !== statusFilter) return false;
      if (!q) return true;
      return (
        m.model_id.toLowerCase().includes(q) ||
        (m.display_name ?? '').toLowerCase().includes(q) ||
        m.provider_slug.toLowerCase().includes(q)
      );
    });
  }, [models, searchTerm, providerFilter, statusFilter, showDeprecated]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const paged = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  const handleResetFilters = () => {
    setSearchTerm('');
    setProviderFilter('all');
    setStatusFilter('all');
    setShowDeprecated(false);
    setPage(1);
  };

  return (
    <div className="space-y-5 pb-6">
      {/* Page Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-100 text-emerald-700">
            <Cpu className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              Dynamic Model Registry
            </h1>
            <p className="mt-0.5 text-xs text-slate-500">
              Database-driven model catalog updated through provider discovery without frontend
              rebuilds.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Badge tone={modelsQuery.isError ? 'warning' : 'success'} dot>
            {modelsQuery.isError ? 'Registry Unreachable' : 'PostgreSQL Registry Connected'}
          </Badge>
          <Button
            size="sm"
            variant="outline"
            disabled={triggerSync.isPending}
            onClick={() => triggerSync.mutate()}
          >
            <RefreshCw
              className={`mr-1.5 h-3.5 w-3.5 ${triggerSync.isPending ? 'animate-spin' : ''}`}
            />
            {triggerSync.isPending ? 'Syncing...' : 'Sync Models'}
          </Button>
        </div>
      </div>

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="flex items-center gap-3 p-4">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
              <Cpu className="h-4 w-4" />
            </div>
            <div>
              <p className="text-lg font-bold text-slate-900">
                {modelsQuery.isLoading ? '—' : models.length}
              </p>
              <p className="text-xs text-slate-500">Registered Models</p>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="flex items-center gap-3 p-4">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
              <ShieldCheck className="h-4 w-4" />
            </div>
            <div>
              <p className="text-lg font-bold text-slate-900">
                {modelsQuery.isLoading ? '—' : verifiedCount}
              </p>
              <p className="text-xs text-slate-500">Verified Models</p>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="flex items-center gap-3 p-4">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
              <Boxes className="h-4 w-4" />
            </div>
            <div>
              <p className="text-lg font-bold text-slate-900">
                {modelsQuery.isLoading ? '—' : providers.length}
              </p>
              <p className="text-xs text-slate-500">Providers</p>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="flex items-center gap-3 p-4">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
              <AlertTriangle className="h-4 w-4" />
            </div>
            <div>
              <p className="text-lg font-bold text-slate-900">
                {modelsQuery.isLoading ? '—' : deprecatedCount}
              </p>
              <p className="text-xs text-slate-500">Deprecated Models</p>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-xl border border-slate-200 bg-white p-3 shadow-xs">
        <div className="relative min-w-[200px] flex-1">
          <Search className="pointer-events-none absolute top-2.5 left-3 h-3.5 w-3.5 text-slate-400" />
          <input
            type="text"
            value={searchTerm}
            onChange={(e) => {
              setSearchTerm(e.target.value);
              setPage(1);
            }}
            placeholder="Search models by name or provider..."
            className="h-8 w-full rounded-lg border border-slate-300 bg-white pr-3 pl-8 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none"
          />
        </div>

        <select
          value={providerFilter}
          onChange={(e) => {
            setProviderFilter(e.target.value);
            setPage(1);
          }}
          className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-700"
        >
          <option value="all">All Providers</option>
          {providers.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>

        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-700"
        >
          <option value="all">All Statuses</option>
          <option value="available">Available</option>
          <option value="unavailable">Unavailable</option>
          <option value="deprecated">Deprecated</option>
        </select>

        <label className="inline-flex cursor-pointer items-center gap-1.5 px-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={showDeprecated}
            onChange={(e) => {
              setShowDeprecated(e.target.checked);
              setPage(1);
            }}
            className="rounded border-slate-300 text-emerald-700"
          />
          <span>Show Deprecated</span>
        </label>

        <Button size="sm" variant="outline" onClick={handleResetFilters}>
          Reset Filters
        </Button>
      </div>

      {/* Model Catalog */}
      <Card className="border-slate-200/90 shadow-xs">
        <CardContent className="p-5">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Model Catalog</h2>
            <p className="text-xs text-slate-500">
              Browse and manage all discovered models from your configured providers.
            </p>
          </div>

          <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-3.5 py-2.5">Model</th>
                  <th className="px-3.5 py-2.5">Provider</th>
                  <th className="px-3.5 py-2.5">Source</th>
                  <th className="px-3.5 py-2.5">Capabilities</th>
                  <th className="px-3.5 py-2.5">Context Limit</th>
                  <th className="px-3.5 py-2.5">Verification Status</th>
                  <th className="px-3.5 py-2.5">Routing</th>
                  <th className="px-3.5 py-2.5">Last Verified</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {modelsQuery.isLoading ? (
                  <tr>
                    <td colSpan={8} className="px-4 py-8 text-center text-xs text-slate-500">
                      Loading registered models...
                    </td>
                  </tr>
                ) : paged.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-4 py-8 text-center text-xs text-slate-500">
                      No models match the current filter.
                    </td>
                  </tr>
                ) : (
                  paged.map((m) => {
                    const badge = STATUS_BADGE_MAP[m.verification_status] ?? {
                      label: m.verification_status,
                      tone: 'neutral' as const,
                    };
                    return (
                      <tr key={m.id} className="hover:bg-slate-50/60">
                        <td className="px-3.5 py-2.5">
                          <p className="font-mono font-semibold text-slate-900">{m.model_id}</p>
                          {m.display_name && m.display_name !== m.model_id && (
                            <p className="text-[11px] text-slate-500">{m.display_name}</p>
                          )}
                        </td>
                        <td className="px-3.5 py-2.5">
                          <Badge tone="neutral">{m.provider_slug}</Badge>
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-600">{m.source}</td>
                        <td className="px-3.5 py-2.5">
                          <div className="flex flex-wrap gap-1">
                            {m.supports_streaming && (
                              <Badge tone="primary" className="text-[10px]">
                                Streaming
                              </Badge>
                            )}
                            {m.supports_tools && (
                              <Badge tone="primary" className="text-[10px]">
                                Tools
                              </Badge>
                            )}
                            {!m.supports_streaming && !m.supports_tools && (
                              <span className="text-[11px] text-slate-400">Standard</span>
                            )}
                          </div>
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-600">
                          {m.context_window ? `${m.context_window.toLocaleString()} tok` : '—'}
                        </td>
                        <td className="px-3.5 py-2.5">
                          <Badge tone={badge.tone} dot>
                            {badge.label}
                          </Badge>
                        </td>
                        <td className="px-3.5 py-2.5">
                          <Badge tone={m.is_available && !m.is_deprecated ? 'success' : 'neutral'}>
                            {m.is_available && !m.is_deprecated ? 'Eligible' : 'Not Eligible'}
                          </Badge>
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-500">
                          {m.last_verified_at
                            ? new Date(m.last_verified_at).toLocaleString()
                            : '—'}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
            <span>
              Showing {filtered.length === 0 ? 0 : (page - 1) * PAGE_SIZE + 1}–
              {Math.min(page * PAGE_SIZE, filtered.length)} of {filtered.length} models
            </span>
            <div className="flex items-center gap-1.5">
              <Button
                size="sm"
                variant="outline"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              >
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Model Discovery History */}
      <Card className="border-slate-200/90 shadow-xs">
        <CardContent className="p-5">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-emerald-700" />
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Model Discovery History</h2>
              <p className="text-xs text-slate-500">
                Audit log of model discovery runs and sync operations.
              </p>
            </div>
          </div>

          <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-3.5 py-2.5">Timestamp</th>
                  <th className="px-3.5 py-2.5">Trigger</th>
                  <th className="px-3.5 py-2.5">Run Status</th>
                  <th className="px-3.5 py-2.5">Models Discovered</th>
                  <th className="px-3.5 py-2.5">Notes / Error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {history.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-center text-xs text-slate-500">
                      No discovery runs recorded yet.
                    </td>
                  </tr>
                ) : (
                  history.slice(0, 5).map((run) => (
                    <tr key={run.id} className="hover:bg-slate-50/60">
                      <td className="px-3.5 py-2.5 text-slate-700">
                        {new Date(run.started_at).toLocaleString()}
                      </td>
                      <td className="px-3.5 py-2.5 text-slate-600">{run.trigger_type}</td>
                      <td className="px-3.5 py-2.5">
                        <Badge tone={run.status === 'completed' ? 'success' : 'warning'}>
                          <CheckCircle2 className="mr-1 h-3 w-3" />
                          {run.status}
                        </Badge>
                      </td>
                      <td className="px-3.5 py-2.5 text-slate-700">
                        {run.models_added + run.models_updated}
                      </td>
                      <td className="px-3.5 py-2.5 text-slate-500">
                        {run.error_message ?? 'Discovery completed successfully.'}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
