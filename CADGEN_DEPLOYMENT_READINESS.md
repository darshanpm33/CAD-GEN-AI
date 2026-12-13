# CADGEN AI — Production Deployment Readiness Report

**Date:** 2026-12-13  
**Health Check Command:** `.\.venv\Scripts\python.exe -m core.health` (`status: ok`)

---

## 1. Deployment Artifacts Audited

| Artifact | Verification | Notes |
|---|---|---|
| [Dockerfile](Dockerfile) | Reviewed | Non-root user (`cadgen`), OpenGL/OpenCASCADE runtime libs (`libgl1`, `libglu1-mesa`, `libxrender1`, `libxext6`), `CADGEN_ENV=production`, `HEALTHCHECK` on `core.health`, port `8501`. *(Optimization tip: for minimal production container images, `pytest` / `playwright` can optionally be split into `requirements-dev.txt` before container build.)* |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Reviewed | Covers TLS reverse proxy (`/_stcore/stream` WebSockets), Supabase URL/Redirect configuration, rate limiting, PITR backups, and health probes. |
| [.streamlit/config.toml](.streamlit/config.toml) | Verified | `base = "light"`, `showSidebarNavigation = false`, `address = "0.0.0.0"`, `port = 8501`, `headless = true`. |
| [.env.example](.env.example) & [.gitignore](.gitignore) | Verified | `.env.example` contains placeholders only; `.gitignore` excludes `.env`, `.venv/`, `data/`, `exports/`, `logs/`, `*.db`, `*.bak`. |
| GitHub Repository | Verified | Initial complete platform pushed to `https://github.com/darshanpm33/CAD-GEN-AI.git` (`main`, commit `9476925`). |

---

## 2. Deployment Blockers Before Public Release

1. **MANDATORY BLOCKER — Live Two-User RLS & Private Storage Verification:**
   - `scripts/verify_live_supabase_rls.py` must pass against `https://swajimxcjneuouvcmptp.supabase.co` using two confirmed real accounts (`TEST_USER_A_*` / `TEST_USER_B_*`).
2. **Production Environment Flag:**
   - Set `CADGEN_ENV=production` and `CADGEN_APP_URL=https://<your-public-domain>` in your host platform's secret manager (and add `CADGEN_APP_URL/**` under **Supabase Auth → URL Configuration → Redirect URLs**).
3. **Optional Historical SQLite Migration (Awaits Separate Approval):**
   - Run `scripts/migrate_sqlite_to_supabase.py` only when ready to assign the 73 local SQLite projects and 96 revisions to an authenticated owner account.
4. **Recommendation on Container Build:**
   - Verify a clean `docker build` on a Docker host before public launch (Docker daemon not executed locally in this Windows environment audit).
