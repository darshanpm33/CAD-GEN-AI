# CADGEN AI — Complete Post-Deployment Audit, Testing & Optimization Report

**Project:** CADGEN AI — *Transform Natural Language into Intelligent 3D CAD Designs*  
**Workspace:** `D:\HUMANOVA- CAD`  
**GitHub Repository:** `https://github.com/darshanpm33/CAD-GEN-AI` (`main`)  
**Production URL:** `https://cadgen-ai.onrender.com`  
**Supabase Project:** `https://swajimxcjneuouvcmptp.supabase.co`  

---

## Status Legend
- **PASS** — Actually executed and passed cleanly.
- **FAIL** — Executed and failed.
- **NOT VERIFIED** — Could not be executed without user interaction/credentials/approval.
- **WARNING** — Functional with documented technical constraints or operational headroom risks.

---

## 1. Executive Summary

| Domain | Status | Key Evidence |
|---|---|---|
| GitHub & Codebase Audit | **PASS** | `main` synced at `2cebc91` before audit fixes; all 6 new 2D-to-3D modules audited and hardened |
| Render Live Endpoint & Health | **PASS** | `https://cadgen-ai.onrender.com/_stcore/health` HTTP `200 ok`; homepage HTTP `200`, `0` console/asset errors |
| Render Dashboard Config Inspection | **WARNING** | Verified Free Docker (`dep-dcfed35g1s2s73abbn60`) earlier; post-`2cebc91` Render Dashboard UI check blocked when Chrome DevTools MCP timed out (`Allow remote debugging?`) |
| Supabase Auth Config & Login Flow | **WARNING** | Local + Linux Docker auth probes return `Invalid login credentials` (valid key); previous Render `Invalid API key` was caused by missing `sb` prefix (`_publishable_...`), later resolved for signup; live authenticated post-`2cebc91` workspace click-through awaiting user sign-in |
| Existing Text-to-CAD Regression | **PASS** | All 6 original templates tested across host `pytest` (`40/40`) and Linux Docker (`0.39 s`) |
| Sketch-to-3D (Mode A) | **PASS** | DXF, OpenCV PNG, PyMuPDF PDF, L-profile, holes, blind holes, multi-profile union, open/spline rejections passed |
| Engineering Drawing-to-3D (Mode B) | **PASS** | Orthographic region clustering, multi-view `circular_flange` reconstruction, missing-dim gates passed |
| Streamlit UI & Responsiveness | **PASS** | AppTest (`test_ui_apptest.py`, `test_ui_auth_portal.py`, `test_2d_to_3d.py`) + Playwright live Render (`MOBILE_OVERFLOW=False`) |
| Export Verification (All 6 Formats) | **PASS** | Re-import/header validated STEP, STL, DXF, PDF, PNG, ZIP passed for Text-to-CAD & 2D-to-3D |
| Supabase Cloud RLS & Storage | **NOT VERIFIED** | Mocked/AppTest checks pass (`PASS`); live two-user RLS (`scripts/verify_live_supabase_rls.py`) **NOT VERIFIED** (`TEST_USER_A_*` / `TEST_USER_B_*` unset in `.env`) |
| SQLite Offline Fallback | **PASS** | Tested with `SKETCH_2D` + Text-to-CAD in isolated `tmp_path` DB; original 73 projects / 96 revisions untouched |
| Docker Optimization | **PASS** | `cadgen-ai:prod` reduced from **`4.15 GB`** (`34m 20s` build) to **`3.52 GB`** (`18m 33s` build, `3.45 s` startup) |
| Memory & Performance (512 MB Limit) | **WARNING** | Standalone 9-workload + concurrent benchmark passed (`oom=0`, `oom_kill=0`, `cgroup_peak=410.1 MiB / 512 MiB`, `anon=388.5 MiB`), leaving tight headroom alongside Streamlit (`69.63 MiB` idle) |
| Security Audit | **PASS** | Upload magic bytes, 10 MB cap, `SPLINE` / path-traversal / exception sanitization, concurrency semaphore, secret exclusion verified |
| Automated Pytest Suite | **PASS** | **`40 passed, 2 warnings in 73.79s`** (`.\.venv\Scripts\pytest.exe -v`, zero skipped, zero failed) |

---

## 2. GitHub Audit — **PASS**

- Verified repository `origin https://github.com/darshanpm33/CAD-GEN-AI.git` on branch `main`.
- Pre-audit `HEAD` matched remote `main` cleanly at `2cebc91a1dcb2d138b4b2b004e7a1d109f757081` (`CONVERTER_2D_TO_3D_REPORT.md` + all 2D-to-3D modules committed cleanly; zero `.env` or SQLite DB files committed).
- Audited new modules: [core/sketch_schemas.py](file:///d:/HUMANOVA-%20CAD/core/sketch_schemas.py), [core/sketch_analyzer.py](file:///d:/HUMANOVA-%20CAD/core/sketch_analyzer.py), [core/multiview_reconstructor.py](file:///d:/HUMANOVA-%20CAD/core/multiview_reconstructor.py), [core/sketch_cad_builder.py](file:///d:/HUMANOVA-%20CAD/core/sketch_cad_builder.py), [app/pages/converter_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/app/pages/converter_2d_to_3d.py), [tests/test_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/tests/test_2d_to_3d.py).

---

## 3. Render Deployment Status — **PASS (Endpoints) / WARNING (Dashboard Inspection)**

- **Live HTTP Endpoint Verification (`Invoke-WebRequest` & Headless Playwright):**
  - `https://cadgen-ai.onrender.com/_stcore/health` -> **`200 ok`** (**PASS**)
  - `https://cadgen-ai.onrender.com/` -> **`200`** (`LEN=7863` shell -> full hydrated Streamlit Auth portal `Sign In to CADGEN AI`, `0` console errors, `0` failed requests) (**PASS**)
  - First Playwright cold connection timed out at 30s during Render Free cold-wakeup / rollout; once warm, subsequent DOM + interactive Auth navigation completed cleanly in 15–16s (**WARNING**: Render Free ~30–60s cold start).
- **Render Dashboard Verification:**
  - Prior confirmed deployment (`dep-dcfed35g1s2s73abbn60`, commit `b58556e`) ran `plan: free`, `Docker` (`./Dockerfile`), `/_stcore/health`, `autoDeploy: true`, with zero paid services.
  - Re-opening Render Dashboard tabs after commit `2cebc91` via `chrome_devtools` MCP timed out (`list_pages: context deadline exceeded` waiting on Chrome remote debugging prompt) -> **NOT VERIFIED** interactively inside Render Dashboard for `2cebc91`.

---

## 4. Authentication Audit — **WARNING**

- **Root Cause Verification of Previous `Invalid API key`:**
  - Verified both Windows `.venv` and Linux Docker `cadgen-ai:prod` with local `.env` (`create_anon_client().auth.sign_in_with_password(...)`): both returned **`AuthApiError: Invalid login credentials`** (proving local Supabase config & `supabase==2.34.1` work cleanly).
  - Earlier screenshot evidence from Render Environment showed `SUPABASE_ANON_KEY` missing its `sb` prefix (`_publishable_...`) and `CADGEN_ENV=development`. Once fixed in Render, live registration on `https://cadgen-ai.onrender.com/` succeeded (`darshan33pm@gmail.com`, confirmed at `00:13`, Supabase Redirect URL updated to `https://cadgen-ai.onrender.com`).
- **Code Audit Fix Applied ([core/supabase_client.py](file:///d:/HUMANOVA-%20CAD/core/supabase_client.py)):**
  - Normalized accidental surrounding quotes (`"..."` / `'...'`) on `get_supabase_url()` and `get_supabase_anon_key()` while accepting any Supabase key format (`sb_publishable_...` or legacy `eyJ...` JWT) without fixed-prefix assumptions (**PASS**).
- **AppTest & Live Unauthenticated Portal Tests:**
  - `tests/test_ui_auth_portal.py` verified route protection, login, registration, password reset, 10-page sidebar post-auth, and logout (**PASS**).
  - Live Playwright verified `Member Login`, `Create New Account` -> `Register Account`, `Forgot Password?` -> `Send Password Reset Email` on `https://cadgen-ai.onrender.com/` (**PASS**).
  - Live authenticated workspace session on `https://cadgen-ai.onrender.com/` -> **NOT VERIFIED** (awaits user sign-in without sharing passwords).

---

## 5. Existing Text-to-CAD Regression — **PASS**

- Confirmed `TEXT_TO_CAD_TEMPLATES` restricts [app/pages/text_to_cad.py](file:///d:/HUMANOVA-%20CAD/app/pages/text_to_cad.py) and [app/pages/dashboard.py](file:///d:/HUMANOVA-%20CAD/app/pages/dashboard.py) strictly to the original 6 templates (`shaft`, `stepped_shaft`, `rectangular_plate`, `mounting_plate`, `circular_flange`, `l_bracket`), keeping `SKETCH_2D` out of Text-to-CAD extraction.
- All 6 original templates generated valid B-Rep solids inside Linux Docker in **`0.39 s`** (`cadgen-ai:prod`), and all 17 `test_cadgen.py` + 3 `test_accuracy_and_features.py` (incl. 120-case benchmark) tests passed (**PASS**).

---

## 6. Sketch-to-3D Results (Mode A) — **PASS**

Verified across both host `pytest` and optimized Linux Docker (`cadgen-ai:prod`):
- **DXF (`ezdxf`):** `LINE`+`ARC` loop chaining, `CIRCLE`, `LWPOLYLINE`, `POLYLINE`, `$INSUNITS` (`inch -> mm` = `50.8 mm`), reference calibration, rectangle (`40,000.0 mm³`), circle (`23,561.94 mm³`), L-profile (`12,288.0 mm³`), plate with through holes & blind holes, multiple closed profiles (union), edge fillets, top chamfers, open-contour rejection, and explicit `SPLINE` / `ELLIPSE` warning (**PASS**).
- **Raster Images (`cv2` headless PNG/JPG):** Polarity-aware Otsu thresholding, `RETR_CCOMP` outer+hole hierarchy, calibrated solid generation (`167,388.5 mm³` for `1600×1200` test in `0.18 s`), uncalibrated pixel-scale gate (`scale_calibration` flagged & CAD blocked), fake magic-header rejection (**PASS**).
- **PDF (`pymupdf`):** Vector rectangle/path extraction + text dimension parsing + raster fallback (`240,000.0 mm³` in `0.28 s`) (**PASS**).

---

## 7. Engineering Drawing-to-3D Results (Mode B) — **PASS**

- Verified orthographic view clustering (`detect_drawing_views_from_preview`), separate Front + Top DXF cross-view reconstruction onto `circular_flange` (`valid=True`, `dx=110.0 mm`, `thickness=12.0 mm` in `0.38 s` inside Docker), Gemini Vision schema + deterministic offline fallback, missing-dimension flagging, and explicit warnings when views are ambiguous (**PASS**).

---

## 8. UI Audit — **PASS**

- Fixed stale Streamlit widget state bug in [app/pages/converter_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/app/pages/converter_2d_to_3d.py) (`_reset_conv_correction_widgets()`) so prior drawing calibration/extrusion inputs never bleed into a newly analysed file.
- Verified AppTest E2E navigation across all 10 workspace pages (`test_ui_apptest.py`, `test_ui_auth_portal.py`, `test_2d_to_3d.py`) (**PASS**).
- Verified live Render responsive viewport (`1440×900` desktop, `390×844` mobile -> `MOBILE_OVERFLOW=False`, `CONSOLE_ERRS=0`, `FAILS=0`) (**PASS**).

---

## 9. Export Verification (STEP, STL, DXF, PDF, PNG, ZIP) — **PASS**

- Re-import/header validated every format via `export_all_verified`:
  - Text-to-CAD (`rectangular_plate` w/ slot, `mounting_plate`, `shaft`): **PASS** (`tests/test_cadgen.py`, `tests/test_edge_cases_and_reliability.py`, `tests/test_ui_apptest.py`).
  - 2D-to-3D (`test_15_16_step_stl_dxf_pdf_png_zip_exports`): **PASS** (`all_verified=True`, `all_dimensions_match=True`).
  - Linux container 24-hole DXF 6-export bundle (`task-1901`): **`4.45 s`**, `zip=498,806 bytes`, `all_verified=True`, `all_dimensions_match=True` (**PASS**).

---

## 10. Supabase Audit — **NOT VERIFIED (Live Two-User RLS) / PASS (Contracts & AppTest)**

- **Verified by Code Inspection & Mocked/Contract Tests:** `SupabaseProjectStorage` queries filter by `user_id`, private bucket storage paths enforce `<user_id>/<project_id>/revXX/...`, signed URL generation validates `<user_id>/` prefix, `record_generation_history` wired in [app/pages/converter_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/app/pages/converter_2d_to_3d.py), and `tests/test_auth_and_isolation.py` passes (**PASS**).
- **Live Two-User PostgreSQL RLS & Private Storage (`scripts/verify_live_supabase_rls.py`):** **NOT VERIFIED** because `TEST_USER_A_EMAIL`, `TEST_USER_A_PASSWORD`, `TEST_USER_B_EMAIL`, and `TEST_USER_B_PASSWORD` are unset in local `.env`.

---

## 11. SQLite Fallback Audit — **PASS**

- Tested isolated SQLite `ProjectStorage` create/get/revision round-trip for both original templates and `TemplateType.SKETCH_2D` (`tmp_path` isolation) (**PASS**).
- `resolve_storage_backend` continues failing closed in `CADGEN_ENV=production` without Supabase, and all existing `data/` local SQLite records remain completely untouched (**PASS**).

---

## 12. Docker Optimization — **PASS**

Audited why `cadgen-ai:prod` reached `4.15 GB` (`2.85 GB` `pip install` layer):
- **Cannot Remove Safely:** `cadquery==2.8.0` directly references `vtk`/`vtkmodules` (`639 MB`), `casadi` (`277 MB`), `llvmlite` (`173 MB`) + `numba` (`35 MB`), `cadquery-ocp` (`265 MB`), `opencv-python-headless` (`173 MB`), `pymupdf` (`65 MB`), `pyarrow` (`170 MB`). Keeping them preserves 100% CAD + export compatibility.
- **Safe Production Optimizations Applied:**
  1. Created [requirements-prod.txt](file:///d:/HUMANOVA-%20CAD/requirements-prod.txt) (`108` runtime packages, excluding dev-only `playwright==1.66.0`, `pytest==9.2.0`, `iniconfig==2.3.1`, `pluggy==1.7.0`).
  2. Updated [Dockerfile](file:///d:/HUMANOVA-%20CAD/Dockerfile) with `pip install --no-cache-dir --no-compile --default-timeout=300 --retries 10 -r requirements-prod.txt` (eliminates `207.0 MB` `.pyc` files) plus pruning `site-packages/*/tests`, `test`, and `*.pyi` stubs (`~70 MB`).
- **Before vs After Measurements:**

| Metric | Before (`e24c3ce92d94`) | After (`837a94e43ecc`) | Delta |
|---|---|---|---|
| Docker Image Size | `4.15 GB` | **`3.52 GB`** | **-0.63 GB (-15.2%)** |
| Docker Build Time | `34m 20s` | **`18m 33s`** | **-46% build time** |
| Container Startup Time (`/_stcore/health` 200) | ~5–6 s | **`3.45 s`** | Healthy |
| Idle Streamlit Memory (`PORT=10000`) | `70.49 MiB / 512 MiB` | **`69.63 MiB / 512 MiB`** | `13.60%` |

---

## 13. Memory & Performance Audit (512 MB Limit) — **WARNING**

Investigated why `ru_maxrss` reported `672–753 MiB` inside `--memory=512m` without failing: `ru_maxrss` counts shared `mmap` read-only C++ library text mappings across processes/libraries, whereas Linux kernel cgroup v2 `memory.stat` (`anon`) + `memory.peak` tracks true container memory quota (`512.0 MiB` = `536,870,912 bytes`).

Measured inside `cadgen-ai:prod` (`837a94e43ecc`) under `--memory=512m --memory-swap=512m`:

| Stage / Workload | Elapsed | Cgroup `anon` | Cgroup `peak` | `ru_maxrss` | `oom` / `oom_kill` |
|---|---|---|---|---|---|
| `0_idle` Python | — | `133.2 MiB` | `150.5 MiB` | `172.0 MiB` | `0 / 0` |
| `1_imports` (all CAD+CV+PDF libs) | — | `268.0 MiB` | `287.7 MiB` | `602.0 MiB` | `0 / 0` |
| `2_text2cad_6` (all 6 templates) | `0.39 s` | `293.6 MiB` | `312.9 MiB` | `638.3 MiB` | `0 / 0` |
| `3_small_dxf` (80×50×10) | `0.22 s` | `294.2 MiB` | `313.4 MiB` | `641.2 MiB` | `0 / 0` |
| `4_large_dxf` (24-hole 300×200 plate) | `0.85 s` | `320.2 MiB` | `355.4 MiB` | `683.4 MiB` | `0 / 0` |
| `5_png` (`1600×1200` OpenCV) | `0.18 s` | `325.4 MiB` | `360.8 MiB` | `693.4 MiB` | `0 / 0` |
| `6_pdf` (PyMuPDF vector sheet) | `0.28 s` | `339.1 MiB` | `369.1 MiB` | `697.9 MiB` | `0 / 0` |
| `7_multiview` (Circular Flange Mode B) | `0.38 s` | `337.2 MiB` | `369.1 MiB` | `697.9 MiB` | `0 / 0` |
| `8_full_exports` (24-hole 6 formats) | `4.45 s` | `375.9 MiB` | `398.7 MiB` | `740.3 MiB` | `0 / 0` |
| `9_repeat5_conc3` (5x + 3-thread guarded) | `1.56 s` | **`388.5 MiB`** | **`410.1 MiB`** | `753.0 MiB` | `0 / 0` |

- Added `cad_execution_slot(timeout_seconds=45.0)` (`threading.BoundedSemaphore(1)`) in [core/cad_engine.py](file:///d:/HUMANOVA-%20CAD/core/cad_engine.py) & [core/sketch_analyzer.py](file:///d:/HUMANOVA-%20CAD/core/sketch_analyzer.py) so concurrent browser requests queue safely without simultaneous OpenCASCADE memory spikes.
- **WARNING:** Peak standalone `cgroup_peak` (`410.1 MiB`) + idle Streamlit baseline (`69.63 MiB`) leaves tight margin below 512 MiB on Render Free during sustained multi-user traffic.

---

## 14. Security Audit — **PASS**

- Upload validation (`validate_upload_bytes`): enforces `.dxf`/`.png`/`.jpg`/`.jpeg`/`.pdf` extensions, `10 MB` size limit, magic-byte inspection, `MAX_PDF_PAGES=10`, `MAX_IMAGE_SIDE_PX=2000`, `MAX_DXF_ENTITIES=10000`, and `sanitize_upload_filename` (**PASS**).
- Temporary DXF parsing uses `tempfile.TemporaryDirectory` context managers with guaranteed cleanup (**PASS**).
- `_safe_error_text` in [app/pages/converter_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/app/pages/converter_2d_to_3d.py) strips server/Windows filesystem paths from UI error banners (**PASS**).
- Export paths verified traversal-safe via `get_revision_export_dir`; zero `.env` or `service_role` secrets committed or exposed (**PASS**).

---

## 15. Automated Test Results — **PASS (40/40)**

- **Test Count Reconciliation:** Earlier `39/39` existed because 18 logical Stage 7 test cases were grouped into 7 pytest functions (`32 + 7 = 39`). With the newly added `test_19_spline_warning_blind_holes_and_concurrency_guard`, total suite is now **40 tests**.
- **Latest Execution (`.\.venv\Scripts\pytest.exe -v`):**
  - **Collected:** `40`
  - **Passed:** `40`
  - **Failed:** `0`
  - **Skipped:** `0`
  - **Warnings:** `2` (`supabase._sync.client` upstream `DeprecationWarning` on `timeout`/`verify`)
  - **Execution Time:** `73.79 s` (exit code `0`)

---

## 16. Issues Fixed During Audit

1. **Silent DXF `SPLINE`/`ELLIPSE` Handling ([core/sketch_analyzer.py](file:///d:/HUMANOVA-%20CAD/core/sketch_analyzer.py)):** Added explicit unsupported-entity warnings and `MAX_DXF_ENTITIES=10000` DOS cap.
2. **Stale 2D-to-3D Correction Widgets ([app/pages/converter_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/app/pages/converter_2d_to_3d.py)):** Added `_reset_conv_correction_widgets()` when analysing a new drawing so prior depth/calibration values do not carry over.
3. **Missing Cloud `generation_history` + Path Exposure ([app/pages/converter_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/app/pages/converter_2d_to_3d.py)):** Wired `storage.record_generation_history(...)` and `_safe_error_text(exc)` path scrubbing.
4. **Concurrent CAD Memory Protection ([core/cad_engine.py](file:///d:/HUMANOVA-%20CAD/core/cad_engine.py), [core/sketch_analyzer.py](file:///d:/HUMANOVA-%20CAD/core/sketch_analyzer.py)):** Added `cad_execution_slot()` serialization semaphore.
5. **Quote-Pasted Supabase Keys ([core/supabase_client.py](file:///d:/HUMANOVA-%20CAD/core/supabase_client.py)):** Stripped accidental surrounding quotes without assuming fixed key prefixes or lengths.
6. **Docker Production Image Bloat ([requirements-prod.txt](file:///d:/HUMANOVA-%20CAD/requirements-prod.txt), [Dockerfile](file:///d:/HUMANOVA-%20CAD/Dockerfile)):** Removed dev-only Playwright/Pytest + `.pyc` + `site-packages` test dirs/stubs (`4.15 GB -> 3.52 GB`, `-46%` build duration).

---

## 17. Remaining Limitations

1. **Render Free 512 MB RAM & Cold Starts:** Peak cgroup usage (`410.1 MiB` during 9 sequential/concurrent workloads) leaves modest headroom alongside Streamlit on Render Free; idle spin-down after 15 minutes adds a ~30–60s cold boot.
2. **Unsupported DXF Entities:** `SPLINE` and `ELLIPSE` DXF entities are skipped with a user warning; splines should be converted to polylines/arcs beforehand.
3. **Uncalibrated Raster Images:** PNG/JPG/scanned PDF sketches cannot determine physical mm dimensions automatically and block CAD generation until Reference Span (mm) or `mm/px` scale is supplied.
4. **Live Multi-User RLS Execution Pending Credentials:** `scripts/verify_live_supabase_rls.py` requires two confirmed Supabase test accounts (`TEST_USER_A_*`, `TEST_USER_B_*`) in `.env`.

---

## 18. Production Readiness Assessment

**Overall Status:** **B. READY WITH KNOWN LIMITATIONS**

CADGEN AI is functional, hardened, tested (`40/40` pytest, verified `3.52 GB` Linux Docker container under 512 MB limit, live Render endpoints returning `200`, zero JS/console errors), and safe to demonstrate publicly on `https://cadgen-ai.onrender.com` — with documented Render Free memory/cold-start bounds and pending live two-user RLS verification.

### Beginner-Friendly Next Steps for You
1. **Wait ~2–3 minutes** after this push for Render's automatic deploy to finish building the new `3.52 GB` image cleanly.
2. Open **`https://cadgen-ai.onrender.com/`** and log in with `darshan33pm@gmail.com` to try **AI Text-to-CAD** and the new **2D to 3D Converter** page (try the **Sample: Mounting Plate DXF** button!).
3. *(Optional for full security proof)* Add two confirmed test user credentials (`TEST_USER_A_*` and `TEST_USER_B_*`) in `.env` and run `.\.venv\Scripts\python.exe scripts\verify_live_supabase_rls.py` to test cross-user RLS isolation live.
4. *(Optional if demoing under heavy load)* If you hit slowdowns or restarts with many concurrent users on Render Free's 512 MB plan, consider upgrading only when needed or pacing heavy uploads one at a time.
