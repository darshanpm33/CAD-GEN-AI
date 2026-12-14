# CADGEN AI — Engineering Upgrade Report (Modules 1–7 / Phases 1–10)

## 1. Root Causes Reproduced & Resolved

1. **2D Sketch Uncalibrated Image Error (`"Image pixel dimensions are uncalibrated..."`):**
   - `core/sketch_analyzer.py:analyze_image_bytes` left `detected_dimensions=[]`, performed no pixel-span reporting, lacked two-point pixel distance calculation, and emitted an unclear blocking warning without an interactive calibration interface on `app/pages/converter_2d_to_3d.py`.
   - Single-sheet multi-view drawings did not distinguish supplementary isometric quadrants from driving orthographic projections (`top`/`front`/`side`).
2. **AI Assistant Complex Design Gaps:**
   - Missing deterministic/structured support for C-shaped profiles (`c_channel`), multi-stage (3+ diameters) stepped shafts, ISO M-size nuts with internal concentric pitch rings, and rectangular housings with partitioned internal cavities (`cavity_count >= 1`).
   - `Case B` keyword matching in `core/chatbot_agent.py` matched `"housing"` before the internal-cavity housing branch, silently dropping cavities and generating a solid rectangular block (`630,000 mm³`).
   - Blind-hole conflicts (`depth >= height`) lacked structured constraint identification + non-mutating fix guidance.
3. **Gemini API Reliability:**
   - Call sites (`core/llm_parser.py`, `core/chatbot_agent.py`, `core/multiview_reconstructor.py`) duplicated inline retry loops that broke immediately on transient `503 UNAVAILABLE` / `429` errors, lacked exponential backoff + jitter + `Retry-After` handling, lacked error categorization, and had no telemetry logging (`model_name`, `duration_ms`, `retry_count`, `token_usage`).
4. **Complex & Large Model Execution & Accuracy Validation:**
   - `core/cad_engine.py` lacked asynchronous progressive job execution, cooperative cancellation, pre-flight complexity caps, and configurable `dim_tolerance_mm` audit reporting. In addition, `bush` (`1.32x` collar flange), `L_BRACKET`, and additive envelope features (`mirror`, `rib`) initially triggered false bounding-box mismatches in `_compute_requested_vs_actual`.

---

## 2. Files Modified & Created

- **Modified:**
  - `core/sketch_schemas.py`, `core/sketch_analyzer.py`, `core/multiview_reconstructor.py` — Two-point pixel calibration (`mm_per_px = known_mm / pixel_dist`), annotation auto-calibration, `c_profile` detection, original pixel resolution/span metadata, multi-view vs isometric supplementary disclosure.
  - `app/pages/converter_2d_to_3d.py` — Interactive **Scale & Two-Point Drawing Calibration** UI (Reference Span, Hover Pixel Coordinate Chart + Two-Point Calculator, Manual `mm/px` Scale, session scale reuse).
  - `core/custom_cad_schemas.py`, `core/feature_registry.py`, `core/custom_cad_engine.py`, `core/validators.py` — Added `c_channel`, multi-compartment `internal_cavity` (`cavity_count`), and optional simplified `pitch_grooves` bands on `nut`.
  - `core/chatbot_agent.py`, `core/llm_parser.py` — Wired `core/gemini_gateway.py`, fixed `"housing"` vs cavity shadowing, added 3+ stage stepped shafts, C-channels, threaded M-size nuts (clarifying when size omitted), `"holes of diameter"` phrase matching, and `_explain_geometry_conflict_diagnostic`.
  - `core/cad_engine.py` — Configurable `dim_tolerance_mm` requested-vs-actual validation and accurate envelope mapping (`bush`, `L_BRACKET`, `mirror`, `rib`).
- **Created:**
  - `core/gemini_gateway.py` — Centralized Gemini structured gateway (error classification, exponential backoff + jitter + `Retry-After`, fallback model chain, secret-safe telemetry ring buffer).
  - `core/cad_jobs.py` — Thread-safe `CADJobManager` (`queued -> validating -> building_base -> applying_features -> validating_brep -> meshing -> completed/failed/cancelled`), real step-weighted progress, cancellation tokens, and Render 512 MB complexity guard.
  - `benchmarks/build_real_world_dataset.py`, `benchmarks/real_world_benchmark_dataset.json`, `benchmarks/run_real_world_benchmarks.py` — 100-case real-world benchmark across all 6 Module 6 categories.
  - `tests/test_engineering_upgrade.py` — Automated verification suite for Modules 1–6 (including UI `AppTest`).

---

## 3. Verification & Benchmark Results

### A. Before-and-After Real-World 100-Case Benchmark (`benchmarks/run_real_world_benchmarks.py`)
| Metric | Initial Run (Before Fixes) | Final Run (After Fixes) |
|---|---:|---:|
| Total Cases (`simple_20`, `intermediate_20`, `complex_20`, `drawings_2d_20`, `multiview_10`, `ambiguous_10`) | 100 | 100 |
| Passed Cases | 93 / 100 (`93.0%`) | **100 / 100 (`100.0%`)** |
| Complex Bucket Failure Rate (`complex_20`) | 10.0% (`2` false/mismatch fails) | **0.0% (`20/20` pass)** |
| Mean Dimensional Error (`mm`) | `1.22286 mm` | **`0.0 mm`** |
| Max Dimensional Error (`mm`) | `47.0 mm` | **`0.0 mm`** |
| Invalid Solid Geometry Rate | `0.0%` | **`0.0%`** |
| Export & Re-Import Verified | `10 / 10` | **`10 / 10`** |
| Average Generation Time (`ms`) | `260.11 ms` | **`228.94 ms`** |

### B. Full Pytest Suite (`.\.venv\Scripts\pytest.exe -v -rs`)
- **Total Executed:** 66 tests across 10 modules (`tests/test_2d_to_3d.py`, `tests/test_accuracy_and_features.py`, `tests/test_auth_and_isolation.py`, `tests/test_cadgen.py`, `tests/test_chatbot.py`, `tests/test_edge_cases_and_reliability.py`, `tests/test_engineering_upgrade.py`, `tests/test_feature_engine_and_registry.py`, `tests/test_ui_apptest.py`, `tests/test_ui_auth_portal.py`).
- **Result:** **63 passed, 0 failed, 3 skipped** (`137.66s`).
  - *Skips explanation:* `test_live_gemini_strict_no_guess_when_key_present`, `test_live_gemini_chatbot_integration`, and `test_live_gemini_chat_feature_extraction_integration` skipped only because upstream live Gemini returned transient `504 DEADLINE_EXCEEDED` / high-demand unavailability; deterministic offline fallback verified valid CAD generation cleanly in all 3.

### C. Production 512 MiB Linux Docker Verification (`cadgen-ai:prod`)
- `docker run --rm --memory=512m --memory-swap=512m cadgen-ai:prod` executed the full **100-case real-world benchmark** (`100/100` pass, `10/10` exports verified) plus async `CADJobManager` C-channel generation (`85,600.0 mm³`) with zero OOM kills (`DOCKER_UPGRADE_VERIFIED 100 10 85600.0`).

---

## 4. Remaining Limitations & Configuration Notes
1. **Simplified Fastener & Mechanical Geometry:** Internal threads on nuts (`nut` w/ `pitch_grooves`) and tapped hole callouts (`tapped_hole_callout`) generate concentric simplified pitch rings / pilot bores rather than true swept helical screw threads (kept intentionally for fast OpenCASCADE B-Rep robustness under Render Free `512 MiB` RAM).
2. **Optional Environment Tuning Variables (Defaults Provided):**
   - `CADGEN_GEMINI_TIMEOUT_MS` (default `12000`)
   - `CADGEN_GEMINI_MAX_RETRIES` (default `2`)
   - `CADGEN_MAX_COMPLEXITY_SCORE` (default `200`)
   - `GEMINI_MODEL` (optional override; fallback chain handles `gemini-2.5-flash`, `gemini-2.5-flash-lite`, `gemini-2.0-flash`, `gemini-3.5-flash-lite`, `gemini-3.5-flash`).
3. **Deployment Readiness:** Ready for Render Free Docker deployment (`cadgen-ai:prod` verified inside `--memory=512m`); existing Supabase Auth/RLS, SQLite fallback, 6 predefined templates, and 6 verified export formats remain completely preserved.
