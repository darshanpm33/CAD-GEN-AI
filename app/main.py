"""CADGEN AI — Authenticated Multi-User Router & Workspace Entrypoint."""

from __future__ import annotations

import html
import sys
from pathlib import Path
from typing import Callable, Dict, Optional

import streamlit as st

# Ensure project root is on sys.path regardless of launch directory
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.pages import (
    account_settings,
    auth_portal,
    cad_chatbot,
    converter_2d_to_3d,
    dashboard,
    design_rules,
    engineering_drawing,
    export_centre,
    feature_tools,
    my_projects,
    revision_comparison,
    text_to_cad,
    viewer_3d,
)
from app.ui.state import (
    BRAND_NAME,
    BRAND_TAGLINE,
    PAGES,
    get_auth_user,
    get_gemini_model_name,
    init_session_state,
    is_gemini_configured,
    sign_out_session,
)
from app.ui.styles import CUSTOM_CSS
from core import auth as core_auth
from core.logging_config import configure_logging
from core.materials import MATERIALS_G_PER_CM3
from core.schemas import ProjectRecord, RevisionRecord, TemplateType
from core.supabase_client import is_production_mode, is_supabase_configured

EXPORTS_ROOT = ROOT_DIR / "exports"

_PAGE_RENDERERS: Dict[str, Callable[[], None]] = {
    "Dashboard": dashboard.render_page,
    "AI Text-to-CAD": text_to_cad.render_page,
    "CAD Chatbot": cad_chatbot.render_page,
    "CAD Feature Tools": feature_tools.render_page,
    "2D to 3D Converter": converter_2d_to_3d.render_page,
    "3D Model Viewer": viewer_3d.render_page,
    "Engineering Drawing": engineering_drawing.render_page,
    "Design Rule Checker": design_rules.render_page,
    "Revision Comparison": revision_comparison.render_page,
    "Export Centre": export_centre.render_page,
    "My Projects": my_projects.render_page,
    "Account Settings": account_settings.render_page,
}


def _enforce_protected_route_auth() -> bool:
    """Verify user session server-side when Supabase Auth or Production Mode is active.

    Returns True only when the user is authorized to enter the protected workspace.
    """
    cloud_required = is_supabase_configured() or is_production_mode()
    if not cloud_required:
        # Local offline development fallback (non-production only)
        return True

    if is_production_mode() and not is_supabase_configured():
        # Never allow fallback to shared local SQLite in production
        return False

    access_token = str(st.session_state.get("auth_access_token") or "")
    refresh_token = str(st.session_state.get("auth_refresh_token") or "")
    if not access_token:
        return False

    verified_user, err = core_auth.verify_server_session(access_token, refresh_token)
    if verified_user is None:
        sign_out_session()
        st.session_state["auth_notice"] = err or "Session expired. Please log in again."
        return False

    st.session_state["auth_user"] = verified_user
    st.session_state["auth_access_token"] = verified_user.access_token
    st.session_state["auth_refresh_token"] = verified_user.refresh_token
    return True


def _render_sidebar() -> str:
    with st.sidebar:
        st.markdown(
            f"""
            <div class="sidebar-brand">
                <div class="sidebar-brand-title">{BRAND_NAME}</div>
                <div class="sidebar-brand-sub">{BRAND_TAGLINE}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        auth_user = get_auth_user()
        if auth_user is not None:
            safe_name = html.escape(auth_user.full_name)
            safe_email = html.escape(auth_user.email)
            st.markdown(
                f"""
                <div class="sidebar-status-card" style="margin-bottom:10px; color:#F8FAFC !important;">
                    <strong style="color:#FFFFFF !important;">{safe_name}</strong><br/>
                    <span style="color:#CBD5E1 !important; font-size:0.74rem;">{safe_email}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
        elif not is_supabase_configured():
            st.caption("Local Offline Dev Mode (SQLite)")

        page = st.radio("Navigation", PAGES, key="nav_page")
        st.markdown("---")

        st.markdown("**Parser Engine**")
        if is_gemini_configured():
            st.caption(f"Gemini AI (`{get_gemini_model_name()}`) + Offline Fallback")
        else:
            st.caption("Deterministic Offline Parser (Set `GEMINI_API_KEY` for AI)")

        st.markdown("**Material (Mass Estimate)**")
        mat_options = list(MATERIALS_G_PER_CM3.keys())
        cur_mat = st.session_state.get("selected_material", mat_options[0])
        mat_idx = mat_options.index(cur_mat) if cur_mat in mat_options else 0
        st.session_state["selected_material"] = st.selectbox(
            "Material Preset",
            options=mat_options,
            index=mat_idx,
            key="sidebar_material_select",
            label_visibility="collapsed",
        )

        proj: Optional[ProjectRecord] = st.session_state.get("active_project")
        rev: Optional[RevisionRecord] = st.session_state.get("active_revision")
        if proj and rev:
            safe_proj = html.escape(proj.name)
            safe_pid = html.escape(proj.project_id[:10])
            safe_tpl = html.escape(rev.template.value)
            st.markdown(
                f"""
                <div class="sidebar-status-card" style="margin-top:10px; color:#F8FAFC !important;">
                    <strong style="color:#FFFFFF !important;">Active Part:</strong> <span style="color:#F8FAFC !important;">{safe_proj}</span><br/>
                    <span style="color:#E2E8F0 !important;">ID: <code>{safe_pid}</code> • Rev {rev.revision_number:02d}</span><br/>
                    <span style="color:#E2E8F0 !important;">Template: <code>{safe_tpl}</code> • Units: <code>mm</code></span>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if auth_user is not None:
            st.markdown("---")
            if st.button("Log Out", width="stretch", key="sidebar_logout_btn"):
                core_auth.logout_user(auth_user.access_token, auth_user.refresh_token)
                sign_out_session()
                st.rerun()

        st.markdown("---")
        st.caption("Deterministic B-Rep CAD powered by CadQuery / OpenCASCADE.")
    return page


def main() -> None:
    configure_logging()
    st.set_page_config(
        page_title=f"{BRAND_NAME} — {BRAND_TAGLINE}",
        page_icon="📐",
        layout="wide",
        initial_sidebar_state="auto",
    )
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    init_session_state()

    if not _enforce_protected_route_auth():
        auth_portal.render_auth_portal()
        return

    page = _render_sidebar()
    renderer = _PAGE_RENDERERS.get(page, dashboard.render_page)
    renderer()


if __name__ == "__main__":
    main()
