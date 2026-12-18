"""Versioned, XSS-safe transactional email template renderer for USEReady AI Gateway."""

from dataclasses import dataclass
import html
from urllib.parse import quote, urlparse

from app.core.config import Settings

TEMPLATE_VERSION = "v1"


@dataclass(frozen=True)
class RenderedEmail:
    """Rendered transactional email content (generated in memory only)."""

    subject: str
    text_body: str
    html_body: str
    template_version: str = TEMPLATE_VERSION


def _validate_public_base_url(raw_url: str) -> str:
    candidate = (raw_url or "").strip().rstrip("/")
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("APP_PUBLIC_URL must be an explicit http:// or https:// URL.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("APP_PUBLIC_URL must not contain credentials, query params, or fragments.")
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")


def build_safe_action_url(settings: Settings, path: str, token: str | None = None) -> str:
    """Construct an open-redirect-safe absolute URL strictly anchored to APP_PUBLIC_URL."""
    base = _validate_public_base_url(settings.app_public_url)
    raw_path = (path or "").strip()
    if raw_path.startswith("//") or ".." in raw_path or "\\" in raw_path or "@" in raw_path:
        raise ValueError("Unsafe email action path.")
    clean_path = "/" + raw_path.lstrip("/")
    if token is not None:
        return f"{base}{clean_path}?token={quote(token, safe='')}"
    return f"{base}{clean_path}"


def _wrap_html(*, title: str, preheader: str, body_html: str, footer_note: str) -> str:
    safe_title = html.escape(title, quote=True)
    safe_preheader = html.escape(preheader, quote=True)
    safe_footer = html.escape(footer_note, quote=True)
    return (
        "<!DOCTYPE html>"
        "<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{safe_title}</title></head>"
        "<body style=\"margin:0;padding:24px;background-color:#F4F8F5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#111827;\">"
        f"<span style=\"display:none;max-height:0;overflow:hidden;opacity:0;\">{safe_preheader}</span>"
        "<table role=\"presentation\" width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" style=\"max-width:600px;margin:0 auto;background:#FFFFFF;border:1px solid #D1E7D8;border-radius:12px;overflow:hidden;\">"
        "<tr><td style=\"padding:20px 28px;background:#ECFDF3;border-bottom:1px solid #D1E7D8;\">"
        "<div style=\"font-size:12px;font-weight:700;letter-spacing:0.06em;color:#059669;text-transform:uppercase;\">USEReady AI Gateway</div>"
        f"<h1 style=\"margin:6px 0 0;font-size:20px;font-weight:600;color:#0F172A;\">{safe_title}</h1>"
        "</td></tr>"
        f"<tr><td style=\"padding:24px 28px;font-size:14px;line-height:1.6;color:#334155;\">{body_html}</td></tr>"
        "<tr><td style=\"padding:16px 28px;background:#F8FAFC;border-top:1px solid #E2E8F0;font-size:12px;color:#64748B;\">"
        f"{safe_footer}</td></tr>"
        "</table></body></html>"
    )


def _cta_button(label: str, url: str) -> str:
    safe_label = html.escape(label, quote=True)
    safe_url = html.escape(url, quote=True)
    return (
        "<p style=\"margin:20px 0;\">"
        f"<a href=\"{safe_url}\" style=\"display:inline-block;padding:11px 20px;background:#059669;color:#FFFFFF;"
        "text-decoration:none;border-radius:8px;font-weight:600;font-size:14px;\">"
        f"{safe_label}</a></p>"
    )


class EmailTemplateRenderer:
    """Renders all 8 USEReady transactional SaaS email categories safely."""

    @staticmethod
    def render(
        *,
        email_type: str,
        settings: Settings,
        metadata: dict[str, object],
        action_url: str | None = None,
    ) -> RenderedEmail:
        base_url = _validate_public_base_url(settings.app_public_url)
        recipient_name = str(metadata.get("recipient_name") or "Developer").strip()
        org_name = str(metadata.get("org_name") or "your organization").strip()
        role_slug = str(metadata.get("role_slug") or "developer").strip()
        inviter_name = str(metadata.get("inviter_name") or "an organization admin").strip()
        expires_minutes = int(metadata.get("expires_minutes") or 60)
        expires_days = int(metadata.get("expires_days") or 7)
        security_event = str(metadata.get("security_event") or "Security update").strip()

        e_name = html.escape(recipient_name, quote=True)
        e_org = html.escape(org_name, quote=True)
        e_role = html.escape(role_slug, quote=True)
        e_inviter = html.escape(inviter_name, quote=True)
        e_event = html.escape(security_event, quote=True)
        footer = "Sent by USEReady Intelligent AI Gateway. Never share one-time security links."

        if email_type == "welcome":
            dashboard_url = action_url or f"{base_url}/onboarding"
            subject = "Welcome to USEReady AI Gateway"
            text_body = (
                f"Hello {recipient_name},\n\n"
                f"Welcome to USEReady AI Gateway. Your initial workspace '{org_name}' is ready.\n"
                f"Complete verification and developer setup here:\n{dashboard_url}\n\n"
                "Note: Zero-paid policy is active by default; local Ollama works immediately at $0.00 cost."
            )
            html_body = _wrap_html(
                title="Welcome to USEReady AI Gateway",
                preheader="Your workspace is ready — begin developer onboarding.",
                body_html=(
                    f"<p>Hello <strong>{e_name}</strong>,</p>"
                    f"<p>Your USEReady AI Gateway account and workspace <strong>{e_org}</strong> are provisioned.</p>"
                    "<p>Continue guided developer onboarding to verify your email, create a scoped API key, "
                    "and run your first zero-cost Ollama request.</p>"
                    + _cta_button("Open Developer Onboarding", dashboard_url)
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type == "verify_email":
            url = action_url or f"{base_url}/verify-email"
            subject = "Verify your email address — USEReady AI Gateway"
            text_body = (
                f"Hello {recipient_name},\n\n"
                f"Please verify your email address for USEReady AI Gateway.\n"
                f"Verification link (single-use, expires in {expires_minutes} minutes):\n{url}\n\n"
                "If you did not create this account, you can safely ignore this message."
            )
            html_body = _wrap_html(
                title="Verify Your Email Address",
                preheader="Confirm your USEReady AI Gateway email address.",
                body_html=(
                    f"<p>Hello <strong>{e_name}</strong>,</p>"
                    "<p>Confirm your email address to activate full onboarding and organization security workflows.</p>"
                    + _cta_button("Verify Email Address", url)
                    + f"<p style=\"font-size:12px;color:#64748B;\">This single-use link expires in {expires_minutes} minutes.</p>"
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type == "password_reset":
            url = action_url or f"{base_url}/reset-password"
            subject = "Password reset instructions — USEReady AI Gateway"
            text_body = (
                f"Hello {recipient_name},\n\n"
                "We received a request to reset your USEReady AI Gateway password.\n"
                f"Reset link (single-use, expires in {expires_minutes} minutes):\n{url}\n\n"
                "Completing this reset revokes all active sessions. If you did not request this, ignore this email."
            )
            html_body = _wrap_html(
                title="Reset Your Password",
                preheader="Single-use password reset link for your USEReady account.",
                body_html=(
                    f"<p>Hello <strong>{e_name}</strong>,</p>"
                    "<p>Use the button below to choose a new password. Completing a reset will immediately revoke all active sessions.</p>"
                    + _cta_button("Reset Password", url)
                    + f"<p style=\"font-size:12px;color:#64748B;\">This single-use link expires in {expires_minutes} minutes.</p>"
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type == "org_invitation":
            url = action_url or f"{base_url}/accept-invitation"
            subject = f"Invitation to join {org_name} on USEReady AI Gateway"
            text_body = (
                f"Hello,\n\n"
                f"{inviter_name} invited you to join organization '{org_name}' with role '{role_slug}'.\n"
                f"Accept invitation (single-use, expires in {expires_days} days):\n{url}\n\n"
                "You must sign in or register using the invited email address to accept."
            )
            html_body = _wrap_html(
                title=f"Join {e_org}",
                preheader=f"You were invited to {e_org} as {e_role}.",
                body_html=(
                    f"<p><strong>{e_inviter}</strong> invited you to collaborate in <strong>{e_org}</strong> "
                    f"with role <code>{e_role}</code>.</p>"
                    "<p>Sign in with this email address to accept or decline the invitation.</p>"
                    + _cta_button("Review Invitation", url)
                    + f"<p style=\"font-size:12px;color:#64748B;\">Expires in {expires_days} day(s).</p>"
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type == "invitation_accepted":
            team_url = f"{base_url}/team"
            invitee_email = str(metadata.get("invitee_email") or "a team member").strip()
            e_invitee = html.escape(invitee_email, quote=True)
            subject = f"Invitation accepted in {org_name}"
            text_body = (
                f"Hello {recipient_name},\n\n"
                f"{invitee_email} accepted the invitation to join '{org_name}' as '{role_slug}'.\n"
                f"View team members: {team_url}"
            )
            html_body = _wrap_html(
                title="Team Member Joined",
                preheader=f"{invitee_email} joined {org_name}.",
                body_html=(
                    f"<p><strong>{e_invitee}</strong> accepted their invitation to <strong>{e_org}</strong> "
                    f"with role <code>{e_role}</code>.</p>"
                    + _cta_button("View Team & Roles", team_url)
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type == "invitation_revoked":
            subject = f"Invitation revoked for {org_name}"
            text_body = (
                f"Hello,\n\n"
                f"Your pending invitation to join organization '{org_name}' has been revoked by an administrator."
            )
            html_body = _wrap_html(
                title="Invitation Revoked",
                preheader=f"Invitation to {org_name} is no longer active.",
                body_html=(
                    f"<p>Your pending invitation to join <strong>{e_org}</strong> has been revoked by an organization administrator.</p>"
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type == "security_notification":
            account_url = f"{base_url}/account"
            subject = f"Security notification: {security_event}"
            text_body = (
                f"Hello {recipient_name},\n\n"
                f"Security activity detected on your USEReady account: {security_event}.\n"
                f"If this was not you, sign in immediately and review sessions: {account_url}"
            )
            html_body = _wrap_html(
                title="Account Security Notification",
                preheader=security_event,
                body_html=(
                    f"<p>Hello <strong>{e_name}</strong>,</p>"
                    f"<p>Recorded security event: <strong>{e_event}</strong>.</p>"
                    "<p>Existing active sessions were invalidated where required.</p>"
                    + _cta_button("Review Account Security", account_url)
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type == "invoice_issued":
            inv_num = str(metadata.get("invoice_number") or "N/A").strip()
            total_str = str(metadata.get("total_amount") or "0.00").strip()
            currency = str(metadata.get("currency") or "USD").strip()
            period_key = str(metadata.get("period_key") or "").strip()
            e_inv = html.escape(inv_num, quote=True)
            e_tot = html.escape(f"{currency} {total_str}", quote=True)
            e_per = html.escape(period_key, quote=True)
            bill_url = action_url or f"{base_url}/billing/invoices"
            subject = f"[SANDBOX] Invoice {inv_num} issued — {org_name}"
            text_body = (
                f"Hello {recipient_name},\n\n"
                f"A sandbox billing invoice ({inv_num}) was generated for '{org_name}' (period {period_key}).\n"
                f"Total Amount: {currency} {total_str} (SANDBOX ONLY — zero real charges).\n"
                f"View invoice & download PDF: {bill_url}"
            )
            html_body = _wrap_html(
                title=f"Sandbox Invoice {e_inv}",
                preheader=f"Sandbox invoice for {org_name}: {currency} {total_str}",
                body_html=(
                    f"<p>Hello <strong>{e_name}</strong>,</p>"
                    f"<p>Sandbox invoice <strong>{e_inv}</strong> was issued for <strong>{e_org}</strong> "
                    f"(period <code>{e_per}</code>). Total: <strong>{e_tot}</strong> (Sandbox only — no real settlement).</p>"
                    + _cta_button("Inspect Invoice", bill_url)
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type in {"payment_succeeded", "payment_failed"}:
            inv_num = str(metadata.get("invoice_number") or "N/A").strip()
            pay_ref = str(metadata.get("payment_reference") or "N/A").strip()
            total_str = str(metadata.get("total_amount") or "0.00").strip()
            currency = str(metadata.get("currency") or "USD").strip()
            ok = email_type == "payment_succeeded"
            e_inv = html.escape(inv_num, quote=True)
            e_ref = html.escape(pay_ref, quote=True)
            e_tot = html.escape(f"{currency} {total_str}", quote=True)
            bill_url = action_url or f"{base_url}/billing/invoices"
            subject = (
                f"[SANDBOX] Payment succeeded for {inv_num}"
                if ok
                else f"[SANDBOX] Payment failed for {inv_num}"
            )
            text_body = (
                f"Hello {recipient_name},\n\n"
                f"Sandbox payment transaction {pay_ref} for invoice {inv_num} ({currency} {total_str}) "
                f"{'succeeded' if ok else 'failed'} in SANDBOX mode.\n"
                f"Review billing history: {bill_url}"
            )
            html_body = _wrap_html(
                title="Sandbox Payment Result",
                preheader=f"Sandbox transaction {pay_ref}",
                body_html=(
                    f"<p>Hello <strong>{e_name}</strong>,</p>"
                    f"<p>Sandbox transaction <code>{e_ref}</code> for invoice <strong>{e_inv}</strong> "
                    f"({e_tot}) recorded status: <strong>{'SUCCEEDED (SANDBOX)' if ok else 'FAILED (SANDBOX)'}</strong>.</p>"
                    + _cta_button("Open Billing History", bill_url)
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        if email_type in {"subscription_changed", "subscription_canceled", "upcoming_renewal"}:
            plan_name = str(metadata.get("plan_name") or metadata.get("plan_slug") or "Plan").strip()
            sub_status = str(metadata.get("status") or email_type).strip()
            e_plan = html.escape(plan_name, quote=True)
            e_stat = html.escape(sub_status, quote=True)
            bill_url = action_url or f"{base_url}/billing"
            subject = f"Subscription update ({plan_name}) — {org_name}"
            text_body = (
                f"Hello {recipient_name},\n\n"
                f"Your workspace '{org_name}' subscription update: {plan_name} (status: {sub_status}, zero_cost_sandbox).\n"
                f"Inspect subscription & billing: {bill_url}"
            )
            html_body = _wrap_html(
                title="Subscription Update",
                preheader=f"Subscription {sub_status}: {plan_name}",
                body_html=(
                    f"<p>Hello <strong>{e_name}</strong>,</p>"
                    f"<p>Organization <strong>{e_org}</strong> subscription status is now "
                    f"<code>{e_stat}</code> under plan <strong>{e_plan}</strong> (sandbox mode).</p>"
                    + _cta_button("Manage Subscription", bill_url)
                ),
                footer_note=footer,
            )
            return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)

        # onboarding_guide
        onboarding_url = action_url or f"{base_url}/onboarding/developer"
        subject = f"Developer quickstart for {org_name} — USEReady AI Gateway"
        text_body = (
            f"Hello {recipient_name},\n\n"
            f"Here is your onboarding guide for workspace '{org_name}':\n"
            "1. Create a tenant-scoped virtual API key.\n"
            "2. Configure local Ollama or free-tier BYOK provider.\n"
            "3. Send a test chat completion to /v1/chat/completions.\n"
            f"Continue onboarding: {onboarding_url}"
        )
        html_body = _wrap_html(
            title="Developer Onboarding Guide",
            preheader=f"Start sending requests through {org_name}.",
            body_html=(
                f"<p>Hello <strong>{e_name}</strong>,</p>"
                f"<p>Workspace <strong>{e_org}</strong> is verified and ready for gateway traffic:</p>"
                "<ol><li>Create a tenant API key in Onboarding.</li>"
                "<li>Verify local Ollama connectivity (<code>qwen2.5:0.5b</code>).</li>"
                "<li>Send your first request to <code>POST /v1/chat/completions</code>.</li></ol>"
                + _cta_button("Open Developer Guide", onboarding_url)
            ),
            footer_note=footer,
        )
        return RenderedEmail(subject=subject, text_body=text_body, html_body=html_body)
