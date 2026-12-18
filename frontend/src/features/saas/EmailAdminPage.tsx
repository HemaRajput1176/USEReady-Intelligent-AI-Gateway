import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import {
  Activity,
  AlertTriangle,
  Eye,
  EyeOff,
  FileText,
  LockKeyhole,
  Mail,
  RefreshCw,
  RotateCcw,
  Search,
  Server,
  ShieldAlert,
  X,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { saasService } from '@/services/saasService';

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Platform email admin request failed.';
}

function maskEmail(email: string): string {
  const [local, domain] = email.split('@');
  if (!domain) return '***';
  const head = local.slice(0, 1);
  return `${head}***@${domain}`;
}

function statusTone(status: string): 'success' | 'warning' | 'error' | 'neutral' {
  const s = status.toLowerCase();
  if (s === 'sent' || s === 'delivered' || s === 'success') return 'success';
  if (s === 'queued' || s === 'pending_email_provider' || s === 'retrying') return 'warning';
  if (s === 'failed' || s === 'dead_letter') return 'error';
  return 'neutral';
}

type TabKey = 'outbox' | 'failures' | 'configuration' | 'templates' | 'worker';

const SUPPORTED_TEMPLATES = [
  { key: 'email_verification', name: 'Email Verification', vars: 'user_name, verification_url' },
  { key: 'password_reset', name: 'Password Reset', vars: 'user_name, reset_url' },
  { key: 'organization_invitation', name: 'Organization Invitation', vars: 'org_name, invite_url' },
  { key: 'welcome_email', name: 'Welcome Email', vars: 'user_name, workspace_name' },
];

export function EmailAdminPage() {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabKey>('outbox');
  const [adminBearer, setAdminBearer] = useState('');
  const [appliedBearer, setAppliedBearer] = useState('');
  const [tokenOpen, setTokenOpen] = useState(false);
  const [showToken, setShowToken] = useState(false);

  const [statusFilter, setStatusFilter] = useState('');
  const [searchTerm, setSearchTerm] = useState('');
  const [selectedOutboxId, setSelectedOutboxId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const statusQuery = useQuery({
    queryKey: ['platform', 'email-status', appliedBearer],
    queryFn: () => saasService.adminEmailStatus(appliedBearer || undefined),
    retry: false,
  });

  const outboxQuery = useQuery({
    queryKey: ['platform', 'email-outbox', appliedBearer, statusFilter],
    queryFn: () =>
      saasService.adminEmailOutbox(
        { status: statusFilter || undefined, limit: 50, offset: 0 },
        appliedBearer || undefined,
      ),
    retry: false,
  });

  const attemptsQuery = useQuery({
    queryKey: ['platform', 'email-attempts', appliedBearer],
    queryFn: () =>
      saasService.adminEmailAttempts({ limit: 30, offset: 0 }, appliedBearer || undefined),
    retry: false,
  });

  const outboxItems = outboxQuery.data?.items ?? [];
  const attemptItems = attemptsQuery.data?.items ?? [];

  const filteredOutbox = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    if (!q) return outboxItems;
    return outboxItems.filter(
      (item) =>
        item.recipient_email.toLowerCase().includes(q) ||
        item.email_type.toLowerCase().includes(q) ||
        item.subject.toLowerCase().includes(q),
    );
  }, [outboxItems, searchTerm]);

  const failedOutbox = useMemo(
    () =>
      outboxItems.filter((i) =>
        ['failed', 'dead_letter', 'pending_email_provider'].includes(i.status.toLowerCase()),
      ),
    [outboxItems],
  );

  const selectedItem = useMemo(
    () => outboxItems.find((i) => i.id === selectedOutboxId) ?? null,
    [outboxItems, selectedOutboxId],
  );

  const handleRefresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ['platform'] });
  };

  const handleRetry = async (messageId: string) => {
    setBusyId(messageId);
    setFeedback(null);
    try {
      const res = await saasService.adminRetryEmail(messageId, appliedBearer || undefined);
      setFeedback({ tone: 'success', text: res.detail });
      await handleRefresh();
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const cfg = statusQuery.data?.config;
  const queue = statusQuery.data?.queue;
  const queuedCount = (queue?.queued ?? 0) + (queue?.pending_email_provider ?? 0);

  return (
    <div className="space-y-6 pb-8">
      {/* Header */}
      <div className="flex flex-col justify-between gap-3 border-b border-slate-200 pb-4 sm:flex-row sm:items-center">
        <div>
          <div className="flex items-center gap-2">
            <Mail className="h-5 w-5 text-emerald-700" />
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              Email administration
            </h1>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            SMTP health, outbox queue, and delivery attempts.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="outline" onClick={() => setTokenOpen((v) => !v)}>
            <LockKeyhole className="mr-1.5 h-3.5 w-3.5" />
            {appliedBearer ? 'Admin token set' : 'Use admin token'}
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={handleRefresh}
            disabled={statusQuery.isFetching || outboxQuery.isFetching}
          >
            <RefreshCw
              className={`mr-1.5 h-3.5 w-3.5 ${
                statusQuery.isFetching || outboxQuery.isFetching ? 'animate-spin' : ''
              }`}
            />
            Refresh
          </Button>
        </div>
      </div>

      {/* Collapsible Admin Token */}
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
              aria-label={showToken ? 'Hide token' : 'Show token'}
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
              setFeedback({ tone: 'success', text: 'Admin token applied.' });
            }}
          >
            Apply token
          </Button>
        </div>
      )}

      {/* 403 / Error Banner */}
      {(statusQuery.isError || outboxQuery.isError) && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-950">
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 shrink-0 text-amber-700" />
            <span>{getErrorMessage(statusQuery.error ?? outboxQuery.error)}</span>
          </div>
          <Button size="sm" variant="outline" onClick={handleRefresh}>
            Retry
          </Button>
        </div>
      )}

      {feedback && (
        <div
          aria-live="polite"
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
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">SMTP status</p>
            <div className="mt-1.5">
              <Badge tone={cfg?.email_enabled ? 'success' : 'warning'}>
                {cfg?.email_enabled ? 'Connected' : 'Disabled'}
              </Badge>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Queued</p>
            <p className="mt-1 text-xl font-bold text-slate-900">
              {statusQuery.isLoading ? '—' : queuedCount}
            </p>
          </CardContent>
        </Card>

        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Failed</p>
            <p
              className={`mt-1 text-xl font-bold ${
                (queue?.failed ?? 0) > 0 ? 'text-rose-700' : 'text-slate-900'
              }`}
            >
              {statusQuery.isLoading ? '—' : (queue?.failed ?? 0)}
            </p>
          </CardContent>
        </Card>

        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-4">
            <p className="text-xs font-medium text-slate-500">Sent</p>
            <p className="mt-1 text-xl font-bold text-slate-900">
              {statusQuery.isLoading ? '—' : (queue?.sent ?? 0)}
            </p>
          </CardContent>
        </Card>
      </div>

      {/* 5 Operational Workspaces Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
        {(
          [
            { key: 'outbox', label: 'Outbox', icon: Mail },
            { key: 'failures', label: 'Failure & retry', icon: AlertTriangle },
            { key: 'configuration', label: 'Configuration', icon: Server },
            { key: 'templates', label: 'Templates', icon: FileText },
            { key: 'worker', label: 'Worker & attempts', icon: Activity },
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

      {/* B. Outbox */}
      {activeTab === 'outbox' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute top-2.5 left-3 h-3.5 w-3.5 text-slate-400" />
                <input
                  type="text"
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  placeholder="Search recipient, template, subject..."
                  className="h-8 w-full rounded-lg border border-slate-300 bg-white pr-3 pl-8 text-xs"
                />
              </div>
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-700"
              >
                <option value="">All statuses</option>
                <option value="sent">Sent</option>
                <option value="queued">Queued</option>
                <option value="pending_email_provider">Pending provider</option>
                <option value="failed">Failed</option>
              </select>
            </div>

            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3.5 py-2.5">Recipient</th>
                    <th className="px-3.5 py-2.5">Category</th>
                    <th className="px-3.5 py-2.5">Status</th>
                    <th className="px-3.5 py-2.5">Attempts</th>
                    <th className="px-3.5 py-2.5">Error</th>
                    <th className="px-3.5 py-2.5 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {filteredOutbox.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-10 text-center text-xs text-slate-500">
                        <p className="font-semibold text-slate-800">No emails in the outbox</p>
                        <p className="mt-1">
                          Transactional emails will appear here once queued by authentication or
                          invitation flows.
                        </p>
                      </td>
                    </tr>
                  ) : (
                    filteredOutbox.map((item) => (
                      <tr
                        key={item.id}
                        onClick={() => setSelectedOutboxId(item.id)}
                        className="cursor-pointer hover:bg-slate-50/70"
                      >
                        <td className="px-3.5 py-2.5 font-mono text-slate-800">
                          {maskEmail(item.recipient_email)}
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-600">{item.email_type}</td>
                        <td className="px-3.5 py-2.5">
                          <Badge tone={statusTone(item.status)}>{item.status}</Badge>
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-600">{item.attempts}</td>
                        <td className="px-3.5 py-2.5 text-slate-500">
                          {item.last_error_summary ?? '—'}
                        </td>
                        <td
                          className="px-3.5 py-2.5 text-right"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {item.status !== 'sent' ? (
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busyId === item.id}
                              onClick={() => handleRetry(item.id)}
                            >
                              <RotateCcw className="mr-1 h-3 w-3" />
                              Retry
                            </Button>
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
      )}

      {/* C. Failure & Retry */}
      {activeTab === 'failures' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Failure &amp; retry queue</h2>
            <p className="text-xs text-slate-500">
              Messages awaiting SMTP configuration or eligible for controlled retry.
            </p>
            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3.5 py-2.5">Recipient</th>
                    <th className="px-3.5 py-2.5">Status</th>
                    <th className="px-3.5 py-2.5">Attempts</th>
                    <th className="px-3.5 py-2.5">Sanitized error</th>
                    <th className="px-3.5 py-2.5 text-right">Retry</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {failedOutbox.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-8 text-center text-xs text-slate-500">
                        No failed or pending-provider messages.
                      </td>
                    </tr>
                  ) : (
                    failedOutbox.map((item) => (
                      <tr key={item.id}>
                        <td className="px-3.5 py-2.5 font-mono text-slate-800">
                          {maskEmail(item.recipient_email)}
                        </td>
                        <td className="px-3.5 py-2.5">
                          <Badge tone={statusTone(item.status)}>{item.status}</Badge>
                        </td>
                        <td className="px-3.5 py-2.5">{item.attempts}</td>
                        <td className="px-3.5 py-2.5 text-slate-600">
                          {item.last_error_summary ?? 'SMTP provider not enabled'}
                        </td>
                        <td className="px-3.5 py-2.5 text-right">
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={busyId === item.id}
                            onClick={() => handleRetry(item.id)}
                          >
                            Retry
                          </Button>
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

      {/* A. Configuration */}
      {activeTab === 'configuration' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">SMTP configuration</h2>
            <p className="text-xs text-slate-500">
              Read-only runtime configuration. Credentials are stored in backend environment
              variables and never exposed.
            </p>
            <dl className="mt-4 grid grid-cols-1 gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs sm:grid-cols-2 lg:grid-cols-3">
              <div>
                <dt className="text-slate-500">Email delivery</dt>
                <dd className="mt-1 font-semibold text-slate-900">
                  {cfg?.email_enabled ? 'Enabled' : 'Disabled'}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Provider</dt>
                <dd className="mt-1 font-semibold text-slate-900">
                  {cfg?.provider ?? 'none'}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">SMTP host</dt>
                <dd className="mt-1 font-mono text-slate-900">
                  {cfg?.smtp_host_configured ? 'Configured' : 'Not configured'}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">SMTP port</dt>
                <dd className="mt-1 font-mono text-slate-900">{cfg?.smtp_port ?? '—'}</dd>
              </div>
              <div>
                <dt className="text-slate-500">From address</dt>
                <dd className="mt-1 font-mono text-slate-900">
                  {cfg?.from_email || 'Not configured'}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">TLS enabled</dt>
                <dd className="mt-1 font-semibold text-slate-900">
                  {cfg?.smtp_use_tls ? 'Yes' : 'No'}
                </dd>
              </div>
            </dl>
          </CardContent>
        </Card>
      )}

      {/* D. Templates */}
      {activeTab === 'templates' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Transactional templates</h2>
            <p className="text-xs text-slate-500">
              Backend-managed templates used by authentication and organization workflows.
            </p>
            <div className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-200">
              {SUPPORTED_TEMPLATES.map((tpl) => (
                <div
                  key={tpl.key}
                  className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs"
                >
                  <div>
                    <p className="font-semibold text-slate-900">{tpl.name}</p>
                    <p className="font-mono text-[11px] text-slate-500">{tpl.key}</p>
                  </div>
                  <div className="text-right">
                    <Badge tone="success">Active</Badge>
                    <p className="mt-1 font-mono text-[10px] text-slate-500">{tpl.vars}</p>
                  </div>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {/* E. Worker Health & Delivery Attempts */}
      {activeTab === 'worker' && (
        <Card className="border-slate-200 shadow-xs">
          <CardContent className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Recent delivery attempts</h2>
            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3.5 py-2.5">Outbox ID</th>
                    <th className="px-3.5 py-2.5">Attempt #</th>
                    <th className="px-3.5 py-2.5">Provider</th>
                    <th className="px-3.5 py-2.5">Status</th>
                    <th className="px-3.5 py-2.5">Detail</th>
                    <th className="px-3.5 py-2.5">Time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {attemptItems.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-xs text-slate-500">
                        No delivery attempts recorded yet.
                      </td>
                    </tr>
                  ) : (
                    attemptItems.map((att) => (
                      <tr key={att.id}>
                        <td className="px-3.5 py-2.5 font-mono text-slate-700">
                          {att.outbox_id.slice(0, 8)}…
                        </td>
                        <td className="px-3.5 py-2.5">{att.attempt_number}</td>
                        <td className="px-3.5 py-2.5 text-slate-600">{att.provider}</td>
                        <td className="px-3.5 py-2.5">
                          <Badge tone={statusTone(att.status)}>{att.status}</Badge>
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-500">
                          {att.sanitized_error_detail ?? '—'}
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-500">
                          {new Date(att.attempted_at).toLocaleString()}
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

      {/* Message Detail Drawer */}
      {selectedItem && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/25">
          <div className="h-full w-full max-w-md overflow-y-auto bg-white p-5 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <h3 className="text-sm font-semibold text-slate-900">Message details</h3>
              <button
                type="button"
                onClick={() => setSelectedOutboxId(null)}
                aria-label="Close drawer"
                className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <dl className="mt-4 space-y-3 text-xs">
              <div>
                <dt className="text-slate-500">Message ID</dt>
                <dd className="font-mono text-slate-900">{selectedItem.id}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Recipient (masked)</dt>
                <dd className="font-mono text-slate-900">
                  {maskEmail(selectedItem.recipient_email)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Template</dt>
                <dd className="text-slate-900">{selectedItem.email_type}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Subject</dt>
                <dd className="text-slate-900">{selectedItem.subject}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Status</dt>
                <dd className="mt-1">
                  <Badge tone={statusTone(selectedItem.status)}>{selectedItem.status}</Badge>
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Last error</dt>
                <dd className="text-slate-700">{selectedItem.last_error_summary ?? 'None'}</dd>
              </div>
            </dl>
          </div>
        </div>
      )}
    </div>
  );
}
