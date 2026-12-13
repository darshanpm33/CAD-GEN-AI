# CADGEN AI — Security Audit Report

**Audit Date:** 2026-12-13  
**Scope:** Application UI (`app/`), Backend (`core/`), SQL/RLS (`supabase/migrations/001_initial_schema.sql`), Deployment Config, Secrets & Dependencies

---

## 1. Security Findings & Applied Fixes

| Area | Finding / Control | Remediation & Verification | Status |
|---|---|---|---|
| **XSS / Raw HTML Interpolation** | User/project fields in `app/main.py`, `dashboard.py`, `export_centre.py` were interpolated unescaped into `unsafe_allow_html=True` markdown strings. | Applied `html.escape(...)` on all dynamic strings across sidebar cards, activity feeds, and export badges. | **FIXED** |
| **Path Traversal on Export Paths** | `project_id` was joined into export directory paths across 4 pages without canonical prefix enforcement. | Centralized `get_revision_export_dir()` in `app/ui/state.py` with character allowlisting `[A-Za-z0-9_-]` and `.resolve()` containment check; verified in `test_edge_cases_and_reliability.py`. | **FIXED** |
| **Supabase Client Isolation** | Shared cached clients leak user JWTs across concurrent Streamlit browser sessions. | `core/supabase_client.py` instantiates stateless per-request clients (`auto_refresh_token=False, persist_session=False`); verified concurrently across 4 threads. | **PASS** |
| **Service-Role Key Separation** | `service_role` bypasses RLS completely and must never enter client/UI paths. | Verified zero references to `service_role` in `app/` and `core/`; `.env` stores publishable key (`sb_publishab...`) only. | **PASS** |
| **Server-Side JWT Enforcement** | Client form `user_id` or unverified session state must never grant access. | `app/main.py` validates JWT via `client.auth.get_user(jwt)` on every protected rerun; unauthenticated visits see only Login/Register/Reset Portal. | **PASS (Mocked + Live Portal Gate)** |
| **SQLite Production Fail-Closed** | Production must never silently fall back to shared local SQLite if Supabase fails/unconfigured. | `resolve_storage_backend()` raises `PermissionError` / `RuntimeError`; verified by unit tests. | **PASS** |
| **SQL Injection** | SQLite queries in `core/storage.py` use parameterized `?` placeholders; `order_sql` comes strictly from a hardcoded dict allowlist. PostgREST queries use typed SDK filters. | Inspected all SQL statements in `core/storage.py` and `core/cloud_storage.py`. | **PASS** |
| **Log Secret Redaction** | API errors or stack traces could leak Gemini keys, JWTs, or Supabase keys. | `core/logging_config.py` applies regex redaction filter across logs; verified in `test_secret_redaction_and_health_check`. | **PASS** |
| **Rate Limiting** | Abuse protection on auth & Gemini API endpoints. | `core/rate_limiter.py` enforces sliding-window limits on login (`8/120s`), register (`5/300s`), reset (`4/300s`), and Gemini (`40/60s`). | **PASS** |
| **Live Two-User RLS & Private Storage** | PostgreSQL RLS policies and `cadgen-artifacts` Storage policies authored with `TO authenticated` + `(select auth.uid())`, anonymous reads confirmed blocked (`42501`), mocked 2-user isolation passes. | **Live 2-user cross-account attack test (`scripts/verify_live_supabase_rls.py`) blocked awaiting `TEST_USER_A_*` and `TEST_USER_B_*` in `.env`.** | **PARTIAL** |
