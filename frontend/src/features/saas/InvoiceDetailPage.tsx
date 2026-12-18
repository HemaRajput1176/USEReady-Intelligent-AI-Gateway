import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  CreditCard,
  Download,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { useSaasSession } from '@/hooks/useSaasSession';
import { saasService } from '@/services/saasService';
import type { StatusTone } from '@/types/gateway';

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Unable to load invoice detail.';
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

export function InvoiceDetailPage() {
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const orgId = activeOrg?.id ?? '';
  const permissions = activeOrg?.permissions ?? [];
  const canRead = permissions.includes('billing:read') || permissions.includes('*');
  const canManage = permissions.includes('billing:manage') || permissions.includes('*');

  const [outcome, setOutcome] = useState<'success' | 'failure' | 'canceled' | 'pending'>('success');
  const [failureCode, setFailureCode] = useState('sandbox_card_declined');
  const [busyCheckout, setBusyCheckout] = useState(false);
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const detailQuery = useQuery({
    queryKey: ['saas', 'billing-invoice-detail', orgId, id],
    queryFn: () => saasService.getBillingInvoiceDetail(orgId, id),
    enabled: Boolean(orgId && id && canRead),
    retry: false,
  });

  if (!user || !activeOrg) {
    return (
      <Card>
        <CardContent className="py-8 text-xs text-gateway-muted">
          Sign in via <Link to="/account" className="text-gateway-primary underline">Account</Link>{' '}
          to view this invoice.
        </CardContent>
      </Card>
    );
  }

  const inv = detailQuery.data;

  async function handleDownloadPdf() {
    if (!inv) return;
    setDownloadingPdf(true);
    setFeedback(null);
    try {
      const blob = await saasService.downloadBillingInvoicePdf(orgId, inv.id);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${inv.invoice_number}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setDownloadingPdf(false);
    }
  }

  async function handleSandboxCheckout() {
    if (!inv) return;
    setBusyCheckout(true);
    setFeedback(null);
    try {
      const res = await saasService.runSandboxCheckout(orgId, {
        invoice_id: inv.id,
        outcome,
        expected_amount: inv.total_amount,
        failure_code: outcome === 'failure' ? failureCode : undefined,
      });
      await queryClient.invalidateQueries({
        queryKey: ['saas', 'billing-invoice-detail', orgId, id],
      });
      await queryClient.invalidateQueries({ queryKey: ['saas', 'billing-invoices', orgId] });
      await queryClient.invalidateQueries({ queryKey: ['saas', 'billing-overview', orgId] });
      setFeedback({
        tone: res.invoice.status === 'PAID' ? 'success' : 'error',
        text: `Sandbox checkout completed: payment=${res.transaction.status}, invoice=${res.invoice.status} (ref: ${res.transaction.payment_reference}).`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyCheckout(false);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to="/billing/invoices"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-gateway-primary hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Invoices
        </Link>

        {inv && (
          <Button size="sm" variant="secondary" disabled={downloadingPdf} onClick={handleDownloadPdf}>
            <Download className="mr-1.5 h-3.5 w-3.5" />
            {downloadingPdf ? 'Preparing PDF…' : 'Download PDF Statement'}
          </Button>
        )}
      </div>

      <div className="flex items-center gap-2 rounded-lg border border-[#BBF7D0] bg-[#ECFDF3] px-4 py-2.5 text-xs text-[#14532D]">
        <ShieldCheck className="h-4 w-4 shrink-0 text-[#16A34A]" />
        <span>
          <strong>SANDBOX INVOICE & CHECKOUT:</strong> No live payment gateway is connected and real
          payment card details are never collected or stored.
        </span>
      </div>

      {feedback && (
        <div
          className={`flex items-center gap-2 rounded-md border px-3 py-2 text-xs ${
            feedback.tone === 'success'
              ? 'border-[#BBF7D0] bg-[#ECFDF3] text-[#15803D]'
              : 'border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]'
          }`}
        >
          {feedback.tone === 'success' ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}

      {detailQuery.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : detailQuery.error ? (
        <Card>
          <CardContent className="py-6 text-xs text-[#B91C1C]">
            {getErrorMessage(detailQuery.error)}
          </CardContent>
        </Card>
      ) : inv ? (
        <>
          <Card>
            <CardHeader
              title={`Invoice ${inv.invoice_number}`}
              subtitle={`Billing period ${inv.billing_period_key ?? 'custom'} • Plan ${
                inv.plan_slug ?? 'n/a'
              }`}
              action={
                <div className="flex items-center gap-2">
                  {inv.is_sandbox && <Badge tone="neutral">SANDBOX ONLY</Badge>}
                  <Badge tone={statusTone(inv.status)} dot>
                    {inv.status}
                  </Badge>
                </div>
              }
            />
            <CardContent className="space-y-4">
              {inv.unavailable_token_requests > 0 && (
                <div className="flex items-start gap-2 rounded-md border border-[#FDE68A] bg-[#FFFBEB] px-3 py-2 text-xs text-[#92400E]">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[#D97706]" />
                  <span>
                    {inv.unavailable_token_requests} request(s) had unreported provider token usage
                    and were excluded from metered token charges.
                  </span>
                </div>
              )}

              <div className="grid grid-cols-2 gap-3 rounded-lg border border-gateway-border bg-[#F8FAF8] p-3 text-xs sm:grid-cols-5">
                <div>
                  <span className="text-gateway-muted">Subscription</span>
                  <p className="mt-0.5 font-mono font-semibold text-gateway-ink">
                    {inv.currency} {inv.subscription_amount}
                  </p>
                </div>
                <div>
                  <span className="text-gateway-muted">Metered Usage</span>
                  <p className="mt-0.5 font-mono font-semibold text-gateway-ink">
                    {inv.currency} {inv.usage_amount}
                  </p>
                </div>
                <div>
                  <span className="text-gateway-muted">Adjustments</span>
                  <p className="mt-0.5 font-mono font-semibold text-gateway-ink">
                    {inv.currency} {inv.adjustments_amount}
                  </p>
                </div>
                <div>
                  <span className="text-gateway-muted">Tax ({inv.tax_rate_pct}%)</span>
                  <p className="mt-0.5 font-mono font-semibold text-gateway-ink">
                    {inv.currency} {inv.tax_amount}
                  </p>
                </div>
                <div>
                  <span className="text-gateway-muted">Total Amount</span>
                  <p className="mt-0.5 font-mono text-sm font-bold text-gateway-primary">
                    {inv.currency} {inv.total_amount}
                  </p>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-gateway-border text-[11px] uppercase text-gateway-muted">
                    <tr>
                      <th className="py-2 pr-3 font-medium">Line Item</th>
                      <th className="py-2 pr-3 font-medium">Category</th>
                      <th className="py-2 pr-3 text-right font-medium">Quantity</th>
                      <th className="py-2 pr-3 text-right font-medium">Unit Rate</th>
                      <th className="py-2 text-right font-medium">Amount ({inv.currency})</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gateway-border">
                    {inv.line_items.map((item) => (
                      <tr key={item.key}>
                        <td className="py-2.5 pr-3 font-medium text-gateway-ink">
                          {item.description}
                        </td>
                        <td className="py-2.5 pr-3 text-gateway-muted">{item.category}</td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-gateway-ink">
                          {item.quantity}
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-gateway-muted">
                          {item.unit_rate}
                        </td>
                        <td className="py-2.5 text-right font-mono font-medium text-gateway-ink">
                          {item.amount}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <Card>
              <CardHeader
                title="Sandbox Payment Simulation"
                subtitle="Test payment success, card decline, canceled, or pending webhooks safely"
              />
              <CardContent className="space-y-3 text-xs">
                {inv.status === 'PAID' ? (
                  <div className="rounded-md border border-[#BBF7D0] bg-[#ECFDF3] p-3 text-[#15803D]">
                    This sandbox invoice is already marked <strong>PAID</strong> (paid at{' '}
                    {inv.paid_at ? new Date(inv.paid_at).toLocaleString() : 'recorded'}) and is now
                    immutable.
                  </div>
                ) : inv.status === 'VOID' ? (
                  <div className="rounded-md border border-gateway-border bg-[#F4F6F4] p-3 text-gateway-muted">
                    This invoice is VOID and cannot accept checkout simulations.
                  </div>
                ) : !canManage ? (
                  <p className="text-gateway-muted">
                    Permission <code className="font-mono">billing:manage</code> is required to run
                    sandbox checkout simulations.
                  </p>
                ) : (
                  <>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <label className="space-y-1">
                        <span className="font-medium text-gateway-ink">Simulation Outcome</span>
                        <select
                          value={outcome}
                          onChange={(e) =>
                            setOutcome(
                              e.target.value as 'success' | 'failure' | 'canceled' | 'pending',
                            )
                          }
                          className="h-9 w-full rounded-md border border-gateway-border bg-white px-2.5 text-xs text-gateway-ink"
                        >
                          <option value="success">Success (Marks Invoice PAID)</option>
                          <option value="failure">Failure (Marks Invoice FAILED)</option>
                          <option value="canceled">Canceled (Keeps ISSUED)</option>
                          <option value="pending">Pending (Marks PAYMENT_PENDING)</option>
                        </select>
                      </label>
                      {outcome === 'failure' && (
                        <label className="space-y-1">
                          <span className="font-medium text-gateway-ink">Sandbox Failure Code</span>
                          <input
                            type="text"
                            value={failureCode}
                            onChange={(e) => setFailureCode(e.target.value)}
                            className="h-9 w-full rounded-md border border-gateway-border bg-white px-2.5 text-xs text-gateway-ink"
                          />
                        </label>
                      )}
                    </div>
                    <Button disabled={busyCheckout} onClick={handleSandboxCheckout}>
                      <CreditCard className="mr-1.5 h-3.5 w-3.5" />
                      {busyCheckout ? 'Simulating…' : 'Simulate Sandbox Payment'}
                    </Button>
                  </>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader
                title="Adjustments & Transactions"
                subtitle="Immutable ledger of billing credits/debits and sandbox attempts"
              />
              <CardContent className="space-y-3 text-xs">
                {inv.adjustments.length > 0 && (
                  <div className="space-y-1.5">
                    <p className="font-semibold text-gateway-ink">Billing Adjustments</p>
                    {inv.adjustments.map((adj) => (
                      <div
                        key={adj.id}
                        className="flex items-center justify-between rounded border border-gateway-border px-2.5 py-1.5"
                      >
                        <span>
                          <strong className="uppercase">{adj.adjustment_type}</strong>: {adj.reason}
                        </span>
                        <span className="font-mono font-medium">
                          {inv.currency} {adj.amount}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                <div className="space-y-1.5">
                  <p className="font-semibold text-gateway-ink">Payment Attempts</p>
                  {inv.transactions.length === 0 ? (
                    <p className="text-gateway-muted">No sandbox payment attempts yet.</p>
                  ) : (
                    inv.transactions.map((tx) => (
                      <div
                        key={tx.id}
                        className="flex items-center justify-between rounded border border-gateway-border px-2.5 py-2"
                      >
                        <div>
                          <p className="font-mono font-medium text-gateway-ink">
                            {tx.payment_reference}
                          </p>
                          <p className="text-[11px] text-gateway-muted">
                            {tx.provider} • {tx.failure_reason ?? tx.simulation_outcome ?? 'sandbox'}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono">
                            {tx.currency} {tx.amount}
                          </span>
                          <Badge tone={statusTone(tx.status)}>{tx.status}</Badge>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </CardContent>
            </Card>
          </div>
        </>
      ) : null}
    </div>
  );
}
