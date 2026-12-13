# CADGEN AI — Render Deployment Report

**Project:** CADGEN AI  
**Tagline:** Transform Natural Language into Intelligent 3D CAD Designs  
**Repository:** `https://github.com/darshanpm33/CAD-GEN-AI` (branch: `main`)  
**Hosting Target:** Render Web Service (Docker)  
**Overall Deployment Status:** **PARTIAL** — Local Docker build, Render `$PORT` container runtime, security hardening, and all 32 automated tests passed; live Render cloud service creation, secret entry, and public URL verification await user authorization in Render Dashboard.

---

## 1. Deployment Architecture & Render Configuration

Configured in [render.yaml](file:///d:/HUMANOVA-%20CAD/render.yaml) and [Dockerfile](file:///d:/HUMANOVA-%20CAD/Dockerfile):

| Setting | Value | Status |
|---|---|---|
| Service Type | `web` (`cadgen-ai`) | PASS |
| Runtime | `docker` (`./Dockerfile`) | PASS |
| Branch / Auto-Deploy | `main` (`autoDeploy: true`) | PASS |
| Plan | `free` (512 MB RAM, 0.1 CPU, 15-min idle spin-down; no billing card) | PASS |
| Health Check Path | `/_stcore/health` | PASS |
| Dynamic Port Binding | `0.0.0.0:${PORT:-8501}` | PASS |

---

## 2. Environment Variables & Secrets Hygiene

No secrets, passwords, API keys, or `.env` files are stored in Git or the Docker image (`.gitignore` and `.dockerignore` exclude `.env`, `.env.*`, `data/`, `*.db`, `.streamlit/secrets.toml`).

| Variable | Config in `render.yaml` | Secret? | Notes |
|---|---|---|---|
| `CADGEN_ENV` | `production` | No | Enforces Supabase cloud persistence (disables shared SQLite fallback) |
| `SUPABASE_STORAGE_BUCKET` | `cadgen-artifacts` | No | Private Supabase Storage bucket |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | No | Default Gemini model; offline regex parser acts as automatic fallback |
| `CADGEN_LOG_LEVEL` | `INFO` | No | Application logging verbosity |
| `CADGEN_APP_URL` | `sync: false` | No (URL) | Set in Render Dashboard to `https://<service>.onrender.com` |
| `SUPABASE_URL` | `sync: false` | Dashboard entry | `https://swajimxcjneuouvcmptp.supabase.co` |
| `SUPABASE_ANON_KEY` | `sync: false` | **Yes** | Enter Supabase publishable/anon key directly in Render Dashboard (never `service_role`) |
| `GEMINI_API_KEY` | `sync: false` | **Yes** | Enter Gemini API key directly in Render Dashboard |

---

## 3. Data & Security Controls Verified

| Control | Verification | Status |
|---|---|---|
| Production fail-closed without Supabase | Verified via `docker run --rm cadgen-ai:prod python -m core.health` (`production_config_valid: false`, exit `1`) | PASS |
| Supabase `service_role` key never in codebase/frontend | Verified not present in repository or `.env.example` | PASS |
| Existing local SQLite records (`73` projects, `96` revisions) | Preserved untouched in local `data/`, excluded from Git and Docker build context | PASS |
| Private Storage (`cadgen-artifacts`) | Bucket remains private in deployment config and migration | PASS |
| Live two-user PostgreSQL RLS & Storage script | Script `scripts/verify_live_supabase_rls.py` ready; awaiting `TEST_USER_A_*` and `TEST_USER_B_*` in `.env` | NOT TESTED |

---

## 4. Phase Status Summary

| Phase | Description | Status |
|---|---|---|
| Phase 1 | Pre-deployment audit (`.dockerignore`, `$PORT`, Linux deps, env vars) | PASS |
| Phase 2 | Data & security audit (fail-closed production config, secrets excluded) | PASS |
| Phase 3 | Production Docker build (`cadgen-ai:prod`, `835MB`), 512 MB memory cap & Linux CAD/export tests | PASS |
| Phase 4 | Render Web Service configuration (`render.yaml`, `/_stcore/health`, `PORT`) | PASS |
| Phase 5 | Push deployment config to GitHub `main` + Connect Render & enter secrets | PARTIAL (GitHub push ready; Render Dashboard login/secret entry requires user) |
| Phase 6 | Live public URL functional, auth, CAD, export & responsive tests | NOT TESTED (Awaiting Render public URL) |

---

## 5. Manual Steps Required to Go Live on Render

1. Sign in to **Render Dashboard** (`https://dashboard.render.com`) and authorize GitHub access to `https://github.com/darshanpm33/CAD-GEN-AI`.
2. Create either:
   - **New → Blueprint** selecting `darshanpm33/CAD-GEN-AI` (`main`) to auto-read `render.yaml`, or
   - **New → Web Service** using **Docker** runtime pointing to branch `main` and health check path `/_stcore/health`.
3. In Render **Environment**, enter the `sync: false` variables directly (never share keys in chat):
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY` (Publishable / anon key only — do not use `service_role`)
   - `GEMINI_API_KEY`
   - `CADGEN_APP_URL` (set to your assigned `https://<your-service>.onrender.com`)
4. Review settings and click **Apply** (no payment card required on `plan: free`) to start the Docker build.
5. In **Supabase Dashboard → Authentication → URL Configuration**, add your assigned `https://<your-service>.onrender.com` to **Site URL** and **Redirect URLs** so email confirmations and password resets redirect to your live Render app.
6. Share the deployed `https://<your-service>.onrender.com` URL once live to run Phase 6 public URL verification.

---

## 6. Measured Render Free-Tier Limits & Constraints

- **Container Memory Cap Test (`--memory=512m --memory-swap=512m`):**
  - Idle Streamlit server on `PORT=10000`: `78.15 MiB / 512 MiB` (`15.26%`), `/_stcore/health` -> `200 ok`.
  - All 6 CAD templates + STL mesh extraction + full verified circular-flange bundle (`STEP`, `STL`, `DXF`, `PDF`, `PNG`, `ZIP` = `348,887` bytes): exited `0`, `EXPORT_ALL_VERIFIED: True`, Python `ru_maxrss` peak `527.19 MB` (note `ru_maxrss` counts shared `mmap` OpenCASCADE libraries; cgroup kept process within `512 MiB`).
- **Operational Limitations on Render Free (`plan: free`):**
  1. **Tight Memory Headroom (512 MB RAM):** Single-session CAD generation + export passed under 512 MB, but OpenCASCADE (`OCP`), CadQuery, Trimesh, and Matplotlib run close to the 512 MB ceiling when combined with active Streamlit session state or concurrent users; heavy simultaneous HLR/PDF generation may trigger container OOM restarts.
  2. **Cold Starts / Idle Spin-Down:** Render Free spins down after 15 minutes of inactivity (~1-minute cold boot on the next visit).
  3. **0.1 Shared vCPU:** First-time OpenCASCADE/VTK imports and complex B-Rep HLR projections take longer than local multi-core runs.
  4. **Ephemeral Filesystem:** Local files written to `exports/` or `/tmp` reset on spin-down/redeploy; persistent user project records and exported artifacts must use Supabase PostgreSQL + private `cadgen-artifacts` Storage (`CADGEN_ENV=production`).
