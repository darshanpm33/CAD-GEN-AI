# CADGEN AI — Full Project Audit Report

**Audit Date:** 2026-12-13  
**Workspace:** `D:\HUMANOVA- CAD`  
**Stack:** Python `3.11.15`, Streamlit `1.68.0`, CadQuery `2.8.0` / OpenCASCADE `7.9.3.1.1`, Trimesh `5.2.5`, ezdxf `1.4.5`, Supabase `2.34.1`, Gemini API (`google-genai==3.9.0`), SQLite

---

## 1. Repository Inventory Audited

- **UI (`app/`):** `main.py`, `components.py`, `styles.py`, `ui/components.py`, `ui/state.py`, `ui/styles.py`, and `pages/` (`auth_portal.py`, `dashboard.py`, `text_to_cad.py`, `viewer_3d.py`, `engineering_drawing.py`, `design_rules.py`, `revision_comparison.py`, `export_centre.py`, `my_projects.py`, `account_settings.py`)
- **Backend (`core/`):** `auth.py`, `cad_engine.py`, `cloud_storage.py`, `drawing.py`, `exporter.py`, `health.py`, `llm_parser.py`, `logging_config.py`, `materials.py`, `rate_limiter.py`, `revisions.py`, `rules.py`, `schemas.py`, `storage.py`, `supabase_client.py`, `templates.py`, `validators.py`
- **Cloud Schema & Tooling:** `supabase/migrations/001_initial_schema.sql`, `scripts/migrate_sqlite_to_supabase.py`, `scripts/verify_live_supabase_rls.py`
- **Benchmarks & Config:** `benchmarks/` (`benchmark_dataset.json`, `build_dataset.py`, `metrics.py`, `run_benchmarks.py`), `config/design_rules.yaml`, `.streamlit/config.toml`, `.env.example`, `requirements.txt`, `Dockerfile`, `DEPLOYMENT.md`, `README.md`
- **Local Data Preservation:** `data/cadgen.db` (`430,080` bytes; backed up to `data/cadgen.db.pre_supabase_live_20261213.bak`)

---

## 2. Bugs Discovered & Fixed During Audit

1. **HTML/XSS Escaping Missing in `unsafe_allow_html=True` Blocks (FIXED):**
   - `app/main.py` rendered `auth_user.full_name`, `auth_user.email`, `proj.name`, and `proj.project_id` raw inside `unsafe_allow_html=True`.
   - `app/pages/dashboard.py` rendered activity `project`, `rev`, `template`, `timestamp`, and `instruction` raw inside `unsafe_allow_html=True`.
   - `app/pages/export_centre.py` rendered `zip_name` raw inside `unsafe_allow_html=True`.
   - **Fix:** Wrapped all dynamic user/DB values with `html.escape(...)`.
2. **Export Subdirectory Path Sanitization Gap (FIXED):**
   - `viewer_3d.py`, `engineering_drawing.py`, `revision_comparison.py`, and `export_centre.py` concatenated `proj.project_id` directly into `get_exports_root() / f"{proj.project_id}_rev..."`.
   - **Fix:** Added `get_revision_export_dir(project_id, revision_number)` in `app/ui/state.py` sanitizing `project_id` to `[A-Za-z0-9_-]` and enforcing strict `.resolve()` containment within `EXPORTS_ROOT`.
3. **Database Connection Error Handling in Dashboard & My Projects (FIXED):**
   - Transient `SupabaseProjectStorage` / network failures in `storage.list_projects()` could propagate unhandled to the Streamlit page renderer.
   - **Fix:** Added clean `try/except` error messages in `app/pages/dashboard.py` and `app/pages/my_projects.py`.
4. **Defensive Supabase URL Normalization (FIXED):**
   - Normalized accidental `/rest/v1` trailing paths inside `core/supabase_client.py` `get_supabase_url()`.
5. **Compatibility Wrappers Retained Intentionally:**
   - `app/styles.py` and `app/components.py` remain thin compatibility re-exports for external imports without duplicating CSS or rendering logic.
   - All Python modules pass `compileall` with zero broken imports.

---

## 3. Remaining Gaps & Deployment Blockers

- **Blocked on Manual Two-User Credentials:** `TEST_USER_A_EMAIL`, `TEST_USER_A_PASSWORD`, `TEST_USER_B_EMAIL`, and `TEST_USER_B_PASSWORD` are not yet set in `.env`, so live confirmed two-user Auth, PostgreSQL RLS, and private `cadgen-artifacts` Storage execution has not yet been completed (see `SUPABASE_LIVE_VERIFICATION_REPORT.md`).
- **Historical SQLite Migration Pending Approval:** 73 existing projects and 96 revisions in `data/cadgen.db` remain locally preserved and have not been migrated to Supabase.
