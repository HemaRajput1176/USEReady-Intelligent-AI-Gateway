export type StatusTone = 'success' | 'warning' | 'error' | 'neutral' | 'primary';

export type DataOrigin = 'live' | 'persisted' | 'unavailable' | 'unconfigured';

export interface GatewayHealthResponse {
  status: 'healthy' | 'degraded' | 'unhealthy';
  service: string;
  version: string;
  environment: string;
  phase: string;
  timestamp: string;
  dependencies: {
    postgresql: DependencyStatus;
    redis: DependencyStatus;
  };
  policy?: {
    zero_paid_api_policy: boolean;
    allow_paid_providers: boolean;
    monthly_spend_cap_usd: number;
    configured_providers: number;
    total_supported_providers: number;
  };
}

export interface DependencyStatus {
  configured: boolean;
  status: 'connected' | 'not_configured' | 'unreachable';
  detail?: string;
}

export interface KpiMetric {
  id: string;
  label: string;
  value: string;
  unit: string;
  timeframe: string;
  changeLabel: string;
  trend: 'up' | 'down' | 'neutral';
  tone: StatusTone;
  dataOrigin: DataOrigin;
  originLabel: string;
}

export interface RequestVolumePoint {
  date: string;
  totalRequests: number;
  successfulRequests: number;
  failedRequests: number;
}

export interface ProviderPerformanceItem {
  provider: string;
  avgLatencyMs: number;
  successRate: number;
  requestsSharePct: number;
  status: 'healthy' | 'degraded' | 'unconfigured';
}

export interface RecentRequestLog {
  id: string;
  timestamp: string;
  application: string;
  model: string;
  provider: string;
  status: 'success' | 'fallback' | 'error';
  latencyMs: number | null;
  totalTokens: number | null;
  usageReported: boolean;
  estimatedCostUsd: number | null;
}

export interface ProviderHealthSummaryItem {
  id: string;
  name: string;
  providerType: 'local' | 'hosted';
  endpointHint: string;
  authRequirement: string;
  freeTierPolicy: string;
  configState: 'Unconfigured' | 'Configured' | 'Enabled' | 'Disabled';
  healthState: 'Unavailable' | 'Available' | 'Verified' | 'Configured' | 'Discovered';
}
