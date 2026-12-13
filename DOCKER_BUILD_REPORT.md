# CADGEN AI — Docker Build Report

**Project:** CADGEN AI  
**Target Environment:** Render Web Service (`runtime: docker`)  
**Workspace:** `D:\HUMANOVA- CAD`  
**Docker Status:** **PASS**

---

## 1. Docker Image Summary

| Property | Value |
|---|---|
| Image Tag | `cadgen-ai:prod` |
| Image ID | `f8155f048fa7` |
| Image Size | `835MB` |
| Base Image | `python:3.11-slim` |
| Target Platform | `linux/amd64` (Docker Engine `29.10.1`) |
| Container User | Non-root user `cadgen` (`uid 1001`) |
| Build Duration | `6m9s` (exit code `0`) |

---

## 2. Configuration & Dependency Hardening

### Files Created / Updated
- [Dockerfile](file:///d:/HUMANOVA-%20CAD/Dockerfile):
  - Installs Debian Linux OpenCASCADE, VTK, and Matplotlib runtime libraries (`libgl1`, `libglu1-mesa`, `libglib2.0-0`, `libxrender1`, `libxext6`, `libx11-6`, `libsm6`, `libice6`, `libxt6`, `libxi6`, `libexpat1`, `libfontconfig1`, `libfreetype6`).
  - Defaults `CADGEN_ENV=production`.
  - Binds Streamlit dynamically to `0.0.0.0:${PORT:-8501}` for Render compatibility:
    ```dockerfile
    CMD ["sh", "-c", "exec streamlit run app/main.py --server.address=0.0.0.0 --server.port=${PORT:-8501} --server.headless=true --browser.gatherUsageStats=false"]
    ```
  - Configures container `HEALTHCHECK` against `http://127.0.0.1:${PORT:-8501}/_stcore/health`.
- [.dockerignore](file:///d:/HUMANOVA-%20CAD/.dockerignore):
  - Excludes `.env`, `.env.*` (except `.env.example`), `.venv/`, `.git/`, `.gitignore`, `.pytest_cache/`, `__pycache__/`, `data/`, `exports/`, `logs/`, `screenshots/`, `*.db`, `*.bak`, `*.sqlite*`, and `.streamlit/secrets.toml`.
- [requirements.txt](file:///d:/HUMANOVA-%20CAD/requirements.txt):
  - **Build Issue Caught & Fixed:** The initial Linux `docker build` failed with `ResolutionImpossible` because `requirements.txt` contained duplicate pins (`websockets==15.0.1` and stale `websockets==17.4`). Removed the duplicate `websockets==17.4` line (110 pinned packages remaining), after which `docker build -t cadgen-ai:prod .` completed with exit code `0`.

---

## 3. In-Container Verification Results

### A. Python & CAD Library Imports — **PASS**
Executed inside `cadgen-ai:prod`:
- `OCP` (OpenCASCADE), `cadquery`, `trimesh`, `ezdxf`, `matplotlib`, `supabase`, and `streamlit` all imported cleanly with zero missing shared-library errors.

### B. All 6 Parametric CAD Templates & STL Mesh Extraction — **PASS**

| Template | Solid Volume (mm³) | Extracted Mesh Vertices | Status |
|---|---|---|---|
| `shaft` | `30836.9597` | `280` | PASS |
| `stepped_shaft` | `47123.8898` | `504` | PASS |
| `rectangular_plate` | `54571.6815` | `264` | PASS |
| `mounting_plate` | `123730.1993` | `1016` | PASS |
| `circular_flange` | `100303.1994` | `2016` | PASS |
| `l_bracket` | `51892.0797` | `516` | PASS |

### C. All 6 Verified Export Formats Inside Linux Container — **PASS**

| Format | Verification Result | Export Size (bytes) |
|---|---|---|
| STEP | Valid (`True`) | `21155` |
| STL | Valid (`True`) | `27884` |
| DXF | Valid (`True`) | `124405` |
| PDF | Valid (`True`) | `93529` |
| PNG | Valid (`True`) | `73144` |
| ZIP | Packaged cleanly | `185565` |

### D. Render `$PORT` Runtime & Health Checks — **PASS**

1. **Render Port Binding (`PORT=10000`):**
   - Started container: `docker run -d --name cadgen-render-test --env-file .env -e PORT=10000 -p 10000:10000 cadgen-ai:prod`
   - `http://127.0.0.1:10000/_stcore/health` returned `200 ok`.
   - `http://127.0.0.1:10000/` returned `HTTP 200`.
   - Container bound `0.0.0.0:10000` with zero tracebacks or errors in `docker logs`, then test container was removed cleanly.
2. **Production Config Health Check (Valid Env):**
   - Command: `docker run --rm --env-file .env -e CADGEN_ENV=production cadgen-ai:prod python -m core.health`
   - Output: `{"status": "ok", "environment": "production", "cad_engine_ok": true, "supabase_configured": true, "gemini_configured": true, "production_config_valid": true}` (exit code `0`).
3. **Production Fail-Closed Check (Missing Supabase Credentials):**
   - Command: `docker run --rm cadgen-ai:prod python -m core.health`
   - Output: `{"status": "degraded", "environment": "production", "cad_engine_ok": true, "supabase_configured": false, "gemini_configured": false, "production_config_valid": false}` (exit code `1`).

---

## 4. Exact Docker Build & Run Commands

```bash
# Build production image
docker build -t cadgen-ai:prod .

# Run locally simulating Render PORT=10000 and production enforcement
docker run --rm --env-file .env -e CADGEN_ENV=production -e PORT=10000 -p 10000:10000 cadgen-ai:prod

# Run production health check
docker run --rm --env-file .env -e CADGEN_ENV=production cadgen-ai:prod python -m core.health
```
