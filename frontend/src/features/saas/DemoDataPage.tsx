import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import {
  AlertCircle,
  CheckCircle2,
  Database,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { apiClient } from '@/services/apiClient';

interface DemoStatus {
  demo_mode_enabled: boolean;
  active_batch_id: string | null;
  last_generated_at: string | null;
  total_demo_users: number;
  organization_count: number;
  related_record_counts: Record<string, number>;
}

interface DemoStudent {
  id: string;
  full_name: string;
  display_email: string;
  college_name: string;
  academic_branch: string;
  academic_year: string;
  organization_name: string;
  assigned_role: string;
  account_status: string;
}

export function DemoDataPage() {
  const [status, setStatus] = useState<DemoStatus | null>(null);
  const [students, setStudents] = useState<DemoStudent[]>([]);
  const [totalStudents, setTotalStudents] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  const [search, setSearch] = useState('');
  const [orgFilter, setOrgFilter] = useState('all');
  const [offset, setOffset] = useState(0);
  const limit = 20;

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const { data: st } = await apiClient.get<DemoStatus>('/admin/demo-data/status');
      setStatus(st);
      if (st.demo_mode_enabled) {
        const { data: list } = await apiClient.get<{ total: number; items: DemoStudent[] }>(
          '/admin/demo-data/students',
          {
            params: {
              search: search.trim() || undefined,
              organization: orgFilter !== 'all' ? orgFilter : undefined,
              limit,
              offset,
            },
          },
        );
        setStudents(list.items);
        setTotalStudents(list.total);
      } else {
        setStudents([]);
        setTotalStudents(0);
      }
    } catch (err) {
      if (axios.isAxiosError(err)) {
        setErrorMsg(
          (err.response?.data as { detail?: string } | undefined)?.detail ?? err.message,
        );
      } else {
        setErrorMsg('Failed to load Demo Data status.');
      }
    } finally {
      setLoading(false);
    }
  }, [search, orgFilter, offset]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleToggle(enabled: boolean) {
    setBusy(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      await apiClient.post('/admin/demo-data/toggle', { enabled });
      setSuccessMsg(`Demo Mode turned ${enabled ? 'ON' : 'OFF'} (persisted in PostgreSQL).`);
      await loadAll();
    } catch (err) {
      setErrorMsg(axios.isAxiosError(err) ? err.message : 'Failed to toggle Demo Mode.');
    } finally {
      setBusy(false);
    }
  }

  async function handleGenerate() {
    setBusy(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const { data } = await apiClient.post<DemoStatus & { already_exists?: boolean }>(
        '/admin/demo-data/generate',
      );
      setSuccessMsg(
        data.already_exists
          ? `Reused existing batch ${data.active_batch_id} (100 demo students).`
          : `Generated 100 Indian student profiles in batch ${data.active_batch_id}.`,
      );
      await loadAll();
    } catch (err) {
      setErrorMsg(axios.isAxiosError(err) ? err.message : 'Failed to generate demo dataset.');
    } finally {
      setBusy(false);
    }
  }

  async function handleReset() {
    if (!status?.active_batch_id) return;
    setBusy(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const { data } = await apiClient.post<{
        deleted_students: number;
        deleted_related_records: number;
      }>('/admin/demo-data/reset', {
        batch_id: status.active_batch_id,
        confirm: true,
      });
      setConfirmReset(false);
      setSuccessMsg(
        `Removed ${data.deleted_students} demo students and ${data.deleted_related_records} related demo records. Real data untouched.`,
      );
      await loadAll();
    } catch (err) {
      setErrorMsg(axios.isAxiosError(err) ? err.message : 'Failed to reset demo batch.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-3 border-b border-[#E5EBE7] pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-semibold tracking-tight text-[#172B26]">
              Platform Settings — Demo Data
            </h1>
            {status?.demo_mode_enabled && <Badge tone="success">Demo Mode ON</Badge>}
          </div>
          <p className="mt-1 text-xs text-[#68756F]">
            Manage the persistent 100-student Indian SaaS demo dataset and global Demo Mode toggle.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            disabled={busy}
            onClick={() => void handleToggle(!(status?.demo_mode_enabled ?? false))}
          >
            {status?.demo_mode_enabled ? 'Turn Demo Mode OFF' : 'Turn Demo Mode ON'}
          </Button>
          <Button size="sm" variant="primary" disabled={busy} onClick={() => void handleGenerate()}>
            <Sparkles className="mr-1.5 h-3.5 w-3.5" />
            Generate Demo Data
          </Button>
          {status?.active_batch_id && (
            <Button
              size="sm"
              variant="secondary"
              disabled={busy}
              onClick={() => setConfirmReset(true)}
            >
              <Trash2 className="mr-1.5 h-3.5 w-3.5 text-red-600" />
              Reset Demo Data
            </Button>
          )}
        </div>
      </div>

      {errorMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">
          <AlertCircle className="h-4 w-4" />
          {errorMsg}
        </div>
      )}
      {successMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-[#CBE6D6] bg-[#EAF5EF] px-4 py-3 text-xs text-[#105D45]">
          <CheckCircle2 className="h-4 w-4" />
          {successMsg}
        </div>
      )}

      {/* Compact Summary Strip */}
      <div className="grid grid-cols-2 divide-y divide-[#E5EBE7] rounded-lg border border-[#E5EBE7] bg-white lg:grid-cols-4 lg:divide-x lg:divide-y-0">
        <div className="px-4 py-3">
          <p className="text-xs text-[#68756F]">Demo Mode</p>
          <p className="mt-0.5 text-sm font-semibold text-[#172B26]">
            {status?.demo_mode_enabled ? 'ON (Demo + Real)' : 'OFF (Real Only)'}
          </p>
        </div>
        <div className="px-4 py-3">
          <p className="text-xs text-[#68756F]">Total Demo Students</p>
          <p className="mt-0.5 text-sm font-semibold text-[#172B26]">
            {status?.total_demo_users ?? 0}
          </p>
        </div>
        <div className="px-4 py-3">
          <p className="text-xs text-[#68756F]">Demo Organizations</p>
          <p className="mt-0.5 text-sm font-semibold text-[#172B26]">
            {status?.organization_count ?? 0}
          </p>
        </div>
        <div className="px-4 py-3">
          <p className="text-xs text-[#68756F]">Active Batch ID</p>
          <p className="mt-0.5 truncate font-mono text-xs font-semibold text-[#172B26]">
            {status?.active_batch_id ?? 'None'}
          </p>
        </div>
      </div>

      {/* Demo Student Directory (visible when Demo Mode is ON) */}
      <Card>
        <div className="flex flex-col gap-3 border-b border-[#E5EBE7] px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[#172B26]">
              Synthetic Indian Student Profiles ({totalStudents})
            </h2>
            <p className="text-xs text-[#68756F]">
              Persisted in PostgreSQL. Hidden automatically when Demo Mode is OFF.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[#68756F]" />
              <input
                type="text"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setOffset(0);
                }}
                placeholder="Search name, email, branch..."
                className="h-8 rounded-md border border-[#E5EBE7] pl-8 pr-3 text-xs"
              />
            </div>
            <select
              value={orgFilter}
              onChange={(e) => {
                setOrgFilter(e.target.value);
                setOffset(0);
              }}
              className="h-8 rounded-md border border-[#E5EBE7] px-2.5 text-xs"
            >
              <option value="all">All Organizations</option>
              <option value="NovaTech Solutions">NovaTech Solutions</option>
              <option value="CloudMatrix Technologies">CloudMatrix Technologies</option>
              <option value="DataSphere Labs">DataSphere Labs</option>
              <option value="Vertex AI Systems">Vertex AI Systems</option>
            </select>
            <Button size="sm" variant="secondary" onClick={() => void loadAll()}>
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
        <CardContent>
          {loading ? (
            <Skeleton className="h-32 w-full" />
          ) : !status?.demo_mode_enabled ? (
            <div className="rounded-lg border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-6 text-center text-xs text-[#68756F]">
              <Database className="mx-auto mb-2 h-5 w-5 text-[#68756F]" />
              Demo Mode is currently <strong>OFF</strong>. Only real customer data is displayed.
              Turn Demo Mode ON to view the 100 synthetic student profiles.
            </div>
          ) : students.length === 0 ? (
            <div className="rounded-lg border border-dashed border-[#E5EBE7] bg-[#F8FAF9] p-6 text-center text-xs text-[#68756F]">
              No demo students found. Click <strong>Generate Demo Data</strong> to create the 100
              profiles.
            </div>
          ) : (
            <div className="space-y-3">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#E5EBE7] text-[#68756F]">
                      <th className="py-2 pr-3 font-medium">Name</th>
                      <th className="py-2 pr-3 font-medium">Synthetic Email</th>
                      <th className="py-2 pr-3 font-medium">Branch / Year</th>
                      <th className="py-2 pr-3 font-medium">Organization</th>
                      <th className="py-2 pr-3 font-medium">Role</th>
                      <th className="py-2 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5EBE7]">
                    {students.map((s) => (
                      <tr key={s.id}>
                        <td className="py-2 pr-3 font-medium text-[#172B26]">{s.full_name}</td>
                        <td className="py-2 pr-3 font-mono text-[#4B5853]">{s.display_email}</td>
                        <td className="py-2 pr-3 text-[#68756F]">
                          {s.academic_branch} ({s.academic_year})
                        </td>
                        <td className="py-2 pr-3 text-[#172B26]">{s.organization_name}</td>
                        <td className="py-2 pr-3 capitalize text-[#4B5853]">{s.assigned_role}</td>
                        <td className="py-2">
                          <Badge tone={s.account_status === 'active' ? 'success' : 'warning'}>
                            {s.account_status}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="flex items-center justify-between text-xs text-[#68756F]">
                <span>
                  Showing {offset + 1}–{Math.min(offset + limit, totalStudents)} of {totalStudents}
                </span>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - limit))}
                  >
                    Previous
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={offset + limit >= totalStudents}
                    onClick={() => setOffset(offset + limit)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Reset Confirmation Modal */}
      {confirmReset && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
          <div className="w-full max-w-md rounded-lg border border-[#E5EBE7] bg-white p-5 shadow-lg">
            <h3 className="text-base font-semibold text-[#172B26]">Reset Demo Data</h3>
            <p className="mt-2 text-xs text-[#68756F]">
              This will delete batch <code className="font-mono">{status?.active_batch_id}</code>{' '}
              ({status?.total_demo_users} demo students and related demo records). Real customer
              records will not be affected.
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <Button size="sm" variant="secondary" onClick={() => setConfirmReset(false)}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" disabled={busy} onClick={() => void handleReset()}>
                Confirm Reset
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
