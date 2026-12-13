# CADGEN AI — Live Application & Container Verification Report

**Project:** CADGEN AI  
**Overall Readiness Status:** **PARTIAL** — Full host test suite (`32/32`) and full local production Docker container verification (`PORT=10000`, all 6 CAD templates, all 6 exports, Supabase production health check) are **PASS**; public Render URL (`https://*.onrender.com`) and live two-user RLS (`scripts/verify_live_supabase_rls.py`) are **NOT TESTED** pending Render deployment and two test accounts.

---

## 1. Host Automated Pytest Suite — **PASS (32/32)**

Command: `.\.venv\Scripts\pytest.exe -v`  
Result: **32 passed, 2 warnings in 53.08s** (exit code `0`)

Verified groups:
- AI parameter extraction, unit conversion (`mm`, `cm`, `m`, `inches`), radius-to-diameter, spatial hole placement, and strict no-guess validation (`tests/test_cadgen.py`, `tests/test_accuracy_and_features.py`, `tests/test_edge_cases_and_reliability.py`).
- All 6 CAD templates (`shaft`, `stepped_shaft`, `rectangular_plate`, `mounting_plate`, `circular_flange`, `l_bracket`), B-Rep validity, bounding boxes, chamfers, blind holes, slots, and 120-case reproducible benchmark.
- Design rules (Green/Yellow/Red), material mass & DIN 6885 advisory checks.
- STEP, STL, DXF, PDF, PNG, and ZIP export verification & path-traversal rejection.
- Mocked Supabase auth contracts, two-user isolation, production fail-closed checks, and Streamlit AppTest route protection (`tests/test_auth_and_isolation.py`, `tests/test_ui_auth_portal.py`, `tests/test_ui_apptest.py`).

---

## 2. Production Docker Container Runtime Verification — **PASS**

Verified inside `cadgen-ai:prod` (`linux/amd64`, non-root user `cadgen`):

| Check | Result | Status |
|---|---|---|
| Streamlit boot on Render `PORT=10000` | Listening on `0.0.0.0:10000` | PASS |
| Health endpoint `/_stcore/health` | `HTTP 200 ok` | PASS |
| Application root `/` | `HTTP 200` | PASS |
| Container logs (`docker logs`) | Zero tracebacks / zero runtime errors | PASS |
| OpenCASCADE / CadQuery / Trimesh imports | Clean import inside Linux container | PASS |
| 6 CAD templates + STL mesh extraction | All 6 valid (`280`–`2016` vertices) | PASS |
| STEP / STL / DXF / PDF / PNG / ZIP exports | All 6 generated and verified (`21,155`–`185,565` bytes) | PASS |
| `python -m core.health` (`CADGEN_ENV=production` + `.env`) | `status=ok`, `supabase_configured=true`, `gemini_configured=true`, `production_config_valid=true` (exit `0`) | PASS |
| `python -m core.health` (no env vars) | `status=degraded`, `production_config_valid=false` (exit `1`) | PASS |

---

## 3. Live Render Public URL Verification — **NOT TESTED**

The public Render Web Service has not yet been created in the user's Render account. The following Phase 6 live tests remain **NOT TESTED** until the service URL is live:

| Phase 6 Live Check | Status |
|---|---|
| Public Render HTTPS URL availability (`https://<service>.onrender.com`) | NOT TESTED |
| Live user registration, email verification & login on Render URL | NOT TESTED |
| Protected workspace route enforcement on Render URL | NOT TESTED |
| Live AI Text-to-CAD, 3D Viewer & 2D Drawings on Render URL | NOT TESTED |
| Live STEP, STL, DXF, PDF, PNG & ZIP downloads from Render URL | NOT TESTED |
| Live Supabase PostgreSQL CRUD + private `cadgen-artifacts` Storage via Render | NOT TESTED |
| Live desktop & mobile viewport browser checks on Render URL | NOT TESTED |
| Live Render service logs inspection | NOT TESTED |

---

## 4. Remaining Cloud Prerequisites

1. **Render Web Service Creation & Secrets Entry:** Connect `https://github.com/darshanpm33/CAD-GEN-AI` (`main`) in Render Dashboard and configure `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `GEMINI_API_KEY`, and `CADGEN_APP_URL`.
2. **Supabase Redirect URLs:** Add the live Render URL to **Supabase → Authentication → URL Configuration**.
3. **Live Two-User PostgreSQL RLS & Storage Verification:** Populate `TEST_USER_A_EMAIL`, `TEST_USER_A_PASSWORD`, `TEST_USER_B_EMAIL`, and `TEST_USER_B_PASSWORD` locally in `.env` and run `.\.venv\Scripts\python.exe scripts\verify_live_supabase_rls.py` to test two-user cross-account isolation against live Supabase PostgreSQL and private Storage.
