import { useState } from 'react';
import { AlertCircle, BarChart3, Database } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, type TableColumn } from '@/components/ui/Table';
import { useUsageMetrics } from '@/hooks/useObservabilityData';
import type { UsageBreakdownItem } from '@/types/observability';

const BREAKDOWN_COLUMNS: TableColumn<UsageBreakdownItem>[] = [
  {
    key: 'key',
    header: 'Identifier',
    render: (row) => <span className="font-mono text-xs font-semibold text-gateway-text">{row.key}</span>,
  },
  {
    key: 'requests',
    header: 'Requests (OK / Fail)',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {row.total_requests} ({row.successful_requests} / {row.failed_requests})
      </span>
    ),
  },
  {
    key: 'tokens',
    header: 'Reported Tokens',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {row.total_tokens !== null ? row.total_tokens.toLocaleString() : 'Not reported'}
      </span>
    ),
  },
  {
    key: 'cost',
    header: 'Reported Cost',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {row.reported_cost_usd !== null ? `$${row.reported_cost_usd.toFixed(4)}` : 'Not reported'}
      </span>
    ),
  },
];

export function UsageAnalyticsPage() {
  const [providerFilter, setProviderFilter] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const usageQuery = useUsageMetrics({
    provider: providerFilter.trim() || undefined,
    date_from: dateFrom ? `${dateFrom}T00:00:00Z` : undefined,
    date_to: dateTo ? `${dateTo}T23:59:59Z` : undefined,
  });

  const usage = usageQuery.data?.usage;
  const dbConnected = usageQuery.data?.database_connected ?? false;

  const formatTokenSummary = (val: number | null | undefined) => {
    if (val === null || val === undefined) return 'Not reported';
    return val.toLocaleString();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
            Usage Analytics
          </h1>
          <p className="mt-1 text-sm text-gateway-muted">
            Real persisted request and token aggregations distinguishing unreported usage from zero.
          </p>
        </div>
        <Badge tone={usageQuery.isError ? 'error' : dbConnected ? 'success' : 'warning'} dot>
          {usageQuery.isLoading
            ? 'Loading Usage...'
            : usageQuery.isError
              ? 'API Error'
              : dbConnected
                ? 'Persisted PostgreSQL Aggregates'
                : 'Database Unavailable'}
        </Badge>
      </div>

      {/* Filters */}
      <Card>
        <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <input
            type="text"
            value={providerFilter}
            onChange={(e) => setProviderFilter(e.target.value)}
            placeholder="Filter by provider slug..."
            className="h-9 rounded-control border border-gateway-border bg-gateway-bg px-3 text-xs text-gateway-text placeholder:text-gateway-muted focus:border-gateway-primary focus:bg-gateway-card focus:outline-none"
          />
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            aria-label="Usage from date"
            className="h-9 rounded-control border border-gateway-border bg-gateway-bg px-3 text-xs text-gateway-text focus:border-gateway-primary focus:bg-gateway-card focus:outline-none"
          />
          <input
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            aria-label="Usage to date"
            className="h-9 rounded-control border border-gateway-border bg-gateway-bg px-3 text-xs text-gateway-text focus:border-gateway-primary focus:bg-gateway-card focus:outline-none"
          />
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setProviderFilter('');
              setDateFrom('');
              setDateTo('');
            }}
            className="h-9"
          >
            Reset Filters
          </Button>
        </CardContent>
      </Card>

      {usageQuery.isError && (
        <div className="flex items-center gap-2 rounded-card border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-gateway-error">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>Unable to reach GET /v1/usage. Ensure the backend service is running.</span>
        </div>
      )}

      {usageQuery.data?.detail && !dbConnected && (
        <div className="flex items-center gap-2 rounded-card border border-gateway-border bg-gateway-card px-4 py-3 text-xs text-gateway-muted">
          <Database className="h-4 w-4 shrink-0 text-gateway-warning" />
          <span>{usageQuery.data.detail}</span>
        </div>
      )}

      {/* Summary KPIs */}
      {usageQuery.isLoading ? (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
        </div>
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          <Card className="p-5">
            <p className="text-xs font-medium text-gateway-muted">Total Requests</p>
            <p className="mt-2 text-2xl font-semibold text-gateway-text tabular-nums">
              {usage?.total_requests ?? 0}
            </p>
            <p className="mt-1 text-[11px] text-gateway-muted tabular-nums">
              {usage?.successful_requests ?? 0} succeeded • {usage?.failed_requests ?? 0} failed
            </p>
          </Card>

          <Card className="p-5">
            <p className="text-xs font-medium text-gateway-muted">Total Reported Tokens</p>
            <p className="mt-2 text-2xl font-semibold text-gateway-text tabular-nums">
              {formatTokenSummary(usage?.total_tokens)}
            </p>
            <p className="mt-1 text-[11px] text-gateway-muted tabular-nums">
              {usage?.requests_with_reported_usage ?? 0} reported •{' '}
              {usage?.requests_without_reported_usage ?? 0} omitted
            </p>
          </Card>

          <Card className="p-5">
            <p className="text-xs font-medium text-gateway-muted">Input / Output Tokens</p>
            <p className="mt-2 text-lg font-semibold text-gateway-text tabular-nums">
              {formatTokenSummary(usage?.total_input_tokens)} /{' '}
              {formatTokenSummary(usage?.total_output_tokens)}
            </p>
            <p className="mt-1 text-[11px] text-gateway-muted">
              Only summed from provider-reported usage
            </p>
          </Card>

          <Card className="p-5">
            <p className="text-xs font-medium text-gateway-muted">Reported Cost (USD)</p>
            <p className="mt-2 text-2xl font-semibold text-gateway-text tabular-nums">
              {usage?.total_reported_cost_usd !== null && usage?.total_reported_cost_usd !== undefined
                ? `$${usage.total_reported_cost_usd.toFixed(4)}`
                : 'Not reported'}
            </p>
            <p className="mt-1 text-[11px] text-gateway-muted">Zero-paid-API cap: $0.00</p>
          </Card>
        </div>
      )}

      {/* Daily Chart */}
      <Card>
        <CardHeader
          title="Daily Request Volume"
          subtitle="Persisted daily request totals from gateway_requests"
          action={<BarChart3 className="h-4 w-4 text-gateway-primary" />}
        />
        <CardContent>
          {!usage || usage.daily.length === 0 ? (
            <div className="flex h-52 flex-col items-center justify-center rounded-xl border border-dashed border-gateway-border bg-gateway-bg/70 px-6 text-center">
              <p className="text-xs font-semibold text-gateway-text">No Daily Usage Records Yet</p>
              <p className="mt-1 max-w-md text-[11px] text-gateway-muted">
                Daily usage bars render once gateway requests have been persisted in PostgreSQL.
              </p>
            </div>
          ) : (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={usage.daily} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E8EDE9" vertical={false} />
                  <XAxis dataKey="key" axisLine={false} tickLine={false} tick={{ fill: '#77827B', fontSize: 11 }} />
                  <YAxis axisLine={false} tickLine={false} tick={{ fill: '#77827B', fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="total_requests" name="Requests" fill="#397B61" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Provider & Model Breakdowns */}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Usage by Provider" subtitle="Aggregated from persisted requests" />
          <Table
            columns={BREAKDOWN_COLUMNS}
            data={usage?.by_provider ?? []}
            rowKey={(row) => row.key}
            emptyMessage="No persisted provider usage records."
          />
        </Card>
        <Card>
          <CardHeader title="Usage by Model" subtitle="Aggregated from persisted requests" />
          <Table
            columns={BREAKDOWN_COLUMNS}
            data={usage?.by_model ?? []}
            rowKey={(row) => row.key}
            emptyMessage="No persisted model usage records."
          />
        </Card>
      </div>
    </div>
  );
}
