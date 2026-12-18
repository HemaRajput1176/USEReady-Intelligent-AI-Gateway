import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Gauge,
  RefreshCw,
  Zap,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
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
  return err instanceof Error ? err.message : 'Unable to load usage data.';
}

function CircularRing({ pct, label, sub }: { pct: number; label: string; sub: string }) {
  const r = 30;
  const c = 2 * Math.PI * r;
  const clamped = Math.min(100, Math.max(0, pct));
  const offset = c - (clamped / 100) * c;

  return (
    <div className="flex flex-col items-center text-center">
      <div className="relative flex h-20 w-20 items-center justify-center">
        <svg className="h-20 w-20 -rotate-90" viewBox="0 0 80 80">
          <circle cx="40" cy="40" r={r} fill="none" stroke="#e2e8f0" strokeWidth="7" />
          <circle
            cx="40"
            cy="40"
            r={r}
            fill="none"
            stroke="#047857"
            strokeWidth="7"
            strokeLinecap="round"
            strokeDasharray={c}
            strokeDashoffset={offset}
          />
        </svg>
        <span className="absolute text-sm font-bold text-slate-900">{clamped}%</span>
      </div>
      <p className="mt-1.5 text-xs font-semibold text-slate-800">{label}</p>
      <p className="text-[11px] text-slate-500">{sub}</p>
    </div>
  );
}

export function SaasUsageDashboardPage() {
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const orgId = activeOrg?.id ?? '';
  const [offset, setOffset] = useState(0);
  const limit = 10;

  const summaryQuery = useQuery({
    queryKey: ['saas', 'usage-summary', orgId],
    queryFn: () => saasService.getOrgUsageSummary(orgId),
    enabled: Boolean(orgId),
    retry: false,
  });

  const entitlementsQuery = useQuery({
    queryKey: ['saas', 'entitlements', orgId],
    queryFn: () => saasService.getEntitlements(orgId),
    enabled: Boolean(orgId),
    retry: false,
  });

  const ledgerQuery = useQuery({
    queryKey: ['saas', 'usage-ledger', orgId, offset],
    queryFn: () => saasService.getOrgUsageHistory(orgId, { limit, offset }),
    enabled: Boolean(orgId),
    retry: false,
  });

  if (!user || !activeOrg) {
    return (
      <Card>
        <CardContent className="space-y-3 py-8 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Sign in to view your organization&apos;s usage metrics, quota utilization, and ledger.
          </p>
          <Link to="/account">
            <Button size="sm">Go to Account Sign In</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const summary = summaryQuery.data;
  const ent = entitlementsQuery.data;
  const ledger = ledgerQuery.data?.items ?? [];
  const totalLedger = ledgerQuery.data?.total ?? 0;

  const totalRequests = summary?.total_requests ?? 0;
  const inputTokens = summary?.input_tokens ?? 0;
  const outputTokens = summary?.output_tokens ?? 0;
  const totalTokens = inputTokens + outputTokens;

  const reqQuota = ent?.monthly_request_quota ?? 0;
  const tokQuota = ent?.monthly_token_quota ?? 0;
  const reqPct = reqQuota > 0 ? Math.round((totalRequests / reqQuota) * 100) : 0;
  const tokPct = tokQuota > 0 ? Math.round((totalTokens / tokQuota) * 100) : 0;

  const chartData = (summary?.by_provider ?? []).map((p) => ({
    name: p.key,
    requests: p.requests,
    tokens: p.total_tokens,
  }));

  const handleRefresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ['saas', 'usage-summary', orgId] });
    await queryClient.invalidateQueries({ queryKey: ['saas', 'entitlements', orgId] });
    await queryClient.invalidateQueries({ queryKey: ['saas', 'usage-ledger', orgId] });
  };

  return (
    <div className="space-y-6 pb-6">
      {/* Page Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">Usage &amp; Quotas</h1>
          <p className="mt-0.5 text-xs text-slate-500">
            Monitor API consumption, resource utilization and quota limits across your organization.
          </p>
        </div>
        <Button
          size="sm"
          variant="outline"
          onClick={handleRefresh}
          disabled={summaryQuery.isFetching}
        >
          <RefreshCw
            className={`mr-1.5 h-3.5 w-3.5 ${summaryQuery.isFetching ? 'animate-spin' : ''}`}
          />
          Refresh
        </Button>
      </div>

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
              <Zap className="h-3.5 w-3.5 text-emerald-700" />
              <span>API Requests</span>
            </div>
            <p className="mt-1.5 text-2xl font-bold text-slate-900">
              {summaryQuery.isLoading ? '—' : totalRequests.toLocaleString()}
            </p>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
              <BarChart3 className="h-3.5 w-3.5 text-emerald-700" />
              <span>Input Tokens</span>
            </div>
            <p className="mt-1.5 text-2xl font-bold text-slate-900">
              {summaryQuery.isLoading ? '—' : inputTokens.toLocaleString()}
            </p>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
              <BarChart3 className="h-3.5 w-3.5 text-emerald-700" />
              <span>Output Tokens</span>
            </div>
            <p className="mt-1.5 text-2xl font-bold text-slate-900">
              {summaryQuery.isLoading ? '—' : outputTokens.toLocaleString()}
            </p>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="p-4">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
              <Gauge className="h-3.5 w-3.5 text-emerald-700" />
              <span>Request Rate Limit</span>
            </div>
            <p className="mt-1.5 text-2xl font-bold text-slate-900">
              {ent?.rpm_limit ?? '—'} <span className="text-xs font-normal text-slate-500">RPM</span>
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Middle 2-Column: Quota Utilization & API Usage Trend */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="border-slate-200/90 shadow-xs lg:col-span-5">
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Quota Utilization</h2>
              <Link to="/plans" className="text-xs font-medium text-emerald-700 hover:underline">
                View Details →
              </Link>
            </div>
            <div className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4 lg:grid-cols-2">
              <CircularRing
                pct={reqPct}
                label="Monthly Requests"
                sub={`${totalRequests.toLocaleString()} / ${reqQuota ? reqQuota.toLocaleString() : '∞'}`}
              />
              <CircularRing
                pct={tokPct}
                label="Monthly Tokens"
                sub={`${totalTokens.toLocaleString()} / ${tokQuota ? tokQuota.toLocaleString() : '∞'}`}
              />
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs lg:col-span-7">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Usage by Provider</h2>
            <div className="mt-4 h-48 w-full">
              {chartData.length === 0 ? (
                <div className="flex h-full items-center justify-center rounded-xl border border-dashed border-slate-200 text-xs text-slate-500">
                  No provider usage recorded yet.
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Bar dataKey="requests" fill="#047857" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Bottom 2-Column: Recent Usage Activity & Quota Summary */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="border-slate-200/90 shadow-xs lg:col-span-8">
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Recent Usage Activity</h2>
              <span className="text-xs text-slate-500">{totalLedger} total records</span>
            </div>

            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3.5 py-2.5">Time</th>
                    <th className="px-3.5 py-2.5">Provider</th>
                    <th className="px-3.5 py-2.5">Model</th>
                    <th className="px-3.5 py-2.5">Input</th>
                    <th className="px-3.5 py-2.5">Output</th>
                    <th className="px-3.5 py-2.5">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {ledgerQuery.isLoading ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-xs text-slate-500">
                        Loading usage ledger...
                      </td>
                    </tr>
                  ) : ledgerQuery.isError ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-xs text-rose-700">
                        {getErrorMessage(ledgerQuery.error)}
                      </td>
                    </tr>
                  ) : ledger.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-xs text-slate-500">
                        No usage records yet.
                      </td>
                    </tr>
                  ) : (
                    ledger.map((row) => (
                      <tr key={row.id} className="hover:bg-slate-50/60">
                        <td className="px-3.5 py-2.5 text-slate-500">{row.period_key}</td>
                        <td className="px-3.5 py-2.5 font-medium text-slate-900">
                          {row.provider ?? '—'}
                        </td>
                        <td className="px-3.5 py-2.5 font-mono text-slate-700">
                          {row.model ?? '—'}
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-600">{row.input_tokens}</td>
                        <td className="px-3.5 py-2.5 text-slate-600">{row.output_tokens}</td>
                        <td className="px-3.5 py-2.5">
                          <Badge tone={row.execution_outcome === 'success' ? 'success' : 'error'}>
                            {row.execution_outcome}
                          </Badge>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            {totalLedger > limit && (
              <div className="mt-3 flex items-center justify-end gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  disabled={offset === 0}
                  onClick={() => setOffset((o) => Math.max(0, o - limit))}
                >
                  Previous
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={offset + limit >= totalLedger}
                  onClick={() => setOffset((o) => o + limit)}
                >
                  Next
                </Button>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs lg:col-span-4">
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Quota Summary</h2>
              <Badge tone="success">Active</Badge>
            </div>
            <dl className="mt-4 space-y-2.5 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-500">Current Plan</dt>
                <dd className="font-semibold text-slate-900">{ent?.plan_name ?? 'Free'}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">TPM Limit</dt>
                <dd className="font-semibold text-slate-900">
                  {ent?.tpm_limit?.toLocaleString() ?? '—'}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Max Concurrent</dt>
                <dd className="font-semibold text-slate-900">
                  {ent?.max_concurrent_requests ?? '—'}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Billing Mode</dt>
                <dd className="font-semibold text-slate-900">Sandbox ($0.00)</dd>
              </div>
            </dl>

            <div className="mt-5 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-[11px] text-emerald-900">
              {reqPct >= 80 ? (
                <>
                  <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                  <span>You are approaching your monthly request quota.</span>
                </>
              ) : (
                <>
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" />
                  <span>All quota limits are healthy.</span>
                </>
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
