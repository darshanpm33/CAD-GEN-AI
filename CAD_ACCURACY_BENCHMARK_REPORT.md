# CADGEN AI — CAD Accuracy Benchmark Report

## 1. Benchmark Architecture & Honesty Rules
- Compositional benchmark suite: `benchmarks/feature_benchmark_dataset.json` + runner `benchmarks/run_feature_benchmarks.py` (**106 cases**).
- Legacy 6-template Text-to-CAD benchmark: `benchmarks/benchmark_dataset.json` + `benchmarks/run_benchmarks.py` (**120 cases**, verified via `tests/test_accuracy_and_features.py::test_benchmark_120_cases_reproducible_accuracy`).
- Structured LLM evaluation/prompt dataset: `benchmarks/gemini_prompt_dataset.json` (**10 canonical examples** for prompt validation and future supervised tuning format compatibility).
- **Strict Separation:** Deterministic geometry execution, offline rule/regex extraction, and live Gemini API tests are measured separately. No metrics are fabricated or extrapolated.

---

## 2. Observed 106-Case Feature Benchmark Results
Executed via `.\.venv\Scripts\python.exe benchmarks/run_feature_benchmarks.py` and re-verified inside Linux `--memory=512m` Docker:

| Category | Passed | Total | Pass Rate |
|---|---:|---:|---:|
| Basic Primitives (`cube`, `box`, `cylinder`, `cone`, `sphere`, hex/tri prisms) | 24 | 24 | 100.0% |
| Invalid & Missing Dimension Gate (`0 mm cube`, negative dims, `R18` on `30 mm` cube, wall violation) | 6 | 6 | 100.0% |
| Advanced Ops (`revolved_profile`, `loft`, `sweep`, `groove`, `rib`, `shell`) | 7 | 7 | 100.0% |
| Simplified Mechanical Components (`nut`, `bolt`, `washer`, `bush`, `spacer`, `bearing_simplified`, `pulley`, `gear_simplified`, `coupling`, `housing`, `enclosure`) | 16 | 16 | 100.0% |
| Holes & Cuts (`through_hole`, `blind_hole`, `counterbore`, `countersink`, `tapped_hole_callout`, `circular_pocket`, `rectangular_pocket`, `slot`, `keyway`, `internal_cavity`, `linear_hole_pattern`, `circular_hole_pattern`) | 21 | 21 | 100.0% |
| Edge & Face Ops (`fillet` all/top/bottom/vertical/ends, `face_fillet`, `chamfer`) | 10 | 10 | 100.0% |
| Boolean & Mirror Ops (`union`, `cut`, `intersect`, `mirror`, multi-feature brackets) | 6 | 6 | 100.0% |
| Single-Turn Conversational NLP (cubes, plates, shafts, clarified missing dims, unsupported organic rejection) | 12 | 12 | 100.0% |
| Multi-Turn Conversational Sequences (including 5-step cube->fillet->hole->pocket->height resize) | 4 | 4 | 100.0% |
| **TOTAL** | **106** | **106** | **100.0%** |

- **Mean Bounding-Box Absolute Error:** `0.0 mm`
- **Max Bounding-Box Absolute Error:** `0.0 mm`
- **Mean Case Execution Time:** `100.52 ms`
- **6-Format Export Checks (`STEP`, `STL`, `DXF`, `PDF`, `PNG`, `ZIP`) inside Benchmark:** All flagged export cases (`cube`, `cylinder`, `nut`, `gear_simplified`, multi-turn cube sequence) verified `all_verified=True` and non-zero ZIP archive.

---

## 3. Gemini Structured Prompting vs. Fine-Tuning Evaluation (Phase 10)
- **Current Architecture:** Strict JSON schema (`_GeminiChatActionPayload`) + deterministic CadQuery/OpenCASCADE execution + offline deterministic parser fallback.
- **Why Structured Prompting + Schema Validation Was Kept Without Unnecessary Fine-Tuning:**
  - Zero arbitrary AI Python execution (`eval`/`exec` never used), keeping security boundaries intact.
  - Reliable zero-hallucination fallback when Gemini returns transient `503 UNAVAILABLE` responses.
  - `benchmarks/gemini_prompt_dataset.json` provides clean supervised prompt-response JSON pairs ready for Gemini tuning if custom domain terminology (e.g. foundry callouts) exceeds prompt capacity later.
