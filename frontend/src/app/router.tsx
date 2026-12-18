import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import axios from 'axios';
import { AppShell } from '@/components/layout/AppShell';
import { useSaasSession } from '@/hooks/useSaasSession';
import { LoginPage } from '@/features/saas/LoginPage';
import { OverviewPage } from '@/pages/DashboardPage';
import { ProvidersPage } from '@/features/providers/ProvidersPage';
import { ModelsPage } from '@/features/models/ModelsPage';
import { RoutingPoliciesPage } from '@/features/routing/RoutingPoliciesPage';
import { RequestsLogsPage } from '@/features/requests/RequestsLogsPage';
import { FailoverHistoryPage } from '@/features/requests/FailoverHistoryPage';
import { ProviderHealthPage } from '@/features/requests/ProviderHealthPage';
import { UsageAnalyticsPage } from '@/features/analytics/UsageAnalyticsPage';
import { CostAnalyticsPage } from '@/features/analytics/CostAnalyticsPage';
import { ApiKeysPage } from '@/features/security/ApiKeysPage';
import { RateLimitsPage } from '@/features/security/RateLimitsPage';
import { AccessControlPage } from '@/features/security/AccessControlPage';
import { PlaygroundPage } from '@/features/playground/PlaygroundPage';
import { SettingsPage } from '@/features/settings/SettingsPage';
import { AutomationPage } from '@/features/automation/AutomationPage';
import { AccountPage } from '@/features/saas/AccountPage';
import {
  AcceptInvitationPage,
  ForgotPasswordPage,
  ResetPasswordPage,
  VerifyEmailPage,
} from '@/features/saas/AuthActionPages';
import { EmailAdminPage } from '@/features/saas/EmailAdminPage';
import { OnboardingPage } from '@/features/saas/OnboardingPage';
import { OrganizationsPage } from '@/features/saas/OrganizationsPage';
import { ByokProvidersPage } from '@/features/saas/ByokProvidersPage';
import { TeamPage } from '@/features/saas/TeamPage';
import { PlansBillingPage } from '@/features/saas/PlansBillingPage';
import { BillingOverviewPage } from '@/features/saas/BillingOverviewPage';
import { InvoicesPage } from '@/features/saas/InvoicesPage';
import { InvoiceDetailPage } from '@/features/saas/InvoiceDetailPage';
import { PlatformPlansAdminPage } from '@/features/saas/PlatformPlansAdminPage';
import { DemoDataPage } from '@/features/saas/DemoDataPage';
import { SaasUsageDashboardPage } from '@/features/saas/SaasUsageDashboardPage';

function RequireAuth() {
  const location = useLocation();
  const { user, isSaasToken, isLoading, isError, error } = useSaasSession();

  if (isSaasToken && isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#F8FAF9] text-sm text-[#68756F]">
        Verifying session...
      </div>
    );
  }

  const is401 = axios.isAxiosError(error) && error.response?.status === 401;
  if (!isSaasToken || is401 || (!isError && !user)) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return <Outlet />;
}

export function AppRouter() {
  return (
    <Routes>
      {/* Public authentication routes */}
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<AccountPage />} />
      <Route path="/verify-email" element={<VerifyEmailPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/accept-invitation" element={<AcceptInvitationPage />} />

      {/* Protected application routes */}
      <Route element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/dashboard" element={<OverviewPage />} />
          <Route path="/account" element={<AccountPage />} />
        <Route path="/onboarding" element={<OnboardingPage />} />
        <Route path="/onboarding/verify-email" element={<VerifyEmailPage />} />
        <Route path="/onboarding/organization" element={<OnboardingPage />} />
        <Route path="/onboarding/developer" element={<OnboardingPage />} />
        <Route path="/onboarding/complete" element={<OnboardingPage />} />
        <Route path="/organizations" element={<OrganizationsPage />} />
        <Route path="/saas/providers" element={<ByokProvidersPage />} />
        <Route path="/team" element={<TeamPage />} />
        <Route path="/plans" element={<PlansBillingPage />} />
        <Route path="/billing" element={<BillingOverviewPage />} />
        <Route path="/billing/invoices" element={<InvoicesPage />} />
        <Route path="/billing/invoices/:id" element={<InvoiceDetailPage />} />
        <Route path="/usage" element={<SaasUsageDashboardPage />} />
          <Route path="/platform/plans" element={<PlatformPlansAdminPage />} />
          <Route path="/platform/demo-data" element={<DemoDataPage />} />
        <Route path="/platform/email" element={<EmailAdminPage />} />
        <Route path="/providers" element={<ProvidersPage />} />
        <Route path="/models" element={<ModelsPage />} />
        <Route path="/routing-policies" element={<RoutingPoliciesPage />} />
        <Route path="/playground" element={<PlaygroundPage />} />
        <Route path="/automation" element={<AutomationPage />} />
        <Route path="/requests" element={<RequestsLogsPage />} />
        <Route path="/failover-history" element={<FailoverHistoryPage />} />
        <Route path="/provider-health" element={<ProviderHealthPage />} />
        <Route path="/analytics/usage" element={<UsageAnalyticsPage />} />
        <Route path="/analytics/cost" element={<CostAnalyticsPage />} />
        <Route path="/security/api-keys" element={<ApiKeysPage />} />
        <Route path="/security/rate-limits" element={<RateLimitsPage />} />
        <Route path="/security/access-control" element={<AccessControlPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
      </Route>
    </Routes>
  );
}
