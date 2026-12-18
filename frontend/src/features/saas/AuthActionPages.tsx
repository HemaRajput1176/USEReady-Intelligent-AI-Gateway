import { useEffect, useState } from 'react';
import axios from 'axios';
import { Link, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  CheckCircle2,
  KeyRound,
  MailCheck,
  RefreshCw,
  ShieldCheck,
  XCircle,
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

function useSanitizedQueryToken(): [string, (v: string) => void] {
  const [searchParams] = useSearchParams();
  const [token, setToken] = useState(() => searchParams.get('token') ?? '');

  useEffect(() => {
    if (searchParams.has('token')) {
      const cleanUrl = window.location.pathname;
      window.history.replaceState({}, document.title, cleanUrl);
    }
  }, [searchParams]);

  return [token, setToken];
}

export function VerifyEmailPage() {
  const { user, refetch } = useSaasSession();
  const [token, setToken] = useSanitizedQueryToken();
  const [resendEmail, setResendEmail] = useState(user?.email ?? '');
  const [submitting, setSubmitting] = useState(false);
  const [resending, setResending] = useState(false);
  const [verifiedEmail, setVerifiedEmail] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await saasService.verifyEmail(token);
      setVerifiedEmail(res.email);
      setNotice(res.detail);
      setToken('');
      if (user) {
        await refetch();
      }
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleResend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (resending) return;
    setResending(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await saasService.resendVerification(user ? undefined : resendEmail);
      setNotice(`${res.detail} (Delivery status: ${res.delivery_status})`);
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setResending(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
            Verify Account Email
          </h1>
          <p className="mt-1 text-sm text-gateway-muted">
            Confirm your email address using a single-use hashed verification token.
          </p>
        </div>
        {verifiedEmail || user?.is_email_verified ? (
          <Badge tone="success" dot>
            Verified
          </Badge>
        ) : (
          <Badge tone="warning">Verification Required</Badge>
        )}
      </div>

      {errorMsg && (
        <div className="flex items-start gap-2 rounded-card border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#B91C1C]">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {notice && (
        <div className="flex items-start gap-2 rounded-card border border-[#BBF7D0] bg-[#ECFDF3] px-4 py-3 text-xs text-[#15803D]">
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Submit Verification Token"
            subtitle="Tokens passed in URL query strings are automatically cleared from browser history."
          />
          <CardContent>
            <form onSubmit={handleVerify} className="space-y-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-gateway-text">
                  Verification Token (<code>uver_...</code>)
                </label>
                <input
                  type="text"
                  required
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder="Paste verification token from email"
                  className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs font-mono text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="submit"
                  size="sm"
                  disabled={submitting}
                  icon={<MailCheck className="h-3.5 w-3.5" />}
                >
                  {submitting ? 'Verifying...' : 'Confirm Email Verification'}
                </Button>
                <Link to="/onboarding">
                  <Button type="button" variant="outline" size="sm">
                    Continue Onboarding
                  </Button>
                </Link>
              </div>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Resend Verification Email"
            subtitle="Subject to strict rate limits; never marks unverified accounts verified without confirmation."
          />
          <CardContent>
            <form onSubmit={handleResend} className="space-y-3">
              {!user && (
                <div>
                  <label className="mb-1 block text-xs font-medium text-gateway-text">
                    Account Email Address
                  </label>
                  <input
                    type="email"
                    required
                    value={resendEmail}
                    onChange={(e) => setResendEmail(e.target.value)}
                    placeholder="developer@company.com"
                    className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                  />
                </div>
              )}
              <Button
                type="submit"
                variant="outline"
                size="sm"
                disabled={resending}
                icon={<RefreshCw className="h-3.5 w-3.5" />}
              >
                {resending ? 'Queueing...' : 'Resend Verification Email'}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await saasService.requestPasswordReset(email);
      setNotice(`${res.detail} (Delivery status: ${res.delivery_status})`);
      setEmail('');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
          Forgot Password
        </h1>
        <p className="mt-1 text-sm text-gateway-muted">
          Request a short-lived single-use password reset link without leaking account existence.
        </p>
      </div>

      {errorMsg && (
        <div className="rounded-card border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#B91C1C]">
          {errorMsg}
        </div>
      )}
      {notice && (
        <div className="rounded-card border border-[#BBF7D0] bg-[#ECFDF3] px-4 py-3 text-xs text-[#15803D]">
          {notice}
        </div>
      )}

      <Card className="max-w-lg">
        <CardHeader
          title="Request Reset Link"
          subtitle="If an account matches, a hashed recovery token is queued asynchronously."
        />
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-gateway-text">
                Account Email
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
            <div className="flex flex-wrap items-center gap-2">
              <Button type="submit" size="sm" disabled={submitting}>
                {submitting ? 'Submitting...' : 'Send Recovery Email'}
              </Button>
              <Link to="/reset-password">
                <Button type="button" variant="outline" size="sm">
                  Have a token? Reset Password
                </Button>
              </Link>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}

export function ResetPasswordPage() {
  const { logout } = useSaasSession();
  const [token, setToken] = useSanitizedQueryToken();
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [doneRevoked, setDoneRevoked] = useState<number | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleReset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setErrorMsg(null);
    if (newPassword !== confirmPassword) {
      setErrorMsg('Passwords do not match.');
      return;
    }
    setSubmitting(true);
    try {
      const res = await saasService.confirmPasswordReset(token, newPassword);
      setDoneRevoked(res.sessions_revoked);
      setToken('');
      setNewPassword('');
      setConfirmPassword('');
      await logout();
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
          Reset Password
        </h1>
        <p className="mt-1 text-sm text-gateway-muted">
          Choose a new password. Completing reset automatically revokes all existing user sessions.
        </p>
      </div>

      {errorMsg && (
        <div className="rounded-card border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#B91C1C]">
          {errorMsg}
        </div>
      )}

      {doneRevoked !== null && (
        <div className="space-y-2 rounded-card border border-[#BBF7D0] bg-[#ECFDF3] px-4 py-3 text-xs text-[#15803D]">
          <p className="font-semibold">
            Password reset complete. Revoked {doneRevoked} active server session(s).
          </p>
          <Link to="/account" className="inline-block underline">
            Sign in with your new password →
          </Link>
        </div>
      )}

      <Card className="max-w-lg">
        <CardHeader
          title="Set New Password"
          subtitle="Requires valid single-use reset token and minimum 8-character password."
        />
        <CardContent>
          <form onSubmit={handleReset} className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-gateway-text">
                Reset Token (<code>urst_...</code>)
              </label>
              <input
                type="text"
                required
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Paste reset token"
                className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs font-mono text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-gateway-text">
                New Password (min 8 characters)
              </label>
              <input
                type="password"
                required
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-gateway-text">
                Confirm New Password
              </label>
              <input
                type="password"
                required
                minLength={8}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
              />
            </div>
            <Button
              type="submit"
              size="sm"
              disabled={submitting}
              icon={<KeyRound className="h-3.5 w-3.5" />}
            >
              {submitting ? 'Updating Password...' : 'Reset Password & Revoke Sessions'}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}

export function AcceptInvitationPage() {
  const { user, switchOrganization, refetch } = useSaasSession();
  const [token, setToken] = useSanitizedQueryToken();
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleAccept = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const org = await saasService.acceptInvitation(token);
      await switchOrganization(org.id);
      await refetch();
      setNotice(`Joined organization "${org.name}" with role "${org.role}".`);
      setToken('');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleDecline = async () => {
    if (submitting || !token.trim()) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await saasService.declineInvitation(token);
      setNotice(res.detail);
      setToken('');
    } catch (err) {
      setErrorMsg(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-gateway-text">
          Organization Invitation
        </h1>
        <p className="mt-1 text-sm text-gateway-muted">
          Accept or decline an invitation token. Sign in with the exact invited email address.
        </p>
      </div>

      {errorMsg && (
        <div className="rounded-card border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#B91C1C]">
          {errorMsg}
        </div>
      )}
      {notice && (
        <div className="rounded-card border border-[#BBF7D0] bg-[#ECFDF3] px-4 py-3 text-xs text-[#15803D]">
          {notice}
        </div>
      )}

      <Card className="max-w-lg">
        <CardHeader
          title="Respond to Invitation"
          subtitle="Membership binding verifies email match, expiry, revocation, and plan member caps."
        />
        <CardContent className="space-y-4">
          {!user ? (
            <div className="space-y-3 text-xs text-gateway-muted">
              <div className="flex items-center gap-2 font-medium text-gateway-text">
                <ShieldCheck className="h-4 w-4 text-gateway-primary" />
                <span>Sign in first to accept or decline your invitation</span>
              </div>
              <Link to="/account">
                <Button size="sm">Sign In / Register Account</Button>
              </Link>
            </div>
          ) : (
            <form onSubmit={handleAccept} className="space-y-3">
              <p className="text-xs text-gateway-muted">
                Authenticated as <strong className="text-gateway-text">{user.email}</strong>
              </p>
              <div>
                <label className="mb-1 block text-xs font-medium text-gateway-text">
                  Invitation Token (<code>uinv_...</code>)
                </label>
                <input
                  type="text"
                  required
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder="Paste invitation token"
                  className="w-full rounded-control border border-gateway-border bg-gateway-bg px-3 py-2 text-xs font-mono text-gateway-text focus:border-gateway-primary focus:bg-white focus:outline-none"
                />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="submit"
                  size="sm"
                  disabled={submitting}
                  icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                >
                  {submitting ? 'Processing...' : 'Accept Invitation'}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={submitting || !token.trim()}
                  onClick={() => void handleDecline()}
                  icon={<XCircle className="h-3.5 w-3.5" />}
                >
                  Decline
                </Button>
              </div>
            </form>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
