import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link, useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  ExternalLink,
  FileText,
  Info,
  RefreshCw,
  Search,
  ShieldCheck,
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
  return err instanceof Error ? err.message : 'Unable to load invoices.';
}

function statusTone(status: string): StatusTone {
  switch (status.toUpperCase()) {
    case 'PAID':
      return 'success';
    case 'ISSUED':
    case 'SANDBOX_ISSUED':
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

const STATUS_TABS = [
  { key: 'ALL', label: 'All' },
  { key: 'ISSUED', label: 'Issued' },
  { key: 'PAID', label: 'Paid' },
  { key: 'PAYMENT_PENDING', label: 'Pending' },
  { key: 'FAILED', label: 'Failed' },
  { key: 'DRAFT', label: 'Draft' },
  { key: 'OVERDUE', label: 'Overdue' },
];

export function InvoicesPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const orgId = activeOrg?.id ?? '';
  const permissions = activeOrg?.permissions ?? [];
  const canRead = permissions.includes('billing:read') || permissions.includes('*');
  const canManage = permissions.includes('billing:manage') || permissions.includes('*');

  const [statusFilter, setStatusFilter] = useState('ALL');
  const [searchTerm, setSearchTerm] = useState('');
  const [generating, setGenerating] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const invoicesQuery = useQuery({
    queryKey: ['saas', 'invoices', orgId],
    queryFn: () => saasService.listInvoices(orgId),
    enabled: Boolean(orgId && canRead),
    retry: false,
  });

  const invoices = invoicesQuery.data ?? [];

  const statusCounts = useMemo(() => {
    const counts: Record<string, number> = { ALL: invoices.length };
    for (const inv of invoices) {
      const k = inv.status.toUpperCase();
      counts[k] = (counts[k] ?? 0) + 1;
    }
    return counts;
  }, [invoices]);

  const filteredInvoices = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return invoices.filter((inv) => {
      if (statusFilter !== 'ALL' && inv.status.toUpperCase() !== statusFilter) return false;
      if (!q) return true;
      return (
        inv.invoice_number.toLowerCase().includes(q) ||
        inv.id.toLowerCase().includes(q) ||
        inv.status.toLowerCase().includes(q)
      );
    });
  }, [invoices, statusFilter, searchTerm]);

  if (!user || !activeOrg) {
    return (
      <Card>
        <CardContent className="space-y-3 py-8 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Sign in to view and manage your organization&apos;s sandbox invoices.
          </p>
          <Link to="/account">
            <Button size="sm">Go to Account Sign In</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const handleGenerateInvoice = async () => {
    setGenerating(true);
    setFeedback(null);
    try {
      const created = await saasService.generateBillingInvoice(orgId, {});
      await queryClient.invalidateQueries({ queryKey: ['saas', 'invoices', orgId] });
      setFeedback({
        tone: 'success',
        text: `Sandbox invoice ${created.invoice_number} generated.`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setGenerating(false);
    }
  };

  return (
    <div className="space-y-5 pb-6">
      {/* Top Sandbox Banner */}
      <div className="flex flex-col justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-2.5 sm:flex-row sm:items-center">
        <div className="flex items-center gap-2 text-xs text-emerald-950">
          <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-700" />
          <span>
            <strong className="font-semibold">Sandbox Invoices Only:</strong> Statements are
            generated for sandbox validation and usage visibility under the zero-paid API policy.
          </span>
        </div>
        <Link
          to="/billing"
          className="shrink-0 rounded-lg border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Back to Billing Overview
        </Link>
      </div>

      {/* Page Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-100 text-emerald-700">
            <FileText className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">Invoices</h1>
            <p className="mt-0.5 text-xs text-slate-500">
              Manage your sandbox invoice statements and track billing activity.
            </p>
          </div>
        </div>

        <Button
          size="sm"
          disabled={!canManage || generating}
          onClick={handleGenerateInvoice}
        >
          <FileText className="mr-1.5 h-3.5 w-3.5" />
          {generating ? 'Generating...' : 'Generate Invoice'}
        </Button>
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

      {/* Status Filter Pills */}
      <div className="space-y-2">
        <p className="text-xs font-semibold text-slate-700">Invoice Status</p>
        <div className="flex flex-wrap gap-2">
          {STATUS_TABS.map((tab) => {
            const active = statusFilter === tab.key;
            const count = statusCounts[tab.key] ?? 0;
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => setStatusFilter(tab.key)}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                  active
                    ? 'border-emerald-700 bg-emerald-700 text-white'
                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                <span>{tab.label}</span>
                <span className={active ? 'text-emerald-100' : 'text-slate-400'}>{count}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Search & Table Card */}
      <Card className="border-slate-200/90 shadow-xs">
        <CardContent className="p-5">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400" />
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search invoice ID, status..."
                className="h-9 w-full rounded-lg border border-slate-300 bg-white pr-3 pl-9 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              />
            </div>
            <Button
              size="sm"
              variant="outline"
              onClick={() => invoicesQuery.refetch()}
              disabled={invoicesQuery.isFetching}
            >
              <RefreshCw
                className={`mr-1.5 h-3.5 w-3.5 ${invoicesQuery.isFetching ? 'animate-spin' : ''}`}
              />
              Refresh
            </Button>
          </div>

          {invoicesQuery.isLoading ? (
            <div className="py-12 text-center text-xs text-slate-500">Loading invoices...</div>
          ) : invoicesQuery.isError ? (
            <div className="py-12 text-center text-xs text-rose-700">
              {getErrorMessage(invoicesQuery.error)}
            </div>
          ) : filteredInvoices.length === 0 ? (
            <div className="py-10 text-center">
              <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-emerald-50 text-emerald-700">
                <FileText className="h-7 w-7" />
              </div>
              <h3 className="mt-3 text-base font-bold text-slate-900">No invoices generated yet</h3>
              <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">
                Your sandbox invoice statements will appear here when an eligible billing period and
                active pricing version are available.
              </p>

              <div className="mx-auto mt-6 grid max-w-2xl grid-cols-1 gap-3 border-y border-slate-100 py-4 text-xs sm:grid-cols-3">
                <div className="flex items-center justify-center gap-2 text-slate-700">
                  <CheckCircle2 className="h-4 w-4 text-emerald-700" />
                  <span>Sandbox billing mode is active</span>
                </div>
                <div className="flex items-center justify-center gap-2 text-slate-700">
                  <Info className="h-4 w-4 text-emerald-700" />
                  <span>Check pricing version availability</span>
                </div>
                <div className="flex items-center justify-center gap-2 text-slate-700">
                  <ShieldCheck className="h-4 w-4 text-emerald-700" />
                  <span>Zero-paid API policy is enforced</span>
                </div>
              </div>

              <div className="mt-5">
                <Button
                  size="sm"
                  disabled={!canManage || generating}
                  onClick={handleGenerateInvoice}
                >
                  <FileText className="mr-1.5 h-3.5 w-3.5" />
                  {generating ? 'Generating...' : 'Generate Invoice'}
                </Button>
              </div>
            </div>
          ) : (
            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Invoice ID</th>
                    <th className="px-4 py-2.5">Period</th>
                    <th className="px-4 py-2.5">Amount</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-4 py-2.5">Created</th>
                    <th className="px-4 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {filteredInvoices.map((inv) => (
                    <tr key={inv.id} className="hover:bg-slate-50/60">
                      <td className="px-4 py-2.5 font-mono font-medium text-slate-900">
                        {inv.invoice_number}
                      </td>
                      <td className="px-4 py-2.5 text-slate-600">
                        {formatDate(inv.period_start)} – {formatDate(inv.period_end)}
                      </td>
                      <td className="px-4 py-2.5 font-medium text-slate-900">
                        ${inv.amount_usd}
                      </td>
                      <td className="px-4 py-2.5">
                        <Badge tone={statusTone(inv.status)}>{inv.status}</Badge>
                      </td>
                      <td className="px-4 py-2.5 text-slate-500">{formatDate(inv.created_at)}</td>
                      <td className="px-4 py-2.5 text-right">
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => navigate(`/invoices/${inv.id}`)}
                        >
                          <ExternalLink className="mr-1 h-3.5 w-3.5" /> View
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
