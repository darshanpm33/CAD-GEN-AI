# CADGEN AI — Complete Test & Verification Results

**Date:** 2026-12-13
**Environment:** Windows, Python `3.11.15` (`.venv`), `cadquery==2.8.0`, `streamlit==1.68.0`, `supabase==2.34.1`, `pytest==9.2.0`, `playwright==1.66.0`

---

## 1. Pytest Suite (`.\.venv\Scripts\pytest.exe -v`)

**Result:** **27 / 27 PASSED** (`0 failed`, `0 skipped`) in `41.78s`.

| Test File | Tests | Scope Verified | Status |
|---|---:|---|---|
| `tests/test_cadgen.py` | 17 | NL extraction, no-guess missing gate, invalid rejection, all 6 B-Rep templates, design rules, HLR drawing parity, STEP/STL/DXF/PDF/PNG/ZIP re-import, DIN 6885, live Gemini (`gemini-3.5-flash-lite`), mocked fallback, E2E workflow | **17 / 17 PASSED** |
| `tests/test_ui_apptest.py` | 1 | Complete interactive workflow across Streamlit UI pages (`tmp_path` isolated) | **1 / 1 PASSED** |
| `tests/test_auth_and_isolation.py` | 4 | Email & strong password rules, signup/duplicate/login/expired-JWT/reset/logout contracts, two-user RLS isolation & production fail-closed storage checks (mocked RLS store), secret redaction & health check | **4 / 4 PASSED** |
| `tests/test_accuracy_and_features.py` | 3 | Inch/cm/m/radius/hole-spacing/slot extraction, chamfer/blind-hole/slot B-Rep accuracy, full 120-case benchmark suite (`100%` pass) | **3 / 3 PASSED** |
| `tests/test_ui_auth_portal.py` | 2 | Unauthenticated access blocked on all 9 routes, register/reset navigation, real Login UI form -> authenticated 9-page workspace -> Log Out | **2 / 2 PASSED** |

---

## 2. 120-Case Accuracy Benchmark (`benchmarks/run_benchmarks.py --mode offline`)

- **Dataset:** `benchmarks/benchmark_dataset.json` (**120 cases**: 20 per template × 6 templates).
- **Extraction Accuracy (`deterministic_fallback`):** Template classification `100.0%` (`120/120`), complete parameter extraction `100.0%`, unit conversion (`mm`/`cm`/`m`/`inch`) `100.0%`, missing-dimension detection `100.0%`.
- **Geometry & Export Accuracy:** OpenCASCADE B-Rep validity `100.0%`, bounding-box tolerance `100.0%` (mean error `0.0` mm), analytical volume tolerance `100.0%`, STEP/STL re-import consistency `100.0%`, E2E success `100.0%`.
- **Live Gemini API Spot Check:** Verified `_parse_with_gemini` directly on incomplete shaft keyway prompt (`parser_mode='gemini'`, `gemini-3.5-flash-lite`, zero guessed dims) and inside `test_live_gemini_strict_no_guess_when_key_present`.

---

## 3. Playwright Chromium Verification (9-Page Workspace + Mobile + Downloads)

**Result:** **9 / 9 Workspace Pages PASS**, `0` JS errors, `0` Streamlit exceptions.

- **Verified Pages (`screenshots/cloud_platform/`):**
  1. `Dashboard` (`01_dashboard.png`)
  2. `AI Text-to-CAD` (`02_ai_text_to_cad.png`)
  3. `3D Model Viewer` (`03_3d_model_viewer.png`)
  4. `Engineering Drawing` (`04_engineering_drawing.png`)
  5. `Design Rule Checker` (`05_design_rule_checker.png`)
  6. `Revision Comparison` (`06_revision_comparison.png`)
  7. `Export Centre` (`07_export_centre.png`)
  8. `My Projects` (`08_my_projects.png`)
  9. `Account Settings` (`09_account_settings.png`)
- **Verified Browser Downloads (Non-Empty):**
  - `cylindrical_shaft_rev01.step` (`21,143 B`), `cylindrical_shaft_rev01.stl` (`27,884 B`), `cylindrical_shaft_rev01_drawing.dxf` (`142,969 B`), `cylindrical_shaft_rev01_drawing.pdf` (`120,270 B`), `cylindrical_shaft_rev01_drawing.png` (`59,498 B`), `cylindrical_shaft_rev01_verified_bundle.zip` (`205,508 B`).
- **Mobile Viewport (`390×844`):** `scrollW: 390, clientW: 390` (zero horizontal overflow; `10_mobile_workspace.png`).

---

## 4. Pending Remote Live Supabase Checks

- Live Supabase Auth user signup/login and remote two-user Postgres RLS / Storage bucket execution await user Supabase sign-in + `SUPABASE_URL` / `SUPABASE_ANON_KEY` configuration in `.env`.
