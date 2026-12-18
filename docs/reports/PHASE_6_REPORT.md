# Phase 6 Report — Windows Ollama Installation & Real LLM Gateway Integration

**Project:** LLM Gateway (`C:\Users\preet\Desktop\UserReady`)  
**Policy Status:** `ZERO_PAID_API_POLICY=true` · `ALLOW_PAID_PROVIDERS=false` · `MAX_MONTHLY_SPEND_USD=0.0` (verified across runtime and database registry)

---

## 1. Files Changed

| File | Change |
| --- | --- |
| `backend/app/services/gateway_service.py` | Fixed SSE streaming persistence race (`_sse_generator` now records circuit-breaker success, reconciles Redis tokens, and persists `GatewayRequest` + `ProviderAttempt` **before** yielding `data: [DONE]\n\n`, with `asyncio.shield` in `finally` for mid-stream client disconnects). |
| `backend/tests/test_live_providers_e2e.py` | Set `database_url=None, redis_url=None` in live provider E2E test settings so host-side `LIVE_OLLAMA_URL` (`http://127.0.0.1:11434`) is not overridden by Docker-network `http://host.docker.internal:11434` in `backend/.env`'s PostgreSQL registry. |
| `backend/tests/test_providers_and_quota.py` | Used `Settings(_env_file=None)` in `test_provider_registry_defaults_to_zero_paid_providers` so class-default assertions remain isolated from host `backend/.env`. |
| `docker-compose.yml` | Added `OLLAMA_TIMEOUT_SECONDS`, `OLLAMA_DEFAULT_MODELS`, `PROVIDER_EXECUTION_TIMEOUT_SECONDS` (`60.0`s default), and `DISCOVERY_TIMEOUT_SECONDS` (`10.0`s default) to `backend` environment. |
| `.env.example` | Documented `OLLAMA_TIMEOUT_SECONDS=10.0` and `PROVIDER_EXECUTION_TIMEOUT_SECONDS=60.0`. |
| `.env` *(Git-ignored)* | Enabled `OLLAMA_ENABLED=true`, `OLLAMA_BASE_URL=http://host.docker.internal:11434`, `PROVIDER_EXECUTION_TIMEOUT_SECONDS=60.0`, `OLLAMA_TIMEOUT_SECONDS=10.0`, `PHASE=Phase 6 Local Ollama Integration`. |
| `backend/.env` *(Git-ignored)* | Enabled host `OLLAMA_ENABLED=true`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`, `PROVIDER_EXECUTION_TIMEOUT_SECONDS=60.0`, `OLLAMA_TIMEOUT_SECONDS=10.0`. |
| `PHASE_6_REPORT.md` | Added this Phase 6 implementation & verification report. |

---

## 2. Ollama Installation Details

* **Installer:** Official signed Windows installer `OllamaSetup.exe` (`v0.40.22`, `1950.1 MiB`, `2044830112` bytes).
* **Signature Verification:** `Get-AuthenticodeSignature` → `Status=Valid`, `Signer=CN=Ollama Inc., O=Ollama Inc., L=Toronto, S=Ontario, C=CA`. Temporary installer deleted after installation (`C:` free space afterward: `21.74 GiB` -> `~21.3 GiB` after pulling `qwen2.5:0.5b`).
* **Binary & Version:** `C:\Users\preet\AppData\Local\Programs\Ollama\ollama.exe` (`ollama version is 0.40.22`).
* **Listening Endpoint:** `127.0.0.1:11434` (`OLLAMA_KEEP_ALIVE=5m`). Verified Windows Docker Desktop proxies `host.docker.internal:11434` (`192.168.65.254`) directly to host loopback `127.0.0.1:11434`, eliminating the need to expose `:11434` on `0.0.0.0` / LAN interfaces.

---

## 3. Model Verification (`qwen2.5:0.5b` Only)

* **`ollama pull qwen2.5:0.5b`:** Completed cleanly (`PULL_EXIT=0`, SHA-256 verified, `397 MB`). No other models were downloaded.
* **`ollama list`:** `qwen2.5:0.5b` (`ID=a8b0c5157701`, `SIZE=397 MB`).
* **`GET http://127.0.0.1:11434/api/tags`:** Returns `qwen2.5:0.5b` (`format=gguf`, `family=qwen2`, `parameter_size=494.03M`, `quantization_level=Q4_K_M`, `context_length=32768`, `capabilities=["completion", "tools"]`).
* **Direct Inference (`POST http://127.0.0.1:11434/api/chat`):** HTTP `200`, genuine completion `'OLLA DIRECT OK'` (`prompt_tokens=38`, `completion_tokens=5`, `total_dur_ms=3622.2`). `ollama ps` confirmed `100% CPU`, `SIZE=445 MB`, `RUNNER=llamacpp`.

---

## 4. Provider Configuration (PostgreSQL + Zero-Cost Guardrails)

* **PostgreSQL Registry:** Upserted `ollama` `ProviderRecord` (`slug="ollama"`, `provider_type="local"`, `adapter_type="ollama"`, `protocol="ollama_rest"`, `base_url="http://host.docker.internal:11434"`, `free_tier_eligible=True`, `requires_billing=False`, `pricing_input_per_1m_usd=0.0`, `pricing_output_per_1m_usd=0.0`, `status="available"`, `is_enabled=True`, `adapter_validated=True`) alongside `QuotaStateRecord` (`monthly_budget_usd=0.0`, `estimated_monthly_spend_usd=0.0`).
* **Discovery Sync (`POST http://127.0.0.1:3000/admin/discovery/refresh`):** Returned HTTP `200`, `status="completed"`, `audit_persisted=True`, `models_added=1`, `detail="Processed 1 enabled provider(s) with Redis lock."`.
* **Registry Verification (`GET /admin/providers` & `GET /admin/models` & `GET /health`):** `configured_providers=1`, `ollama` (`available`, enabled), `qwen2.5:0.5b` (`available`, `source="ollama_local"`).

---

## 5. Docker Connectivity Results

Verified directly from inside running `llm-gateway-backend` container:
* `socket.gethostbyname('host.docker.internal')` → `192.168.65.254`
* `OllamaProvider.check_health_detail()` (`http://host.docker.internal:11434`) → `reachable=True`, `discovered_model_count=1`, `error=None`
* `OllamaProvider.discover_catalog()` → `[('qwen2.5:0.5b', 397821319)]`

---

## 6. Real Inference, Streaming & E2E Gateway Test Results

All requests below ran against the live Docker Compose stack (`http://127.0.0.1:3000` Nginx → FastAPI → PostgreSQL + Redis → Host Ollama `qwen2.5:0.5b`), with synthetic test records cleaned afterward:

| Scenario | Observed Result |
| --- | --- |
| 1a. Non-streaming completion (cold) | HTTP `200`, `provider="ollama"`, `'2+2 equals 4.'`, `prompt_tokens=42`, `completion_tokens=8`, `total_tokens=50`, `estimated_cost_usd=0.0`, `wall_ms=5763.2` |
| 1b. Non-streaming completion (warm) | HTTP `200`, `'One primary color is red.'`, `prompt_tokens=34`, `completion_tokens=7`, `total_tokens=41`, `estimated_cost_usd=0.0`, `wall_ms=550.3` |
| 2. SSE streaming completion | HTTP `200`, `13` real incremental chunks + `[DONE]`, `'1, 2, 3, 4, 5'`, `ttft_ms=352.4`, `total_ms=834.4`, `usage_reported=True`, `total_tokens=54`, `estimated_cost_usd=0.0` |
| 3. Invalid model (`nonexistent-model-xyz`) | HTTP `503`, `error.code="NO_ELIGIBLE_PROVIDER"` |
| 4. Ollama unavailable (daemon stopped) | 3 requests returned HTTP `503` `provider_unavailable` |
| 5. Provider timeout (`timeout_seconds=0.01` vs live Ollama) | `ProviderExecutor.execute` raised `ProviderTimeoutError` (`error_code="provider_timeout"`, `status_code=504`) |
| 6. Retry behavior | `OllamaProvider(timeout_seconds=0.001, max_retries=1).discover_catalog()` retried timeout once and raised `DiscoveryFetchError`; gateway multi-provider fallback remains unit-tested (only 1 live provider configured) |
| 7. Circuit breaker trip & automatic recovery | 3 live connection failures tripped `gw:cb:ollama` to `OPEN` (`failure_count=3`); 4th request rejected immediately with `503`, `Retry-After: 30`; after restarting Ollama and waiting 30s cooldown, live `HALF_OPEN` probe succeeded (`200`) and restored state to `CLOSED` (`failure_count=0`) |
| 8. PostgreSQL request & attempt persistence | Verified via `GET /v1/requests/{id}` for both non-streaming (`is_streaming=False`) and streaming (`is_streaming=True`), each with `succeeded=True` attempt row |
| 9 & 10. Usage & $0.00 cost persistence | `GET /v1/usage?provider=ollama` aggregated `total_requests=4`, `total_tokens=165`, `total_reported_cost_usd=0.0` |
| 11. Redis rate limiting | Verified live `global` and `provider:ollama` RPM/TPM counters (`GET /admin/rate-limits`, `redis_connected=True`) |
| 12. Admin & Pytest live integration | All `/admin/*` endpoints HTTP `200`; `test_live_local_ollama_discovery` + `test_live_ollama_chat_completion_and_streaming` **2 passed** (`3.40s`) |

---

## 7. Performance, RAM & CPU Measurements

* **Cold gateway completion (`qwen2.5:0.5b`):** `5763.2 ms` wall-clock (unloaded -> loaded into RAM + inference).
* **Warm gateway non-streaming completion:** `550.3 ms` wall-clock (`41` total tokens).
* **Warm gateway SSE streaming (`13` chunks):** **TTFT `352.4 ms`**, total stream `834.4 ms`.
* **Native Ollama warm timing breakdown (`POST /api/chat`, `num_ctx=1024`, `26` generated tokens):**
  * Model reload (`load_duration`): `2609.07 ms` (when re-initializing context)
  * Prompt eval (`prompt_eval_duration`): `621.70 ms`
  * Token generation (`eval_duration`): `1052.65 ms` → **`24.70 tok/s`** CPU generation speed (`Intel Core i5-8365U`).
* **Windows RAM & CPU:**
  * Before cold load: `Free RAM = 1266.8 MiB`, all `*ollama*` processes `32.0 MiB`, Host CPU `43.4%`.
  * After inference (`qwen2.5:0.5b` loaded): `Free RAM = 808.4 MiB`, all `*ollama*` processes `524.6 MiB` (`+492.6 MiB` delta), Host CPU `24.8%` idle post-completion.
* **Docker Container Memory Usage (`docker stats --no-stream`):**
  * `llm-gateway-postgres`: `25.22 MiB / 512 MiB` (`4.93%`)
  * `llm-gateway-redis`: `5.031 MiB / 256 MiB` (`1.97%`)
  * `llm-gateway-backend`: `73.68 MiB / 512 MiB` (`14.39%`)
  * `llm-gateway-frontend`: `8.172 MiB / 128 MiB` (`6.38%`)

---

## 8. Security Configuration & Regression Results

* **Security Verification:** Windows Firewall ON across Domain, Private, and Public profiles; `netsh advfirewall` shows zero inbound rules opening port `11434`; Ollama binds solely to `127.0.0.1:11434`. `.wslconfig` was left untouched because live memory usage stayed safe (`808.4 MiB` free RAM post-load, Docker containers using `~112 MiB` combined).
* **Regressions:**
  * Live Ollama Pytest (`LIVE_OLLAMA_URL` + `LIVE_OLLAMA_MODEL`): **2 passed, 0 failed** (`3.40s`)
  * Live Postgres + Redis Pytest (`LIVE_POSTGRES_URL` + `LIVE_REDIS_URL`): **7 passed, 0 failed** (`7.38s`)
  * Full Backend Pytest (`pytest -v`, no `LIVE_*`): **45 passed, 10 skipped** (`18.56s`)
  * Frontend (`npm run lint && npm run build`): Exit **`0`** (`26.98s`)
  * Docker Compose: `docker compose config --quiet` exit `0`; all 4 services `healthy`.

---

## 9. Errors Encountered & Resolutions

1. **`winget install Ollama.Ollama` stalled downloading `OllamaSetup.exe` (`1.90 GiB`):** Cancelled stalled winget task, downloaded official `OllamaSetup.exe` via `curl.exe -L`, verified Authenticode signature (`Ollama Inc.`), installed silently, and deleted temporary installer.
2. **SSE Streaming requests returned HTTP `200` + `[DONE]` but disappeared (`404 request_not_found`) when queried immediately afterward:** Client closing socket on `[DONE]` triggered `CancelledError` inside `StreamingResponse`, aborting post-`[DONE]` DB persistence. Fixed in `gateway_service.py` by recording circuit-breaker success, reconciling Redis tokens, and persisting `GatewayRequest` + `ProviderAttempt` **before** yielding `data: [DONE]\n\n` (plus `asyncio.shield` in `finally`). Verified streaming rows persist `status="succeeded"` (`is_streaming=True`) immediately.
3. **`test_live_ollama_chat_completion_and_streaming` failed with `503` when run on Windows host:** Host-side `Settings()` read PostgreSQL from `backend/.env` and routed to Docker-only `host.docker.internal:11434`. Isolated `test_live_providers_e2e.py` (`database_url=None, redis_url=None`) so host `LIVE_OLLAMA_URL` executes cleanly (`2 passed`).

---

## 10. Remaining Limitations & Component Classification

* **Single Live Provider:** Only local Ollama (`qwen2.5:0.5b`) is live-verified; multi-provider failover across two live providers (e.g., Gemini free tier alongside Ollama) awaits Phase 7+ eligibility audit.
* **Hardware Headroom:** Host has `7.72 GiB` RAM, CPU-only inference (`Intel Core i5-8365U`); larger models (`>= 3B` / `8B`) remain infeasible while running Docker Desktop alongside Windows apps.
* **Pending UI / Auth Surfaces:** Frontend API key entry/RBAC/chat playground UI and `GET /v1/models` remain pending later phases.

| Component / Feature | Classification |
| --- | --- |
| Windows Ollama (`v0.40.22`) + `qwen2.5:0.5b` local CPU inference | **LIVE_VERIFIED** |
| Docker `llm-gateway-backend` → `host.docker.internal:11434` connectivity & discovery | **LIVE_VERIFIED** |
| Non-streaming completion + SSE streaming (`POST /v1/chat/completions`) via Nginx proxy | **LIVE_VERIFIED** |
| PostgreSQL persistence (non-streaming & streaming requests, attempts, tokens, `$0.00` cost) | **LIVE_VERIFIED** |
| Redis rate limiting (`RPM`/`TPM`) & circuit breaker (`CLOSED → OPEN → HALF_OPEN → CLOSED`) under real Ollama outage/recovery | **LIVE_VERIFIED** |
| Provider discovery retry on timeout (`OllamaProvider`) & `504` timeout mapping | **INTEGRATION_TESTED** |
| Multi-provider live failover (requires 2nd verified free hosted provider) | **PENDING** |
| Hosted providers (Gemini / Groq / Hugging Face blocked by policy) | **PENDING / BLOCKED** |
| Full Gateway Platform (`OPERATIONAL` end-to-end across multi-provider routing) | **PENDING** *(single local provider live; awaiting Phase 7+ multi-provider verification)* |
