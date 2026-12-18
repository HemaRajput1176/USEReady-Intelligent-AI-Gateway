import { useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link } from 'react-router-dom';
import {
  Activity,
  Ban,
  Box,
  CheckCircle2,
  Eye,
  EyeOff,
  FileText,
  Lock,
  Plus,
  RefreshCw,
  Save,
  ServerCog,
  ShieldCheck,
  Trash2,
  Zap,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { useSaasSession } from '@/hooks/useSaasSession';
import { apiClient } from '@/services/apiClient';
import { saasService } from '@/services/saasService';
import type { TenantProviderSummary } from '@/types/saas';

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Request failed.';
}

function statusTone(status: string): 'success' | 'warning' | 'error' | 'neutral' {
  if (status === 'connected' || status === 'active' || status === 'healthy') return 'success';
  if (status === 'pending_validation') return 'warning';
  if (
    status === 'validation_failed' ||
    status === 'revoked' ||
    status === 'decrypt_failed'
  ) {
    return 'error';
  }
  return 'neutral';
}

export function ByokProvidersPage() {
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const orgId = activeOrg?.id ?? '';
  const slugInputRef = useRef<HTMLInputElement>(null);

  const [slug, setSlug] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [adapterType, setAdapterType] = useState<'ollama' | 'openai_compatible' | 'gemini_free'>(
    'openai_compatible',
  );
  const [baseUrl, setBaseUrl] = useState('');
  const [credential, setCredential] = useState('');
  const [showSecret, setShowSecret] = useState(false);
  const [allowedModelsCsv, setAllowedModelsCsv] = useState('');

  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const providersQuery = useQuery({
    queryKey: ['saas', 'byok-providers', orgId],
    queryFn: () => saasService.listOrgProviders(orgId),
    enabled: Boolean(orgId),
    retry: false,
  });

  const registryQuery = useQuery({
    queryKey: ['platform', 'providers'],
    queryFn: async () => {
      const { data } = await apiClient.get<{
        items: Array<{
          id: string;
          slug: string;
          display_name: string;
          provider_type: string;
          adapter_type: string;
          status: string;
          is_enabled: boolean;
          free_tier_eligible: boolean;
        }>;
      }>('/admin/providers');
      return data.items ?? [];
    },
    retry: false,
  });

  if (!user || !activeOrg) {
    return (
      <Card>
        <CardContent className="space-y-3 py-8 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Sign in to a SaaS organization account to manage tenant BYOK credentials and providers.
          </p>
          <Link to="/account">
            <Button size="sm">Go to Account Sign In</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const handleResetForm = () => {
    setSlug('');
    setDisplayName('');
    setAdapterType('openai_compatible');
    setBaseUrl('');
    setCredential('');
    setAllowedModelsCsv('');
    setFeedback(null);
    slugInputRef.current?.focus();
  };

  const handleSaveProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!slug.trim() || !displayName.trim()) {
      setFeedback({ tone: 'error', text: 'Provider Slug and Display Name are required.' });
      return;
    }
    setSaving(true);
    setFeedback(null);
    try {
      await saasService.upsertOrgProvider(orgId, {
        provider_slug: slug.trim(),
        display_name: displayName.trim(),
        adapter_type: adapterType,
        base_url: baseUrl.trim(),
        auth_required: Boolean(credential.trim()),
        credential: credential.trim() || undefined,
        allowed_models: allowedModelsCsv
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean),
        free_tier_eligible: true,
        requires_billing: false,
        is_enabled: true,
      });
      setCredential('');
      await queryClient.invalidateQueries({ queryKey: ['saas', 'byok-providers', orgId] });
      setFeedback({
        tone: 'success',
        text: `Provider "${displayName.trim()}" saved with AES-256-GCM encryption.`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setSaving(false);
    }
  };

  const handleValidate = async (providerId: string) => {
    setBusyId(providerId);
    setFeedback(null);
    try {
      const res = await saasService.validateOrgProvider(orgId, providerId);
      await queryClient.invalidateQueries({ queryKey: ['saas', 'byok-providers', orgId] });
      const isOk = res.validation_status === 'connected';
      setFeedback({
        tone: isOk ? 'success' : 'error',
        text: isOk
          ? `Validation succeeded (${res.validation_status}).`
          : `Validation failed: ${res.validation_status}`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const handleDiscover = async (providerId: string) => {
    setBusyId(providerId);
    setFeedback(null);
    try {
      const res = await saasService.discoverOrgProviderModels(orgId, providerId);
      await queryClient.invalidateQueries({ queryKey: ['saas', 'byok-providers', orgId] });
      setFeedback({
        tone: 'success',
        text: `Discovered ${res.discovered_models.length} model(s).`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleEnable = async (p: TenantProviderSummary) => {
    setBusyId(p.id);
    setFeedback(null);
    try {
      await saasService.updateOrgProvider(orgId, p.id, { is_enabled: !p.is_enabled });
      await queryClient.invalidateQueries({ queryKey: ['saas', 'byok-providers', orgId] });
      setFeedback({
        tone: 'success',
        text: `Provider "${p.display_name}" ${p.is_enabled ? 'disabled' : 'enabled'}.`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const handleRevoke = async (p: TenantProviderSummary) => {
    setBusyId(p.id);
    setFeedback(null);
    try {
      await saasService.deleteOrgProvider(orgId, p.id);
      await queryClient.invalidateQueries({ queryKey: ['saas', 'byok-providers', orgId] });
      setFeedback({ tone: 'success', text: `Provider "${p.display_name}" revoked.` });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const tenantProviders = providersQuery.data ?? [];
  const platformProviders = registryQuery.data ?? [];

  return (
    <div className="space-y-6 pb-6">
      {/* Page Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-100 text-emerald-700">
            <Box className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              Customer BYOK &amp; Tenant Provider Management
            </h1>
            <p className="mt-0.5 text-xs text-slate-500">
              Bring your own keys for supported providers and manage tenant-specific provider
              configurations with enterprise-grade security.
            </p>
          </div>
        </div>
        <div className="inline-flex items-center gap-2 self-start rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800 sm:self-auto">
          <ShieldCheck className="h-3.5 w-3.5 text-emerald-700" />
          Zero-Paid Policy Enforced ($0.00)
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

      {/* Tenant BYOK Provider Configuration */}
      <Card className="border-slate-200/90 shadow-xs">
        <CardContent className="p-5">
          <div className="flex items-start gap-2.5">
            <ShieldCheck className="mt-0.5 h-4 w-4 text-emerald-700" />
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                Tenant BYOK Provider Configuration
              </h2>
              <p className="text-xs text-slate-500">
                Configure your own provider credentials. Credentials are encrypted at rest and
                isolated per tenant.
              </p>
            </div>
          </div>

          <div className="mt-5 grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left Form */}
            <form onSubmit={handleSaveProvider} className="space-y-4 lg:col-span-8">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Provider Slug <span className="text-rose-600">*</span>
                  </label>
                  <input
                    ref={slugInputRef}
                    type="text"
                    value={slug}
                    onChange={(e) => setSlug(e.target.value)}
                    placeholder="e.g. ollama"
                    className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Display Name <span className="text-rose-600">*</span>
                  </label>
                  <input
                    type="text"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    placeholder="e.g. Local Ollama"
                    className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-700">Provider Type</label>
                  <select
                    value={adapterType}
                    onChange={(e) =>
                      setAdapterType(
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

                <div>
                  <label className="block text-xs font-medium text-slate-700">Base URL</label>
                  <input
                    type="url"
                    value={baseUrl}
                    onChange={(e) => setBaseUrl(e.target.value)}
                    placeholder="https://api.example.com"
                    className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-700">API Key</label>
                  <div className="relative mt-1">
                    <input
                      type={showSecret ? 'text' : 'password'}
                      value={credential}
                      onChange={(e) => setCredential(e.target.value)}
                      placeholder="••••••••••••"
                      className="h-9 w-full rounded-lg border border-slate-300 bg-white pr-8 pl-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                    />
                    <button
                      type="button"
                      onClick={() => setShowSecret((s) => !s)}
                      className="absolute inset-y-0 right-2 flex items-center text-slate-400 hover:text-slate-600"
                      title={showSecret ? 'Hide secret' : 'Show secret'}
                    >
                      {showSecret ? (
                        <EyeOff className="h-3.5 w-3.5" />
                      ) : (
                        <Eye className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-700">Allowed Models</label>
                  <input
                    type="text"
                    value={allowedModelsCsv}
                    onChange={(e) => setAllowedModelsCsv(e.target.value)}
                    placeholder="e.g. qwen2.5:0.5b"
                    className="mt-1 h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <Button type="button" size="sm" variant="outline" onClick={handleResetForm}>
                  <Plus className="mr-1.5 h-3.5 w-3.5" /> Add Provider
                </Button>
                <Button type="submit" size="sm" disabled={saving}>
                  <Save className="mr-1.5 h-3.5 w-3.5" />
                  {saving ? 'Saving...' : 'Save Provider'}
                </Button>
              </div>
            </form>

            {/* Right Security Info Panel */}
            <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/50 p-4 lg:col-span-4">
              <div className="flex items-start gap-3">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-100 text-emerald-700">
                  <Lock className="h-4 w-4" />
                </div>
                <div>
                  <h3 className="text-xs font-semibold text-slate-900">
                    Your Credentials Are Secure
                  </h3>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-600">
                    All BYOK credentials are encrypted with AES-256-GCM and isolated per tenant.
                  </p>
                </div>
              </div>
              <ul className="mt-3.5 space-y-2 text-xs text-slate-700">
                <li className="flex items-center gap-2">
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-700" />
                  <span>Encrypted at rest</span>
                </li>
                <li className="flex items-center gap-2">
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-700" />
                  <span>Tenant isolated</span>
                </li>
                <li className="flex items-center gap-2">
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-700" />
                  <span>Never exposed in logs</span>
                </li>
              </ul>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Lower 2-Column Grid */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Provider Integrations (Backend Registry) */}
        <Card className="border-slate-200/90 shadow-xs lg:col-span-6">
          <CardContent className="p-5">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-start gap-2.5">
                <ServerCog className="mt-0.5 h-4 w-4 text-emerald-700" />
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">Provider Integrations</h2>
                  <p className="text-xs text-slate-500">
                    Manage and configure available model providers.
                  </p>
                </div>
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={() => registryQuery.refetch()}
                disabled={registryQuery.isFetching}
              >
                <RefreshCw
                  className={`mr-1.5 h-3.5 w-3.5 ${registryQuery.isFetching ? 'animate-spin' : ''}`}
                />
                Refresh Status
              </Button>
            </div>

            <div className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">
              {registryQuery.isLoading ? (
                <div className="px-4 py-8 text-center text-xs text-slate-500">
                  Loading platform provider registry...
                </div>
              ) : registryQuery.isError ? (
                <div className="px-4 py-6 text-center">
                  <p className="text-xs font-semibold text-rose-800">
                    Unable to load platform provider registry
                  </p>
                  <p className="mt-1 text-[11px] text-rose-700">
                    {getErrorMessage(registryQuery.error)}
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    className="mt-2.5"
                    onClick={() => registryQuery.refetch()}
                  >
                    Retry
                  </Button>
                </div>
              ) : platformProviders.length === 0 ? (
                <div className="px-4 py-8 text-center text-xs text-slate-500">
                  No platform providers registered.
                </div>
              ) : (
                platformProviders.map((prov) => (
                  <div
                    key={prov.slug}
                    className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
                  >
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-slate-900">{prov.display_name}</p>
                      <p className="text-[11px] text-slate-500">
                        {prov.slug} · {prov.provider_type} ({prov.adapter_type})
                      </p>
                    </div>
                    <div className="flex items-center gap-3">
                      <Badge tone={prov.is_enabled ? 'success' : 'neutral'}>
                        {prov.is_enabled ? 'Enabled' : 'Disabled'}
                      </Badge>
                      <Badge tone={statusTone(prov.status)}>{prov.status}</Badge>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setSlug(prov.slug);
                          setDisplayName(prov.display_name);
                          setAdapterType(
                            prov.adapter_type === 'ollama'
                              ? 'ollama'
                              : prov.adapter_type === 'gemini_free'
                                ? 'gemini_free'
                                : 'openai_compatible',
                          );
                          slugInputRef.current?.focus();
                        }}
                      >
                        Configure →
                      </Button>
                    </div>
                  </div>
                ))
              )}
            </div>

            <p className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
              Only free and open-source providers are enabled as per the zero-paid policy.
            </p>
          </CardContent>
        </Card>

        {/* Right Column: BYOK Provider Details + Security & Usage Information */}
        <div className="space-y-6 lg:col-span-6">
          <Card className="border-slate-200/90 shadow-xs">
            <CardContent className="p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <FileText className="mt-0.5 h-4 w-4 text-emerald-700" />
                  <div>
                    <h2 className="text-sm font-semibold text-slate-900">BYOK Provider Details</h2>
                    <p className="text-xs text-slate-500">
                      View and manage your configured providers.
                    </p>
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => providersQuery.refetch()}
                  disabled={providersQuery.isFetching}
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${providersQuery.isFetching ? 'animate-spin' : ''}`}
                  />
                </Button>
              </div>

              <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-3.5 py-2.5">Provider</th>
                      <th className="px-3.5 py-2.5">Display Name</th>
                      <th className="px-3.5 py-2.5">Models</th>
                      <th className="px-3.5 py-2.5">Status</th>
                      <th className="px-3.5 py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {providersQuery.isLoading ? (
                      <tr>
                        <td colSpan={5} className="px-4 py-6 text-center text-xs text-slate-500">
                          Loading configured providers...
                        </td>
                      </tr>
                    ) : providersQuery.isError ? (
                      <tr>
                        <td colSpan={5} className="px-4 py-6 text-center text-xs text-rose-700">
                          {getErrorMessage(providersQuery.error)}
                        </td>
                      </tr>
                    ) : tenantProviders.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-4 py-8 text-center text-xs text-slate-500">
                          No tenant BYOK providers configured yet.
                        </td>
                      </tr>
                    ) : (
                      tenantProviders.map((p) => (
                        <tr key={p.id} className="hover:bg-slate-50/60">
                          <td className="px-3.5 py-2.5 font-mono text-slate-700">
                            {p.provider_slug}
                          </td>
                          <td className="px-3.5 py-2.5 font-medium text-slate-900">
                            {p.display_name}
                          </td>
                          <td className="px-3.5 py-2.5 text-slate-600">
                            {p.allowed_models?.length
                              ? p.allowed_models.join(', ')
                              : 'All discovered'}
                          </td>
                          <td className="px-3.5 py-2.5">
                            <Badge tone={statusTone(p.validation_status)}>
                              {p.validation_status}
                            </Badge>
                          </td>
                          <td className="px-3.5 py-2.5 text-right">
                            <div className="inline-flex items-center gap-1">
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busyId === p.id}
                                onClick={() => handleValidate(p.id)}
                                title="Validate connection"
                              >
                                <Activity className="h-3.5 w-3.5 text-emerald-700" />
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busyId === p.id}
                                onClick={() => handleDiscover(p.id)}
                                title="Discover models"
                              >
                                <RefreshCw className="h-3.5 w-3.5 text-slate-600" />
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busyId === p.id}
                                onClick={() => handleToggleEnable(p)}
                                title={p.is_enabled ? 'Disable' : 'Enable'}
                              >
                                <Ban className="h-3.5 w-3.5 text-amber-600" />
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busyId === p.id}
                                onClick={() => handleRevoke(p)}
                                title="Revoke provider"
                              >
                                <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                              </Button>
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>

          {/* Security & Usage Information */}
          <Card className="border-slate-200/90 shadow-xs">
            <CardContent className="p-5">
              <div className="flex items-start gap-2.5">
                <ShieldCheck className="mt-0.5 h-4 w-4 text-emerald-700" />
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">
                    Security &amp; Usage Information
                  </h2>
                  <p className="text-xs text-slate-500">
                    Your BYOK configurations are isolated per tenant and follow enterprise security
                    standards.
                  </p>
                </div>
              </div>

              <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                  <Lock className="h-4 w-4 shrink-0 text-emerald-700" />
                  <div>
                    <p className="text-xs font-semibold text-slate-900">Encrypted</p>
                    <p className="text-[11px] text-slate-500">(AES-256-GCM)</p>
                  </div>
                </div>
                <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                  <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-700" />
                  <div>
                    <p className="text-xs font-semibold text-slate-900">Tenant Isolated</p>
                    <p className="text-[11px] text-slate-500">Per-org vault</p>
                  </div>
                </div>
                <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                  <Zap className="h-4 w-4 shrink-0 text-emerald-700" />
                  <div>
                    <p className="text-xs font-semibold text-slate-900">Zero-Paid Policy</p>
                    <p className="text-[11px] text-slate-500">($0.00)</p>
                  </div>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
