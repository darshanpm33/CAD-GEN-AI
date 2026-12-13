# CADGEN AI — Transform Natural Language into Intelligent 3D CAD Designs

**CADGEN AI** is a deterministic parametric CAD engineering platform for mechanical engineering students and fabrication workshops:

**Natural Language → Editable Parametric 3D CAD → 2D HLR Engineering Drawing → Design-Rule Checks → Revisions → Verified STEP / STL / DXF / PDF Export**

## Non-Negotiable Engineering Principles
1. **Strict Separation of LLM & Geometry:** Gemini (`GEMINI_API_KEY`) or the deterministic offline parser only outputs structured JSON parameters. All 3D solids are generated deterministically by **CadQuery / OpenCASCADE**.
2. **Never Guess Missing Dimensions:** Missing required dimensions (e.g., `"5 mm keyway"` without depth, length, and offset from shaft end) block generation and display explicit clarification prompts.
3. **Real Validation & Honest Disclaimers:** No fabricated checks, mock data, or fake buttons. All solid validity, rule checks, and export audits run on real geometry and files.
4. **Millimeters Throughout:** All parameters, 3D solids, and 2D drawings use `mm`.
5. **3D-Derived Drawings:** 2D orthographic (Front, Top, Right Side) + Isometric views are projected directly from the 3D solid via OpenCASCADE `HLRBRep_Algo`, with real `ezdxf` `DIMENSION` entities verified against the 3D bounding box.
6. **Safety Disclaimer:** Passing design-rule checks **never** certifies a part as manufacturing-ready.
7. **Revision Confirmation Gate:** Revisions are staged with side-by-side diffs and never overwrite or advance the active revision without explicit user confirmation.

## Architecture & Project Structure
CADGEN AI is a **single-app Python Streamlit application** (`app/` UI layer backed directly by `core/` Python modules — no React or Node.js frontend/server).

```text
d:\HUMANOVA- CAD\
├── .streamlit/
│   └── config.toml          # Light-theme lock & LAN server config (0.0.0.0:8501)
├── app/
│   ├── main.py              # Protected 9-page router, Auth gate & dark-navy sidebar
│   ├── ui/                  # Responsive design system CSS, state & shared widgets
│   └── pages/               # Auth Portal, Dashboard, AI Text-to-CAD, 3D Viewer, Drawing, Rules, Revisions, Export Centre, My Projects, Account Settings
├── benchmarks/
│   ├── benchmark_dataset.json # 120-case deterministic engineering test suite
│   ├── metrics.py           # Strictly separated extraction & geometry metrics
│   └── run_benchmarks.py    # Reproducible benchmark evaluator -> ACCURACY_BENCHMARK_REPORT.md
├── supabase/
│   └── migrations/001_initial_schema.sql # PostgreSQL tables, RLS & private Storage policies
├── scripts/
│   └── migrate_sqlite_to_supabase.py     # Idempotent SQLite -> Supabase migrator
├── config/
│   └── design_rules.yaml    # YAML-configurable engineering design rules
├── core/
│   ├── auth.py              # Supabase Auth, password strength, session JWT verification
│   ├── supabase_client.py   # Stateless per-request Supabase client factory
│   ├── cloud_storage.py     # User-scoped PostgreSQL + private Storage repository
│   ├── logging_config.py    # Secret-redacting rotating logger
│   ├── health.py            # Production health probe (`python -m core.health`)
│   ├── rate_limiter.py      # Sliding-window auth & Gemini throttlers
│   ├── schemas.py           # Pydantic v2 models + spatial & provenance schemas
│   ├── templates.py         # Parametric specs (6 templates + chamfers, slots, blind holes)
│   ├── llm_parser.py        # Gemini strict JSON schema + enhanced offline fallback (mm/cm/m/inch)
│   ├── validators.py        # Completeness, numeric bounds, and geometry checks
│   ├── cad_engine.py        # Deterministic CadQuery solid builders + STL->trimesh extractor
│   ├── drawing.py           # OpenCASCADE HLR -> ezdxf DXF + matplotlib PDF/PNG
│   ├── materials.py         # Handbook material densities & DIN 6885-1 keyway advisories
│   ├── rules.py             # YAML-driven Green/Yellow/Red rule checker
│   ├── revisions.py         # Revision staging, parameter/volume/bbox diffing
│   ├── exporter.py          # STEP, STL, DXF, PDF, PNG, ZIP export + mandatory re-import audit
│   └── storage.py           # Local offline SQLite dev fallback (data/cadgen.db)
├── tests/                   # Pytest unit, integration, auth, isolation & AppTest suites (27 tests)
├── exports/                 # Generated & verified exports
├── data/                    # Local SQLite database
├── .env.example
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Installation & Environment Setup
Tested on **Windows** with **Python 3.11.15** in a `uv` virtual environment (`.venv`). Pinned dependencies are in `requirements.txt`.

```powershell
# 1. Create Python 3.11 virtual environment
uv venv .venv --python 3.11

# 2. Install pinned dependencies (includes cadquery==2.8.0, cadquery-ocp==7.9.3.1.1)
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt

# 3. Verify CadQuery works
.\.venv\Scripts\python.exe -c "import cadquery as cq; b = cq.Workplane('XY').box(10, 20, 5); print(b.val().isValid(), b.val().Volume())"
```
*(If pip wheels for `cadquery` fail on another OS/architecture, use `conda create -n cadgen -c conda-forge python=3.11 cadquery`.)*

## Environment Variables
Copy `.env.example` to `.env`:
```env
CADGEN_ENV=development
CADGEN_APP_URL=http://localhost:8501
SUPABASE_URL=
SUPABASE_ANON_KEY=
SUPABASE_STORAGE_BUCKET=cadgen-artifacts
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
```
- When `SUPABASE_URL` and `SUPABASE_ANON_KEY` are configured (or `CADGEN_ENV=production`), **Supabase Auth** is strictly required on all routes and data persists in Supabase PostgreSQL + Private Storage (`cadgen-artifacts`).
- In local non-production development without Supabase keys, SQLite (`data/cadgen.db`) operates as an offline fallback. See [DEPLOYMENT.md](DEPLOYMENT.md) for production HTTPS & Supabase setup.

## Exact Run Command
`.streamlit/config.toml` binds the server to `0.0.0.0:8501`:
```powershell
.\.venv\Scripts\streamlit.exe run app/main.py
```

## Running Tests & Benchmarks
```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\python.exe benchmarks\run_benchmarks.py --mode offline
.\.venv\Scripts\python.exe -m core.health
```

## Known Limitations (Honest Scope)
- **6 Supported Templates:** `shaft` (with optional keyway), `stepped_shaft` (2-stage with optional keyway), `rectangular_plate`, `mounting_plate`, `circular_flange`, and `l_bracket`. Freeform multi-part assemblies, threads, and gears are not supported.
- **Standard 2D Drawing Views:** Generates Front, Top, Right Side, and Isometric HLR views with overall and primary feature dimensions (`ezdxf` `DIMENSION` entities). Cross-section views, thread callouts, and full GD&T datum frames are not implemented.
- **Advisory Design Rules:** Checks basic geometric proportions and metric drill sizes from `config/design_rules.yaml`. Does not perform FEA, stress, thermal, or tolerance stack-up analysis.
- **Offline Fallback Parser:** Deterministic parser handles standard engineering phrasing (`length`, `diameter`, `width`, `thickness`, `keyway`, `holes`, `leg A/B`, `mm`/`cm`/`m`). Complex conversational phrasing requires `GEMINI_API_KEY`.
