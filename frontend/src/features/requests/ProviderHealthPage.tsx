import { useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Database,
  Gauge,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { useGatewayHealth } from '@/hooks/useGatewayHealth';
import { useRequestsList } from '@/hooks/useObservabilityData';
import { useDiscoveryStatus, useRegisteredProviders } from '@/hooks/useRegistryData';
import {
  useCircuitBreakers,
  useRateLimitsOverview,
  useResetCircuitBreaker,
} from '@/hooks/useReliabilityData';
import type { CircuitBreakerItem } from '@/types/reliability';

export function ProviderHealthPage() {
  const healthQuery = useGatewayHealth();
  const providersQuery = useRegisteredProviders();
  const discoveryQuery = useDiscoveryStatus();
  const rlQuery = useRateLimitsOverview();
  const failedQuery = useRequestsList({ status: 'failed', limit: 10, offset: 0 });
  const cbQuery = useCircuitBreakers();
  const resetMutation = useResetCircuitBreaker();

  const [inspectedCb, setInspectedCb] = useState<CircuitBreakerItem | null>(null);

  const items = cbQuery.data?.items ?? [];
  const redisConnected = cbQuery.data?.redis_connected ?? false;
  const providers = providersQuery.data?.items ?? [];
  const failedItems = failedQuery.data?.items ?? [];

  function refreshAll() {
    void healthQuery.refetch();
    void providersQuery.refetch();
    void discoveryQuery.refetch();
    void rlQuery.refetch();
    void failedQuery.refetch();
    void cbQuery.refetch();
  }

  return (
    <div className="space-y-6">
      {/* 1. Compact Header & Live Refresh */}
      <div className="flex flex-col gap-3 border-b border-[#E5EBE7] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[#172B26]">
            Provider Health &amp; Circuit Breakers
          </h1>
          <p className="mt-1 text-xs text-[#68756F]">
            Distributed circuit state, infrastructure connectivity, and provider reliability
            telemetry.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={redisConnected ? 'success' : 'error'}>
            Redis: {redisConnected ? 'Connected' : 'Disconnected'}
          </Badge>
          <Button size="sm" variant="secondary" onClick={refreshAll}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            Refresh All
          </Button>
        </div>
      </div>

      {/* 2. Infrastructure Health Strip */}
      <div className="grid grid-cols-2 divide-y divide-[#E5EBE7] rounded-lg border border-[#E5EBE7] bg-white lg:grid-cols-5 lg:divide-x lg:divide-y-0">
        <div className="px-4 py-3">
          <div className="flex items-center gap-1.5 text-xs text-[#68756F]">
            <Server className="h-3.5 w-3.5 text-[#16835D]" />
            Gateway API
          </div>
          <div className="mt-1 text-sm font-semibold text-[#172B26]">
            {healthQuery.isLoading
              ? 'Checking...'
              : healthQuery.data?.status === 'healthy'
                ? 'Healthy'
                : 'Degraded'}
          </div>
        </div>
        <div className="px-4 py-3">
          <div className="flex items-center gap-1.5 text-xs text-[#68756F]">
            <Database className="h-3.5 w-3.5 text-[#16835D]" />
            PostgreSQL Registry
          </div>
          <div className="mt-1 text-sm font-semibold text-[#172B26]">
            {providersQuery.data?.database_connected ? 'Connected' : 'Unavailable'}
          </div>
        </div>
        <div className="px-4 py-3">
          <div className="flex items-center gap-1.5 text-xs text-[#68756F]">
            <Zap className="h-3.5 w-3.5 text-[#16835D]" />
            Redis Circuit Store
          </div>
          <div className="mt-1 text-sm font-semibold text-[#172B26]">
            {redisConnected ? 'Connected' : 'Disconnected'}
          </div>
        </div>
        <div className="px-4 py-3">
          <div className="flex items-center gap-1.5 text-xs text-[#68756F]">
            <Activity className="h-3.5 w-3.5 text-[#16835D]" />
            Discovery Sync
          </div>
          <div className="mt-1 text-sm font-semibold text-[#172B26]">
            {discoveryQuery.data?.enabled ? 'Active' : 'Manual'}
          </div>
        </div>
        <div className="px-4 py-3">
          <div className="flex items-center gap-1.5 text-xs text-[#68756F]">
            <ShieldCheck className="h-3.5 w-3.5 text-[#16835D]" />
            Zero-Paid Policy
          </div>
          <div className="mt-1 text-sm font-semibold text-[#16835D]">Enforced ($0.00)</div>
        </div>
      </div>

      {/* 3. Distributed Circuit Monitor */}
      <div className="rounded-lg border border-[#E5EBE7] bg-white">
        <div className="flex items-center justify-between border-b border-[#E5EBE7] px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-[#172B26]">Distributed Circuit Monitor</h2>
            <p className="text-xs text-[#68756F]">
              Real-time Redis-backed circuit breaker state per registered provider.
            </p>
          </div>
          <span className="text-xs text-[#68756F]">{items.length} circuits</span>
        </div>
        <div className="p-5">
          {cbQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-12 w-full" />
              <Skeleton className="h-12 w-full" />
            </div>
          ) : cbQuery.isError ? (
            <div className="flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">
              <AlertCircle className="h-4 w-4" />
              Failed to load circuit breaker state from GET /admin/circuit-breakers.
            </div>
          ) : items.length === 0 ? (
            <div className="rounded-md border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-6 text-center text-xs text-[#68756F]">
              No provider circuits registered yet.
            </div>
          ) : (
            <div className="divide-y divide-[#E5EBE7]">
              {items.map((cb) => (
                <div
                  key={cb.provider_id}
                  className="flex flex-col justify-between gap-3 py-3 sm:flex-row sm:items-center"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-[#172B26]">
                        {cb.provider_id}
                      </span>
                      <Badge
                        tone={
                          cb.state === 'closed'
                            ? 'success'
                            : cb.state === 'open'
                              ? 'error'
                              : 'warning'
                        }
                      >
                        {cb.state.toUpperCase()}
                      </Badge>
                    </div>
                    <p className="mt-0.5 text-xs text-[#68756F]">
                      Failures: {cb.failure_count ?? 0} / {cb.failure_threshold} • Recovery:{' '}
                      {cb.recovery_timeout_seconds}s
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setInspectedCb(cb)}
                    >
                      Inspect
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={resetMutation.isPending}
                      onClick={() => resetMutation.mutate(cb.provider_id)}
                    >
                      <RotateCcw className="mr-1 h-3.5 w-3.5" />
                      Reset
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 4. Asymmetric Split: Provider Diagnostics (Left) + Rate Limit Utilization (Right) */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Provider Connectivity & Eligibility */}
        <div className="rounded-lg border border-[#E5EBE7] bg-white p-5 lg:col-span-7">
          <h2 className="text-sm font-semibold text-[#172B26]">
            Provider Connectivity &amp; Eligibility
          </h2>
          <p className="mt-0.5 text-xs text-[#68756F]">
            Registered adapters and zero-paid policy eligibility.
          </p>
          <div className="mt-4 space-y-2.5">
            {providers.length === 0 ? (
              <p className="text-xs text-[#68756F]">No providers loaded from registry.</p>
            ) : (
              providers.map((p) => (
                <div
                  key={p.slug}
                  className="flex items-center justify-between rounded-md border border-[#E5EBE7] bg-[#F8FAF9] px-3.5 py-2.5 text-xs"
                >
                  <div>
                    <div className="font-semibold text-[#172B26]">
                      {p.display_name} <span className="font-mono text-[#68756F]">({p.slug})</span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-[#68756F]">
                      {p.free_tier_eligible && !p.requires_billing
                        ? 'Eligible under Zero-Paid Policy'
                        : 'Blocked (Billing required)'}
                    </div>
                  </div>
                  <Badge tone={p.free_tier_eligible && !p.requires_billing ? 'success' : 'error'}>
                    {p.status}
                  </Badge>
                </div>
              ))
            )}
          </div>
        </div>

        {/* RPM / TPM Utilization */}
        <div className="rounded-lg border border-[#E5EBE7] bg-white p-5 lg:col-span-5">
          <div className="flex items-center gap-1.5 text-sm font-semibold text-[#172B26]">
            <Gauge className="h-4 w-4 text-[#16835D]" />
            Rate Limit Utilization
          </div>
          <p className="mt-0.5 text-xs text-[#68756F]">
            Current RPM and TPM quotas enforced by Redis.
          </p>
          <div className="mt-4 space-y-3 text-xs">
            <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
              <span className="text-[#68756F]">Rate Limiter</span>
              <span className="font-semibold text-[#172B26]">
                {rlQuery.data?.rate_limit_enabled ? 'Enabled' : 'Disabled'}
              </span>
            </div>
            <div className="flex justify-between border-b border-[#E5EBE7] pb-2">
              <span className="text-[#68756F]">Redis Backing</span>
              <span className="font-mono text-[#172B26]">
                {rlQuery.data?.redis_connected ? 'Connected' : 'Disconnected'}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-[#68756F]">Policy Status</span>
              <span className="font-mono text-[#172B26]">
                {rlQuery.data?.rate_limit_enabled ? 'Active' : 'Inactive'}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* 5. Chronological Provider-Error Stream */}
      <div className="rounded-lg border border-[#E5EBE7] bg-white p-5">
        <h2 className="text-sm font-semibold text-[#172B26]">Recent Provider-Error Stream</h2>
        <p className="mt-0.5 text-xs text-[#68756F]">
          Latest failed gateway requests persisted in PostgreSQL.
        </p>
        <div className="mt-3">
          {failedItems.length === 0 ? (
            <div className="flex items-center gap-2 rounded-md border border-dashed border-[#E5EBE7] bg-[#F8FAF9] px-4 py-4 text-xs text-[#68756F]">
              <CheckCircle2 className="h-4 w-4 text-[#16835D]" />
              No recent failed requests recorded.
            </div>
          ) : (
            <div className="divide-y divide-[#E5EBE7]">
              {failedItems.map((f) => (
                <div
                  key={f.request_id}
                  className="flex flex-col justify-between gap-1 py-2 text-xs sm:flex-row sm:items-center"
                >
                  <div>
                    <span className="font-mono font-semibold text-[#172B26]">
                      {f.request_id.slice(0, 12)}…
                    </span>{' '}
                    <span className="text-[#68756F]">
                      {f.selected_provider ?? 'unselected'} / {f.requested_model}
                    </span>
                  </div>
                  <div className="text-[#68756F]">
                    HTTP {f.http_status_code} • {new Date(f.requested_at).toLocaleString()}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Circuit Inspector Modal */}
      {inspectedCb && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
          <div className="w-full max-w-md rounded-lg border border-[#E5EBE7] bg-white p-5 shadow-lg">
            <div className="flex items-center justify-between border-b border-[#E5EBE7] pb-3">
              <h3 className="font-mono text-sm font-semibold text-[#172B26]">
                Circuit: {inspectedCb.provider_id}
              </h3>
              <button
                type="button"
                onClick={() => setInspectedCb(null)}
                className="text-xs text-[#68756F] hover:text-[#172B26]"
              >
                Close
              </button>
            </div>
            <div className="mt-3 space-y-2 text-xs">
              <div className="flex justify-between">
                <span className="text-[#68756F]">State</span>
                <span className="font-semibold text-[#172B26]">{inspectedCb.state}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#68756F]">Failure Count</span>
                <span className="font-mono text-[#172B26]">{inspectedCb.failure_count ?? 0}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#68756F]">Last Failure</span>
                <span className="font-mono text-[#172B26]">
                  {inspectedCb.last_failure_at
                    ? new Date(inspectedCb.last_failure_at).toLocaleString()
                    : 'None'}
                </span>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
