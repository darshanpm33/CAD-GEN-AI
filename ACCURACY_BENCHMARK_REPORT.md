# CADGEN AI — Reproducible Accuracy Benchmark Report

**Dataset:** `benchmarks/benchmark_dataset.json` (**120 engineering test cases** across all 6 templates)
**Evaluator Mode:** `deterministic_fallback` (`deterministic-regex-v2`)

> Extraction accuracy and CAD geometry accuracy are measured and reported strictly separately.

## 1. Natural-Language Extraction Metrics

| Metric | Measured Result | Scope |
|---|---:|---|
| Template Classification Accuracy | **100.00%** (120/120) | All 120 prompts |
| Complete Parameter Extraction Accuracy | **100.00%** (99/99) | Complete prompts (tol ±0.05 mm) |
| Unit Conversion Accuracy (`cm`, `m`, `inch`, `mm`) | **100.00%** (13/13) | Unit-conversion subset |
| Missing-Dimension Detection (No-Guess Gate) | **100.00%** (21/21) | Incomplete prompts |

## 2. Deterministic CAD Geometry & Export Verification Metrics

| Metric | Measured Result | Details |
|---|---:|---|
| OpenCASCADE B-Rep Validity Rate | **100.00%** (99/99) | `shape.isValid() and Volume() > 0` |
| Bounding-Box Tolerance Pass Rate | **100.00%** (99/99) | Mean error `0.0` mm, Max `0.0` mm |
| Analytical Volume Tolerance Pass Rate | **100.00%** (99/99) | Mean rel error `0.0%`, Max `0.0%` |
| STEP + STL Re-Import Consistency | **100.00%** (99/99) | STEP volume delta ≤0.1%, watertight STL |
| End-to-End Pipeline Success Rate | **100.00%** (99/99) | Prompt → Extraction → Solid → STEP/STL |

## 3. Per-Template Breakdown

| Template | Total Cases | Extraction Pass | Valid Targets | Geometry & Export Pass |
|---|---:|---:|---:|---:|
| `shaft` | 20 | 20/20 | 17 | 17/17 |
| `stepped_shaft` | 20 | 20/20 | 17 | 17/17 |
| `rectangular_plate` | 20 | 20/20 | 17 | 17/17 |
| `mounting_plate` | 20 | 20/20 | 17 | 17/17 |
| `circular_flange` | 20 | 20/20 | 15 | 15/15 |
| `l_bracket` | 20 | 20/20 | 16 | 16/16 |

## 4. Failures & Notes

- **0 failures** observed across all 120 benchmark test cases in `deterministic_fallback` mode.

## 5. Comparative Benchmarking Note

- No external third-party CAD AI service predictions were fabricated or included in this report.
- To evaluate live Gemini extraction on the same 120 prompts (rate-limited), run: `python benchmarks/run_benchmarks.py --mode gemini`.
