"""Page 6: Revision Manager & Side-by-Side Comparison."""

from __future__ import annotations

from typing import Optional

import pandas as pd
import streamlit as st

from app.ui.components import (
    build_plotly_mesh_figure,
    render_disclaimer,
    render_empty_state,
    render_header,
    render_kpi_card,
    render_section_header,
)
from app.ui.state import (
    clear_pending_revision,
    get_exports_root,
    get_storage,
    is_gemini_configured,
    sync_param_widgets,
)
from core.cad_engine import generate_cad_model
from core.drawing import generate_engineering_drawing
from core.revisions import compute_revision_diff, stage_revision_from_instruction
from core.rules import load_rules_config
from core.schemas import CADModelResult, ProjectRecord, RevisionDiff, RevisionRecord


def _render_diff_visuals(
    rev_a: RevisionRecord,
    rev_b: RevisionRecord,
    diff: RevisionDiff,
    model_a: CADModelResult,
    model_b: CADModelResult,
    title: str,
) -> None:
    st.markdown(f"#### {title}")
    m1, m2, m3 = st.columns(3)
    with m1:
        render_kpi_card(f"Rev {diff.from_revision:02d} Volume", f"{diff.old_volume_mm3:,.2f} mm³", rev_a.part_name)
    with m2:
        render_kpi_card(
            f"Rev {diff.to_revision:02d} Volume",
            f"{diff.new_volume_mm3:,.2f} mm³",
            f"Delta: {diff.volume_delta_mm3:+,.2f} mm³",
        )
    with m3:
        render_kpi_card(
            "Bounding Box Delta (X, Y, Z)",
            f"{diff.bbox_delta_mm['dx']:+.2f}, {diff.bbox_delta_mm['dy']:+.2f}, {diff.bbox_delta_mm['dz']:+.2f} mm",
            "Envelope change in millimeters",
        )

    diff_rows = [
        {
            "Parameter": d.parameter,
            f"Rev {diff.from_revision:02d}": "—" if d.old_value is None else str(d.old_value),
            f"Rev {diff.to_revision:02d}": "—" if d.new_value is None else str(d.new_value),
            "Delta": f"{d.delta:+.4g}" if d.delta is not None else "—",
            "Status": d.change_type.upper(),
        }
        for d in diff.parameter_diffs
    ]
    st.dataframe(pd.DataFrame(diff_rows), width="stretch", hide_index=True)

    if diff.features_added or diff.features_removed:
        f1, f2 = st.columns(2)
        with f1:
            st.markdown("**Features Added:**")
            for fa in diff.features_added or ["None"]:
                st.markdown(f"- {fa}")
        with f2:
            st.markdown("**Features Removed:**")
            for fr in diff.features_removed or ["None"]:
                st.markdown(f"- {fr}")

    v1, v2 = st.columns(2)
    with v1:
        st.markdown(f"**Before — Rev {rev_a.revision_number:02d}**")
        st.plotly_chart(build_plotly_mesh_figure(model_a, height=340), width="stretch")
    with v2:
        st.markdown(f"**After — Rev {rev_b.revision_number:02d}**")
        st.plotly_chart(build_plotly_mesh_figure(model_b, height=340), width="stretch")


def render_page() -> None:
    render_header(
        "Revision Comparison & Change Control",
        "Inspect saved revisions, preview parameter/geometry deltas from natural-language edits, and require explicit confirmation before saving.",
    )

    proj: Optional[ProjectRecord] = st.session_state.get("active_project")
    cur_rev: Optional[RevisionRecord] = st.session_state.get("active_revision")
    if proj is None or cur_rev is None:
        render_empty_state(
            "No Active Project or Revision",
            "Generate a model in AI Text-to-CAD or load a project from Project History to manage revisions.",
            cta_label="Go to AI Text-to-CAD",
            cta_page="AI Text-to-CAD",
            key_prefix="rev",
        )
        return

    with st.container(border=True):
        st.markdown(
            f"**Active Project:** {proj.name} (`{proj.project_id}`) &nbsp;|&nbsp; "
            f"**Current Revision:** `Rev {cur_rev.revision_number:02d}` &nbsp;|&nbsp; "
            f"**Saved Revisions:** {len(proj.revisions)}"
        )
        st.caption(
            f"Volume: `{cur_rev.volume_mm3:,.2f} mm³` | "
            f"Bounding Box: `{cur_rev.bounding_box.dx:.2f} × {cur_rev.bounding_box.dy:.2f} × {cur_rev.bounding_box.dz:.2f} mm`"
        )

    # Stage a new revision from instruction (keep this text_input first for UI workflows/tests)
    render_section_header("CREATE REVISION", "Describe a Design Change (Non-Destructive Preview)")
    with st.container(border=True):
        instr = st.text_input(
            "Revision Change Instruction",
            placeholder="Example: increase length to 120 mm, keep diameter",
            key="rev_instruction_input",
        )
        c_gem, c_btn = st.columns([1.4, 1])
        use_gemini = c_gem.checkbox(
            "Use Gemini AI Extraction (with deterministic fallback)",
            value=is_gemini_configured(),
            key="rev_use_gemini",
        )
        preview_clicked = c_btn.button(
            "Preview Revision Diff (Does NOT overwrite yet)",
            type="primary",
            width="stretch",
            key="btn_preview_rev_diff",
        )

        if preview_clicked:
            if not instr.strip():
                st.error("Enter a revision change instruction first.")
            else:
                try:
                    with st.spinner("Staging revision parameters and rebuilding solid..."):
                        new_rev, diff, new_model, new_wp, new_report, mode, notes = stage_revision_from_instruction(
                            cur_rev, instr, prefer_gemini=use_gemini
                        )
                    st.session_state["pending_revision"] = new_rev
                    st.session_state["pending_diff"] = diff
                    st.session_state["pending_model"] = new_model
                    st.session_state["pending_wp"] = new_wp
                    st.session_state["pending_rule_report"] = new_report
                    st.session_state["pending_parser_notes"] = notes
                    st.success(f"Staged unconfirmed Rev {new_rev.revision_number:02d} via `{mode}`. Review the diff below before confirming.")
                except Exception as exc:
                    st.error(f"Could not stage revision: {exc}")

    pending_rev: Optional[RevisionRecord] = st.session_state.get("pending_revision")
    diff: Optional[RevisionDiff] = st.session_state.get("pending_diff")
    pending_model: Optional[CADModelResult] = st.session_state.get("pending_model")

    if pending_rev is not None and diff is not None and pending_model is not None:
        render_section_header("CONFIRMATION GATE", f"Pending Comparison: Rev {diff.from_revision:02d} → Rev {diff.to_revision:02d}")
        with st.container(border=True):
            cur_model: CADModelResult = st.session_state["active_model"]
            _render_diff_visuals(
                cur_rev,
                pending_rev,
                diff,
                cur_model,
                pending_model,
                title="Before / After Pending Revision Preview (Not Saved Yet)",
            )

            c_ok, c_cancel = st.columns(2)
            if c_ok.button(f"Confirm & Save Rev {pending_rev.revision_number:02d}", type="primary", width="stretch"):
                try:
                    with st.spinner(f"Saving Rev {pending_rev.revision_number:02d} and regenerating 2D drawing..."):
                        pending_rev.confirmed = True
                        storage = get_storage()
                        updated_proj = storage.add_confirmed_revision(proj.project_id, pending_rev)
                        out_dir = get_exports_root() / f"{updated_proj.project_id}_rev{pending_rev.revision_number:02d}"
                        drawing_res = generate_engineering_drawing(
                            wp=st.session_state["pending_wp"],
                            model=pending_model,
                            output_dir=out_dir,
                            revision_number=pending_rev.revision_number,
                            file_stem=f"{updated_proj.project_id}_rev{pending_rev.revision_number:02d}_drawing",
                        )
                        st.session_state["active_project"] = updated_proj
                        st.session_state["active_revision"] = pending_rev
                        st.session_state["active_model"] = pending_model
                        st.session_state["active_wp"] = st.session_state["pending_wp"]
                        st.session_state["active_rule_report"] = st.session_state["pending_rule_report"]
                        st.session_state["active_drawing"] = drawing_res
                        sync_param_widgets(pending_rev.template, pending_rev.parameters, part_name=pending_rev.part_name)
                        st.session_state["active_export_bundle"] = None
                        clear_pending_revision()
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not commit revision: {exc}")

            if c_cancel.button("Discard Pending Revision", width="stretch"):
                clear_pending_revision()
                st.rerun()

    # Saved revisions selector comparison when >= 2 saved revisions exist
    if len(proj.revisions) >= 2:
        render_section_header("SAVED REVISIONS", "Compare Any Two Existing Revisions")
        with st.container(border=True):
            rev_nums = [r.revision_number for r in proj.revisions]
            s1, s2 = st.columns(2)
            rev_a_num = s1.selectbox("Baseline Revision", rev_nums, index=max(0, len(rev_nums) - 2), key="cmp_rev_a")
            rev_b_num = s2.selectbox("Target Revision", rev_nums, index=len(rev_nums) - 1, key="cmp_rev_b")
            rev_a = next(r for r in proj.revisions if r.revision_number == rev_a_num)
            rev_b = next(r for r in proj.revisions if r.revision_number == rev_b_num)
            hist_diff = compute_revision_diff(rev_a, rev_b, rev_b.instruction)
            model_a, _ = generate_cad_model(rev_a.template, rev_a.part_name, rev_a.parameters, include_mesh=True)
            model_b, _ = generate_cad_model(rev_b.template, rev_b.part_name, rev_b.parameters, include_mesh=True)
            _render_diff_visuals(
                rev_a,
                rev_b,
                hist_diff,
                model_a,
                model_b,
                title=f"Saved Comparison: Rev {rev_a_num:02d} vs Rev {rev_b_num:02d}",
            )

    cfg = load_rules_config()
    render_disclaimer(cfg.get("disclaimer", ""))
