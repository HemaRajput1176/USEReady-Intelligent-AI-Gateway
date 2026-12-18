"""Provider-independent outbound email adapter abstraction and validated SMTP provider."""

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
import ipaddress
import smtplib
import socket
import ssl

from app.core.config import Settings
from app.core.logging import redact_sensitive_text

_FORBIDDEN_SMTP_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "instance-data",
        "instance-data.ec2.internal",
    }
)


@dataclass(frozen=True)
class EmailDeliveryMessage:
    """In-memory email payload submitted to a provider adapter."""

    message_id: str
    recipient_email: str
    subject: str
    text_body: str
    html_body: str


@dataclass(frozen=True)
class EmailProviderResult:
    """Normalized submission result from an email transport adapter."""

    accepted: bool
    status: str  # SUBMITTED | RETRY_SCHEDULED | FAILED | PROVIDER_UNCONFIGURED
    provider_name: str
    response_code: int | None = None
    retryable: bool = False
    uncertain_timeout: bool = False
    sanitized_error_code: str | None = None
    sanitized_error_detail: str | None = None


@dataclass(frozen=True)
class EmailConfigStatus:
    """Safe, secret-free inspection result for SMTP/email transport readiness."""

    email_enabled: bool
    configured: bool
    provider: str
    status_code: str  # configured | disabled | missing_host | invalid_port | invalid_tls_config | ssrf_blocked | unsupported_provider
    status_message: str
    smtp_host_configured: bool
    smtp_port: int
    smtp_use_tls: bool
    smtp_use_ssl: bool
    tls_cert_verification: bool
    from_email: str
    app_public_url: str


class EmailConfigurationService:
    """Validates email transport and TLS configuration without exposing secrets."""

    @staticmethod
    def _validate_smtp_host(host: str, *, environment: str) -> tuple[bool, str | None]:
        clean = (host or "").strip().lower().rstrip(".")
        if not clean:
            return False, "SMTP_HOST is not configured."
        if clean in _FORBIDDEN_SMTP_HOSTS or (
            clean.endswith(".internal") and clean != "host.docker.internal"
        ):
            return False, "SMTP host is blocked by SSRF policy."
        try:
            ip_obj = ipaddress.ip_address(clean)
        except ValueError:
            ip_obj = None
        if ip_obj is not None:
            if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
                return False, "SMTP IP is restricted by network policy."
            if environment.strip().lower() == "production" and (
                ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_reserved
            ):
                return False, "Production SMTP cannot target loopback or private IPs."
        elif environment.strip().lower() == "production" and clean in {
            "localhost",
            "host.docker.internal",
        }:
            return False, "Production SMTP cannot target localhost."
        return True, None

    @classmethod
    def inspect(cls, settings: Settings) -> EmailConfigStatus:
        provider = (settings.email_provider or "none").strip().lower()
        if not settings.email_enabled or provider in {"", "none", "disabled"}:
            return EmailConfigStatus(
                email_enabled=bool(settings.email_enabled),
                configured=False,
                provider=provider or "none",
                status_code="disabled",
                status_message="Outbound email delivery is disabled; messages remain queued honestly.",
                smtp_host_configured=bool(settings.smtp_host.strip()),
                smtp_port=settings.smtp_port,
                smtp_use_tls=settings.smtp_use_tls,
                smtp_use_ssl=settings.smtp_use_ssl,
                tls_cert_verification=settings.smtp_require_tls_cert,
                from_email=settings.smtp_from_email,
                app_public_url=settings.app_public_url,
            )

        if provider != "smtp":
            return EmailConfigStatus(
                email_enabled=True,
                configured=False,
                provider=provider,
                status_code="unsupported_provider",
                status_message=f"Email provider '{provider}' is not configured or supported.",
                smtp_host_configured=bool(settings.smtp_host.strip()),
                smtp_port=settings.smtp_port,
                smtp_use_tls=settings.smtp_use_tls,
                smtp_use_ssl=settings.smtp_use_ssl,
                tls_cert_verification=settings.smtp_require_tls_cert,
                from_email=settings.smtp_from_email,
                app_public_url=settings.app_public_url,
            )

        if not settings.smtp_host.strip():
            return EmailConfigStatus(
                email_enabled=True,
                configured=False,
                provider="smtp",
                status_code="missing_host",
                status_message="SMTP_HOST is missing.",
                smtp_host_configured=False,
                smtp_port=settings.smtp_port,
                smtp_use_tls=settings.smtp_use_tls,
                smtp_use_ssl=settings.smtp_use_ssl,
                tls_cert_verification=settings.smtp_require_tls_cert,
                from_email=settings.smtp_from_email,
                app_public_url=settings.app_public_url,
            )

        if not (1 <= int(settings.smtp_port) <= 65535):
            return EmailConfigStatus(
                email_enabled=True,
                configured=False,
                provider="smtp",
                status_code="invalid_port",
                status_message="SMTP_PORT must be between 1 and 65535.",
                smtp_host_configured=True,
                smtp_port=settings.smtp_port,
                smtp_use_tls=settings.smtp_use_tls,
                smtp_use_ssl=settings.smtp_use_ssl,
                tls_cert_verification=settings.smtp_require_tls_cert,
                from_email=settings.smtp_from_email,
                app_public_url=settings.app_public_url,
            )

        if settings.smtp_use_tls and settings.smtp_use_ssl:
            return EmailConfigStatus(
                email_enabled=True,
                configured=False,
                provider="smtp",
                status_code="invalid_tls_config",
                status_message="SMTP_USE_TLS (STARTTLS) and SMTP_USE_SSL cannot both be true.",
                smtp_host_configured=True,
                smtp_port=settings.smtp_port,
                smtp_use_tls=settings.smtp_use_tls,
                smtp_use_ssl=settings.smtp_use_ssl,
                tls_cert_verification=settings.smtp_require_tls_cert,
                from_email=settings.smtp_from_email,
                app_public_url=settings.app_public_url,
            )

        if not settings.smtp_require_tls_cert:
            return EmailConfigStatus(
                email_enabled=True,
                configured=False,
                provider="smtp",
                status_code="invalid_tls_config",
                status_message="Disabling TLS certificate verification is prohibited.",
                smtp_host_configured=True,
                smtp_port=settings.smtp_port,
                smtp_use_tls=settings.smtp_use_tls,
                smtp_use_ssl=settings.smtp_use_ssl,
                tls_cert_verification=False,
                from_email=settings.smtp_from_email,
                app_public_url=settings.app_public_url,
            )

        ok_host, host_err = cls._validate_smtp_host(
            settings.smtp_host, environment=settings.environment
        )
        if not ok_host:
            return EmailConfigStatus(
                email_enabled=True,
                configured=False,
                provider="smtp",
                status_code="ssrf_blocked",
                status_message=host_err or "SMTP host failed policy check.",
                smtp_host_configured=True,
                smtp_port=settings.smtp_port,
                smtp_use_tls=settings.smtp_use_tls,
                smtp_use_ssl=settings.smtp_use_ssl,
                tls_cert_verification=settings.smtp_require_tls_cert,
                from_email=settings.smtp_from_email,
                app_public_url=settings.app_public_url,
            )

        if settings.environment.strip().lower() == "production" and not (
            settings.smtp_use_tls or settings.smtp_use_ssl
        ):
            return EmailConfigStatus(
                email_enabled=True,
                configured=False,
                provider="smtp",
                status_code="invalid_tls_config",
                status_message="Production SMTP requires TLS or SSL transport encryption.",
                smtp_host_configured=True,
                smtp_port=settings.smtp_port,
                smtp_use_tls=settings.smtp_use_tls,
                smtp_use_ssl=settings.smtp_use_ssl,
                tls_cert_verification=settings.smtp_require_tls_cert,
                from_email=settings.smtp_from_email,
                app_public_url=settings.app_public_url,
            )

        return EmailConfigStatus(
            email_enabled=True,
            configured=True,
            provider="smtp",
            status_code="configured",
            status_message="SMTP transport configured with strict certificate verification.",
            smtp_host_configured=True,
            smtp_port=settings.smtp_port,
            smtp_use_tls=settings.smtp_use_tls,
            smtp_use_ssl=settings.smtp_use_ssl,
            tls_cert_verification=settings.smtp_require_tls_cert,
            from_email=settings.smtp_from_email,
            app_public_url=settings.app_public_url,
        )


class EmailProviderInterface(ABC):
    """Abstract provider boundary for transactional email delivery."""

    @abstractmethod
    async def send_email(self, message: EmailDeliveryMessage) -> EmailProviderResult:
        """Attempt submission of a single rendered transactional email."""


class SMTPEmailProvider(EmailProviderInterface):
    """Validated stdlib SMTP transport supporting STARTTLS, SMTPS, and local dev/test SMTP."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _build_mime_message(self, message: EmailDeliveryMessage) -> EmailMessage:
        mime = EmailMessage()
        mime["Message-ID"] = message.message_id
        mime["Subject"] = message.subject.replace("\r", "").replace("\n", "")
        mime["From"] = formataddr(
            (self._settings.smtp_from_name, self._settings.smtp_from_email)
        )
        mime["To"] = message.recipient_email
        mime.set_content(message.text_body)
        mime.add_alternative(message.html_body, subtype="html")
        return mime

    def _send_sync(self, mime: EmailMessage, recipient: str) -> EmailProviderResult:
        host = self._settings.smtp_host.strip()
        port = int(self._settings.smtp_port)
        timeout = float(self._settings.smtp_timeout_seconds)
        tls_ctx = ssl.create_default_context()
        tls_ctx.check_hostname = True
        tls_ctx.verify_mode = ssl.CERT_REQUIRED

        submitted_phase = "connect"
        client: smtplib.SMTP | None = None
        try:
            if self._settings.smtp_use_ssl:
                client = smtplib.SMTP_SSL(
                    host=host, port=port, timeout=timeout, context=tls_ctx
                )
            else:
                client = smtplib.SMTP(host=host, port=port, timeout=timeout)

            submitted_phase = "ehlo"
            code, _ = client.ehlo()

            if self._settings.smtp_use_tls and not self._settings.smtp_use_ssl:
                submitted_phase = "starttls"
                client.starttls(context=tls_ctx)
                client.ehlo()

            if self._settings.smtp_username:
                submitted_phase = "auth"
                client.login(self._settings.smtp_username, self._settings.smtp_password)

            submitted_phase = "send_data"
            refused = client.send_message(mime, to_addrs=[recipient])
            if refused:
                return EmailProviderResult(
                    accepted=False,
                    status="FAILED",
                    provider_name="smtp",
                    response_code=550,
                    retryable=False,
                    sanitized_error_code="smtp_recipient_refused",
                    sanitized_error_detail="SMTP server refused the recipient address.",
                )
            return EmailProviderResult(
                accepted=True,
                status="SUBMITTED",
                provider_name="smtp",
                response_code=250 if code < 200 else 250,
            )
        except smtplib.SMTPAuthenticationError as exc:
            return EmailProviderResult(
                accepted=False,
                status="FAILED",
                provider_name="smtp",
                response_code=int(getattr(exc, "smtp_code", 535) or 535),
                retryable=False,
                sanitized_error_code="smtp_auth_failed",
                sanitized_error_detail="SMTP authentication failed (credentials redacted).",
            )
        except smtplib.SMTPResponseException as exc:
            smtp_code = int(getattr(exc, "smtp_code", 500) or 500)
            transient = 400 <= smtp_code < 500
            return EmailProviderResult(
                accepted=False,
                status="RETRY_SCHEDULED" if transient else "FAILED",
                provider_name="smtp",
                response_code=smtp_code,
                retryable=transient,
                sanitized_error_code=f"smtp_{smtp_code}",
                sanitized_error_detail=redact_sensitive_text(
                    f"SMTP error {smtp_code} during {submitted_phase}."
                ),
            )
        except ssl.SSLCertVerificationError:
            return EmailProviderResult(
                accepted=False,
                status="FAILED",
                provider_name="smtp",
                retryable=False,
                sanitized_error_code="tls_cert_verification_failed",
                sanitized_error_detail="SMTP TLS certificate verification failed.",
            )
        except ssl.SSLError:
            return EmailProviderResult(
                accepted=False,
                status="FAILED",
                provider_name="smtp",
                retryable=False,
                sanitized_error_code="tls_handshake_failed",
                sanitized_error_detail="SMTP TLS handshake failed.",
            )
        except (TimeoutError, socket.timeout):
            # If timeout occurred while transmitting DATA, delivery status is uncertain; do NOT duplicate blind retries
            uncertain = submitted_phase == "send_data"
            return EmailProviderResult(
                accepted=False,
                status="FAILED" if uncertain else "RETRY_SCHEDULED",
                provider_name="smtp",
                retryable=(not uncertain),
                uncertain_timeout=uncertain,
                sanitized_error_code=(
                    "smtp_uncertain_timeout" if uncertain else "smtp_connect_timeout"
                ),
                sanitized_error_detail=(
                    "SMTP timed out during message transmission; outcome uncertain, halted auto-retry."
                    if uncertain
                    else f"SMTP connection timed out during {submitted_phase}."
                ),
            )
        except (smtplib.SMTPException, OSError) as exc:
            return EmailProviderResult(
                accepted=False,
                status="RETRY_SCHEDULED",
                provider_name="smtp",
                retryable=True,
                sanitized_error_code="smtp_transport_error",
                sanitized_error_detail=redact_sensitive_text(
                    f"SMTP transport error ({type(exc).__name__}) during {submitted_phase}."
                ),
            )
        finally:
            if client is not None:
                try:
                    client.quit()
                except Exception:
                    try:
                        client.close()
                    except Exception:
                        pass

    async def send_email(self, message: EmailDeliveryMessage) -> EmailProviderResult:
        cfg = EmailConfigurationService.inspect(self._settings)
        if not cfg.configured:
            return EmailProviderResult(
                accepted=False,
                status="PROVIDER_UNCONFIGURED",
                provider_name=cfg.provider,
                retryable=False,
                sanitized_error_code=cfg.status_code,
                sanitized_error_detail=cfg.status_message,
            )
        mime = self._build_mime_message(message)
        return await asyncio.to_thread(self._send_sync, mime, message.recipient_email)
