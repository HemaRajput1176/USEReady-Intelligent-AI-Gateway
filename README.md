# USEReady | Intelligent AI Gateway


<p align="center">
  <img src="frontend/public/useready-logo.png" alt="USEReady Logo" width="180"/>
</p>

<h3 align="center">One Gateway. Multiple AI Providers. Intelligent Control.</h3>

<p align="center">
  An enterprise-oriented, multi-tenant AI Gateway SaaS platform for unified LLM access, intelligent provider routing, reliability engineering, observability, and cost governance.
</p>

<p align="center">
  <a href="https://github.com/HemaRajput1176/USEReady-Intelligent-AI-Gateway">
    <img src="https://img.shields.io/badge/GitHub-Repository-181717?style=for-the-badge&logo=github" alt="GitHub Repository"/>
  </a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python"/>
  <img src="https://img.shields.io/badge/FastAPI-Backend-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/React-Frontend-61DAFB?style=for-the-badge&logo=react&logoColor=black" alt="React"/>
  <img src="https://img.shields.io/badge/TypeScript-Frontend-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript"/>
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL"/>
  <img src="https://img.shields.io/badge/Redis-7-DC382D?style=for-the-badge&logo=redis&logoColor=white" alt="Redis"/>
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker"/>
</p>

<p align="center">
  <a href="#overview">Overview</a> •
  <a href="#architecture">Architecture</a> •
  <a href="#features">Features</a> •
  <a href="#technology-stack">Technology</a> •
  <a href="#installation">Installation</a> •
  <a href="#api-reference">API</a> •
  <a href="#verification-status">Verification</a>
</p>

---

## 01. Overview

**USEReady** is a multi-tenant AI Gateway SaaS platform that provides a unified, OpenAI-compatible interface for interacting with multiple Large Language Model providers.

It acts as an intelligent control plane between client applications and AI inference providers, centralizing authentication, tenant isolation, provider selection, routing policies, usage metering, quota enforcement, and operational observability.

Instead of maintaining separate integrations for different LLM providers, applications can communicate through a single gateway endpoint.

### Why USEReady?

| Without a centralized gateway           | With USEReady                          |
| --------------------------------------- | -------------------------------------- |
| Multiple provider-specific integrations | Unified OpenAI-compatible API          |
| Fragmented authentication               | Centralized virtual API key management |
| Difficult usage tracking                | Tenant-level usage metering            |
| Uncontrolled provider selection         | Policy-driven intelligent routing      |
| Limited operational visibility          | Request tracing and provider health    |
| Cost uncertainty                        | Zero-paid policy and quota governance  |
| Provider-specific failure handling      | Routing and fallback infrastructure    |

### Product Highlights

- Multi-tenant SaaS architecture
- OpenAI-compatible inference API
- Local Ollama and eligible Groq Free Tier integration
- Policy-driven intelligent routing
- Tenant-scoped virtual API keys
- Redis-backed rate limiting and circuit-breaker infrastructure
- PostgreSQL-backed request and usage persistence
- Automation Studio and workflow execution history
- Sandbox billing and subscription management
- Enterprise administration dashboard

---

## 02. Architecture

USEReady follows a layered architecture that separates client access, authentication, policy enforcement, routing, provider execution, and persistence.

### 2.1 High-Level System Architecture

```mermaid
flowchart TB
    subgraph CLIENT["CLIENT LAYER"]
        APP["Client Applications"]
        PLAY["AI Playground"]
        ADMIN["Admin Control Plane"]
    end

    subgraph EDGE["EDGE LAYER"]
        NGINX["Nginx Reverse Proxy"]
    end

    subgraph GATEWAY["APPLICATION & CONTROL LAYER"]
        API["FastAPI Gateway"]
        AUTH["Authentication & Tenant Context"]
        RBAC["RBAC & Permission Engine"]
        POLICY["Entitlement & Zero-Paid Policy"]
        QUOTA["Rate Limit & Quota Enforcement"]
    end

    subgraph ROUTING["INTELLIGENT ROUTING LAYER"]
        ENGINE["Routing Engine"]
        ELIGIBILITY["Provider Eligibility"]
        STRATEGY["Routing Strategies"]
        FALLBACK["Fallback Decision Engine"]
    end

    subgraph PROVIDERS["PROVIDER EXECUTION LAYER"]
        ADAPTER["Provider Adapter Interface"]
        OLLAMA["Ollama - Local Inference"]
        GROQ["Groq - Eligible Free Tier"]
    end

    subgraph DATA["DATA & RELIABILITY LAYER"]
        PG[("PostgreSQL 16")]
        REDIS[("Redis 7")]
        VAULT["Secret Vault"]
    end

    subgraph OBS["OBSERVABILITY & OPERATIONS"]
        TRACE["Request Tracing"]
        USAGE["Usage Metering"]
        CIRCUIT["Circuit Breakers"]
        AUTOMATION["Automation Studio"]
        BILLING["Sandbox Billing"]
    end

    APP --> NGINX
    PLAY --> NGINX
    ADMIN --> NGINX
    NGINX --> API

    API --> AUTH
    AUTH --> RBAC
    RBAC --> POLICY
    POLICY --> QUOTA
    QUOTA --> ENGINE

    ENGINE --> ELIGIBILITY
    ELIGIBILITY --> STRATEGY
    STRATEGY --> FALLBACK
    FALLBACK --> ADAPTER

    ADAPTER --> OLLAMA
    ADAPTER --> GROQ

    API <--> PG
    QUOTA <--> REDIS
    CIRCUIT <--> REDIS
    AUTH --> VAULT

    API --> TRACE
    API --> USAGE
    API --> CIRCUIT
    PG --> AUTOMATION
    PG --> BILLING
    USAGE --> PG
```

### 2.2 Inference Request Lifecycle

Every inference request passes through a controlled processing pipeline.

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant N as Nginx
    participant G as FastAPI Gateway
    participant A as Authentication
    participant P as Policy Engine
    participant R as Routing Engine
    participant V as Provider Adapter
    participant L as LLM Provider
    participant DB as PostgreSQL
    participant RC as Redis

    C->>N: POST /v1/chat/completions
    N->>G: Forward request
    G->>A: Validate API key and tenant
    A-->>G: Authenticated tenant context

    G->>P: Check permissions and entitlements
    P->>RC: Check distributed quotas
    RC-->>P: Quota decision
    P-->>G: Policy validation result

    G->>R: Evaluate routing policy
    R->>RC: Read provider circuit state
    RC-->>R: Provider reliability state
    R-->>G: Selected eligible provider

    G->>V: Execute inference
    V->>L: Provider-specific request
    L-->>V: Model response
    V-->>G: Normalized response

    G->>DB: Persist request and usage
    G-->>C: OpenAI-compatible response
```

### 2.3 Intelligent Routing Architecture

The routing engine evaluates configured strategies and provider eligibility before selecting a provider.

```mermaid
flowchart TD
    START(["Incoming Inference Request"])
    MODEL["Resolve Requested Model"]
    POLICY["Load Tenant Routing Policy"]
    ELIGIBLE["Evaluate Provider Eligibility"]
    FREE{"Zero-Paid Policy Enabled?"}
    COST{"Provider Within Cost Policy?"}
    HEALTH{"Provider Healthy and Available?"}
    STRATEGY["Apply Routing Strategy"]
    SELECT["Select Provider and Model"]
    EXEC["Execute Provider Request"]
    SUCCESS{"Execution Successful?"}
    FALLBACK["Evaluate Next Eligible Provider"]
    RESPONSE["Return Normalized Response"]
    ERROR["Return Controlled Gateway Error"]

    START --> MODEL
    MODEL --> POLICY
    POLICY --> ELIGIBLE
    ELIGIBLE --> FREE
    FREE -->|Yes| COST
    FREE -->|No| HEALTH
    COST -->|Yes| HEALTH
    COST -->|No| FALLBACK
    HEALTH -->|Yes| STRATEGY
    HEALTH -->|No| FALLBACK
    STRATEGY --> SELECT
    SELECT --> EXEC
    EXEC --> SUCCESS
    SUCCESS -->|Yes| RESPONSE
    SUCCESS -->|No| FALLBACK
    FALLBACK --> ELIGIBLE
    FALLBACK -->|No eligible provider| ERROR
```

*This diagram describes the intended routing and fallback decision flow. Actual provider-outage failover and recovery remain subject to end-to-end verification.*

### 2.4 Deployment Architecture

```mermaid
flowchart TB
    USER["Developer / Administrator / Client"]
    subgraph HOST["Docker Host / Local Environment"]
        subgraph COMPOSE["Docker Compose Network"]
            FRONT["Frontend Container"]
            BACK["Backend Container"]
            POSTGRES["PostgreSQL Container"]
            REDIS["Redis Container"]
        end
        OLLAMA["Host Ollama Service"]
    end

    USER -->|"HTTP :3000"| FRONT
    FRONT -->|"API Proxy"| BACK
    USER -->|"API :8000"| BACK
    BACK <--> POSTGRES
    BACK <--> REDIS
    BACK -->|"Inference"| OLLAMA
```

The local deployment uses Docker Compose for the frontend, backend, PostgreSQL, and Redis. Ollama runs as a local inference service and must be reachable from the backend container.

---

## 03. Features

### 3.1 Unified AI Gateway

- OpenAI-compatible `POST /v1/chat/completions`.
- Streaming responses through Server-Sent Events.
- Non-streaming chat completions.
- Centralized request validation and response normalization.
- Provider adapter abstraction.

### 3.2 Multi-Tenant SaaS Management

- Organization and workspace management.
- Organization memberships and role-based permissions.
- Tenant-scoped data access.
- Organization-level settings and subscription management.
- Read-only Platform Admin organization inspection.

**Supported organization roles:**

| Role      | Responsibility                            |
| --------- | ----------------------------------------- |
| org_owner | Organization ownership and administration |
| org_admin | Organization administration               |
| developer | Development and gateway access            |
| viewer    | Read-only access                          |

### 3.3 Virtual API Key Management

- Organization-scoped gateway credentials.
- Scoped API key permissions.
- HMAC-based key verification.
- Masked key display and lifecycle management.
- Key revocation support.

### 3.4 Intelligent Routing and Fallback

Supported routing strategies include:

- Priority Order
- Latency-aware routing
- Free-tier routing
- Zero-Cost Local Preferred

Additional capabilities:

- Provider eligibility evaluation.
- Configurable provider priorities.
- Fallback model configuration.
- Policy persistence and audit history.
- Read-only routing simulation.

### 3.5 Reliability Engineering

- Redis-backed distributed rate limiting.
- Requests-per-minute and tokens-per-minute governance.
- Concurrent request limits.
- Distributed circuit-breaker state.
- Provider health monitoring.
- Request failure diagnostics.
- Failover history.

### 3.6 Observability

- Request Trace Explorer.
- Request lifecycle and execution history.
- Provider attribution.
- HTTP status and token usage.
- Usage analytics.
- Provider health dashboard.
- Operational diagnostics.

### 3.7 Automation Studio

- Visual workflow builder.
- Gateway request and provider-related trigger types.
- Conditional nodes.
- Operational action nodes.
- Workflow publishing.
- Execution history and dry-run support.

### 3.8 SaaS Billing and Governance

- Organization plans and subscriptions.
- Usage-based metering.
- Quota enforcement.
- Sandbox invoices.
- Usage ledger.
- Payment and billing infrastructure in sandbox mode.
- Transactional email outbox.

---

## 04. Technology Stack

| Layer         | Technology            | Purpose                             |
| ------------- | --------------------- | ----------------------------------- |
| Backend       | Python 3.12           | Application runtime                 |
| API Framework | FastAPI               | REST API and inference gateway      |
| ASGI Server   | Uvicorn               | API server                          |
| ORM           | SQLAlchemy 2.0 Async  | Database access                     |
| Migrations    | Alembic               | Database schema management          |
| Validation    | Pydantic v2           | Request and response validation     |
| Frontend      | React                 | Control plane interface             |
| Language      | TypeScript            | Type-safe frontend development      |
| Build Tool    | Vite                  | Frontend development and bundling   |
| Styling       | Tailwind CSS          | UI styling                          |
| Routing       | React Router          | Frontend navigation                 |
| Data Fetching | TanStack Query, Axios | API integration and server state    |
| Database      | PostgreSQL 16         | Persistent application data         |
| Cache         | Redis 7               | Distributed state and rate limiting |
| AI Provider   | Ollama                | Local LLM inference                 |
| AI Provider   | Groq                  | Eligible hosted free-tier inference |
| Reverse Proxy | Nginx                 | HTTP routing and frontend delivery  |
| Containers    | Docker Compose        | Local service orchestration         |
| Testing       | Pytest                | Backend validation                  |

---

## 05. Application Control Plane

The React control plane provides a centralized interface for managing the gateway.

| Module           | Description                                        |
| ---------------- | -------------------------------------------------- |
| Dashboard        | Gateway overview and operational metrics           |
| Organizations    | Workspaces, memberships, and tenant administration |
| API Keys         | Virtual API credential management                  |
| Providers        | Provider registry and discovery                    |
| Playground       | Interactive LLM inference testing                  |
| Routing          | Policies, diagnostics, and routing simulation      |
| Usage & Quotas   | Requests, tokens, and quota utilization            |
| Requests & Logs  | Request traces and execution diagnostics           |
| Provider Health  | Provider availability and circuit states           |
| Automation       | Visual workflow builder and execution history      |
| Failover History | Provider failure and fallback records              |
| Billing          | Sandbox subscriptions and invoices                 |
| Settings         | Platform and organization configuration            |

---

## 06. Application Screenshots

Screenshots are maintained in `docs/screenshots/`.

> Replace the filenames below with actual captured screenshots as they are added to the repository.

### Dashboard

\<!-- Add dashboard screenshot: docs/screenshots/dashboard.png -->

### Playground

\<!-- Add playground screenshot: docs/screenshots/playground.png -->

### Provider Management

\<!-- Add provider screenshot: docs/screenshots/providers.png -->

### Routing Policies

\<!-- Add routing screenshot: docs/screenshots/routing-policies.png -->

### Usage and Quotas

\<!-- Add usage screenshot: docs/screenshots/usage-quotas.png -->

### Automation Studio

\<!-- Add automation screenshot: docs/screenshots/automation.png -->

---

## 07. Project Directory Structure

```text
USEReady-Intelligent-AI-Gateway/
│
├── backend/
│   ├── alembic/
│   │   └── versions/
│   ├── app/
│   │   ├── api/
│   │   │   ├── dependencies/
│   │   │   └── v1/
│   │   ├── core/
│   │   ├── db/
│   │   ├── middleware/
│   │   ├── models/
│   │   ├── providers/
│   │   ├── reliability/
│   │   ├── repositories/
│   │   ├── routing/
│   │   ├── schemas/
│   │   ├── services/
│   │   └── workers/
│   ├── tests/
│   ├── Dockerfile
│   └── requirements.txt
│
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── app/
│   │   ├── components/
│   │   ├── features/
│   │   ├── hooks/
│   │   ├── pages/
│   │   ├── services/
│   │   ├── styles/
│   │   ├── types/
│   │   └── utils/
│   ├── Dockerfile
│   ├── nginx.conf
│   └── package.json
│
├── deploy/
├── scripts/
├── backups/
├── docs/
│   ├── architecture/
│   ├── audits/
│   ├── guides/
│   ├── reports/
│   └── screenshots/
│
├── .github/
├── docker-compose.yml
├── docker-compose.prod.yml
├── .env.example
├── .gitignore
└── README.md
```

---

## 08. Installation and Local Development

### Prerequisites

| Requirement      | Version / Configuration  |
| ---------------- | ------------------------ |
| Operating System | Windows 10/11 or Linux   |
| Docker Desktop   | Linux containers enabled |
| Python           | 3.12+                    |
| Node.js          | 22+                      |
| Git              | Latest stable            |
| Ollama           | Local inference service  |
| Model            | `qwen2.5:0.5b`           |

### Step 1 — Clone the Repository

```powershell
git clone https://github.com/HemaRajput1176/USEReady-Intelligent-AI-Gateway.git

cd USEReady-Intelligent-AI-Gateway
```

### Step 2 — Configure Environment Variables

```powershell
Copy-Item .env.example .env
```

Review `.env.example` and configure local database, Redis, provider, and application settings as required.

Never commit `.env` or expose provider credentials.

### Step 3 — Configure Zero-Paid Governance

The local configuration is designed to enforce the following cost controls:

```env
ZERO_PAID_API_POLICY=true
ALLOW_PAID_PROVIDERS=false
MAX_MONTHLY_SPEND_USD=0.0

BILLING_MODE=sandbox
BILLING_LIVE_PAYMENTS_ENABLED=false
```

These values are the intended safety configuration. Actual provider eligibility must also be enforced by the backend policy engine.

### Step 4 — Prepare Ollama

Install Ollama and download the local model:

```powershell
ollama pull qwen2.5:0.5b
```

Start the local Ollama service if it is not already running:

```powershell
ollama serve
```

Ensure the backend container can access the host Ollama service through its configured provider endpoint.

### Step 5 — Start the Platform

```powershell
docker compose up -d --build
```

Check the running containers:

```powershell
docker compose ps
```

View service logs:

```powershell
docker compose logs -f backend
```

### Step 6 — Open the Application

| Component        | Address                                                      |
| ---------------- | ------------------------------------------------------------ |
| Frontend         | [http://127.0.0.1:3000](http://127.0.0.1:3000)               |
| Backend          | [http://127.0.0.1:8000](http://127.0.0.1:8000)               |
| Swagger API Docs | [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)     |
| Health Check     | [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) |

---

## 09. API Reference

### Chat Completions

**Endpoint**

```http
POST /v1/chat/completions
```

**Authentication**

```http
Authorization: Bearer <YOUR_VIRTUAL_API_KEY>
Content-Type: application/json
```

### Example Request

```json
{
  "model": "qwen2.5:0.5b",
  "messages": [
    {
      "role": "user",
      "content": "Explain how an AI gateway works."
    }
  ],
  "max_tokens": 64,
  "stream": false
}
```

### PowerShell Example

```powershell
$headers = @{
    "Authorization" = "Bearer <YOUR_VIRTUAL_API_KEY>"
    "Content-Type" = "application/json"
}

$body = @{
    model = "qwen2.5:0.5b"
    messages = @(
        @{
            role = "user"
            content = "Explain how an AI gateway works."
        }
    )
    max_tokens = 64
    stream = $false
} | ConvertTo-Json -Depth 5

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/v1/chat/completions" `
    -Method POST `
    -Headers $headers `
    -Body $body
```

### Streaming

Set:

```json
{
  "stream": true
}
```

The gateway supports streaming responses through Server-Sent Events (SSE).

Refer to the interactive Swagger documentation for the available API operations:

[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

---

## 10. Security Architecture

Security and tenant isolation are foundational design considerations.

| Security Area           | Implementation                             |
| ----------------------- | ------------------------------------------ |
| Authentication          | Session and virtual API key authentication |
| Authorization           | Role-based access control                  |
| Tenant Isolation        | Organization-scoped resource access        |
| API Key Protection      | HMAC-based verification and masked display |
| Provider Secrets        | Protected secret-management mechanisms     |
| Rate Limiting           | Redis-backed distributed controls          |
| Cost Governance         | Zero-paid policy enforcement               |
| Billing Safety          | Sandbox mode                               |
| Platform Administration | Read-only organization inspection          |
| Configuration           | Environment-based secrets management       |

### Zero-Paid API Policy

The platform is configured with:

```env
ZERO_PAID_API_POLICY=true
ALLOW_PAID_PROVIDERS=false
MAX_MONTHLY_SPEND_USD=0.0
```

The intended behavior is to block paid-provider inference and maintain a zero-dollar live spending configuration.

Hosted free-tier availability and provider quotas remain subject to the respective provider's current terms and limits.

---

## 11. Testing and Verification

The platform has undergone unit, integration, database, and Docker-based validation.

### Backend

```powershell
cd backend

.\.venv\Scripts\pytest.exe -q
```

### Targeted Routing Tests

```powershell
.\.venv\Scripts\pytest.exe tests/test_routing_policies.py tests/test_groq_and_fallback_routing.py -q
```

### Frontend Lint

```powershell
cd frontend

npm run lint
```

### Production Build

```powershell
npm run build
```

### Recorded Verification Results

| Validation                                          | Recorded Result       |
| --------------------------------------------------- | --------------------- |
| Backend test suite                                  | 89 passed, 11 skipped |
| Live PostgreSQL, Redis and Ollama integration suite | 9 passed              |
| Docker Compose services                             | 4 containers healthy  |
| Local Ollama inference                              | Successfully verified |
| Request and usage persistence                       | Verified              |
| Tenant-scoped demo inference                        | Verified              |
| Routing policy persistence                          | Verified              |
| Routing simulator                                   | Verified              |
| Manual provider discovery                           | Verified              |
| Automation workflow publishing                      | Verified              |
| Manual workflow dry-run                             | Verified              |

*These are recorded results from the project verification run, not a guarantee that every test will pass in every new environment.*

---

## 12. Implementation Status and Engineering Limitations

USEReady is an actively developed engineering project. Implemented functionality is distinguished from functionality that has only been simulated or still requires further validation.

| Area                               | Status                      | Notes                                                  |
| ---------------------------------- | --------------------------- | ------------------------------------------------------ |
| Multi-tenant application           | Implemented and tested      | Tenant-scoped architecture                             |
| Virtual API keys                   | Implemented and tested      | Scoped credential lifecycle                            |
| Ollama inference                   | Live verified               | Actual local model execution                           |
| Groq integration                   | Integrated                  | Subject to free-tier eligibility                       |
| Usage and quota governance         | Implemented and tested      | PostgreSQL and Redis                                   |
| Routing policies                   | Browser verified            | Persisted custom policy                                |
| Routing simulator                  | Verified                    | Read-only simulation                                   |
| Actual provider outage fallback    | Pending                     | Requires live failure and recovery validation          |
| Circuit-breaker infrastructure     | Implemented                 | Healthy state verified                                 |
| Manual provider discovery          | Browser verified            | Scheduled discovery disabled                           |
| Automation workflow publishing     | Browser verified            | Published workflow                                     |
| Manual automation dry-run          | Verified                    | Execution history persisted                            |
| Automatic event-triggered workflow | Pending                     | Requires end-to-end event validation                   |
| Sandbox billing                    | Implemented                 | No live payment processing                             |
| External SMTP delivery             | Pending owner configuration | SMTP credentials required                              |
| Public production deployment       | Pending                     | External hosting and production configuration required |

### Current Operational Scope

The verified environment is a local Docker-based deployment with PostgreSQL, Redis, FastAPI, React, and local Ollama inference.

A public production deployment requires additional operational work, including external infrastructure, domain configuration, TLS, secret management, credential rotation, SMTP configuration, dependency security review, and complete browser regression testing.

---

## 13. Roadmap

- [ ] Complete real provider-outage fallback and recovery validation.
- [ ] Verify automatic event-triggered workflow execution.
- [ ] Complete browser end-to-end regression testing.
- [ ] Enable scheduled provider discovery after operational validation.
- [ ] Configure external SMTP delivery.
- [ ] Complete production dependency and security audits.
- [ ] Deploy to externally hosted infrastructure with domain and TLS.
- [ ] Expand provider adapter integrations.
- [ ] Improve operational metrics and alerting.

---

## 14. Engineering Principles

USEReady is developed around the following engineering principles:

**Tenant Isolation:** Organization data and gateway credentials must remain scoped to their authorized tenants.

**Cost Governance:** Provider selection must respect configured cost and entitlement policies.

**Reliability:** Provider health, circuit states, and routing decisions should be observable.

**Security:** Credentials and sensitive configuration must never be exposed through logs or source control.

**Observability:** Gateway operations should provide traceable request and usage information.

**Operational Honesty:** Simulated functionality, tested functionality, and live-verified functionality must be clearly distinguished.

---

## 15. Author


<p align="center">
  <strong>Hema Rajput</strong><br/>
  AI & Data Science Engineering Student
</p>

<p align="center">
  <a href="https://github.com/HemaRajput1176">
    <img src="https://img.shields.io/badge/GitHub-HemaRajput1176-181717?style=flat-square&logo=github" alt="GitHub"/>
  </a>
  <a href="https://www.linkedin.com/in/hema-rajput-ai/">
    <img src="https://img.shields.io/badge/LinkedIn-Hema_Rajput-0A66C2?style=flat-square&logo=linkedin" alt="LinkedIn"/>
  </a>
</p>

**Project Repository:**  
[USEReady – Intelligent AI Gateway](https://github.com/HemaRajput1176/USEReady-Intelligent-AI-Gateway)

---

<p align="center">
  <strong>USEReady – Intelligent AI Gateway</strong><br/>
  Unified AI Access. Intelligent Routing. Controlled Operations.
</p>
