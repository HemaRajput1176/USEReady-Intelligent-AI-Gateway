import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { Card, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Table, type TableColumn } from '@/components/ui/Table';
import { formatCurrencyUsd, formatLatencyMs } from '@/utils/formatters';
import type { RecentRequestLog } from '@/types/gateway';

interface RecentRequestsTableProps {
  requests: RecentRequestLog[];
}

const STATUS_BADGE_MAP: Record<RecentRequestLog['status'], { label: string; tone: 'success' | 'warning' | 'error' }> = {
  success: { label: 'Success', tone: 'success' },
  fallback: { label: 'Fallback', tone: 'warning' },
  error: { label: 'Failed', tone: 'error' },
};

const COLUMNS: TableColumn<RecentRequestLog>[] = [
  {
    key: 'application',
    header: 'Application',
    render: (row) => (
      <div>
        <p className="font-medium text-gateway-text">{row.application}</p>
        <p className="text-[11px] text-gateway-muted">{row.timestamp}</p>
      </div>
    ),
  },
  {
    key: 'model',
    header: 'Model / Provider',
    render: (row) => (
      <div>
        <p className="font-mono text-[11px] font-medium text-gateway-text">{row.model}</p>
        <p className="text-[11px] text-gateway-muted">{row.provider}</p>
      </div>
    ),
  },
  {
    key: 'status',
    header: 'Status',
    render: (row) => {
      const cfg = STATUS_BADGE_MAP[row.status];
      return (
        <Badge tone={cfg.tone} dot>
          {cfg.label}
        </Badge>
      );
    },
  },
  {
    key: 'latency',
    header: 'Latency',
    align: 'right',
    render: (row) => (
      <span className="font-medium">
        {row.latencyMs !== null ? formatLatencyMs(row.latencyMs) : '—'}
      </span>
    ),
  },
  {
    key: 'tokens',
    header: 'Tokens',
    align: 'right',
    render: (row) => (
      <span>
        {row.usageReported && row.totalTokens !== null
          ? row.totalTokens.toLocaleString()
          : 'Not reported'}
      </span>
    ),
  },
  {
    key: 'cost',
    header: 'Cost',
    align: 'right',
    render: (row) => (
      <span className="font-medium">
        {row.estimatedCostUsd !== null ? formatCurrencyUsd(row.estimatedCostUsd) : '—'}
      </span>
    ),
  },
];

export function RecentRequestsTable({ requests }: RecentRequestsTableProps) {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        title="Recent Request Activity"
        subtitle="Persisted gateway execution logs and token cost records"
        action={
          <Link
            to="/requests"
            className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-xs font-medium text-gateway-primary transition-colors hover:bg-gateway-soft/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gateway-primary/30"
          >
            View Logs Module
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        }
      />
      <div className="flex-1">
        <Table
          columns={COLUMNS}
          data={requests}
          rowKey={(row) => row.id}
          emptyMessage="No requests recorded for this workspace yet. Your organization's gateway requests, execution status, token usage and cost records will appear here after the first successful or attempted request."
        />
      </div>
    </Card>
  );
}
