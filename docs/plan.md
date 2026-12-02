# Phase 1 implementation plan

Goal: a testable Python API foundation with organizations and tenant-scoped projects.

Architecture: FastAPI, SQLAlchemy and a relational database; opaque revocable bearer sessions; explicit membership checks; audit entries in the same transaction as writes. PostgreSQL is the deployment target and SQLite is used only for fast local tests.

1. Test authentication and session revocation, then implement password hashing and session management.
2. Test organization isolation and role restrictions, then implement memberships and scoped project/repository operations.
3. Add configuration, Compose, schema migrations and documentation. Verify the full test suite and report actual results.

Security review: deny access without membership; do not reveal another tenant's existence; hash tokens at rest; never log credentials; validate cross-tenant project references; prohibit automatic repository execution. Rate limiting, SSO, email verification and production-grade secret storage remain open before public deployment.
