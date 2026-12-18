# Phase 7 — Stage 6 Report: Live Groq Provider Verification

**Project:** LLM Gateway — Intelligent Routing, Automatic Failover & Cost Optimization (`C:\Users\preet\Desktop\UserReady`)  
**Verification Date:** 2026-12-13  
**Policy Enforced:** `ZERO_PAID_API_POLICY=true`, `ALLOW_PAID_PROVIDERS=false`, `MAX_MONTHLY_SPEND_USD=0.0`

---

## 1. Executive Summary & Component Classifications

Live Groq Free Plan integration was verified end-to-end through the Dockerized FastAPI Gateway, PostgreSQL 16, and Redis 7 stack, alongside live local Ollama `qwen2.5:0.5b` fallback verification. **Google Gemini remained disabled (`GEMINI_ENABLED=false`)** and zero requests were sent to Gemini or any paid provider.

| Capability / Component | Classification | Notes |
|---|---|---|
| Local `GROQ_API_KEY` loading & credential redaction | **LIVE_VERIFIED** | Loaded cleanly in host `Settings()` and `llm-gateway-backend`; `[REDACTED_KEY]` masking verified |
| Groq Free Plan billing & rate-limit eligibility | **LIVE_VERIFIED** | Confirmed `x-ratelimit-limit-requests=1000` (RPD) and `x-ratelimit-limit-tokens=8000` (TPM); no billing added |
| Live Groq `/openai/v1/models` catalog discovery | **LIVE_VERIFIED** | 11 models retrieved; 4 verified Free Plan models marked `available`, 7 unverified/non-chat models marked `unavailable` |
| Live Groq non-streaming chat completion (`openai/gpt-oss-20b`) | **LIVE_VERIFIED** | HTTP `200`, `content="READY"`, `usage_reported=True`, `total_tokens=113`, `actual_cost_usd=0.0` |
| Live Groq SSE streaming completion (`openai/gpt-oss-20b`) | **LIVE_VERIFIED** | HTTP `200 text/event-stream`, 7 SSE chunks + `[DONE]`, `combined_content="streaming works on Groq"`, `total_tokens=177`, `actual_cost_usd=0.0` |
| PostgreSQL request, attempt, and quota persistence | **LIVE_VERIFIED** | Real `gateway_requests`, `provider_attempts`, and `quota_states` persisted (`requests_today=4`, `spend=0.0`) |
| Redis distributed rate limiting & circuit breaker (`provider:groq`) | **LIVE_VERIFIED** | Reconciled `tpm_used=177` against `tpm_limit=8000`; circuit breaker `closed` after live requests; concurrent/Lua tests passed |
| Controlled Groq-to-Ollama fallback (`qwen2.5:0.5b`) | **MOCKED** (primary failure) / **LIVE_VERIFIED** (Ollama fallback) | Intentional simulated Groq outage (`ProviderUnavailableError` 503) triggered genuine live execution on local Ollama `qwen2.5:0.5b` (`$0.0`) |
| Unverified/non-allowlisted Groq model blocking (`whisper-large-v3`) | **LIVE_VERIFIED** | Rejected locally with HTTP `503 NO_ELIGIBLE_PROVIDER` before calling Groq |
| Invalid Groq credentials (`401`) error handling & key masking | **LIVE_VERIFIED** | Live upstream HTTP `401` with placeholder invalid key mapped to `ProviderConfigurationError` without leaking key |
| Full Gateway + Local Ollama + Groq Free Plan runtime stack | **OPERATIONAL** | All 4 Docker containers healthy; backend unit, live DB/Redis/Ollama, and frontend lint/build checks passed |
| Groq live `429` quota exhaustion live trigger | **UNIT_TESTED** / **MOCKED** | Deliberate exhaustion avoided to preserve account quota; HTTP `429` + `x-ratelimit-*` + DB `quota_states` tested with mocks |
| Google Gemini hosted inference | **BLOCKED** (disabled by policy) | Kept disabled (`GEMINI_ENABLED=false`, HTTP `503 NO_ELIGIBLE_PROVIDER`); no data sent to Gemini |

---

## 2. Files Changed in Stage 6

- [backend/app/repositories/registry_repository.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/repositories/registry_repository.py) — Updated `RegistryRepository.apply_discovery_sync` so successfully discovered `"configured"` providers transition to `"available"` in PostgreSQL alongside `"discovered"` and `"unavailable"`.
- [backend/app/services/gateway_service.py](file:///C:/Users/preet/Desktop/UserReady/backend/app/services/gateway_service.py) — Restricted `_resolve_env_targets` for `groq` and `gemini` to their verified free model allowlists (preventing non-Groq or unknown model names from triggering fallback), and enriched structured execution logging with safe upstream `rl_req` and `rl_tok` counters.
- [backend/tests/conftest.py](file:///C:/Users/preet/Desktop/UserReady/backend/tests/conftest.py) — Added `_env_file=None` to isolated `test_settings` so unit tests do not accidentally read live developer `.env` credentials.
- [backend/tests/test_chat_completions.py](file:///C:/Users/preet/Desktop/UserReady/backend/tests/test_chat_completions.py) — Added `_env_file=None` to `test_chat_completions_authentication_foundation` for `.env`-independent isolation.
- [PHASE_7_STAGE_6_REPORT.md](file:///C:/Users/preet/Desktop/UserReady/PHASE_7_STAGE_6_REPORT.md) — This Stage 6 verification report.

*(User's local `.env` and `backend/.env` credentials were inspected safely via redacted checks and were never altered or logged.)*

---

## 3. Account & Billing Eligibility Evidence

- **Credential configuration:** `GROQ_API_KEY` and `GROQ_ENABLED=true` were confirmed loaded in `.env`, `backend/.env`, `Settings()`, and the rebuilt `llm-gateway-backend` container without printing secret values. `GEMINI_ENABLED=false` and `HUGGINGFACE_ENABLED=false` remain enforced.
- **Zero-paid policy enforcement (`GET /health`):**
  - `"zero_paid_api_policy": true`
  - `"allow_paid_providers": false`
  - `"monthly_spend_cap_usd": 0.0`
- **No billing method added:** Confirmed by user and corroborated directly by live Groq HTTP response headers observed in `llm-gateway-backend` structured logs on `openai/gpt-oss-20b`:
  - `rl_req=999/1000` -> `998/1000` (**1,000 RPD Free Plan quota**)
  - `rl_tok=7899/8000` / `7900/8000` (**8,000 TPM Free Plan quota**)

---

## 4. Actual Model Discovery Results (`POST /admin/discovery/refresh`)

Live discovery executed through `POST http://127.0.0.1:8000/admin/discovery/refresh` returned `200 OK` (`"Processed 2 enabled provider(s) with Redis lock."`, `audit_persisted: true`), transitioning `groq` to `status="available"`, `is_enabled=True`:

- **Verified Free-Tier Chat Models (`is_available=True`, `verification_status="available"`, `source="api_catalog"`):**
  1. `openai/gpt-oss-120b` (`ctx=131072`)
  2. `openai/gpt-oss-20b` (`ctx=131072`)
  3. `openai/gpt-oss-safeguard-20b` (`ctx=131072`)
  4. `qwen/qwen3.8-27b` (`ctx=131072`)
- **Non-Allowlisted Catalog Entries Preserved as Unavailable (`is_available=False`, `verification_status="unavailable"`, `source="api_catalog_unverified_free"`):**
  - `allam-2-7b` (`ctx=4096`), `canopylabs/orpheus-arabic-saudi` (`ctx=4000`), `canopylabs/orpheus-v1-english` (`ctx=4000`), `meta-llama/llama-prompt-guard-2-22m` (`ctx=512`), `meta-llama/llama-prompt-guard-2-86m` (`ctx=512`), `whisper-large-v3` (`ctx=448`), `whisper-large-v3-turbo` (`ctx=448`).

---

## 5. Live Inference Verification Evidence

### A. Live Non-Streaming Completion (`POST /v1/chat/completions`, `provider="groq"`, `model="openai/gpt-oss-20b"`)
1. **Initial probe (`max_tokens=24`, correlation `stage6-live-nonstream-1`):**
   - `request_id`: `198f8000-a5f4-43fa-ad51-1dd5ce1ab0ae`, `provider_request_id`: `chatcmpl-dfa21343-577b-4a89-9011-924fbff95dff`
   - `usage`: `prompt_tokens=77`, `completion_tokens=24`, `total_tokens=101`, `estimated_cost_usd=0.0`
   - `finish_reason="length"`, `content=""` (finding: `openai/gpt-oss-20b` allocates initial completion tokens to internal reasoning before generating `message.content`; 24 tokens exhausted budget during reasoning).
   - Gateway latency: `1983.63 ms` adapter / `2211.85 ms` persisted total; upstream headers logged as `rl_req=999/1000 rl_tok=7899/8000`.
2. **Sufficient output budget run (`max_tokens=128`, correlation `stage6-live-nonstream-2`):**
   - `request_id`: `2802f8e0-9aad-449a-93bd-c2052f1aab40`, `provider_request_id`: `chatcmpl-6c3bcfc8-6e98-4cb3-b84b-5a81c9fb1734`
   - `status`: `200`, `provider="groq"`, `model="openai/gpt-oss-20b"`, **`content="READY"`**, `finish_reason="stop"`
   - `usage`: `usage_reported=True`, `prompt_tokens=76`, `completion_tokens=37`, `total_tokens=113`, `estimated_cost_usd=0.0`
   - Gateway latency: `1968.55 ms` adapter / `2081.18 ms` persisted total; upstream headers logged as `rl_req=998/1000 rl_tok=7900/8000`.

### B. Live SSE Streaming Completion (`POST /v1/chat/completions`, `stream=true`, `provider="groq"`, `model="openai/gpt-oss-20b"`)
- **Run (`max_tokens=128`, correlation `stage6-live-stream-2`):**
  - `request_id`: `12d66450-2722-4dbc-9b28-88ea82b46dbb`, HTTP `200 OK`, `Content-Type: text/event-stream; charset=utf-8`
  - **Incremental SSE Chunks:** `chunk_count=7` followed by `data: [DONE]`
  - **Combined Streamed Content:** `"streaming works on Groq"`
  - **Reported Stream Usage:** `prompt_tokens=81`, `completion_tokens=96`, `total_tokens=177`, `estimated_cost_usd=0.0`
  - Persisted total duration: `1023.22 ms`.

---

## 6. PostgreSQL Persistence Evidence

- `GET /v1/requests/{id}` verified persisted `GatewayRequest` and `ProviderAttempt` records (`status="succeeded"`, `selected_provider="groq"`, `is_streaming=False/True`, `attempts_count=1`, `actual_cost_usd=0.0`).
- Direct PostgreSQL `quota_states` inspection after Stage 6 runs:
  - `groq`: `requests_today=4`, `prompt_tokens_total=312`, `completion_tokens_total=181`, `estimated_monthly_spend_usd=0.0`, `free_quota_exhausted=False`
  - `ollama`: `requests_today=4`, `prompt_tokens_total=68`, `completion_tokens_total=26`, `estimated_monthly_spend_usd=0.0`, `free_quota_exhausted=False`

---

## 7. Groq-to-Ollama Fallback Evidence

Clearly distinguishing simulated primary failures from live execution:
- **`test_mocked_groq_failure_falls_back_to_live_local_ollama` (MOCKED primary failure -> LIVE_VERIFIED local Ollama fallback):** Intentional simulated `ProviderUnavailableError` (`503`) on `groq` (`openai/gpt-oss-20b`) routed seamlessly via `default_fallback_model="qwen2.5:0.5b"` to the **real Windows host Ollama daemon** (`http://127.0.0.1:11434`), returning a live `qwen2.5:0.5b` completion with `actual_cost_usd=0.0`.
- **`test_mocked_groq_to_second_free_provider_and_ollama_fallback_with_quota_persistence` (MOCKED):** Verified `ProviderAttempt` sequence tracking (`groq` failure -> `alt-free` failure -> `ollama` `qwen2.5:0.5b` success), `fallback_triggered=True`, `fallback_from_provider="groq"`, and DB `QuotaStateRecord` persistence + `quota_reset_at` expiry recovery.

---

## 8. Rate Limiting, Circuit Breaker, Quota Guardrails & Error Safety

- **Redis Rate Limiting (`GET /admin/rate-limits`):** `redis_connected=True`, `provider:groq` scope tracked `rpm_limit=30`, `rpm_used=1`, `rpm_remaining=29`, `tpm_limit=8000`, and reconciled exact post-stream usage (`tpm_used=177`, `tpm_remaining=7823`, `window_reset_seconds=55`).
- **Redis Circuit Breaker (`GET /admin/circuit-breakers/groq`):** `redis_connected=True`, `state="closed"`, `failure_count=0`, `failure_threshold=3`, `recovery_timeout_seconds=30`, `last_success_at` recorded accurately.
- **Unverified / Paid Model Blocking (`POST /v1/chat/completions`, `provider="groq"`, `model="whisper-large-v3"`):** Rejected locally with HTTP `503 NO_ELIGIBLE_PROVIDER` without calling Groq.
- **Gemini Disabled Guardrail (`POST /v1/chat/completions`, `provider="gemini"`, `model="gemini-2.5-flash"`):** Rejected locally with HTTP `503 NO_ELIGIBLE_PROVIDER`.
- **Invalid Credentials (`401`) & Redaction:** Executing `OpenAICompatibleExecutionAdapter` against live `https://api.groq.com/openai/v1/chat/completions` with an invalid placeholder token raised `ProviderConfigurationError` (`upstream_status_code=401`, `error_code="provider_configuration_error"`), and `redact_sensitive_text(...)` masked the token with `[REDACTED_KEY]` / `[REDACTED]`.
- **Quota Exhaustion (`429`) & Paid Fallback Prevention:** Verified via unit/mocked tests without exhausting live account quota.

---

## 9. Regression Tests & Docker Health Status (Post-Final-Edit)

1. **Full Backend Unit & Mocked Suite (`pytest -v`, no live env flags):**
   - **50 passed, 11 skipped, 0 failed** (11 skipped are opt-in live PostgreSQL/Redis/Ollama/Gemini tests).
2. **Live PostgreSQL + Redis + Ollama + Groq Fallback Suites (`LIVE_POSTGRES_URL`, `LIVE_REDIS_URL`, `LIVE_OLLAMA_URL`, `LIVE_OLLAMA_MODEL=qwen2.5:0.5b`, `RUN_LIVE_OLLAMA_TESTS=1`):**
   - **14 passed, 1 skipped (`test_live_gemini_free_tier_chat_completion` intentionally skipped), 0 failed**.
3. **Frontend Verification (`npm run lint` & `npm run build`):**
   - `tsc --noEmit`: `0` TypeScript errors.
   - `tsc -b && vite build`: passed (`2504 modules transformed`, built in `39.11s`).
4. **Docker Compose Stack (`docker compose config --quiet` & `docker compose ps`):**
   - `llm-gateway-backend` (`127.0.0.1:8000->8000`): **Up (healthy)**
   - `llm-gateway-frontend` (`127.0.0.1:3000->80`): **Up (healthy)**, Nginx proxy `/admin/providers` verified HTTP `200` (`2` providers)
   - `llm-gateway-postgres` (`127.0.0.1:5432->5432`): **Up (healthy)**
   - `llm-gateway-redis` (`127.0.0.1:6379->6379`): **Up (healthy)**

---

## 10. Remaining Issues & Observations

1. **Reasoning Token Budget on `openai/gpt-oss-20b`:** Because `openai/gpt-oss-20b` emits reasoning tokens before `message.content`, very low `max_tokens` values (e.g., `24`) yield `finish_reason="length"` and empty `content=""`; callers should set sufficient `max_tokens` (e.g., `>= 128`) or explicitly handle reasoning models. Additionally, `OpenAICompatibleExecutionAdapter.stream_chat` currently extracts `delta.content` and does not emit `delta.reasoning` fragments.
2. **`/admin/quotas` Schema Token Visibility:** PostgreSQL `quota_states` accurately stores `prompt_tokens_total` (`312`) and `completion_tokens_total` (`181`) for `groq`, while `QuotaGuardrailItemSchema` returned by `GET /admin/quotas` omits those two fields (returning `null` / omitted in API projections). Aggregated token metrics remain fully visible via `GET /v1/usage`.
3. **Google Gemini:** Remains disabled by policy (`GEMINI_ENABLED=false`) due to unpaid-tier data-use / human-review terms.
