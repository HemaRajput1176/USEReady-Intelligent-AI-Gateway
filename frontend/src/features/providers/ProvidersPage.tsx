import { useState } from 'react';
import {
  AlertCircle,
  Boxes,
  ChevronLeft,
  ChevronRight,
  Clock,
  Database,
  RefreshCw,
} from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, type TableColumn } from '@/components/ui/Table';
import {
  useDiscoveryHistory,
  useDiscoveryStatus,
  useRegisteredProviders,
  useTriggerDiscoveryRefresh,
} from '@/hooks/useRegistryData';
import type { DiscoveryRunItem, ProviderRegistryItem } from '@/types/registry';

const PAGE_SIZE = 15;

const PROVIDER_COLUMNS: TableColumn<ProviderRegistryItem>[] = [
  {
    key: 'provider',
    header: 'Provider',
    render: (row) => (
      <div>
        <p className="font-semibold text-gateway-text">{row.display_name}</p>
        <p className="text-[11px] text-gateway-muted">
          {row.provider_type} • {row.adapter_type} ({row.protocol})
        </p>
      </div>
    ),
  },
  {
    key: 'verification',
    header: 'Verification Status',
    render: (row) => (
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge
          tone={
            row.status === 'available' || row.status === 'verified'
              ? 'success'
              : row.status === 'unavailable'
                ? 'error'
                : 'neutral'
          }
          dot
        >
          {row.status}
        </Badge>
        <Badge tone={row.adapter_validated ? 'primary' : 'warning'}>
          {row.adapter_validated ? 'Adapter Validated' : 'Unverified'}
        </Badge>
      </div>
    ),
  },
  {
    key: 'sync',
    header: 'Discovery Sync',
    render: (row) => (
      <div className="text-[11px] text-gateway-muted">
        <p>
          Source: <span className="font-medium text-gateway-text">{row.discovery_source_type}</span>
        </p>
        <p>
          Last Sync:{' '}
          <span className="font-mono">
            {row.last_successful_sync_at
              ? new Date(row.last_successful_sync_at).toLocaleString()
              : 'Never'}
          </span>
        </p>
        {row.last_error && <p className="text-gateway-error">{row.last_error}</p>}
      </div>
    ),
  },
  {
    key: 'policy',
    header: 'Zero-Cost Eligibility',
    render: (row) => (
      <Badge tone={row.free_tier_eligible && !row.requires_billing ? 'success' : 'error'}>
        {row.free_tier_eligible && !row.requires_billing ? 'Free / Local Eligible' : 'Billing Blocked'}
      </Badge>
    ),
  },
];

const DISCOVERY_COLUMNS: TableColumn<DiscoveryRunItem>[] = [
  {
    key: 'provider',
    header: 'Provider / Timestamp',
    render: (row) => (
      <div>
        <p className="font-semibold text-gateway-text">{row.provider_slug}</p>
        <p className="text-[11px] text-gateway-muted">
          {new Date(row.started_at).toLocaleString()}
        </p>
      </div>
    ),
  },
  {
    key: 'trigger',
    header: 'Trigger',
    render: (row) => <Badge tone="neutral">{row.trigger_type}</Badge>,
  },
  {
    key: 'status',
    header: 'Run Status',
    render: (row) => (
      <Badge
        tone={row.status === 'completed' ? 'success' : row.status === 'failed' ? 'error' : 'warning'}
        dot
      >
        {row.status}
      </Badge>
    ),
  },
  {
    key: 'changes',
    header: 'Added / Updated / Deprecated',
    align: 'right',
    render: (row) => (
      <span className="tabular-nums text-xs text-gateway-text">
        +{row.models_added} / ~{row.models_updated} / -{row.models_deprecated}
      </span>
    ),
  },
  {
    key: 'error',
    header: 'Notes / Error',
    render: (row) => (
      <span className="text-xs text-gateway-muted">{row.error_message ?? 'OK'}</span>
    ),
  },
];

export function ProvidersPage() {
  const [historyOffset, setHistoryOffset] = useState(0);

  const providersQuery = useRegisteredProviders();
  const statusQuery = useDiscoveryStatus();
  const discoveryQuery = useDiscoveryHistory(PAGE_SIZE, historyOffset);
  const refreshMutation = useTriggerDiscoveryRefresh();

  const providers = providersQuery.data?.items ?? [];
  const discoveryRuns = discoveryQuery.data?.items ?? [];
  const historyTotal = discoveryQuery.data?.total ?? discoveryRuns.length;
  const dbConnected = providersQuery.data?.database_connected ?? false;
  const workerStatus = statusQuery.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
            Providers & Automatic Discovery
          </h1>
          <p className="mt-1 text-sm text-gateway-muted">
            Database-driven provider configuration, verification status, and periodic catalog sync.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={dbConnected ? 'success' : 'warning'} dot>
            {providersQuery.isLoading
              ? 'Checking Registry...'
              : providersQuery.isError
                ? 'Backend Unreachable'
                : dbConnected
                  ? 'PostgreSQL Registry Connected'
                  : 'Database Not Connected'}
          </Badge>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => refreshMutation.mutate()}
            disabled={refreshMutation.isPending}
            icon={<RefreshCw className={`h-3.5 w-3.5 ${refreshMutation.isPending ? 'animate-spin' : ''}`} />}
          >
            Trigger Discovery Refresh
          </Button>
        </div>
      </div>

      {/* Discovery Worker Schedule Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-4">
          <p className="text-xs font-medium text-gateway-muted">Discovery Worker</p>
          <div className="mt-2 flex items-center gap-2">
            <Badge tone={workerStatus?.running ? 'success' : 'neutral'} dot>
              {workerStatus?.in_progress
                ? 'Sync In Progress'
                : workerStatus?.running
                  ? 'Scheduled Running'
                  : workerStatus?.enabled
                    ? 'Enabled (Standby)'
                    : 'Manual / Disabled'}
            </Badge>
          </div>
          <p className="mt-1.5 text-[11px] text-gateway-muted">
            Interval: {workerStatus?.interval_minutes ?? 360} min
          </p>
        </Card>

        <Card className="p-4">
          <p className="text-xs font-medium text-gateway-muted">Last Discovery Run</p>
          <p className="mt-2 font-mono text-xs font-semibold text-gateway-text">
            {workerStatus?.last_run_at
              ? new Date(workerStatus.last_run_at).toLocaleString()
              : 'Not run yet'}
          </p>
          <p className="mt-1.5 text-[11px] text-gateway-muted">Completed cycle timestamp</p>
        </Card>

        <Card className="p-4">
          <p className="text-xs font-medium text-gateway-muted">Next Scheduled Discovery</p>
          <div className="mt-2 flex items-center gap-1.5 font-mono text-xs font-semibold text-gateway-text">
            <Clock className="h-3.5 w-3.5 text-gateway-primary" />
            <span>
              {workerStatus?.next_scheduled_run_at
                ? new Date(workerStatus.next_scheduled_run_at).toLocaleString()
                : 'Not scheduled'}
            </span>
          </div>
          <p className="mt-1.5 text-[11px] text-gateway-muted">Controlled by DISCOVERY_ENABLED</p>
        </Card>

        <Card className="p-4">
          <p className="text-xs font-medium text-gateway-muted">Distributed Lock</p>
          <div className="mt-2">
            <Badge tone={workerStatus?.redis_lock_available ? 'success' : 'neutral'} dot>
              {workerStatus?.redis_lock_available ? 'Redis Lock Ready' : 'Local Lock Only'}
            </Badge>
          </div>
          <p className="mt-1.5 text-[11px] text-gateway-muted">Prevents overlapping runs</p>
        </Card>
      </div>

      {refreshMutation.isError && (
        <div className="flex items-center gap-2 rounded-card border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-gateway-error">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>Manual discovery refresh failed or requires administrative authorization.</span>
        </div>
      )}

      {refreshMutation.data && (
        <div className="space-y-2 rounded-card border border-[#CFE3D6] bg-gateway-soft/60 px-4 py-3 text-xs text-gateway-text">
          <p>
            <span className="font-semibold">Discovery Refresh ({refreshMutation.data.status}):</span>{' '}
            {refreshMutation.data.detail}
          </p>
          {refreshMutation.data.results.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {refreshMutation.data.results.map((r) => (
                <Badge
                  key={r.provider_slug}
                  tone={r.status === 'completed' ? 'success' : r.status === 'failed' ? 'error' : 'warning'}
                >
                  {r.provider_slug}: {r.status} (+{r.models_added} / ~{r.models_updated} / -{r.models_deprecated})
                </Badge>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Provider Configuration & Verification Status */}
      <Card>
        <CardHeader
          title="Provider Configuration & Verification Status"
          subtitle="Credential-free registry view (secrets remain in backend environment / vault)"
          action={
            <div className="flex items-center gap-1.5 text-xs text-gateway-muted">
              <Boxes className="h-3.5 w-3.5 text-gateway-primary" />
              <span>{providers.length} registered</span>
            </div>
          }
        />
        {providersQuery.data?.detail && !dbConnected && (
          <CardContent className="border-b border-gateway-border bg-gateway-bg/60 py-3">
            <div className="flex items-center gap-2 text-xs text-gateway-muted">
              <Database className="h-4 w-4 shrink-0 text-gateway-warning" />
              <span>{providersQuery.data.detail}</span>
            </div>
          </CardContent>
        )}
        {providersQuery.isLoading ? (
          <CardContent className="space-y-3">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </CardContent>
        ) : (
          <Table
            columns={PROVIDER_COLUMNS}
            data={providers}
            rowKey={(row) => row.id}
            emptyMessage="No database-registered providers found. Configure PostgreSQL, run Alembic migrations, and register verified local or free-tier providers."
          />
        )}
      </Card>

      {/* Discovery History */}
      <Card>
        <CardHeader
          title="Discovery History"
          subtitle="Scheduled and manual catalog synchronization audit log"
          action={<Badge tone="neutral">{historyTotal} runs</Badge>}
        />
        <Table
          columns={DISCOVERY_COLUMNS}
          data={discoveryRuns}
          rowKey={(row) => row.id}
          emptyMessage="No discovery runs recorded yet. Discovery history populates once PostgreSQL is connected and discovery executes."
        />
        <div className="flex items-center justify-between border-t border-gateway-border px-5 py-3 text-xs text-gateway-muted">
          <span className="tabular-nums">
            Showing {discoveryRuns.length === 0 ? 0 : historyOffset + 1}–
            {historyOffset + discoveryRuns.length} of {historyTotal}
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={historyOffset === 0}
              onClick={() => setHistoryOffset((p) => Math.max(0, p - PAGE_SIZE))}
              icon={<ChevronLeft className="h-3.5 w-3.5" />}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={historyOffset + PAGE_SIZE >= historyTotal}
              onClick={() => setHistoryOffset((p) => p + PAGE_SIZE)}
              icon={<ChevronRight className="h-3.5 w-3.5" />}
            >
              Next
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
