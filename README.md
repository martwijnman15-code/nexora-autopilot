# Nexora Autopilot — Phase 1 foundation

A Python/FastAPI starting point for a multi-tenant engineering automation platform. This is a development prototype, not an autonomous repair platform or a production-ready security boundary.

## What works

- Registration, login, expiring opaque bearer sessions and logout; passwords are hashed with scrypt, session tokens with SHA-256.
- Organizations, membership roles, organization-scoped projects and repository records.
- Role checks, basic audit events in the same transaction as changes, and liveness/readiness endpoints.
- OpenAPI at `/docs` and `/openapi.json`.

## Run locally

Python 3.12 or later:

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/ for the dashboard or http://127.0.0.1:8000/docs for the API documentation. The default database is `nexora.db` in the working directory. For a PostgreSQL instance set `DATABASE_URL` to a SQLAlchemy `postgresql+psycopg://...` URL. Tables are created automatically at startup; this is a development convenience, not a migration system.

Alternatively, for local Docker Compose set a URL-safe alphanumeric password and start the services:

```sh
export POSTGRES_PASSWORD='replace-with-a-long-random-alphanumeric-password'
docker compose up --build
```

Do not use the Compose example as a public production deployment. To test:

```sh
python -m pytest -q
```

## Example

Use the interactive documentation to register and copy the `access_token`. In the Authorize control use an HTTP bearer token if supported by the client, or supply `Authorization: Bearer <token>` directly. Create an organization, then use its ID to create a project. Add a separately registered user as a member before they can view that organization. Roles are owner, administrator, developer, reviewer and observer. Platform-wide administrators are not implemented.

## Design and security limitations

This is an early foundation. Public registration, account enumeration, lack of rate limiting, no email verification, SSO, MFA, password reset or session management UI mean it must not be exposed to untrusted users. Credentials in repository URLs are not filtered; do not enter them. TLS, centralized secret management, strict URL validation, logging and correlation IDs, pagination, user offboarding and retention policies are not implemented. Authentication must be hardened and independently reviewed before deployment.

Tenant authorization is enforced in API queries; database row-level security and extensive PostgreSQL integration testing are absent. SQLite tests do not establish isolation under all concurrent workloads. Schema evolution and Alembic migrations are not implemented. The readiness check verifies database connectivity, not schema version. SQLite is for development and tests only. The Docker configuration and PostgreSQL path have not been tested here.

There is no workflow engine, AI agent, provider integration, webhook processing, Redis worker, sandbox, patch generation, GitHub PR creation, dashboard, approval flow, automated deployment or rollback. Repository URLs are stored only; no repository code or AI-generated command is executed.

See [progress](docs/progress.md) and [plan](docs/plan.md).

## Local-only mode without Nexora login

For personal use on the same laptop, start the server bound to loopback only:

```sh
NEXORA_LOCAL_MODE=1 uvicorn app.main:app --host 127.0.0.1 --port 8766
```

Open `http://127.0.0.1:8766/`. The local mode endpoints are disabled by default and checks loopback access and same-origin requests. This mode has no separate user login and must not be exposed through a proxy, to other users, or on a network interface. It is not an authentication mechanism for a shared or production deployment. The agent screen sends the entered prompt through the locally installed Codex CLI using its existing ChatGPT login. It returns text responses directly. Shell, unified execution, plugins, apps, browser and computer tools are disabled for these calls; a read-only sandbox is requested. The agent cannot be relied on to inspect your repository or make changes. The selected role is an instruction to the same model, not an independent autonomous worker. Prompts are sent to OpenAI and count against the applicable account limits. Only one request can run at a time; a request expires after 120 seconds.

### Lokale modellen en eigen agents

In **AI Agents** kun je zonder categorie chatten via ChatGPT/Codex of een lokaal Ollama-model selecteren. Met **Eigen agent toevoegen** sla je een naam en instructies op; een agent is hier een herbruikbaar instructieprofiel, geen zelfstandige uitvoerder. Met **Model downloaden** kun je een model op naam via Ollama toevoegen; downloads verbruiken schijfruimte en netwerkdata. Ollama moet draaien op `127.0.0.1:11434`. De app toont daar een melding bij als de service niet bereikbaar is. Je kunt Ollama zo nodig starten met `ollama serve`.

### Modelkeuze

Selecteer het model bij AI Agents. Qwen 2.5 0.5B is een compacte optie; Qwen 2.5 Coder 3B is het bestaande codemodel. Modelkeuze blijft bewaard tijdens navigatie in dezelfde browsersessie. Eigen agents kunnen met elk geïnstalleerd lokaal model worden gecombineerd. Een instructieprofiel geeft een model geen extra uitvoertools.
