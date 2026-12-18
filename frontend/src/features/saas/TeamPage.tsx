import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { Link } from 'react-router-dom';
import {
  Activity,
  CheckCircle2,
  Clock,
  Copy,
  Info,
  MailPlus,
  RefreshCw,
  Search,
  ShieldCheck,
  UserCheck,
  Users,
  XCircle,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import { useSaasSession } from '@/hooks/useSaasSession';
import { saasService } from '@/services/saasService';
import type { OrgRoleSlug } from '@/types/saas';

const ROLE_OPTIONS: OrgRoleSlug[] = [
  'org_owner',
  'org_admin',
  'developer',
  'billing_manager',
  'analyst',
];

const INVITABLE_ROLE_OPTIONS: OrgRoleSlug[] = [
  'org_admin',
  'developer',
  'billing_manager',
  'analyst',
];

const ROLE_METADATA: Record<
  OrgRoleSlug,
  { label: string; summary: string; permissions: string }
> = {
  org_owner: {
    label: 'Owner',
    summary: 'Full access to all workspace features and settings.',
    permissions: 'org:manage, team:manage, billing:manage, keys:manage, gateway:use',
  },
  org_admin: {
    label: 'Admin',
    summary: 'Manage team, workspace settings, and API keys.',
    permissions: 'team:manage, keys:manage, providers:manage, gateway:use',
  },
  developer: {
    label: 'Developer',
    summary: 'Access playground, models, and gateway inference.',
    permissions: 'gateway:use, models:read, logs:read',
  },
  billing_manager: {
    label: 'Billing Manager',
    summary: 'Manage plans, invoices, and usage quotas.',
    permissions: 'billing:manage, usage:read',
  },
  analyst: {
    label: 'Analyst',
    summary: 'View usage analytics, cost reports, and logs.',
    permissions: 'analytics:read, logs:read',
  },
};

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Request failed.';
}

function formatDate(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function invitationTone(status: string): 'success' | 'warning' | 'error' | 'neutral' {
  if (status === 'accepted') return 'success';
  if (status === 'pending') return 'warning';
  if (status === 'revoked' || status === 'expired') return 'error';
  return 'neutral';
}

export function TeamPage() {
  const queryClient = useQueryClient();
  const { user, activeOrg } = useSaasSession();
  const orgId = activeOrg?.id ?? '';

  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<OrgRoleSlug>('developer');
  const [inviting, setInviting] = useState(false);
  const [inviteTokenOnce, setInviteTokenOnce] = useState<string | null>(null);

  const [searchTerm, setSearchTerm] = useState('');
  const [roleFilter, setRoleFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [showRoleModal, setShowRoleModal] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: 'success' | 'error'; text: string } | null>(
    null,
  );

  const teamQuery = useQuery({
    queryKey: ['saas', 'team', orgId],
    queryFn: () => saasService.listMembers(orgId),
    enabled: Boolean(orgId),
    retry: false,
  });

  const entitlementsQuery = useQuery({
    queryKey: ['saas', 'entitlements', orgId],
    queryFn: () => saasService.getEntitlements(orgId),
    enabled: Boolean(orgId),
    retry: false,
  });

  const auditQuery = useQuery({
    queryKey: ['saas', 'team-audit', orgId],
    queryFn: () => saasService.listOrgProviderAuditLogs(orgId, 10),
    enabled: Boolean(orgId),
    retry: false,
  });

  const members = teamQuery.data?.members ?? [];
  const invitations = teamQuery.data?.invitations ?? [];

  const filteredMembers = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return members.filter((m) => {
      if (roleFilter !== 'all' && m.role_slug !== roleFilter) return false;
      const status = m.is_active ? 'active' : 'inactive';
      if (statusFilter !== 'all' && status !== statusFilter) return false;
      if (!q) return true;
      return (
        (m.full_name ?? '').toLowerCase().includes(q) ||
        m.email.toLowerCase().includes(q) ||
        m.role_slug.toLowerCase().includes(q)
      );
    });
  }, [members, searchTerm, roleFilter, statusFilter]);

  if (!user || !activeOrg) {
    return (
      <Card>
        <CardContent className="space-y-3 py-8 text-center">
          <p className="text-sm font-medium text-gateway-text">
            Sign in to an organization account to view team members and manage RBAC roles.
          </p>
          <Link to="/account">
            <Button size="sm">Go to Account Sign In</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  const canManageTeam = activeOrg.permissions.includes('team:manage');
  const activeMembersCount = members.filter((m) => m.is_active).length;
  const pendingInvitesCount = invitations.filter((i) => i.status === 'pending').length;
  const maxSeats = entitlementsQuery.data?.max_members;
  const availableSeatsLabel =
    typeof maxSeats === 'number' && maxSeats > 0
      ? `${Math.max(0, maxSeats - members.length)} / ${maxSeats}`
      : `${members.length} used`;

  const handleInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inviteEmail.trim()) {
      setFeedback({ tone: 'error', text: 'Email address is required.' });
      return;
    }
    setInviting(true);
    setFeedback(null);
    setInviteTokenOnce(null);
    try {
      const res = await saasService.inviteMember(orgId, {
        email: inviteEmail.trim(),
        role_slug: inviteRole,
      });
      setInviteTokenOnce(res.invitation_token_once);
      setInviteEmail('');
      await queryClient.invalidateQueries({ queryKey: ['saas', 'team', orgId] });
      setFeedback({ tone: 'success', text: res.notice });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setInviting(false);
    }
  };

  const handleRoleChange = async (memberId: string, roleSlug: OrgRoleSlug) => {
    setBusyId(memberId);
    setFeedback(null);
    try {
      await saasService.updateMemberRole(orgId, memberId, roleSlug);
      await queryClient.invalidateQueries({ queryKey: ['saas', 'team', orgId] });
      setFeedback({ tone: 'success', text: `Updated member role to ${roleSlug}.` });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const handleResendInvite = async (invId: string) => {
    setBusyId(invId);
    setFeedback(null);
    try {
      const res = await saasService.resendInvitation(orgId, invId);
      await queryClient.invalidateQueries({ queryKey: ['saas', 'team', orgId] });
      setFeedback({
        tone: 'success',
        text: `Invitation resent (${res.delivery_status ?? 'queued'}).`,
      });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const handleRevokeInvite = async (invId: string) => {
    setBusyId(invId);
    setFeedback(null);
    try {
      await saasService.revokeInvitation(orgId, invId);
      await queryClient.invalidateQueries({ queryKey: ['saas', 'team', orgId] });
      setFeedback({ tone: 'success', text: 'Invitation revoked.' });
    } catch (err) {
      setFeedback({ tone: 'error', text: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6 pb-6">
      {/* Page Header */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-100 text-emerald-700">
            <Users className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              Team Members &amp; Role-Based Access
            </h1>
            <p className="mt-0.5 text-xs text-slate-500">
              Manage your team, assign roles, and control access to your organization workspace.
            </p>
          </div>
        </div>
        <div className="inline-flex items-center gap-2 self-start rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800 sm:self-auto">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
          Workspace: <span className="font-semibold">{activeOrg.name}</span>
          <span className="text-emerald-600">({activeOrg.role})</span>
        </div>
      </div>

      {/* 4 Overview Metric Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="flex items-center gap-3.5 p-4">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700">
              <Users className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500">Total Members</p>
              <p className="text-lg font-bold text-slate-900">
                {teamQuery.isLoading ? '—' : members.length}
              </p>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="flex items-center gap-3.5 p-4">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700">
              <UserCheck className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500">Active Members</p>
              <p className="text-lg font-bold text-slate-900">
                {teamQuery.isLoading ? '—' : activeMembersCount}
              </p>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="flex items-center gap-3.5 p-4">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
              <Clock className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500">Pending Invitations</p>
              <p className="text-lg font-bold text-slate-900">
                {teamQuery.isLoading ? '—' : pendingInvitesCount}
              </p>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs">
          <CardContent className="flex items-center gap-3.5 p-4">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700">
              <CheckCircle2 className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500">Available Seats</p>
              <p className="text-lg font-bold text-slate-900">
                {teamQuery.isLoading ? '—' : availableSeatsLabel}
              </p>
            </div>
          </CardContent>
        </Card>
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

      {/* Invite Team Member Card */}
      <Card className="border-slate-200/90 shadow-xs">
        <CardContent className="grid grid-cols-1 gap-6 p-5 lg:grid-cols-12 lg:items-center">
          <div className="lg:col-span-7">
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                <MailPlus className="h-4 w-4" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Invite Team Member</h2>
                <p className="text-xs text-slate-500">
                  Add team members to your organization workspace with appropriate roles.
                </p>
              </div>
            </div>

            <form
              onSubmit={handleInvite}
              className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:items-center"
            >
              <input
                type="email"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="Enter email address (e.g. user@company.com)"
                disabled={!canManageTeam || inviting}
                className="h-9 flex-1 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600 disabled:bg-slate-50"
              />
              <select
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value as OrgRoleSlug)}
                disabled={!canManageTeam || inviting}
                className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600 disabled:bg-slate-50"
              >
                {INVITABLE_ROLE_OPTIONS.map((role) => (
                  <option key={role} value={role}>
                    {ROLE_METADATA[role].label} ({role})
                  </option>
                ))}
              </select>
              <Button type="submit" size="sm" disabled={!canManageTeam || inviting}>
                <MailPlus className="mr-1.5 h-3.5 w-3.5" />
                {inviting ? 'Sending...' : 'Send Invitation'}
              </Button>
            </form>

            {inviteTokenOnce && (
              <div className="mt-3 flex flex-col justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 sm:flex-row sm:items-center">
                <div className="min-w-0">
                  <p className="text-[11px] font-semibold text-emerald-900">
                    One-time invitation token generated:
                  </p>
                  <code className="block break-all font-mono text-[11px] text-emerald-800">
                    {inviteTokenOnce}
                  </code>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => navigator.clipboard.writeText(inviteTokenOnce)}
                >
                  <Copy className="mr-1 h-3 w-3" /> Copy
                </Button>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/50 p-4 lg:col-span-5">
            <div className="flex items-start gap-2.5">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
              <div>
                <h3 className="text-xs font-semibold text-slate-900">Role Options</h3>
                <p className="mt-1 text-[11px] leading-relaxed text-slate-600">
                  Assign roles like Admin, Developer, Billing Manager, or Analyst based on your
                  team&apos;s needs.
                </p>
                <button
                  type="button"
                  onClick={() => setShowRoleModal((v) => !v)}
                  className="mt-2 text-xs font-semibold text-emerald-700 hover:underline"
                >
                  {showRoleModal ? 'Hide Role Permissions ↑' : 'View Role Permissions →'}
                </button>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Members & Invitation Ledger */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Members Table */}
        <Card className="border-slate-200/90 shadow-xs lg:col-span-7">
          <CardContent className="p-5">
            <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Members</h2>
                <p className="text-xs text-slate-500">
                  Manage existing team members and their roles.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-slate-400" />
                  <input
                    type="text"
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    placeholder="Search members..."
                    className="h-8 w-40 rounded-lg border border-slate-300 bg-white pr-2.5 pl-8 text-xs text-slate-900 focus:border-emerald-600 focus:outline-none"
                  />
                </div>
                <select
                  value={roleFilter}
                  onChange={(e) => setRoleFilter(e.target.value)}
                  className="h-8 rounded-lg border border-slate-300 bg-white px-2 text-xs text-slate-700"
                >
                  <option value="all">All Roles</option>
                  {ROLE_OPTIONS.map((r) => (
                    <option key={r} value={r}>
                      {ROLE_METADATA[r].label}
                    </option>
                  ))}
                </select>
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="h-8 rounded-lg border border-slate-300 bg-white px-2 text-xs text-slate-700"
                >
                  <option value="all">All Status</option>
                  <option value="active">Active</option>
                  <option value="inactive">Inactive</option>
                </select>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => teamQuery.refetch()}
                  disabled={teamQuery.isFetching}
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${teamQuery.isFetching ? 'animate-spin' : ''}`}
                  />
                </Button>
              </div>
            </div>

            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3.5 py-2.5">Name</th>
                    <th className="px-3.5 py-2.5">Email</th>
                    <th className="px-3.5 py-2.5">Role</th>
                    <th className="px-3.5 py-2.5">Status</th>
                    <th className="px-3.5 py-2.5">Joined On</th>
                    <th className="px-3.5 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {teamQuery.isLoading ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-xs text-slate-500">
                        Loading team members...
                      </td>
                    </tr>
                  ) : teamQuery.isError ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-xs text-rose-700">
                        {getErrorMessage(teamQuery.error)}
                      </td>
                    </tr>
                  ) : filteredMembers.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-xs text-slate-500">
                        No members match the current filter.
                      </td>
                    </tr>
                  ) : (
                    filteredMembers.map((m) => (
                      <tr key={m.id} className="hover:bg-slate-50/60">
                        <td className="px-3.5 py-2.5 font-medium text-slate-900">
                          {m.full_name || m.email.split('@')[0]}
                          {m.user_id === user.id && (
                            <span className="ml-1.5 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                              You
                            </span>
                          )}
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-600">{m.email}</td>
                        <td className="px-3.5 py-2.5">
                          {canManageTeam && m.role_slug !== 'org_owner' ? (
                            <select
                              value={m.role_slug}
                              disabled={busyId === m.id}
                              onChange={(e) =>
                                handleRoleChange(m.id, e.target.value as OrgRoleSlug)
                              }
                              className="h-7 rounded border border-slate-200 bg-white px-1.5 text-[11px] text-slate-800"
                            >
                              {INVITABLE_ROLE_OPTIONS.map((r) => (
                                <option key={r} value={r}>
                                  {ROLE_METADATA[r].label}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <Badge tone="neutral">
                              {ROLE_METADATA[m.role_slug as OrgRoleSlug]?.label ?? m.role_slug}
                            </Badge>
                          )}
                        </td>
                        <td className="px-3.5 py-2.5">
                          <Badge tone={m.is_active ? 'success' : 'neutral'}>
                            {m.is_active ? 'Active' : 'Inactive'}
                          </Badge>
                        </td>
                        <td className="px-3.5 py-2.5 text-slate-500">
                          {formatDate(m.joined_at)}
                        </td>
                        <td className="px-3.5 py-2.5 text-right">
                          <span className="text-[11px] text-slate-400">—</span>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>

        {/* Invitation Ledger */}
        <Card className="border-slate-200/90 shadow-xs lg:col-span-5">
          <CardContent className="p-5">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Invitation Ledger</h2>
              <p className="text-xs text-slate-500">Track pending and past invitations.</p>
            </div>

            <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                <thead className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3 py-2.5">Email</th>
                    <th className="px-3 py-2.5">Role</th>
                    <th className="px-3 py-2.5">Status</th>
                    <th className="px-3 py-2.5">Expires</th>
                    <th className="px-3 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {invitations.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-8 text-center text-xs text-slate-500">
                        No invitations recorded yet.
                      </td>
                    </tr>
                  ) : (
                    invitations.map((inv) => (
                      <tr key={inv.id} className="hover:bg-slate-50/60">
                        <td className="px-3 py-2.5 font-medium text-slate-900">{inv.email}</td>
                        <td className="px-3 py-2.5 text-slate-600">
                          {ROLE_METADATA[inv.role_slug as OrgRoleSlug]?.label ?? inv.role_slug}
                        </td>
                        <td className="px-3 py-2.5">
                          <Badge tone={invitationTone(inv.status)}>{inv.status}</Badge>
                        </td>
                        <td className="px-3 py-2.5 text-slate-500">
                          {formatDate(inv.expires_at)}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          {canManageTeam && inv.status === 'pending' ? (
                            <div className="inline-flex items-center gap-1">
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busyId === inv.id}
                                onClick={() => handleResendInvite(inv.id)}
                                title="Resend invitation"
                              >
                                <RefreshCw className="h-3.5 w-3.5 text-emerald-700" />
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busyId === inv.id}
                                onClick={() => handleRevokeInvite(inv.id)}
                                title="Revoke invitation"
                              >
                                <XCircle className="h-3.5 w-3.5 text-rose-600" />
                              </Button>
                            </div>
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
      </div>

      {/* Roles & Permissions + Recent Access Activity */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="border-slate-200/90 shadow-xs lg:col-span-7">
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Roles &amp; Permissions</h2>
                <p className="text-xs text-slate-500">
                  Understand what each backend role can access and do.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowRoleModal((v) => !v)}
                className="text-xs font-semibold text-emerald-700 hover:underline"
              >
                {showRoleModal ? 'Hide Details' : 'View Details →'}
              </button>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {ROLE_OPTIONS.map((r) => (
                <div
                  key={r}
                  className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5"
                >
                  <p className="text-xs font-semibold text-slate-900">{ROLE_METADATA[r].label}</p>
                  <p className="mt-1 text-[11px] leading-snug text-slate-600">
                    {ROLE_METADATA[r].summary}
                  </p>
                  {showRoleModal && (
                    <p className="mt-2 font-mono text-[10px] text-emerald-800">
                      {ROLE_METADATA[r].permissions}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90 shadow-xs lg:col-span-5">
          <CardContent className="p-5">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-emerald-700" />
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Recent Access Activity</h2>
                <p className="text-xs text-slate-500">Track important team and access events.</p>
              </div>
            </div>

            <div className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">
              {auditQuery.isLoading ? (
                <div className="px-4 py-6 text-center text-xs text-slate-500">
                  Loading audit activity...
                </div>
              ) : (auditQuery.data?.items ?? []).length === 0 ? (
                <div className="px-4 py-6 text-center text-xs text-slate-500">
                  No recent access events recorded.
                </div>
              ) : (
                (auditQuery.data?.items ?? []).slice(0, 5).map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium text-slate-900">{ev.action}</p>
                      <p className="truncate text-[11px] text-slate-500">
                        {ev.detail ?? 'system'}
                      </p>
                    </div>
                    <span className="shrink-0 text-[11px] text-slate-400">
                      {formatDate(ev.created_at)}
                    </span>
                  </div>
                ))
              )}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Security Footer */}
      <div className="flex flex-col justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600 sm:flex-row sm:items-center">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-700" />
          <span>
            <strong className="text-slate-900">Tenant Isolated &amp; RBAC Enforced:</strong>{' '}
            Organization memberships and invitations are isolated per tenant.
          </span>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-[11px] font-medium text-emerald-800">
          <ShieldCheck className="h-3.5 w-3.5" /> Zero-Paid Policy Enforced ($0.00)
        </span>
      </div>
    </div>
  );
}
