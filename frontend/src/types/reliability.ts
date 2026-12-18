export interface RateLimitScopeStatus {
  scope: string;
  scope_type: 'global' | 'api_key' | 'provider' | string;
  rpm_limit: number;
  rpm_used: number | null;
  rpm_remaining: number | null;
  tpm_limit: number;
  tpm_used: number | null;
  tpm_remaining: number | null;
  window_reset_seconds: number | null;
}

export interface RateLimitsOverviewResponse {
  redis_connected: boolean;
  rate_limit_enabled: boolean;
  window_seconds: number;
  detail?: string | null;
  scopes: RateLimitScopeStatus[];
}

export interface CircuitBreakerItem {
  provider_id: string;
  state: 'closed' | 'open' | 'half_open' | 'unavailable' | string;
  failure_count: number | null;
  success_count: number | null;
  half_open_in_flight: number | null;
  failure_threshold: number;
  recovery_timeout_seconds: number;
  opened_at?: string | null;
  recovery_at?: string | null;
  last_failure_at?: string | null;
  last_success_at?: string | null;
  last_failure_reason?: string | null;
  last_reset_at?: string | null;
  last_reset_by?: string | null;
}

export interface CircuitBreakersListResponse {
  redis_connected: boolean;
  circuit_breaker_enabled: boolean;
  detail?: string | null;
  items: CircuitBreakerItem[];
}

export interface CircuitBreakerResetResponse {
  reset: boolean;
  audit_persisted: boolean;
  audit_id?: string | null;
  item: CircuitBreakerItem;
}
