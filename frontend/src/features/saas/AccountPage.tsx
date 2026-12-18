import { useState } from 'react';
import axios from 'axios';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  CheckCircle2,
  Download,
  Globe,
  History,
  KeyRound,
  Laptop,
  LogOut,
  Mail,
  Pencil,
  RefreshCw,
  ShieldCheck,
  UserPlus,
} from 'lucide-react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { useSaasSession } from '@/hooks/useSaasSession';
import { saasService } from '@/services/saasService';

function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const msg = (err.response?.data as { error?: { message?: string } } | undefined)?.error?.message;
    if (msg) return msg;
  }
  return err instanceof Error ? err.message : 'Request failed.';
}

export function AccountPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, activeOrg, isLoading, applyAuthSession, logout, refetch } =
    useSaasSession();

  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [orgName, setOrgName] = useState('');
  const [resetEmail, setResetEmail] = useState('');
  const [inviteToken, setInviteToken] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  // Profile edit state
  const [editingProfile, setEditingProfile] = useState(false);
  const [editFullName, setEditFullName] = useState('');

  // Change password state
  const [changingPassword, setChangingPassword] = useState(false);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [revokeOthersOnPwdChange, setRevokeOthersOnPwdChange] = useState(true);

  // Confirm revoke-others state
  const [confirmRevokeOthers, setConfirmRevokeOthers] = useState(false);

  // Org Admin Session Administration state
  const isOrgAdmin = activeOrg?.role === 'org_owner' || activeOrg?.role === 'org_admin';
  const [adminSessionStatus, setAdminSessionStatus] = useState<'active' | 'expired' | 'revoked' | 'all'>('active');
  const [adminSessionSearch, setAdminSessionSearch] = useState('');

  const sessionsQuery = useQuery({
    queryKey: ['saas', 'sessions', user?.id],
    queryFn: () => saasService.listSessions(),
    enabled: Boolean(user),
    retry: false,
  });

  const orgSessionsQuery = useQuery({
    queryKey: ['saas', 'org-sessions', activeOrg?.id, adminSessionStatus, adminSessionSearch],
    queryFn: () =>
      saasService.listOrgSessions(activeOrg!.id, {
        status: adminSessionStatus,
        search: adminSessionSearch.trim() || undefined,
        limit: 15,
      }),
    enabled: Boolean(user && activeOrg && isOrgAdmin),
    retry: false,
  });

  const activityQuery = useQuery({
    queryKey: ['saas', 'activity', user?.id],
    queryFn: () => saasService.getSecurityActivity({ limit: 8, offset: 0 }),
    enabled: Boolean(user),
    retry: false,
  });

  const handleSubmitAuth = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      if (mode === 'register') {
        const res = await saasService.register({
          email,
          full_name: fullName,
          password,
          organization_name: orgName.trim() || undefined,
        });
        applyAuthSession(res);
        setNoticeMsg(
          `Registered ${res.user.email} and created workspace "${res.active_organization?.name ?? ''}". Verification delivery: ${res.email_verification_status}.`,
        );
      } else {
        const res = await saasService.login({ email, password });
        applyAuthSession(res);
        setNoticeMsg(`Signed in as ${res.user.email}.`);
      }
      setPassword('');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleResetRequest = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await saasService.requestPasswordReset(resetEmail);
      setNoticeMsg(`${res.detail} (Status: ${res.delivery_status})`);
      setResetEmail('');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleAcceptInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await saasService.acceptInvitation(inviteToken.trim());
      setInviteToken('');
      setNoticeMsg(`Joined "${res.name}" as ${res.role}.`);
      await refetch();
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleResendVerification = async () => {
    if (!user) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await saasService.resendVerification(user.email);
      setNoticeMsg(`${res.detail} (${res.delivery_status})`);
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editFullName.trim() || editFullName.trim().length < 2) {
      setErrorMsg('Full name must be at least 2 characters.');
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await saasService.updateProfile(editFullName.trim());
      await refetch();
      void queryClient.invalidateQueries({ queryKey: ['saas', 'activity'] });
      setEditingProfile(false);
      setNoticeMsg('Profile updated successfully.');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setNoticeMsg(null);
    if (newPassword !== confirmNewPassword) {
      setErrorMsg('New passwords do not match.');
      return;
    }
    if (newPassword.length < 8) {
      setErrorMsg('New password must be at least 8 characters.');
      return;
    }
    setSubmitting(true);
    try {
      const res = await saasService.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
        revoke_other_sessions: revokeOthersOnPwdChange,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmNewPassword('');
      setChangingPassword(false);
      void queryClient.invalidateQueries({ queryKey: ['saas', 'sessions'] });
      void queryClient.invalidateQueries({ queryKey: ['saas', 'activity'] });
      setNoticeMsg(
        `Password updated. Revoked ${res.sessions_revoked} other active session(s).`,
      );
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevokeSession = async (sessionId: string, isCurrent: boolean) => {
    setSubmitting(true);
    setErrorMsg(null);
    try {
      if (isCurrent) {
        await logout();
        return;
      }
      await saasService.revokeSession(sessionId);
      await sessionsQuery.refetch();
      void queryClient.invalidateQueries({ queryKey: ['saas', 'activity'] });
      setNoticeMsg('Session revoked.');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevokeOtherSessions = async () => {
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await saasService.revokeOtherSessions();
      setConfirmRevokeOthers(false);
      await sessionsQuery.refetch();
      void queryClient.invalidateQueries({ queryKey: ['saas', 'activity'] });
      setNoticeMsg(`Revoked ${res.revoked_count} other active session(s).`);
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleDownloadAccountData = async () => {
    if (!user) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const payload = await saasService.exportAccountData();
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `useready-account-${user.id.slice(0, 8)}.json`;
      a.click();
      URL.revokeObjectURL(url);
      void queryClient.invalidateQueries({ queryKey: ['saas', 'activity'] });
      setNoticeMsg('Account data exported and recorded in security activity.');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleAdminRevokeSession = async (sessionId: string) => {
    if (!activeOrg) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await saasService.revokeOrgSession(activeOrg.id, sessionId);
      await orgSessionsQuery.refetch();
      await sessionsQuery.refetch();
      void queryClient.invalidateQueries({ queryKey: ['saas', 'activity'] });
      setNoticeMsg('Member session revoked.');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const language = typeof navigator !== 'undefined' ? navigator.language : 'en-US';
  const sessions = sessionsQuery.data ?? [];
  const activityItems = activityQuery.data?.items ?? [];

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-col gap-3 rounded-xl border border-gateway-border bg-gateway-card px-5 py-3.5 shadow-sm sm:flex-row sm:items-center sm:justify-between">
        <div>
          <span className="inline-flex items-center rounded-full bg-gateway-soft px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-gateway-primary">
            SaaS Workspace · Account Management
          </span>
          <h1 className="mt-1 text-xl font-semibold tracking-tight text-gateway-text">
            Account &amp; Session
          </h1>
          <p className="mt-0.5 text-xs text-gateway-muted">
            Manage your identity, account security, and authenticated sessions
          </p>
        </div>
        {user && (
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center gap-2 rounded-lg border border-gateway-border bg-gateway-bg px-3 py-1.5 text-xs">
              <ShieldCheck className="h-4 w-4 text-gateway-primary" />
              <span className="font-medium text-gateway-text">
                {user.is_email_verified ? 'Verified Account' : 'Email Unverified'}
              </span>
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => navigate('/security/access-control')}
              icon={<ArrowRight className="h-3.5 w-3.5" />}
            >
              View Security Activity
            </Button>
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="rounded-card border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#B91C1C]">
          {errorMsg}
        </div>
      )}
      {noticeMsg && (
        <div className="rounded-card border border-[#BBF7D0] bg-[#ECFDF3] px-4 py-3 text-xs text-[#15803D]">
          {noticeMsg}
        </div>
      )}

      {user ? (
        <div className="grid gap-4 lg:grid-cols-12">
          {/* Account Profile */}
          <Card className="lg:col-span-7">
            <CardHeader
              title="Account Profile"
              subtitle="Your personal and organization details"
              action={
                <Button
                  variant="outline"
                  size="sm"
                  icon={<Pencil className="h-3.5 w-3.5" />}
                  onClick={() => {
                    setEditFullName(user.full_name);
                    setEditingProfile((prev) => !prev);
                  }}
                >
                  {editingProfile ? 'Cancel' : 'Edit Profile'}
                </Button>
              }
            />
            <CardContent className="space-y-4">
              <div className="flex flex-col gap-5 sm:flex-row sm:items-center">
                <div className="relative h-20 w-20 shrink-0 overflow-hidden rounded-full border-2 border-gateway-primary/20 bg-gateway-primary">
                  <img
                    src="/profile-avatar.jpg"
                    alt={user.full_name}
                    className="h-full w-full object-cover"
                  />
                </div>
                <div className="grid flex-1 gap-3 text-xs sm:grid-cols-2">
                  <div>
                    <p className="text-[11px] font-medium text-gateway-muted">Full Name</p>
                    <p className="mt-0.5 font-semibold text-gateway-text">{user.full_name}</p>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-gateway-muted">Email Address</p>
                    <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
                      <span className="font-medium text-gateway-text">{user.email}</span>
                      <Badge tone={user.is_email_verified ? 'success' : 'warning'} dot>
                        {user.is_email_verified ? 'Verified' : 'Unverified'}
                      </Badge>
                    </div>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-gateway-muted">Organization</p>
                    <p className="mt-0.5 font-medium text-gateway-text">
                      {activeOrg?.name ?? 'Personal Workspace'}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-gateway-muted">Role</p>
                    <div className="mt-0.5">
                      <Badge tone="primary">{activeOrg?.role ?? 'member'}</Badge>
                    </div>
                  </div>
                </div>
              </div>

              {editingProfile && (
                <form
                  onSubmit={handleSaveProfile}
                  className="flex flex-wrap items-end gap-2 rounded-lg border border-gateway-border bg-gateway-bg/60 p-3"
                >
                  <div className="min-w-[200px] flex-1">
                    <label className="mb-1 block text-[11px] font-medium text-gateway-text">
                      Full Name
                    </label>
                    <input
                      type="text"
                      required
                      minLength={2}
                      maxLength={120}
                      value={editFullName}
                      onChange={(e) => setEditFullName(e.target.value)}
                      className="w-full rounded-control border border-gateway-border bg-white px-3 py-1.5 text-xs text-gateway-text focus:border-gateway-primary focus:outline-none"
                    />
                  </div>
                  <Button type="submit" size="sm" disabled={submitting}>
                    {submitting ? 'Saving...' : 'Save Name'}
                  </Button>
                </form>
              )}
            </CardContent>
          </Card>

          {/* Security Settings */}
          <Card className="lg:col-span-5">
            <CardHeader
              title="Security Settings"
              subtitle="Password and email verification controls"
            />
            <CardContent className="space-y-2.5 text-xs">
              <div className="flex items-center justify-between rounded-lg border border-gateway-border bg-gateway-bg/60 px-3 py-2.5">
                <div>
                  <p className="font-semibold text-gateway-text">Password</p>
                  <p className="text-[11px] text-gateway-muted">
                    Update your account password securely
                  </p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setChangingPassword((prev) => !prev)}
                >
                  {changingPassword ? 'Cancel' : 'Change'}
                </Button>
              </div>

              {changingPassword && (
                <form
                  onSubmit={handleChangePassword}
                  className="space-y-2 rounded-lg border border-gateway-border bg-gateway-bg/60 p-3"
                >
                  <input
                    type="password"
                    required
                    placeholder="Current password"
                    value={currentPassword}
                    onChange={(e) => setCurrentPassword(e.target.value)}
                    className="w-full rounded-control border border-gateway-border bg-white px-3 py-1.5 text-xs focus:border-gateway-primary focus:outline-none"
                  />
                  <input
                    type="password"
                    required
                    minLength={8}
                    placeholder="New password (min 8 chars)"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    className="w-full rounded-control border border-gateway-border bg-white px-3 py-1.5 text-xs focus:border-gateway-primary focus:outline-none"
                  />
                  <input
                    type="password"
                    required
                    minLength={8}
                    placeholder="Confirm new password"
                    value={confirmNewPassword}
                    onChange={(e) => setConfirmNewPassword(e.target.value)}
                    className="w-full rounded-control border border-gateway-border bg-white px-3 py-1.5 text-xs focus:border-gateway-primary focus:outline-none"
                  />
                  <label className="flex items-center gap-2 text-[11px] text-gateway-muted">
                    <input
                      type="checkbox"
                      checked={revokeOthersOnPwdChange}
                      onChange={(e) => setRevokeOthersOnPwdChange(e.target.checked)}
                    />
                    Sign out all other active sessions
                  </label>
                  <Button type="submit" size="sm" disabled={submitting}>
                    {submitting ? 'Updating...' : 'Update Password'}
                  </Button>
                </form>
              )}

              <div className="flex items-center justify-between rounded-lg border border-gateway-border bg-gateway-bg/60 px-3 py-2.5">
                <div>
                  <p className="font-semibold text-gateway-text">Email Verification</p>
                  <p className="text-[11px] text-gateway-muted">
                    {user.is_email_verified
                      ? 'Email address is verified'
                      : 'Verify your email for full security'}
                  </p>
                </div>
                {user.is_email_verified ? (
                  <Badge tone="success" dot>
                    Verified
                  </Badge>
                ) : (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={submitting}
                    onClick={() => void handleResendVerification()}
                  >
                    Resend
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>

          {/* Active Sessions & Devices */}
          <Card className="lg:col-span-7">
            <CardHeader
              title="Active Sessions & Devices"
              subtitle="Persisted revocable sessions for your account"
              action={
                <div className="flex flex-wrap items-center gap-2">
                  {sessions.length > 1 && !confirmRevokeOthers && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setConfirmRevokeOthers(true)}
                    >
                      Sign Out All Other Devices
                    </Button>
                  )}
                  {confirmRevokeOthers && (
                    <div className="flex items-center gap-1.5">
                      <Button
                        size="sm"
                        disabled={submitting}
                        onClick={() => void handleRevokeOtherSessions()}
                      >
                        Confirm
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setConfirmRevokeOthers(false)}
                      >
                        Cancel
                      </Button>
                    </div>
                  )}
                  <Button
                    variant="outline"
                    size="sm"
                    icon={<RefreshCw className={`h-3.5 w-3.5 ${sessionsQuery.isFetching ? 'animate-spin' : ''}`} />}
                    onClick={() => void sessionsQuery.refetch()}
                  >
                    Refresh
                  </Button>
                </div>
              }
            />
            <CardContent>
              {sessionsQuery.isLoading ? (
                <p className="text-xs text-gateway-muted">Loading active sessions...</p>
              ) : sessions.length === 0 ? (
                <p className="text-xs text-gateway-muted">No active sessions found.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-gateway-border text-[11px] font-semibold uppercase tracking-wider text-gateway-muted">
                        <th className="pb-2">Session</th>
                        <th className="pb-2">Created</th>
                        <th className="pb-2">Expires</th>
                        <th className="pb-2 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sessions.map((s) => (
                        <tr key={s.id} className="border-b border-gateway-border/60">
                          <td className="py-2.5 font-medium text-gateway-text">
                            <span className="inline-flex items-center gap-1.5">
                              <Laptop className="h-3.5 w-3.5 text-gateway-primary" />
                              {s.is_current ? (
                                <Badge tone="success" dot>
                                  Current Session
                                </Badge>
                              ) : (
                                <span>Session {s.id.slice(0, 8)}</span>
                              )}
                            </span>
                          </td>
                          <td className="py-2.5 text-gateway-muted">
                            {new Date(s.created_at).toLocaleString()}
                          </td>
                          <td className="py-2.5 text-gateway-muted">
                            {new Date(s.expires_at).toLocaleDateString()}
                          </td>
                          <td className="py-2.5 text-right">
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={submitting}
                              onClick={() => void handleRevokeSession(s.id, s.is_current)}
                            >
                              {s.is_current ? 'Sign Out' : 'Revoke'}
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Login & Security Activity */}
          <Card className="lg:col-span-5">
            <CardHeader
              title="Login & Security Activity"
              subtitle="Persisted account security events"
            />
            <CardContent className="space-y-2 text-xs">
              {activityQuery.isLoading ? (
                <p className="text-gateway-muted">Loading security events...</p>
              ) : activityItems.length === 0 ? (
                <p className="text-gateway-muted">No security events recorded yet.</p>
              ) : (
                activityItems.slice(0, 4).map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-gateway-border bg-gateway-bg/60 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium text-gateway-text">{ev.action}</p>
                      <p className="truncate text-[11px] text-gateway-muted">
                        {new Date(ev.created_at).toLocaleString()}
                      </p>
                    </div>
                    <Badge tone="neutral">Audit</Badge>
                  </div>
                ))
              )}
              <Link
                to="/security/access-control"
                className="inline-flex items-center gap-1 pt-1 text-xs font-medium text-gateway-primary hover:underline"
              >
                <History className="h-3.5 w-3.5" />
                View Full Activity Log →
              </Link>
            </CardContent>
          </Card>

          {/* Account Preferences */}
          <Card className="lg:col-span-7">
            <CardHeader
              title="Account Preferences"
              subtitle="Browser-detected locale settings"
            />
            <CardContent className="grid gap-3 text-xs sm:grid-cols-2">
              <div className="flex items-center gap-2.5 rounded-lg border border-gateway-border bg-gateway-bg/60 px-3 py-2.5">
                <Globe className="h-4 w-4 text-gateway-primary" />
                <div>
                  <p className="text-[11px] text-gateway-muted">Time Zone</p>
                  <p className="font-medium text-gateway-text">{timezone}</p>
                </div>
              </div>
              <div className="flex items-center gap-2.5 rounded-lg border border-gateway-border bg-gateway-bg/60 px-3 py-2.5">
                <Mail className="h-4 w-4 text-gateway-primary" />
                <div>
                  <p className="text-[11px] text-gateway-muted">Language</p>
                  <p className="font-medium text-gateway-text">{language}</p>
                </div>
              </div>
            </CardContent>
          </Card>

          {/* Additional Actions */}
          <Card className="lg:col-span-5">
            <CardHeader
              title="Additional Actions"
              subtitle="Export your persisted account metadata"
            />
            <CardContent className="flex flex-wrap gap-2.5">
              <Button
                variant="outline"
                size="sm"
                disabled={submitting}
                icon={<Download className="h-3.5 w-3.5" />}
                onClick={() => void handleDownloadAccountData()}
              >
                Download Account Data (JSON)
              </Button>
              <Button
                variant="outline"
                size="sm"
                icon={<UserPlus className="h-3.5 w-3.5" />}
                onClick={() => navigate('/team')}
              >
                Team &amp; Invitations
              </Button>
              <Button
                variant="outline"
                size="sm"
                icon={<LogOut className="h-3.5 w-3.5" />}
                onClick={() => void logout()}
              >
                Sign Out
              </Button>
            </CardContent>
          </Card>

          {/* Organization Admin: Session Administration */}
          {isOrgAdmin && activeOrg && (
            <Card className="lg:col-span-12">
              <CardHeader
                title="Session Administration"
                subtitle={`Manage active and historical sessions for ${activeOrg.name} members`}
                action={
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      value={adminSessionSearch}
                      onChange={(e) => setAdminSessionSearch(e.target.value)}
                      placeholder="Search member name or email..."
                      className="rounded-control border border-gateway-border bg-gateway-bg px-2.5 py-1 text-xs text-gateway-text focus:border-gateway-primary focus:outline-none"
                    />
                    <select
                      aria-label="Filter member sessions by status"
                      value={adminSessionStatus}
                      onChange={(e) =>
                        setAdminSessionStatus(
                          e.target.value as 'active' | 'expired' | 'revoked' | 'all',
                        )
                      }
                      className="rounded-control border border-gateway-border bg-gateway-bg px-2.5 py-1 text-xs text-gateway-text focus:border-gateway-primary focus:outline-none"
                    >
                      <option value="active">Active</option>
                      <option value="expired">Expired</option>
                      <option value="revoked">Revoked</option>
                      <option value="all">All</option>
                    </select>
                  </div>
                }
              />
              <CardContent>
                {orgSessionsQuery.isLoading ? (
                  <p className="text-xs text-gateway-muted">Loading organization sessions...</p>
                ) : (orgSessionsQuery.data?.items.length ?? 0) === 0 ? (
                  <p className="text-xs text-gateway-muted">
                    No matching organization member sessions found.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-gateway-border text-[11px] font-semibold uppercase tracking-wider text-gateway-muted">
                          <th className="pb-2">Member</th>
                          <th className="pb-2">Status</th>
                          <th className="pb-2">Created</th>
                          <th className="pb-2">Expires</th>
                          <th className="pb-2 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {orgSessionsQuery.data?.items.map((item) => (
                          <tr key={item.id} className="border-b border-gateway-border/60">
                            <td className="py-2.5">
                              <p className="font-medium text-gateway-text">{item.user_name}</p>
                              <p className="text-[11px] text-gateway-muted">{item.user_email}</p>
                            </td>
                            <td className="py-2.5">
                              <Badge
                                tone={
                                  item.status === 'current' || item.status === 'active'
                                    ? 'success'
                                    : item.status === 'revoked'
                                      ? 'error'
                                      : 'warning'
                                }
                                dot
                              >
                                {item.status}
                              </Badge>
                            </td>
                            <td className="py-2.5 text-gateway-muted">
                              {new Date(item.created_at).toLocaleString()}
                            </td>
                            <td className="py-2.5 text-gateway-muted">
                              {new Date(item.expires_at).toLocaleDateString()}
                            </td>
                            <td className="py-2.5 text-right">
                              {!item.is_revoked && !item.is_current && (
                                <Button
                                  variant="outline"
                                  size="sm"
                                  disabled={submitting}
                                  onClick={() => void handleAdminRevokeSession(item.id)}
                                >
                                  Revoke
                                </Button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader
              title={mode === 'login' ? 'Sign In to Workspace' : 'Create SaaS Account'}
              subtitle={
                mode === 'login'
                  ? 'Authenticate with your scrypt-secured account credentials.'
                  : 'Register a developer account and initialize your default organization.'
              }
              action={
                <div className="flex gap-1 rounded-control border border-gateway-border bg-gateway-bg p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setMode('login')}
                    className={`rounded px-2.5 py-1 font-medium ${
                      mode === 'login'
                        ? 'bg-gateway-card text-gateway-primary shadow-sm'
                        : 'text-gateway-muted'
                    }`}
                  >
                    Sign In
                  </button>
                  <button
                    type="button"
                    onClick={() => setMode('register')}
                    className={`rounded px-2.5 py-1 font-medium ${
                      mode === 'register'
                        ? 'bg-gateway-card text-gateway-primary shadow-sm'
                        : 'text-gateway-muted'
                    }`}
                  >
                    Register
                  </button>
                </div>
              }
            />
            <CardContent>
              <form onSubmit={handleSubmitAuth} className="space-y-3">
                {mode === 'register' && (
                  <>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-gateway-text">
                        Full Name
                      </label>
                      <input
                        type="text"
                        required
                        minLength={2}
                        value={fullName}
                        onChange={(e) => setFullName(e.target.value)}
                        placeholder="Jane Doe"
                        className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-gateway-text">
                        Organization Name (optional)
                      </label>
                      <input
                        type="text"
                        value={orgName}
                        onChange={(e) => setOrgName(e.target.value)}
                        placeholder="Acme AI Platform"
                        className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                      />
                    </div>
                  </>
                )}

                <div>
                  <label className="mb-1 block text-xs font-medium text-gateway-text">
                    Work Email
                  </label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="developer@company.com"
                    className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-gateway-text">
                    Password (min 8 chars)
                  </label>
                  <input
                    type="password"
                    required
                    minLength={8}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••••••"
                    className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                  />
                </div>

                <Button
                  type="submit"
                  size="sm"
                  disabled={submitting || isLoading}
                  icon={
                    mode === 'login' ? (
                      <KeyRound className="h-3.5 w-3.5" />
                    ) : (
                      <UserPlus className="h-3.5 w-3.5" />
                    )
                  }
                >
                  {submitting
                    ? 'Processing...'
                    : mode === 'login'
                      ? 'Sign In'
                      : 'Create Account & Workspace'}
                </Button>
              </form>
            </CardContent>
          </Card>

          <div className="space-y-6">
            <Card>
              <CardHeader
                title="Password Reset"
                subtitle="Queues a single-use reset token via SMTP."
              />
              <CardContent>
                <form onSubmit={handleResetRequest} className="flex gap-2">
                  <input
                    type="email"
                    required
                    value={resetEmail}
                    onChange={(e) => setResetEmail(e.target.value)}
                    placeholder="Account email"
                    className="flex-1 rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                  />
                  <Button
                    type="submit"
                    variant="outline"
                    size="sm"
                    disabled={submitting}
                    icon={<Mail className="h-3.5 w-3.5" />}
                  >
                    Request
                  </Button>
                </form>
              </CardContent>
            </Card>

            <Card>
              <CardHeader
                title="Accept Organization Invitation"
                subtitle="Paste an organization invitation token (uinv_...) while signed in."
              />
              <CardContent>
                <form onSubmit={handleAcceptInvite} className="flex gap-2">
                  <input
                    type="text"
                    required
                    value={inviteToken}
                    onChange={(e) => setInviteToken(e.target.value)}
                    placeholder="uinv_..."
                    className="flex-1 rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs font-mono text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                  />
                  <Button
                    type="submit"
                    variant="outline"
                    size="sm"
                    disabled={submitting}
                    icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                  >
                    Accept
                  </Button>
                </form>
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
