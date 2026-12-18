export interface RegistryListResponse<T> {
  database_connected: boolean;
  data_source: 'persisted' | 'unavailable';
  detail?: string | null;
  total?: number | null;
  limit?: number | null;
  offset?: number | null;
  items: T[];
}

export interface ProviderRegistryItem {
  id: string;
  slug: string;
  display_name: string;
  provider_type: 'local' | 'hosted' | string;
  adapter_type: string;
  protocol: string;
  base_url: string | null;
  auth_required: boolean;
  credential_env_var: string | null;
  free_tier_eligible: boolean;
  requires_billing: boolean;
  verified_quota_info: string | null;
  rpm_limit: number | null;
  tpm_limit: number | null;
  daily_request_limit: number | null;
  status: 'discovered' | 'configured' | 'verified' | 'available' | 'unavailable' | string;
  is_enabled: boolean;
  adapter_validated: boolean;
  discovery_source_type: 'api' | 'manual' | string;
  last_health_check_at: string | null;
  last_discovery_at: string | null;
  last_successful_sync_at: string | null;
  last_error: string | null;
}

export interface ModelRegistryItem {
  id: string;
  provider_slug: string;
  model_id: string;
  display_name: string | null;
  capabilities: Record<string, unknown>;
  context_window: number | null;
  max_output_tokens: number | null;
  is_available: boolean;
  is_deprecated: boolean;
  verification_status:
    | 'available'
    | 'unavailable'
    | 'deprecated'
    | 'not_verified'
    | 'discovery_failed'
    | string;
  source: string;
  supports_streaming: boolean | null;
  supports_tools: boolean | null;
  input_modalities: string[] | null;
  output_modalities: string[] | null;
  last_verified_at: string | null;
}

export interface DiscoveryRunItem {
  id: string;
  provider_slug: string;
  trigger_type: 'scheduled' | 'manual' | string;
  status: 'completed' | 'failed' | 'skipped' | string;
  models_added: number;
  models_updated: number;
  models_removed: number;
  models_deprecated: number;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface QuotaGuardrailItem {
  provider_slug: string;
  provider_name: string;
  free_tier_eligible: boolean;
  requires_billing: boolean;
  monthly_budget_usd: number;
  estimated_monthly_spend_usd: number;
  requests_today: number;
  prompt_tokens_total?: number;
  completion_tokens_total?: number;
  daily_request_limit: number | null;
  rpm_limit: number | null;
  tpm_limit: number | null;
  free_quota_exhausted: boolean;
  updated_at: string;
}

export interface ProviderDiscoveryOutcome {
  provider_slug: string;
  status: string;
  models_added: number;
  models_updated: number;
  models_deprecated: number;
  error_message: string | null;
}

export interface DiscoveryRefreshResponse {
  status: string;
  database_connected: boolean;
  discovery_interval_minutes: number;
  audit_persisted: boolean;
  detail: string;
  results: ProviderDiscoveryOutcome[];
}

export interface DiscoveryStatusResponse {
  enabled: boolean;
  running: boolean;
  in_progress: boolean;
  interval_minutes: number;
  last_run_at: string | null;
  next_scheduled_run_at: string | null;
  redis_lock_available: boolean;
  database_connected: boolean;
}
