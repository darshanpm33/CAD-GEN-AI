"""SQLite local persistence for CADGEN AI projects and revision history."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from core.schemas import ProjectRecord, RevisionRecord

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "cadgen.db"


class ProjectStorage:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path or DEFAULT_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    current_revision INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    revision_number INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(project_id),
                    UNIQUE(project_id, revision_number)
                )
                """
            )
            conn.commit()

    def create_project(
        self,
        name: str,
        initial_revision: RevisionRecord,
        material: str = "Mild Steel (AISI 1018)",
        description: str = "",
    ) -> ProjectRecord:
        if not name or not name.strip():
            raise ValueError("Project name cannot be empty.")
        now = datetime.now().isoformat(timespec="seconds")
        project_id = uuid.uuid4().hex[:10]
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO projects (project_id, name, created_at, updated_at, current_revision) VALUES (?, ?, ?, ?, ?)",
                    (project_id, name.strip(), now, now, initial_revision.revision_number),
                )
                conn.execute(
                    "INSERT INTO revisions (project_id, revision_number, timestamp, payload_json) VALUES (?, ?, ?, ?)",
                    (
                        project_id,
                        initial_revision.revision_number,
                        initial_revision.timestamp,
                        initial_revision.model_dump_json(),
                    ),
                )
                conn.commit()
        except sqlite3.Error as exc:
            raise RuntimeError(f"Failed to persist new project in SQLite: {exc}") from exc
        return ProjectRecord(
            project_id=project_id,
            name=name.strip(),
            created_at=now,
            updated_at=now,
            current_revision=initial_revision.revision_number,
            revisions=[initial_revision],
        )

    def add_confirmed_revision(self, project_id: str, revision: RevisionRecord) -> ProjectRecord:
        now = datetime.now().isoformat(timespec="seconds")
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO revisions (project_id, revision_number, timestamp, payload_json) VALUES (?, ?, ?, ?)",
                    (
                        project_id,
                        revision.revision_number,
                        revision.timestamp,
                        revision.model_dump_json(),
                    ),
                )
                conn.execute(
                    "UPDATE projects SET updated_at = ?, current_revision = ?, name = ? WHERE project_id = ?",
                    (now, revision.revision_number, revision.part_name, project_id),
                )
                conn.commit()
        except sqlite3.Error as exc:
            raise RuntimeError(f"Failed to save revision {revision.revision_number} for project {project_id}: {exc}") from exc
        proj = self.get_project(project_id)
        if proj is None:
            raise KeyError(f"Project {project_id} not found after update.")
        return proj

    def get_project(self, project_id: str) -> Optional[ProjectRecord]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
            if row is None:
                return None
            rev_rows = conn.execute(
                "SELECT payload_json FROM revisions WHERE project_id = ? ORDER BY revision_number ASC",
                (project_id,),
            ).fetchall()
            revisions = [RevisionRecord.model_validate_json(r["payload_json"]) for r in rev_rows]
            return ProjectRecord(
                project_id=row["project_id"],
                name=row["name"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                current_revision=row["current_revision"],
                revisions=revisions,
            )

    def list_projects(
        self,
        search: str = "",
        part_type: Optional[str] = None,
        sort_by: str = "updated_desc",
    ) -> List[ProjectRecord]:
        order_sql = {
            "updated_desc": "ORDER BY updated_at DESC",
            "updated_asc": "ORDER BY updated_at ASC",
            "created_desc": "ORDER BY created_at DESC",
            "name_asc": "ORDER BY LOWER(name) ASC",
        }.get(sort_by, "ORDER BY updated_at DESC")

        with self._connect() as conn:
            rows = conn.execute(f"SELECT project_id FROM projects {order_sql}").fetchall()
        results: List[ProjectRecord] = []
        q = (search or "").strip().lower()
        for r in rows:
            proj = self.get_project(r["project_id"])
            if proj is None:
                continue
            if q and q not in proj.name.lower() and q not in proj.project_id.lower():
                continue
            if part_type and part_type != "all":
                tpl = proj.revisions[-1].template.value if proj.revisions else ""
                if tpl != part_type:
                    continue
            results.append(proj)
        return results

    def rename_project(self, project_id: str, new_name: str) -> ProjectRecord:
        clean = (new_name or "").strip()
        if len(clean) < 2:
            raise ValueError("Project name must be at least 2 characters.")
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE projects SET name = ?, updated_at = ? WHERE project_id = ?",
                (clean, now, project_id),
            )
            conn.commit()
        if cur.rowcount == 0:
            raise KeyError(f"Project {project_id} not found.")
        proj = self.get_project(project_id)
        if proj is None:
            raise KeyError(f"Project {project_id} not found.")
        return proj

    def delete_project(self, project_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM revisions WHERE project_id = ?", (project_id,))
            cur = conn.execute("DELETE FROM projects WHERE project_id = ?", (project_id,))
            conn.commit()
        if cur.rowcount == 0:
            raise KeyError(f"Project {project_id} not found.")

    def list_generation_history(self, limit: int = 25) -> List[dict]:
        """Return recent revision creation records formatted like cloud generation_history."""
        items: List[dict] = []
        for proj in self.list_projects():
            for rev in proj.revisions:
                items.append(
                    {
                        "project_id": proj.project_id,
                        "project_name": proj.name,
                        "input_prompt": rev.instruction,
                        "parser_used": "local_sqlite",
                        "generation_status": "generated" if rev.is_valid_solid else "failed",
                        "validation_status": rev.rule_report.overall_status.value if rev.rule_report else "UNKNOWN",
                        "created_at": rev.timestamp,
                    }
                )
        items.sort(key=lambda x: x["created_at"], reverse=True)
        return items[:limit]
