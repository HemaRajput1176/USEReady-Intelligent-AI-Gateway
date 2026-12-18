# Phase 18 — Final Security & Reliability Audit Report

**Project:** USEReady — Intelligent AI Gateway SaaS  
**Root Directory:** `C:\Users\preet\Desktop\UserReady`  
**Audit Date:** 2026-12-17  
**Overall Audit Verdict:** Core API, Multi-Tenant Isolation, `SecretVault`, Zero-Paid Policy, Sandbox Billing, PostgreSQL, Redis, Email Outbox & Local Docker Controls **`LIVE_VERIFIED` & `OPERATIONAL`** after remediation (`P18-01`, `P18-02`, `P18-03`); Residual Risks & External Controls **`PENDING_OWNER_ACTION` / `PENDING` / `BLOCKED`** (NOT claiming unconditional complete security until owner credential rotation, external TLS/hosting, React Router v7 major upgrade, offline Python CVE scan, and pending Chromium UI checks are resolved).

---

## 1. Executive Summary

A full-stack Phase 18 security and reliability audit was performed across authentication, RBAC, tenant isolation, `SecretVault` cryptography, provider SSRF/zero-paid guardrails, sandbox billing/webhooks, email/invitation workflows, PostgreSQL/Redis integrity, dependency hygiene, and container operations. Two genuine security defects (`P18-01` High: tenant `org_owner`/`org_admin` access to global `/admin/*` registry/reliability controls; `P18-02` Medium: verification-status leakage + production `REQUIRE_AUTH=true` `401` lockout on unauthenticated `/saas/auth/resend-verification`) and one defensive logging enhancement (`P18-03` Medium) were identified, remediated with backward-compatible surgical fixes, and regression-tested (`87 passed, 11 skipped` unit suite + `9 passed` live PG/Redis/Ollama + live Docker E2E).

---

## 2. Audit Scope

- Backend authentication & dependencies (`auth.py`, `security.py`), core config & logging (`config.py`, `logging.py`, `middleware/security.py`), legacy/platform admin routers (`admin_registry.py`, `admin_reliability.py`, `admin_routing.py`, `admin_security.py`, `platform_admin.py`), SaaS/BYOK/entitlement/email/billing routers & services (`auth_saas.py`, `organizations.py`, `billing.py`, `saas_service.py`, `billing_service.py`, `email_workflows.py`, `email_service.py`, `email_templates.py`, `gateway_service.py`, `usage_quota_service.py`), repositories (`observability_repository.py`, `api_key_repository.py`, `routing_policy_repository.py`, `billing_repository.py`), Redis reliability (`rate_limiter.py`, `circuit_breaker.py`), Docker/Nginx configs (`docker-compose.yml`, `docker-compose.prod.yml`, `nginx.conf`, `nginx-tls.conf`), and operational scripts (`scripts/*.ps1`).

---

## 3. Findings Table with Severity & Status

| ID | Severity | Component | Summary | Status |
|---|---|---|---|---|
| `P18-01` | **High** | `auth.py`, `admin_registry.py`, `admin_reliability.py` | Self-registered SaaS `org_owner`/`org_admin` (`is_admin=True`, `is_platform_admin=False`) could call global `/admin/providers`, `/admin/models`, `/admin/quotas`, `/admin/discovery/*`, `/admin/rate-limits`, and `/admin/circuit-breakers*` (including mutating global discovery & resetting global Redis circuit breakers). | **REMEDIATED (`UNIT_TESTED`, `LIVE_VERIFIED`)** |
| `P18-02` | **Medium** | `email_workflows.py`, `auth_saas.py` | (a) Unauthenticated `POST /saas/auth/resend-verification` returned `delivery_status="already_verified"` leaking account state; (b) `resend_saas_verification` used mandatory `AuthContextDep`, rejecting unauthenticated verification resends with `401` when `REQUIRE_AUTH=true`. | **REMEDIATED (`UNIT_TESTED`, `LIVE_VERIFIED`)** |
| `P18-03` | **Medium** | `core/logging.py` | Log redactor lacked explicit key-name patterns for `billing_webhook_secret`, `x-sandbox-signature`, `groq_api_key`, `gemini_api_key`, and `huggingface_api_token`. | **REMEDIATED (`UNIT_TESTED`)** |
| `P18-04` | **Medium** | `frontend/package.json` (`react-router-dom@6.28.0`) | `npm audit --omit=dev` flagged `GHSA-wrjc-x8rr-h8h6`, `GHSA-7m2v-44vx-v55w` (open redirect in `<Link>`/`useNavigate`), `GHSA-x8j4-g9rr-8j87` (ReDoS), and `GHSA-337j-9hxr-rhxg` (SSR hydration — inapplicable to pure CSR SPA). Requires breaking major upgrade to `7.18.8`. | **`PENDING_OWNER_ACTION`** (Mitigated: zero unvalidated external redirect inputs in static `navigate()`/`<Link>` audit) |
| `P18-05` | **High** | `.env` / Free Plan Groq Key | Previously chat-exposed Free Plan Groq API key awaits manual owner rotation at `console.groq.com`. | **`PENDING_OWNER_ACTION`** (Never printed or auto-rotated) |
| `P18-06` | **Medium** | `.env` / `deploy/nginx-tls.conf` | Local dev profile intentionally runs `REQUIRE_AUTH=false` over plain HTTP on `127.0.0.1:3000`; public hosting, DNS, CA TLS cert & `.env.production` secrets remain external. | **`PENDING_OWNER_ACTION`** (`docker-compose.prod.yml` verified fail-closed) |
| `P18-07` | **Low / Info** | Offline Python CVE DB & Chromium UI | Container `pip check` clean (`No broken requirements found`), but `pip-audit` offline CVE check not installed; Phases 11/13/14/15/16 Chromium browser E2E checks blocked by user-controlled browser. | **`PENDING` / `BLOCKED`** |

---

## 4. Evidence & Remediation Details

- **`P18-01` Fix (`backend/app/api/dependencies/auth.py`, `admin_registry.py`, `admin_reliability.py`):** Added `get_platform_or_dev_admin_context` (`PlatformOrDevAdminDep`), requiring `auth.is_platform_admin or auth.auth_mode == "admin_api_key"` whenever `auth.authenticated=True` while preserving `local_dev_open` (`REQUIRE_AUTH=false` with no DB admin keys). Verified via [`test_phase18_security_audit.py`](file:///C:/Users/preet/Desktop/UserReady/backend/tests/test_phase18_security_audit.py) AND live Docker `verify_p18_live.py` (Org A `org_owner` + org-scoped admin virtual key receive `403` on `/admin/providers`, `/admin/rate-limits`, `/admin/discovery/refresh`, `/admin/circuit-breakers/groq/reset`; static `plat_admin_18` receives `200`).
- **`P18-02` Fix (`backend/app/services/email_workflows.py`, `backend/app/api/v1/auth_saas.py`):** Changed `resend_saas_verification` to optional `Header` extraction (resolving `AuthContext` only when `Authorization` is supplied, rejecting malformed tokens with `401` while letting unauthenticated users resend under `REQUIRE_AUTH=true`) and restricted `delivery_status="already_verified"` strictly to authenticated self-requests (`auth_user_id is not None`).
- **`P18-03` Fix (`backend/app/core/logging.py`):** Added `x-sandbox-signature`, `billing_webhook_secret`, `groq_api_key`, `gemini_api_key`, and `huggingface_api_token` to `_SENSITIVE_PATTERNS`, unit-verified in `test_p18_03_redaction_and_secret_vault_cryptographic_boundaries`.

---

## 5. Authentication & Session Results (`UNIT_TESTED`, `LIVE_VERIFIED`)

- `scrypt` (`N=16384, r=8, p=1`, 16-byte random salt, constant-time verify), single-use salted SHA-256 verification/reset tokens (`uver_` / `urst_`) with expiration, session revocation on logout & password reset, malformed Bearer header rejection (`401`), Redis fail-closed public auth rate limits, `REQUIRE_AUTH=true` & `/docs` `404` production lockdown verified cleanly. *Browser sessionStorage login UI reload check remains `PENDING` / `BLOCKED`.*

## 6. Tenant Isolation & RBAC Results (`UNIT_TESTED`, `LIVE_VERIFIED`)

- Multi-tenant isolation verified across organizations, team memberships, invitations, virtual keys (`api_keys`), BYOK configs, routing policies, usage periods/ledger, request observability (`/v1/requests`, `/v1/usage`), and billing invoices (`saas_org` headers & cross-org `403`/`404`). Platform operator routes (`/platform/*`, `/saas/admin/*`, and remediated `/admin/providers`, `/admin/quotas`, `/admin/discovery/*`, `/admin/rate-limits`, `/admin/circuit-breakers*`) strictly reject tenant-only callers with HTTP `403`.

## 7. SecretVault & BYOK Results (`UNIT_TESTED`, `LIVE_VERIFIED`)

- Verified `SecretVault` (`vault:v2:<key_id>:<nonce_12B_b64u>:<ct_and_tag_b64u>`) AES-256-GCM + HKDF-SHA256 + `organization_id:provider_slug` AAD binding: wrong tenant/provider AAD, modified ciphertext/tag, unknown `key_id`, disabled/revoked credentials, and zero-paid paid-provider BYOK (`403`) all fail closed; `k1 -> k2` rotation (`reencrypt_only`) preserves secret recovery cleanly without logging plaintext.

## 8. Provider Routing & Zero-Paid Policy Results (`UNIT_TESTED`, `LIVE_VERIFIED`)

- Verified `ZERO_PAID_API_POLICY=true`, `ALLOW_PAID_PROVIDERS=false`, `MAX_MONTHLY_SPEND_USD=0.0` across `BudgetGuard`, routing policies, BYOK, discovery, and live Docker `qwen2.5:0.5b` inference (`$0.00`). SSRF protections block localhost/private/CGNAT/metadata IPs, DNS rebinding, and unsafe 302 redirects cleanly (`test_security_hardening.py`). Gemini remains disabled (`GEMINI_ENABLED=false`).

## 9. Billing & Webhook Security Results (`UNIT_TESTED`, `LIVE_VERIFIED`)

- Verified `BILLING_MODE=sandbox`, `BILLING_LIVE_PAYMENTS_ENABLED=false`, `DisabledLivePaymentProvider` (`BudgetRestrictionError`), Decimal `ROUND_HALF_UP` metering from `organization_usage_ledger`, unreported-token exclusion, missing-pricing refusal (`400`), PAID/VOID immutability, amount-tampering refusal (`amount_mismatch`), HMAC webhook verification (`401` on bad signature), `event_id` replay deduplication, `%PDF-1.4` statement export, and Phase 15 outbox notification queuing (`test_phase16_billing.py`). *Live payment gateways disabled.*

## 10. Email & Invitation Results (`UNIT_TESTED`, `LIVE_VERIFIED`)

- Verified HTML escaping (`html.escape`), open-redirect prevention (`build_safe_action_url`), bounded exponential retry/`DEAD_LETTER`, concurrent atomic invitation acceptance (no duplicate memberships or role escalation), AES-256-GCM outbox ephemeral URL wiping on submission, and remediated unauthenticated `resend-verification` anti-enumeration (`test_phase15_email_onboarding.py`, `test_phase18_security_audit.py`). *External SMTP remains `PENDING_OWNER_ACTION`.*

## 11. PostgreSQL & Redis Integrity Results (`LIVE_VERIFIED`, `OPERATIONAL`)

- PostgreSQL 16 at Alembic head `0012_commercial_billing_metering`: pre-remediation backup `llm_gateway_20261217_143115.dump` (`134,561` bytes, `SHA256=f9bc9f91044af4b576213cc96db1d9e09e5e99bccbeb9622f6a13e8c6e32eb76`) restored cleanly into isolated `llm_gateway_restore_verify` matching all **22 tables** (`ROW_COUNTS_MATCH=True`), preserving production counts `(45, 14, 0, 0, 5, 0, 0, 0, 0)`.
- Redis 7 (`noeviction`, `--appendonly yes`, password-authenticated): live `PING=PONG`, `aof_last_bgrewrite_status=ok`, Lua atomic RPM/TPM/concurrency reservation/release & circuit-breaker recovery verified (`4/4` live Redis tests + `verify_redis_persistence.ps1`).

## 12. Infrastructure & Dependency Audit

- Container hardening verified (`127.0.0.1` binds, `docker-compose.prod.yml` `!reset []`, `cap_drop: ALL`, `no-new-privileges`, `read_only` on backend/frontend, non-root users, `json-file` log rotation, no HSTS on plain HTTP).
- `docker compose exec -T backend pip check`: `No broken requirements found` (`0`).
- `npm audit --omit=dev`: `2 vulnerabilities (1 moderate, 1 high)` in `react-router` / `react-router-dom@6.28.0` (`P18-04` documented above). Zero `eval()`, `shell=True`, `pickle`, `dangerouslySetInnerHTML`, or `localStorage` token sinks found.

## 13. Reliability & Recovery Results (`LIVE_VERIFIED`)

- Executed `docker compose restart redis backend frontend` cleanly after final edits: all 4 containers returned `Up (healthy)`, `/health` returned `healthy`, `/ready` returned `ready=True` (`200`), PostgreSQL baseline preserved `(45, 14, 0, 0, 5, 0, 0, 0, 0)`, and live Ollama `qwen2.5:0.5b` inference verified (`$0.00`).

## 14. Full Regression Suite Results (Post-Remediation Final Runs)

| Suite / Command | Exact Result |
|---|---|
| `pytest -v tests/test_phase18_security_audit.py` | **3 passed, 0 failed (`6.89s`)** |
| `pytest -v` (Full Backend Suite) | **87 passed, 11 skipped (opt-in live tests), 0 failed (`124.20s`)** |
| `verify_p18_live.py` (Opt-in Live PG/Redis/Ollama pytest) | **9 passed, 0 failed (`12.34s`)** (`test_postgres_live_integration`, `test_redis_live_integration`, `test_live_ollama_chat_completion_and_streaming`, `test_live_local_ollama_discovery`) |
| `verify_p18_live.py` (Live Docker Security & Recovery) | **All checks OK** (`P18-01` `403`, cross-tenant denial, session logout revocation, Ollama `200`, restart `/ready=True`, baseline `(45, 14, 0, 0, 5, 0, 0, 0, 0)` preserved) |
| Frontend `npm run lint` & `npm run build` | **0 TypeScript errors; Vite production bundle built (`29.61s`)** |
| `.\scripts\ops_status.ps1` | **All 4 stack containers `Up (healthy)`, `0012_commercial_billing_metering (head)`, `/health` `healthy`, `/ready` `ready=True`, Redis AOF `ok`, 8/8 backups `SHA256_OK`** |
| `.\scripts\restore_postgres_verify.ps1` | **`CHECKSUM_VERIFIED=OK`, `RESTORE_VERIFIED=OK`, `TABLES_VERIFIED=22`, `ROW_COUNTS_MATCH=True`** |

## 15. Outstanding Owner Actions & Browser Verification Status

- **Outstanding Owner Actions (`PENDING_OWNER_ACTION`):**
  1. Rotate chat-exposed Free Plan Groq API key (`P18-05`).
  2. Supply external hosting, DNS, CA TLS certificate ([`deploy/nginx-tls.conf`](file:///C:/Users/preet/Desktop/UserReady/deploy/nginx-tls.conf)), `.env.production` secrets, and owner SMTP credentials before public exposure (`P18-06`).
  3. Schedule controlled React Router v7 major dependency upgrade (`P18-04`) and offline/online Python `pip-audit` CVE check (`P18-07`).
- **Browser Verification Status:** Phase 11 `/security/access-control` reload, Phase 13 `/saas/providers`, Phase 14 `/usage` & `/platform/plans`, Phase 15 email/onboarding UI, and Phase 16 `/billing*` interactive Chromium checks remain **`PENDING` / `BLOCKED`** due to user-controlled browser session.

## 16. Final Risk Assessment

- **Residual Risk Summary:** Core gateway API, multi-tenant isolation, `SecretVault`, sandbox billing, zero-paid enforcement, PostgreSQL backup/restore, and Redis reliability controls have achieved **`LIVE_VERIFIED`** operational maturity for **local Docker and controlled staging validation** with **zero unaddressed Critical findings**. Public multi-tenant production launch remains gated on `PENDING_OWNER_ACTION` items (`P18-04`, `P18-05`, `P18-06`, external `pip-audit`, and pending Chromium E2E completion).
