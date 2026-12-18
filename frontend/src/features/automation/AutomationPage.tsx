import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link } from 'react-router-dom';
import {
  ArrowLeft,
  CheckCircle2,
  History,
  Layers,
  Play,
  Plus,
  Save,
  Search,
  ShieldCheck,
  Trash2,
  Workflow,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { useSaasSession } from '@/hooks/useSaasSession';
import { apiClient } from '@/services/apiClient';

interface WorkflowNode {
  id: string;
  type: 'trigger' | 'condition' | 'action' | string;
  node_key: string;
  label: string;
  description: string;
  x: number;
  y: number;
  config: Record<string, unknown>;
}

interface WorkflowEdge {
  id: string;
  source: string;
  target: string;
  label: string;
}

interface WorkflowItem {
  id: string;
  organization_id: string;
  name: string;
  description: string;
  trigger_type: string;
  status: string;
  version: number;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  last_execution_at: string | null;
  updated_at: string;
}

interface WorkflowTemplate {
  id: string;
  name: string;
  category: string;
  purpose: string;
  trigger_type: string;
  difficulty: string;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

interface WorkflowExecution {
  id: string;
  workflow_id: string;
  workflow_name: string;
  trigger: string;
  status: string;
  dry_run: boolean;
  duration_ms: number;
  started_at: string;
  steps: Array<{
    step_index: number;
    node_id: string;
    node_label: string;
    node_type: string;
    status: string;
    output: Record<string, unknown>;
    timestamp: string;
  }>;
}

const NODE_LIBRARY: Array<{
  category: string;
  type: 'trigger' | 'condition' | 'action';
  node_key: string;
  label: string;
  description: string;
  defaultConfig: Record<string, unknown>;
}> = [
  {
    category: 'TRIGGERS',
    type: 'trigger',
    node_key: 'gateway_request',
    label: 'Gateway Request Received',
    description: 'Fires on incoming /v1/chat/completions',
    defaultConfig: { model: 'qwen2.5:0.5b' },
  },
  {
    category: 'TRIGGERS',
    type: 'trigger',
    node_key: 'provider_unavailable',
    label: 'Provider Unavailable',
    description: 'Fires when primary provider fails',
    defaultConfig: { provider_slug: 'groq', timeout_ms: 5000 },
  },
  {
    category: 'TRIGGERS',
    type: 'trigger',
    node_key: 'usage_threshold',
    label: 'Usage Threshold Crossed',
    description: 'Fires when workspace quota exceeds %',
    defaultConfig: { metric: 'monthly_requests', threshold_pct: 80 },
  },
  {
    category: 'TRIGGERS',
    type: 'trigger',
    node_key: 'scheduled',
    label: 'Scheduled Trigger',
    description: 'Runs on a recurring interval',
    defaultConfig: { interval_minutes: 60 },
  },
  {
    category: 'CONDITIONS',
    type: 'condition',
    node_key: 'provider_availability',
    label: 'Provider Availability',
    description: 'Checks if target provider is healthy',
    defaultConfig: { provider_slug: 'ollama' },
  },
  {
    category: 'CONDITIONS',
    type: 'condition',
    node_key: 'model_match',
    label: 'Model Match',
    description: 'Matches requested model identifier',
    defaultConfig: { model: 'qwen2.5:0.5b' },
  },
  {
    category: 'ACTIONS',
    type: 'action',
    node_key: 'route_fallback',
    label: 'Route to Configured Fallback',
    description: 'Routes to local Ollama or free tier',
    defaultConfig: { fallback_provider: 'ollama', model: 'qwen2.5:0.5b' },
  },
  {
    category: 'ACTIONS',
    type: 'action',
    node_key: 'record_event',
    label: 'Record Operational Event',
    description: 'Writes event to organization audit log',
    defaultConfig: { severity: 'info' },
  },
];

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const detail = (err.response?.data as { detail?: string } | undefined)?.detail;
    if (detail) return detail;
  }
  return err instanceof Error ? err.message : 'Request failed.';
}

export function AutomationPage() {
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const orgId = activeOrg?.id ?? '';

  const [view, setView] = useState<'list' | 'builder' | 'templates' | 'history'>('list');
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');

  const [activeWf, setActiveWf] = useState<WorkflowItem | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [libSearch, setLibSearch] = useState('');
  const [zoom, setZoom] = useState(1);
  const [draggingNodeId, setDraggingNodeId] = useState<string | null>(null);
  const [validationErrors, setValidationErrors] = useState<
    Array<{ node_id: string; node_name: string; message: string; suggestion: string }>
  >([]);
  const [lastTestRun, setLastTestRun] = useState<WorkflowExecution | null>(null);
  const [selectedExecution, setSelectedExecution] = useState<WorkflowExecution | null>(null);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const workflowsQuery = useQuery({
    queryKey: ['saas', 'workflows', orgId],
    queryFn: async () => {
      const { data } = await apiClient.get<{ items: WorkflowItem[] }>(
        `/saas/orgs/${orgId}/workflows`,
      );
      return data.items;
    },
    enabled: Boolean(orgId),
  });

  const templatesQuery = useQuery({
    queryKey: ['saas', 'workflow-templates', orgId],
    queryFn: async () => {
      const { data } = await apiClient.get<{ items: WorkflowTemplate[] }>(
        `/saas/orgs/${orgId}/workflows/templates`,
      );
      return data.items;
    },
    enabled: Boolean(orgId),
  });

  const executionsQuery = useQuery({
    queryKey: ['saas', 'workflow-executions', orgId],
    queryFn: async () => {
      const { data } = await apiClient.get<{ items: WorkflowExecution[] }>(
        `/saas/orgs/${orgId}/workflows/executions`,
      );
      return data.items;
    },
    enabled: Boolean(orgId),
  });

  const workflows = workflowsQuery.data ?? [];
  const templates = templatesQuery.data ?? [];
  const executions = executionsQuery.data ?? [];

  const filteredWorkflows = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return workflows.filter((wf) => {
      if (statusFilter !== 'all' && wf.status !== statusFilter) return false;
      if (!q) return true;
      return (
        wf.name.toLowerCase().includes(q) ||
        wf.description.toLowerCase().includes(q) ||
        wf.trigger_type.toLowerCase().includes(q)
      );
    });
  }, [workflows, searchTerm, statusFilter]);

  const filteredLibrary = useMemo(() => {
    const q = libSearch.trim().toLowerCase();
    if (!q) return NODE_LIBRARY;
    return NODE_LIBRARY.filter(
      (n) => n.label.toLowerCase().includes(q) || n.category.toLowerCase().includes(q),
    );
  }, [libSearch]);

  if (!user || !activeOrg) {
    return (
      <Card>
        <CardContent className="space-y-3 py-8 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Sign in to an organization account to design and orchestrate automated workflows.
          </p>
          <Link to="/account">
            <Button size="sm">Go to Account Sign In</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const refreshAll = async () => {
    await queryClient.invalidateQueries({ queryKey: ['saas', 'workflows', orgId] });
    await queryClient.invalidateQueries({ queryKey: ['saas', 'workflow-executions', orgId] });
  };

  const handleCreateBlank = async () => {
    setBusy(true);
    setFeedback(null);
    try {
      const { data } = await apiClient.post<WorkflowItem>(`/saas/orgs/${orgId}/workflows`, {
        name: `New Workflow ${workflows.length + 1}`,
        description: 'Automated gateway workflow',
        trigger_type: 'manual',
        nodes: [
          {
            id: 'n1',
            type: 'trigger',
            node_key: 'gateway_request',
            label: 'Gateway Request Received',
            description: 'Fires on incoming /v1/chat/completions',
            x: 80,
            y: 120,
            config: { model: 'qwen2.5:0.5b' },
          },
        ],
        edges: [],
      });
      await refreshAll();
      setActiveWf(data);
      setSelectedNodeId('n1');
      setValidationErrors([]);
      setLastTestRun(null);
      setView('builder');
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const handleUseTemplate = async (tpl: WorkflowTemplate) => {
    setBusy(true);
    setFeedback(null);
    try {
      const { data } = await apiClient.post<WorkflowItem>(`/saas/orgs/${orgId}/workflows`, {
        name: tpl.name,
        description: tpl.purpose,
        trigger_type: tpl.trigger_type,
        nodes: tpl.nodes,
        edges: tpl.edges,
      });
      await refreshAll();
      setActiveWf(data);
      setSelectedNodeId(data.nodes[0]?.id ?? null);
      setValidationErrors([]);
      setLastTestRun(null);
      setView('builder');
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const handleSaveWorkflow = async () => {
    if (!activeWf) return;
    setBusy(true);
    setFeedback(null);
    try {
      const { data } = await apiClient.put<WorkflowItem>(
        `/saas/orgs/${orgId}/workflows/${activeWf.id}`,
        {
          name: activeWf.name,
          description: activeWf.description,
          trigger_type: activeWf.trigger_type,
          nodes: activeWf.nodes,
          edges: activeWf.edges,
        },
      );
      setActiveWf(data);
      await refreshAll();
      setFeedback({ tone: 'success', text: 'Workflow draft saved.' });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const handleValidate = async () => {
    if (!activeWf) return;
    await handleSaveWorkflow();
    try {
      const { data } = await apiClient.post<{
        valid: boolean;
        errors: Array<{ node_id: string; node_name: string; message: string; suggestion: string }>;
      }>(`/saas/orgs/${orgId}/workflows/${activeWf.id}/validate`);
      setValidationErrors(data.errors);
      setFeedback({
        tone: data.valid ? 'success' : 'error',
        text: data.valid ? 'Workflow passed validation.' : `${data.errors.length} validation error(s) found.`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    }
  };

  const handleTestRun = async () => {
    if (!activeWf) return;
    setBusy(true);
    setFeedback(null);
    try {
      await handleSaveWorkflow();
      const { data } = await apiClient.post<WorkflowExecution>(
        `/saas/orgs/${orgId}/workflows/${activeWf.id}/test-run`,
        { dry_run: true, payload: {} },
      );
      setLastTestRun(data);
      await refreshAll();
      setFeedback({
        tone: 'success',
        text: `Dry-run completed in ${data.duration_ms}ms (${data.steps.length} steps).`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const handlePublish = async () => {
    if (!activeWf) return;
    setBusy(true);
    setFeedback(null);
    try {
      await handleSaveWorkflow();
      const { data } = await apiClient.post<WorkflowItem>(
        `/saas/orgs/${orgId}/workflows/${activeWf.id}/publish`,
      );
      setActiveWf(data);
      await refreshAll();
      setFeedback({ tone: 'success', text: `Published "${data.name}" v${data.version}.` });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteWorkflow = async (wfId: string) => {
    setBusy(true);
    try {
      await apiClient.delete(`/saas/orgs/${orgId}/workflows/${wfId}`);
      await refreshAll();
      setFeedback({ tone: 'success', text: 'Workflow deleted.' });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const addNodeToCanvas = (tpl: (typeof NODE_LIBRARY)[number]) => {
    if (!activeWf) return;
    const newId = `n${Date.now().toString(36)}`;
    const lastNode = activeWf.nodes[activeWf.nodes.length - 1];
    const newNode: WorkflowNode = {
      id: newId,
      type: tpl.type,
      node_key: tpl.node_key,
      label: tpl.label,
      description: tpl.description,
      x: lastNode ? lastNode.x + 260 : 80,
      y: lastNode ? lastNode.y : 120,
      config: { ...tpl.defaultConfig },
    };
    const newEdges = [...activeWf.edges];
    if (lastNode) {
      newEdges.push({
        id: `e${Date.now().toString(36)}`,
        source: lastNode.id,
        target: newId,
        label: lastNode.type === 'condition' ? 'YES' : '',
      });
    }
    setActiveWf({
      ...activeWf,
      nodes: [...activeWf.nodes, newNode],
      edges: newEdges,
    });
    setSelectedNodeId(newId);
  };

  const selectedNode = activeWf?.nodes.find((n) => n.id === selectedNodeId) ?? null;

  return (
    <div className="space-y-5 pb-6">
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

      {/* VIEW 1: WORKFLOW MANAGEMENT */}
      {view === 'list' && (
        <div className="space-y-5">
          <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
            <div>
              <h1 className="text-xl font-bold tracking-tight text-slate-900">Automation</h1>
              <p className="mt-0.5 text-xs text-slate-500">
                Design, automate, and monitor intelligent workflows across your AI gateway
                operations.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="outline" onClick={() => setView('templates')}>
                <Layers className="mr-1.5 h-3.5 w-3.5" /> Templates
              </Button>
              <Button size="sm" variant="outline" onClick={() => setView('history')}>
                <History className="mr-1.5 h-3.5 w-3.5" /> Execution History
              </Button>
              <Button size="sm" disabled={busy} onClick={handleCreateBlank}>
                <Plus className="mr-1.5 h-3.5 w-3.5" /> Create Workflow
              </Button>
            </div>
          </div>

          <div className="grid grid-cols-2 divide-y divide-[#E5EBE7] rounded-lg border border-[#E5EBE7] bg-white lg:grid-cols-4 lg:divide-x lg:divide-y-0">
            <button
              type="button"
              onClick={() => setStatusFilter(statusFilter === 'published' ? 'all' : 'published')}
              className={`px-4 py-3 text-left transition-colors hover:bg-[#F8FAF9] ${
                statusFilter === 'published' ? 'bg-[#EAF5EF]/60' : ''
              }`}
            >
              <p className="text-xs font-medium text-[#68756F]">Active workflows</p>
              <p className="mt-0.5 text-lg font-semibold text-[#172B26]">
                {workflows.filter((w) => w.status === 'published').length}
              </p>
            </button>
            <button
              type="button"
              onClick={() => setStatusFilter(statusFilter === 'draft' ? 'all' : 'draft')}
              className={`px-4 py-3 text-left transition-colors hover:bg-[#F8FAF9] ${
                statusFilter === 'draft' ? 'bg-[#EAF5EF]/60' : ''
              }`}
            >
              <p className="text-xs font-medium text-[#68756F]">Draft workflows</p>
              <p className="mt-0.5 text-lg font-semibold text-[#172B26]">
                {workflows.filter((w) => w.status === 'draft').length}
              </p>
            </button>
            <button
              type="button"
              onClick={() => setView('history')}
              className="px-4 py-3 text-left transition-colors hover:bg-[#F8FAF9]"
            >
              <p className="text-xs font-medium text-[#68756F]">Recent executions</p>
              <p className="mt-0.5 text-lg font-semibold text-[#172B26]">{executions.length}</p>
            </button>
            <button
              type="button"
              onClick={() => setView('history')}
              className="px-4 py-3 text-left transition-colors hover:bg-[#F8FAF9]"
            >
              <p className="text-xs font-medium text-[#68756F]">Failed executions</p>
              <p className="mt-0.5 text-lg font-semibold text-[#172B26]">
                {executions.filter((e) => e.status === 'failed').length}
              </p>
            </button>
          </div>

          <Card className="border-slate-200 shadow-xs">
            <CardContent className="p-5">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute top-2.5 left-3 h-3.5 w-3.5 text-slate-400" />
                  <input
                    type="text"
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    placeholder="Search workflows..."
                    className="h-8 w-full rounded-lg border border-slate-300 bg-white pr-3 pl-8 text-xs"
                  />
                </div>
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-700"
                >
                  <option value="all">All Statuses</option>
                  <option value="draft">Draft</option>
                  <option value="published">Published</option>
                  <option value="paused">Paused</option>
                </select>
              </div>

              <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Workflow name</th>
                      <th className="px-4 py-2.5">Trigger</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5">Version</th>
                      <th className="px-4 py-2.5">Last execution</th>
                      <th className="px-4 py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {filteredWorkflows.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-4 py-12 text-center">
                          <Workflow className="mx-auto h-8 w-8 text-emerald-700" />
                          <p className="mt-2 text-sm font-semibold text-slate-900">
                            No workflows created yet
                          </p>
                          <p className="mt-1 text-xs text-slate-500">
                            Build your first automated AI gateway workflow or start from a template.
                          </p>
                          <div className="mt-4 flex justify-center gap-2">
                            <Button size="sm" onClick={handleCreateBlank}>
                              <Plus className="mr-1.5 h-3.5 w-3.5" /> Create your first workflow
                            </Button>
                            <Button size="sm" variant="outline" onClick={() => setView('templates')}>
                              Browse Templates
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ) : (
                      filteredWorkflows.map((wf) => (
                        <tr key={wf.id} className="hover:bg-slate-50/60">
                          <td className="px-4 py-3">
                            <p className="font-semibold text-slate-900">{wf.name}</p>
                            <p className="text-[11px] text-slate-500">{wf.description}</p>
                          </td>
                          <td className="px-4 py-3 font-mono text-slate-600">{wf.trigger_type}</td>
                          <td className="px-4 py-3">
                            <Badge
                              tone={
                                wf.status === 'published'
                                  ? 'success'
                                  : wf.status === 'paused'
                                    ? 'warning'
                                    : 'neutral'
                              }
                            >
                              {wf.status}
                            </Badge>
                          </td>
                          <td className="px-4 py-3 text-slate-600">v{wf.version}</td>
                          <td className="px-4 py-3 text-slate-500">
                            {wf.last_execution_at
                              ? new Date(wf.last_execution_at).toLocaleString()
                              : 'Never'}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <div className="inline-flex items-center gap-1.5">
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => {
                                  setActiveWf(wf);
                                  setSelectedNodeId(wf.nodes[0]?.id ?? null);
                                  setView('builder');
                                }}
                              >
                                Edit
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => handleDeleteWorkflow(wf.id)}
                                title="Delete workflow"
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
        </div>
      )}

      {/* VIEW 2: VISUAL WORKFLOW BUILDER */}
      {view === 'builder' && activeWf && (
        <div className="space-y-3">
          {/* Top Toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-2.5 shadow-xs">
            <div className="flex items-center gap-3">
              <Button size="sm" variant="ghost" onClick={() => setView('list')}>
                <ArrowLeft className="mr-1 h-3.5 w-3.5" /> Back
              </Button>
              <input
                type="text"
                value={activeWf.name}
                onChange={(e) => setActiveWf({ ...activeWf, name: e.target.value })}
                className="h-8 rounded border border-transparent px-2 text-sm font-semibold text-slate-900 hover:border-slate-200 focus:border-emerald-600 focus:outline-none"
              />
              <Badge tone={activeWf.status === 'published' ? 'success' : 'neutral'}>
                {activeWf.status} · v{activeWf.version}
              </Badge>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="outline" disabled={busy} onClick={handleSaveWorkflow}>
                <Save className="mr-1.5 h-3.5 w-3.5" /> Save
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={handleValidate}>
                <ShieldCheck className="mr-1.5 h-3.5 w-3.5" /> Validate
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={handleTestRun}>
                <Play className="mr-1.5 h-3.5 w-3.5" /> Test Run
              </Button>
              <Button size="sm" disabled={busy} onClick={handlePublish}>
                Publish
              </Button>
            </div>
          </div>

          {/* 3-Part Studio */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* LEFT: Node Library */}
            <Card className="border-slate-200 shadow-xs lg:col-span-3">
              <CardContent className="p-3.5">
                <p className="text-xs font-semibold text-slate-900">Node Library</p>
                <input
                  type="text"
                  value={libSearch}
                  onChange={(e) => setLibSearch(e.target.value)}
                  placeholder="Search nodes..."
                  className="mt-2 h-8 w-full rounded-lg border border-slate-300 px-2.5 text-xs"
                />
                <div className="mt-3 max-h-[480px] space-y-2 overflow-y-auto pr-1">
                  {filteredLibrary.map((item) => (
                    <button
                      key={item.node_key}
                      type="button"
                      onClick={() => addNodeToCanvas(item)}
                      className="w-full rounded-lg border border-slate-200 bg-white p-2.5 text-left transition-colors hover:border-emerald-400 hover:bg-emerald-50/30"
                    >
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-emerald-700">
                        {item.category}
                      </span>
                      <p className="text-xs font-semibold text-slate-900">{item.label}</p>
                      <p className="text-[11px] text-slate-500">{item.description}</p>
                    </button>
                  ))}
                </div>
              </CardContent>
            </Card>

            {/* CENTER: Interactive Dot-Grid Canvas */}
            <div
              className="relative h-[560px] overflow-hidden rounded-xl border border-slate-200 bg-[#F8FAF9] lg:col-span-6"
              style={{
                backgroundImage: 'radial-gradient(#cbd5e1 1px, transparent 1px)',
                backgroundSize: '18px 18px',
              }}
              onMouseMove={(e) => {
                if (!draggingNodeId) return;
                const rect = e.currentTarget.getBoundingClientRect();
                const x = Math.max(16, (e.clientX - rect.left) / zoom - 90);
                const y = Math.max(16, (e.clientY - rect.top) / zoom - 32);
                setActiveWf({
                  ...activeWf,
                  nodes: activeWf.nodes.map((n) => (n.id === draggingNodeId ? { ...n, x, y } : n)),
                });
              }}
              onMouseUp={() => setDraggingNodeId(null)}
            >
              {/* Zoom Controls */}
              <div className="absolute top-3 right-3 z-20 flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-1 shadow-xs">
                <button
                  type="button"
                  onClick={() => setZoom((z) => Math.max(0.6, z - 0.1))}
                  className="rounded p-1 text-slate-600 hover:bg-slate-100"
                  title="Zoom out"
                >
                  <ZoomOut className="h-3.5 w-3.5" />
                </button>
                <span className="px-1.5 text-[11px] font-medium text-slate-600">
                  {Math.round(zoom * 100)}%
                </span>
                <button
                  type="button"
                  onClick={() => setZoom((z) => Math.min(1.4, z + 0.1))}
                  className="rounded p-1 text-slate-600 hover:bg-slate-100"
                  title="Zoom in"
                >
                  <ZoomIn className="h-3.5 w-3.5" />
                </button>
              </div>

              <div
                className="relative h-full w-full origin-top-left"
                style={{ transform: `scale(${zoom})` }}
              >
                <svg className="pointer-events-none absolute inset-0 h-full w-full">
                  {activeWf.edges.map((edge) => {
                    const src = activeWf.nodes.find((n) => n.id === edge.source);
                    const tgt = activeWf.nodes.find((n) => n.id === edge.target);
                    if (!src || !tgt) return null;
                    const x1 = src.x + 210;
                    const y1 = src.y + 38;
                    const x2 = tgt.x;
                    const y2 = tgt.y + 38;
                    return (
                      <g key={edge.id}>
                        <path
                          d={`M ${x1} ${y1} C ${x1 + 50} ${y1}, ${x2 - 50} ${y2}, ${x2} ${y2}`}
                          fill="none"
                          stroke="#047857"
                          strokeWidth="2"
                        />
                      </g>
                    );
                  })}
                </svg>

                {activeWf.nodes.map((node) => {
                  const isSelected = node.id === selectedNodeId;
                  const stepExecuted = lastTestRun?.steps.some((s) => s.node_id === node.id);
                  return (
                    <div
                      key={node.id}
                      onMouseDown={() => {
                        setSelectedNodeId(node.id);
                        setDraggingNodeId(node.id);
                      }}
                      style={{ left: node.x, top: node.y }}
                      className={`absolute w-[210px] cursor-grab rounded-xl border bg-white p-3 shadow-sm transition-shadow ${
                        isSelected
                          ? 'border-emerald-600 ring-2 ring-emerald-200'
                          : stepExecuted
                            ? 'border-emerald-500'
                            : 'border-slate-200 hover:border-slate-300'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-[10px] font-semibold uppercase tracking-wider text-emerald-700">
                          {node.type}
                        </span>
                        {stepExecuted && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />}
                      </div>
                      <p className="mt-1 truncate text-xs font-semibold text-slate-900">
                        {node.label}
                      </p>
                      <p className="mt-0.5 truncate text-[11px] text-slate-500">
                        {node.description}
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* RIGHT: Node Configuration Inspector */}
            <Card className="border-slate-200 shadow-xs lg:col-span-3">
              <CardContent className="p-4">
                <p className="text-xs font-semibold text-slate-900">Configuration Inspector</p>
                {selectedNode ? (
                  <div className="mt-3 space-y-3 text-xs">
                    <div>
                      <label className="block text-[11px] font-medium text-slate-600">
                        Node Label
                      </label>
                      <input
                        type="text"
                        value={selectedNode.label}
                        onChange={(e) =>
                          setActiveWf({
                            ...activeWf,
                            nodes: activeWf.nodes.map((n) =>
                              n.id === selectedNode.id ? { ...n, label: e.target.value } : n,
                            ),
                          })
                        }
                        className="mt-1 h-8 w-full rounded-lg border border-slate-300 px-2.5 text-xs"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-slate-600">
                        Config (JSON)
                      </label>
                      <pre className="mt-1 overflow-x-auto rounded-lg bg-slate-50 p-2 font-mono text-[11px] text-slate-700">
                        {JSON.stringify(selectedNode.config, null, 2)}
                      </pre>
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      className="w-full text-rose-700"
                      onClick={() => {
                        setActiveWf({
                          ...activeWf,
                          nodes: activeWf.nodes.filter((n) => n.id !== selectedNode.id),
                          edges: activeWf.edges.filter(
                            (e) => e.source !== selectedNode.id && e.target !== selectedNode.id,
                          ),
                        });
                        setSelectedNodeId(null);
                      }}
                    >
                      <Trash2 className="mr-1.5 h-3.5 w-3.5" /> Remove Node
                    </Button>
                  </div>
                ) : (
                  <p className="mt-3 text-xs text-slate-500">
                    Select a node on the canvas to inspect or configure it.
                  </p>
                )}

                {validationErrors.length > 0 && (
                  <div className="mt-4 space-y-2 border-t border-slate-100 pt-3">
                    <p className="text-xs font-semibold text-rose-700">Validation Errors</p>
                    {validationErrors.map((err, i) => (
                      <div key={i} className="rounded-lg bg-rose-50 p-2 text-[11px] text-rose-900">
                        <p className="font-semibold">{err.node_name}</p>
                        <p>{err.message}</p>
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      )}

      {/* VIEW 3: TEMPLATE EXPLORER */}
      {view === 'templates' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-xl font-bold text-slate-900">Workflow Templates</h1>
              <p className="text-xs text-slate-500">
                Start from verified, zero-paid-policy-compliant templates.
              </p>
            </div>
            <Button size="sm" variant="outline" onClick={() => setView('list')}>
              <ArrowLeft className="mr-1.5 h-3.5 w-3.5" /> Back to Workflows
            </Button>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {templates.map((tpl) => (
              <Card key={tpl.id} className="border-slate-200 shadow-xs">
                <CardContent className="flex h-full flex-col justify-between p-5">
                  <div>
                    <Badge tone="primary">{tpl.category}</Badge>
                    <h3 className="mt-2.5 text-sm font-bold text-slate-900">{tpl.name}</h3>
                    <p className="mt-1 text-xs text-slate-600">{tpl.purpose}</p>
                  </div>
                  <Button
                    size="sm"
                    className="mt-4 w-full"
                    disabled={busy}
                    onClick={() => handleUseTemplate(tpl)}
                  >
                    Use Template
                  </Button>
                </CardContent>
              </Card>
            ))}
          </div>
        </div>
      )}

      {/* VIEW 4: EXECUTION HISTORY */}
      {view === 'history' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-xl font-bold text-slate-900">Execution History</h1>
              <p className="text-xs text-slate-500">
                Inspect persisted workflow runs and step-by-step execution timelines.
              </p>
            </div>
            <Button size="sm" variant="outline" onClick={() => setView('list')}>
              <ArrowLeft className="mr-1.5 h-3.5 w-3.5" /> Back to Workflows
            </Button>
          </div>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
            <Card className="border-slate-200 shadow-xs lg:col-span-7">
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Workflow</th>
                      <th className="px-4 py-2.5">Trigger</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5">Duration</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {executions.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="px-4 py-10 text-center text-xs text-slate-500">
                          No executions recorded yet. Run a Test Run in the Workflow Builder.
                        </td>
                      </tr>
                    ) : (
                      executions.map((ex) => (
                        <tr
                          key={ex.id}
                          onClick={() => setSelectedExecution(ex)}
                          className="cursor-pointer hover:bg-slate-50/70"
                        >
                          <td className="px-4 py-2.5 font-semibold text-slate-900">
                            {ex.workflow_name}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-slate-600">{ex.trigger}</td>
                          <td className="px-4 py-2.5">
                            <Badge tone={ex.status === 'success' ? 'success' : 'error'}>
                              {ex.status}
                            </Badge>
                          </td>
                          <td className="px-4 py-2.5 text-slate-600">{ex.duration_ms}ms</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </Card>

            <Card className="border-slate-200 shadow-xs lg:col-span-5">
              <CardContent className="p-5">
                <h2 className="text-sm font-semibold text-slate-900">Execution Timeline</h2>
                {selectedExecution ? (
                  <div className="mt-4 space-y-3">
                    {selectedExecution.steps.map((step) => (
                      <div
                        key={step.step_index}
                        className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-slate-900">
                            {step.step_index}. {step.node_label}
                          </span>
                          <Badge tone="success">{step.status}</Badge>
                        </div>
                        <p className="mt-1 font-mono text-[10px] text-slate-500">
                          {step.node_type} · {new Date(step.timestamp).toLocaleTimeString()}
                        </p>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-3 text-xs text-slate-500">
                    Select an execution row to inspect its step-by-step timeline.
                  </p>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
