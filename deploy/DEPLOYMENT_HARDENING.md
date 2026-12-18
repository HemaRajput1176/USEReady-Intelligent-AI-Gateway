# USEReady LLM Gateway — Deployment Hardening & Operations Guide

## 1. Zero-Paid-API Policy (Non-Negotiable)
All deployment profiles enforce:
- `ZERO_PAID_API_POLICY=true`
- `ALLOW_PAID_PROVIDERS=false`
- `MAX_MONTHLY_SPEND_USD=0.0`
- `BILLING_MODE=sandbox`
- `BILLING_LIVE_PAYMENTS_ENABLED=false`

`Settings.validate_production_security()` fails closed at backend startup if `ENVIRONMENT=production` attempts to enable `DEBUG=true`, disable `REQUIRE_AUTH`, accept wildcard `CORS_ORIGINS` or `TRUSTED_HOSTS`, use missing/weak secrets, or enable live billing while zero-paid policies are active.

## 2. Production Compose Launch & Port Lockdown
- Localhost compose ([`docker-compose.yml`](../docker-compose.yml)) binds PostgreSQL (`5432`), Redis (`6379`), FastAPI (`8000`), and Nginx (`3000`) exclusively to `127.0.0.1` (never `0.0.0.0`).
- Production overlay ([`docker-compose.prod.yml`](../docker-compose.prod.yml)) removes host port bindings for `postgres`, `redis`, and `backend` (`ports: !reset []`), keeping only frontend Nginx (`8080` non-root) accessible to the edge TLS reverse proxy ([`nginx-tls.conf`](./nginx-tls.conf)).
- Set explicit `TRUSTED_HOSTS`, `CORS_ORIGINS`, `GATEWAY_API_KEY_PEPPER`, `GATEWAY_API_KEY_HASHES`, `ADMIN_API_KEY_HASHES`, `SAAS_SESSION_SECRET`, `BYOK_ENCRYPTION_KEY`, and `BILLING_WEBHOOK_SECRET` inside a host-secured `.env.production` (derived from [`.env.production.example`](../.env.production.example)) before launching:
  ```powershell
  docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml config --quiet
  docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml up -d --build
  ```
- Never run `alembic upgrade head` inside multi-replica application startup commands. Always run pre-migration backup & isolated restore check first:
  ```powershell
  .\scripts\pre_migration_check.ps1
  docker compose run --rm --no-deps backend alembic upgrade head
  ```

## 3. PostgreSQL Native Backup & Isolated Restore Verification
Backups are stored locally in Git-ignored `backups/` using PostgreSQL native `pg_dump` custom format (`-Fc`) with container-internal `$POSTGRES_PASSWORD` (no credentials echoed or placed in CLI flags).

Create a timestamped backup + SHA-256 checksum:
```powershell
.\scripts\backup_postgres.ps1
```

List backups, verify SHA-256 integrity, and review retention guidance (minimum 7 recent dumps + 1 pre-migration dump per Alembic revision):
```powershell
.\scripts\list_backups.ps1
```

Verify restoration safely against an **isolated temporary database** (`llm_gateway_restore_verify`, verifying SHA-256 and comparing row counts across all 22 core, SaaS, email, and billing tables before dropping the temp database):
```powershell
.\scripts\restore_postgres_verify.ps1 -BackupFile .\backups\<timestamp>.dump
```

## 4. Redis Persistence, Health & Operations
- Redis 7 Alpine runs with `--appendonly yes`, `appendfsync everysec`, `--maxmemory 192mb`, `--maxmemory-policy noeviction`, and password authentication (`--requirepass`).
- Never execute `FLUSHDB` or `FLUSHALL`. After `docker compose restart redis`, `redis_data` restores AOF state automatically before `service_healthy` passes.
- FastAPI exposes `GET /health` (liveness + dependency snapshot) and `GET /ready` (strict readiness returning HTTP `200` when ready or HTTP `503` when PostgreSQL or required Redis is unreachable, proxied through Nginx at `/ready`).
- Run operational verification scripts safely without printing credentials:
  ```powershell
  .\scripts\verify_redis_persistence.ps1
  .\scripts\ops_status.ps1
  ```

## 5. Edge HTTPS / TLS Owner Checklist
- [`nginx-tls.conf`](./nginx-tls.conf) configures HTTP->HTTPS redirects, TLS 1.2/1.3, modern AEAD ciphers, WebSocket headers (`Upgrade`/`Connection`), forwarded proxy headers (`X-Forwarded-Proto https`, `X-Forwarded-Host`, `X-Forwarded-Port`), and `Strict-Transport-Security` strictly on port `443` (never on plain HTTP).
- **Owner Actions Needed for Live Public HTTPS:** Register domain DNS, provision trusted CA certificates (Let's Encrypt / corporate PKI) at the server paths referenced in `nginx-tls.conf`, configure `.env.production` `APP_PUBLIC_URL=https://...` & `CORS_ORIGINS=https://...` & `TRUSTED_HOSTS=...`, and rotate the previously chat-shared Free Plan Groq key (`console.groq.com`).
