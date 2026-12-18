import { Activity, CheckCircle2, DollarSign, Layers, Play, RefreshCw } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { KpiCard } from '@/components/dashboard/KpiCard';
import { RequestVolumeChart } from '@/components/dashboard/RequestVolumeChart';
import { ProviderPerformanceChart } from '@/components/dashboard/ProviderPerformanceChart';
import { RecentRequestsTable } from '@/components/dashboard/RecentRequestsTable';
import { ProviderHealthSummary } from '@/components/dashboard/ProviderHealthSummary';
import { QuickActionsPanel } from '@/components/dashboard/QuickActionsPanel';
import { SystemStatusCard } from '@/components/dashboard/SystemStatusCard';
import { useOverviewData } from '@/hooks/useOverviewData';

const KPI_ICONS = [Layers, CheckCircle2, Activity, DollarSign];

export function OverviewPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const {
    kpis,
    requestVolume,
    providerPerformance,
    recentRequests,
    providerHealth,
    health,
  } = useOverviewData();

  return (
    <div className="space-y-4">
      {/* A. Enterprise Header Strip */}
      <section className="flex flex-col gap-3 rounded-xl border border-gateway-border bg-gateway-card px-5 py-3.5 shadow-sm sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center rounded-full bg-gateway-soft px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-gateway-primary">
              Enterprise Control Plane
            </span>
          </div>
          <h1 className="mt-1 text-xl font-semibold tracking-tight text-gateway-text">
            USEReady Dashboard
          </h1>
          <p className="mt-0.5 text-xs text-gateway-muted">
            Live gateway health, workspace request telemetry, and zero-paid-API policy enforcement.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={health?.status === 'healthy' ? 'success' : 'warning'} dot>
            {health ? `Gateway ${health.status}` : 'Checking health...'}
          </Badge>
          <Badge tone="primary">Zero-Paid ($0.00)</Badge>
          <Button
            type="button"
            variant="outline"
            size="sm"
            icon={<RefreshCw className="h-3.5 w-3.5" />}
            onClick={() => void queryClient.invalidateQueries()}
          >
            Refresh
          </Button>
          <Button
            type="button"
            size="sm"
            icon={<Play className="h-3.5 w-3.5" />}
            onClick={() => navigate('/playground')}
          >
            Open Playground
          </Button>
        </div>
      </section>

      {/* B. KPI Cards */}
      <section aria-label="Key Performance Indicators" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {kpis.map((metric, index) => (
          <KpiCard
            key={metric.id}
            metric={metric}
            icon={KPI_ICONS[index] ?? Activity}
            index={index}
          />
        ))}
      </section>

      {/* C. Analytics Section - Charts */}
      <section className="grid gap-4 lg:grid-cols-2">
        <RequestVolumeChart data={requestVolume} />
        <ProviderPerformanceChart data={providerPerformance} />
      </section>

      {/* C. Analytics Section - Recent Activity & Provider Health */}
      <section className="grid gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <RecentRequestsTable requests={recentRequests} />
        </div>
        <div>
          <ProviderHealthSummary providers={providerHealth} />
        </div>
      </section>

      {/* D. Quick Actions & E. System Status */}
      <section className="grid gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <QuickActionsPanel />
        </div>
        <div>
          <SystemStatusCard />
        </div>
      </section>
    </div>
  );
}
