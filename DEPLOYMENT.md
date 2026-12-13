# CADGEN AI — Production Deployment & Operations Guide

## 1. Architecture Summary
- **Runtime:** Python 3.11 + Streamlit + CadQuery / OpenCASCADE + ezdxf + Trimesh
- **Identity & Auth:** Supabase Auth (JWT verified server-side on every protected workspace route)
- **Cloud Database:** Supabase PostgreSQL with Row Level Security (`supabase/migrations/001_initial_schema.sql`)
- **Artifact Storage:** Private Supabase Storage bucket (`cadgen-artifacts`) scoped by `<auth.uid()>/<project_id>/...`
- **AI Extraction:** Gemini API (`gemini-3.5-flash-lite`) with rate guard + deterministic offline regex fallback

---

## 2. Environment Variables (`.env` / Platform Secrets)

Never commit `.env` or `.streamlit/secrets.toml`. Configure these server-side environment variables:

| Variable | Required In Production | Description |
|---|---|---|
| `CADGEN_ENV` | Yes (`production`) | Disables local SQLite fallback; fails closed if Supabase is missing |
| `CADGEN_APP_URL` | Yes | Public HTTPS URL for email verification & password reset redirects |
| `SUPABASE_URL` | Yes | Supabase project URL (`https://<ref>.supabase.co`) |
| `SUPABASE_ANON_KEY` | Yes | Supabase publishable/anon key (**never** expose `service_role` in frontend) |
| `SUPABASE_STORAGE_BUCKET` | Optional | Defaults to `cadgen-artifacts` |
| `GEMINI_API_KEY` | Recommended | Enables Gemini strict JSON extraction (offline fallback active if down) |
| `GEMINI_MODEL` | Optional | Defaults to `gemini-3.5-flash-lite` |
| `CADGEN_LOG_LEVEL` | Optional | `INFO` / `WARNING` / `ERROR` (logs written with automatic secret redaction) |

---

## 3. Supabase Setup Checklist
1. Create a Supabase project (HTTPS enabled by default).
2. Run [`supabase/migrations/001_initial_schema.sql`](supabase/migrations/001_initial_schema.sql) in the Supabase **SQL Editor** (creates `profiles`, `projects`, `project_revisions`, `generation_history`, `export_history`, RLS policies, and the private `cadgen-artifacts` storage bucket).
3. In **Authentication → URL Configuration**:
   - Set **Site URL** to `CADGEN_APP_URL` (`https://your-domain.com`).
   - Add `CADGEN_APP_URL/**` to **Redirect URLs**.
   - Enable **Confirm email** for production multi-user signups.
4. Preserve & import existing local SQLite projects (optional):
   ```bash
   python scripts/migrate_sqlite_to_supabase.py --email <owner-email> --password <password>
   ```

---

## 4. HTTPS Reverse Proxy & WebSockets
Streamlit requires WebSocket upgrades over HTTPS (`/_stcore/stream`):
- Terminate TLS (Let's Encrypt / Cloudflare / cloud load balancer) in front of container port `8501`.
- Forward `Upgrade` and `Connection: upgrade` headers and enable sticky sessions when running multiple replicas.

---

## 5. Rate Limiting, Quotas & Backups
- **Auth Rate Guard:** `core/rate_limiter.py` limits login (`8/120s`), registration (`5/300s`), and password reset (`4/300s`) per email.
- **Gemini Usage Guard:** `GEMINI_RATE_LIMITER` enforces `40 req/60s` per app instance; set daily spend/quota alerts in Google AI Studio.
- **Backups:** Enable Supabase Point-in-Time Recovery (PITR) / daily `pg_dump` backups; local SQLite backups are timestamped under `data/*.bak` before migrations.
- **Health Check:** Run `python -m core.health` or Docker `HEALTHCHECK` (verifies CadQuery B-Rep kernel + production config).
