"""User-scoped Supabase PostgreSQL + Private Storage persistence repository."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.auth import AuthUser
from core.materials import estimate_mass
from core.schemas import (
    BoundingBox,
    ExportBundle,
    ProjectRecord,
    RevisionRecord,
    RuleCheckReport,
    TemplateType,
)
from core.storage import ProjectStorage
from core.supabase_client import (
    create_authenticated_client,
    get_storage_bucket_name,
    is_production_mode,
    is_supabase_configured,
)

logger = logging.getLogger("cadgen.cloud_storage")


class SupabaseProjectStorage:
    """User-scoped PostgreSQL + Storage repository backed by Supabase RLS."""

    def __init__(self, user: AuthUser, client_factory=create_authenticated_client) -> None:
        if not user or not user.user_id or not user.access_token:
            raise PermissionError("Authenticated user session is required for cloud storage.")
        self.user = user
        self._client_factory = client_factory

    def _client(self):
        return self._client_factory(self.user.access_token, self.user.refresh_token)

    def _row_to_project(self, p_row: Dict[str, Any], rev_rows: List[Dict[str, Any]]) -> ProjectRecord:
        part_type = TemplateType(str(p_row["part_type"]))
        revisions: List[RevisionRecord] = []
        for rr in sorted(rev_rows, key=lambda x: int(x["revision_number"])):
            bb_dict = rr.get("bounding_box") or {}
            rule_raw = rr.get("rule_report")
            revisions.append(
                RevisionRecord(
                    revision_number=int(rr["revision_number"]),
                    timestamp=str(rr.get("created_at") or ""),
                    instruction=str(rr.get("change_description") or ""),
                    template=part_type,
                    part_name=str(p_row["project_name"]),
                    parameters=dict(rr.get("parameters") or {}),
                    is_valid_solid=float(rr.get("volume") or 0.0) > 0.0,
                    volume_mm3=float(rr.get("volume") or 0.0),
                    surface_area_mm2=float(rr.get("surface_area") or 0.0),
                    bounding_box=BoundingBox.model_validate(bb_dict),
                    feature_summary=list(rr.get("feature_summary") or []),
                    rule_report=RuleCheckReport.model_validate(rule_raw) if rule_raw else None,
                    confirmed=bool(rr.get("confirmed", True)),
                )
            )
        return ProjectRecord(
            project_id=str(p_row["id"]),
            name=str(p_row["project_name"]),
            created_at=str(p_row.get("created_at") or ""),
            updated_at=str(p_row.get("updated_at") or ""),
            current_revision=int(p_row.get("current_revision") or 1),
            revisions=revisions,
        )

    def create_project(
        self,
        name: str,
        initial_revision: RevisionRecord,
        material: str = "Mild Steel (AISI 1018)",
        description: Optional[str] = None,
    ) -> ProjectRecord:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("Project name cannot be empty.")

        mass_g, _ = estimate_mass(initial_revision.volume_mm3, material)
        client = self._client()
        p_payload = {
            "user_id": self.user.user_id,
            "project_name": clean,
            "part_type": initial_revision.template.value,
            "description": description or initial_revision.instruction,
            "parameters": initial_revision.parameters,
            "material": material,
            "volume": initial_revision.volume_mm3,
            "mass": mass_g,
            "bounding_box": initial_revision.bounding_box.model_dump(),
            "current_revision": initial_revision.revision_number,
        }
        p_res = client.table("projects").insert(p_payload).execute()
        if not p_res.data:
            raise RuntimeError("Failed to create project in Supabase PostgreSQL.")
        p_row = p_res.data[0]
        project_uuid = str(p_row["id"])

        r_payload = {
            "project_id": project_uuid,
            "user_id": self.user.user_id,
            "revision_number": initial_revision.revision_number,
            "parameters": initial_revision.parameters,
            "volume": initial_revision.volume_mm3,
            "surface_area": initial_revision.surface_area_mm2,
            "bounding_box": initial_revision.bounding_box.model_dump(),
            "feature_summary": initial_revision.feature_summary,
            "rule_report": initial_revision.rule_report.model_dump(mode="json") if initial_revision.rule_report else None,
            "change_description": initial_revision.instruction,
            "confirmed": initial_revision.confirmed,
        }
        r_res = client.table("project_revisions").insert(r_payload).execute()
        rev_rows = r_res.data or []
        return self._row_to_project(p_row, rev_rows)

    def add_confirmed_revision(
        self,
        project_id: str,
        revision: RevisionRecord,
        material: str = "Mild Steel (AISI 1018)",
    ) -> ProjectRecord:
        client = self._client()
        # RLS guarantees project_id is owned by current authenticated user
        r_payload = {
            "project_id": project_id,
            "user_id": self.user.user_id,
            "revision_number": revision.revision_number,
            "parameters": revision.parameters,
            "volume": revision.volume_mm3,
            "surface_area": revision.surface_area_mm2,
            "bounding_box": revision.bounding_box.model_dump(),
            "feature_summary": revision.feature_summary,
            "rule_report": revision.rule_report.model_dump(mode="json") if revision.rule_report else None,
            "change_description": revision.instruction,
            "confirmed": revision.confirmed,
        }
        client.table("project_revisions").insert(r_payload).execute()

        mass_g, _ = estimate_mass(revision.volume_mm3, material)
        upd = (
            client.table("projects")
            .update(
                {
                    "project_name": revision.part_name,
                    "current_revision": revision.revision_number,
                    "parameters": revision.parameters,
                    "material": material,
                    "volume": revision.volume_mm3,
                    "mass": mass_g,
                    "bounding_box": revision.bounding_box.model_dump(),
                    "description": revision.instruction,
                }
            )
            .eq("id", project_id)
            .eq("user_id", self.user.user_id)
            .execute()
        )
        if not upd.data:
            raise PermissionError("Unable to update project — record missing or access denied.")
        proj = self.get_project(project_id)
        if proj is None:
            raise KeyError(f"Project {project_id} not found after update.")
        return proj

    def get_project(self, project_id: str) -> Optional[ProjectRecord]:
        client = self._client()
        p_res = (
            client.table("projects")
            .select("*")
            .eq("id", project_id)
            .eq("user_id", self.user.user_id)
            .limit(1)
            .execute()
        )
        if not p_res.data:
            return None
        r_res = (
            client.table("project_revisions")
            .select("*")
            .eq("project_id", project_id)
            .eq("user_id", self.user.user_id)
            .order("revision_number", desc=False)
            .execute()
        )
        return self._row_to_project(p_res.data[0], r_res.data or [])

    def list_projects(
        self,
        search: str = "",
        part_type: Optional[str] = None,
        sort_by: str = "updated_desc",
    ) -> List[ProjectRecord]:
        client = self._client()
        query = client.table("projects").select("*").eq("user_id", self.user.user_id)
        if part_type and part_type != "all":
            query = query.eq("part_type", part_type)
        if sort_by == "updated_asc":
            query = query.order("updated_at", desc=False)
        elif sort_by == "created_desc":
            query = query.order("created_at", desc=True)
        elif sort_by == "name_asc":
            query = query.order("project_name", desc=False)
        else:
            query = query.order("updated_at", desc=True)

        p_res = query.execute()
        p_rows = p_res.data or []
        q = (search or "").strip().lower()
        if q:
            p_rows = [
                r
                for r in p_rows
                if q in str(r.get("project_name", "")).lower()
                or q in str(r.get("id", "")).lower()
                or q in str(r.get("description", "")).lower()
            ]
        if not p_rows:
            return []

        proj_ids = [str(r["id"]) for r in p_rows]
        r_res = (
            client.table("project_revisions")
            .select("*")
            .eq("user_id", self.user.user_id)
            .in_("project_id", proj_ids)
            .order("revision_number", desc=False)
            .execute()
        )
        by_proj: Dict[str, List[Dict[str, Any]]] = {pid: [] for pid in proj_ids}
        for rr in (r_res.data or []):
            by_proj.setdefault(str(rr["project_id"]), []).append(rr)
        return [self._row_to_project(pr, by_proj.get(str(pr["id"]), [])) for pr in p_rows]

    def rename_project(self, project_id: str, new_name: str) -> ProjectRecord:
        clean = (new_name or "").strip()
        if len(clean) < 2:
            raise ValueError("Project name must be at least 2 characters.")
        client = self._client()
        res = (
            client.table("projects")
            .update({"project_name": clean})
            .eq("id", project_id)
            .eq("user_id", self.user.user_id)
            .execute()
        )
        if not res.data:
            raise PermissionError("Project not found or permission denied.")
        proj = self.get_project(project_id)
        if proj is None:
            raise KeyError(f"Project {project_id} not found.")
        return proj

    def delete_project(self, project_id: str) -> None:
        client = self._client()
        res = (
            client.table("projects")
            .delete()
            .eq("id", project_id)
            .eq("user_id", self.user.user_id)
            .execute()
        )
        if not res.data:
            raise PermissionError("Project not found or permission denied.")

    def record_generation_history(
        self,
        input_prompt: str,
        extracted_parameters: Dict[str, Any],
        parser_used: str,
        generation_status: str,
        validation_status: str,
        project_id: Optional[str] = None,
    ) -> None:
        try:
            client = self._client()
            client.table("generation_history").insert(
                {
                    "user_id": self.user.user_id,
                    "project_id": project_id,
                    "input_prompt": input_prompt,
                    "extracted_parameters": extracted_parameters,
                    "parser_used": parser_used,
                    "generation_status": generation_status,
                    "validation_status": validation_status,
                }
            ).execute()
        except Exception as exc:
            logger.warning("Failed to record generation_history: %s", exc)

    def list_generation_history(self, limit: int = 30) -> List[Dict[str, Any]]:
        client = self._client()
        res = (
            client.table("generation_history")
            .select("*")
            .eq("user_id", self.user.user_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return list(res.data or [])

    def upload_and_record_bundle(
        self,
        project_id: str,
        revision_number: int,
        bundle: ExportBundle,
    ) -> List[Dict[str, Any]]:
        """Upload verified STEP/STL/DXF/PDF/PNG/ZIP files to private user Storage folder."""
        client = self._client()
        bucket = get_storage_bucket_name()
        rev_res = (
            client.table("project_revisions")
            .select("id")
            .eq("project_id", project_id)
            .eq("revision_number", revision_number)
            .eq("user_id", self.user.user_id)
            .limit(1)
            .execute()
        )
        revision_uuid = str(rev_res.data[0]["id"]) if rev_res.data else None

        records: List[Dict[str, Any]] = []
        items = [(fmt, Path(st.path), st.file_size_bytes, st.verified) for fmt, st in bundle.files.items()]
        if bundle.zip_path:
            items.append(("ZIP", Path(bundle.zip_path), bundle.zip_size_bytes, bundle.all_verified))

        for fmt, local_path, file_size, verified in items:
            if not local_path.exists():
                continue
            object_path = f"{self.user.user_id}/{project_id}/rev{revision_number:02d}/{local_path.name}"
            mime_map = {
                "STEP": "application/step",
                "STL": "application/sla",
                "DXF": "application/dxf",
                "PDF": "application/pdf",
                "PNG": "image/png",
                "ZIP": "application/zip",
            }
            try:
                data = local_path.read_bytes()
                client.storage.from_(bucket).upload(
                    path=object_path,
                    file=data,
                    file_options={"content-type": mime_map.get(fmt, "application/octet-stream"), "upsert": "true"},
                )
            except Exception as exc:
                logger.warning("Private storage upload failed for %s: %s", object_path, exc)

            row = {
                "user_id": self.user.user_id,
                "project_id": project_id,
                "revision_id": revision_uuid,
                "format": fmt,
                "file_path": object_path,
                "file_size": int(file_size),
                "verification_status": "verified" if verified else "failed",
            }
            try:
                client.table("export_history").insert(row).execute()
            except Exception as exc:
                logger.warning("export_history insert warning for %s: %s", fmt, exc)
            records.append(row)
        return records

    def list_export_history(self, project_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        client = self._client()
        query = (
            client.table("export_history")
            .select("*")
            .eq("user_id", self.user.user_id)
            .order("created_at", desc=True)
            .limit(limit)
        )
        if project_id:
            query = query.eq("project_id", project_id)
        return list((query.execute()).data or [])

    def get_signed_download_url(self, object_path: str, expires_in: int = 300) -> Optional[str]:
        # Guard prefix so client never requests another user's object path
        if not object_path.startswith(f"{self.user.user_id}/"):
            raise PermissionError("Access denied to storage artifact.")
        client = self._client()
        bucket = get_storage_bucket_name()
        res = client.storage.from_(bucket).create_signed_url(object_path, expires_in)
        if isinstance(res, dict):
            return res.get("signedURL") or res.get("signedUrl")
        return getattr(res, "signed_url", None)


def resolve_storage_backend(auth_user: Optional[AuthUser]):
    """Strict repository selector:
    - If Supabase is configured: require authenticated user (never fall back to shared SQLite).
    - If production mode without Supabase: fail closed.
    - If non-production local offline dev without Supabase: return local SQLite ProjectStorage.
    """
    if is_supabase_configured():
        if auth_user is None:
            raise PermissionError("Authentication required to access cloud workspace.")
        return SupabaseProjectStorage(auth_user)
    if is_production_mode():
        raise RuntimeError("SUPABASE_URL and SUPABASE_ANON_KEY must be set in CADGEN_ENV=production.")
    return ProjectStorage()
