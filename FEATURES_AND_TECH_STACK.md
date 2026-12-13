# CADGEN AI — Features & Tech Stack

## Tech Stack
| Layer | Technology | Role |
|---|---|---|
| **3D CAD Kernel** | `cadquery==2.8.0` / `cadquery-ocp==7.9.3.1.1` | Deterministic OpenCASCADE B-Rep solid modeling, STEP/STL export, and `HLRBRep_Algo` 2D projection |
| **LLM Extraction** | `google-genai==3.9.0` (`gemini-3.5-flash-lite` + fallback chain) | Strict Pydantic `response_schema` JSON parameter extraction |
| **Offline Parser** | Custom deterministic regex/rule parser (`core/llm_parser.py`) | Zero-network fallback with unit conversion (`mm`, `cm`, `m`) |
| **2D CAD & Rendering** | `ezdxf==1.4.5` + `matplotlib==3.11.2` | DXF creation (`DIMENSION` entities, `CENTER`/`DASHED` layers, title block) + PDF/PNG rendering |
| **3D Mesh & Viewer** | `trimesh==5.2.5` + `plotly==7.2.0` + `numpy==2.4.6` | STL tessellation validation and interactive `Mesh3d` viewport with camera presets |
| **Rules & Validation** | `pydantic==2.14.4` + `pyyaml==6.0.4` | Completeness/geometry validation and YAML-configurable workshop rules |
| **Web UI & Persistence** | `streamlit==1.68.0` + SQLite (`sqlite3`) | 8-page engineering dashboard and local project/revision history (`data/cadgen.db`) |
| **QA & E2E Testing** | `pytest==9.2.0` + `playwright==1.66.0` (Chromium) | Unit, integration, `AppTest`, and headless browser E2E verification |

## Implemented Features
1. **6 Parametric Templates (all dimensions in `mm`):**
   - `shaft` (cylindrical shaft + optional keyway)
   - `stepped_shaft` (2-stage concentric stepped shaft + optional keyway on Stage 1)
   - `rectangular_plate` (with optional corner fillets)
   - `mounting_plate` (with 2 or 4 symmetric through-holes)
   - `circular_flange` (center bore + equally spaced bolt-circle holes)
   - `l_bracket` (uniform thickness 90° bracket + optional inner fillet & leg holes)
2. **No-Guessing Parameter Gate:** Detects missing required dimensions, displays targeted clarification questions, shows advisory DIN 6885-1 references for shafts, and blocks 3D generation until valid.
3. **3D-Derived 2D Engineering Drawings:** Front, Top, Right Side, and Isometric HLR views, centerlines, `DIMENSION` entities, notes, title block, and automated 3D↔2D dimension parity checks.
4. **Material & Mass Estimation:** Computes estimated part mass (`g` / `kg`) from verified B-Rep solid volume and nominal handbook densities (AISI 1018 Steel, 304 SS, 6061-T6 Aluminum, C360 Brass, Nylon 6/6, ABS).
5. **YAML Design-Rule Checker:** Evaluates Green/Yellow/Red workshop guidelines (`config/design_rules.yaml`) with measured values, thresholds, reasoning, suggested fixes, and a mandatory non-certification disclaimer.
6. **Revision Staging & Diffing:** Natural-language revision parser, parameter/feature/volume/bounding-box deltas, side-by-side 3D previews, and explicit confirmation before saving.
7. **Re-Import Validated Export Centre:** STEP, STL, DXF, PDF, PNG, and `.ZIP` bundle exports—each re-imported and audited before unlocking downloads.
