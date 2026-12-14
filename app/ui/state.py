"""Session-state initialization, auth context, navigation, and storage helpers for CADGEN AI."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import streamlit as st

from core.auth import AuthUser
from core.cad_engine import build_cadquery_workplane, generate_cad_model
from core.cloud_storage import resolve_storage_backend
from core.materials import MATERIALS_G_PER_CM3
from core.rules import evaluate_design_rules
from core.schemas import (
    ProjectRecord,
    RevisionRecord,
    TemplateType,
)
from core.supabase_client import is_production_mode, is_supabase_configured
from core.templates import get_template_specs

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_EXPORTS_ROOT = ROOT_DIR / "exports"

BRAND_NAME = "CADGEN AI"
BRAND_TAGLINE = "Transform Natural Language into Intelligent 3D CAD Designs"

PAGES: List[str] = [
    "Dashboard",
    "AI Text-to-CAD",
    "CAD Chatbot",
    "CAD Feature Tools",
    "2D to 3D Converter",
    "3D Model Viewer",
    "Engineering Drawing",
    "Design Rule Checker",
    "Revision Comparison",
    "Export Centre",
    "My Projects",
    "Account Settings",
]


def get_exports_root() -> Path:
    """Resolve exports root dynamically so test monkeypatches on app.main.EXPORTS_ROOT apply."""
    app_main = sys.modules.get("app.main") or sys.modules.get("__main__")
    if app_main is not None and hasattr(app_main, "EXPORTS_ROOT"):
        return Path(getattr(app_main, "EXPORTS_ROOT"))
    return DEFAULT_EXPORTS_ROOT


def get_revision_export_dir(project_id: str, revision_number: int) -> Path:
    """Path-traversal-safe export subfolder inside exports root."""
    root = get_exports_root().resolve()
    safe_pid = re.sub(r"[^A-Za-z0-9_-]", "_", (project_id or "part")).strip("_") or "part"
    target = (root / f"{safe_pid}_rev{revision_number:02d}").resolve()
    if root not in target.parents and target != root:
        raise ValueError("Resolved export directory escapes configured exports root.")
    return target


def get_auth_user() -> Optional[AuthUser]:
    user = st.session_state.get("auth_user")
    return user if isinstance(user, AuthUser) else None


def get_storage():
    """Return user-scoped SupabaseProjectStorage (cloud) or SQLite ProjectStorage (local dev only)."""
    return resolve_storage_backend(get_auth_user())


def is_gemini_configured() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def get_gemini_model_name() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"


def navigate_to(page: str) -> None:
    """Callback-safe page navigation."""
    if page in PAGES:
        st.session_state["nav_page"] = page


def clear_workspace_state() -> None:
    """Clear user workspace objects cleanly (always called on logout/session expiry)."""
    for k in (
        "active_project",
        "active_revision",
        "active_model",
        "active_wp",
        "active_rule_report",
        "active_drawing",
        "active_export_bundle",
        "parse_result",
        "pending_revision",
        "pending_diff",
        "pending_model",
        "pending_wp",
        "pending_rule_report",
        "confirm_delete_project_id",
        "rename_project_id",
        "conv_geom",
        "conv_result",
        "conv_source_name",
        "conv_source_bytes",
        "conv_side_name",
        "conv_side_bytes",
        "chat_state",
        "chat_last_failed_prompt",
    ):
        st.session_state[k] = None
    st.session_state["pending_parser_notes"] = []
    st.session_state["draft_params"] = {}


def sign_out_session() -> None:
    st.session_state["auth_user"] = None
    st.session_state["auth_access_token"] = ""
    st.session_state["auth_refresh_token"] = ""
    st.session_state["auth_view"] = "login"
    clear_workspace_state()


def init_session_state() -> None:
    """Initialize all required session state keys once per session."""
    default_page = "Dashboard" if is_supabase_configured() or is_production_mode() else "AI Text-to-CAD"
    defaults: Dict[str, Any] = {
        "nav_page": default_page,
        "auth_view": "login",
        "auth_user": None,
        "auth_access_token": "",
        "auth_refresh_token": "",
        "auth_notice": "",
        "prompt_text": "",
        "nl_prompt_input": "",
        "prefer_gemini": is_gemini_configured(),
        "parse_result": None,
        "selected_template": TemplateType.SHAFT,
        "template_selector": TemplateType.SHAFT,
        "selected_material": "Mild Steel (AISI 1018)",
        "part_name": "Keyed Cylindrical Shaft",
        "part_name_input": "Keyed Cylindrical Shaft",
        "draft_params": {},
        "session_generated_count": 0,
        "active_project": None,
        "active_revision": None,
        "active_model": None,
        "active_wp": None,
        "active_rule_report": None,
        "active_drawing": None,
        "active_export_bundle": None,
        "pending_revision": None,
        "pending_diff": None,
        "pending_model": None,
        "pending_wp": None,
        "pending_rule_report": None,
        "pending_parser_notes": [],
        "confirm_delete_project_id": None,
        "rename_project_id": None,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def ensure_workplane(rev: RevisionRecord):
    """Return cached CadQuery Workplane for the active revision, rebuilding cleanly if needed."""
    wp = st.session_state.get("active_wp")
    if wp is not None:
        return wp
    wp, _ = build_cadquery_workplane(rev.template, rev.parameters)
    st.session_state["active_wp"] = wp
    return wp


def sync_param_widgets(
    template: TemplateType,
    params: Dict[str, Any],
    part_name: Optional[str] = None,
    set_template_widget: bool = True,
) -> None:
    """Synchronize Streamlit parameter widget keys when parameters update programmatically."""
    st.session_state["selected_template"] = template
    st.session_state["draft_params"] = dict(params)
    if set_template_widget:
        st.session_state["template_selector"] = template
    if part_name is not None:
        st.session_state["part_name"] = part_name
        st.session_state["part_name_input"] = part_name

    for spec in get_template_specs(template):
        if spec.param_type == "bool":
            st.session_state[f"param_{template.value}_{spec.name}"] = bool(
                params.get(spec.name, spec.default_value or False)
            )
        else:
            raw = params.get(spec.name)
            if raw is None and spec.default_value is not None and not spec.required and not spec.required_if:
                raw = spec.default_value
            st.session_state[f"param_text_{template.value}_{spec.name}"] = "" if raw is None else str(raw)


def activate_project_revision(proj: ProjectRecord, rev: RevisionRecord) -> None:
    """Load a stored project revision into active workspace state."""
    model, wp = generate_cad_model(rev.template, rev.part_name, rev.parameters, include_mesh=True)
    report = evaluate_design_rules(rev.template, rev.parameters, model=model)
    st.session_state["active_project"] = proj
    st.session_state["active_revision"] = rev
    st.session_state["active_model"] = model
    st.session_state["active_wp"] = wp
    st.session_state["active_rule_report"] = report
    sync_param_widgets(rev.template, rev.parameters, part_name=rev.part_name)
    st.session_state["active_drawing"] = None
    st.session_state["active_export_bundle"] = None
    clear_pending_revision()


def clear_pending_revision() -> None:
    """Reset any staged unconfirmed revision."""
    st.session_state["pending_revision"] = None
    st.session_state["pending_diff"] = None
    st.session_state["pending_model"] = None
    st.session_state["pending_wp"] = None
    st.session_state["pending_rule_report"] = None
    st.session_state["pending_parser_notes"] = []


def apply_prompt_preset(prompt: str) -> None:
    """Callback helper to load an example prompt into the description editor."""
    st.session_state["prompt_text"] = prompt
    st.session_state["nl_prompt_input"] = prompt


def get_active_material() -> str:
    options = list(MATERIALS_G_PER_CM3.keys())
    cur = st.session_state.get("selected_material", options[0])
    return cur if cur in options else options[0]
