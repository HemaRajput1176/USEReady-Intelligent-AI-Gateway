export type OrgRoleSlug =
  | 'org_owner'
  | 'org_admin'
  | 'developer'
  | 'billing_manager'
  | 'analyst';

export interface SaasUserProfile {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  is_email_verified: boolean;
  is_platform_admin: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface OrganizationSummary {
  id: string;
  slug: string;
  name: string;
  status: string;
  role: string;
  permissions: string[];
  created_at: string;
}

export interface SaasAuthResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  user: SaasUserProfile;
  active_organization: OrganizationSummary | null;
  organizations: OrganizationSummary[];
  email_verification_status: string;
}

export interface SaasMeResponse {
  user: SaasUserProfile;
  active_organization: OrganizationSummary | null;
  organizations: OrganizationSummary[];
}

export interface PasswordResetRequestResponse {
  accepted: boolean;
  delivery_status: string;
  detail: string;
  reset_token_preview: string | null;
}

export interface OrganizationMember {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role_slug: string;
  is_active: boolean;
  joined_at: string;
}

export interface OrganizationInvite {
  id: string;
  organization_id: string;
  email: string;
  role_slug: string;
  status: string;
  delivery_status: string;
  expires_at: string;
  created_at: string;
  accepted_at?: string | null;
  declined_at?: string | null;
  revoked_at?: string | null;
  resend_count?: number;
  last_sent_at?: string | null;
}

export interface OrganizationInviteCreateResponse {
  invitation: OrganizationInvite;
  invitation_token_once: string | null;
  notice: string;
}

export interface OrganizationInviteActionResponse {
  invitation: OrganizationInvite;
  delivery_status: string;
  detail: string;
}

export interface EmailVerifyResponse {
  verified: boolean;
  already_verified: boolean;
  email: string;
  detail: string;
}

export interface ResendVerificationResponse {
  accepted: boolean;
  delivery_status: string;
  detail: string;
}

export interface PasswordResetConfirmResponse {
  reset: boolean;
  sessions_revoked: number;
  detail: string;
}

export interface OnboardingStep {
  key: string;
  title: string;
  completed: boolean;
  detail: string;
}

export interface OnboardingStatus {
  user_id: string;
  email: string;
  email_verified: boolean;
  active_organization_id: string | null;
  active_organization_name: string | null;
  current_step: string;
  completed_steps: number;
  total_steps: number;
  onboarding_completed: boolean;
  onboarding_completed_at: string | null;
  ollama_ready: boolean;
  api_keys_count: number;
  providers_count: number;
  requests_count: number;
  steps: OnboardingStep[];
}

export interface AdminEmailConfigStatus {
  email_enabled: boolean;
  configured: boolean;
  provider: string;
  status_code: string;
  status_message: string;
  smtp_host_configured: boolean;
  smtp_port: number;
  smtp_use_tls: boolean;
  smtp_use_ssl: boolean;
  tls_cert_verification: boolean;
  from_email: string;
  app_public_url: string;
}

export interface AdminEmailOutboxItem {
  id: string;
  message_id: string;
  recipient_email: string;
  organization_id: string | null;
  email_type: string;
  template_version: string;
  subject: string;
  provider_name: string;
  status: string;
  attempts: number;
  max_attempts: number;
  last_error_code: string | null;
  last_error_summary: string | null;
  created_at: string;
  scheduled_at: string;
  sent_at: string | null;
  failed_at: string | null;
  next_retry_at: string | null;
}

export interface AdminEmailAttemptItem {
  id: string;
  outbox_id: string;
  attempt_number: string;
  provider: string;
  status: string;
  response_code: number | null;
  sanitized_error_code: string | null;
  sanitized_error_detail: string | null;
  duration_ms: number | null;
  attempted_at: string;
}

export interface AdminEmailStatusResponse {
  config: AdminEmailConfigStatus;
  worker: Record<string, unknown>;
  queue: Record<string, number>;
}

export interface TenantSettings {
  organization_id: string;
  default_fallback_model: string | null;
  enforce_zero_paid: boolean;
  log_retention_days: number;
  allowed_providers: string[];
  updated_at: string;
}

export interface TenantApiKeySummary {
  key_id: string;
  organization_id: string;
  name: string;
  description: string | null;
  key_prefix: string;
  role: string;
  scopes: string[];
  is_active: boolean;
  rpm_limit: number | null;
  tpm_limit: number | null;
  created_by: string;
  revoked_by: string | null;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface TenantApiKeyCreateResponse {
  api_key: string;
  warning: string;
  item: TenantApiKeySummary;
}

export interface TenantProviderSummary {
  id: string;
  organization_id: string;
  provider_slug: string;
  display_name: string;
  adapter_type: string;
  base_url: string;
  auth_required: boolean;
  has_credential: boolean;
  credential_hint: string | null;
  credential_version: number;
  encryption_key_id: string | null;
  credential_revoked_at: string | null;
  is_enabled: boolean;
  priority: number;
  free_tier_eligible: boolean;
  requires_billing: boolean;
  allowed_models: string[];
  discovered_models: string[];
  disabled_models: string[];
  validation_status: string;
  last_validated_at: string | null;
  last_discovery_at: string | null;
  last_validation_error: string | null;
  config_version: number;
  created_at: string;
  updated_at: string;
}

export interface TenantProviderValidationResponse {
  reachable: boolean;
  validation_status: string;
  error_category: string | null;
  sanitized_error: string | null;
  discovered_models: string[];
  provider: TenantProviderSummary;
}

export interface TenantProviderDiscoveryResponse {
  provider_slug: string;
  discovered_models: string[];
  model_count: number;
  provider: TenantProviderSummary;
}

export interface TenantProviderAuditItem {
  id: string;
  action: string;
  target_type: string;
  target_id: string;
  actor_subject: string;
  actor_key_id: string | null;
  request_id: string;
  detail: string | null;
  created_at: string;
}

export interface SaasPlan {
  id: string;
  slug: string;
  name: string;
  description: string;
  is_active: boolean;
  plan_version: number;
  monthly_price_usd: number;
  monthly_request_quota: number | null;
  monthly_token_quota: number | null;
  rpm_limit: number;
  tpm_limit: number;
  max_members: number | null;
  max_api_keys: number | null;
  max_provider_configs: number | null;
  max_workspaces: number | null;
  max_concurrent_requests: number;
  log_retention_days: number;
  analytics_retention_days: number;
  support_level: string;
  allowed_strategies: string[];
  allowed_providers: string[];
  allowed_models: string[];
  feature_flags: Record<string, boolean>;
  is_public: boolean;
  updated_at?: string | null;
}

export interface EntitlementStatus {
  organization_id: string;
  organization_status: string;
  plan_slug: string;
  plan_name: string;
  plan_version: number;
  plan_is_active: boolean;
  subscription_status: string;
  billing_mode: string;
  current_period_start: string;
  current_period_end: string;
  period_key: string;
  reset_at: string | null;
  effective_at: string | null;
  grace_period_end: string | null;
  canceled_at: string | null;
  requests_used_period: number;
  tokens_used_period: number | null;
  monthly_request_quota: number | null;
  monthly_token_quota: number | null;
  remaining_requests: number | null;
  remaining_tokens: number | null;
  rpm_limit: number;
  tpm_limit: number;
  max_concurrent_requests: number;
  in_flight_requests: number;
  members_count: number;
  max_members: number | null;
  api_keys_count: number;
  max_api_keys: number | null;
  provider_configs_count: number;
  max_provider_configs: number | null;
  max_workspaces: number | null;
  allowed_strategies: string[];
  allowed_providers: string[];
  allowed_models: string[];
  feature_flags: Record<string, boolean>;
  quota_exceeded: boolean;
  denial_reason: string | null;
}

export interface SubscriptionHistoryItem {
  id: string;
  previous_plan_slug: string | null;
  new_plan_slug: string | null;
  previous_status: string | null;
  new_status: string;
  actor_subject: string;
  reason: string | null;
  effective_at: string;
  created_at: string;
}

export interface SubscriptionDetail {
  organization_id: string;
  organization_name: string;
  organization_status: string;
  subscription_id: string;
  plan: SaasPlan;
  status: string;
  billing_mode: string;
  current_period_start: string;
  current_period_end: string;
  effective_at: string;
  grace_period_end: string | null;
  canceled_at: string | null;
  cancel_at_period_end: boolean;
  history: SubscriptionHistoryItem[];
}

export interface UsagePeriodQuota {
  organization_id: string;
  period_key: string;
  period_start: string;
  period_end: string;
  reset_at: string;
  requests_used: number;
  requests_reserved: number;
  monthly_request_quota: number | null;
  remaining_requests: number | null;
  request_usage_pct: number | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  tokens_reserved: number;
  monthly_token_quota: number | null;
  remaining_tokens: number | null;
  token_usage_pct: number | null;
  unavailable_token_requests: number;
  in_flight_requests: number;
  max_concurrent_requests: number;
  rpm_limit: number;
  tpm_limit: number;
  rpm_used_current_window: number;
  tpm_used_current_window: number;
  quota_exceeded: boolean;
  warnings: string[];
  last_reconciled_at: string | null;
}

export interface UsageLedgerItem {
  id: string;
  request_id: string;
  api_key_id: string | null;
  user_id: string | null;
  period_key: string;
  provider: string | null;
  model: string;
  request_status: string;
  execution_outcome: string;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  usage_reported: boolean;
  counted_against_quota: boolean;
  request_timestamp: string;
}

export interface OrganizationUsageBreakdownItem {
  key: string;
  requests: number;
  succeeded: number;
  failed: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  unavailable_token_requests: number;
}

export interface OrganizationUsageSummary {
  organization_id: string;
  period_key: string;
  period_start: string;
  period_end: string;
  plan: SaasPlan;
  entitlements: EntitlementStatus;
  quota: UsagePeriodQuota;
  total_requests: number;
  successful_requests: number;
  failed_requests: number;
  unavailable_token_requests: number;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  daily: OrganizationUsageBreakdownItem[];
  by_provider: OrganizationUsageBreakdownItem[];
  by_model: OrganizationUsageBreakdownItem[];
  by_status: OrganizationUsageBreakdownItem[];
}

export interface OrganizationUsageHistory {
  organization_id: string;
  period_key: string | null;
  total: number;
  limit: number;
  offset: number;
  items: UsageLedgerItem[];
}

export interface QuotaReconcileResponse {
  organization_id: string;
  period_key: string;
  requests_used: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  unavailable_token_requests: number;
  cleared_stale_reservations: number;
  redis_synced: boolean;
  reconciled_at: string;
}

export interface PlatformOverview {
  total_organizations: number;
  total_users: number;
  total_requests: number;
  total_reported_tokens: number | null;
  zero_paid_api_policy: boolean;
  organizations: Array<{
    id: string;
    slug: string;
    name: string;
    status: string;
    plan_slug: string;
    requests_total: number;
    created_at: string;
  }>;
}

export interface BillingInvoice {
  id: string;
  organization_id: string;
  subscription_id: string | null;
  invoice_number: string;
  period_start: string;
  period_end: string;
  total_requests: number;
  total_tokens: number;
  amount_usd: number;
  status: string;
  is_sandbox: boolean;
  created_at: string;
}

export type CommercialInvoiceStatus =
  | 'DRAFT'
  | 'ISSUED'
  | 'PAYMENT_PENDING'
  | 'PAID'
  | 'FAILED'
  | 'VOID'
  | 'OVERDUE'
  | 'sandbox_issued';

export interface PricingVersion {
  id: string;
  version_tag: string;
  plan_slug: string | null;
  currency: string;
  subscription_price: string;
  included_requests: number;
  included_tokens: number;
  price_per_1k_requests: string;
  price_per_1k_input_tokens: string;
  price_per_1k_output_tokens: string;
  tax_rate_pct: string;
  provider_model_rates: Record<string, { input_per_1k?: string; output_per_1k?: string }>;
  is_active: boolean;
  is_sandbox_catalog: boolean;
  effective_from: string;
  effective_until: string | null;
  created_at: string;
}

export interface BillingLineItem {
  key: string;
  category: string;
  description: string;
  quantity: string;
  unit_rate: string;
  amount: string;
  provider?: string | null;
  model?: string | null;
}

export interface UsageBillingPreview {
  organization_id: string;
  period_key: string;
  period_start: string;
  period_end: string;
  plan_slug: string;
  currency: string;
  pricing_available: boolean;
  pricing_version_id: string | null;
  pricing_version_tag: string | null;
  charges_unavailable_reason: string | null;
  total_requests: number;
  included_requests: number;
  billable_requests: number;
  reported_input_tokens: number;
  reported_output_tokens: number;
  total_reported_tokens: number;
  included_tokens: number;
  billable_tokens: number;
  unavailable_token_requests: number;
  subscription_amount: string | null;
  usage_amount: string | null;
  tax_rate_pct: string;
  tax_amount: string | null;
  total_amount: string | null;
  line_items: BillingLineItem[];
}

export interface BillingAdjustment {
  id: string;
  invoice_id: string;
  adjustment_type: 'credit' | 'debit' | 'usage_correction';
  amount: string;
  reason: string;
  actor_subject: string;
  created_at: string;
}

export interface PaymentTransaction {
  id: string;
  organization_id: string;
  invoice_id: string;
  provider: string;
  payment_reference: string;
  mode: string;
  currency: string;
  amount: string;
  status: string;
  simulation_outcome: string | null;
  failure_code: string | null;
  failure_reason: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface BillingInvoiceDetail {
  id: string;
  organization_id: string;
  subscription_id: string | null;
  pricing_version_id: string | null;
  invoice_number: string;
  billing_period_key: string | null;
  period_start: string;
  period_end: string;
  currency: string;
  plan_slug: string | null;
  total_requests: number;
  total_tokens: number;
  reported_input_tokens: number;
  reported_output_tokens: number;
  unavailable_token_requests: number;
  billable_requests: number;
  billable_tokens: number;
  subscription_amount: string;
  usage_amount: string;
  adjustments_amount: string;
  tax_rate_pct: string;
  tax_amount: string;
  total_amount: string;
  amount_usd: number;
  pricing_available: boolean;
  status: string;
  is_sandbox: boolean;
  due_date: string | null;
  issued_at: string | null;
  paid_at: string | null;
  voided_at: string | null;
  created_at: string;
  pricing_snapshot: Record<string, unknown>;
  line_items: BillingLineItem[];
  adjustments: BillingAdjustment[];
  transactions: PaymentTransaction[];
}

export interface BillingInvoiceListResponse {
  total: number;
  limit: number;
  offset: number;
  items: BillingInvoiceDetail[];
}

export interface BillingPaymentListResponse {
  total: number;
  limit: number;
  offset: number;
  items: PaymentTransaction[];
}

export interface BillingOverview {
  organization_id: string;
  organization_name: string;
  billing_mode: string;
  sandbox_only: boolean;
  live_payments_enabled: boolean;
  zero_paid_api_policy: boolean;
  plan_slug: string;
  plan_name: string;
  subscription_status: string;
  current_period_start: string;
  current_period_end: string;
  cancel_at_period_end: boolean;
  grace_period_end: string | null;
  canceled_at: string | null;
  outstanding_invoice_count: number;
  outstanding_total: string;
  currency: string;
  usage_preview: UsageBillingPreview;
  recent_invoices: BillingInvoiceDetail[];
  recent_payments: PaymentTransaction[];
}

export interface SandboxCheckoutResponse {
  transaction: PaymentTransaction;
  invoice: BillingInvoiceDetail;
}

export interface AdminBillingOverview {
  total_pricing_versions: number;
  total_invoices: number;
  total_transactions: number;
  sandbox_only: boolean;
  zero_paid_api_policy: boolean;
  status_breakdown: Record<string, number>;
}
