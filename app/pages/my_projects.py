"""Page 8: My Projects (User-Scoped Search, Filter, Sort, Rename, Delete & History)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app.ui.components import (
    render_disclaimer,
    render_empty_state,
    render_header,
)
from app.ui.state import activate_project_revision, get_storage, navigate_to
from core.rules import load_rules_config
from core.schemas import TemplateType
from core.templates import get_template_display_name


def _load_rev_and_go(project_id: str, rev_number: int, target_page: str) -> None:
    storage = get_storage()
    proj = storage.get_project(project_id)
    if proj is None:
        return
    target_rev = next((r for r in proj.revisions if r.revision_number == rev_number), None)
    if target_rev is not None:
        activate_project_revision(proj, target_rev)
        navigate_to(target_page)


def render_page() -> None:
    render_header(
        "My Projects",
        "Manage your personal parametric CAD projects — search, filter, sort, rename, inspect revisions, or delete.",
    )

    storage = get_storage()

    # Search, Filter & Sort Controls
    with st.container(border=True):
        f1, f2, f3 = st.columns([1.6, 1, 1])
        search_q = f1.text_input("Search Projects", placeholder="Search by name or project ID...", key="myproj_search")
        type_opts = ["all"] + [t.value for t in TemplateType]
        part_filter = f2.selectbox(
            "Filter by Part Type",
            options=type_opts,
            format_func=lambda x: "All Templates" if x == "all" else get_template_display_name(TemplateType(x)),
            key="myproj_filter",
        )
        sort_map = {
            "updated_desc": "Newest Updated",
            "updated_asc": "Oldest Updated",
            "created_desc": "Newest Created",
            "name_asc": "Name (A–Z)",
        }
        sort_by = f3.selectbox(
            "Sort By",
            options=list(sort_map.keys()),
            format_func=lambda k: sort_map[k],
            key="myproj_sort",
        )

    try:
        projects = storage.list_projects(search=search_q, part_type=part_filter, sort_by=sort_by)
    except Exception as exc:
        st.error(f"Could not fetch saved projects cleanly ({type(exc).__name__}). Please verify database connection.")
        return
    if not projects:
        render_empty_state(
            "No Matching Projects Found",
            "Generate a new 3D model in AI Text-to-CAD or adjust your search/filter criteria.",
            cta_label="Create First Part",
            cta_page="AI Text-to-CAD",
            key_prefix="myproj",
        )
        return

    for idx, proj in enumerate(projects):
        with st.container(border=True):
            h1, h2 = st.columns([2.2, 1])
            with h1:
                st.markdown(f"### {proj.name}")
                st.caption(
                    f"Project ID: `{proj.project_id}` • Current: `Rev {proj.current_revision:02d}` • "
                    f"Created: `{proj.created_at}` • Updated: `{proj.updated_at}`"
                )
            with h2:
                tpl_name = get_template_display_name(proj.revisions[-1].template) if proj.revisions else "—"
                st.caption(f"Template: **{tpl_name}** (`{len(proj.revisions)} revisions`)")

            with st.expander("Revisions & Project Actions", expanded=(idx == 0)):
                rows = [
                    {
                        "Rev": f"Rev {r.revision_number:02d}",
                        "Timestamp": r.timestamp,
                        "Instruction": r.instruction,
                        "Template": r.template.value,
                        "Volume (mm³)": round(r.volume_mm3, 2),
                        "Valid Solid": "Yes" if r.is_valid_solid else "No",
                        "Rule Status": r.rule_report.overall_status.value if r.rule_report else "—",
                    }
                    for r in proj.revisions
                ]
                st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

                rev_nums = [r.revision_number for r in proj.revisions]
                a1, a2, a3 = st.columns([1.4, 1, 1])
                sel_rev_num = a1.selectbox(
                    f"Select Revision ({proj.project_id})",
                    options=rev_nums,
                    index=len(rev_nums) - 1,
                    key=f"hist_sel_{proj.project_id}",
                )
                if a2.button(f"Load Rev {sel_rev_num:02d} into Workspace", width="stretch", key=f"hist_load_{proj.project_id}"):
                    target_rev = next(r for r in proj.revisions if r.revision_number == sel_rev_num)
                    activate_project_revision(proj, target_rev)
                    st.success(f"Loaded `{proj.name}` Rev {sel_rev_num:02d} into active workspace.")

                a3.button(
                    f"Open Rev {sel_rev_num:02d} in 3D",
                    type="primary",
                    width="stretch",
                    key=f"hist_3d_{proj.project_id}",
                    on_click=_load_rev_and_go,
                    args=(proj.project_id, sel_rev_num, "3D Model Viewer"),
                )

                # Rename & Delete with Confirmation Gate
                r_col1, r_col2, d_col = st.columns([1.8, 0.8, 0.9])
                new_proj_name = r_col1.text_input(
                    "Rename Project",
                    value=proj.name,
                    key=f"rename_inp_{proj.project_id}",
                    label_visibility="collapsed",
                )
                if r_col2.button("Rename", width="stretch", key=f"rename_btn_{proj.project_id}"):
                    try:
                        storage.rename_project(proj.project_id, new_proj_name)
                        st.success(f"Renamed project to `{new_proj_name.strip()}`.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Rename failed: {exc}")

                if d_col.button("Delete Project", width="stretch", key=f"del_req_{proj.project_id}"):
                    st.session_state["confirm_delete_project_id"] = proj.project_id

                if st.session_state.get("confirm_delete_project_id") == proj.project_id:
                    st.warning(f"Confirm permanent deletion of **{proj.name}** (`{proj.project_id}`) and all revisions?")
                    dc1, dc2 = st.columns(2)
                    if dc1.button("Confirm Delete", type="primary", width="stretch", key=f"del_confirm_{proj.project_id}"):
                        try:
                            storage.delete_project(proj.project_id)
                            if st.session_state.get("active_project") and st.session_state["active_project"].project_id == proj.project_id:
                                st.session_state["active_project"] = None
                                st.session_state["active_revision"] = None
                                st.session_state["active_model"] = None
                            st.session_state["confirm_delete_project_id"] = None
                            st.success("Project deleted.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Delete failed: {exc}")
                    if dc2.button("Cancel Delete", width="stretch", key=f"del_cancel_{proj.project_id}"):
                        st.session_state["confirm_delete_project_id"] = None
                        st.rerun()

    cfg = load_rules_config()
    render_disclaimer(cfg.get("disclaimer", ""))
