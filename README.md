# USEReady – Intelligent AI Gateway SaaS Platform

> **Enterprise Multi-Tenant AI Gateway, Intelligent Routing & Cost-Governed Control Plane**  
> Repository: [https://github.com/HemaRajput1176/USEReady-Intelligent-AI-Gateway](https://github.com/HemaRajput1176/USEReady-Intelligent-AI-Gateway)

---

## 1. Overview & Introduction

**USEReady** is a multi-tenant AI Gateway SaaS platform built with **FastAPI**, **React + TypeScript + Vite**, **PostgreSQL 16**, **Redis 7**, **Docker Compose**, and **Nginx**. It provides a unified OpenAI-compatible inference endpoint (`POST /v1/chat/completions`) with tenant isolation, virtual API key authentication, intelligent routing & fallback policies, distributed circuit breakers, rate limiting, usage metering, sandbox billing, and an enterprise React control plane.

## 2. Problem Statement & Objectives

Modern engineering teams integrating multiple LLM providers face fragmented SDKs, uncontrolled API spend, lack of per-tenant observability, and single-provider outages. **USEReady** solves this by:

- Centralizing inference behind a single authenticated gateway (`POST /v1/chat/completions`).
- Enforcing strict **Zero-Paid API Policy** (`ZERO_PAID_API_POLICY=true`, `ALLOW_PAID_PROVIDERS=false`, `MAX_MONTHLY_SPEND_USD=0.0`).
- Supporting local **Ollama** (`qwen2.5:0.5b`) and eligible **Groq Free Tier** routing with automatic fallback.
- Providing multi-tenant organizations, RBAC, virtual API keys, usage/quota governance, and sandbox billing.

## 3. Key Features

- **Unified Inference Gateway:** Streaming (SSE) and non-streaming `POST /v1/chat/completions`.
- **Multi-Tenancy & RBAC:** Organizations, memberships (`org_owner`, `org_admin`, `developer`, `viewer`), and read-only Platform Admin inspection.
- **Virtual API Keys:** Scoped, HMAC-hashed (`gw_...`) keys with prefix masking and revocation.
- **Intelligent Routing & Fallback:** Priority, Latency, Free Tier, and Zero-Cost Local Preferred strategies with a safe read-only Routing Simulator.
- **Reliability & Observability:** Redis-backed RPM/TPM rate limiting, distributed circuit breakers, Request Trace Explorer (`/requests`), and Failover History (`/failover-history`).
- **Automation Studio:** Tenant-scoped workflow management, visual node builder, templates, and execution history (`/automation`).
- **Sandbox Billing & Email Outbox:** Usage-based sandbox invoicing (`BILLING_MODE=sandbox`) and transactional email outbox.

## 4. System Architecture

```mermaid
flowchart LR
    Client["Client Applications / Playground"] --> Nginx["Nginx Reverse Proxy (:3000)"]
    Nginx --> API["FastAPI Gateway (:8000)"]
    API --> Auth["Auth & Tenant Context (Session / Virtual API Key)"]
    Auth --> Policy["Entitlement, Quota & Zero-Paid Policy Engine"]
    Policy --> Router["Intelligent Routing & Fallback Engine"]
    Router --> Adapters["Provider Adapters"]
    Adapters --> Ollama["Local Ollama (qwen2.5:0.5b)"]
    Adapters --> Groq["Groq Free Tier (Eligible)"]
    Adapters --> Norm["Response Normalization & Usage Metering"]
    Norm --> PG[("PostgreSQL 16 (Persistence & Ledger)")]
    Policy <--> Redis[("Redis 7 (Rate Limits & Circuit Breakers)")]
```

## 5. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.12, FastAPI, Uvicorn, SQLAlchemy 2.0 (async), Alembic, Pydantic v2 |
| **Frontend** | React, TypeScript, Vite, Tailwind CSS, React Router, TanStack React Query, Axios, Lucide Icons |
| **Data & Cache** | PostgreSQL 16 (`asyncpg`), Redis 7 |
| **Infrastructure** | Docker, Docker Compose, Nginx (`nginx-unprivileged:1.27-alpine`) |
| **AI Providers** | Local Ollama (`qwen2.5:0.5b`), Groq Free Tier |

## 6. Project Directory Structure

```text
UserReady/
├── backend/
│   ├── alembic/versions/       # Database migrations (0001 – 0013)
│   ├── app/
│   │   ├── api/                # Dependencies & v1 REST routers
│   │   ├── core/               # Config, security, exceptions, logging
│   │   ├── db/                 # Async SQLAlchemy engine & session
│   │   ├── middleware/         # Request ID, CORS, security headers
│   │   ├── models/             # ORM models (saas, observability, api_key, routing, billing, demo)
│   │   ├── providers/          # Ollama & Groq adapters
│   │   ├── reliability/        # Redis rate limiter & circuit breaker
│   │   ├── repositories/       # Data access layer
│   │   ├── routing/            # Eligibility & routing strategies
│   │   ├── schemas/            # Pydantic v2 schemas
│   │   ├── services/           # Business logic & DemoDataService
│   │   └── workers/            # Background workers
│   ├── tests/                  # Pytest unit & integration tests
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── public/                 # Static assets (useready-logo.png)
│   ├── src/
│   │   ├── app/                # router.tsx & navigationConfig.ts
│   │   ├── components/         # Layout (AppShell, Sidebar, Topbar) & UI primitives
│   │   ├── features/           # Feature modules (playground, routing, automation, requests, saas)
│   │   ├── hooks/              # React Query & session hooks
│   │   ├── pages/              # DashboardPage
│   │   └── services/           # API clients
│   ├── Dockerfile
│   ├── nginx.conf
│   └── package.json
├── deploy/                     # Production deployment configs
├── scripts/                    # Operational scripts
├── backups/                    # Database backup artifacts
├── docs/                       # Reports, architecture, audits, guides, screenshots
├── docker-compose.yml
├── docker-compose.prod.yml
├── .env.example
└── README.md
```

## 7. Local Setup & Docker Quickstart (Windows PowerShell)

### Prerequisites
- Docker Desktop (with Linux containers)
- Local Ollama (`ollama serve` with `qwen2.5:0.5b` pulled)
- Python 3.12+ & Node.js 22+ (for local development outside Docker)

### Environment Configuration
Copy `.env.example` to `.env` and configure local values. Never commit `.env` or expose secrets.

```powershell
Copy-Item .env.example .env
```

Required zero-paid & sandbox defaults:
```env
ZERO_PAID_API_POLICY=true
ALLOW_PAID_PROVIDERS=false
MAX_MONTHLY_SPEND_USD=0.0
BILLING_MODE=sandbox
BILLING_LIVE_PAYMENTS_ENABLED=false
```

### Run with Docker Compose
```powershell
docker compose up -d --build
docker compose ps
```

- **Frontend Control Plane:** `http://127.0.0.1:3000`
- **Backend API & Swagger Docs:** `http://127.0.0.1:8000/docs`
- **Health Check:** `http://127.0.0.1:8000/health`

### Run Backend & Frontend Separately (Development)
```powershell
# Backend
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload

# Frontend
cd frontend
npm install
npm run dev
```

## 8. Sample API Request

```powershell
Invoke-WebRequest -Uri "http://127.0.0.1:8000/v1/chat/completions" `
  -Method POST `
  -ContentType "application/json" `
  -Headers @{ "Authorization" = "Bearer <YOUR_VIRTUAL_API_KEY>" } `
  -Body '{"model":"qwen2.5:0.5b","messages":[{"role":"user","content":"Hello"}],"max_tokens":32,"stream":false}'
```

## 9. Testing Instructions

```powershell
# Backend tests
cd backend
.\.venv\Scripts\pytest.exe tests/test_routing_policies.py tests/test_groq_and_fallback_routing.py -q

# Frontend lint & production build
cd frontend
npm run lint
npm run build
```

## 10. Screenshots

> Screenshots will be added to `docs/screenshots/`:
> - `docs/screenshots/login.png` *(Pending)*
> - `docs/screenshots/dashboard.png` *(Pending)*
> - `docs/screenshots/playground.png` *(Pending)*
> - `docs/screenshots/routing-policies.png` *(Pending)*

## 11. Current Implementation Status & Limitations

- **Live-Verified:** Docker Compose stack (`postgres`, `redis`, `backend`, `frontend`), `/v1/chat/completions` local Ollama inference, PostgreSQL request/token persistence, Platform Admin read-only organization inspection, and persistent Demo Mode (`demo-batch-a5ad026804`).
- **Simulated / Sandbox:** Routing Simulator (`POST /admin/routing-policies/simulate`) performs read-only policy evaluation without calling external providers. Billing operates strictly in `sandbox` mode (`$0.00` live charges).
- **Disabled / Pending:** Scheduled provider discovery is disabled by default; external production deployment and live SMTP delivery require owner-provided production credentials.

## 12. Author

**Hema Rajput**  
GitHub: [https://github.com/HemaRajput1176](https://github.com/HemaRajput1176)
