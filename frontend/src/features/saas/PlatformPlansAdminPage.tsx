import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import {
  Eye,
  EyeOff,
  FileText,
  Gauge,
  GitCompare,
  Layers,
  LockKeyhole,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Users,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { saasService } from '@/services/saasService';
import type { SaasPlan } from '@/types/saas';

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Platform admin request failed.';
}

const FEATURE_GROUPS: Array<{
  group: string;
  items: Array<{ key: string; label: string }>;
}> = [
  {
    group: 'Gateway & Routing',
    items: [
      { key: 'streaming', label: 'SSE Streaming' },
      { key: 'byok', label: 'Tenant BYOK Vault' },
      { key: 'custom_routing', label: 'Custom Routing Policies' },
      { key: 'failover', label: 'Automatic Failover' },
    ],
  },
  {
    group: 'Security & Governance',
    items: [
      { key: 'audit_logs', label: 'Audit Logs' },
      { key: 'team_rbac', label: 'Team & RBAC' },
    ],
  },
  {
    group: 'Analytics & Support',
    items: [
      { key: 'analytics_export', label: 'Analytics Export' },
      { key: 'priority_support', label: 'Priority Support' },
    ],
  },
];

type TabKey =
  | 'catalogue'
  | 'entitlements'
  | 'quotas'
  | 'subscriptions'
  | 'simulator'
  | 'audit';

export function PlatformPlansAdminPage() {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabKey>('catalogue');
  const [adminBearer, setAdminBearer] = useState('');
  const [appliedBearer, setAppliedBearer] = useState('');
  const [showToken, setShowToken] = useState(false);
  const [tokenOpen, setTokenOpen] = useState(false);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newSlug, setNewSlug] = useState('');
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [newReqQuota, setNewReqQuota] = useState('5000');
  const [newTokQuota, setNewTokQuota] = useState('1000000');
  const [newRpm, setNewRpm] = useState('60');
  const [newTpm, setNewTpm] = useState('25000');
  const [newConc, setNewConc] = useState('5');

  const [editingPlanId, setEditingPlanId] = useState<string | null>(null);
  const [editRpm, setEditRpm] = useState('60');
  const [editConc, setEditConc] = useState('5');
  const [editFlags, setEditFlags] = useState<Record<string, boolean>>({});

  const [subSearch, setSubSearch] = useState('');
  const [simOrgId, setSimOrgId] = useState('');
  const [simPlanSlug, setSimPlanSlug] = useState('');

  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const plansQuery = useQuery({
    queryKey: ['platform', 'admin-plans', appliedBearer],
    queryFn: () => saasService.adminListPlans(appliedBearer || undefined),
    retry: false,
  });

  const overviewQuery = useQuery({
    queryKey: ['platform', 'overview', appliedBearer],
    queryFn: () => saasService.adminPlatformOverview(appliedBearer || undefined),
    retry: false,
  });

  const plans = plansQuery.data ?? [];
  const orgs = overviewQuery.data?.organizations ?? [];

  const filteredOrgs = useMemo(() => {
    const q = subSearch.trim().toLowerCase();
    if (!q) return orgs;
    return orgs.filter(
      (o) =>
        o.name.toLowerCase().includes(q) ||
        o.id.toLowerCase().includes(q) ||
        o.plan_slug.toLowerCase().includes(q),
    );
  }, [orgs, subSearch]);

  const refreshAll = async () => {
    await queryClient.invalidateQueries({ queryKey: ['platform', 'admin-plans'] });
    await queryClient.invalidateQueries({ queryKey: ['platform', 'overview'] });
    await queryClient.invalidateQueries({ queryKey: ['saas', 'plans'] });
  };

  const handleCreatePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newSlug.trim() || !newName.trim()) {
      setFeedback({ tone: 'error', text: 'Plan slug and name are required.' });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      const created = await saasService.adminCreatePlan(
        {
          slug: newSlug.trim().toLowerCase(),
          name: newName.trim(),
          description: newDesc.trim(),
          monthly_request_quota: newReqQuota.trim() ? Number(newReqQuota) : null,
          monthly_token_quota: newTokQuota.trim() ? Number(newTokQuota) : null,
          rpm_limit: Number(newRpm) || 30,
          tpm_limit: Number(newTpm) || 8000,
          max_concurrent_requests: Number(newConc) || 2,
          feature_flags: {
            streaming: true,
            byok: true,
            custom_routing: true,
            failover: true,
            analytics_export: false,
            audit_logs: true,
            team_rbac: true,
            priority_support: false,
          },
          is_public: true,
          is_active: true,
        },
        appliedBearer || undefined,
      );
      setNewSlug('');
      setNewName('');
      setNewDesc('');
      setShowCreateForm(false);
      await refreshAll();
      setFeedback({
        tone: 'success',
        text: `Created zero-cost plan "${created.name}" (${created.slug} v${created.plan_version}).`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const startEditing = (plan: SaasPlan) => {
    setEditingPlanId(plan.id);
    setEditRpm(String(plan.rpm_limit));
    setEditConc(String(plan.max_concurrent_requests));
    setEditFlags({ ...plan.feature_flags });
  };

  const handleSavePlanEdit = async (planId: string) => {
    setBusy(true);
    setFeedback(null);
    try {
      await saasService.adminUpdatePlan(
        planId,
        {
          rpm_limit: Number(editRpm) || 30,
          max_concurrent_requests: Number(editConc) || 2,
          feature_flags: editFlags,
        },
        appliedBearer || undefined,
      );
      setEditingPlanId(null);
      await refreshAll();
      setFeedback({ tone: 'success', text: 'Plan governance settings updated.' });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const handleAssignOrgPlan = async (orgId: string, planSlug: string) => {
    setBusy(true);
    setFeedback(null);
    try {
      await saasService.adminAssignOrgPlan(
        orgId,
        { plan_slug: planSlug, reason: 'Platform governance update' },
        appliedBearer || undefined,
      );
      await refreshAll();
      setFeedback({ tone: 'success', text: `Assigned plan "${planSlug}" to organization.` });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const simOrg = orgs.find((o) => o.id === simOrgId) ?? orgs[0];
  const simCurrentPlan = plans.find((p) => p.slug === simOrg?.plan_slug);
  const simProposedPlan = plans.find((p) => p.slug === simPlanSlug) ?? plans[0];

  return (
    <div className="space-y-6 pb-8">
      {/* Header */}
      <div className="flex flex-col justify-between gap-3 border-b border-slate-200 pb-4 sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-emerald-700" />
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              Platform Plan, Entitlement &amp; Quota Governance
            </h1>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Enterprise control plane for plan versioning, feature entitlements, resource quotas, and
            tenant subscriptions.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="success">Zero-Paid Enforced ($0.00 · Sandbox)</Badge>
          <Button size="sm" variant="outline" onClick={() => setTokenOpen((v) => !v)}>
            <LockKeyhole className="mr-1.5 h-3.5 w-3.5" />
            {appliedBearer ? 'Admin Token Set' : 'Use Admin Token'}
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={refreshAll}
            disabled={plansQuery.isFetching}
          >
            <RefreshCw
              className={`mr-1.5 h-3.5 w-3.5 ${plansQuery.isFetching ? 'animate-spin' : ''}`}
            />
            Refresh
          </Button>
        </div>
      </div>

      {/* Collapsible Admin Bearer Token */}
      {tokenOpen && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3">
          <div className="relative flex-1 min-w-[220px]">
            <input
              type={showToken ? 'text' : 'password'}
              value={adminBearer}
              onChange={(e) => setAdminBearer(e.target.value)}
              placeholder="Enter platform admin bearer token..."
              className="h-8 w-full rounded-lg border border-slate-300 bg-white pr-8 pl-3 text-xs text-slate-900"
            />
            <button
              type="button"
              onClick={() => setShowToken((s) => !s)}
              className="absolute inset-y-0 right-2 flex items-center text-slate-400 hover:text-slate-600"
            >
              {showToken ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            </button>
          </div>
          <Button
            size="sm"
            onClick={() => {
              setAppliedBearer(adminBearer.trim());
              setTokenOpen(false);
            }}
          >
            Apply Token
          </Button>
        </div>
      )}

      {/* 403 / Error Banner */}
      {(plansQuery.isError || overviewQuery.isError) && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-950">
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 shrink-0 text-amber-700" />
            <span>
              {getErrorMessage(plansQuery.error ?? overviewQuery.error)} — Provide a valid Platform
              Admin Bearer token if required.
            </span>
          </div>
          <Button size="sm" variant="outline" onClick={refreshAll}>
            Retry
          </Button>
        </div>
      )}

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

      {/* 6 Governance Workspaces Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
        {(
          [
            { key: 'catalogue', label: 'Plan Catalogue', icon: Layers },
            { key: 'entitlements', label: 'Entitlement Matrix', icon: Sliders },
            { key: 'quotas', label: 'Quota Governance', icon: Gauge },
            { key: 'subscriptions', label: 'Customer Subscriptions', icon: Users },
            { key: 'simulator', label: 'Entitlement Preview', icon: GitCompare },
            { key: 'audit', label: 'Governance Audit', icon: FileText },
          ] as const
        ).map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => setActiveTab(tab.key)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                active
                  ? 'bg-emerald-700 text-white'
                  : 'bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* A. Plan Catalogue */}
      {activeTab === 'catalogue' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Plan Catalogue</h2>
              <p className="text-xs text-slate-500">
                {plans.length} platform plan(s) registered in PostgreSQL.
              </p>
            </div>
            <Button size="sm" onClick={() => setShowCreateForm((v) => !v)}>
              <Plus className="mr-1.5 h-3.5 w-3.5" />
              {showCreateForm ? 'Close Form' : 'Create Plan'}
            </Button>
          </div>

          {showCreateForm && (
            <Card className="border-emerald-200 bg-emerald-50/20 shadow-xs">
              <CardContent className="p-5">
                <h3 className="text-sm font-semibold text-slate-900">Create Zero-Cost Plan</h3>
                <form
                  onSubmit={handleCreatePlan}
                  className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4"
                >
                  <input
                    type="text"
                    value={newSlug}
                    onChange={(e) => setNewSlug(e.target.value)}
                    placeholder="Slug (e.g. team-free)"
                    className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
                  />
                  <input
                    type="text"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder="Display Name"
                    className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
                  />
                  <input
                    type="number"
                    value={newRpm}
                    onChange={(e) => setNewRpm(e.target.value)}
                    placeholder="RPM Limit"
                    className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
                  />
                  <input
                    type="number"
                    value={newTpm}
                    onChange={(e) => setNewTpm(e.target.value)}
                    placeholder="TPM Limit"
                    className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
                  />
                  <input
                    type="number"
                    value={newReqQuota}
                    onChange={(e) => setNewReqQuota(e.target.value)}
                    placeholder="Monthly Request Quota"
                    className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
                  />
                  <input
                    type="number"
                    value={newTokQuota}
                    onChange={(e) => setNewTokQuota(e.target.value)}
                    placeholder="Monthly Token Quota"
                    className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
                  />
                  <input
                    type="number"
                    value={newConc}
                    onChange={(e) => setNewConc(e.target.value)}
                    placeholder="Max Concurrent"
                    className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
                  />
                  <input
                    type="text"
                    value={newDesc}
                    onChange={(e) => setNewDesc(e.target.value)}
                    placeholder="Description"
                    className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
                  />
                  <div className="sm:col-span-2 lg:col-span-4 flex justify-end">
                    <Button type="submit" size="sm" disabled={busy}>
                      {busy ? 'Creating...' : 'Save Plan'}
                    </Button>
                  </div>
                </form>
              </CardContent>
            </Card>
          )}

          <Card className="border-slate-200 shadow-xs">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Plan</th>
                    <th className="px-4 py-2.5">Version</th>
                    <th className="px-4 py-2.5">Price</th>
                    <th className="px-4 py-2.5">RPM / TPM</th>
                    <th className="px-4 py-2.5">Monthly Req</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-4 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {plans.map((p) => (
                    <tr key={p.id} className="hover:bg-slate-50/60">
                      <td className="px-4 py-3">
                        <p className="font-semibold text-slate-900">{p.name}</p>
                        <p className="font-mono text-[11px] text-slate-500">{p.slug}</p>
                      </td>
                      <td className="px-4 py-3 text-slate-600">v{p.plan_version}</td>
                      <td className="px-4 py-3 font-medium text-slate-900">
                        ${p.monthly_price_usd}/mo
                      </td>
                      <td className="px-4 py-3 text-slate-600">
                        {p.rpm_limit} / {p.tpm_limit.toLocaleString()}
                      </td>
                      <td className="px-4 py-3 text-slate-600">
                        {p.monthly_request_quota?.toLocaleString() ?? 'Unconfigured'}
                      </td>
                      <td className="px-4 py-3">
                        <Badge tone={p.is_active ? 'success' : 'neutral'}>
                          {p.is_active ? 'Active' : 'Archived'}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button size="sm" variant="outline" onClick={() => startEditing(p)}>
                          Edit
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* B. Entitlement Matrix */}
      {activeTab === 'entitlements' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Entitlement Matrix</h2>
            <p className="text-xs text-slate-500">
              Feature flags enforced by EntitlementEngine across all plans.
            </p>
            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Capability</th>
                    {plans.map((p) => (
                      <th key={p.id} className="px-4 py-2.5 text-center">
                        {p.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {FEATURE_GROUPS.flatMap((g) =>
                    g.items.map((item) => (
                      <tr key={item.key} className="hover:bg-slate-50/50">
                        <td className="px-4 py-2.5">
                          <span className="font-medium text-slate-900">{item.label}</span>
                          <span className="ml-2 text-[10px] text-slate-400">({g.group})</span>
                        </td>
                        {plans.map((p) => {
                          const val = p.feature_flags?.[item.key];
                          return (
                            <td key={p.id} className="px-4 py-2.5 text-center">
                              {val === true ? (
                                <Badge tone="success">Enabled</Badge>
                              ) : val === false ? (
                                <Badge tone="neutral">Restricted</Badge>
                              ) : (
                                <Badge tone="warning">Missing</Badge>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    )),
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}

      {/* C. Quota Governance */}
      {activeTab === 'quotas' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Quota Governance</h2>
            <p className="text-xs text-slate-500">
              Fail-closed resource limits per plan. Null or missing quotas are never treated as
              unlimited.
            </p>
            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Plan</th>
                    <th className="px-4 py-2.5">RPM</th>
                    <th className="px-4 py-2.5">TPM</th>
                    <th className="px-4 py-2.5">Concurrent</th>
                    <th className="px-4 py-2.5">API Keys</th>
                    <th className="px-4 py-2.5">Members</th>
                    <th className="px-4 py-2.5 text-right">Edit</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {plans.map((p) => (
                    <tr key={p.id}>
                      <td className="px-4 py-2.5 font-semibold text-slate-900">{p.name}</td>
                      <td className="px-4 py-2.5">
                        {editingPlanId === p.id ? (
                          <input
                            type="number"
                            value={editRpm}
                            onChange={(e) => setEditRpm(e.target.value)}
                            className="h-7 w-20 rounded border border-slate-300 px-2 text-xs"
                          />
                        ) : (
                          p.rpm_limit
                        )}
                      </td>
                      <td className="px-4 py-2.5">{p.tpm_limit.toLocaleString()}</td>
                      <td className="px-4 py-2.5">
                        {editingPlanId === p.id ? (
                          <input
                            type="number"
                            value={editConc}
                            onChange={(e) => setEditConc(e.target.value)}
                            className="h-7 w-16 rounded border border-slate-300 px-2 text-xs"
                          />
                        ) : (
                          p.max_concurrent_requests
                        )}
                      </td>
                      <td className="px-4 py-2.5">{p.max_api_keys}</td>
                      <td className="px-4 py-2.5">{p.max_members}</td>
                      <td className="px-4 py-2.5 text-right">
                        {editingPlanId === p.id ? (
                          <div className="inline-flex gap-1.5">
                            <Button
                              size="sm"
                              disabled={busy}
                              onClick={() => handleSavePlanEdit(p.id)}
                            >
                              Save
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setEditingPlanId(null)}
                            >
                              Cancel
                            </Button>
                          </div>
                        ) : (
                          <Button size="sm" variant="outline" onClick={() => startEditing(p)}>
                            Configure
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}

      {/* D. Customer Subscriptions */}
      {activeTab === 'subscriptions' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Customer Subscriptions</h2>
                <p className="text-xs text-slate-500">
                  {orgs.length} organization(s) registered on the platform.
                </p>
              </div>
              <div className="relative">
                <Search className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-slate-400" />
                <input
                  type="text"
                  value={subSearch}
                  onChange={(e) => setSubSearch(e.target.value)}
                  placeholder="Search organization or plan..."
                  className="h-8 w-56 rounded-lg border border-slate-300 bg-white pr-3 pl-8 text-xs"
                />
              </div>
            </div>

            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Organization</th>
                    <th className="px-4 py-2.5">Current Plan</th>
                    <th className="px-4 py-2.5">Org Status</th>
                    <th className="px-4 py-2.5 text-right">Assign Plan</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {filteredOrgs.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-4 py-8 text-center text-xs text-slate-500">
                        No organizations found.
                      </td>
                    </tr>
                  ) : (
                    filteredOrgs.map((o) => (
                      <tr key={o.id} className="hover:bg-slate-50/60">
                        <td className="px-4 py-2.5">
                          <p className="font-semibold text-slate-900">{o.name}</p>
                          <p className="font-mono text-[11px] text-slate-500">{o.id}</p>
                        </td>
                        <td className="px-4 py-2.5">
                          <Badge tone="primary">{o.plan_slug}</Badge>
                        </td>
                        <td className="px-4 py-2.5">
                          <Badge tone={o.status === 'active' ? 'success' : 'error'}>
                            {o.status}
                          </Badge>
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <select
                            value={o.plan_slug}
                            disabled={busy}
                            onChange={(e) => handleAssignOrgPlan(o.id, e.target.value)}
                            className="h-7 rounded border border-slate-300 bg-white px-2 text-xs"
                          >
                            {plans.map((p) => (
                              <option key={p.slug} value={p.slug}>
                                {p.name}
                              </option>
                            ))}
                          </select>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}

      {/* E. Entitlement Preview / Simulator */}
      {activeTab === 'simulator' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">
              Entitlement Preview &amp; Simulator (Read-Only)
            </h2>
            <p className="text-xs text-slate-500">
              Compare an organization&apos;s current plan against a proposed plan before applying
              changes.
            </p>

            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <select
                value={simOrg?.id ?? ''}
                onChange={(e) => setSimOrgId(e.target.value)}
                className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
              >
                {orgs.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name} (current: {o.plan_slug})
                  </option>
                ))}
              </select>
              <select
                value={simProposedPlan?.slug ?? ''}
                onChange={(e) => setSimPlanSlug(e.target.value)}
                className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs"
              >
                {plans.map((p) => (
                  <option key={p.slug} value={p.slug}>
                    Proposed: {p.name}
                  </option>
                ))}
              </select>
            </div>

            {simCurrentPlan && simProposedPlan && (
              <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs">
                  <p className="font-semibold text-slate-900">
                    Current: {simCurrentPlan.name}
                  </p>
                  <p className="mt-2 text-slate-600">
                    RPM: {simCurrentPlan.rpm_limit} · TPM:{' '}
                    {simCurrentPlan.tpm_limit.toLocaleString()}
                  </p>
                  <p className="text-slate-600">
                    Monthly Requests:{' '}
                    {simCurrentPlan.monthly_request_quota?.toLocaleString() ?? 'Unconfigured'}
                  </p>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-4 text-xs">
                  <p className="font-semibold text-emerald-900">
                    Proposed: {simProposedPlan.name}
                  </p>
                  <p className="mt-2 text-emerald-800">
                    RPM: {simProposedPlan.rpm_limit} · TPM:{' '}
                    {simProposedPlan.tpm_limit.toLocaleString()}
                  </p>
                  <p className="text-emerald-800">
                    Monthly Requests:{' '}
                    {simProposedPlan.monthly_request_quota?.toLocaleString() ?? 'Unconfigured'}
                  </p>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* F. Governance Audit History */}
      {activeTab === 'audit' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Governance Audit History</h2>
            <p className="mt-1 text-xs text-slate-500">
              All plan creations, updates, and organization plan assignments are persisted in{' '}
              <code className="font-mono text-slate-700">admin_audit_logs</code> on the backend.
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
