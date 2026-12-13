# CADGEN AI — Database Architecture & Migration Report

**Date:** 2026-12-13
**SQLite Source:** `data/cadgen.db` (`425,984` bytes)
**Target:** Supabase PostgreSQL (`supabase/migrations/001_initial_schema.sql`)

---

## 1. Pre-Migration SQLite Audit & Backup

- **Backup Created:** `data/cadgen.db.pre_upgrade_20261213.bak` and `data/cadgen.db.migrate_20261213_205926.bak` (zero existing records altered or deleted).
- **Verified SQLite Inventory:** **73 projects** and **96 revisions** across tables:
  - `projects(project_id TEXT PK, name TEXT, created_at TEXT, updated_at TEXT, current_revision INTEGER)`
  - `revisions(id INTEGER PK, project_id TEXT FK, revision_number INTEGER, timestamp TEXT, payload_json TEXT, UNIQUE(project_id, revision_number))`

---

## 2. Cloud PostgreSQL Schema Design (`001_initial_schema.sql`)

| Table | Purpose | Key Constraints & Indexes |
|---|---|---|
| `public.profiles` | User profile synced via `on_auth_user_created` trigger | `id UUID PK -> auth.users(id) ON DELETE CASCADE` |
| `public.projects` | User-owned CAD projects + latest parameters, material, mass, bbox JSONB | `user_id UUID -> auth.users(id)`, `legacy_project_id TEXT UNIQUE`, indexes `(user_id, updated_at DESC)` and `(user_id, part_type)` |
| `public.project_revisions` | Revision history snapshots with geometry, feature summary, and rule JSONB | `project_id UUID -> projects(id) ON DELETE CASCADE`, `UNIQUE(project_id, revision_number)`, index `(project_id, revision_number ASC)` |
| `public.generation_history` | AI extraction prompt & validation audit trail | `user_id`, optional `project_id ON DELETE SET NULL`, index `(user_id, created_at DESC)` |
| `public.export_history` | Artifact metadata + private storage path (`STEP`, `STL`, `DXF`, `PDF`, `PNG`, `ZIP`) | `project_id`, `revision_id`, `format CHECK`, index `(user_id, created_at DESC)` |

---

## 3. Migration Script Verification

- **Script:** `scripts/migrate_sqlite_to_supabase.py`
- **Dry-Run Executed (`--dry-run`):** Loaded and validated **73 projects** and **96 revisions** without error, preserving `legacy_project_id` for idempotent upsert once authenticated target owner credentials and `SUPABASE_URL`/`SUPABASE_ANON_KEY` are supplied.
- **Local Offline Dev Preservation:** `core/storage.py` (`ProjectStorage`) remains intact with added `search`, `part_type` filtering, `sort_by`, `rename_project`, and `delete_project` methods for offline local development (`CADGEN_ENV=development` without Supabase keys).
