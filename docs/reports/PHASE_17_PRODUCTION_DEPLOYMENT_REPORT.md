# Phase 17 Production Deployment & Operations Report

**Project:** USEReady — Intelligent AI Gateway SaaS  
**Root Directory:** `C:\Users\preet\Desktop\UserReady`  
**Phase Status:** Local Production Hardening, Readiness Probe (`/ready`), `TrustedHostMiddleware`, Proxy Headers, 22-Table Isolated Backup/Restore, Redis Persistence & Operations Automation **`LIVE_VERIFIED`** / **`OPERATIONAL`**; External Public Deployment, Domain DNS & Live CA TLS Certificate **`PENDING_OWNER_ACTION`** (Local-Only Stack at `http://127.0.0.1:3000`); Zero-Paid & Sandbox Policies **`LIVE_VERIFIED`**

---

## 1. Deployment Target & Scope Honesty

- **Active Deployment Target:** **Local Production-Hardened Docker Compose Stack** on Windows 11 Pro host (`http://127.0.0.1:3000` Nginx entrypoint -> internal Docker `backend:8000`, `postgres:5432`, `redis:6379`, plus host Ollama `host.docker.internal:11434`).
- **External Cloud / VPS Deployment:** **NOT DEPLOYED EXTERNALLY** (`PENDING_OWNER_ACTION`). No external hosting subscription, cloud VPS, registered domain, TLS CA certificate, or owner SMTP provider exists under the zero-paid policy; therefore no fake public URL or public HTTPS deployment is claimed.
- **Zero-Paid & Sandbox Enforcement (`LIVE_VERIFIED`):**
  - `ZERO_PAID_API_POLICY=true`
  - `ALLOW_PAID_PROVIDERS=false`
  - `MAX_MONTHLY_SPEND_USD=0.0`
  - `BILLING_MODE=sandbox`
  - `BILLING_LIVE_PAYMENTS_ENABLED=false`
  - Live `/ready` & `/health` confirm zero-paid and sandbox billing remain active; `POST /saas/orgs/{id}/providers` rejects paid OpenAI BYOK with HTTP `403`.

---

## 2. Architecture & Operational Hardening Implemented

### Backend Production Controls (`backend/`)
- **`TrustedHostMiddleware` & Proxy Configuration (`backend/app/core/config.py`, `backend/app/main.py`, `backend/Dockerfile`):**
  - Added `TRUSTED_HOSTS` (`trusted_hosts: list[str]`) and `TrustedHostMiddleware` rejecting spoofed `Host` headers (`HTTP 400`). `validate_production_security()` fails closed if `ENVIRONMENT=production` configures empty or wildcard `*` `TRUSTED_HOSTS` or short explicit `SAAS_SESSION_SECRET` (`<16` chars).
  - Fixed pydantic-settings `NoDecode` annotations on `byok_previous_encryption_keys` and `fallback_routes` so empty Compose environment variables decode cleanly.
  - Enabled `--proxy-headers` and `--timeout-graceful-shutdown 15` in `backend/Dockerfile`.
  - Extended `SecurityHeadersMiddleware` (`backend/app/middleware/security.py`) to apply `Cache-Control: no-store` to `/saas/` endpoints alongside `/v1/` and `/admin/`, while keeping HSTS omitted on plain HTTP.
- **Strict Readiness Endpoint (`GET /ready`) (`backend/app/api/v1/health.py`, `backend/app/services/health_service.py`, `backend/app/schemas/health.py`):**
  - Evaluates live PostgreSQL connectivity (`SELECT 1`), Redis connectivity (`PING`), and non-secret policy/operational flags (`require_auth`, `billing_mode`, `live_payments_enabled`, `email_enabled`, `discovery_enabled`, `ollama_enabled`, `groq_enabled`, `gemini_enabled`).
  - Returns **HTTP `200`** when ready and **HTTP `503 Service Unavailable`** when PostgreSQL or required Redis is unreachable, without leaking credentials.

### Nginx, Compose & TLS Readiness (`frontend/`, `deploy/`, `.env*.example`)
- **Frontend Nginx Proxy Fix & `/ready` Route (`frontend/nginx.conf`):**
  - Added `location = /ready` proxy route to `http://backend:8000/ready`.
  - Fixed deep-link routing bug discovered during live smoke testing: added exact `location = /saas/providers` serving `/index.html` cleanly before `location ^~ /saas/` so browser reloads on `/saas/providers` return `200 OK` instead of `404`.
- **Production HTTPS Reference (`deploy/nginx-tls.conf`):**
  - Updated to Nginx `http2 on;` directive, added WebSocket upgrade map (`Upgrade`/`Connection`), `X-Forwarded-Proto https`, `X-Forwarded-Host`, `X-Forwarded-Port`, `X-Request-ID`, `X-Correlation-ID`, `X-Organization-ID`, proxy timeouts (`10s`/`60s`), TLSv1.2/TLSv1.3 AEAD ciphers, HTTP->HTTPS `301` redirect, and `Strict-Transport-Security` strictly on port `443`.
  - **HTTPS Status:** `PENDING_OWNER_ACTION` (config syntax verified via `nginx -t`; live TLS requires owner domain + CA certificate).
- **Production Compose Overlay (`docker-compose.yml`, `docker-compose.prod.yml`, `.env.example`, `.env.production.example`):**
  - `docker-compose.prod.yml` strips host ports (`!reset []`) from `postgres`, `redis`, and `backend`, exposes only `127.0.0.1:3000->8080` on `frontend` (`depends_on: backend: service_healthy`), and enforces `ENVIRONMENT=production`, `REQUIRE_AUTH=true`, `EXPOSE_DOCS_IN_PRODUCTION=false`, `BILLING_MODE=sandbox`, `BILLING_LIVE_PAYMENTS_ENABLED=false`, `ZERO_PAID_API_POLICY=true`, and required `TRUSTED_HOSTS` / `SAAS_SESSION_SECRET` / `BYOK_ENCRYPTION_KEY` / `BILLING_WEBHOOK_SECRET`.

### Database, Redis & Operational Automation (`scripts/`, `deploy/DEPLOYMENT_HARDENING.md`)
- Updated [`restore_postgres_verify.ps1`](file:///C:/Users/preet/Desktop/UserReady/scripts/restore_postgres_verify.ps1) to verify `.dump.sha256` integrity and validate row counts across **22 tables** (core + Phase 12–16 SaaS, email, and billing tables) inside an isolated temporary database (`llm_gateway_restore_verify`).
- Added [`list_backups.ps1`](file:///C:/Users/preet/Desktop/UserReady/scripts/list_backups.ps1), [`verify_redis_persistence.ps1`](file:///C:/Users/preet/Desktop/UserReady/scripts/verify_redis_persistence.ps1), [`pre_migration_check.ps1`](file:///C:/Users/preet/Desktop/UserReady/scripts/pre_migration_check.ps1), and [`ops_status.ps1`](file:///C:/Users/preet/Desktop/UserReady/scripts/ops_status.ps1) — zero credentials printed, zero destructive Redis commands.

---

## 3. Verification Matrix & Evidence

| Check / Subsystem | Status | Observed Verification Result |
|---|---|---|
| Docker Compose Config Validation | `LIVE_VERIFIED` | `docker compose config --quiet` -> `0`; `docker compose --env-file .env.production.example -f docker-compose.yml -f docker-compose.prod.yml config --quiet` -> `0` |
| Nginx Runtime & TLS Template Validation | `LIVE_VERIFIED` (template syntax) / `PENDING_OWNER_ACTION` (live TLS cert) | `docker compose exec -T frontend nginx -t` -> `syntax is ok / test is successful`; `deploy/nginx-tls.conf` tested in `nginx:1.27-alpine` with ephemeral self-signed test cert -> `nginx -t` `test is successful` |
| Frontend TypeScript Lint & Production Build | `LIVE_VERIFIED` | `npm run lint` (`tsc --noEmit`) + `npm run build` (`tsc -b && vite build`) -> `0` errors (`dist/assets/index-Ca8b-48o.css`, `dist/assets/index-C4NqKVpx.js`) |
| Phase 17 Automated Tests (`test_phase17_deployment_ops.py`) | `UNIT_TESTED` | `2 passed in 4.42s` (`/ready` `200`/`503` degraded + zero secret leak, `TrustedHostMiddleware` `400`, prod fail-closed validators, `/saas/` `no-store`) |
| Complete Backend Regression Suite (`pytest -v`) | `UNIT_TESTED` | `84 passed, 11 skipped (opt-in live tests), 0 failed in 160.71s` |
| Ephemeral Production Startup vs Live PG & Redis | `LIVE_VERIFIED` | Real FastAPI (`ENVIRONMENT=production`, `REQUIRE_AUTH=true`, `TRUSTED_HOSTS=127.0.0.1,localhost`) on loopback port: `/ready` -> `200`, `/docs` & `/openapi.json` -> `404`, untrusted `Host` -> `400`, unauth admin -> `401`, gateway key -> `403`, admin key -> `200`, `/saas/billing/overview` unauth -> `401` + `Cache-Control: no-store` |
| PostgreSQL 16 Revision, Backup & 22-Table Restore | `LIVE_VERIFIED`, `OPERATIONAL` | Alembic `0012_commercial_billing_metering (head)`; backup `llm_gateway_20261217_075958.dump` (`134,561` bytes, `SHA256=d9c771e115fb1435cfdef3a0d51b65a446c0ebf9d4d650ad252d22d019d7d5e5`); isolated restore verified `TABLES_VERIFIED=22`, `ROW_COUNTS_MATCH=True`; 7/7 backups `SHA256_OK` |
| Redis 7 Persistence & Capacity | `LIVE_VERIFIED`, `OPERATIONAL` | Authenticated `PING -> PONG`, `appendonly=yes`, `maxmemory-policy=noeviction`, `maxmemory=201326592` (`192 MiB`), `used_memory=1.06M`, `aof_last_bgrewrite_status=ok`, write/read/delete probe clean |
| Tenant Isolation, Zero-Paid BYOK & Live Ollama via Nginx | `LIVE_VERIFIED` | Through `http://127.0.0.1:3000`: SPA routes (`/`, `/plans`, `/billing`, `/billing/invoices`, `/onboarding`, `/saas/providers`) `200 OK` + security headers (no HSTS on HTTP); cross-tenant `403` + `no-store`; OpenAI paid BYOK `403`; real Ollama `qwen2.5:0.5b` inference `$0.00`; exact baseline preserved `(45, 14, 0, 0, 5, 0, 0, 0, 0)` |
| Full Stack Restart & Recovery (`docker compose restart`) | `LIVE_VERIFIED`, `OPERATIONAL` | All 4 containers (`postgres`, `redis`, `backend`, `frontend`) restarted cleanly to `Up (healthy)`, combined RAM `~114.66 MiB`, `/health` `healthy`, `/ready` `ready=True` |
| Chromium UI E2E (Phases 11/13/14/15/16) | `PENDING` / `BLOCKED` | Browser session remains user-controlled; not retried to avoid takeover interruption |
| External Hosting, Domain, TLS CA Cert, Prod SMTP & Groq Rotation | `PENDING_OWNER_ACTION` | Requires project owner infrastructure/credentials |

---

## 4. Required Owner Actions & Known Limitations

1. **External Infrastructure & HTTPS (`PENDING_OWNER_ACTION`):** Provision a host/VPS or approved free hosting environment, register a domain, obtain trusted TLS CA certificates for [`deploy/nginx-tls.conf`](file:///C:/Users/preet/Desktop/UserReady/deploy/nginx-tls.conf), populate host-secured `.env.production` from [`.env.production.example`](file:///C:/Users/preet/Desktop/UserReady/.env.production.example), and launch with `docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml up -d --build`.
2. **Groq API Key Rotation (`PENDING_OWNER_ACTION`):** Rotate the previously chat-exposed Free Plan Groq key at `console.groq.com` and recreate `backend`.
3. **Production SMTP Provider (`PENDING_OWNER_ACTION`):** Supply owner-approved SMTP credentials before enabling `EMAIL_ENABLED=true`.
4. **Hardware & Sandbox Ceilings:** Host RAM is `~8 GB` CPU-only (`qwen2.5:0.5b` only); live payments remain disabled (`BILLING_MODE=sandbox`).
5. **Browser E2E Backlog (`PENDING` / `BLOCKED`):** Outstanding interactive Chromium checks across `/security/access-control`, `/saas/providers`, `/usage`, `/platform/plans`, Phase 15 email/onboarding screens, and Phase 16 `/billing*` screens await user release of browser control.
