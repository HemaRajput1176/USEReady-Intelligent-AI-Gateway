import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { LockKeyhole, RefreshCw, ShieldAlert, ShieldCheck } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, type TableColumn } from '@/components/ui/Table';
import { clearSessionToken, getSessionToken, setSessionToken } from '@/services/apiClient';
import { fetchAuditLogs } from '@/services/securityService';
import type { AdminAuditLogItem } from '@/types/security';

export function AccessControlPage() {
  const [tokenInput, setTokenInput] = useState('');
  const [hasSessionToken, setHasSessionToken] = useState(() => Boolean(getSessionToken()));
  const [logs, setLogs] = useState<AdminAuditLogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);

  const loadAuditLogs = useCallback(async () => {
    setLoading(true);
    setAuthError(null);
    try {
      const res = await fetchAuditLogs(25, 0);
      setLogs(res.items);
    } catch (err) {
      if (axios.isAxiosError(err)) {
        const msg =
          (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message ??
          err.message;
        setAuthError(msg);
      } else {
        setAuthError('Unable to load audit logs.');
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAuditLogs();
  }, [loadAuditLogs]);

  function handleSaveToken(e: React.FormEvent) {
    e.preventDefault();
    setSessionToken(tokenInput);
    setHasSessionToken(Boolean(tokenInput.trim()));
    setTokenInput('');
    void loadAuditLogs();
  }

  function handleClearToken() {
    clearSessionToken();
    setHasSessionToken(false);
    void loadAuditLogs();
  }

  const columns: TableColumn<AdminAuditLogItem>[] = [
    {
      key: 'action',
      header: 'Action',
      render: (row) => <Badge tone="primary">{row.action}</Badge>,
    },
    {
      key: 'target',
      header: 'Target',
      render: (row) => (
        <span className="font-mono text-xs text-gateway-text">
          {row.target_type}:{row.target_id}
        </span>
      ),
    },
    {
      key: 'actor',
      header: 'Actor',
      render: (row) => (
        <span className="text-xs text-gateway-text">
          {row.actor_subject} {row.actor_key_id ? `(${row.actor_key_id})` : ''}
        </span>
      ),
    },
    {
      key: 'detail',
      header: 'Detail',
      render: (row) => (
        <span className="text-xs text-gateway-muted">{row.detail ?? '—'}</span>
      ),
    },
    {
      key: 'time',
      header: 'Timestamp',
      align: 'right',
      render: (row) => (
        <span className="tabular-nums text-xs text-gateway-muted">
          {new Date(row.created_at).toLocaleString()}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
            Access Control & Audit Logs
          </h1>
          <p className="mt-1 text-sm text-gateway-muted">
            Backend-enforced role separation (`admin` vs `gateway`) with immutable administrative audit logging.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          icon={<RefreshCw className="h-3.5 w-3.5" />}
          onClick={() => void loadAuditLogs()}
        >
          Refresh
        </Button>
      </div>

      <Card>
        <CardHeader
          title="Browser Session Bearer Credential"
          subtitle="Stored strictly in browser sessionStorage (cleared when tab closes; never bundled in source code)"
        />
        <CardContent>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-2 text-xs text-gateway-muted">
              <LockKeyhole className="h-4 w-4 text-gateway-primary" />
              <span>
                Session credential status:{' '}
                <strong className="text-gateway-text">
                  {hasSessionToken ? 'Configured in sessionStorage' : 'Not set (anonymous local dev)'}
                </strong>
              </span>
            </div>
            <form onSubmit={handleSaveToken} className="flex flex-wrap items-center gap-2">
              <input
                type="password"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder="Paste admin Bearer token..."
                className="h-9 w-64 rounded-lg border border-gateway-border bg-white px-3 text-xs text-gateway-text focus:border-gateway-primary focus:outline-none"
              />
              <Button type="submit" size="sm" disabled={!tokenInput.trim()}>
                Apply Session Token
              </Button>
              {hasSessionToken && (
                <Button type="button" size="sm" variant="outline" onClick={handleClearToken}>
                  Clear Token
                </Button>
              )}
            </form>
          </div>
        </CardContent>
      </Card>

      {authError && (
        <div className="flex items-start gap-3 rounded-xl border border-[#FECACA] bg-[#FEF2F2] p-4 text-sm text-[#991B1B]">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-medium">Access Denied / Authorization Required</p>
            <p className="mt-0.5 text-xs">{authError}</p>
          </div>
        </div>
      )}

      <Card>
        <CardHeader
          title="Administrative Security Audit Trail"
          subtitle="Recorded by FastAPI backend for key issuance, revocation, circuit resets, and manual discovery"
        />
        <CardContent>
          {loading ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : logs.length === 0 ? (
            <div className="flex items-center gap-3 rounded-lg border border-gateway-border bg-[#F7F9F7] p-4 text-sm text-gateway-muted">
              <ShieldCheck className="h-4 w-4 shrink-0" />
              <span>No administrative audit events recorded yet.</span>
            </div>
          ) : (
            <Table columns={columns} data={logs} rowKey={(row) => row.id} />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
