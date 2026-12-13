# CADGEN AI — Security & Access-Control Audit Report

**Audit Date:** 2026-12-13
**Scope:** Authentication, protected routes, Row Level Security (RLS), private artifact storage, secret management, logging redaction, and rate limiting.

---

## 1. Security Controls Implemented

| Control Area | Implementation | Status |
|---|---|---|
| **Identity Provider** | Supabase Auth via `core/auth.py` (`sign_up`, `sign_in_with_password`, `reset_password_for_email`, `update_user`, `sign_out`) | **Implemented & Tested (Mocked Contract)** |
| **No Guest Mode in Cloud / Prod** | `app/main.py` `_enforce_protected_route_auth()` blocks unauthenticated access when `SUPABASE_URL`/`SUPABASE_ANON_KEY` or `CADGEN_ENV=production` is active | **Verified via `AppTest`** |
| **Server-Side JWT Verification** | Every protected workspace rerun verifies JWT via `client.auth.get_user(jwt)` — never trusts form-supplied `user_id` | **Implemented & Tested** |
| **Stateless Multi-User Clients** | `core/supabase_client.py` creates per-call `SyncClientOptions(auto_refresh_token=False, persist_session=False)` with user bearer header; no shared `@st.cache_resource` user client | **Verified** |
| **Fail-Closed Cloud Policy** | `resolve_storage_backend()` raises `PermissionError`/`RuntimeError` instead of silently falling back to shared SQLite in production/cloud mode | **Verified (`pytest`)** |
| **Password Policy & Validation** | Min 8 chars + uppercase + lowercase + digit + special character + confirmation + terms acceptance + email regex validation | **Verified (`pytest`)** |
| **Duplicate Signup Handling** | Detects Supabase `identities == []` on confirmed-email duplicate signup without exposing password hashes | **Verified (`pytest`)** |
| **PostgreSQL Row Level Security** | `supabase/migrations/001_initial_schema.sql` enables RLS on `profiles`, `projects`, `project_revisions`, `generation_history`, `export_history` with `TO authenticated` and `(select auth.uid()) = user_id` | **SQL Authored & Reviewed** |
| **UPDATE WITH CHECK & Parent Ownership** | `UPDATE` policies include both `USING` and `WITH CHECK`; `project_revisions` / `export_history` inserts verify ownership of `projects.id` | **SQL Authored & Reviewed** |
| **Private Storage Bucket** | Private bucket `cadgen-artifacts` (`public=false`, 50 MB limit) with `<user_id>/...` path isolation on `SELECT`, `INSERT`, `UPDATE`, `DELETE` | **SQL Authored + Client Prefix Guard** |
| **Secret Management & Redaction** | `.env` excluded in `.gitignore`; `.env.example` contains placeholders only; no `service_role` key in frontend code; `core/logging_config.py` redacts Gemini keys, JWTs, Supabase keys, and passwords | **Verified (`pytest`)** |
| **Rate Limiting** | Sliding-window throttlers (`core/rate_limiter.py`) on login (`8/120s`), register (`5/300s`), reset (`4/300s`), and Gemini (`40/60s`) | **Implemented & Verified** |

---

## 2. Verification Status & Pending Live Cloud Checks

- **Passed in `pytest` (`tests/test_auth_and_isolation.py`, `tests/test_ui_auth_portal.py`):**
  - Unauthenticated access blocked across all 9 workspace pages in cloud/production mode.
  - Sign-up, duplicate email handling, login, invalid password rejection, expired JWT rejection, password reset, logout session clearing, two-user RLS contract isolation (simulated backend), and secret redaction.
- **Pending Live External Execution (Manual Credentials Required):**
  - Because `SUPABASE_URL` and `SUPABASE_ANON_KEY` are not yet set in `.env` and the Supabase plugin is not yet signed in, live SQL migration execution (`supabase/migrations/001_initial_schema.sql`) and live two-user PostgreSQL/Storage RLS integration tests against a remote Supabase project have **not** yet been executed.
