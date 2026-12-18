export type RoutingStrategy = 'priority' | 'latency' | 'cost' | 'zero_cost_local';

export interface RoutingPolicyItem {
  id: string;
  name: string;
  model_pattern: string;
  strategy: RoutingStrategy | string;
  provider_priority: string[];
  fallback_models: string[];
  is_active: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface RoutingPolicyWritePayload {
  name: string;
  model_pattern: string;
  strategy: RoutingStrategy;
  provider_priority: string[];
  fallback_models: string[];
  is_active: boolean;
}

export interface RoutingPolicyListResponse {
  database_connected: boolean;
  default_fallback_model: string | null;
  items: RoutingPolicyItem[];
}

export interface RoutingPolicyDeleteResponse {
  deleted: boolean;
  audit_persisted: boolean;
  id: string;
}

export interface RoutingSimulateRequest {
  model: string;
  policy_id?: string | null;
  simulate_unavailable_providers?: string[];
}

export interface RoutingProviderCheck {
  provider: string;
  eligible: boolean;
  simulated_unavailable: boolean;
  reason: string;
}

export interface RoutingFallbackStep {
  step: number;
  provider: string;
  model: string;
  trigger: string;
}

export interface RoutingSimulateResponse {
  requested_model: string;
  matching_policy_id: string | null;
  matching_policy_name: string | null;
  policy_selection_reason: string;
  selected_strategy: string;
  primary_provider: string | null;
  provider_checks: RoutingProviderCheck[];
  fallback_chain: RoutingFallbackStep[];
  final_route: {
    provider: string | null;
    model: string | null;
    status: string;
  } | null;
  environment_fallback_active: boolean;
  default_fallback_model: string | null;
  zero_paid_enforced: boolean;
}

export interface RoutingAuditEvent {
  id: string;
  action: string;
  target_id: string;
  actor: string;
  detail: string;
  created_at: string | null;
}

export interface RoutingDiagnosticsResponse {
  database_connected: boolean;
  audit_events: RoutingAuditEvent[];
  recent_decisions: Array<Record<string, unknown>>;
}
