import { useMemo } from 'react';
import { useGatewayHealth } from '@/hooks/useGatewayHealth';
import { useRequestsList, useUsageMetrics } from '@/hooks/useObservabilityData';
import { useRegisteredProviders } from '@/hooks/useRegistryData';
import type {
  KpiMetric,
  ProviderHealthSummaryItem,
  ProviderPerformanceItem,
  RecentRequestLog,
  RequestVolumePoint,
} from '@/types/gateway';

export function useOverviewData() {
  const healthQuery = useGatewayHealth();
  const usageQuery = useUsageMetrics();
  const requestsQuery = useRequestsList({ limit: 8, offset: 0 });
  const providersQuery = useRegisteredProviders();

  const health = healthQuery.data;

  const kpis: KpiMetric[] = useMemo(() => {
    const usage = usageQuery.data?.usage;
    const dbConnected = usageQuery.data?.database_connected ?? false;
    const totalReq = usage?.total_requests ?? 0;
    const successPct =
      totalReq > 0 && usage
        ? `${((usage.successful_requests / totalReq) * 100).toFixed(1)}%`
        : 'N/A';
    const avgLatencyStr =
      usage?.avg_duration_ms !== null && usage?.avg_duration_ms !== undefined
        ? `${usage.avg_duration_ms.toFixed(0)} ms`
        : 'No latency data';
    const totalTokStr =
      usage?.total_tokens !== null && usage?.total_tokens !== undefined
        ? usage.total_tokens.toLocaleString()
        : '0';

    return [
      {
        id: 'total-requests',
        label: 'Total Requests',
        value: dbConnected ? totalReq.toLocaleString() : 'Unavailable',
        unit: dbConnected && usage ? `${usage.failed_requests} failed` : '',
        timeframe: 'All persisted requests',
        changeLabel:
          dbConnected && totalReq > 0
            ? `Avg latency: ${avgLatencyStr}`
            : 'No persisted requests yet',
        trend: totalReq > 0 ? 'up' : 'neutral',
        tone: dbConnected ? 'primary' : 'warning',
        dataOrigin: dbConnected ? 'persisted' : 'unavailable',
        originLabel: dbConnected ? 'PostgreSQL' : 'Unavailable',
      },
      {
        id: 'successful-requests',
        label: 'Success Rate',
        value: dbConnected ? successPct : 'Unavailable',
        unit: dbConnected && usage ? `${usage.successful_requests} ok / ${totalReq} total` : '',
        timeframe: 'Persisted HTTP outcomes',
        changeLabel:
          !dbConnected
            ? 'Database unavailable'
            : totalReq === 0
              ? 'No observations yet'
              : `${usage?.failed_requests ?? 0} failed / rejected`,
        trend: totalReq > 0 ? 'up' : 'neutral',
        tone:
          !dbConnected
            ? 'warning'
            : totalReq === 0
              ? 'neutral'
              : usage && usage.failed_requests === 0
                ? 'success'
                : 'primary',
        dataOrigin: dbConnected ? 'persisted' : 'unavailable',
        originLabel: dbConnected ? 'PostgreSQL' : 'Unavailable',
      },
      {
        id: 'tokens-latency',
        label: 'Tokens & Latency',
        value: dbConnected ? totalTokStr : 'Unavailable',
        unit: dbConnected ? (usage?.avg_duration_ms != null ? `Avg ${avgLatencyStr}` : avgLatencyStr) : '',
        timeframe: 'Reported usage only',
        changeLabel:
          dbConnected && usage
            ? `${usage.requests_with_reported_usage} reported / ${usage.requests_without_reported_usage} omitted`
            : 'Database unavailable',
        trend: 'neutral',
        tone: 'primary',
        dataOrigin: dbConnected ? 'persisted' : 'unavailable',
        originLabel: dbConnected ? 'Telemetry' : 'Unavailable',
      },
      {
        id: 'estimated-cost',
        label: 'Spend / Policy Cap',
        value:
          usage?.total_reported_cost_usd !== null && usage?.total_reported_cost_usd !== undefined
            ? `$${usage.total_reported_cost_usd.toFixed(2)}`
            : '$0.00',
        unit: 'USD',
        timeframe: `Cap: $${(health?.policy?.monthly_spend_cap_usd ?? 0).toFixed(2)} / month`,
        changeLabel:
          health?.policy?.zero_paid_api_policy !== false
            ? 'Zero-paid-API policy enforced'
            : 'Budget guard configured',
        trend: 'neutral',
        tone: 'success',
        dataOrigin: health ? 'live' : 'unavailable',
        originLabel: 'Zero-Paid',
      },
    ];
  }, [health, usageQuery.data]);

  const requestVolume: RequestVolumePoint[] = useMemo(() => {
    const daily = usageQuery.data?.usage?.daily ?? [];
    return daily.map((item) => ({
      date: item.key,
      totalRequests: item.total_requests,
      successfulRequests: item.successful_requests,
      failedRequests: item.failed_requests,
    }));
  }, [usageQuery.data]);

  const providerPerformance: ProviderPerformanceItem[] = useMemo(() => {
    const usage = usageQuery.data?.usage;
    if (!usage || usage.by_provider.length === 0) return [];
    const total = Math.max(1, usage.total_requests);
    return usage.by_provider
      .filter((item) => item.key !== 'unselected' && item.avg_duration_ms !== null && item.avg_duration_ms !== undefined)
      .map((item) => ({
        provider: item.key,
        avgLatencyMs: Math.round(item.avg_duration_ms ?? 0),
        successRate:
          item.total_requests > 0
            ? Math.round((item.successful_requests / item.total_requests) * 100)
            : 0,
        requestsSharePct: Math.round((item.total_requests / total) * 100),
        status: item.failed_requests === 0 ? ('healthy' as const) : ('degraded' as const),
      }));
  }, [usageQuery.data]);

  const recentRequests: RecentRequestLog[] = useMemo(() => {
    const items = requestsQuery.data?.items ?? [];
    return items.map((item) => ({
      id: item.request_id,
      timestamp: new Date(item.requested_at).toLocaleString(),
      application: item.api_key_id ?? 'local-dev-anonymous',
      model: item.requested_model,
      provider: item.selected_provider ?? 'Unselected',
      status:
        item.status === 'succeeded'
          ? item.fallback_triggered
            ? 'fallback'
            : 'success'
          : 'error',
      latencyMs: item.total_duration_ms,
      totalTokens: item.total_tokens,
      usageReported: item.usage_reported,
      estimatedCostUsd: item.actual_cost_usd,
    }));
  }, [requestsQuery.data]);

  const providerHealth: ProviderHealthSummaryItem[] = useMemo(() => {
    const rows = providersQuery.data?.items ?? [];
    return rows.map((p) => {
      const stateLabel =
        p.status === 'available'
          ? 'Available'
          : p.status === 'verified'
            ? 'Verified'
            : p.status === 'configured'
              ? 'Configured'
              : p.status === 'discovered'
                ? 'Discovered'
                : 'Unavailable';
      return {
        id: p.slug,
        name: p.display_name,
        providerType: p.provider_type === 'local' ? 'local' : 'hosted',
        endpointHint: p.base_url ?? 'Unconfigured',
        authRequirement: p.auth_required ? p.credential_env_var ?? 'Bearer API key' : 'No key required',
        freeTierPolicy: p.verified_quota_info ?? (p.free_tier_eligible ? 'Free / Local Eligible' : 'Blocked'),
        configState: p.is_enabled ? 'Enabled' : 'Disabled',
        healthState: stateLabel,
      };
    });
  }, [providersQuery.data]);

  return {
    kpis,
    requestVolume,
    providerPerformance,
    recentRequests,
    providerHealth,
    isLoading: usageQuery.isLoading || requestsQuery.isLoading || healthQuery.isLoading,
    providersError: providersQuery.isError,
    health,
  };
}
