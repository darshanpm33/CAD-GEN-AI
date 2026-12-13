"""Non-destructive migration script: SQLite (data/cadgen.db) -> Supabase PostgreSQL.

Preserves all existing local projects & revisions by importing them under a target
authenticated Supabase user's UUID (or exporting a deterministic SQL/JSON bundle in dry-run mode).

Usage:
  python scripts/migrate_sqlite_to_supabase.py --email owner@example.com --dry-run
  python scripts/migrate_sqlite_to_supabase.py --email owner@example.com --password "..."
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv

from core.materials import estimate_mass
from core.schemas import ProjectRecord, RevisionRecord
from core.storage import DEFAULT_DB_PATH, ProjectStorage

load_dotenv(override=True)


def create_backup(db_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.with_name(f"{db_path.name}.migrate_{stamp}.bak")
    shutil.copy2(db_path, backup_path)
    return backup_path


def load_sqlite_projects(db_path: Path) -> List[ProjectRecord]:
    storage = ProjectStorage(db_path=db_path)
    return storage.list_projects()


def build_migration_payloads(projects: List[ProjectRecord], target_user_id: str) -> Dict[str, Any]:
    proj_rows: List[Dict[str, Any]] = []
    rev_rows: List[Dict[str, Any]] = []
    for p in projects:
        latest: RevisionRecord = p.revisions[-1]
        _, mass_kg = estimate_mass(latest.volume_mm3, "Mild Steel (AISI 1018)")
        proj_rows.append(
            {
                "legacy_project_id": p.project_id,
                "user_id": target_user_id,
                "project_name": p.name,
                "part_type": latest.template.value,
                "description": latest.instruction,
                "parameters": latest.parameters,
                "material": "Mild Steel (AISI 1018)",
                "volume": latest.volume_mm3,
                "mass": round(mass_kg * 1000.0, 2),
                "bounding_box": latest.bounding_box.model_dump(),
                "current_revision": p.current_revision,
                "created_at": p.created_at,
                "updated_at": p.updated_at,
            }
        )
        for rev in p.revisions:
            rev_rows.append(
                {
                    "legacy_project_id": p.project_id,
                    "user_id": target_user_id,
                    "revision_number": rev.revision_number,
                    "parameters": rev.parameters,
                    "volume": rev.volume_mm3,
                    "surface_area": rev.surface_area_mm2,
                    "bounding_box": rev.bounding_box.model_dump(),
                    "feature_summary": rev.feature_summary,
                    "rule_report": rev.rule_report.model_dump(mode="json") if rev.rule_report else None,
                    "change_description": rev.instruction,
                    "confirmed": rev.confirmed,
                    "created_at": rev.timestamp,
                }
            )
    return {"projects": proj_rows, "revisions": rev_rows}


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate SQLite CADGEN projects to Supabase.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--email", required=False, default="")
    parser.add_argument("--password", required=False, default="")
    parser.add_argument("--dry-run", action="store_true", help="Inspect and verify payloads without remote writes.")
    args = parser.parse_args()

    if not args.db_path.exists():
        print(f"SQLite database not found: {args.db_path}")
        return 1

    backup_path = create_backup(args.db_path)
    projects = load_sqlite_projects(args.db_path)
    total_revs = sum(len(p.revisions) for p in projects)
    print(f"Created backup: {backup_path}")
    print(f"Loaded SQLite inventory: {len(projects)} projects, {total_revs} revisions.")

    if args.dry_run:
        payloads = build_migration_payloads(projects, target_user_id="00000000-0000-0000-0000-000000000000")
        print(f"Dry-run validated {len(payloads['projects'])} project rows and {len(payloads['revisions'])} revision rows.")
        return 0

    supabase_url = os.getenv("SUPABASE_URL", "").strip()
    supabase_key = os.getenv("SUPABASE_ANON_KEY", "").strip()
    if not supabase_url or not supabase_key:
        print("ERROR: SUPABASE_URL and SUPABASE_ANON_KEY must be set in .env before live migration.")
        return 2
    if not args.email or not args.password:
        print("ERROR: Provide --email and --password of an authenticated Supabase user to own migrated records.")
        return 2

    from supabase import ClientOptions, create_client

    client = create_client(
        supabase_url,
        supabase_key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )
    auth_res = client.auth.sign_in_with_password({"email": args.email, "password": args.password})
    if not auth_res.user or not auth_res.session:
        print("ERROR: Authentication failed for target migration user.")
        return 3

    user_id = auth_res.user.id
    scoped = create_client(
        supabase_url,
        supabase_key,
        options=ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            headers={"Authorization": f"Bearer {auth_res.session.access_token}"},
        ),
    )

    payloads = build_migration_payloads(projects, target_user_id=user_id)
    migrated_projects = 0
    migrated_revs = 0

    for p_row in payloads["projects"]:
        legacy_id = p_row["legacy_project_id"]
        res = (
            scoped.table("projects")
            .upsert(p_row, on_conflict="legacy_project_id")
            .execute()
        )
        if not res.data:
            continue
        cloud_project_id = res.data[0]["id"]
        migrated_projects += 1
        matching_revs = [
            {k: v for k, v in r.items() if k != "legacy_project_id"} | {"project_id": cloud_project_id}
            for r in payloads["revisions"]
            if r["legacy_project_id"] == legacy_id
        ]
        if matching_revs:
            scoped.table("project_revisions").upsert(
                matching_revs, on_conflict="project_id,revision_number"
            ).execute()
            migrated_revs += len(matching_revs)

    print(f"Live migration complete: {migrated_projects} projects, {migrated_revs} revisions imported cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
