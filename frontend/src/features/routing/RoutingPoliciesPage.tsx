import { useCallback, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import {
  Activity,
  AlertCircle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Copy,
  GitBranch,
  Layers,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Terminal,
  Trash2,
  X,
} from 'lucide-react';
import { Card, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, type TableColumn } from '@/components/ui/Table';
import { useRegisteredModels, useRegisteredProviders } from '@/hooks/useRegistryData';
import {
  createRoutingPolicy,
  deleteRoutingPolicy,
  fetchRoutingDiagnostics,
  fetchRoutingPolicies,
  simulateRoutingPolicy,
  updateRoutingPolicy,
} from '@/services/routingService';
import type {
  RoutingAuditEvent,
  RoutingPolicyItem,
  RoutingSimulateResponse,
  RoutingStrategy,
} from '@/types/routing';

type WorkspaceTab = 'overview' | 'editor' | 'fallback' | 'simulator' | 'diagnostics';

const STRATEGY_OPTIONS: Array<{
  id: RoutingStrategy;
  title: string;
  tag: string;
  description: string;
}> = [
  {
    id: 'priority',
    title: 'Priority Order',
    tag: 'Deterministic',
    description:
      'Routes strictly according to the configured provider priority list, failing over sequentially.',
  },
  {
    id: 'latency',
    title: 'Latency-Preferred',
    tag: 'Performance',
    description:
      'Prefers the lowest-latency eligible provider while respecting zero-paid policy constraints.',
  },
  {
    id: 'cost',
    title: 'Free Tier',
    tag: 'Zero-Cost',
    description:
      'Enforces zero-cost free-tier eligible providers first and blocks any billing-required routes.',
  },
  {
    id: 'zero_cost_local',
    title: 'Zero-Cost Local Preferred',
    tag: 'Local First',
    description:
      'Prioritizes local Ollama inference before falling back to eligible free-tier hosted providers.',
  },
];

function getErrMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    return (
      (err.response?.data as { error?: { message?: string }; detail?: string } | undefined)?.error
        ?.message ??
      (err.response?.data as { detail?: string } | undefined)?.detail ??
      err.message
    );
  }
  return 'Routing policy request failed.';
}

export function RoutingPoliciesPage() {
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('overview');
  const [items, setItems] = useState<RoutingPolicyItem[]>([]);
  const [defaultFallback, setDefaultFallback] = useState<string | null>(null);
  const [dbConnected, setDbConnected] = useState(true);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const providersQuery = useRegisteredProviders();
  const modelsQuery = useRegisteredModels({ include_deprecated: false });

  // Overview table filters & inspector
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'paused'>('all');
  const [inspectedPolicy, setInspectedPolicy] = useState<RoutingPolicyItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<RoutingPolicyItem | null>(null);

  // Policy Editor & Fallback Designer state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [modelPattern, setModelPattern] = useState('*');
  const [previewModel, setPreviewModel] = useState('qwen2.5:0.5b');
  const [strategy, setStrategy] = useState<RoutingStrategy>('priority');
  const [providerPriority, setProviderPriority] = useState<string[]>(['groq', 'ollama']);
  const [fallbackModels, setFallbackModels] = useState<string[]>(['qwen2.5:0.5b']);
  const [newFallbackModel, setNewFallbackModel] = useState('');
  const [isActive, setIsActive] = useState(true);
  const [saving, setSaving] = useState(false);

  // Simulator state
  const [simModel, setSimModel] = useState('qwen2.5:0.5b');
  const [simPolicyId, setSimPolicyId] = useState<string>('');
  const [simUnavailable, setSimUnavailable] = useState<string[]>([]);
  const [simLoading, setSimLoading] = useState(false);
  const [simResult, setSimResult] = useState<RoutingSimulateResponse | null>(null);

  // Diagnostics state
  const [auditEvents, setAuditEvents] = useState<RoutingAuditEvent[]>([]);
  const [diagLoading, setDiagLoading] = useState(false);

  const loadPolicies = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetchRoutingPolicies();
      setItems(res.items);
      setDefaultFallback(res.default_fallback_model);
      setDbConnected(res.database_connected);
    } catch (err) {
      setErrorMsg(getErrMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDiagnostics = useCallback(async () => {
    setDiagLoading(true);
    try {
      const res = await fetchRoutingDiagnostics();
      setAuditEvents(res.audit_events);
    } catch (err) {
      setErrorMsg(getErrMessage(err));
    } finally {
      setDiagLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPolicies();
  }, [loadPolicies]);

  useEffect(() => {
    if (activeTab === 'diagnostics') {
      void loadDiagnostics();
    }
  }, [activeTab, loadDiagnostics]);

  const registeredProviders = useMemo(() => {
    const raw = providersQuery.data?.items ?? [];
    if (raw.length > 0) return raw;
    return [
      {
        slug: 'groq',
        display_name: 'Groq Free Tier',
        requires_billing: false,
        free_tier_eligible: true,
        enabled: true,
        verification_status: 'verified',
      },
      {
        slug: 'ollama',
        display_name: 'Ollama (Local)',
        requires_billing: false,
        free_tier_eligible: true,
        enabled: true,
        verification_status: 'verified',
      },
    ];
  }, [providersQuery.data]);

  const eligibleProviders = useMemo(
    () =>
      registeredProviders.filter(
        (p) => !p.requires_billing && p.free_tier_eligible && p.slug !== 'huggingface',
      ),
    [registeredProviders],
  );

  const activePoliciesCount = useMemo(
    () => items.filter((p) => p.is_active).length,
    [items],
  );

  const filteredItems = useMemo(() => {
    return items.filter((item) => {
      if (statusFilter === 'active' && !item.is_active) return false;
      if (statusFilter === 'paused' && item.is_active) return false;
      if (!searchQuery.trim()) return true;
      const q = searchQuery.toLowerCase();
      return (
        item.name.toLowerCase().includes(q) ||
        item.model_pattern.toLowerCase().includes(q) ||
        item.strategy.toLowerCase().includes(q)
      );
    });
  }, [items, searchQuery, statusFilter]);

  const patternMatchesPreview = useMemo(() => {
    const pat = modelPattern.trim();
    const target = previewModel.trim();
    if (!pat || !target) return false;
    return pat === '*' || pat === target;
  }, [modelPattern, previewModel]);

  function resetForm() {
    setEditingId(null);
    setName('');
    setModelPattern('*');
    setStrategy('priority');
    setProviderPriority(['groq', 'ollama']);
    setFallbackModels([defaultFallback || 'qwen2.5:0.5b']);
    setIsActive(true);
    setErrorMsg(null);
  }

  function startEdit(policy: RoutingPolicyItem) {
    setEditingId(policy.id);
    setName(policy.name);
    setModelPattern(policy.model_pattern);
    setStrategy((policy.strategy as RoutingStrategy) || 'priority');
    setProviderPriority(policy.provider_priority.length ? policy.provider_priority : ['groq', 'ollama']);
    setFallbackModels(policy.fallback_models.length ? policy.fallback_models : ['qwen2.5:0.5b']);
    setIsActive(policy.is_active);
    setActiveTab('editor');
  }

  function duplicatePolicy(policy: RoutingPolicyItem) {
    setEditingId(null);
    setName(`${policy.name} (Copy)`);
    setModelPattern(policy.model_pattern);
    setStrategy((policy.strategy as RoutingStrategy) || 'priority');
    setProviderPriority([...policy.provider_priority]);
    setFallbackModels([...policy.fallback_models]);
    setIsActive(false);
    setActiveTab('editor');
  }

  function moveProvider(index: number, direction: -1 | 1) {
    const next = [...providerPriority];
    const target = index + direction;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]];
    setProviderPriority(next);
  }

  function addProviderToChain(slug: string) {
    if (!providerPriority.includes(slug)) {
      setProviderPriority([...providerPriority, slug]);
    }
  }

  function removeProviderFromChain(slug: string) {
    setProviderPriority(providerPriority.filter((p) => p !== slug));
  }

  function addFallbackModel() {
    const cleaned = newFallbackModel.trim();
    if (!cleaned || cleaned === '*' || fallbackModels.includes(cleaned)) return;
    setFallbackModels([...fallbackModels, cleaned]);
    setNewFallbackModel('');
  }

  function moveFallbackModel(index: number, direction: -1 | 1) {
    const next = [...fallbackModels];
    const target = index + direction;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]];
    setFallbackModels(next);
  }

  async function handleSavePolicy(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const payload = {
        name: name.trim(),
        model_pattern: modelPattern.trim(),
        strategy,
        provider_priority: providerPriority,
        fallback_models: fallbackModels,
        is_active: isActive,
      };
      if (editingId) {
        await updateRoutingPolicy(editingId, payload);
        setSuccessMsg(`Updated routing policy "${payload.name}".`);
      } else {
        await createRoutingPolicy(payload);
        setSuccessMsg(`Created routing policy "${payload.name}".`);
      }
      resetForm();
      await loadPolicies();
      setActiveTab('overview');
    } catch (err) {
      setErrorMsg(getErrMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleActive(policy: RoutingPolicyItem) {
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      await updateRoutingPolicy(policy.id, {
        name: policy.name,
        model_pattern: policy.model_pattern,
        strategy: (policy.strategy as RoutingStrategy) || 'priority',
        provider_priority: policy.provider_priority,
        fallback_models: policy.fallback_models,
        is_active: !policy.is_active,
      });
      setSuccessMsg(
        `Policy "${policy.name}" ${!policy.is_active ? 'activated' : 'paused'}.`,
      );
      await loadPolicies();
    } catch (err) {
      setErrorMsg(getErrMessage(err));
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      await deleteRoutingPolicy(deleteTarget.id);
      setSuccessMsg(`Deleted routing policy "${deleteTarget.name}".`);
      setDeleteTarget(null);
      if (inspectedPolicy?.id === deleteTarget.id) {
        setInspectedPolicy(null);
      }
      await loadPolicies();
    } catch (err) {
      setErrorMsg(getErrMessage(err));
    }
  }

  async function handleRunSimulation(e: React.FormEvent) {
    e.preventDefault();
    setSimLoading(true);
    setErrorMsg(null);
    try {
      const res = await simulateRoutingPolicy({
        model: simModel.trim(),
        policy_id: simPolicyId || null,
        simulate_unavailable_providers: simUnavailable,
      });
      setSimResult(res);
    } catch (err) {
      setErrorMsg(getErrMessage(err));
    } finally {
      setSimLoading(false);
    }
  }

  const columns: TableColumn<RoutingPolicyItem>[] = [
    {
      key: 'name',
      header: 'Policy Name',
      render: (row) => (
        <button
          type="button"
          onClick={() => setInspectedPolicy(row)}
          className="text-left font-medium text-[#172B26] hover:text-[#16835D] hover:underline"
        >
          {row.name}
        </button>
      ),
    },
    {
      key: 'model_pattern',
      header: 'Model Pattern',
      render: (row) => (
        <code className="rounded bg-[#F3F6F4] px-2 py-0.5 text-xs text-[#172B26]">
          {row.model_pattern}
        </code>
      ),
    },
    {
      key: 'strategy',
      header: 'Strategy',
      render: (row) => (
        <Badge tone="neutral">
          {STRATEGY_OPTIONS.find((s) => s.id === row.strategy)?.title ?? row.strategy}
        </Badge>
      ),
    },
    {
      key: 'provider_priority',
      header: 'Provider Priority',
      render: (row) => (
        <span className="text-xs text-[#4B5853]">
          {row.provider_priority.join(' → ') || 'None'}
        </span>
      ),
    },
    {
      key: 'fallback_models',
      header: 'Fallback Chain',
      render: (row) => (
        <span className="text-xs text-[#4B5853]">
          {row.fallback_models.join(' → ') || 'Env default'}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (row) => (
        <Badge tone={row.is_active ? 'success' : 'warning'}>
          {row.is_active ? 'Active' : 'Paused'}
        </Badge>
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      render: (row) => (
        <div className="flex items-center gap-1">
          <Button
            size="sm"
            variant="ghost"
            onClick={() => startEdit(row)}
            title="Edit policy"
          >
            Edit
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => duplicatePolicy(row)}
            title="Duplicate policy"
          >
            <Copy className="h-3.5 w-3.5" />
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => void handleToggleActive(row)}
            title={row.is_active ? 'Pause policy' : 'Activate policy'}
          >
            {row.is_active ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setDeleteTarget(row)}
            title="Delete policy"
          >
            <Trash2 className="h-3.5 w-3.5 text-red-600" />
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 border-b border-[#E5EBE7] pb-5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#172B26]">
            Routing &amp; Fallback
          </h1>
          <p className="mt-1 text-sm text-[#68756F]">
            Control how AI requests are routed across eligible providers, configure fallback
            strategies, and manage routing reliability.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setActiveTab('simulator')}
          >
            <Terminal className="mr-1.5 h-4 w-4" />
            Test Routing
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setActiveTab('diagnostics')}
          >
            <Activity className="mr-1.5 h-4 w-4" />
            View Diagnostics
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={() => {
              resetForm();
              setActiveTab('editor');
            }}
          >
            <Plus className="mr-1.5 h-4 w-4" />
            Create Routing Policy
          </Button>
        </div>
      </div>

      {/* System Configuration Summary */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded-lg border border-[#E5EBE7] bg-white px-4 py-3">
          <div className="text-xs font-medium text-[#68756F]">Routing Mode</div>
          <div className="mt-1 flex items-center gap-2 text-sm font-semibold text-[#172B26]">
            <ShieldCheck className="h-4 w-4 text-[#16835D]" />
            Zero-Paid Enforced
          </div>
        </div>
        <div className="rounded-lg border border-[#E5EBE7] bg-white px-4 py-3">
          <div className="text-xs font-medium text-[#68756F]">Active Custom Policies</div>
          <div className="mt-1 text-sm font-semibold text-[#172B26]">
            {activePoliciesCount} of {items.length} saved
          </div>
        </div>
        <div className="rounded-lg border border-[#E5EBE7] bg-white px-4 py-3">
          <div className="text-xs font-medium text-[#68756F]">Default Fallback Model</div>
          <div className="mt-1 font-mono text-sm font-semibold text-[#172B26]">
            {defaultFallback || 'qwen2.5:0.5b'}
          </div>
        </div>
        <div className="rounded-lg border border-[#E5EBE7] bg-white px-4 py-3">
          <div className="text-xs font-medium text-[#68756F]">Eligible Free Providers</div>
          <div className="mt-1 text-sm font-semibold text-[#172B26]">
            {eligibleProviders.map((p) => p.slug).join(', ') || 'groq, ollama'}
          </div>
        </div>
        <div className="rounded-lg border border-[#E5EBE7] bg-white px-4 py-3">
          <div className="text-xs font-medium text-[#68756F]">Environment Fallback</div>
          <div className="mt-1 flex items-center justify-between">
            <Badge tone={dbConnected ? 'success' : 'warning'}>
              {items.length === 0 ? 'Active (Default)' : 'Standby'}
            </Badge>
            <button
              type="button"
              onClick={() => void loadPolicies()}
              className="text-xs text-[#68756F] hover:text-[#172B26]"
              title="Refresh routing policies"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Feedback Banners */}
      {errorMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}
      {successMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-[#CBE6D6] bg-[#EAF5EF] px-4 py-3 text-sm text-[#105D45]">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{successMsg}</span>
        </div>
      )}

      {/* Workspace Navigation Tabs */}
      <div className="flex flex-wrap gap-1 border-b border-[#E5EBE7]">
        {[
          { id: 'overview', label: 'Routing Overview', icon: Layers },
          { id: 'editor', label: editingId ? 'Edit Policy' : 'Policy Editor', icon: Sliders },
          { id: 'fallback', label: 'Fallback Chain Designer', icon: GitBranch },
          { id: 'simulator', label: 'Routing Simulator', icon: Terminal },
          { id: 'diagnostics', label: 'Routing Diagnostics', icon: Activity },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id as WorkspaceTab)}
              className={`flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
                active
                  ? 'border-[#16835D] text-[#16835D]'
                  : 'border-transparent text-[#68756F] hover:text-[#172B26]'
              }`}
            >
              <Icon className="h-4 w-4" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* 1. ROUTING OVERVIEW */}
      {activeTab === 'overview' && (
        <div className="space-y-4">
          <Card>
            <div className="border-b border-[#E5EBE7] px-5 py-4">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <h2 className="text-base font-semibold text-[#172B26]">
                    Persisted Routing Policies
                  </h2>
                  <p className="text-xs text-[#68756F]">
                    PostgreSQL-persisted policies evaluated in deterministic order (exact match
                    before wildcard).
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <div className="relative">
                    <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[#68756F]" />
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      placeholder="Search policies..."
                      className="rounded-md border border-[#E5EBE7] bg-white py-1.5 pl-8 pr-3 text-xs text-[#172B26] focus:border-[#16835D] focus:outline-none"
                    />
                  </div>
                  <select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value as 'all' | 'active' | 'paused')}
                    className="rounded-md border border-[#E5EBE7] bg-white px-2.5 py-1.5 text-xs text-[#172B26] focus:border-[#16835D] focus:outline-none"
                  >
                    <option value="all">All Status</option>
                    <option value="active">Active</option>
                    <option value="paused">Paused</option>
                  </select>
                </div>
              </div>
            </div>
            <CardContent>
              {loading ? (
                <div className="space-y-2">
                  <Skeleton className="h-10 w-full" />
                  <Skeleton className="h-10 w-full" />
                </div>
              ) : items.length === 0 ? (
                <div className="rounded-lg border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-6 text-center">
                  <GitBranch className="mx-auto h-6 w-6 text-[#68756F]" />
                  <p className="mt-2 text-sm font-medium text-[#172B26]">
                    No custom routing policies stored yet. Environment fallback routes are active.
                  </p>
                  <p className="mt-1 text-xs text-[#68756F]">
                    Default fallback model <code className="font-mono">{defaultFallback || 'qwen2.5:0.5b'}</code>{' '}
                    is active for unmatched requests.
                  </p>
                  <Button
                    variant="primary"
                    size="sm"
                    className="mt-4"
                    onClick={() => {
                      resetForm();
                      setActiveTab('editor');
                    }}
                  >
                    <Plus className="mr-1.5 h-4 w-4" />
                    Create Routing Policy
                  </Button>
                </div>
              ) : (
                <Table
                  columns={columns}
                  data={filteredItems}
                  rowKey={(row) => row.id}
                />
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* 2. POLICY EDITOR */}
      {activeTab === 'editor' && (
        <form onSubmit={handleSavePolicy} className="space-y-6">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            {/* Left: Policy Information & Model Pattern */}
            <Card className="lg:col-span-2">
              <div className="border-b border-[#E5EBE7] px-5 py-4">
                <h2 className="text-base font-semibold text-[#172B26]">
                  {editingId ? 'Edit Routing Policy' : 'Create Routing Policy'}
                </h2>
              </div>
              <CardContent className="space-y-5">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-medium text-[#172B26]">
                      Policy Name
                    </label>
                    <input
                      type="text"
                      required
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="e.g. Zero-Cost Local First"
                      className="mt-1 w-full rounded-md border border-[#E5EBE7] px-3 py-2 text-sm text-[#172B26] focus:border-[#16835D] focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-[#172B26]">
                      Model Pattern (exact ID or <code className="font-mono">*</code>)
                    </label>
                    <input
                      type="text"
                      required
                      value={modelPattern}
                      onChange={(e) => setModelPattern(e.target.value)}
                      placeholder="* or qwen2.5:0.5b"
                      className="mt-1 w-full rounded-md border border-[#E5EBE7] px-3 py-2 font-mono text-sm text-[#172B26] focus:border-[#16835D] focus:outline-none"
                    />
                  </div>
                </div>

                {/* Live Model Pattern Matching Preview */}
                <div className="rounded-md border border-[#E5EBE7] bg-[#F8FAF9] p-3">
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                    <span className="text-xs font-medium text-[#68756F]">
                      Pattern Matching Preview
                    </span>
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={previewModel}
                        onChange={(e) => setPreviewModel(e.target.value)}
                        placeholder="Test model ID..."
                        className="rounded border border-[#E5EBE7] bg-white px-2.5 py-1 font-mono text-xs text-[#172B26]"
                      />
                      <Badge tone={patternMatchesPreview ? 'success' : 'neutral'}>
                        {patternMatchesPreview ? 'Matches' : 'Does Not Match'}
                      </Badge>
                    </div>
                  </div>
                </div>

                {/* 4 Visually Distinct Strategy Options */}
                <div>
                  <label className="mb-2 block text-xs font-medium text-[#172B26]">
                    Routing Strategy
                  </label>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {STRATEGY_OPTIONS.map((opt) => {
                      const selected = strategy === opt.id;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => setStrategy(opt.id)}
                          className={`rounded-lg border p-3.5 text-left transition-all ${
                            selected
                              ? 'border-[#16835D] bg-[#EAF5EF]/60 ring-1 ring-[#16835D]'
                              : 'border-[#E5EBE7] bg-white hover:border-[#C5D2CA]'
                          }`}
                        >
                          <div className="flex items-center justify-between">
                            <span className="text-sm font-semibold text-[#172B26]">
                              {opt.title}
                            </span>
                            <Badge tone={selected ? 'success' : 'neutral'}>{opt.tag}</Badge>
                          </div>
                          <p className="mt-1.5 text-xs text-[#68756F]">{opt.description}</p>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <input
                    id="policy-active"
                    type="checkbox"
                    checked={isActive}
                    onChange={(e) => setIsActive(e.target.checked)}
                    className="h-4 w-4 rounded border-[#E5EBE7] text-[#16835D]"
                  />
                  <label htmlFor="policy-active" className="text-sm text-[#172B26]">
                    Activate policy immediately upon save
                  </label>
                </div>
              </CardContent>
            </Card>

            {/* Right: Interactive Provider Priority Ordering */}
            <Card>
              <div className="border-b border-[#E5EBE7] px-5 py-4">
                <h2 className="text-base font-semibold text-[#172B26]">Provider Priority</h2>
                <p className="text-xs text-[#68756F]">
                  Order eligible zero-paid providers. Billing-required providers are blocked.
                </p>
              </div>
              <CardContent className="space-y-3">
                {providerPriority.map((slug, idx) => (
                  <div
                    key={slug}
                    className="flex items-center justify-between rounded-md border border-[#E5EBE7] bg-white px-3 py-2"
                  >
                    <div className="flex items-center gap-2">
                      <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#EAF5EF] text-xs font-semibold text-[#16835D]">
                        {idx + 1}
                      </span>
                      <span className="font-mono text-sm font-medium text-[#172B26]">{slug}</span>
                    </div>
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        disabled={idx === 0}
                        onClick={() => moveProvider(idx, -1)}
                        className="rounded p-1 text-[#68756F] hover:bg-[#F3F6F4] disabled:opacity-30"
                        title="Move up"
                      >
                        <ArrowUp className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        disabled={idx === providerPriority.length - 1}
                        onClick={() => moveProvider(idx, 1)}
                        className="rounded p-1 text-[#68756F] hover:bg-[#F3F6F4] disabled:opacity-30"
                        title="Move down"
                      >
                        <ArrowDown className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => removeProviderFromChain(slug)}
                        className="rounded p-1 text-red-600 hover:bg-red-50"
                        title="Remove provider"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}

                <div className="pt-2">
                  <div className="text-xs font-medium text-[#68756F]">Add Eligible Provider</div>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {eligibleProviders
                      .filter((p) => !providerPriority.includes(p.slug))
                      .map((p) => (
                        <Button
                          key={p.slug}
                          type="button"
                          size="sm"
                          variant="secondary"
                          onClick={() => addProviderToChain(p.slug)}
                        >
                          <Plus className="mr-1 h-3 w-3" />
                          {p.slug}
                        </Button>
                      ))}
                  </div>
                </div>

                <div className="rounded-md border border-[#E5EBE7] bg-[#F8FAF9] p-2.5 text-xs text-[#68756F]">
                  <ShieldAlert className="mb-1 inline h-3.5 w-3.5 text-[#16835D]" /> Zero-Paid
                  Policy enforced: <code className="font-mono">huggingface</code> and paid
                  providers cannot enter the chain.
                </div>

                <div className="flex justify-end gap-2 pt-3">
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      resetForm();
                      setActiveTab('overview');
                    }}
                  >
                    Cancel
                  </Button>
                  <Button type="submit" variant="primary" size="sm" disabled={saving}>
                    {saving ? 'Saving...' : editingId ? 'Save Changes' : 'Save Policy'}
                  </Button>
                </div>
              </CardContent>
            </Card>
          </div>
        </form>
      )}

      {/* 3. FALLBACK CHAIN DESIGNER */}
      {activeTab === 'fallback' && (
        <Card>
          <div className="border-b border-[#E5EBE7] px-5 py-4">
            <h2 className="text-base font-semibold text-[#172B26]">Fallback Chain Designer</h2>
            <p className="text-xs text-[#68756F]">
              Configure the sequential execution path from primary provider through eligible
              fallback models.
            </p>
          </div>
          <CardContent className="space-y-4">
            <div className="flex flex-col items-stretch gap-3 md:flex-row md:items-center">
              <div className="flex-1 rounded-lg border border-[#16835D] bg-[#EAF5EF]/50 p-4">
                <div className="text-xs font-semibold uppercase tracking-wide text-[#16835D]">
                  1. Primary Provider
                </div>
                <div className="mt-1 font-mono text-sm font-semibold text-[#172B26]">
                  {providerPriority[0] ?? 'groq'}
                </div>
                <div className="mt-1 text-xs text-[#68756F]">
                  Target pattern: <code className="font-mono">{modelPattern}</code>
                </div>
              </div>

              <div className="text-center text-xs font-medium text-[#68756F]">
                ↓ On Timeout / 429 / 5xx →
              </div>

              <div className="flex-1 rounded-lg border border-[#E5EBE7] bg-white p-4">
                <div className="text-xs font-semibold uppercase tracking-wide text-[#68756F]">
                  2. Fallback Models ({fallbackModels.length})
                </div>
                <div className="mt-2 space-y-2">
                  {fallbackModels.map((m, idx) => (
                    <div
                      key={m}
                      className="flex items-center justify-between rounded border border-[#E5EBE7] bg-[#F8FAF9] px-2.5 py-1.5"
                    >
                      <span className="font-mono text-xs text-[#172B26]">
                        {idx + 1}. {m}
                      </span>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => moveFallbackModel(idx, -1)}
                          className="p-0.5 text-[#68756F] hover:text-[#172B26]"
                        >
                          <ArrowUp className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => moveFallbackModel(idx, 1)}
                          className="p-0.5 text-[#68756F] hover:text-[#172B26]"
                        >
                          <ArrowDown className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setFallbackModels(fallbackModels.filter((item) => item !== m))
                          }
                          className="p-0.5 text-red-600"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="text-center text-xs font-medium text-[#68756F]">
                ↓ If All Fail →
              </div>

              <div className="flex-1 rounded-lg border border-red-200 bg-red-50/60 p-4">
                <div className="text-xs font-semibold uppercase tracking-wide text-red-700">
                  3. Final Outcome
                </div>
                <div className="mt-1 text-sm font-semibold text-red-900">
                  Gateway 503 / ProviderUnavailableError
                </div>
                <div className="mt-1 text-xs text-red-700">
                  Never fabricates responses or falls back to paid providers.
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 border-t border-[#E5EBE7] pt-4">
              <input
                type="text"
                value={newFallbackModel}
                onChange={(e) => setNewFallbackModel(e.target.value)}
                placeholder="Add fallback model (e.g. qwen2.5:0.5b)"
                list="registered-models-list"
                className="w-72 rounded-md border border-[#E5EBE7] px-3 py-1.5 font-mono text-xs text-[#172B26]"
              />
              <datalist id="registered-models-list">
                {(modelsQuery.data?.items ?? []).map((m) => (
                  <option key={m.model_id} value={m.model_id} />
                ))}
              </datalist>
              <Button type="button" size="sm" variant="secondary" onClick={addFallbackModel}>
                <Plus className="mr-1 h-3.5 w-3.5" />
                Add Fallback Model
              </Button>
              <Button
                type="button"
                size="sm"
                variant="primary"
                onClick={() => setActiveTab('editor')}
              >
                Continue in Policy Editor
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* 4. ROUTING SIMULATOR */}
      {activeTab === 'simulator' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <Card>
            <div className="border-b border-[#E5EBE7] px-5 py-4">
              <h2 className="text-base font-semibold text-[#172B26]">Routing Simulator</h2>
              <p className="text-xs text-[#68756F]">
                Safely evaluate policy matching without executing live provider requests.
              </p>
            </div>
            <CardContent>
              <form onSubmit={handleRunSimulation} className="space-y-4">
                <div>
                  <label className="block text-xs font-medium text-[#172B26]">
                    Requested Model
                  </label>
                  <input
                    type="text"
                    required
                    value={simModel}
                    onChange={(e) => setSimModel(e.target.value)}
                    className="mt-1 w-full rounded-md border border-[#E5EBE7] px-3 py-2 font-mono text-sm text-[#172B26]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#172B26]">
                    Policy Override (optional)
                  </label>
                  <select
                    value={simPolicyId}
                    onChange={(e) => setSimPolicyId(e.target.value)}
                    className="mt-1 w-full rounded-md border border-[#E5EBE7] px-3 py-2 text-sm text-[#172B26]"
                  >
                    <option value="">Automatic (Gateway Evaluation Order)</option>
                    {items.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.model_pattern})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#172B26]">
                    Simulate Unavailable Providers
                  </label>
                  <div className="mt-1.5 flex flex-wrap gap-2">
                    {['groq', 'ollama'].map((slug) => {
                      const checked = simUnavailable.includes(slug);
                      return (
                        <label
                          key={slug}
                          className="flex cursor-pointer items-center gap-1.5 rounded border border-[#E5EBE7] px-2.5 py-1 text-xs"
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) =>
                              setSimUnavailable(
                                e.target.checked
                                  ? [...simUnavailable, slug]
                                  : simUnavailable.filter((s) => s !== slug),
                              )
                            }
                          />
                          <span className="font-mono">{slug}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
                <Button type="submit" variant="primary" size="sm" disabled={simLoading}>
                  {simLoading ? 'Evaluating...' : 'Evaluate Routing'}
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card className="lg:col-span-2">
            <div className="border-b border-[#E5EBE7] px-5 py-4">
              <div className="flex items-center justify-between">
                <h2 className="text-base font-semibold text-[#172B26]">
                  Routing Decision Trace
                </h2>
                <Badge tone="neutral">Simulation Only (No Live Call)</Badge>
              </div>
            </div>
            <CardContent>
              {!simResult ? (
                <div className="rounded-lg border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-6 text-center text-xs text-[#68756F]">
                  Run an evaluation to inspect policy matching, provider eligibility checks, and
                  fallback resolution.
                </div>
              ) : (
                <div className="space-y-4 text-sm">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="rounded-md border border-[#E5EBE7] p-3">
                      <div className="text-xs text-[#68756F]">Matching Policy</div>
                      <div className="mt-0.5 font-semibold text-[#172B26]">
                        {simResult.matching_policy_name ?? 'Environment Fallback'}
                      </div>
                      <div className="mt-1 text-xs text-[#68756F]">
                        {simResult.policy_selection_reason}
                      </div>
                    </div>
                    <div className="rounded-md border border-[#E5EBE7] p-3">
                      <div className="text-xs text-[#68756F]">Final Route</div>
                      <div className="mt-0.5 font-mono font-semibold text-[#172B26]">
                        {simResult.final_route?.provider
                          ? `${simResult.final_route.provider} / ${simResult.final_route.model}`
                          : 'No eligible provider available'}
                      </div>
                      <div className="mt-1 text-xs text-[#68756F]">
                        Strategy: {simResult.selected_strategy}
                      </div>
                    </div>
                  </div>

                  <div>
                    <div className="mb-1.5 text-xs font-semibold text-[#172B26]">
                      Provider Eligibility Checks
                    </div>
                    <div className="space-y-1.5">
                      {simResult.provider_checks.map((chk) => (
                        <div
                          key={chk.provider}
                          className="flex items-center justify-between rounded border border-[#E5EBE7] px-3 py-2 text-xs"
                        >
                          <span className="font-mono font-medium text-[#172B26]">
                            {chk.provider}
                          </span>
                          <div className="flex items-center gap-2">
                            <span className="text-[#68756F]">{chk.reason}</span>
                            <Badge tone={chk.eligible ? 'success' : 'error'}>
                              {chk.eligible ? 'Eligible' : 'Excluded'}
                            </Badge>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* 5. ROUTING DIAGNOSTICS */}
      {activeTab === 'diagnostics' && (
        <Card>
          <div className="border-b border-[#E5EBE7] px-5 py-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold text-[#172B26]">
                  Routing Policy Audit &amp; Diagnostics
                </h2>
                <p className="text-xs text-[#68756F]">
                  Real persisted administrative audit events from PostgreSQL.
                </p>
              </div>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => void loadDiagnostics()}
                disabled={diagLoading}
              >
                <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
                Refresh
              </Button>
            </div>
          </div>
          <CardContent>
            {diagLoading ? (
              <Skeleton className="h-24 w-full" />
            ) : auditEvents.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-6 text-center text-xs text-[#68756F]">
                No routing policy audit events recorded yet.
              </div>
            ) : (
              <div className="space-y-2">
                {auditEvents.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex flex-col justify-between gap-1 rounded-md border border-[#E5EBE7] px-3 py-2 text-xs sm:flex-row sm:items-center"
                  >
                    <div>
                      <span className="font-semibold text-[#172B26]">{ev.action}</span>{' '}
                      <span className="text-[#68756F]">— {ev.detail}</span>
                    </div>
                    <div className="text-[#68756F]">
                      {ev.actor} • {ev.created_at ? new Date(ev.created_at).toLocaleString() : ''}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Policy Detail Inspector Modal */}
      {inspectedPolicy && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
          <div className="w-full max-w-lg rounded-lg border border-[#E5EBE7] bg-white p-5 shadow-lg">
            <div className="flex items-center justify-between border-b border-[#E5EBE7] pb-3">
              <h3 className="text-base font-semibold text-[#172B26]">{inspectedPolicy.name}</h3>
              <button
                type="button"
                onClick={() => setInspectedPolicy(null)}
                className="text-[#68756F] hover:text-[#172B26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="mt-4 space-y-2 text-xs text-[#172B26]">
              <div>
                <span className="font-medium text-[#68756F]">Model Pattern:</span>{' '}
                <code className="font-mono">{inspectedPolicy.model_pattern}</code>
              </div>
              <div>
                <span className="font-medium text-[#68756F]">Strategy:</span>{' '}
                {inspectedPolicy.strategy}
              </div>
              <div>
                <span className="font-medium text-[#68756F]">Provider Priority:</span>{' '}
                {inspectedPolicy.provider_priority.join(' → ')}
              </div>
              <div>
                <span className="font-medium text-[#68756F]">Fallback Models:</span>{' '}
                {inspectedPolicy.fallback_models.join(' → ') || 'None'}
              </div>
              <div>
                <span className="font-medium text-[#68756F]">Created By:</span>{' '}
                {inspectedPolicy.created_by}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Delete Confirmation Dialog */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
          <div className="w-full max-w-md rounded-lg border border-[#E5EBE7] bg-white p-5 shadow-lg">
            <h3 className="text-base font-semibold text-[#172B26]">Delete Routing Policy</h3>
            <p className="mt-2 text-sm text-[#68756F]">
              Are you sure you want to delete <strong>{deleteTarget.name}</strong>? This action
              is audited and cannot be undone.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <Button size="sm" variant="secondary" onClick={() => setDeleteTarget(null)}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" onClick={() => void handleConfirmDelete()}>
                Delete Policy
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
