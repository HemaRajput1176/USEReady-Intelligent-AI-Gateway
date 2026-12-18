import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { Check, Copy, KeyRound, Plus, RefreshCw, ShieldAlert } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, type TableColumn } from '@/components/ui/Table';
import { createApiKey, fetchApiKeys, revokeApiKey } from '@/services/securityService';
import { useRateLimitsOverview } from '@/hooks/useReliabilityData';
import type { ApiKeySummary } from '@/types/security';

function extractHttpError(err: unknown): { status: number | null; message: string } {
  if (axios.isAxiosError(err)) {
    const status = err.response?.status ?? null;
    const msg =
      (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message ??
      err.message;
    return { status, message: msg };
  }
  return { status: null, message: 'Request failed.' };
}

export function ApiKeysPage() {
  const [items, setItems] = useState<ApiKeySummary[]>([]);
  const [dbConnected, setDbConnected] = useState(true);
  const [loading, setLoading] = useState(true);
  const [errorState, setErrorState] = useState<{ status: number | null; message: string } | null>(null);

  const [name, setName] = useState('');
  const [role, setRole] = useState<'gateway' | 'admin'>('gateway');
  const [rpmLimit, setRpmLimit] = useState('');
  const [tpmLimit, setTpmLimit] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [issuedSecret, setIssuedSecret] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const rateLimitsQuery = useRateLimitsOverview();

  const loadKeys = useCallback(async () => {
    setLoading(true);
    setErrorState(null);
    try {
      const res = await fetchApiKeys(true);
      setDbConnected(res.database_connected);
      setItems(res.items);
    } catch (err) {
      setErrorState(extractHttpError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadKeys();
  }, [loadKeys]);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setSubmitting(true);
    setErrorState(null);
    setIssuedSecret(null);
    try {
      const parsedRpm = rpmLimit.trim() ? Number(rpmLimit.trim()) : null;
      const parsedTpm = tpmLimit.trim() ? Number(tpmLimit.trim()) : null;
      const res = await createApiKey({
        name: name.trim(),
        role,
        rpm_limit: parsedRpm && Number.isFinite(parsedRpm) ? parsedRpm : null,
        tpm_limit: parsedTpm && Number.isFinite(parsedTpm) ? parsedTpm : null,
      });
      setIssuedSecret(res.api_key);
      setName('');
      setRpmLimit('');
      setTpmLimit('');
      await loadKeys();
    } catch (err) {
      setErrorState(extractHttpError(err));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRevoke(keyId: string) {
    setRevokingId(keyId);
    setErrorState(null);
    try {
      await revokeApiKey(keyId);
      await loadKeys();
    } catch (err) {
      setErrorState(extractHttpError(err));
    } finally {
      setRevokingId(null);
    }
  }

  async function copyIssuedKey() {
    if (!issuedSecret) return;
    try {
      await navigator.clipboard.writeText(issuedSecret);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  }

  const columns: TableColumn<ApiKeySummary>[] = [
    {
      key: 'name',
      header: 'Key Name',
      render: (row) => (
        <div>
          <p className="text-xs font-semibold text-gateway-text">{row.name}</p>
          <p className="font-mono text-[11px] text-gateway-muted">{row.key_id}</p>
        </div>
      ),
    },
    {
      key: 'prefix',
      header: 'Masked Prefix',
      render: (row) => (
        <span className="font-mono text-xs text-gateway-text">{row.key_prefix}</span>
      ),
    },
    {
      key: 'role',
      header: 'Role',
      render: (row) => (
        <Badge tone={row.role === 'admin' ? 'warning' : 'primary'}>{row.role}</Badge>
      ),
    },
    {
      key: 'limits',
      header: 'RPM / TPM Caps',
      align: 'right',
      render: (row) => (
        <span className="tabular-nums text-xs text-gateway-text">
          {row.rpm_limit !== null ? `${row.rpm_limit}/m` : 'Def'} •{' '}
          {row.tpm_limit !== null ? `${row.tpm_limit.toLocaleString()} tok` : 'Def'}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (row) => (
        <Badge tone={row.is_active ? 'success' : 'error'} dot>
          {row.is_active ? 'Active' : 'Revoked'}
        </Badge>
      ),
    },
    {
      key: 'action',
      header: 'Action',
      align: 'right',
      render: (row) =>
        row.is_active ? (
          <Button
            size="sm"
            variant="outline"
            disabled={revokingId === row.key_id}
            onClick={() => void handleRevoke(row.key_id)}
          >
            {revokingId === row.key_id ? 'Revoking...' : 'Revoke'}
          </Button>
        ) : (
          <span className="text-xs text-gateway-muted">Revoked</span>
        ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
            Virtual API Keys
          </h1>
          <p className="mt-1 text-sm text-gateway-muted">
            Issue salted SHA-256 virtual gateway or admin keys. Plaintext secrets are displayed once at creation and never stored.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          icon={<RefreshCw className="h-3.5 w-3.5" />}
          onClick={() => void loadKeys()}
        >
          Refresh
        </Button>
      </div>

      {errorState && (
        <div className="flex items-start gap-3 rounded-xl border border-[#FECACA] bg-[#FEF2F2] p-4 text-sm text-[#991B1B]">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-medium">
              {errorState.status === 401 || errorState.status === 403
                ? `Authorization required (HTTP ${errorState.status})`
                : 'API Key Request Error'}
            </p>
            <p className="mt-0.5 text-xs">{errorState.message}</p>
          </div>
        </div>
      )}

      {issuedSecret && (
        <div className="rounded-xl border border-[#BBF7D0] bg-[#ECFDF3] p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-[#15803D]">
                New Virtual API Key (Shown Once)
              </p>
              <p className="mt-1 font-mono text-xs text-gateway-text break-all">{issuedSecret}</p>
            </div>
            <Button
              size="sm"
              variant="secondary"
              icon={copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              onClick={() => void copyIssuedKey()}
            >
              {copied ? 'Copied' : 'Copy Key'}
            </Button>
          </div>
        </div>
      )}

      <Card>
        <CardHeader
          title="Issue Virtual API Key"
          subtitle="Creates a hashed credential in PostgreSQL with an immutable AdminAuditLog entry"
        />
        <CardContent>
          <form onSubmit={(e) => void handleCreate(e)} className="grid gap-3 md:grid-cols-2 lg:grid-cols-12">
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Key label (e.g. reporting-service)"
              required
              minLength={2}
              maxLength={100}
              className="h-9 min-w-0 rounded-lg border border-gateway-border bg-white px-3 text-sm text-gateway-text focus:border-gateway-primary focus:outline-none lg:col-span-4"
            />
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as 'gateway' | 'admin')}
              className="h-9 min-w-0 rounded-lg border border-gateway-border bg-white px-3 text-sm text-gateway-text focus:border-gateway-primary focus:outline-none lg:col-span-3"
            >
              <option value="gateway">Role: Gateway</option>
              <option value="admin">Role: Admin</option>
            </select>
            <div className="flex min-w-0 flex-wrap items-center gap-2 md:col-span-2 lg:col-span-5">
              <input
                type="number"
                min={1}
                max={10000}
                value={rpmLimit}
                onChange={(e) => setRpmLimit(e.target.value)}
                placeholder="RPM"
                className="h-9 min-w-[4.5rem] flex-1 rounded-lg border border-gateway-border bg-white px-2 text-sm text-gateway-text focus:border-gateway-primary focus:outline-none"
              />
              <input
                type="number"
                min={100}
                max={10000000}
                value={tpmLimit}
                onChange={(e) => setTpmLimit(e.target.value)}
                placeholder="TPM"
                className="h-9 min-w-[5.5rem] flex-1 rounded-lg border border-gateway-border bg-white px-2 text-sm text-gateway-text focus:border-gateway-primary focus:outline-none"
              />
              <Button
                type="submit"
                size="sm"
                disabled={submitting || !name.trim()}
                icon={<Plus className="h-3.5 w-3.5" />}
                className="shrink-0"
              >
                {submitting ? 'Issuing...' : 'Issue'}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader
          title="Issued Keys"
          subtitle={dbConnected ? `${items.length} persisted key(s) (masked prefixes only)` : 'PostgreSQL unavailable'}
        />
        <CardContent>
          {loading ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : items.length === 0 ? (
            <div className="flex items-center gap-3 rounded-lg border border-gateway-border bg-[#F7F9F7] p-4 text-sm text-gateway-muted">
              <KeyRound className="h-4 w-4 shrink-0" />
              <span>No virtual API keys have been issued yet.</span>
            </div>
          ) : (
            <Table columns={columns} data={items} rowKey={(row) => row.key_id} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader
          title="Per-Key Redis Rate-Limit Usage"
          subtitle="Live 60-second sliding counters from GET /admin/rate-limits"
        />
        <CardContent className="space-y-2 text-xs">
          {(rateLimitsQuery.data?.scopes ?? [])
            .filter((s) => s.scope_type === 'api_key')
            .map((s) => (
              <div key={s.scope} className="flex items-center justify-between border-b border-gateway-border pb-2 last:border-0 last:pb-0">
                <span className="font-mono font-medium text-gateway-text">{s.scope}</span>
                <span className="tabular-nums text-gateway-muted">
                  RPM {s.rpm_used ?? 0}/{s.rpm_limit} • TPM {s.tpm_used ?? 0}/{s.tpm_limit}
                </span>
              </div>
            ))}
        </CardContent>
      </Card>
    </div>
  );
}
