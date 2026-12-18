import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link } from 'react-router-dom';
import {
  Building2,
  Check,
  Copy,
  Eye,
  EyeOff,
  KeyRound,
  Lock,
  Plus,
  RefreshCw,
  Save,
  Server,
  ShieldCheck,
  Trash2,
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
  return err instanceof Error ? err.message : 'Operation failed.';
}

function formatDate(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

export function OrganizationsPage() {
  const queryClient = useQueryClient();
  const { user, activeOrg, organizations, switchOrganization } = useSaasSession();
  const orgId = activeOrg?.id ?? '';
  const keyNameInputRef = useRef<HTMLInputElement>(null);

  const [newOrgName, setNewOrgName] = useState('');
  const [creatingOrg, setCreatingOrg] = useState(false);

  const [fallbackModel, setFallbackModel] = useState('qwen2.5:0.5b');
  const [retentionDays, setRetentionDays] = useState(30);
  const [allowedProvidersCsv, setAllowedProvidersCsv] = useState('');
  const [savingSettings, setSavingSettings] = useState(false);

  const [keyName, setKeyName] = useState('');
  const [keyRole, setKeyRole] = useState<'gateway' | 'admin'>('gateway');
  const [keyRpm, setKeyRpm] = useState('');
  const [creatingKey, setCreatingKey] = useState(false);
  const [createdKeyOnce, setCreatedKeyOnce] = useState<string | null>(null);
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  const [provSlug, setProvSlug] = useState('');
  const [provName, setProvName] = useState('');
  const [provAdapter, setProvAdapter] = useState<'ollama' | 'openai_compatible' | 'gemini_free'>(
    'openai_compatible',
  );
  const [provUrl, setProvUrl] = useState('');
  const [provCredential, setProvCredential] = useState('');
  const [showProvSecret, setShowProvSecret] = useState(false);
  const [provModelsCsv, setProvModelsCsv] = useState('');
  const [savingProvider, setSavingProvider] = useState(false);

  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const settingsQuery = useQuery({
    queryKey: ['saas', 'settings', orgId],
    queryFn: () => saasService.getSettings(orgId),
    enabled: Boolean(orgId),
  });

  const keysQuery = useQuery({
    queryKey: ['saas', 'api-keys', orgId],
    queryFn: () => saasService.listOrgApiKeys(orgId),
    enabled: Boolean(orgId),
    retry: false,
  });

  const providersQuery = useQuery({
    queryKey: ['saas', 'providers', orgId],
    queryFn: () => saasService.listOrgProviders(orgId),
    enabled: Boolean(orgId),
    retry: false,
  });

  useEffect(() => {
    if (settingsQuery.data) {
      setFallbackModel(settingsQuery.data.default_fallback_model ?? '');
      setRetentionDays(settingsQuery.data.log_retention_days);
      setAllowedProvidersCsv(settingsQuery.data.allowed_providers.join(', '));
    }
  }, [settingsQuery.data]);

  if (!user) {
    return (
      <Card>
        <CardContent className="space-y-3 py-8 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Sign in with a SaaS account to manage organizations, tenant API keys, and BYOK vaults.
          </p>
          <Link to="/account">
            <Button size="sm">Go to Account Sign In</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const handleCopy = async (value: string, label: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setFeedback({ tone: 'success', text: `${label} copied to clipboard.` });
    } catch {
      setFeedback({ tone: 'error', text: 'Unable to copy to clipboard.' });
    }
  };

  const handleCreateOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newOrgName.trim()) {
      setFeedback({ tone: 'error', text: 'Workspace name is required.' });
      return;
    }
    setCreatingOrg(true);
    setFeedback(null);
    try {
      const created = await saasService.createOrg({ name: newOrgName.trim() });
      setNewOrgName('');
      await queryClient.invalidateQueries({ queryKey: ['saas', 'me'] });
      switchOrganization(created.id);
      setFeedback({ tone: 'success', text: `Workspace "${created.name}" created and selected.` });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setCreatingOrg(false);
    }
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!orgId) return;
    if (retentionDays < 1 || retentionDays > 3650) {
      setFeedback({ tone: 'error', text: 'Retention period must be between 1 and 3650 days.' });
      return;
    }
    setSavingSettings(true);
    setFeedback(null);
    try {
      await saasService.updateSettings(orgId, {
        default_fallback_model: fallbackModel.trim() || null,
        log_retention_days: Number(retentionDays),
        allowed_providers: allowedProvidersCsv
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean),
      });
      await queryClient.invalidateQueries({ queryKey: ['saas', 'settings', orgId] });
      setFeedback({ tone: 'success', text: 'Workspace settings saved.' });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setSavingSettings(false);
    }
  };

  const handleCreateKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!orgId || !keyName.trim()) {
      setFeedback({ tone: 'error', text: 'Key name is required.' });
      return;
    }
    setCreatingKey(true);
    setFeedback(null);
    try {
      const res = await saasService.createOrgApiKey(orgId, {
        name: keyName.trim(),
        role: keyRole,
        rpm_limit: keyRpm.trim() ? Number(keyRpm) : null,
      });
      setCreatedKeyOnce(res.api_key);
      setKeyName('');
      setKeyRpm('');
      await queryClient.invalidateQueries({ queryKey: ['saas', 'api-keys', orgId] });
      setFeedback({
        tone: 'success',
        text: 'Gateway API key issued. Copy the secret now — it will not be shown again.',
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setCreatingKey(false);
    }
  };

  const handleRevokeKey = async (keyId: string) => {
    if (!orgId) return;
    setRevokingId(keyId);
    setFeedback(null);
    try {
      await saasService.revokeOrgApiKey(orgId, keyId);
      setConfirmRevokeId(null);
      await queryClient.invalidateQueries({ queryKey: ['saas', 'api-keys', orgId] });
      setFeedback({ tone: 'success', text: 'Gateway API key revoked.' });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setRevokingId(null);
    }
  };

  const handleSaveProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!orgId || !provSlug.trim() || !provName.trim()) {
      setFeedback({ tone: 'error', text: 'Provider slug and display name are required.' });
      return;
    }
    setSavingProvider(true);
    setFeedback(null);
    try {
      await saasService.upsertOrgProvider(orgId, {
        provider_slug: provSlug.trim(),
        display_name: provName.trim(),
        adapter_type: provAdapter,
        base_url: provUrl.trim(),
        auth_required: Boolean(provCredential.trim()),
        credential: provCredential.trim() || undefined,
        allowed_models: provModelsCsv
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean),
        free_tier_eligible: true,
        requires_billing: false,
        is_enabled: true,
      });
      setProvSlug('');
      setProvName('');
      setProvUrl('');
      setProvCredential('');
      setProvModelsCsv('');
      await queryClient.invalidateQueries({ queryKey: ['saas', 'providers', orgId] });
      setFeedback({ tone: 'success', text: 'Tenant provider credentials encrypted and saved.' });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setSavingProvider(false);
    }
  };

  const keys = keysQuery.data ?? [];
  const providers = providersQuery.data ?? [];
  const allowedProviderList = allowedProvidersCsv
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);

  return (
    <div className="space-y-6 pb-6">
      {/* Page Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">
            Organizations &amp; Keys
          </h1>
          <p className="mt-0.5 text-xs text-slate-500">
            Manage workspaces, tenant access, and scoped gateway credentials.
          </p>
        </div>
        {activeOrg && (
          <div className="inline-flex items-center gap-2 self-start rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800 sm:self-auto">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
            Active workspace: <span className="font-semibold">{activeOrg.name}</span>
          </div>
        )}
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

      {/* Top 2-Column Layout: Workspaces & Workspace Settings */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Workspaces */}
        <Card className="border-slate-200/90 shadow-xs lg:col-span-6">
          <CardContent className="flex h-full flex-col justify-between p-5">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Workspaces</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Select or create a workspace to manage organizations, users and keys.
              </p>

              <div className="mt-4 space-y-2.5">
                {organizations.map((org) => {
                  const isSelected = org.id === activeOrg?.id;
                  return (
                    <div
                      key={org.id}
                      className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-3.5 py-3 transition-colors ${
                        isSelected
                          ? 'border-emerald-200 bg-emerald-50/50'
                          : 'border-slate-200 bg-white hover:border-slate-300'
                      }`}
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <div
                          className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${
                            isSelected
                              ? 'bg-emerald-100 text-emerald-700'
                              : 'bg-slate-100 text-slate-600'
                          }`}
                        >
                          <Building2 className="h-4 w-4" />
                        </div>
                        <div className="min-w-0">
                          <p className="truncate text-xs font-semibold text-slate-900">{org.name}</p>
                          <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500">
                            <span className="font-mono truncate">{org.id}</span>
                            <button
                              type="button"
                              onClick={() => handleCopy(org.id, 'Organization ID')}
                              className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                              title="Copy Organization ID"
                            >
                              <Copy className="h-3 w-3" />
                            </button>
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        <Badge tone="neutral" className="text-[11px]">
                          {org.role}
                        </Badge>
                        {isSelected ? (
                          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-white px-2.5 py-0.5 text-[11px] font-medium text-emerald-700">
                            <Check className="h-3 w-3" /> Selected
                          </span>
                        ) : (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => switchOrganization(org.id)}
                          >
                            Switch
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <form onSubmit={handleCreateOrg} className="mt-5 border-t border-slate-100 pt-4">
              <p className="text-xs font-semibold text-slate-900">Create new workspace</p>
              <p className="mt-0.5 text-[11px] text-slate-500">
                Add a new workspace for your team or organization.
              </p>
              <div className="mt-2.5 flex flex-col gap-2 sm:flex-row">
                <input
                  type="text"
                  value={newOrgName}
                  onChange={(e) => setNewOrgName(e.target.value)}
                  placeholder="Workspace name..."
                  className="h-9 flex-1 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                />
                <Button type="submit" size="sm" disabled={creatingOrg}>
                  <Plus className="mr-1.5 h-3.5 w-3.5" />
                  {creatingOrg ? 'Creating...' : 'Create workspace'}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>

        {/* Workspace Settings */}
        <Card className="border-slate-200/90 shadow-xs lg:col-span-6">
          <CardContent className="flex h-full flex-col justify-between p-5">
            <form onSubmit={handleSaveSettings} className="flex h-full flex-col justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Workspace settings</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Configure defaults and access policies for this workspace.
                </p>

                <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-medium text-slate-700">
                      Default fallback model
                    </label>
                    <input
                      type="text"
                      value={fallbackModel}
                      onChange={(e) => setFallbackModel(e.target.value)}
                      placeholder="e.g. qwen2.5:0.5b"
                      className="mt-1.5 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-700">
                      Retention period (days)
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={3650}
                      value={retentionDays}
                      onChange={(e) => setRetentionDays(Number(e.target.value))}
                      className="mt-1.5 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-700">
                      Allowed providers
                    </label>
                    <input
                      type="text"
                      value={allowedProvidersCsv}
                      onChange={(e) => setAllowedProvidersCsv(e.target.value)}
                      placeholder="ollama, groq"
                      className="mt-1.5 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                    />
                    {allowedProviderList.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {allowedProviderList.map((prov) => (
                          <span
                            key={prov}
                            className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800"
                          >
                            <Check className="h-3 w-3" /> {prov}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-700">
                      Zero-paid policy
                    </label>
                    <div className="mt-1.5 inline-flex h-9 w-full items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 text-xs font-medium text-emerald-800">
                      <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-700" />
                      <span>Enforced · $0.00 spend cap</span>
                    </div>
                  </div>
                </div>
              </div>

              <div className="mt-5 flex justify-end border-t border-slate-100 pt-4">
                <Button type="submit" size="sm" disabled={savingSettings || !orgId}>
                  <Save className="mr-1.5 h-3.5 w-3.5" />
                  {savingSettings ? 'Saving...' : 'Save changes'}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      </div>

      {/* Gateway API Keys */}
      <Card className="border-slate-200/90 shadow-xs">
        <CardContent className="p-5">
          <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Gateway API keys</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Issue scoped credentials for applications in this workspace.
              </p>
            </div>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => keysQuery.refetch()}
              disabled={keysQuery.isFetching}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${keysQuery.isFetching ? 'animate-spin' : ''}`} />
            </Button>
          </div>

          <form
            onSubmit={handleCreateKey}
            className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-12 md:items-end"
          >
            <div className="md:col-span-4">
              <label className="block text-xs font-medium text-slate-700">Key name</label>
              <input
                ref={keyNameInputRef}
                type="text"
                value={keyName}
                onChange={(e) => setKeyName(e.target.value)}
                placeholder="e.g. frontend-app"
                className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              />
            </div>

            <div className="md:col-span-3">
              <label className="block text-xs font-medium text-slate-700">Role</label>
              <select
                value={keyRole}
                onChange={(e) => setKeyRole(e.target.value as 'gateway' | 'admin')}
                className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              >
                <option value="gateway">Gateway - inference only</option>
                <option value="admin">Admin - workspace management</option>
              </select>
            </div>

            <div className="md:col-span-3">
              <label className="block text-xs font-medium text-slate-700">
                Rate limit (optional)
              </label>
              <input
                type="number"
                min={1}
                value={keyRpm}
                onChange={(e) => setKeyRpm(e.target.value)}
                placeholder="e.g. 1000 RPM"
                className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              />
            </div>

            <div className="md:col-span-2">
              <Button
                type="submit"
                size="sm"
                className="w-full"
                disabled={creatingKey || !orgId}
              >
                <KeyRound className="mr-1.5 h-3.5 w-3.5" />
                {creatingKey ? 'Creating...' : 'Create key'}
              </Button>
            </div>
          </form>

          {createdKeyOnce && (
            <div className="mt-4 flex flex-col justify-between gap-2 rounded-xl border border-emerald-300 bg-emerald-50/70 px-4 py-3 sm:flex-row sm:items-center">
              <div className="min-w-0">
                <p className="text-xs font-semibold text-emerald-900">
                  One-time API key secret (copy now — never shown again):
                </p>
                <code className="mt-0.5 block break-all font-mono text-xs text-emerald-800">
                  {createdKeyOnce}
                </code>
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={() => handleCopy(createdKeyOnce, 'API key')}
              >
                <Copy className="mr-1.5 h-3.5 w-3.5" /> Copy
              </Button>
            </div>
          )}

          {/* Keys Table / States */}
          <div className="mt-5 overflow-x-auto rounded-xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Name</th>
                  <th className="px-4 py-2.5">Key Prefix</th>
                  <th className="px-4 py-2.5">Role</th>
                  <th className="px-4 py-2.5">Created</th>
                  <th className="px-4 py-2.5">Last Used</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {keysQuery.isLoading ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-8 text-center text-xs text-slate-500">
                      Loading gateway keys...
                    </td>
                  </tr>
                ) : keysQuery.isError ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-8 text-center">
                      <p className="text-xs text-rose-700">{getErrorMessage(keysQuery.error)}</p>
                      <Button
                        size="sm"
                        variant="outline"
                        className="mt-2"
                        onClick={() => keysQuery.refetch()}
                      >
                        Retry
                      </Button>
                    </td>
                  </tr>
                ) : keys.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-10 text-center">
                      <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full bg-emerald-50 text-emerald-700">
                        <KeyRound className="h-5 w-5" />
                      </div>
                      <p className="mt-2.5 text-xs font-semibold text-slate-900">
                        No gateway keys yet
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        Create a scoped key to connect your first application.
                      </p>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="mt-3"
                        onClick={() => keyNameInputRef.current?.focus()}
                      >
                        <Plus className="mr-1.5 h-3.5 w-3.5" /> Create your first key
                      </Button>
                    </td>
                  </tr>
                ) : (
                  keys.map((item) => (
                    <tr key={item.key_id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-2.5 font-medium text-slate-900">{item.name}</td>
                      <td className="px-4 py-2.5 font-mono text-slate-600">{item.key_prefix}</td>
                      <td className="px-4 py-2.5">
                        <Badge tone="neutral">{item.role}</Badge>
                      </td>
                      <td className="px-4 py-2.5 text-slate-500">{formatDate(item.created_at)}</td>
                      <td className="px-4 py-2.5 text-slate-500">
                        {formatDate(item.last_used_at)}
                      </td>
                      <td className="px-4 py-2.5">
                        <Badge tone={item.is_active ? 'success' : 'error'}>
                          {item.is_active ? 'Active' : 'Revoked'}
                        </Badge>
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {item.is_active ? (
                          confirmRevokeId === item.key_id ? (
                            <div className="inline-flex items-center gap-1.5">
                              <Button
                                size="sm"
                                variant="outline"
                                className="border-rose-300 text-rose-700 hover:bg-rose-50"
                                disabled={revokingId === item.key_id}
                                onClick={() => handleRevokeKey(item.key_id)}
                              >
                                {revokingId === item.key_id ? 'Revoking...' : 'Confirm'}
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => setConfirmRevokeId(null)}
                              >
                                Cancel
                              </Button>
                            </div>
                          ) : (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setConfirmRevokeId(item.key_id)}
                            >
                              <Trash2 className="mr-1 h-3.5 w-3.5 text-rose-600" />
                              Revoke
                            </Button>
                          )
                        ) : (
                          <span className="text-[11px] text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      {/* Tenant Provider Credentials (BYOK) */}
      <Card className="border-slate-200/90 shadow-xs">
        <CardContent className="p-5">
          <h2 className="text-sm font-semibold text-slate-900">Tenant provider credentials</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Encrypted at rest and isolated to this workspace.
          </p>

          <form
            onSubmit={handleSaveProvider}
            className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-12 md:items-end"
          >
            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-slate-700">Provider slug</label>
              <input
                type="text"
                value={provSlug}
                onChange={(e) => setProvSlug(e.target.value)}
                placeholder="e.g. ollama"
                className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              />
            </div>

            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-slate-700">Display name</label>
              <input
                type="text"
                value={provName}
                onChange={(e) => setProvName(e.target.value)}
                placeholder="e.g. Local Ollama"
                className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              />
            </div>

            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-slate-700">Provider type</label>
              <select
                value={provAdapter}
                onChange={(e) =>
                  setProvAdapter(
                    e.target.value as 'ollama' | 'openai_compatible' | 'gemini_free',
                  )
                }
                className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              >
                <option value="openai_compatible">OpenAI-compatible</option>
                <option value="ollama">Ollama (Local)</option>
                <option value="gemini_free">Gemini Free</option>
              </select>
            </div>

            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-slate-700">Base URL</label>
              <input
                type="url"
                value={provUrl}
                onChange={(e) => setProvUrl(e.target.value)}
                placeholder="https://api.example.com"
                className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              />
            </div>

            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-slate-700">API key</label>
              <div className="relative mt-1">
                <input
                  type={showProvSecret ? 'text' : 'password'}
                  value={provCredential}
                  onChange={(e) => setProvCredential(e.target.value)}
                  placeholder="••••••••••••"
                  className="h-9 w-full rounded-lg border border-slate-300 bg-white pr-8 pl-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                />
                <button
                  type="button"
                  onClick={() => setShowProvSecret((s) => !s)}
                  className="absolute inset-y-0 right-2 flex items-center text-slate-400 hover:text-slate-600"
                  title={showProvSecret ? 'Hide secret' : 'Show secret'}
                >
                  {showProvSecret ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>

            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-slate-700">Allowed models</label>
              <input
                type="text"
                value={provModelsCsv}
                onChange={(e) => setProvModelsCsv(e.target.value)}
                placeholder="e.g. qwen2.5:0.5b"
                className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
              />
            </div>

            <div className="md:col-span-12 flex flex-col justify-between gap-3 pt-1 sm:flex-row sm:items-center">
              <div className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] text-slate-600">
                <Lock className="h-3.5 w-3.5 text-slate-500" />
                <span>
                  Credentials are encrypted at rest. Secrets are never shown again after saving.
                </span>
              </div>
              <Button type="submit" size="sm" disabled={savingProvider || !orgId}>
                <Server className="mr-1.5 h-3.5 w-3.5" />
                {savingProvider ? 'Saving...' : 'Save provider'}
              </Button>
            </div>
          </form>

          {providers.length > 0 && (
            <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-4">
              {providers.map((p) => (
                <div
                  key={p.id}
                  className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs"
                >
                  <span className="font-semibold text-slate-900">{p.display_name}</span>
                  <span className="font-mono text-[11px] text-slate-500">({p.provider_slug})</span>
                  <Badge tone={p.is_enabled ? 'success' : 'neutral'}>
                    {p.is_enabled ? 'Enabled' : 'Disabled'}
                  </Badge>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
