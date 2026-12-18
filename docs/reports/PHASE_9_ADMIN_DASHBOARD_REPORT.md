# Phase 9 — Complete Admin Dashboard & Frontend Integration Report

**Project:** USEReady LLM Gateway — Intelligent Routing, Automatic Failover & Cost Optimization  
**Root Directory:** [UserReady](file:///C:/Users/preet/Desktop/UserReady)  
**Date:** 2026-12-13  
**Policy Constraints Preserved:** `ZERO_PAID_API_POLICY=true`, `ALLOW_PAID_PROVIDERS=false`, `MAX_MONTHLY_SPEND_USD=0.0`

---

## 1. Initial Audit Summary

Before modifying files in Phase 9, inspection of the Phase 8 codebase established:

- **Completed before Phase 9:** Real FastAPI gateway (`POST /v1/chat/completions` with streaming SSE, Ollama + Groq free-tier adapters, request persistence, provider attempt persistence, usage aggregation `/v1/usage`, Redis Lua rate limiting & circuit breakers, provider/model discovery, API key RBAC & audit logging), Docker Compose 4-container stack behind Nginx (`http://127.0.0.1:3000`), light green-and-white design tokens (`#F7F9F7`, `#FFFFFF`, `#397B61`, `#E5F1E9`, `#26332D`, `#77827B`, `#E8EDE9`).
- **Gaps identified at start of Phase 9:**
  1. **Overview dashboard (`OverviewPage.tsx`, `useOverviewData.ts`):** Still contained static `DemoNoticeBanner` and hardcoded `demoData` rather than live metrics from `/v1/usage`, `/v1/requests`, and `/admin/providers`.
  2. **Routing policies (`RoutingPoliciesPage.tsx`):** No persisted PostgreSQL table, repository, admin CRUD API, or gateway priority resolution yet.
  3. **Usage & cost analytics (`CostAnalyticsPage.tsx`):** Needed real `/v1/usage`, `/admin/quotas`, failed request analysis, and explicit `$0.00` local Ollama vs reported spend metrics, plus real `avg_duration_ms` and persisted prompt/completion token totals (`QuotaGuardrailItemSchema`) from the backend.
  4. **Chat playground:** Missing dedicated route/page for interactive non-streaming and incremental SSE testing against live `/admin/models?status=available` and `/v1/chat/completions`.
  5. **Provider monitoring (`ProviderHealthPage.tsx`) & API keys (`ApiKeysPage.tsx`):** Needed PostgreSQL/Redis/discovery status telemetry, Groq & Ollama card, rate-limit window usage, provider error history, and per-key TPM cap creation/display alongside live Redis usage.
- **Additional closure fix during verification:** Added first-class `REQUIRE_AUTH` (`require_auth: bool = False`) support to [config.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/core/config.py) so `REQUIRE_AUTH=true` enforces both gateway and admin authentication while `ENVIRONMENT=production` explicitly rejects `REQUIRE_AUTH=false`.

---

## 2. Files Created & Modified

### Backend & Infrastructure Config
- **Created** [routing_policy.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/models/routing_policy.py) — SQLAlchemy ORM model `RoutingPolicyRecord` (`routing_policies` table).
- **Modified** [__init__.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/models/__init__.py) — Exported `RoutingPolicyRecord`.
- **Created** [0007_routing_policies.py](file:///C:/Users/preet/Desktop/UserReady/backend/alembic/versions/0007_routing_policies.py) — Alembic migration creating `routing_policies` (`0007_routing_policies (head)`).
- **Created** [routing_policy_repository.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/repositories/routing_policy_repository.py) — CRUD repository `RoutingPolicyRepository`.
- **Created** [routing.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/schemas/routing.py) — Pydantic schemas for routing policies.
- **Created** [admin_routing.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/api/v1/admin_routing.py) — Admin routes `GET/POST /admin/routing-policies` and `PUT/DELETE /admin/routing-policies/{policy_id}` enforcing `AdminAuthContextDep`, `AdminAuditLog` entries, and `403 budget_restriction` on paid/disabled providers.
- **Modified** [main.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/main.py) — Mounted `admin_routing` router.
- **Modified** [gateway_service.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/services/gateway_service.py) — Consults `RoutingPolicyRepository.resolve_active_for_model(model_id)` under zero-paid eligibility rules.
- **Modified** [observability_repository.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/repositories/observability_repository.py), [observability.py (schema)](file:///C:/Users/preet/Desktop/UserReady/backend/app/schemas/observability.py), [observability.py (api)](file:///C:/Users/preet/Desktop/UserReady/backend/app/api/v1/observability.py) — Added real `avg_duration_ms: float | None`.
- **Modified** [registry.py (schema)](file:///C:/Users/preet/Desktop/UserReady/backend/app/schemas/registry.py), [admin_registry.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/api/v1/admin_registry.py) — Added `prompt_tokens_total` and `completion_tokens_total`.
- **Modified** [config.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/core/config.py), [docker-compose.yml](file:///C:/Users/preet/Desktop/UserReady/docker-compose.yml), [.env.example](file:///C:/Users/preet/Desktop/UserReady/.env.example), [backend/.env.example](file:///C:/Users/preet/Desktop/UserReady/backend/.env.example) — Wired `REQUIRE_AUTH` toggle and fail-closed production check.
- **Created** [test_routing_policies.py](file:///C:/Users/preet/Desktop/UserReady/backend/tests/test_routing_policies.py) and **Modified** [test_security_hardening.py](file:///C:/Users/preet/Desktop/UserReady/backend/tests/test_security_hardening.py) — Added `test_require_auth_flag_and_production_bypass_prevention`.

### Frontend
- **Types & Services:** [observability.ts](file:///C:/Users/preet/Desktop/UserReady/frontend/src/types/observability.ts), [registry.ts](file:///C:/Users/preet/Desktop/UserReady/frontend/src/types/registry.ts), [gateway.ts](file:///C:/Users/preet/Desktop/UserReady/frontend/src/types/gateway.ts), [routing.ts](file:///C:/Users/preet/Desktop/UserReady/frontend/src/types/routing.ts), [routingService.ts](file:///C:/Users/preet/Desktop/UserReady/frontend/src/services/routingService.ts).
- **Feature Modules & Navigation:**
  - [useOverviewData.ts](file:///C:/Users/preet/Desktop/UserReady/frontend/src/hooks/useOverviewData.ts), [OverviewPage.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/features/overview/OverviewPage.tsx), [ProviderHealthSummary.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/features/overview/components/ProviderHealthSummary.tsx), [QuickActionsPanel.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/features/overview/components/QuickActionsPanel.tsx).
  - [RoutingPoliciesPage.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/features/routing/RoutingPoliciesPage.tsx).
  - [CostAnalyticsPage.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/features/analytics/CostAnalyticsPage.tsx) (also shortened `Persisted Prompt / Completion Tokens` table header to `Tokens (In / Out)` after spotting visual column-header ellipsis truncation in Chromium).
  - [PlaygroundPage.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/features/playground/PlaygroundPage.tsx), [navigationConfig.ts](file:///C:/Users/preet/Desktop/UserReady/frontend/src/app/navigationConfig.ts), [router.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/app/router.tsx).
  - [ProviderHealthPage.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/features/requests/ProviderHealthPage.tsx), [ApiKeysPage.tsx](file:///C:/Users/preet/Desktop/UserReady/frontend/src/features/security/ApiKeysPage.tsx).

---

## 3. Module Status & Honest Browser Classification

> Note: Per Phase 9 rules, a page is marked **LIVE_VERIFIED** only where full real-backend rendering or UI workflow was actually observed in Chromium. Pages whose SPA HTML + Nginx backend APIs were verified via `urllib`/E2E scripts, or where interactive Chromium testing stopped upon `BROWSER_USER_TAKEOVER`, are marked honestly as **IMPLEMENTED** / **INTEGRATION_TESTED** / **PENDING** for interactive browser verification.

| # | Module / Route | Classification | Browser E2E Status & Evidence |
|---|---|---|---|
| 1 | **Dashboard Overview (`/`)** | **LIVE_VERIFIED**, **OPERATIONAL** | Verified in Chromium at `1280×800`: HTTP `200`, no `DemoNoticeBanner`, live KPIs (`Total Requests 33`, `Success Rate 27.3%`, `Tokens & Latency 872 / Avg 3930 ms`, `Spend / Policy Cap $0.00`), live `Supported Providers` (`Groq · Free Tier`, `Ollama (Local)`), and `DB: connected • Redis: connected`. |
| 2 | **Routing Policies (`/routing-policies`)** | **UNIT_TESTED**, **LIVE_VERIFIED**, **OPERATIONAL** | Verified in Chromium UI (`phase9-ui-test` create, PostgreSQL persistence badge, delete cleanup), `pytest` (`test_routing_policies.py`), and Nginx CRUD + `403 budget_restriction` E2E probe. |
| 3 | **Cost Analytics (`/analytics/cost`)** | **IMPLEMENTED**, **INTEGRATION_TESTED**, **OPERATIONAL** (Browser re-verify **PENDING** for column header edit) | Initial Chromium `1280×800` load captured [step_2_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/45c97cbd-1d9b-486f-ae46-25879adba5fb/.system_generated/logs/media/step_2_media_0.png): rendered `Cost & Failure Analytics`, `$0.0000` spend, `128 tok` Ollama (`$0.0000`), `923 tok` Groq (`$0.0000`), `Daily Token Consumption` chart SVG, `Persisted Provider Quota Counters`, `Failed Request Analysis`, zero `Demo` text, and `1274px <= 1280px` page width. Column header truncation (`PERSISTED PRO...`) was fixed in `CostAnalyticsPage.tsx` -> `Tokens (In / Out)` and rebuilt into `llm-gateway-frontend`; post-edit browser reload stopped due to `BROWSER_USER_TAKEOVER`. |
| 4 | **Usage Analytics (`/analytics/usage`)** | **LIVE_VERIFIED**, **OPERATIONAL** | Verified in Chromium at `1280×800` ([step_4_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/41cf10d5-c638-4e6c-926d-37a060c75c93/.system_generated/logs/media/step_4_media_0.png), [step_8_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/41cf10d5-c638-4e6c-926d-37a060c75c93/.system_generated/logs/media/step_8_media_0.png)): HTTP `200`, `Total Requests 36` (`11 succeeded • 25 failed`), `Total Reported Tokens 1,051`, `648 / 403`, `$0.0000`, Daily SVG chart (`912.67 × 240`), `Usage by Provider`, `Usage by Model`. Interactive filtering (`ollama` -> `4 succeeded`, `128` tokens) and `Reset Filters` (restored `36` / `1,051`) verified; `bodyBox.width = 1274px <= 1280px` (zero page overflow); `failedRequests: []`. |
| 5 | **Provider Health (`/provider-health`)** | **LIVE_VERIFIED**, **OPERATIONAL** | Verified in Chromium at `1280×800` ([step_6_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/41cf10d5-c638-4e6c-926d-37a060c75c93/.system_generated/logs/media/step_6_media_0.png)): HTTP `200`, `PostgreSQL connected`, `Redis connected`, `Discovery Worker Manual / Standby`, `Groq` & `Ollama (Local)` `available`, 4 `CLOSED` Redis circuit breakers, live RPM/TPM windows, and masked `Recent Provider Error History`. `htmlBox.width = 1274px <= 1280px` (zero page overflow); `failedRequests: []`. Interactive `Reset` button click was not reached before `BROWSER_USER_TAKEOVER`. |
| 6 | **Requests & Logs (`/requests`)** | **LIVE_VERIFIED**, **OPERATIONAL** | Fully verified in Chromium at `1280×800` ([step_2_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/c878db22-96c1-4b15-b130-3da75d3a312e/.system_generated/logs/media/step_2_media_0.png), [step_8_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/c878db22-96c1-4b15-b130-3da75d3a312e/.system_generated/logs/media/step_8_media_0.png), [step_10_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/ed4f122c-3416-4f15-8fd3-91caff1f4d84/.system_generated/logs/media/step_10_media_0.png)): HTTP `200`, `36` real PostgreSQL rows, `htmlWidth = bodyWidth = 1274px <= 1280px`, `httpErrors: []`. Verified filter (`provider = ollama`, `status = succeeded` -> `4` matching rows) & `Reset Filters` (`36` total), `Next` pagination (`Showing 21–36 of 36`, `Next` disabled) & `Previous` (`Showing 1–20 of 36`), and clicking Request ID `9d3d329e-a650-4e1e-8897-24c3cb57dfcf` to open `Request Details` (`Correlation ID`, `API Key Identifier`, `Usage Reported`, `Retries / Fallback`, `budget_restriction`, `Chronological Provider Attempts`). |
| 7 | **Chat Playground (`/playground`)** | **IMPLEMENTED**, **INTEGRATION_TESTED**, browser E2E **PENDING** | SPA route returns HTTP `200`; Nginx proxy execution verified real Ollama non-streaming (`37` tokens, `$0.00`) and Groq SSE streaming (`3` SSE chunks -> `"proxy ok"`). Interactive Chromium UI submission walkthrough stopped before execution by `BROWSER_USER_TAKEOVER` on `agent-tab-5` after `/requests` completed. |
| 8 | **API Keys (`/security/api-keys`)** | **IMPLEMENTED**, **INTEGRATION_TESTED**, browser E2E **PENDING** | SPA route returns HTTP `200`; Nginx API lifecycle (`201` create with single plaintext -> `200` masked list without plaintext -> `POST /revoke` -> `401` rejected) and `REQUIRE_AUTH=true` isolation verified via API scripts. Interactive Chromium create/revoke clicks not reached due to `BROWSER_USER_TAKEOVER` on `agent-tab-5`. |
| 9 | **Access Control (`/security/access-control`)** | **IMPLEMENTED**, **INTEGRATION_TESTED**, browser E2E **PENDING** | SPA route returns HTTP `200`; RBAC (`401`/`403`/`200`) and `AdminAuditLog` entries verified in unit & live `REQUIRE_AUTH=true` container tests. Interactive Chromium `sessionStorage` token test not reached due to `BROWSER_USER_TAKEOVER` on `agent-tab-5`. |

---

## 4. Browser Verification, Screenshots & Console Errors

- **Captured Screenshots:**
  - Overview & Routing Policies UI pass (`afc1d27f`): [afc1d27f media](file:///C:/Users/preet/.gemini/antigravity/brain/afc1d27f-31d0-45d6-bc3b-1dd10fec0206/.system_generated/logs/media) (`step_2_media_0.png` through `step_18_media_0.png`).
  - `/analytics/cost` at `1280×800` (`45c97cbd`): [step_2_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/45c97cbd-1d9b-486f-ae46-25879adba5fb/.system_generated/logs/media/step_2_media_0.png).
  - `/analytics/usage` & `/provider-health` at `1280×800` (`41cf10d5`): [step_2_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/41cf10d5-c638-4e6c-926d-37a060c75c93/.system_generated/logs/media/step_2_media_0.png), [step_4_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/41cf10d5-c638-4e6c-926d-37a060c75c93/.system_generated/logs/media/step_4_media_0.png), [step_6_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/41cf10d5-c638-4e6c-926d-37a060c75c93/.system_generated/logs/media/step_6_media_0.png) (`/provider-health`), [step_8_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/41cf10d5-c638-4e6c-926d-37a060c75c93/.system_generated/logs/media/step_8_media_0.png) (`/analytics/usage`).
  - `/requests` at `1280×800` (`c878db22` & `ed4f122c`): [c878db22/step_2_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/c878db22-96c1-4b15-b130-3da75d3a312e/.system_generated/logs/media/step_2_media_0.png), [c878db22/step_8_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/c878db22-96c1-4b15-b130-3da75d3a312e/.system_generated/logs/media/step_8_media_0.png) (filter/reset), [ed4f122c/step_8_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/ed4f122c-3416-4f15-8fd3-91caff1f4d84/.system_generated/logs/media/step_8_media_0.png) (page 2 `Showing 21–36 of 36`), [ed4f122c/step_10_media_0.png](file:///C:/Users/preet/.gemini/antigravity/brain/ed4f122c-3416-4f15-8fd3-91caff1f4d84/.system_generated/logs/media/step_10_media_0.png) (`Request Details` drawer open).
- **Console / Page Errors & Overflow:**
  - `Overview` (`/`), `Routing Policies` (`/routing-policies`), `Usage Analytics` (`/analytics/usage`), `Provider Health` (`/provider-health`), and `Requests & Logs` (`/requests`) showed `0` failed network requests (`failedRequests: []` / `failedNet: []` / `httpErrors: []`) and `bodyBox.width = 1274px <= 1280px` (zero page overflow) at `1280×800`. Note: on `/analytics/usage`, the `Usage by Model` table sits inside its card `overflow-x-auto` wrapper (`589.9px` wide inside half-grid card).
  - `/analytics/cost` (`step_2_media_0.png`): `bodyBox.width = 1274px <= 1280px` (`ok: true`, zero page horizontal overflow), SVG chart rendered (`svgCount` > 0); caught and fixed narrow half-width card column header ellipsis (`PERSISTED PRO...` -> `Tokens (In / Out)`).
  - Remaining 3 interactive browser passes (`/playground`, `/security/api-keys`, `/security/access-control`) were interrupted by `[BROWSER_USER_TAKEOVER]` on `agent-tab-5` right after `/requests` completed `step_10`; those 3 pages remain **PENDING** interactive Chromium testing.

---

## 5. Production Authentication Verification (`REQUIRE_AUTH=true`)

Executed BOTH unit tests (`test_require_auth_flag_and_production_bypass_prevention`) and an ephemeral **live FastAPI server inside `llm-gateway-backend`** (`127.0.0.1:8001` connected to live Docker PostgreSQL and Redis) with `ENVIRONMENT=production` and `REQUIRE_AUTH=true`:

| Verification Check | Observed Result |
|---|---|
| `ENVIRONMENT=production` with `REQUIRE_AUTH=false` (even with hashes & pepper set) | Rejected at startup with `ValueError` (`PROD_BYPASS_BLOCKED: True`) |
| Production `/docs` exposure (`EXPOSE_DOCS_IN_PRODUCTION=false`) | HTTP `404` (`PROD_DOCS_DISABLED_STATUS: 404`) |
| Missing admin credentials on `/admin/api-keys` & `/admin/routing-policies` | HTTP `401` (`MISSING_ADMIN_CREDS_STATUS: 401`, `MISSING_ADMIN_ROUTING_STATUS: 401`) |
| Gateway-role key on `/admin/api-keys` | HTTP `403` (`GATEWAY_ON_ADMIN_STATUS: 403`) |
| Valid admin credential on `/admin/api-keys` & `/admin/providers` | HTTP `200` (`ADMIN_ON_API_KEYS_STATUS: 200`, `ADMIN_ON_PROVIDERS_STATUS: 200`) |
| Admin issues virtual `gateway` key (`POST /admin/api-keys`) | HTTP `201`, masked in subsequent `GET /admin/api-keys` (`VIRTUAL_KEY_MASKED_IN_LIST: True`), allowed on `GET /v1/usage` (`200`), denied on `/admin/api-keys` (`403`) |
| Revocation (`POST /admin/api-keys/{key_id}/revoke`) & reuse | Revoke `200`; subsequent call on `/v1/usage` rejected with HTTP `401` (`REVOKED_KEY_ON_USAGE_STATUS: 401`) |
| Application logs & non-creation API responses scanned for `admin_secret`, `gw_secret`, `pepper`, `virtual_gw`, `GROQ_API_KEY` | `SECRET_LEAKS_DETECTED: []` (zero leaks) |

---

## 6. Regression Test & Build Results (Latest Post-Edit Runs)

- **Backend Unit & API Test Suite (`pytest -v` in `backend/`):** **`57 passed, 11 skipped, 0 failed`** (`45.89s`).
- **Backend Live Integration Suite (live Docker PostgreSQL + Redis + Ollama `qwen2.5:0.5b`):** **`9 passed, 1 skipped, 0 failed`** (`6.76s`; `test_live_gemini_free_tier_chat_completion` intentionally skipped under zero-paid policy).
  - *Note found during test run:* Running `test_live_ollama_chat_completion_and_streaming` from the repo root picks up root `.env` (`REDIS_REQUIRED=true`), causing `database_url=None, redis_url=None` tests to fail unless run from `backend/` (`REDIS_REQUIRED=false`). Executing from `backend/` passes cleanly.
- **Frontend TypeScript Lint (`npm run lint` / `tsc --noEmit`):** **0 errors** (PASSED).
- **Frontend Vite Production Build (`npm run build`):** **`2504 modules transformed`**, built cleanly in **`17.17s`** (local) and **`15.98s`** (inside Docker image).
- **Docker Compose Status (`docker compose ps`):**
  - `llm-gateway-backend`: **Up (healthy)** (`127.0.0.1:8000->8000/tcp`)
  - `llm-gateway-frontend`: **Up (healthy)** (`127.0.0.1:3000->80/tcp`)
  - `llm-gateway-postgres`: **Up (healthy)** (`127.0.0.1:5432->5432/tcp`)
  - `llm-gateway-redis`: **Up (healthy)** (`127.0.0.1:6379->6379/tcp`)
- **Nginx Live Probe (`/health` & `/analytics/cost` after final rebuild):** `/health` returned HTTP `200` (`postgresql: connected`, `redis: connected`, `zero_paid_api_policy: true`, `allow_paid_providers: false`, `monthly_spend_cap_usd: 0.0`); `/analytics/cost` returned HTTP `200`.

---

## 7. Bugs Fixed & Remaining Limitations

### Bugs Fixed in Closure Pass
1. **`REQUIRE_AUTH` Environment Toggle Gap:** Added `require_auth: bool = False` in `Settings` (`backend/app/core/config.py`), propagated through `docker-compose.yml`, `.env.example`, and `backend/.env.example`, ensuring `REQUIRE_AUTH=true` enables both gateway and admin auth and `ENVIRONMENT=production` explicitly blocks `REQUIRE_AUTH=false`.
2. **Analytics Card Table Column Clipping:** Shortened `Persisted Prompt / Completion Tokens` to `Tokens (In / Out)` in `CostAnalyticsPage.tsx` after identifying header ellipsis truncation inside the 2-column grid in `step_2_media_0.png`.

### Remaining Limitations
1. **Interactive Browser Walkthrough Incomplete (3 Pages Pending):** Interactive Chromium verification at `1280×800` is now **complete** across **6** modules: `/` (Overview), `/routing-policies`, `/analytics/cost` (pre-header-edit), `/analytics/usage`, `/provider-health`, and `/requests` (filter, reset, Next/Previous pagination, and Request Details). Interactive Chromium UI walkthroughs of `/playground`, `/security/api-keys`, and `/security/access-control` were interrupted by `[BROWSER_USER_TAKEOVER]` on `agent-tab-5` after `step_10` completed `/requests`, and remain **PENDING** once browser control is available.
2. **Local Compose Runtime Default:** The running `.env` keeps `ENVIRONMENT=development` (`REQUIRE_AUTH=false`) for frictionless local workspace inspection while `ENVIRONMENT=production` enforces fail-closed authentication. Set `REQUIRE_AUTH=true` (and `ADMIN_API_KEY_HASHES` / `GATEWAY_API_KEY_HASHES` / `GATEWAY_API_KEY_PEPPER`) for locked-down hosting.
3. **Google Gemini Remains Disabled:** Disabled per Phase 7 zero-paid/data-use policy (`GEMINI_ENABLED=false`).

---

**Stopping after Phase 9. Do not start Phase 10 until reviewed (and let me know if you release the browser tab to complete the remaining 3 pages in Chromium).**
