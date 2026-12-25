# RFC-001: Cloud Deployment CLI


> **Created:** 2025-10-06
> **Updated:** 2026-09-25

**Status:** Partially implemented (0.10.0). `plan`, `local`, `up`, `down`, `status`, `clean` exist; image push, rollback, `--rsa-key-path`, and `SV_RSA_PRIVATE_KEY_PATH` were never implemented. `2025_08_CLI.md` documents current behaviour; this RFC records the design.

## Abstract

This RFC specifies a new `supervaizer deploy` CLI that **fully automates** deployment of Supervaizer agents to **GCP Cloud Run**, **AWS App Runner**, and **DigitalOcean App Platform**. The command builds and pushes a Docker image, provisions/updates the service, creates or updates secrets, sets `SUPERVAIZER_PUBLIC_URL`, verifies health, and prints final endpoints.

## Motivation

Manual deployment requires juggling Docker, registries, provider CLIs, secrets, and health checks. This is slow and error‑prone. A single automated command reduces time‑to‑value, standardizes best practices (health checks, secrets, idempotent updates, rollbacks), and ensures the server’s own assumptions (`/.well-known/health`, `X-API-Key`, `SUPERVAIZER_PUBLIC_URL`) are satisfied out of the box.

## Goals (v1)

- One command to **plan → apply → verify** for Cloud Run, App Runner, and DO App Platform.
- Idempotent **create/update** with safe defaults and optional rollback.
- Standardized environment/secret contract for the Server.
- Minimal assumptions: users authenticate with cloud CLIs; we orchestrate with those CLIs.

## Non‑Goals (v1)

- Kubernetes/Helm, Azure, custom VPC/LB/DNS/TLS provisioning, CI/CD pipelines.

---

## CLI Design

### Commands

```
supervaizer deploy plan   [OPTIONS]
supervaizer deploy up     [OPTIONS]
supervaizer deploy down   [OPTIONS]
supervaizer deploy status [OPTIONS]
supervaizer deploy local  [OPTIONS]
supervaizer deploy clean  [OPTIONS]
```

### Common Options

```
--platform [cloud-run|aws-app-runner|do-app-platform]  (required)
--name TEXT                     # service base name; default from folder
--env [dev|staging|prod]        # default: dev
--project-id TEXT               # GCP project / AWS account / DO project (if used)
--region TEXT                   # provider region (e.g., europe-west1, eu-west-1, fra)
--image TEXT                    # registry/repo:tag; if omitted, computed from git SHA
--port INTEGER                  # default: 8000
--generate-api-key              # create secure API key if missing
--rsa-key-path PATH             # optional PEM to persist
--generate-rsa                  # generate RSA private key secret if none given
--yes                           # non-interactive
--no-rollback                   # keep failed revision
--timeout INTEGER               # seconds for deploy+verify; sensible default
--verbose                       # show underlying CLI output (secrets masked)
```

### Behavior

- **plan** – Resolve names, detect existing resources, show **CREATE/UPDATE/NOOP** actions.
- **up** – Build → Push → Secrets upsert → Service create/update → Set `SUPERVAIZER_PUBLIC_URL` → Verify health → Output.
- **down** – Destroy service and **tool-owned** secrets; keep images by default.
- **status** – Print URL, health state, image digest, revision, and key env vars.
- **local** – Build → Generate secrets → Start Docker Compose → Verify health → Display service info.
- **clean** – Remove deployment artifacts, generated files, and state with confirmation prompts.

### Idempotency

- Service name is deterministic: `${name}-${env}`.
- If service exists, perform **rolling update** only when image digest or env/secrets changed.
- On verify failure: **automatic rollback** to last healthy revision (unless `--no-rollback`).

---

## Environment & Secrets Contract (standardized)

Set for all platforms:

- `SUPERVAIZER_ENVIRONMENT` = `--env`
- `SUPERVAIZER_HOST=0.0.0.0`
- `SUPERVAIZER_PORT` = `--port`
- `SV_LOG_LEVEL=INFO` (default)
- `SUPERVAIZER_API_KEY` – stored in provider secret store (generated if `--generate-api-key`)
- `TRUSTED_PROXIES` (optional) – comma-separated CIDRs of reverse proxies whose `X-Forwarded-For` may be trusted. The `/manage` admin UI is reachable only from Tailscale addresses (see `../2025_08_ADMIN_README.md`); `ADMIN_ALLOWED_IPS` was removed in 0.15.0.
- **RSA** (choose one):
  - `SV_RSA_PRIVATE_KEY` (secret value), or
  - `SV_RSA_PRIVATE_KEY_PATH` (if platform supports volumes)

After provisioning, the CLI **reads the assigned URL** and sets:

- `SUPERVAIZER_PUBLIC_URL` = provider service URL (applied via a zero‑downtime update).

**Health check:** `/.well-known/health` (used for both liveness/readiness in v1).

**Note**: The current implementation provides both A2A (`/.well-known/health`) and ACP (`/agents/health`) health endpoints. The deployment CLI will use `/.well-known/health` as the primary health check endpoint for consistency with A2A protocol standards.

---

## Local Testing Workflow

The `supervaizer deploy local` command provides a complete local testing environment using Docker Compose, enabling developers to test their Supervaizer agents before deploying to cloud platforms.

### Local Command Options

```
supervaizer deploy local [OPTIONS]

Options:
--name TEXT                     # service base name; default from folder
--env [dev|staging|prod]        # default: dev
--port INTEGER                  # default: 8000
--generate-api-key              # create secure API key for testing
--generate-rsa                  # generate RSA private key for testing
--timeout INTEGER               # seconds to wait for service startup; default: 30
--verbose                       # show Docker Compose output
```

### Local Testing Workflow

1. **Docker Availability Check**: Verify Docker is running and accessible.
2. **Generate Deployment Files**: Create Dockerfile, docker-compose.yml, and .dockerignore.
3. **Generate Test Secrets**: Create API key and RSA private key for local testing.
4. **Build Docker Image**: Build the service image with local-test tag.
5. **Start Services**: Launch Docker Compose with generated secrets and environment variables.
6. **Wait for Service**: Poll health endpoint until service is ready or timeout.
7. **Run Health Checks**: Verify all endpoints (health, API docs, optional API health).
8. **Display Service Info**: Show service URL, API key, and access information.

### Local Testing Features

- **Automatic Secret Generation**: Creates secure test API keys and RSA keys
- **Health Verification**: Tests `/.well-known/health`, `/docs`, and `/agents/health` endpoints
- **Service Information Display**: Shows service URL, API documentation links, and masked secrets
- **Cleanup Instructions**: Provides commands to stop test services
- **Error Handling**: Automatic cleanup on failure with detailed error reporting

### Local Environment Variables

The local testing sets the following environment variables in Docker Compose:

- `SUPERVAIZER_ENVIRONMENT=dev`
- `SUPERVAIZER_HOST=0.0.0.0`
- `SUPERVAIZER_PORT={port}`
- `SUPERVAIZER_API_KEY={generated-test-key}`
- `SV_RSA_PRIVATE_KEY={generated-rsa-key}`
- `SV_LOG_LEVEL=INFO`

### Health Check Endpoints

Local testing verifies:

- **Basic Health**: `GET http://localhost:{port}/.well-known/health`
- **API Health**: `GET http://localhost:{port}/agents/health` (with API key header)
- **API Documentation**: `GET http://localhost:{port}/docs`

---

## Provider Workflows (Automated)

### GCP: Cloud Run

1. **Build & Push**: Local Docker build → Artifact Registry push (or `--use-cloud-build`).
2. **Secrets**: Create/Update Secret Manager entries for `SUPERVAIZER_API_KEY` and optional `SV_RSA_PRIVATE_KEY`.
3. **Deploy/Update**: `gcloud run deploy` with `--port`, env vars, `--set-secrets`, min instances=1, safe concurrency.
4. **Set Public URL**: Fetch service URL → update `SUPERVAIZER_PUBLIC_URL` via config update.
5. **Verify**: Poll `GET {url}/.well-known/health` until 200 or timeout.
6. **Output**: URL, `/docs` and `/redoc` links, revision, masked secret notes.

### AWS: App Runner (primary)

1. **ECR**: Ensure repo, login, build & push image.
2. **Secrets Manager**: Upsert `SUPERVAIZER_API_KEY` and optional `SV_RSA_PRIVATE_KEY`.
3. **Create/Update Service**: Port=8000, health path, env + secret refs.
4. **Set Public URL**: Read service URL → update env `SUPERVAIZER_PUBLIC_URL`.
5. **Verify** and **Output** as above.

### DigitalOcean: App Platform

1. **Registry**: Push image to DOCR (or external).
2. **App Spec**: Create or update `do-app-spec.yaml` programmatically with image, http_port=8000, health path, env & secret items.
3. **Apply**: `doctl apps create` (first run) or `doctl apps update` (subsequent).
4. **Set Public URL**: Read assigned URL → update env `SUPERVAIZER_PUBLIC_URL` and redeploy.
5. **Verify** and **Output**.

---

## Preflight Checks (fail-fast)

- Docker available and running.
- Provider CLIs authenticated & authorized:
  - **GCP**: `gcloud` with active project; Artifact Registry & Cloud Run APIs enabled.
  - **AWS**: `aws` with default profile/region; ECR & App Runner permissions.
  - **DO**: `doctl` authenticated with access to registry & App Platform.
- Confirms app port and health path; warns if server code deviates from defaults.
- Ensures no plaintext secrets will be written to the repo.
- Validates `supervaizer_control.py` exists and is properly configured.
- Checks for required environment variables and provides setup guidance.
- Verifies Dockerfile generation requirements (Python version, dependencies).
- Ensures `.deployment/` directory is properly gitignored.

---

## Generated/Updated Files

All deployment artifacts are stored under `.deployment/` directory (added to `.gitignore`):

- `.deployment/Dockerfile` (Python slim, EXPOSE 8000, `CMD ["python","-m","supervaizer.__main__"]`)
- `.deployment/.dockerignore` (excludes dev files, tests, docs)
- `.deployment/docker-compose.yml` (local dev/test; uses health check path)
- `.deployment/do-app-spec.yaml` (DigitalOcean App Platform)
- `.deployment/cloudbuild.yaml` (optional when `--use-cloud-build`)
- `.deployment/DEPLOY_AUTOMATION.md` (how to use the CLI, recover, rollback)
- `.deployment/state.json` (machine‑generated state: service IDs, URL, image digest, revision)
- `.deployment/config.yaml` (optional user configuration overrides)
- `.deployment/logs/` (deployment logs and debug information)

**Note**: The entire `.deployment/` directory is added to `.gitignore` to prevent accidental commits of deployment artifacts, secrets, and generated files.

---

## Acceptance Criteria

1. **Plan**: First run shows CREATE; subsequent runs show UPDATE/NOOP with correct diffs.
2. **Up**: Returns public URL; health passes within timeout; `SUPERVAIZER_PUBLIC_URL` is set and reflected in `/docs` links.
3. **Update**: Changing image/env results in a rolling update with no downtime.
4. **Rollback**: On failed verify, last healthy revision is restored (unless `--no-rollback`).
5. **Down**: Destroys service and tool‑owned secrets without orphaning provider resources.
6. **Local**: Builds Docker image, generates test secrets, starts Docker Compose, verifies health endpoints, and displays service information.
7. **Health Check**: Service responds to `/.well-known/health` endpoint with 200 status.
8. **API Key**: Generated API key works for admin interface access.
9. **Environment**: All required environment variables are properly set.
10. **Idempotency**: Multiple runs of same command produce identical results.
11. **Error Handling**: Clear error messages with actionable recovery steps.

---

## Security & Logging

- Secrets never printed; values masked in logs.
- IAM scope guidance documented per provider.
- CLI logs actionable errors and underlying CLI output with `--verbose` (still masked).

---

## Implementation Notes

- Driver modules: `drivers/cloud_run.py`, `drivers/aws_app_runner.py`, `drivers/do_app_platform.py` implementing `plan()`, `up()`, `down()`, `status()`.
- Shared utilities: docker build/push, secret upsert, health verifier, state manager, name & tag resolver.
- Default image tag: git SHA; fallback `:latest`.

---

## Future Enhancements

- ECS Fargate driver; Azure Container Apps/Instances.
- Separate `/ready` endpoint and richer probes.
- Canary/blue‑green and traffic splitting where supported.
- CI/CD templates (GitHub Actions) wiring `plan` on PRs and `up` on release tags.
