import { AlertCircle, Database, Gauge, RefreshCw, Server } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, type TableColumn } from '@/components/ui/Table';
import { useQuotaGuardrails } from '@/hooks/useRegistryData';
import { useRateLimitsOverview } from '@/hooks/useReliabilityData';
import type { QuotaGuardrailItem } from '@/types/registry';
import type { RateLimitScopeStatus } from '@/types/reliability';

const RATE_LIMIT_COLUMNS: TableColumn<RateLimitScopeStatus>[] = [
  {
    key: 'scope',
    header: 'Scope',
    render: (row) => (
      <div>
        <p className="font-mono text-xs font-semibold text-gateway-text">{row.scope}</p>
        <p className="text-[11px] uppercase tracking-wider text-gateway-muted">{row.scope_type}</p>
      </div>
    ),
  },
  {
    key: 'rpm',
    header: 'RPM (Used / Limit)',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {row.rpm_used !== null ? row.rpm_used.toLocaleString() : '—'} / {row.rpm_limit.toLocaleString()}
      </span>
    ),
  },
  {
    key: 'rpm_rem',
    header: 'RPM Remaining',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs font-medium text-gateway-text">
        {row.rpm_remaining !== null ? row.rpm_remaining.toLocaleString() : 'Unavailable'}
      </span>
    ),
  },
  {
    key: 'tpm',
    header: 'TPM (Used / Limit)',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {row.tpm_used !== null ? row.tpm_used.toLocaleString() : '—'} / {row.tpm_limit.toLocaleString()}
      </span>
    ),
  },
  {
    key: 'tpm_rem',
    header: 'TPM Remaining',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs font-medium text-gateway-text">
        {row.tpm_remaining !== null ? row.tpm_remaining.toLocaleString() : 'Unavailable'}
      </span>
    ),
  },
  {
    key: 'reset',
    header: 'Window Reset',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-muted">
        {row.window_reset_seconds !== null ? `${row.window_reset_seconds}s` : '—'}
      </span>
    ),
  },
];

const QUOTA_COLUMNS: TableColumn<QuotaGuardrailItem>[] = [
  {
    key: 'provider',
    header: 'Provider',
    render: (row) => (
      <div>
        <p className="font-semibold text-gateway-text">{row.provider_name}</p>
        <p className="text-[11px] text-gateway-muted">{row.provider_slug}</p>
      </div>
    ),
  },
  {
    key: 'limits',
    header: 'RPM / TPM / Daily Limits',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {row.rpm_limit ?? '—'} RPM • {row.tpm_limit ?? '—'} TPM • {row.daily_request_limit ?? '—'} / day
      </span>
    ),
  },
  {
    key: 'budget',
    header: 'Monthly Spend / Cap',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs font-medium text-gateway-text">
        ${row.estimated_monthly_spend_usd.toFixed(2)} / ${row.monthly_budget_usd.toFixed(2)}
      </span>
    ),
  },
  {
    key: 'status',
    header: 'Guardrail Status',
    render: (row) => (
      <Badge
        tone={row.requires_billing || row.free_quota_exhausted ? 'error' : 'success'}
        dot
      >
        {row.requires_billing
          ? 'Blocked (Paid)'
          : row.free_quota_exhausted
            ? 'Quota Exhausted'
            : 'Within Free Policy'}
      </Badge>
    ),
  },
];

export function RateLimitsPage() {
  const rateLimitsQuery = useRateLimitsOverview();
  const quotasQuery = useQuotaGuardrails();

  const scopes = rateLimitsQuery.data?.scopes ?? [];
  const redisConnected = rateLimitsQuery.data?.redis_connected ?? false;
  const quotas = quotasQuery.data?.items ?? [];
  const dbConnected = quotasQuery.data?.database_connected ?? false;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
            Distributed Rate Limits & Cost Guardrails
          </h1>
          <p className="mt-1 text-sm text-gateway-muted">
            Redis-backed RPM/TPM sliding window counters alongside zero-paid-API budget limits.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge
            tone={rateLimitsQuery.isError ? 'error' : redisConnected ? 'success' : 'warning'}
            dot
          >
            {rateLimitsQuery.isLoading
              ? 'Checking Redis...'
              : rateLimitsQuery.isError
                ? 'API Error'
                : redisConnected
                  ? 'Redis Connected'
                  : 'Redis Unavailable'}
          </Badge>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void rateLimitsQuery.refetch()}
            disabled={rateLimitsQuery.isFetching}
            icon={<RefreshCw className={`h-3.5 w-3.5 ${rateLimitsQuery.isFetching ? 'animate-spin' : ''}`} />}
          >
            Refresh
          </Button>
        </div>
      </div>

      {/* Distributed Rate Limits Card */}
      <Card>
        <CardHeader
          title="Active Rate-Limit Scopes (RPM & TPM)"
          subtitle={
            rateLimitsQuery.data
              ? `Window: ${rateLimitsQuery.data.window_seconds}s • Enforced when Redis is active`
              : 'Global, API-key, and per-provider throughput limits'
          }
          action={
            <div className="flex items-center gap-1.5 text-xs text-gateway-muted">
              <Server className="h-3.5 w-3.5 text-gateway-primary" />
              <span>{scopes.length} scopes</span>
            </div>
          }
        />

        {rateLimitsQuery.isError && (
          <CardContent className="border-b border-gateway-border bg-[#FEF2F2] py-3">
            <div className="flex items-center gap-2 text-xs text-gateway-error">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>Failed to load GET /admin/rate-limits. Ensure the backend service is running.</span>
            </div>
          </CardContent>
        )}

        {rateLimitsQuery.data?.detail && !redisConnected && (
          <CardContent className="border-b border-gateway-border bg-gateway-bg/60 py-3">
            <div className="flex items-center gap-2 text-xs text-gateway-muted">
              <Server className="h-4 w-4 shrink-0 text-gateway-warning" />
              <span>{rateLimitsQuery.data.detail}</span>
            </div>
          </CardContent>
        )}

        {rateLimitsQuery.isLoading ? (
          <CardContent className="space-y-3">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </CardContent>
        ) : (
          <Table
            columns={RATE_LIMIT_COLUMNS}
            data={scopes}
            rowKey={(row) => row.scope}
            emptyMessage="No rate-limit scopes returned by backend."
          />
        )}
      </Card>

      {/* Persisted Quota Guardrails Card */}
      <Card>
        <CardHeader
          title="Provider Quota & Budget State"
          subtitle="Pre-execution BudgetGuard enforces $0.00 paid spending cap"
          action={
            <div className="flex items-center gap-1.5 text-xs text-gateway-muted">
              <Gauge className="h-3.5 w-3.5 text-gateway-primary" />
              <span>{quotas.length} policies</span>
            </div>
          }
        />
        {quotasQuery.data?.detail && !dbConnected && (
          <CardContent className="border-b border-gateway-border bg-gateway-bg/60 py-3">
            <div className="flex items-center gap-2 text-xs text-gateway-muted">
              <Database className="h-4 w-4 shrink-0 text-gateway-warning" />
              <span>{quotasQuery.data.detail}</span>
            </div>
          </CardContent>
        )}
        <Table
          columns={QUOTA_COLUMNS}
          data={quotas}
          rowKey={(row) => row.provider_slug}
          emptyMessage="No persisted provider quota records yet. BudgetGuard enforces a strict $0.00 paid spending cap globally."
        />
      </Card>
    </div>
  );
}
