import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link } from 'react-router-dom';
import {
  Check,
  CheckCircle2,
  CreditCard,
  FileSpreadsheet,
  Info,
  ShieldCheck,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { useSaasSession } from '@/hooks/useSaasSession';
import { saasService } from '@/services/saasService';

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Request failed.';
}

export function PlansBillingPage() {
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const orgId = activeOrg?.id ?? '';
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );
  const [busy, setBusy] = useState(false);

  const plansQuery = useQuery({
    queryKey: ['saas', 'plans'],
    queryFn: () => saasService.listPlans(),
  });

  const entitlementsQuery = useQuery({
    queryKey: ['saas', 'entitlements', orgId],
    queryFn: () => saasService.getEntitlements(orgId),
    enabled: Boolean(orgId),
  });

  const invoicesQuery = useQuery({
    queryKey: ['saas', 'invoices', orgId],
    queryFn: () => saasService.listInvoices(orgId),
    enabled: Boolean(orgId),
    retry: false,
  });

  if (!user || !activeOrg) {
    return (
      <Card>
        <CardContent className="space-y-3 py-8 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Sign in to view your organization&apos;s subscription plan, quota usage, and sandbox
            statements.
          </p>
          <Link to="/account">
            <Button size="sm">Go to Account Sign In</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const ent = entitlementsQuery.data;
  const plans = plansQuery.data ?? [];
  const invoices = invoicesQuery.data ?? [];
  const canManageBilling = activeOrg.permissions.includes('billing:manage');

  const currentPlan = plans.find((p) => p.slug === ent?.plan_slug);
  const currentPlanPrice = currentPlan?.monthly_price_usd ?? 0;

  const handleAssignPlan = async (planSlug: string, targetPrice: number) => {
    setBusy(true);
    setFeedback(null);
    try {
      if (ent && targetPrice > currentPlanPrice) {
        await saasService.upgradeBillingSubscription(orgId, {
          plan_slug: planSlug,
          reason: 'Upgraded via Plans & Subscription page (sandbox)',
        });
      } else if (ent && targetPrice < currentPlanPrice) {
        await saasService.downgradeBillingSubscription(orgId, {
          plan_slug: planSlug,
          reason: 'Downgraded via Plans & Subscription page (sandbox)',
        });
      } else {
        await saasService.assignPlan(orgId, planSlug);
      }
      await queryClient.invalidateQueries({ queryKey: ['saas', 'entitlements', orgId] });
      await queryClient.invalidateQueries({ queryKey: ['saas', 'billing-overview', orgId] });
      setFeedback({ tone: 'success', text: `Workspace plan updated to "${planSlug}".` });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6 pb-6">
      {/* Page Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">
            Plans &amp; Subscriptions
          </h1>
          <p className="mt-0.5 text-xs text-slate-500">
            Manage your subscription plan, monitor usage limits and understand your workspace
            entitlements.
          </p>
        </div>
        <Link
          to="/invoices"
          className="inline-flex items-center gap-1.5 self-start rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-emerald-800 shadow-xs transition-colors hover:bg-emerald-50 sm:self-auto"
        >
          Billing History →
        </Link>
      </div>

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Current Plan</p>
            <div className="mt-1 flex items-center gap-2">
              <p className="text-lg font-bold text-slate-900">
                {entitlementsQuery.isLoading ? '—' : (ent?.plan_name ?? 'Free')}
              </p>
              <Badge tone="success">Active</Badge>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Monthly Usage</p>
            <p className="mt-1 text-lg font-bold text-slate-900">
              $0.00 <span className="text-xs font-normal text-slate-500">/ $0.00</span>
            </p>
            <div className="mt-2 flex items-center gap-2">
              <div className="h-1.5 flex-1 rounded-full bg-slate-100">
                <div className="h-full w-0 rounded-full bg-emerald-600" />
              </div>
              <span className="text-[10px] text-slate-500">0% used</span>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Active Users</p>
            <p className="mt-1 text-lg font-bold text-slate-900">
              {entitlementsQuery.isLoading
                ? '—'
                : `${ent?.max_members ?? 'Unlimited'} max`}
            </p>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Next Billing</p>
            <p className="mt-1 text-lg font-bold text-slate-900">Not Applicable</p>
          </CardContent>
        </Card>
      </div>

      {feedback && (
        <div
          className={`flex items-center justify-between rounded-xl border px-4 py-2.5 text-xs ${
            feedback.tone === 'success'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
              : 'border-rose-200 bg-rose-50 text-rose-900'
          }`}
        >
          <span>{feedback.text}</span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="ml-4 font-medium underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Subscription Overview & Zero-Paid Policy */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="border-slate-200/90 shadow-xs lg:col-span-8">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Subscription Overview</h2>

            <div className="mt-4 grid grid-cols-1 gap-6 md:grid-cols-2">
              <div>
                <div className="flex items-center gap-2">
                  <p className="text-sm font-bold text-slate-900">
                    {ent?.plan_name ?? 'Current'} Plan
                  </p>
                  <Badge tone="success">Active</Badge>
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  Complete access to workspace features under zero-cost policy.
                </p>
                <ul className="mt-3.5 space-y-2 text-xs text-slate-700">
                  <li className="flex items-center gap-2">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                    <span>
                      {ent?.max_members ? `Up to ${ent.max_members} team members` : 'Team access'}
                    </span>
                  </li>
                  <li className="flex items-center gap-2">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                    <span>Full provider integrations (Ollama &amp; Groq Free)</span>
                  </li>
                  <li className="flex items-center gap-2">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                    <span>Advanced analytics &amp; monitoring</span>
                  </li>
                </ul>
              </div>

              <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
                <p className="text-xs font-semibold text-slate-900">Plan Limits</p>
                <dl className="mt-3 space-y-2 text-xs">
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Monthly Spend Limit</dt>
                    <dd className="font-semibold text-slate-900">$0.00 (Zero-Paid Policy)</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Monthly Requests</dt>
                    <dd className="font-semibold text-slate-900">
                      {ent?.monthly_request_quota?.toLocaleString() ?? 'Unlimited'}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Team Members</dt>
                    <dd className="font-semibold text-slate-900">
                      {ent?.max_members ?? 'Unlimited'}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-500">API Keys</dt>
                    <dd className="font-semibold text-slate-900">
                      {ent?.max_api_keys ?? 'Unlimited'}
                    </dd>
                  </div>
                </dl>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="border-emerald-200/80 bg-emerald-50/50 shadow-xs lg:col-span-4">
          <CardContent className="p-5">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-700" />
              <h2 className="text-sm font-semibold text-slate-900">Zero-Paid Policy</h2>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
              USEReady is designed for cost-efficient usage. No paid API calls are allowed in your
              workspace.
            </p>
            <ul className="mt-4 space-y-2 text-xs text-slate-700">
              <li className="flex items-center gap-2">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                <span>Zero paid API calls</span>
              </li>
              <li className="flex items-center gap-2">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                <span>No billing enabled</span>
              </li>
              <li className="flex items-center gap-2">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-700" />
                <span>No unexpected charges</span>
              </li>
            </ul>
          </CardContent>
        </Card>
      </div>

      {/* Available Plans */}
      <div id="available-plans" className="space-y-3">
        <h2 className="text-sm font-semibold text-slate-900">Available Plans</h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {plans.map((plan) => {
            const isCurrent = plan.slug === ent?.plan_slug;
            return (
              <Card
                key={plan.slug}
                className={`flex flex-col justify-between transition-all ${
                  isCurrent
                    ? 'border-2 border-emerald-600 shadow-sm'
                    : 'border-slate-200/90 shadow-xs'
                }`}
              >
                <CardContent className="flex h-full flex-col justify-between p-4">
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-sm font-bold text-slate-900">{plan.name}</h3>
                      {isCurrent && <Badge tone="success">Current Plan</Badge>}
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-500">{plan.description}</p>
                    <p className="mt-3 text-2xl font-bold text-slate-900">
                      ${plan.monthly_price_usd}
                      <span className="text-xs font-normal text-slate-500"> / month</span>
                    </p>
                    <ul className="mt-3 space-y-1.5 text-[11px] text-slate-600">
                      <li className="flex items-center gap-1.5">
                        <Check className="h-3.5 w-3.5 text-emerald-700" />
                        <span>
                          {plan.rpm_limit} RPM · {plan.tpm_limit.toLocaleString()} TPM
                        </span>
                      </li>
                      <li className="flex items-center gap-1.5">
                        <Check className="h-3.5 w-3.5 text-emerald-700" />
                        <span>
                          {plan.monthly_request_quota?.toLocaleString() ?? 'Unlimited'}{' '}
                          requests/month
                        </span>
                      </li>
                      <li className="flex items-center gap-1.5">
                        <Check className="h-3.5 w-3.5 text-emerald-700" />
                        <span>
                          {plan.max_api_keys} API keys · {plan.max_members} members
                        </span>
                      </li>
                    </ul>
                  </div>

                  <div className="mt-4">
                    <Button
                      size="sm"
                      variant={isCurrent ? 'primary' : 'outline'}
                      className="w-full"
                      disabled={isCurrent || !canManageBilling || busy}
                      onClick={() => handleAssignPlan(plan.slug, plan.monthly_price_usd)}
                    >
                      {isCurrent ? 'Current Plan' : 'Select Plan'}
                    </Button>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      </div>

      {/* Bottom 2-Column: Usage Summary & Billing Information */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="border-slate-200/90 shadow-xs lg:col-span-7">
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Usage &amp; Quotas</h2>
              <Link
                to="/usage-quotas"
                className="text-xs font-medium text-emerald-700 hover:underline"
              >
                View Detailed Quotas →
              </Link>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-3">
                <p className="text-[11px] text-slate-500">Monthly Request Quota</p>
                <p className="mt-1 text-sm font-bold text-slate-900">
                  {ent?.monthly_request_quota?.toLocaleString() ?? '—'}
                </p>
              </div>
              <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-3">
                <p className="text-[11px] text-slate-500">Rate Limit (RPM)</p>
                <p className="mt-1 text-sm font-bold text-slate-900">
                  {ent?.rpm_limit?.toLocaleString() ?? '—'}
                </p>
              </div>
              <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-3">
                <p className="text-[11px] text-slate-500">Max API Keys</p>
                <p className="mt-1 text-sm font-bold text-slate-900">
                  {ent?.max_api_keys ?? '—'}
                </p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs lg:col-span-5">
          <CardContent className="p-5">
            <div className="flex items-center gap-2">
              <CreditCard className="h-4 w-4 text-emerald-700" />
              <h2 className="text-sm font-semibold text-slate-900">Billing Information</h2>
            </div>
            <dl className="mt-3 space-y-2 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-500">Billing Mode</dt>
                <dd className="font-semibold text-slate-900">Sandbox</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Payment Required</dt>
                <dd className="font-semibold text-slate-900">No</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Next Billing</dt>
                <dd className="font-semibold text-slate-900">Not Applicable</dd>
              </div>
            </dl>
            <div className="mt-4 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-[11px] text-emerald-900">
              <Info className="h-3.5 w-3.5 shrink-0 text-emerald-700" />
              <span>You are currently on a zero-cost sandbox plan.</span>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Bottom Strip: Sandbox Billing Statements */}
      <div className="flex flex-col justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 sm:flex-row sm:items-center">
        <div className="flex items-center gap-2.5 text-xs">
          <FileSpreadsheet className="h-4 w-4 text-emerald-700" />
          <span className="font-semibold text-slate-900">Sandbox Billing Statements</span>
          <span className="text-slate-500">({invoices.length} recorded)</span>
        </div>
        <Link
          to="/invoices"
          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-emerald-800 hover:bg-emerald-50"
        >
          Generate Statement →
        </Link>
      </div>
    </div>
  );
}
