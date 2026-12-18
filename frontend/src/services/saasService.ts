import { apiClient } from '@/services/apiClient';
import type {
  AdminBillingOverview,
  AdminEmailAttemptItem,
  AdminEmailOutboxItem,
  AdminEmailStatusResponse,
  BillingInvoice,
  BillingInvoiceDetail,
  BillingInvoiceListResponse,
  BillingOverview,
  BillingPaymentListResponse,
  EmailVerifyResponse,
  EntitlementStatus,
  OnboardingStatus,
  OrganizationInvite,
  OrganizationInviteActionResponse,
  OrganizationInviteCreateResponse,
  OrganizationMember,
  OrganizationSummary,
  OrganizationUsageHistory,
  OrganizationUsageSummary,
  OrgRoleSlug,
  PasswordResetConfirmResponse,
  PasswordResetRequestResponse,
  PlatformOverview,
  PricingVersion,
  QuotaReconcileResponse,
  ResendVerificationResponse,
  SaasAuthResponse,
  SaasMeResponse,
  SaasPlan,
  SandboxCheckoutResponse,
  SubscriptionDetail,
  TenantApiKeyCreateResponse,
  TenantApiKeySummary,
  TenantProviderAuditItem,
  TenantProviderDiscoveryResponse,
  TenantProviderSummary,
  TenantProviderValidationResponse,
  TenantSettings,
  UsageBillingPreview,
  UsagePeriodQuota,
} from '@/types/saas';

export const saasService = {
  async register(payload: {
    email: string;
    full_name: string;
    password: string;
    organization_name?: string;
  }): Promise<SaasAuthResponse> {
    const { data } = await apiClient.post<SaasAuthResponse>('/saas/auth/register', payload);
    return data;
  },

  async login(payload: {
    email: string;
    password: string;
    organization_id?: string;
  }): Promise<SaasAuthResponse> {
    const { data } = await apiClient.post<SaasAuthResponse>('/saas/auth/login', payload);
    return data;
  },

  async logout(): Promise<{ revoked: boolean }> {
    const { data } = await apiClient.post<{ revoked: boolean }>('/saas/auth/logout');
    return data;
  },

  async getMe(): Promise<SaasMeResponse> {
    const { data } = await apiClient.get<SaasMeResponse>('/saas/auth/me');
    return data;
  },

  async requestPasswordReset(email: string): Promise<PasswordResetRequestResponse> {
    const { data } = await apiClient.post<PasswordResetRequestResponse>(
      '/saas/auth/password/forgot',
      { email },
    );
    return data;
  },

  async confirmPasswordReset(
    token: string,
    newPassword: string,
  ): Promise<PasswordResetConfirmResponse> {
    const { data } = await apiClient.post<PasswordResetConfirmResponse>(
      '/saas/auth/password/reset',
      { token, new_password: newPassword },
    );
    return data;
  },

  async verifyEmail(token: string): Promise<EmailVerifyResponse> {
    const { data } = await apiClient.post<EmailVerifyResponse>('/saas/auth/verify-email', {
      token,
    });
    return data;
  },

  async resendVerification(email?: string): Promise<ResendVerificationResponse> {
    const { data } = await apiClient.post<ResendVerificationResponse>(
      '/saas/auth/resend-verification',
      email ? { email } : {},
    );
    return data;
  },

  async listOrgs(): Promise<OrganizationSummary[]> {
    const { data } = await apiClient.get<OrganizationSummary[]>('/saas/orgs');
    return data;
  },

  async createOrg(payload: { name: string; slug?: string }): Promise<OrganizationSummary> {
    const { data } = await apiClient.post<OrganizationSummary>('/saas/orgs', payload);
    return data;
  },

  async switchOrg(organizationId: string): Promise<OrganizationSummary> {
    const { data } = await apiClient.post<OrganizationSummary>('/saas/orgs/switch', {
      organization_id: organizationId,
    });
    return data;
  },

  async acceptInvitation(token: string): Promise<OrganizationSummary> {
    const { data } = await apiClient.post<OrganizationSummary>('/saas/invitations/accept', {
      token,
    });
    return data;
  },

  async declineInvitation(token: string): Promise<OrganizationInviteActionResponse> {
    const { data } = await apiClient.post<OrganizationInviteActionResponse>(
      '/saas/invitations/decline',
      { token },
    );
    return data;
  },

  async revokeInvitation(
    orgId: string,
    invitationId: string,
  ): Promise<OrganizationInviteActionResponse> {
    const { data } = await apiClient.post<OrganizationInviteActionResponse>(
      `/saas/orgs/${orgId}/invitations/${invitationId}/revoke`,
    );
    return data;
  },

  async resendInvitation(
    orgId: string,
    invitationId: string,
  ): Promise<OrganizationInviteActionResponse> {
    const { data } = await apiClient.post<OrganizationInviteActionResponse>(
      `/saas/orgs/${orgId}/invitations/${invitationId}/resend`,
    );
    return data;
  },

  async getOnboardingStatus(): Promise<OnboardingStatus> {
    const { data } = await apiClient.get<OnboardingStatus>('/saas/onboarding/status');
    return data;
  },

  async completeOnboardingStep(
    stepKey: 'review_usage' | 'complete_onboarding',
  ): Promise<OnboardingStatus> {
    const { data } = await apiClient.post<OnboardingStatus>('/saas/onboarding/complete-step', {
      step_key: stepKey,
    });
    return data;
  },

  async getSettings(orgId: string): Promise<TenantSettings> {
    const { data } = await apiClient.get<TenantSettings>(`/saas/orgs/${orgId}/settings`);
    return data;
  },

  async updateSettings(
    orgId: string,
    payload: {
      default_fallback_model?: string | null;
      log_retention_days: number;
      allowed_providers: string[];
    },
  ): Promise<TenantSettings> {
    const { data } = await apiClient.put<TenantSettings>(
      `/saas/orgs/${orgId}/settings`,
      payload,
    );
    return data;
  },

  async listMembers(
    orgId: string,
  ): Promise<{ members: OrganizationMember[]; invitations: OrganizationInvite[] }> {
    const { data } = await apiClient.get<{
      members: OrganizationMember[];
      invitations: OrganizationInvite[];
    }>(`/saas/orgs/${orgId}/members`);
    return data;
  },

  async inviteMember(
    orgId: string,
    payload: { email: string; role_slug: OrgRoleSlug },
  ): Promise<OrganizationInviteCreateResponse> {
    const { data } = await apiClient.post<OrganizationInviteCreateResponse>(
      `/saas/orgs/${orgId}/invitations`,
      payload,
    );
    return data;
  },

  async updateMemberRole(
    orgId: string,
    memberId: string,
    roleSlug: OrgRoleSlug,
  ): Promise<OrganizationMember> {
    const { data } = await apiClient.patch<OrganizationMember>(
      `/saas/orgs/${orgId}/members/${memberId}`,
      { role_slug: roleSlug },
    );
    return data;
  },

  async listOrgApiKeys(orgId: string): Promise<TenantApiKeySummary[]> {
    const { data } = await apiClient.get<TenantApiKeySummary[]>(
      `/saas/orgs/${orgId}/api-keys`,
    );
    return data;
  },

  async createOrgApiKey(
    orgId: string,
    payload: {
      name: string;
      description?: string;
      role: 'gateway' | 'admin';
      rpm_limit?: number | null;
      tpm_limit?: number | null;
    },
  ): Promise<TenantApiKeyCreateResponse> {
    const { data } = await apiClient.post<TenantApiKeyCreateResponse>(
      `/saas/orgs/${orgId}/api-keys`,
      payload,
    );
    return data;
  },

  async revokeOrgApiKey(orgId: string, keyId: string): Promise<TenantApiKeySummary> {
    const { data } = await apiClient.delete<TenantApiKeySummary>(
      `/saas/orgs/${orgId}/api-keys/${keyId}`,
    );
    return data;
  },

  async listOrgProviders(orgId: string): Promise<TenantProviderSummary[]> {
    const { data } = await apiClient.get<TenantProviderSummary[]>(
      `/saas/orgs/${orgId}/providers`,
    );
    return data;
  },

  async upsertOrgProvider(
    orgId: string,
    payload: {
      provider_slug: string;
      display_name: string;
      adapter_type: 'ollama' | 'openai_compatible' | 'gemini_free';
      base_url: string;
      auth_required: boolean;
      credential?: string;
      is_enabled: boolean;
      priority?: number;
      free_tier_eligible: boolean;
      requires_billing: boolean;
      allowed_models: string[];
      disabled_models?: string[];
      expected_version?: number;
    },
  ): Promise<TenantProviderSummary> {
    const { data } = await apiClient.post<TenantProviderSummary>(
      `/saas/orgs/${orgId}/providers`,
      payload,
    );
    return data;
  },

  async updateOrgProvider(
    orgId: string,
    configId: string,
    payload: {
      display_name?: string;
      base_url?: string;
      auth_required?: boolean;
      is_enabled?: boolean;
      priority?: number;
      allowed_models?: string[];
      disabled_models?: string[];
      expected_version?: number;
    },
  ): Promise<TenantProviderSummary> {
    const { data } = await apiClient.patch<TenantProviderSummary>(
      `/saas/orgs/${orgId}/providers/${configId}`,
      payload,
    );
    return data;
  },

  async rotateOrgProviderCredential(
    orgId: string,
    configId: string,
    payload: {
      new_credential?: string;
      reencrypt_only?: boolean;
      expected_version?: number;
    },
  ): Promise<TenantProviderSummary> {
    const { data } = await apiClient.post<TenantProviderSummary>(
      `/saas/orgs/${orgId}/providers/${configId}/rotate-credential`,
      payload,
    );
    return data;
  },

  async revokeOrgProviderCredential(
    orgId: string,
    configId: string,
  ): Promise<TenantProviderSummary> {
    const { data } = await apiClient.post<TenantProviderSummary>(
      `/saas/orgs/${orgId}/providers/${configId}/revoke-credential`,
    );
    return data;
  },

  async validateOrgProvider(
    orgId: string,
    configId: string,
  ): Promise<TenantProviderValidationResponse> {
    const { data } = await apiClient.post<TenantProviderValidationResponse>(
      `/saas/orgs/${orgId}/providers/${configId}/validate`,
    );
    return data;
  },

  async discoverOrgProviderModels(
    orgId: string,
    configId: string,
  ): Promise<TenantProviderDiscoveryResponse> {
    const { data } = await apiClient.post<TenantProviderDiscoveryResponse>(
      `/saas/orgs/${orgId}/providers/${configId}/discover-models`,
    );
    return data;
  },

  async updateOrgProviderModels(
    orgId: string,
    configId: string,
    payload: {
      allowed_models: string[];
      disabled_models: string[];
      expected_version?: number;
    },
  ): Promise<TenantProviderSummary> {
    const { data } = await apiClient.put<TenantProviderSummary>(
      `/saas/orgs/${orgId}/providers/${configId}/models`,
      payload,
    );
    return data;
  },

  async listOrgProviderAuditLogs(
    orgId: string,
    limit = 30,
  ): Promise<{ total: number; items: TenantProviderAuditItem[] }> {
    const { data } = await apiClient.get<{ total: number; items: TenantProviderAuditItem[] }>(
      `/saas/orgs/${orgId}/providers/audit-logs`,
      { params: { limit } },
    );
    return data;
  },

  async deleteOrgProvider(orgId: string, configId: string): Promise<void> {
    await apiClient.delete(`/saas/orgs/${orgId}/providers/${configId}`);
  },

  async listPlans(): Promise<SaasPlan[]> {
    const { data } = await apiClient.get<SaasPlan[]>('/saas/plans');
    return data;
  },

  async getEntitlements(orgId: string): Promise<EntitlementStatus> {
    const { data } = await apiClient.get<EntitlementStatus>(
      `/saas/orgs/${orgId}/entitlements`,
    );
    return data;
  },

  async assignPlan(orgId: string, planSlug: string): Promise<EntitlementStatus> {
    const { data } = await apiClient.post<EntitlementStatus>(
      `/saas/orgs/${orgId}/plan`,
      { plan_slug: planSlug },
    );
    return data;
  },

  async listInvoices(orgId: string): Promise<BillingInvoice[]> {
    const { data } = await apiClient.get<BillingInvoice[]>(`/saas/orgs/${orgId}/invoices`);
    return data;
  },

  async createSandboxInvoice(
    orgId: string,
    idempotencyKey?: string,
  ): Promise<BillingInvoice> {
    const { data } = await apiClient.post<BillingInvoice>(
      `/saas/orgs/${orgId}/invoices/sandbox`,
      idempotencyKey ? { idempotency_key: idempotencyKey } : {},
    );
    return data;
  },

  async getOrgSubscription(orgId: string): Promise<SubscriptionDetail> {
    const { data } = await apiClient.get<SubscriptionDetail>(
      `/saas/orgs/${orgId}/subscription`,
    );
    return data;
  },

  async getOrgQuotaStatus(orgId: string): Promise<UsagePeriodQuota> {
    const { data } = await apiClient.get<UsagePeriodQuota>(
      `/saas/orgs/${orgId}/quotas/status`,
    );
    return data;
  },

  async getOrgUsageSummary(
    orgId: string,
    periodKey?: string,
  ): Promise<OrganizationUsageSummary> {
    const { data } = await apiClient.get<OrganizationUsageSummary>(
      `/saas/orgs/${orgId}/usage/summary`,
      { params: periodKey ? { period_key: periodKey } : undefined },
    );
    return data;
  },

  async getOrgUsageHistory(
    orgId: string,
    params: { period_key?: string; limit?: number; offset?: number } = {},
  ): Promise<OrganizationUsageHistory> {
    const { data } = await apiClient.get<OrganizationUsageHistory>(
      `/saas/orgs/${orgId}/usage/history`,
      { params },
    );
    return data;
  },

  async reconcileOrgQuotas(orgId: string): Promise<QuotaReconcileResponse> {
    const { data } = await apiClient.post<QuotaReconcileResponse>(
      `/saas/orgs/${orgId}/quotas/reconcile`,
    );
    return data;
  },

  async adminListPlans(bearerOverride?: string): Promise<SaasPlan[]> {
    const { data } = await apiClient.get<SaasPlan[]>('/saas/admin/plans', {
      headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
    });
    return data;
  },

  async adminCreatePlan(
    payload: {
      slug: string;
      name: string;
      description?: string;
      monthly_request_quota?: number | null;
      monthly_token_quota?: number | null;
      rpm_limit: number;
      tpm_limit: number;
      max_members?: number | null;
      max_api_keys?: number | null;
      max_provider_configs?: number | null;
      max_concurrent_requests: number;
      feature_flags: Record<string, boolean>;
      is_public: boolean;
      is_active: boolean;
    },
    bearerOverride?: string,
  ): Promise<SaasPlan> {
    const { data } = await apiClient.post<SaasPlan>('/saas/admin/plans', payload, {
      headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
    });
    return data;
  },

  async adminUpdatePlan(
    planId: string,
    payload: {
      name?: string;
      description?: string;
      rpm_limit?: number;
      tpm_limit?: number;
      monthly_request_quota?: number | null;
      clear_monthly_request_quota?: boolean;
      monthly_token_quota?: number | null;
      clear_monthly_token_quota?: boolean;
      max_concurrent_requests?: number;
      feature_flags?: Record<string, boolean>;
      is_active?: boolean;
      expected_version?: number;
    },
    bearerOverride?: string,
  ): Promise<SaasPlan> {
    const { data } = await apiClient.patch<SaasPlan>(
      `/saas/admin/plans/${planId}`,
      payload,
      {
        headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
      },
    );
    return data;
  },

  async adminAssignOrgPlan(
    organizationId: string,
    payload: {
      plan_slug?: string;
      status?: 'active' | 'trialing' | 'past_due' | 'canceled' | 'expired' | 'suspended';
      organization_status?: 'active' | 'suspended';
      reason?: string;
      grace_period_days?: number;
    },
    bearerOverride?: string,
  ): Promise<EntitlementStatus> {
    const { data } = await apiClient.patch<EntitlementStatus>(
      `/saas/admin/organizations/${organizationId}/plan`,
      payload,
      {
        headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
      },
    );
    return data;
  },

  async adminPlatformOverview(bearerOverride?: string): Promise<PlatformOverview> {
    const { data } = await apiClient.get<PlatformOverview>('/saas/admin/usage/overview', {
      headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
    });
    return data;
  },

  async adminEmailStatus(bearerOverride?: string): Promise<AdminEmailStatusResponse> {
    const { data } = await apiClient.get<AdminEmailStatusResponse>('/saas/admin/email/status', {
      headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
    });
    return data;
  },

  async adminEmailOutbox(
    params: { status?: string; email_type?: string; limit?: number; offset?: number } = {},
    bearerOverride?: string,
  ): Promise<{ total: number; limit: number; offset: number; items: AdminEmailOutboxItem[] }> {
    const { data } = await apiClient.get<{
      total: number;
      limit: number;
      offset: number;
      items: AdminEmailOutboxItem[];
    }>('/saas/admin/email/outbox', {
      params,
      headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
    });
    return data;
  },

  async adminEmailAttempts(
    params: { outbox_id?: string; limit?: number; offset?: number } = {},
    bearerOverride?: string,
  ): Promise<{ total: number; limit: number; offset: number; items: AdminEmailAttemptItem[] }> {
    const { data } = await apiClient.get<{
      total: number;
      limit: number;
      offset: number;
      items: AdminEmailAttemptItem[];
    }>('/saas/admin/email/delivery-attempts', {
      params,
      headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
    });
    return data;
  },

  async adminRetryEmail(
    messageId: string,
    bearerOverride?: string,
  ): Promise<{ requeued: boolean; message_id: string; status: string; detail: string }> {
    const { data } = await apiClient.post<{
      requeued: boolean;
      message_id: string;
      status: string;
      detail: string;
    }>(
      `/saas/admin/email/retry/${encodeURIComponent(messageId)}`,
      {},
      {
        headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
      },
    );
    return data;
  },

  async getBillingOverview(orgId: string): Promise<BillingOverview> {
    const { data } = await apiClient.get<BillingOverview>('/saas/billing/overview', {
      headers: { 'X-Organization-ID': orgId },
    });
    return data;
  },

  async getBillingSubscription(orgId: string): Promise<SubscriptionDetail> {
    const { data } = await apiClient.get<SubscriptionDetail>('/saas/billing/subscription', {
      headers: { 'X-Organization-ID': orgId },
    });
    return data;
  },

  async upgradeBillingSubscription(
    orgId: string,
    payload: { plan_slug: string; reason?: string },
  ): Promise<EntitlementStatus> {
    const { data } = await apiClient.post<EntitlementStatus>(
      '/saas/billing/subscription/upgrade',
      payload,
      { headers: { 'X-Organization-ID': orgId } },
    );
    return data;
  },

  async downgradeBillingSubscription(
    orgId: string,
    payload: { plan_slug: string; reason?: string },
  ): Promise<EntitlementStatus> {
    const { data } = await apiClient.post<EntitlementStatus>(
      '/saas/billing/subscription/downgrade',
      payload,
      { headers: { 'X-Organization-ID': orgId } },
    );
    return data;
  },

  async cancelBillingSubscription(
    orgId: string,
    payload: { cancel_immediately: boolean; reason?: string },
  ): Promise<SubscriptionDetail> {
    const { data } = await apiClient.post<SubscriptionDetail>(
      '/saas/billing/subscription/cancel',
      payload,
      { headers: { 'X-Organization-ID': orgId } },
    );
    return data;
  },

  async getBillingUsagePreview(orgId: string, periodKey?: string): Promise<UsageBillingPreview> {
    const { data } = await apiClient.get<UsageBillingPreview>('/saas/billing/usage-preview', {
      params: periodKey ? { period_key: periodKey } : undefined,
      headers: { 'X-Organization-ID': orgId },
    });
    return data;
  },

  async listBillingInvoices(
    orgId: string,
    params: { status?: string; limit?: number; offset?: number } = {},
  ): Promise<BillingInvoiceListResponse> {
    const { data } = await apiClient.get<BillingInvoiceListResponse>('/saas/billing/invoices', {
      params,
      headers: { 'X-Organization-ID': orgId },
    });
    return data;
  },

  async generateBillingInvoice(
    orgId: string,
    payload: {
      period_key?: string;
      idempotency_key?: string;
      issue_immediately?: boolean;
      pricing_version_id?: string;
    } = {},
  ): Promise<BillingInvoiceDetail> {
    const { data } = await apiClient.post<BillingInvoiceDetail>(
      '/saas/billing/invoices/generate',
      payload,
      { headers: { 'X-Organization-ID': orgId } },
    );
    return data;
  },

  async getBillingInvoiceDetail(orgId: string, invoiceId: string): Promise<BillingInvoiceDetail> {
    const { data } = await apiClient.get<BillingInvoiceDetail>(
      `/saas/billing/invoices/${encodeURIComponent(invoiceId)}`,
      { headers: { 'X-Organization-ID': orgId } },
    );
    return data;
  },

  async downloadBillingInvoicePdf(orgId: string, invoiceId: string): Promise<Blob> {
    const { data } = await apiClient.get<Blob>(
      `/saas/billing/invoices/${encodeURIComponent(invoiceId)}/pdf`,
      {
        headers: { 'X-Organization-ID': orgId },
        responseType: 'blob',
      },
    );
    return data;
  },

  async runSandboxCheckout(
    orgId: string,
    payload: {
      invoice_id: string;
      outcome: 'success' | 'failure' | 'canceled' | 'pending';
      idempotency_key?: string;
      expected_amount?: string;
      failure_code?: string;
    },
  ): Promise<SandboxCheckoutResponse> {
    const { data } = await apiClient.post<SandboxCheckoutResponse>(
      '/saas/billing/sandbox/checkout',
      payload,
      { headers: { 'X-Organization-ID': orgId } },
    );
    return data;
  },

  async listBillingPayments(
    orgId: string,
    params: { limit?: number; offset?: number } = {},
  ): Promise<BillingPaymentListResponse> {
    const { data } = await apiClient.get<BillingPaymentListResponse>('/saas/billing/payments', {
      params,
      headers: { 'X-Organization-ID': orgId },
    });
    return data;
  },

  async adminListPricingVersions(
    includeInactive = true,
    bearerOverride?: string,
  ): Promise<PricingVersion[]> {
    const { data } = await apiClient.get<PricingVersion[]>(
      '/saas/admin/billing/pricing-versions',
      {
        params: { include_inactive: includeInactive },
        headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
      },
    );
    return data;
  },

  async adminBillingOverview(bearerOverride?: string): Promise<AdminBillingOverview> {
    const { data } = await apiClient.get<AdminBillingOverview>('/saas/admin/billing/overview', {
      headers: bearerOverride ? { Authorization: `Bearer ${bearerOverride}` } : undefined,
    });
    return data;
  },

  async updateProfile(fullName: string): Promise<SaasMeResponse> {
    const { data } = await apiClient.patch<SaasMeResponse>('/saas/auth/me', {
      full_name: fullName,
    });
    return data;
  },

  async changePassword(payload: {
    current_password: string;
    new_password: string;
    revoke_other_sessions?: boolean;
  }): Promise<{ changed: boolean; sessions_revoked: number }> {
    const { data } = await apiClient.post<{ changed: boolean; sessions_revoked: number }>(
      '/saas/auth/password/change',
      payload,
    );
    return data;
  },

  async listSessions(): Promise<
    Array<{
      id: string;
      is_current: boolean;
      is_revoked: boolean;
      created_at: string;
      expires_at: string;
    }>
  > {
    const { data } = await apiClient.get('/saas/auth/sessions');
    return data;
  },

  async revokeSession(sessionId: string): Promise<{ revoked: boolean }> {
    const { data } = await apiClient.delete<{ revoked: boolean }>(
      `/saas/auth/sessions/${sessionId}`,
    );
    return data;
  },

  async revokeOtherSessions(): Promise<{ revoked_count: number }> {
    const { data } = await apiClient.post<{ revoked_count: number }>(
      '/saas/auth/sessions/revoke-others',
    );
    return data;
  },

  async getSecurityActivity(
    params: { limit?: number; offset?: number } = {},
  ): Promise<{
    items: Array<{ id: string; action: string; detail: string | null; created_at: string }>;
    total: number;
  }> {
    const { data } = await apiClient.get('/saas/auth/activity', { params });
    return data;
  },

  async exportAccountData(): Promise<Record<string, unknown>> {
    const { data } = await apiClient.get<Record<string, unknown>>('/saas/auth/export');
    return data;
  },

  async listOrgSessions(
    orgId: string,
    params: { status?: string; search?: string; limit?: number; offset?: number } = {},
  ): Promise<{
    items: Array<{
      id: string;
      user_id: string;
      user_email: string;
      user_name: string;
      status: string;
      is_current: boolean;
      is_revoked: boolean;
      created_at: string;
      expires_at: string;
    }>;
    total: number;
  }> {
    const { data } = await apiClient.get(`/saas/orgs/${orgId}/sessions`, {
      params,
      headers: { 'X-Organization-ID': orgId },
    });
    return data;
  },

  async revokeOrgSession(orgId: string, sessionId: string): Promise<{ revoked: boolean }> {
    const { data } = await apiClient.delete<{ revoked: boolean }>(
      `/saas/orgs/${orgId}/sessions/${sessionId}`,
      { headers: { 'X-Organization-ID': orgId } },
    );
    return data;
  },

  async revokeAllOrgUserSessions(orgId: string, userId: string): Promise<{ revoked_count: number }> {
    const { data } = await apiClient.post<{ revoked_count: number }>(
      `/saas/orgs/${orgId}/users/${userId}/sessions/revoke-all`,
      undefined,
      { headers: { 'X-Organization-ID': orgId } },
    );
    return data;
  },
};
