# CADGEN AI — Live Supabase Cloud Verification Report

**Date:** 2026-12-13  
**Supabase Project URL:** `https://swajimxcjneuouvcmptp.supabase.co`  
**Client Key Type:** Publishable Key (`sb_publishab...`, masked; zero `service_role` key stored)  
**Local SQLite State:** `data/cadgen.db` (`430,080` bytes) and `data/cadgen.db.pre_supabase_live_20261213.bak` preserved intact (0 records deleted or migrated).

---

## 1. Live Infrastructure Checks Completed

| Check | Outcome | Observed Evidence |
|---|---|---|
| Supabase Env Config | **PASS** | `is_supabase_configured() == True`; `core.health` reports `supabase_configured: True`, `cad_engine_ok: True`, `status: ok` |
| Cloud Schema Objects | **PASS (Live)** | All 5 tables (`profiles`, `projects`, `project_revisions`, `generation_history`, `export_history`) confirmed present and blocking anonymous access (`42501 permission denied`) |
| Auth Provider Configuration | **PASS (Live)** | `GET /auth/v1/settings`: `email=True`, `disable_signup=False`, `anonymous_users=False`, `mailer_autoconfirm=False` (email verification enabled) |
| Protected Auth Portal UI | **PASS (Live Browser)** | Chromium Playwright desktop (`1440×950`) & mobile (`390×844`) verified Login gate hides all 9 workspace routes unauthenticated (`0` JS errors, `0` horizontal overflow) |
| Automated Pytest Suite | **PASS (`32/32`)** | Full 32-test suite (`tests/`) passed in `45.59s` (`0` failed, `0` skipped, including live Gemini extraction test) |

---

## 2. Live Two-User Auth, PostgreSQL RLS & Private Storage Status

- **Verification Script Ready:** `scripts/verify_live_supabase_rls.py` (inspected & hardened; tests authenticated User A & User B login, JWT verification, Rev 01/02 CRUD, raw PostgREST cross-account `SELECT`/`INSERT`/`UPDATE`/`DELETE` rejection, private `cadgen-artifacts` upload + `.download()` + cross-user `.download()` denial, and targeted cleanup of synthetic test rows/files).
- **Execution Status:** **PENDING USER ACTION (NOT EXECUTED LIVE YET)**
  - Checked `.env` boolean presence: `TEST_USER_A_EMAIL=MISSING`, `TEST_USER_A_PASSWORD=MISSING`, `TEST_USER_B_EMAIL=MISSING`, `TEST_USER_B_PASSWORD=MISSING`.
  - Because `mailer_autoconfirm=False` (Confirm email is enabled on your live project), two confirmed test accounts must be created and populated into local `.env` before live two-user cloud tests can execute.
- **Distinction Notice:** Mocked two-user RLS contract tests pass in `tests/test_auth_and_isolation.py`, **not** treated as proof of live remote Postgres RLS until `scripts/verify_live_supabase_rls.py` runs cleanly against your live project.
