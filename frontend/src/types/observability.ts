export interface ProviderAttempt {
  id: string;
  request_id: string;
  provider_id: string | null;
  provider_slug: string;
  model_id: string;
  attempt_sequence: number;
  attempted_at: string;
  completed_at: string | null;
  duration_ms: number | null;
  status: string;
  http_status_code: number | null;
  failure_category: string | null;
  sanitized_failure_reason: string | null;
  fallback_triggered: boolean;
  succeeded: boolean;
  provider_request_id?: string | null;
}

export interface GatewayRequestSummary {
  id: string;
  request_id: string;
  correlation_id: string;
  api_key_id: string | null;
  requested_model: string;
  selected_provider: string | null;
  provider_request_id?: string | null;
  status: string;
  http_status_code: number;
  requested_at: string;
  completed_at: string | null;
  total_duration_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  usage_reported: boolean;
  actual_cost_usd: number | null;
  error_category: string | null;
  sanitized_error_message: string | null;
  retry_count: number;
  fallback_triggered: boolean;
  fallback_from_provider: string | null;
  is_streaming: boolean;
}

export interface GatewayRequestDetail extends GatewayRequestSummary {
  attempts: ProviderAttempt[];
}

export interface PaginatedObservabilityResponse<T> {
  database_connected: boolean;
  data_source: 'persisted' | 'unavailable';
  detail?: string | null;
  total: number;
  limit: number;
  offset: number;
  items: T[];
}

export interface RequestDetailResponse {
  database_connected: boolean;
  data_source: 'persisted' | 'unavailable';
  item: GatewayRequestDetail;
}

export interface UsageBreakdownItem {
  key: string;
  total_requests: number;
  successful_requests: number;
  failed_requests: number;
  requests_with_reported_usage: number;
  requests_without_reported_usage: number;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  reported_cost_usd: number | null;
  avg_duration_ms?: number | null;
}

export interface UsageAggregation {
  total_requests: number;
  successful_requests: number;
  failed_requests: number;
  requests_with_reported_usage: number;
  requests_without_reported_usage: number;
  total_input_tokens: number | null;
  total_output_tokens: number | null;
  total_tokens: number | null;
  total_reported_cost_usd: number | null;
  avg_duration_ms?: number | null;
  by_provider: UsageBreakdownItem[];
  by_model: UsageBreakdownItem[];
  daily: UsageBreakdownItem[];
  monthly: UsageBreakdownItem[];
}

export interface UsageResponse {
  database_connected: boolean;
  data_source: 'persisted' | 'unavailable';
  detail?: string | null;
  usage: UsageAggregation;
}

export interface RequestQueryFilters {
  provider?: string;
  model?: string;
  status?: string;
  date_from?: string;
  date_to?: string;
  limit?: number;
  offset?: number;
}
