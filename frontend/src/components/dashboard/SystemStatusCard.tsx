import { RefreshCw } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { useGatewayHealth } from '@/hooks/useGatewayHealth';
import { useRequestsList, useUsageMetrics } from '@/hooks/useObservabilityData';
import { useRegisteredModels } from '@/hooks/useRegistryData';

export function SystemStatusCard() {
  const { data: health, isLoading, isError, refetch, isFetching } = useGatewayHealth();
  const modelsQuery = useRegisteredModels({ include_deprecated: false });
  const usageQuery = useUsageMetrics();
  const lastSuccessQuery = useRequestsList({ status: 'succeeded', limit: 1, offset: 0 });

  const renderBackendBadge = () => {
    if (isLoading) return <Badge tone="neutral">Probing /health...</Badge>;
    if (isError || !health) return <Badge tone="warning" dot>Backend Offline / Unreachable</Badge>;
    return <Badge tone="success" dot>Live: {health.status}</Badge>;
  };

  const renderDependencyBadge = (dep?: { configured: boolean; status: string }) => {
    if (!dep) return <Badge tone="neutral">Awaiting API Probe</Badge>;
    if (dep.status === 'connected') return <Badge tone="success" dot>Connected</Badge>;
    if (!dep.configured || dep.status === 'not_configured') {
      return <Badge tone="neutral">Configured (Standby)</Badge>;
    }
    return <Badge tone="warning" dot>Standby / Unreachable</Badge>;
  };

  const availableModelsCount =
    modelsQuery.data?.items.filter((m) => m.is_available).length ?? 0;
  const lastSuccess = lastSuccessQuery.data?.items[0];
  const failedCount = usageQuery.data?.usage?.failed_requests ?? 0;

  return (
    <Card className="flex h-full flex-col">
      <CardHeader
        title="System & Execution Status"
        subtitle="Live API, dependency, streaming, and execution telemetry"
        action={
          <Button
            size="sm"
            onClick={() => {
              void refetch();
              void modelsQuery.refetch();
              void usageQuery.refetch();
              void lastSuccessQuery.refetch();
            }}
            disabled={isFetching}
            icon={<RefreshCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />}
          >
            Check Health
          </Button>
        }
      />
      <CardContent className="flex-1 space-y-2">
        <div className="flex items-center justify-between rounded-lg border border-gateway-border bg-gateway-bg/60 px-3 py-2">
          <div>
            <p className="text-xs font-semibold text-gateway-text">FastAPI Gateway (/health)</p>
            <p className="text-[11px] text-gateway-muted">
              {health ? `${health.service} v${health.version} (${health.environment})` : 'Live HTTP health check endpoint'}
            </p>
          </div>
          {renderBackendBadge()}
        </div>

        <div className="flex items-center justify-between rounded-lg border border-gateway-border bg-gateway-bg/60 px-3.5 py-2.5">
          <div>
            <p className="text-xs font-semibold text-gateway-text">PostgreSQL & Redis</p>
            <p className="text-[11px] text-gateway-muted">
              DB: {health?.dependencies?.postgresql.status ?? 'unprobed'} • Redis:{' '}
              {health?.dependencies?.redis.status ?? 'unprobed'}
            </p>
          </div>
          {renderDependencyBadge(health?.dependencies?.postgresql)}
        </div>

        <div className="flex items-center justify-between rounded-lg border border-gateway-border bg-gateway-bg/60 px-3.5 py-2.5">
          <div>
            <p className="text-xs font-semibold text-gateway-text">Streaming & Execution Pipeline</p>
            <p className="text-[11px] text-gateway-muted">
              SSE streaming active •{' '}
              {modelsQuery.isError
                ? 'Platform catalog (admin-only)'
                : `${availableModelsCount} available models`}{' '}
              • {failedCount} failed reqs
            </p>
          </div>
          <Badge tone="success" dot>
            SSE Supported
          </Badge>
        </div>

        <div className="flex items-center justify-between rounded-lg border border-gateway-border bg-gateway-bg/60 px-3.5 py-2.5">
          <div>
            <p className="text-xs font-semibold text-gateway-text">Last Successful Inference</p>
            <p className="text-[11px] text-gateway-muted">
              {lastSuccess
                ? `${lastSuccess.selected_provider ?? 'provider'} (${lastSuccess.requested_model}) • ${new Date(lastSuccess.requested_at).toLocaleString()}`
                : 'No persisted successful inference yet'}
            </p>
          </div>
          <Badge tone={lastSuccess ? 'success' : 'neutral'}>
            {lastSuccess ? 'Verified' : 'None'}
          </Badge>
        </div>
      </CardContent>
    </Card>
  );
}
