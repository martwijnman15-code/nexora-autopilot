# Development progress

## Phase 1: partial foundation

Implemented: FastAPI API, relational schema, scrypt password hashes, hashed expiring bearer tokens, registration/login/logout, organization ownership, membership roles, tenant-scoped project/repository creation, audit events, health endpoints and tests. SQLite is used for tests. Tables are created on startup, not migrated.

Verification: `python -m pytest -q` — 6 passed, 1 warning on 2026-12-01. The warning is a Starlette deprecation warning about its httpx test client. PostgreSQL, Docker Compose and production deployment were not verified.

Remaining in Phase 1: migrations, complete CRUD and pagination, robust role/permission administration, production authentication controls, comprehensive tenant/concurrency tests, database recovery guidance, correlation IDs, structured logging and PostgreSQL integration tests. See README for security limitations.

## Dashboard foundation

A local dashboard supports login, registration, organization selection and creation, project creation, repository registration, and viewing audit activity where permitted. Agents, workflows and security screens are explicitly marked as not implemented. Seven API tests pass, including a check that the dashboard is served.

## Later phases: not started

Workflow engine, queues, GitHub webhooks, sandboxing, agents and AI provider abstraction, autonomous repair, dashboard, real-time updates, analytics, demonstrations, performance and security hardening.

## Interview questions

1. Why are bearer tokens stored as hashes, and why does this not eliminate the need for TLS?
2. Why must a project ID be checked against the organization ID even after the user's membership has been verified?
3. Why is `create_all` unsuitable for evolving an existing production database schema?

## Local agent chat

Local mode can send a role-specific text prompt to the installed Codex CLI using its current login. Shell and integration features are disabled for these calls, and read-only sandboxing is requested. The UI displays the response; it does not operate on local repositories. A live test returned the requested response; tests use a stub to verify API authorization and validation.

## Model selection update

Model selection is preserved in the browser session when navigating between screens. Additional compact local models are being installed and verified. The server can be started using `./start-nexora.sh`; automatic user-service startup is unavailable from the current execution environment.


## 2026-12-02 — Chatinterface
- Berichtballonnen, invoerveld, Enter/Shift+Enter, Nieuwe chat en zichtbare foutmelding met herstel van invoer.
- Gesprek in sessionStorage; recente volledige berichten meegegeven tot de bestaande API-limiet van 10.000 tekens. Model- en agentkeuze behouden.
- Browsercontrole met twee echte Qwen-berichten: vervolg herkende eerder genoemde kleur; gesprek bleef zichtbaar na herladen.


## 2026-12-02 — English UI and local folder browser
Interface, dialogs, API errors and Codex default response language changed to English. Existing user data is preserved. Files > Open folder selects a browser-local directory; subfolders and text files up to 200 KB can be browsed without server upload. Empty directories are not exposed by the browser file picker. Folder selection must be repeated after reload. Verified subfolder navigation and text preview using a temporary fixture through the browser; 11 API tests passed.
