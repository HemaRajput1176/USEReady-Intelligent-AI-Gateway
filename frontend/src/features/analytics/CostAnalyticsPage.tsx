import { AlertCircle, DollarSign, ShieldAlert } from 'lucide-react';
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
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, type TableColumn } from '@/components/ui/Table';
import { useGatewayHealth } from '@/hooks/useGatewayHealth';
import { useRequestsList, useUsageMetrics } from '@/hooks/useObservabilityData';
import { useQuotaGuardrails } from '@/hooks/useRegistryData';
import type { GatewayRequestSummary, UsageBreakdownItem } from '@/types/observability';
import type { QuotaGuardrailItem } from '@/types/registry';

const PROVIDER_COST_COLUMNS: TableColumn<UsageBreakdownItem>[] = [
  {
    key: 'provider',
    header: 'Provider',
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
    header: 'Input / Output / Total Tokens',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {row.total_tokens !== null
          ? `${(row.input_tokens ?? 0).toLocaleString()} / ${(row.output_tokens ?? 0).toLocaleString()} / ${row.total_tokens.toLocaleString()}`
          : 'Not reported'}
      </span>
    ),
  },
  {
    key: 'latency',
    header: 'Avg Latency',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-muted">
        {row.avg_duration_ms !== null && row.avg_duration_ms !== undefined
          ? `${row.avg_duration_ms.toFixed(1)} ms`
          : '—'}
      </span>
    ),
  },
  {
    key: 'cost',
    header: 'Reported Cost',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs font-semibold text-gateway-primary">
        {row.reported_cost_usd !== null ? `$${row.reported_cost_usd.toFixed(4)}` : 'Not reported'}
      </span>
    ),
  },
];

const QUOTA_TOKEN_COLUMNS: TableColumn<QuotaGuardrailItem>[] = [
  {
    key: 'provider',
    header: 'Provider Quota State',
    render: (row) => (
      <div>
        <p className="text-xs font-semibold text-gateway-text">{row.provider_name}</p>
        <p className="font-mono text-[11px] text-gateway-muted">{row.provider_slug}</p>
      </div>
    ),
  },
  {
    key: 'req',
    header: 'Requests Today',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {row.requests_today} / {row.daily_request_limit ?? '∞'}
      </span>
    ),
  },
  {
    key: 'tokens',
    header: 'Tokens (In / Out)',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        {(row.prompt_tokens_total ?? 0).toLocaleString()} /{' '}
        {(row.completion_tokens_total ?? 0).toLocaleString()}
      </span>
    ),
  },
  {
    key: 'spend',
    header: 'Monthly Spend / Cap',
    align: 'right',
    render: (row) => (
      <Badge tone={row.estimated_monthly_spend_usd === 0 ? 'success' : 'error'}>
        ${row.estimated_monthly_spend_usd.toFixed(2)} / ${row.monthly_budget_usd.toFixed(2)}
      </Badge>
    ),
  },
];

const FAILED_COLUMNS: TableColumn<GatewayRequestSummary>[] = [
  {
    key: 'id',
    header: 'Request ID / Time',
    render: (row) => (
      <div>
        <p className="font-mono text-xs font-semibold text-gateway-text">{row.request_id}</p>
        <p className="text-[11px] text-gateway-muted">
          {new Date(row.requested_at).toLocaleString()}
        </p>
      </div>
    ),
  },
  {
    key: 'target',
    header: 'Model / Provider',
    render: (row) => (
      <span className="font-mono text-xs text-gateway-text">
        {row.requested_model} ({row.selected_provider ?? 'unselected'})
      </span>
    ),
  },
  {
    key: 'error',
    header: 'Category & Status',
    render: (row) => (
      <Badge tone="error">
        {row.error_category ?? 'failed'} ({row.http_status_code})
      </Badge>
    ),
  },
  {
    key: 'reason',
    header: 'Sanitized Message',
    render: (row) => (
      <span className="text-xs text-gateway-muted">
        {row.sanitized_error_message ?? 'No failure detail logged.'}
      </span>
    ),
  },
];

export function CostAnalyticsPage() {
  const healthQuery = useGatewayHealth();
  const usageQuery = useUsageMetrics();
  const quotasQuery = useQuotaGuardrails();
  const failedQuery = useRequestsList({ status: 'failed', limit: 20, offset: 0 });

  const usage = usageQuery.data?.usage;
  const ollamaRow = usage?.by_provider.find((p) => p.key === 'ollama');
  const cap = healthQuery.data?.policy?.monthly_spend_cap_usd ?? 0.0;
  const totalCost = usage?.total_reported_cost_usd ?? 0.0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
            Cost & Failure Analytics
          </h1>
          <p className="mt-1 text-sm text-gateway-muted">
            Zero-paid-API spend verification, local Ollama zero-cost attribution, daily/monthly token trends, and failed request analysis.
          </p>
        </div>
        <Badge tone="success" dot>
          Monthly Spend Cap: ${cap.toFixed(2)} USD
        </Badge>
      </div>

      {usageQuery.isError && (
        <div className="flex items-center gap-2 rounded-xl border border-[#FECACA] bg-[#FEF2F2] p-4 text-xs text-[#991B1B]">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>Unable to reach GET /v1/usage. Verify FastAPI backend availability.</span>
        </div>
      )}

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
            <div className="flex items-center justify-between">
              <p className="text-xs font-medium text-gateway-muted">Reported Spend</p>
              <DollarSign className="h-4 w-4 text-gateway-primary" />
            </div>
            <p className="mt-2 text-2xl font-semibold text-gateway-text tabular-nums">
              ${totalCost.toFixed(4)}
            </p>
            <p className="mt-1 text-[11px] text-gateway-muted">
              Cap: ${cap.toFixed(2)} (zero paid billing)
            </p>
          </Card>

          <Card className="p-5">
            <p className="text-xs font-medium text-gateway-muted">Local Ollama ($0.00)</p>
            <p className="mt-2 text-2xl font-semibold text-gateway-text tabular-nums">
              {ollamaRow?.total_tokens !== null && ollamaRow?.total_tokens !== undefined
                ? `${ollamaRow.total_tokens.toLocaleString()} tok`
                : '0 tok'}
            </p>
            <p className="mt-1 text-[11px] text-gateway-muted">
              {ollamaRow?.total_requests ?? 0} local request(s) at $0.00 cost
            </p>
          </Card>

          <Card className="p-5">
            <p className="text-xs font-medium text-gateway-muted">Total Reported Tokens</p>
            <p className="mt-2 text-2xl font-semibold text-gateway-text tabular-nums">
              {usage?.total_tokens !== null && usage?.total_tokens !== undefined
                ? usage.total_tokens.toLocaleString()
                : '0'}
            </p>
            <p className="mt-1 text-[11px] text-gateway-muted">
              Daily buckets: {usage?.daily.length ?? 0} • Monthly: {usage?.monthly.length ?? 0}
            </p>
          </Card>

          <Card className="p-5">
            <div className="flex items-center justify-between">
              <p className="text-xs font-medium text-gateway-muted">Failed Requests</p>
              <ShieldAlert className="h-4 w-4 text-gateway-error" />
            </div>
            <p className="mt-2 text-2xl font-semibold text-gateway-text tabular-nums">
              {usage?.failed_requests ?? 0}
            </p>
            <p className="mt-1 text-[11px] text-gateway-muted">
              Out of {usage?.total_requests ?? 0} persisted request(s)
            </p>
          </Card>
        </div>
      )}

      <Card>
        <CardHeader
          title="Provider-Wise Cost & Token Breakdown"
          subtitle="Aggregated strictly from persisted GatewayRequest usage metadata"
        />
        <CardContent>
          <Table
            columns={PROVIDER_COST_COLUMNS}
            data={usage?.by_provider ?? []}
            rowKey={(r) => r.key}
            emptyMessage="No persisted request records yet."
          />
        </CardContent>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Daily Token Consumption"
            subtitle="Actual reported tokens per UTC date"
          />
          <CardContent>
            {!usage || usage.daily.length === 0 ? (
              <p className="py-8 text-center text-xs text-gateway-muted">
                No daily usage records persisted yet.
              </p>
            ) : (
              <div className="h-60 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={usage.daily}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E8EDE9" vertical={false} />
                    <XAxis dataKey="key" tick={{ fill: '#77827B', fontSize: 11 }} />
                    <YAxis tick={{ fill: '#77827B', fontSize: 11 }} />
                    <Tooltip />
                    <Bar dataKey="total_tokens" name="Total Tokens" fill="#397B61" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Persisted Provider Quota Counters"
            subtitle="Live daily counters & spend caps from PostgreSQL quota_states"
          />
          <CardContent>
            <Table
              columns={QUOTA_TOKEN_COLUMNS}
              data={quotasQuery.data?.items ?? []}
              rowKey={(r) => r.provider_slug}
              emptyMessage="No persisted quota state records."
            />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader
          title="Failed Request Analysis"
          subtitle="Sanitized HTTP error categories and messages (sensitive credentials redacted)"
        />
        <CardContent>
          <Table
            columns={FAILED_COLUMNS}
            data={failedQuery.data?.items ?? []}
            rowKey={(r) => r.request_id}
            emptyMessage="Zero failed requests recorded."
          />
        </CardContent>
      </Card>
    </div>
  );
}
