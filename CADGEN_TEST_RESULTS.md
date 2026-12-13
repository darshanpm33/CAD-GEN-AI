# CADGEN AI — Complete Test & Performance Results

**Date:** 2026-12-13  
**Environment:** Windows, Python `3.11.15` (`.venv`), `cadquery==2.8.0`, `streamlit==1.68.0`, `supabase==2.34.1`, `pytest==9.2.0`, `playwright==1.66.0`

---

## 1. Pytest Verification (`.\.venv\Scripts\pytest.exe -v`)

**Result:** **32 / 32 PASSED** (`0` failed, `0` skipped) in `45.59s`.

| Test Module | Count | Type / Distinction | Status |
|---|---:|---|---|
| `tests/test_cadgen.py` | 14 | Deterministic unit/CadQuery/HLR/export/revision tests + 1 mocked Gemini fallback + **1 live Gemini API test (`test_live_gemini_strict_no_guess_when_key_present`)** | **14 / 14 PASSED** |
| `tests/test_accuracy_and_features.py` | 3 | Inches/radius/spatial extraction, chamfer/blind-hole/slot B-Rep accuracy, self-authored 120-case benchmark suite (`offline`) | **3 / 3 PASSED** |
| `tests/test_auth_and_isolation.py` | 4 | Email/password rules, mocked Supabase Auth contracts, mocked two-user RLS isolation store + fail-closed storage checks, secret redaction & real CadQuery health probe | **4 / 4 PASSED** |
| `tests/test_edge_cases_and_reliability.py` | 5 | Decimal/large/ambiguous/unsupported AI edge cases, negative/zero/impossible geometry rejection, invalid Gemini JSON recovery, corrupt export rejection & path traversal block, 4-thread concurrent CAD + stateless Supabase client check | **5 / 5 PASSED** |
| `tests/test_ui_apptest.py` | 1 | Streamlit `AppTest` 9-page workflow isolated to `tmp_path` SQLite fallback | **1 / 1 PASSED** |
| `tests/test_ui_auth_portal.py` | 2 | Streamlit `AppTest` unauthenticated route block + mocked Auth portal Login → 9-page workspace → Log Out | **2 / 2 PASSED** |
| *Parametrized template breakdown inside `test_cadgen.py`* | *(+3 incl. in 14)* | *All 6 templates (`shaft`, `stepped_shaft`, `rectangular_plate`, `mounting_plate`, `circular_flange`, `l_bracket`)* | *Included in 14 above* |

*(Total collected pytest items reported by runner: `32 passed`.)*

---

## 2. Benchmark & Measured Performance Timings

- **120-Case Self-Authored Benchmark (`benchmarks/run_benchmarks.py --mode offline`):**
  - Extraction (`deterministic_fallback`): `100.0%` template (`120/120`), `100.0%` complete parameters (`99/99`), `100.0%` unit conversions (`mm`/`cm`/`m`/`inch`), `100.0%` missing-dimension no-guess detection (`21/21`). *(Note: Benchmark dataset is self-authored for deterministic regression coverage, not an independent external user study.)*
  - Geometry & Exports: `100.0%` B-Rep validity (`99/99`), `100.0%` bounding-box & analytical volume match, `100.0%` STEP/STL re-import consistency.
- **Measured Single-Part Pipeline Latencies (Circular Flange, 6 holes, `benchmarks/perf_probe`):**
  - Deterministic NL Parse: **`9.2 ms`**
  - OpenCASCADE B-Rep Solid + Trimesh STL Mesh: **`214.4 ms`**
  - OpenCASCADE HLR 2D Drawing + Verified STEP / STL / DXF / PDF / PNG / ZIP Export & Re-Import Audit: **`3,098.9 ms`**

---

## 3. Playwright Browser Verification

- **Live Auth Portal (`http://localhost:8501`, connected to `https://swajimxcjneuouvcmptp.supabase.co`):**
  - Desktop (`1440×950`) & Mobile (`390×844`): `AUTH_DESKTOP_AND_MOBILE_PLAYWRIGHT: PASS`, `scrollW == 390` / `clientW == 390` (zero horizontal overflow), `0` JS errors, `0` sidebar workspace routes exposed unauthenticated (`screenshots/cloud_auth/01_login_gate.png`, `04_mobile_login_gate.png`).
- **9-Page Authenticated/Dev Workspace (`screenshots/cloud_platform/`):** Verified in prior browser run (`Dashboard`, `AI Text-to-CAD`, `3D Model Viewer`, `Engineering Drawing`, `Design Rule Checker`, `Revision Comparison`, `Export Centre`, `My Projects`, `Account Settings`), all 6 format downloads verified non-empty, `0` JS errors.
  - *Note:* In cloud-configured mode, browser E2E testing inside authenticated workspace pages (`My Projects`, `Account Settings`, live cloud exports) awaits confirmed `TEST_USER_A_*` / `TEST_USER_B_*` accounts.
