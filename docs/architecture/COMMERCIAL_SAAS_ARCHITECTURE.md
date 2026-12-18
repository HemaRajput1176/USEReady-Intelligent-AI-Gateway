# USEReady — Multi-Tenant Commercial SaaS Architecture

**Document Scope:** Phase 12–19 Commercial SaaS Multi-Tenancy, RBAC, AES-256-GCM BYOK Vault, Centralized EntitlementEngine, Authoritative Quota Ledger, Transactional Email Outbox, Onboarding, Sandbox Commercial Billing, Production Deployment, Security/Reliability Audit & Final Release Readiness Architecture.

---

## 1. End-to-End Request & Control-Plane Flow

```text
Client Application / Customer Browser (Nginx Reverse Proxy -> FastAPI Backend)
   │
   ▼
SecurityHeadersMiddleware + RequestContextMiddleware + RequestSizeLimitMiddleware
   │
   ▼
Authentication & Tenant Resolution (`app/api/dependencies/auth.py`)
   ├─ `Authorization: Bearer usess_<payload>.<sig>`
   │     ├─ HMAC-SHA256 signature & expiry verified
   │     ├─ `UserSessionRecord` revocation check in PostgreSQL
   │     └─ `X-Organization-ID` validated against `OrganizationMemberRecord` + `OrganizationRoleRecord`
   ├─ `Authorization: Bearer ugw_<key>` (Hashed Virtual Key)
   │     └─ `ApiKeyRepository.find_active_by_hash` resolves bound `organization_id` (mismatched `X-Organization-ID` -> HTTP 403)
   └─ Static Admin/Platform Key -> `is_platform_admin=True` (strictly isolated from tenant-only org admins)
   │
   ▼
Tenant Authorization & Entitlement Guard
   ├─ Endpoint RBAC check (`org:read/write`, `team:read/manage`, `keys:read/manage`, `providers:read/manage`, `billing:read/manage`, `audit:read`)
   └─ Plan subscription quota check (`monthly_request_quota`, `monthly_token_quota`, `max_api_keys`, `max_members`, `max_provider_configs`)
   │
   ▼
Tenant-Isolated Redis Rate Limiting (`app/reliability/rate_limiter.py`)
   ├─ `gw:rl:global:<bucket>`
   ├─ `gw:rl:org:<organization_id>:<bucket>`
   └─ `gw:rl:org:<organization_id>:key:<key_id>:<bucket>`
   │
   ▼
Tenant Routing & Zero-Paid Provider Execution (`app/services/gateway_service.py`)
   ├─ Priority: Tenant `RoutingPolicyRecord` -> Global `RoutingPolicyRecord` fallback
   ├─ Optional Tenant `TenantSettingsRecord.allowed_providers` filter & `default_fallback_model`
   ├─ Optional Tenant BYOK `TenantProviderConfigRecord` (SSRF-validated, decrypted strictly in memory via `SecretVault`)
   └─ BudgetGuard (`ZERO_PAID_API_POLICY=true`) -> Circuit Breaker -> Ollama Local / Groq Free Tier
   │
   ▼
Tenant-Scoped Observability & Audit Persistence (`PostgreSQL 16`)
   └─ `GatewayRequest` (`organization_id`, `user_id`, `api_key_id`), `ProviderAttempt`, `AdminAuditLog`
```

---

## 2. Database Multi-Tenancy & Migrations (`0008` → `0009` → `0010` → `0011` → `0012_commercial_billing_metering`)

- **Core SaaS Tables Added (`0008`):**
  - `users`, `user_sessions` (revocable `token_jti`), `organizations`, `organization_roles`, `organization_members` (`uq_org_members_org_user`), `organization_invitations` (`delivery_status='pending_email_provider'`), `tenant_settings`, `tenant_provider_configs` (`uq_tenant_provider_org_slug`), `saas_plans`, `organization_subscriptions`, `billing_invoices` (`is_sandbox=True`, `$0.00`).
- **Tenant BYOK Lifecycle Extensions (`0009_tenant_byok_lifecycle`):**
  - `tenant_provider_configs`: `priority`, `discovered_models`, `disabled_models`, `credential_version`, `encryption_key_id`, `credential_revoked_at`, `last_discovery_at`, `last_validation_error`, `config_version`, defaulting `validation_status='pending_validation'`.
  - Custom tenant BYOK routing targets keep `provider_id=None` so PostgreSQL `ProviderAttempt` foreign keys remain valid without global catalog collisions.
- **Plans, Entitlements & Authoritative Usage Extensions (`0010_plans_entitlements_usage_quotas`):**
  - `saas_plans`: `description`, `is_active`, `plan_version`, `max_workspaces`, `max_concurrent_requests`, `allowed_providers`, `allowed_models`, `feature_flags`, `updated_at`.
  - `organization_subscriptions`: `effective_at`, `grace_period_end`, `canceled_at`.
  - `organization_subscription_history`: immutable plan transition and status audit table.
  - `organization_usage_periods` (unique `(organization_id, period_key)` UTC `YYYY-MM`): authoritative PostgreSQL counters (`requests_used`, `requests_reserved`, `input_tokens`, `output_tokens`, `total_tokens`, `tokens_reserved`, `unavailable_token_requests`, `in_flight_requests`, `last_reconciled_at`).
  - `organization_usage_ledger` (unique `request_id`): idempotent logical request accounting preventing retry/failover double counting and keeping unreported upstream tokens strictly `NULL`.
- **Existing Tables Extended Safely (Backward Compatible):**
  - `api_keys.organization_id`, `api_keys.description`, `api_keys.scopes`, `api_keys.created_by_user_id`
  - `routing_policies.organization_id`, `uq_routing_policies_org_name`
  - `gateway_requests.organization_id`, `gateway_requests.user_id`
  - `admin_audit_logs.organization_id`, `admin_audit_logs.actor_user_id`
- **Transactional Email & Onboarding Extensions (`0011_email_delivery_onboarding`):**
  - `users`: `email_verified_at`, `onboarding_completed_at`.
  - `organization_invitations`: `declined_at`, `revoked_at`, `revoked_by_user_id`, `resend_count`, `last_sent_at`, `outbox_message_id`.
  - `email_verification_tokens` & `password_reset_tokens`: salted SHA-256 token hashes only (`uver_` / `urst_`), atomic single-use consumption, expiration, and revocation.
  - `email_outbox` & `email_delivery_attempts`: `SecretVault` (`vault:v2:`) encrypted ephemeral action URLs wiped immediately to `NULL` once `SUBMITTED`, exponential backoff retries (`RETRY_SCHEDULED` -> `DEAD_LETTER`), stale worker lock recovery, and sanitized SMTP telemetry.
- **Commercial Billing, Decimal Metering & Sandbox Checkout Extensions (`0012_commercial_billing_metering`):**
  - `billing_pricing_versions`: versioned active/historical catalog (`plan_slug`, `currency`, `Numeric` subscription/request/token rates, `provider_model_rates` JSON, `tax_rate_pct`).
  - `billing_invoices` extended: `pricing_version_id`, `billing_period_key`, `currency`, `plan_slug`, `reported_input_tokens`, `reported_output_tokens`, `unavailable_token_requests`, `billable_requests`, `billable_tokens`, `Numeric` amounts (`subscription_amount`, `usage_amount`, `adjustments_amount`, `tax_rate_pct`, `tax_amount`, `total_amount`), `pricing_available`, `pricing_snapshot`, `line_items`, lifecycle timestamps (`due_date`, `issued_at`, `paid_at`, `voided_at`), composite `uq_billing_invoices_org_idemp`.
  - `billing_adjustments`, `billing_transactions` (`mode="SANDBOX"`, unique `payment_reference`, no PAN/CVV), and `billing_webhook_events` (HMAC-SHA256 signature verification & unique `event_id` deduplication).
- Nullable `organization_id` preserves pre-Phase-12 gateway request history, legacy virtual keys, and system-level single-tenant unit tests without data loss.

---

## 3. Security Boundaries & Cryptography

| Mechanism | Implementation | Secret Handling |
| :--- | :--- | :--- |
| **User Passwords** | `hash_password` / `verify_password` (`hashlib.scrypt`, `N=16384, r=8, p=1`, 16-byte random salt, `hmac.compare_digest`) | Stored hashed only (`password_hash`) |
| **SaaS Sessions** | `issue_session_token` / `verify_session_token` (`usess_<b64>.<hmac-sha256>`) + `user_sessions.is_revoked` | Token redacted in logs (`[REDACTED]`); sessionStorage only on client |
| **Tenant BYOK Vault** | `SecretVault` (`vault:v2:<key_id>:<nonce_b64u>:<ct_and_tag_b64u>`) using **AES-256-GCM** (`AESGCM`) + **HKDF-SHA256** (`info=byok-cred:<key_id>`) + 12-byte CSPRNG nonce + AAD (`organization_id:provider_slug`), with `BYOK_PREVIOUS_ENCRYPTION_KEYS` rotation (`reencrypt_only`) and legacy `vault:v1:` read support | Plaintext decrypted in memory during validation/execution only; API returns `has_credential` & 4-char hint; `vault:v[12]:...` redacted in logs |
| **Zero-Paid BYOK Policy** | `_enforce_zero_paid_byok_policy` blocks paid URLs (`api.openai.com`, `api.anthropic.com`, `.openai.azure.com`) & billing flags (`403`); `gemini_enabled=false` enforced; revoked/disabled/tampered tenant configs fail closed (`503`) | Zero paid fallbacks; audited as `saas.byok_provider.access_denied` |
| **Platform vs Tenant** | `get_platform_admin_context` checks `user.is_platform_admin` or platform `admin_api_key`; `PlatformOrDevAdminDep` (Phase 18 `P18-01`) additionally locks down global `/admin/providers`, `/admin/quotas`, `/admin/discovery/*`, `/admin/rate-limits`, and `/admin/circuit-breakers*` against tenant-only `org_owner`/`org_admin` or org virtual keys | Separation enforced server-side (`403 Forbidden`) |
| **Tenant Cross-Access** | `SaasService.require_org_access` + repository `organization_id` filters | `403 Forbidden` / `404 Not Found` |
| **Entitlement & Quota Admission** | `EntitlementEngine` (fail-closed status/grace/feature checks + 15s TTL & `gw:entitlement:ver:<org_id>` invalidation) → `UsageQuotaService.reserve_execution_quota` (`SELECT ... FOR UPDATE` + conditional `UPDATE`) → `acquire_concurrency_slot` (`gw:conc:org:<org_id>` Lua ZSET + PG fallback) → `DistributedRateLimiter` (`gw:rl:org:<org_id>`) | Structured HTTP `429` + `Retry-After`; rejected requests roll back reservations cleanly; `POST .../quotas/reconcile` rebuilds totals from ledger |
| **Production Edge, Host & Readiness (Phase 17)** | `TrustedHostMiddleware` (`TRUSTED_HOSTS`), `uvicorn --proxy-headers`, Nginx `/ready` + exact `/saas/providers` SPA match + [`nginx-tls.conf`](file:///C:/Users/preet/Desktop/UserReady/deploy/nginx-tls.conf) TLS/WebSocket template, [`docker-compose.prod.yml`](file:///C:/Users/preet/Desktop/UserReady/docker-compose.prod.yml) (`ports: !reset []` on PG/Redis/Backend), `GET /ready` (`200`/`503`), 22-table [`restore_postgres_verify.ps1`](file:///C:/Users/preet/Desktop/UserReady/scripts/restore_postgres_verify.ps1) & [`verify_redis_persistence.ps1`](file:///C:/Users/preet/Desktop/UserReady/scripts/verify_redis_persistence.ps1) | Spoofed `Host` returns `400`; `/saas/` returns `Cache-Control: no-store`; zero credentials printed in operational scripts or `/ready` |
