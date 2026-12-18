import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link, useNavigate } from 'react-router-dom';
import {
  CreditCard,
  Download,
  RefreshCw,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { useSaasSession } from '@/hooks/useSaasSession';
import { saasService } from '@/services/saasService';
import type { StatusTone } from '@/types/gateway';

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Unable to load billing overview.';
}

function invoiceTone(status: string): StatusTone {
  switch (status.toUpperCase()) {
    case 'PAID':
    case 'SUCCEEDED':
    case 'SUCCESS':
      return 'success';
    case 'ISSUED':
    case 'SANDBOX_ISSUED':
    case 'GENERATED':
      return 'primary';
    case 'PAYMENT_PENDING':
    case 'DRAFT':
      return 'warning';
    case 'FAILED':
    case 'OVERDUE':
      return 'error';
    default:
      return 'neutral';
  }
}

function formatDate(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

export function BillingOverviewPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const orgId = activeOrg?.id ?? '';
  const permissions = activeOrg?.permissions ?? [];
  const canRead = permissions.includes('billing:read') || permissions.includes('*');
  const canManage = permissions.includes('billing:manage') || permissions.includes('*');

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const overviewQuery = useQuery({
    queryKey: ['saas', 'billing-overview', orgId],
    queryFn: () => saasService.getBillingOverview(orgId),
    enabled: Boolean(orgId && canRead),
    retry: false,
  });

  if (!user || !activeOrg) {
    return (
      <Card>
        <CardContent className="space-y-3 py-8 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Sign in to view your organization&apos;s billing overview and sandbox statements.
          </p>
          <Link to="/account">
            <Button size="sm">Go to Account Sign In</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const data = overviewQuery.data;
  const usage = data?.usage_preview;
  const recentInvoices = data?.recent_invoices ?? [];
  const recentTxns = data?.recent_payments ?? [];

  const handleCancelAtPeriodEnd = async () => {
    setBusyAction('cancel');
    setFeedback(null);
    try {
      await saasService.cancelBillingSubscription(orgId, {
        cancel_immediately: false,
        reason: 'Requested from Billing & Sandbox page',
      });
      await queryClient.invalidateQueries({ queryKey: ['saas', 'billing-overview', orgId] });
      setFeedback({ tone: 'success', text: 'Subscription scheduled to cancel at period end.' });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="space-y-6 pb-6">
      {/* Page Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">
            Billing &amp; Sandbox
          </h1>
          <p className="mt-0.5 text-xs text-slate-500">
            Manage your subscription, monitor usage and review billing activity.
          </p>
        </div>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => overviewQuery.refetch()}
          disabled={overviewQuery.isFetching}
        >
          <RefreshCw className={`h-3.5 w-3.5 ${overviewQuery.isFetching ? 'animate-spin' : ''}`} />
        </Button>
      </div>

      {/* Sandbox Banner */}
      <div className="flex flex-col justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 sm:flex-row sm:items-center">
        <div className="flex items-center gap-2.5 text-xs text-emerald-950">
          <span className="h-4 w-1 shrink-0 rounded-full bg-emerald-700" />
          <span>
            <strong className="font-semibold">Sandbox Billing Mode Active</strong> · Zero-paid API
            policy is enforced (live payments disabled). No real payment collection.
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Link
            to="/plans"
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
          >
            Manage Plan
          </Link>
          <Link
            to="/invoices"
            className="rounded-lg bg-emerald-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-900"
          >
            All Invoices
          </Link>
        </div>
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

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Current Plan</p>
            <div className="mt-1.5 flex items-center gap-2">
              <p className="text-lg font-bold text-slate-900">
                {overviewQuery.isLoading ? '—' : (data?.plan_name ?? 'Free')}
              </p>
              <Badge tone="success">{data?.subscription_status ?? 'Active'}</Badge>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">
              Metered Requests ({usage?.period_key ?? 'current'})
            </p>
            <p className="mt-1 text-lg font-bold text-slate-900">
              {overviewQuery.isLoading ? '—' : (usage?.total_requests?.toLocaleString() ?? 0)}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-500">
              Included: {usage?.included_requests ?? 0} · Billable: {usage?.billable_requests ?? 0}
            </p>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">
              Reported Tokens ({usage?.period_key ?? 'current'})
            </p>
            <p className="mt-1 text-lg font-bold text-slate-900">
              {overviewQuery.isLoading ? '—' : (usage?.total_reported_tokens?.toLocaleString() ?? 0)}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-500">
              {usage?.reported_input_tokens ?? 0} In / {usage?.reported_output_tokens ?? 0} Out
            </p>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Estimated Sandbox Total</p>
            <p className="mt-1 text-lg font-bold text-slate-900">
              {!usage?.pricing_available
                ? 'Pricing Unavailable'
                : `$${data?.outstanding_total ?? '0.00'}`}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-500">Outstanding: USD 0.00 (0)</p>
          </CardContent>
        </Card>
      </div>

      {/* Middle 2-Column: Usage Overview & Subscription Details */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="border-slate-200/90 shadow-xs lg:col-span-8">
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Usage Overview</h2>
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600">
                {usage?.period_key ?? 'Current Period'}
              </span>
            </div>

            <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
                <p className="text-xs text-slate-500">Request Usage</p>
                <p className="mt-1 text-lg font-bold text-slate-900">
                  {usage?.total_requests?.toLocaleString() ?? 0}{' '}
                  <span className="text-xs font-normal text-slate-500">/ —</span>
                </p>
              </div>
              <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
                <p className="text-xs text-slate-500">Token Usage</p>
                <p className="mt-1 text-lg font-bold text-slate-900">
                  {usage?.total_reported_tokens?.toLocaleString() ?? 0}{' '}
                  <span className="text-xs font-normal text-slate-500">/ —</span>
                </p>
              </div>
              <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
                <p className="text-xs text-slate-500">Quota Utilization</p>
                <p className="mt-1 text-lg font-bold text-slate-900">0%</p>
                <div className="mt-2 h-1.5 w-full rounded-full bg-slate-200">
                  <div className="h-full w-0 rounded-full bg-emerald-600" />
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs lg:col-span-4">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Subscription Details</h2>
            <dl className="mt-4 space-y-2.5 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-500">Organization</dt>
                <dd className="font-semibold text-slate-900">{activeOrg.name}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Current Plan</dt>
                <dd className="font-semibold text-slate-900">{data?.plan_name ?? 'Free'}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Billing Mode</dt>
                <dd className="font-semibold text-slate-900">{data?.billing_mode ?? 'Sandbox'}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Current Period</dt>
                <dd className="font-semibold text-slate-900">
                  {formatDate(data?.current_period_start)} – {formatDate(data?.current_period_end)}
                </dd>
              </div>
            </dl>

            <div className="mt-5 space-y-2">
              <Button
                size="sm"
                variant="outline"
                className="w-full"
                onClick={() => navigate('/plans')}
              >
                <CreditCard className="mr-1.5 h-3.5 w-3.5" />
                Upgrade / Downgrade Plan
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="w-full"
                disabled={!canManage || busyAction === 'cancel'}
                onClick={handleCancelAtPeriodEnd}
              >
                {busyAction === 'cancel' ? 'Updating...' : 'Cancel at Period End'}
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Bottom 2-Column: Recent Invoices & Recent Sandbox Transactions */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="border-slate-200/90 shadow-xs lg:col-span-6">
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Recent Invoices</h2>
              <Link
                to="/invoices"
                className="text-xs font-medium text-emerald-700 hover:underline"
              >
                View All →
              </Link>
            </div>

            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                  <tr>
                    <th className="px-3 py-2">Invoice / Statement ID</th>
                    <th className="px-3 py-2">Date</th>
                    <th className="px-3 py-2">Amount</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {recentInvoices.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-6 text-center text-xs text-slate-500">
                        No sandbox invoices generated yet.
                      </td>
                    </tr>
                  ) : (
                    recentInvoices.slice(0, 5).map((inv) => (
                      <tr key={inv.id} className="hover:bg-slate-50/60">
                        <td className="px-3 py-2.5 font-mono font-medium text-slate-900">
                          {inv.invoice_number}
                        </td>
                        <td className="px-3 py-2.5 text-slate-500">{formatDate(inv.created_at)}</td>
                        <td className="px-3 py-2.5 font-medium text-slate-900">
                          ${inv.amount_usd}
                        </td>
                        <td className="px-3 py-2.5">
                          <Badge tone={invoiceTone(inv.status)}>{inv.status}</Badge>
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          <Link
                            to="/invoices"
                            className="inline-flex items-center gap-1 text-emerald-700 hover:underline"
                          >
                            <Download className="h-3 w-3" /> View
                          </Link>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs lg:col-span-6">
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Recent Sandbox Transactions</h2>
              <Link
                to="/invoices"
                className="text-xs font-medium text-emerald-700 hover:underline"
              >
                View All →
              </Link>
            </div>

            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                  <tr>
                    <th className="px-3 py-2">Transaction ID</th>
                    <th className="px-3 py-2">Type</th>
                    <th className="px-3 py-2">Amount</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Date</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {recentTxns.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-6 text-center text-xs text-slate-500">
                        No sandbox transactions recorded yet.
                      </td>
                    </tr>
                  ) : (
                    recentTxns.slice(0, 5).map((tx) => (
                      <tr key={tx.id} className="hover:bg-slate-50/60">
                        <td className="px-3 py-2.5 font-mono font-medium text-slate-900">
                          {tx.payment_reference}
                        </td>
                        <td className="px-3 py-2.5 text-slate-600">{tx.provider}</td>
                        <td className="px-3 py-2.5 font-medium text-slate-900">
                          ${tx.amount}
                        </td>
                        <td className="px-3 py-2.5">
                          <Badge tone={invoiceTone(tx.status)}>{tx.status}</Badge>
                        </td>
                        <td className="px-3 py-2.5 text-slate-500">{formatDate(tx.created_at)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
