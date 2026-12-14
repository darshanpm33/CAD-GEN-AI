"""Page 1: CADGEN AI Dashboard."""

from __future__ import annotations

import html
from typing import Any, Dict, List, Optional

import streamlit as st

from app.ui.components import (
    render_disclaimer,
    render_header,
    render_kpi_card,
    render_section_header,
)
from app.ui.state import (
    BRAND_NAME,
    BRAND_TAGLINE,
    activate_project_revision,
    get_active_material,
    get_auth_user,
    get_storage,
    navigate_to,
)
from core.materials import estimate_mass
from core.rules import load_rules_config
from core.schemas import CADModelResult, RevisionRecord, RuleCheckReport, TemplateType
from core.templates import get_template_display_name, get_template_specs


def _load_and_open(project_id: str, target_page: str) -> None:
    storage = get_storage()
    proj = storage.get_project(project_id)
    if proj and proj.revisions:
        activate_project_revision(proj, proj.revisions[-1])
        navigate_to(target_page)


def render_page() -> None:
    render_header(
        f"{BRAND_NAME} Dashboard",
        f"{BRAND_TAGLINE} — Parametric 3D CAD, Orthographic HLR Drawings, Design Checks & Verified Exports.",
        kicker=f"{BRAND_NAME} • Command Center",
    )

    storage_err: Optional[str] = None
    projects = []
    try:
        storage = get_storage()
        projects = storage.list_projects()
    except Exception as exc:
        storage_err = f"Unable to load projects cleanly ({type(exc).__name__})."
    if storage_err:
        st.error(storage_err)
    total_saved_revs = sum(len(p.revisions) for p in projects)
    total_generated = max(total_saved_revs, int(st.session_state.get("session_generated_count", 0)))

    active_model: Optional[CADModelResult] = st.session_state.get("active_model")
    active_report: Optional[RuleCheckReport] = st.session_state.get("active_rule_report")
    active_rev: Optional[RevisionRecord] = st.session_state.get("active_revision")
    auth_user = get_auth_user()
    welcome_title = f"Welcome, {auth_user.full_name}" if auth_user and auth_user.full_name else f"Welcome to {BRAND_NAME}"

    # Welcome banner + Quick Actions
    with st.container(border=True):
        st.markdown(f"### {welcome_title}")
        st.caption(
            "Convert plain-English mechanical descriptions into validated millimeter parameters, "
            "deterministic CadQuery solids, ISO-style 2D drawings, and workshop-verified export packages."
        )
        qa1, qa2, qa3, qa4 = st.columns(4)
        qa1.button(
            "Quick Create (AI Text-to-CAD)",
            type="primary",
            width="stretch",
            key="dash_qa_text",
            on_click=navigate_to,
            args=("AI Text-to-CAD",),
        )
        qa2.button(
            "Open 3D Model Viewer",
            width="stretch",
            key="dash_qa_3d",
            on_click=navigate_to,
            args=("3D Model Viewer",),
        )
        qa3.button(
            "Engineering Drawing",
            width="stretch",
            key="dash_qa_draw",
            on_click=navigate_to,
            args=("Engineering Drawing",),
        )
        qa4.button(
            "My Projects",
            width="stretch",
            key="dash_qa_exp",
            on_click=navigate_to,
            args=("My Projects",),
        )

    # Top KPI row
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "Total Generated Models",
            str(total_generated),
            "Deterministic B-Rep revisions built",
        )
    with k2:
        render_kpi_card(
            "Total Saved Projects",
            str(len(projects)),
            "Persisted locally in SQLite",
        )
    with k3:
        if active_model is not None and active_rev is not None:
            mat_name = get_active_material()
            mass_g, _ = estimate_mass(active_model.volume_mm3, mat_name)
            vol_str = f"{active_model.volume_mm3:,.1f} mm³"
            sub_str = f"Rev {active_rev.revision_number:02d} • {mass_g:,.1f} g"
        else:
            vol_str = "No active part"
            sub_str = "Generate or load a project"
        render_kpi_card("Active Model Volume", vol_str, sub_str)
    with k4:
        status_str = active_report.overall_status.value if active_report else "Pending"
        status_sub = (
            f"{active_report.green_count} Pass • {active_report.yellow_count} Warn • {active_report.red_count} Error"
            if active_report
            else "Run after generating geometry"
        )
        render_kpi_card("Design Rule Status", status_str, status_sub)

    st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

    col_left, col_right = st.columns([1.05, 1])

    with col_left:
        render_section_header("RECENT", "Recent Projects")
        with st.container(border=True):
            if not projects:
                st.info("No saved projects yet. Click **New AI Text-to-CAD** above to create your first model.")
            else:
                for proj in projects[:4]:
                    latest = proj.revisions[-1] if proj.revisions else None
                    c_info, c_btn = st.columns([3, 1.3])
                    with c_info:
                        st.markdown(f"**{proj.name}** (`{proj.project_id}`)")
                        rev_txt = f"Rev {proj.current_revision:02d}"
                        tpl_txt = get_template_display_name(latest.template) if latest else "—"
                        st.caption(f"{rev_txt} • {tpl_txt} • Updated {proj.updated_at}")
                    with c_btn:
                        st.button(
                            "Open",
                            key=f"dash_open_{proj.project_id}",
                            width="stretch",
                            on_click=_load_and_open,
                            args=(proj.project_id, "3D Model Viewer"),
                        )
                    st.markdown("<hr style='margin:6px 0; border-color:#E2E8F0;'/>", unsafe_allow_html=True)
                st.button(
                    "Browse My Projects",
                    key="dash_all_projects",
                    width="stretch",
                    on_click=navigate_to,
                    args=("My Projects",),
                )

        render_section_header("ACTIVITY", "Recent Activity")
        with st.container(border=True):
            activity: List[Dict[str, Any]] = []
            for p in projects:
                for r in p.revisions:
                    activity.append(
                        {
                            "timestamp": r.timestamp,
                            "project": p.name,
                            "rev": f"Rev {r.revision_number:02d}",
                            "template": r.template.value,
                            "instruction": r.instruction,
                        }
                    )
            activity.sort(key=lambda item: item["timestamp"], reverse=True)
            if not activity:
                st.caption("No revision activity recorded yet.")
            else:
                for row in activity[:5]:
                    safe_proj = html.escape(str(row["project"]))
                    safe_rev = html.escape(str(row["rev"]))
                    safe_tpl = html.escape(str(row["template"]))
                    safe_ts = html.escape(str(row["timestamp"]))
                    safe_instr = html.escape(str(row["instruction"])[:75])
                    st.markdown(
                        f"**{safe_proj}** — `{safe_rev}` ({safe_tpl})  \n"
                        f"<span style='color:#64748B;font-size:0.82rem;'>{safe_ts} • {safe_instr}</span>",
                        unsafe_allow_html=True,
                    )

    with col_right:
        render_section_header("LIBRARY", "Available Parametric CAD Templates")
        with st.container(border=True):
            from core.templates import TEXT_TO_CAD_TEMPLATES
            for t in TEXT_TO_CAD_TEMPLATES:
                specs = get_template_specs(t)
                req_names = [s.label for s in specs if s.required]
                st.markdown(f"**{get_template_display_name(t)}** (`{t.value}`)")
                st.caption(f"Required dims (mm): {', '.join(req_names)}")

        render_section_header("ACCOUNT", "Account & Environment")
        with st.container(border=True):
            if auth_user is not None:
                st.markdown(f"**Signed In:** {auth_user.full_name} (`{auth_user.email}`)")
                st.caption("Storage: Cloud PostgreSQL (Supabase RLS) + Private Storage Bucket")
            else:
                st.markdown("**Mode:** Local Offline Development Fallback (`data/cadgen.db`)")
                st.caption("Set `SUPABASE_URL` and `SUPABASE_ANON_KEY` for cloud multi-user accounts.")
            st.button(
                "Account Settings",
                width="stretch",
                key="dash_acct_btn",
                on_click=navigate_to,
                args=("Account Settings",),
            )

        render_section_header("GUARDRAILS", "Engineering Principles & Scope")
        with st.container(border=True):
            st.markdown(
                """
                - **Structured Parameter Extraction:** Natural language extracts validated JSON parameters only; CadQuery/OpenCASCADE generates deterministic B-Rep solids.
                - **Missing-Dimension Gate:** Incomplete inputs (such as a keyway without depth, length, or end offset) pause generation and prompt for exact values.
                - **Verified Outputs:** Every exported STEP, STL, DXF, and PDF file is re-imported and audited before download unlocks.
                """
            )

    cfg = load_rules_config()
    render_disclaimer(cfg.get("disclaimer", ""))
