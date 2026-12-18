# Phase 7 — Stage 1 Architecture Audit & Stage 2 Free Provider Eligibility Research

**Project:** LLM Gateway (`C:\Users\preet\Desktop\UserReady`)  
**Policy Baseline:** `ZERO_PAID_API_POLICY=true` · `ALLOW_PAID_PROVIDERS=false` · `MAX_MONTHLY_SPEND_USD=0.0`  
**Research Date:** 2026-12-13 (verified directly against live official provider documentation pages)

---

## Stage 1 — Existing Backend Architecture Audit

Inspected existing modules in `backend/app/`:

1. **Provider Abstractions & Validation (`providers/base.py`, `providers/adapters.py`):**
   * `AdapterType` (`ollama`, `openai_compatible`, `gemini_free`, `huggingface_free`) and `ProtocolType` (`ollama_rest`, `openai_chat`, `gemini_rest`, `hf_inference`) already exist.
   * `AdapterValidator.validate` enforces adapter/protocol pairing, HTTPS on all non-Ollama hosted endpoints, credential presence when `auth_required=True`, and rejects `requires_billing=True` whenever `zero_paid_api_policy=True`.
2. **Execution Adapters (`providers/execution.py`):**
   * `OllamaExecutionAdapter` (live-verified in Phase 6).
   * `GeminiFreeExecutionAdapter`: Implements non-streaming (`:generateContent`) and SSE streaming (`:streamGenerateContent?alt=sse`), `x-goog-api-key` header, `allowed_free_models` allowlist (`BudgetRestrictionError` if model not allowlisted), `usageMetadata` extraction, and `actual_cost_usd=0.0`.
   * `OpenAICompatibleExecutionAdapter`: Implements OpenAI `/chat/completions` + SSE streaming, Bearer auth, HTTPS check, and token extraction — reusable for **Groq** (`https://api.groq.com/openai/v1`). Notice `actual_cost_usd` currently defaults to `None` (should record `0.0` only when verified zero-cost free tier) and upstream `x-ratelimit-*` / `Retry-After` response headers are not yet parsed into `QuotaStateRecord` or `RateLimitExhaustedError`.
3. **Provider Registry & Configuration (`providers/registry.py`, `core/config.py`):**
   * `gemini` (`GEMINI_ENABLED`, `GEMINI_API_KEY`, `GEMINI_FREE_MODELS`) and `groq` (`GROQ_ENABLED`, `GROQ_API_KEY`, `GROQ_BASE_URL=https://api.groq.com/openai/v1`) exist in standby (`False` by default).
   * `huggingface` is explicitly marked `ProviderConfigStatus.BLOCKED_BY_POLICY` (`requires_billing=True`).
   * **Audit Gap Found:** `config.py`'s `gemini_free_models` includes `"gemini-1.5-flash"`, which is no longer listed in Google's current `aistudio.google.com/docs/models` catalog, and omits newer verified free-tier models such as `"gemini-2.5-flash-lite"` / `"gemini-3-flash-preview"`.
4. **Model Discovery (`services/discovery_service.py`, `providers/adapters.py`):**
   * `OpenAICompatibleFreeAdapter` discovers `/models` via Bearer auth (works for Groq).
   * `GeminiFreeExecutionAdapter` has **no** corresponding Gemini discovery adapter (`GET /v1beta/models`) wired into `build_discovery_adapter()` yet — Gemini models would either require manual catalog entries or adding a verified Gemini `/v1beta/models` discovery adapter filtered strictly to the free-tier allowlist.
5. **Routing, Quota Guard & Circuit Breaker (`routing/eligibility.py`, `services/cost_quota.py`, `services/gateway_service.py`):**
   * `GatewayService.resolve_targets` queries PostgreSQL (`RegistryRepository.find_model_providers(model_id)`), falling back to `_resolve_env_targets` if DB has no matching non-deprecated rows.
   * `RoutingEligibilityFilter.select_eligible` + `BudgetGuard.evaluate_provider` block paid providers, `free_quota_exhausted=True`, exhausted daily/minute caps, unhealthy providers, or non-validated adapters.
   * **Audit Gap Found:** DB `QuotaStateRecord` (`requests_today`, `prompt_tokens_total`, `completion_tokens_total`, `free_quota_exhausted`) is checked in routing, **not yet automatically incremented/updated** after provider completions or flipped to `free_quota_exhausted=True` upon daily/provider quota exhaustion (or reset when `quota_reset_at` passes). Also `GatewayService` requires exact `model_id` matches across providers unless a logical/model alias or fallback mapping is configured for cross-provider fallback (e.g., hosted free model -> local Ollama `qwen2.5:0.5b`).

---

## Stage 2 — Official Free-Tier Provider Eligibility Research

### Provider Summary Matrix

| Provider | Truly Free Tier ($0, No Card)? | Auto-Upgrade / Paid Overage Risk? | Data Retention / Training Policy | Eligible Under Strict Policy? |
| --- | --- | --- | --- | --- |
| **1. Groq API (Free Plan)** | **Yes.** $0 Free Plan; no credit card required to create account/API key. | **No.** Upgrading to Developer Plan requires manually adding a payment method (credit card / US bank / SEPA). | Inputs/outputs **not retained by default** (temporary up to 30d only for error/abuse investigation); **Zero Data Retention (ZDR)** configurable in Console Data Controls. | **ELIGIBLE** *(pending user account/key & consent)* |
| **2. Google Gemini Developer API (AI Studio Unpaid Tier)** | **Yes.** Free tier at $0 without Cloud Billing or credit card. Available in user region (`India`). | **No** (unless user manually links an active Google Cloud Billing account & prepays $5+). Exceeding limits returns `429`. | **IMPORTANT TRADE-OFF:** Outside EEA/UK/CH, Google **uses Unpaid Services inputs/outputs to improve/develop Google products & ML**, and **human reviewers may read/annotate content**. Google explicitly warns: *"Do not submit sensitive, confidential, or personal information to the Unpaid Services."* | **ELIGIBLE WITH CONSENT WARNING** *(requires explicit consent to Google's free-tier data/training terms + non-sensitive prompt policy)* |
| **3. OpenRouter (`:free` models)** | **Yes** (`20 RPM`, **`50 RPD`** without purchasing credits; `1000 RPD` requires purchasing ≥ $10 credits). | **No** when account balance is `$0` and requests target `:free` model IDs only (and OpenRouter notes negative balance blocks access). | OpenRouter does not train by default, **but underlying third-party free hosts may retain/train on prompts** unless filtered via endpoint privacy/ZDR settings. | **CONDITIONALLY ELIGIBLE (Optional)** *(very low 50 RPD cap + aggregator privacy variance)* |
| **4. Cerebras Inference** | **No.** `$5` Free Trial credit expires after **30 days**, after which Pay-As-You-Go credit purchase is required. | Expires after promotional credits end. | N/A — excluded as time-bounded trial credit. | **EXCLUDED / BLOCKED** *(promotional trial credit only)* |
| **5. Hugging Face Inference Providers** | **No.** Official pricing allocates **$0 / None** monthly credits to Free accounts (requires buying credits or $9/mo PRO). | Paid credits required. | N/A — excluded. | **EXCLUDED / BLOCKED** *(already `BLOCKED_BY_POLICY`)* |
| **6. Mistral AI (La Plateforme)** | Exact free-tier limits/terms not publicly verifiable verbatim without authenticated console inspection. | Unverified without console access. | Unverified. | **EXCLUDED / PENDING VERIFICATION** |

---

### Detailed Official Evidence

#### 1. Groq API (Free Plan)
* **Official Documentation Verified:**
  * Rate Limits & Headers: `https://console.groq.com/docs/rate-limits`
  * Data & Privacy (ZDR): `https://console.groq.com/docs/your-data`
  * Billing & Upgrade Mechanics: `https://console.groq.com/docs/billing-faqs`
  * General Privacy Policy: `https://groq.com/privacy-policy`
* **Free Plan Verification:** No credit card or billing activation required on the Free Plan. To enter the paid Developer Plan, an organization must explicitly add a credit card, US bank account, or SEPA debit account (no accidental auto-upgrade or overage charge without payment setup).
* **Documented Free Plan Models & Quotas (`console.groq.com/docs/rate-limits`):**
  * `openai/gpt-oss-120b`: **30 RPM**, **1,000 RPD**, **8,000 TPM**, **200,000 TPD**
  * `openai/gpt-oss-20b`: **30 RPM**, **1,000 RPD**, **8,000 TPM**, **200,000 TPD**
  * `openai/gpt-oss-safeguard-20b`: **3 RPM**, **1,000 RPD**, **2,000 TPM**, **200,000 TPD**
  * `qwen/qwen3.8-27b`: **30 RPM**, **1,000 RPD**, **8,000 TPM**, **200,000 TPD**
  * *(Additional non-chat/guard models on Free Plan: `meta-llama/llama-prompt-guard-2-22m`/`86m` [30 RPM, 14.4K RPD, 15K TPM], `canopylabs/orpheus-v1-english` & `orpheus-arabic-saudi` [10 RPM, 100 RPD], `whisper-large-v3` & `whisper-large-v3-turbo` [20 RPM, 2K RPD]. Note: older Llama 3.1/3.3 models are no longer in the documented Free Plan Limits table — actual organization models/limits must be verified via `GET /openai/v1/models` and response headers.)*
* **Protocol & Streaming:** OpenAI-compatible `POST https://api.groq.com/openai/v1/chat/completions` + `GET /openai/v1/models` with SSE streaming (`stream: true`).
* **Rate-Limit Headers:** Returns `retry-after` (on `429`), `x-ratelimit-limit-requests` (RPD), `x-ratelimit-limit-tokens` (TPM), `x-ratelimit-remaining-requests`, `x-ratelimit-remaining-tokens`, `x-ratelimit-reset-requests`, and `x-ratelimit-reset-tokens` on responses.
* **Data Retention & Training:** Does not retain inference customer inputs/outputs by default (up to 30 days only if reliability/abuse troubleshooting triggers) and supports **Zero Data Retention (ZDR)** in Console Data Controls.

#### 2. Google Gemini Developer API (Google AI Studio — Unpaid Services)
* **Official Documentation Verified:**
  * Pricing & Free Tier Availability: `https://aistudio.google.com/docs/pricing`
  * Rate Limits & Usage Tiers: `https://aistudio.google.com/docs/rate-limits`
  * API Terms of Service (Unpaid Data Use): `https://aistudio.google.com/docs/terms`
  * Regional Availability: `https://aistudio.google.com/docs/available-regions`
  * Model Catalog: `https://aistudio.google.com/docs/models`
* **Free Tier Verification:** Available at `$0` ("Start building free of charge") without linking a Google Cloud Billing account or entering payment details. User region (**India**) is explicitly listed under supported regions (`available-regions`).
* **Free Tier vs. Paid Tier Separation:** Transitioning from Free to Paid (`Tier 1`) requires explicitly linking an active Cloud Billing account in AI Studio and prepaying `$5+` (or linking Postpay billing). Without an active billing account, no charges or overage billing can occur; exceeding RPM/TPM/RPD triggers HTTP `429` (`RESOURCE_EXHAUSTED`), with RPD resetting at midnight Pacific Time. Google notes *"Specified rate limits are not guaranteed and actual capacity may vary"* (exact active project RPM/TPM/RPD is shown in AI Studio's rate-limit dashboard).
* **Models Explicitly Marked `"Free of charge"` in `aistudio.google.com/docs/pricing` (excluding audio/TTS/robotics/embeddings):**
  * `gemini-2.5-flash-lite`
  * `gemini-3-flash-preview`
  * `gemini-3.5-flash-lite`
  * `gemini-3.6-flash`
  * `gemini-3.8-flash`
  * `gemini-4-hydrogen`
  * *(Models marked Paid-only / `"Not available"` on Free tier include `gemini-4-carbon`, `gemini-4-neon`, `gemini-4-argon`, `gemini-3.1-pro-preview`, `gemini-omni-1.2-flash`, and image-generation models. `gemini-1.5-flash` is no longer listed in `aistudio.google.com/docs/models`.)*
* **Protocol & Streaming:** Google Generative Language REST API (`POST /v1beta/models/{model}:generateContent` and `:streamGenerateContent?alt=sse`, authenticated via `x-goog-api-key`).
* **Data Retention & Consent Warning (`aistudio.google.com/docs/terms#unpaid-services`):**
  > *"When you use Unpaid Services... Google uses the content you submit to the Services and any generated responses to provide, improve, and develop Google products and services and machine learning technologies... human reviewers may read, annotate, and process your API input and output... **Do not submit sensitive, confidential, or personal information to the Unpaid Services.**"* (Paid-tier privacy only applies to Unpaid Services in EEA, Switzerland, or UK.)

#### 3. Other Evaluated Providers
* **OpenRouter (`https://openrouter.ai/docs/api_reference/limits`):** Offers `20 RPM` / `50 RPD` across `:free` model IDs on accounts with `< $10` credits purchased. Lower daily quota (`50 RPD` shared) and upstream provider training variance across free hosts.
* **Cerebras (`https://inference-docs.cerebras.ai/support/rate-limits`):** **Excluded.** Official docs state *"Is there a permanently free tier? No. The Free Trial is time- and credit-bounded: $5 in credits that expire 30 days after they’re granted."*
* **Hugging Face Inference Providers (`https://huggingface.co/docs/inference-providers/pricing`):** **Excluded.** Free tier receives **None** monthly credits; remains `BLOCKED_BY_POLICY`.

---

## Stop Point — Decisions & Consent Required Before Stage 3

Per Phase 7 rules, implementation stops here pending your explicit review and answers on the following:

1. **Which free hosted provider(s) do you approve integrating in Stage 3–7?**
   * **Groq Free Plan** (recommended primary free hosted provider: OpenAI-compatible, `30 RPM / 1K RPD / 8K TPM`, no default input/output retention, ZDR option).
   * **Google Gemini AI Studio Free Tier** (note: **requires your explicit consent** to Google's Unpaid Services data-use policy allowing Google product improvement / human review on non-sensitive test prompts only).
   * **OpenRouter `:free`** (optional, `20 RPM / 50 RPD`).
2. **Account Credentials & Account-Specific Tier Verification:**
   * Do you already have (or will you supply into Git-ignored `.env` / `backend/.env`) a **Free-Plan `GROQ_API_KEY`** and/or a **Free-Tier `GEMINI_API_KEY`** (from an unbilled AI Studio project, never linked to Cloud Billing)?
   * Live hosted verification in Stage 6 cannot run real requests without your approved Free-Tier API key(s) — or let me know if Stage 3–6 should implement & integration-test the provider quota/header/fallback/timeout logic against mocked HTTPX + live Ollama while awaiting your key(s).
3. **Cross-Provider Fallback Policy (Stage 5):**
   * Because Groq model IDs (e.g., `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`), Gemini model IDs (e.g., `gemini-2.5-flash-lite`), and local Ollama (`qwen2.5:0.5b`) use different upstream model names, do you approve configuring an explicit **fallback mapping / alias policy** (so a failed/rate-limited/exhausted hosted request can genuinely fail over to another eligible hosted provider or local Ollama `qwen2.5:0.5b`), **or** only matching exact model IDs?
