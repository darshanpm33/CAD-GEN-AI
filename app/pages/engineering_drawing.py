"""Page 4: 2D Engineering Drawing (HLR Orthographic & Isometric Views)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pandas as pd
import streamlit as st

from app.ui.components import (
    render_disclaimer,
    render_empty_state,
    render_header,
    render_section_header,
)
from app.ui.state import ensure_workplane, get_exports_root
from core.drawing import generate_engineering_drawing
from core.exporter import export_all_verified
from core.rules import load_rules_config
from core.schemas import CADModelResult, DrawingResult, ExportBundle, ProjectRecord, RevisionRecord


def render_page() -> None:
    render_header(
        "2D Engineering Drawing (HLR Projection)",
        "Front, Top, Right Side & Isometric views derived from the active 3D solid with ezdxf DIMENSION entities, centerlines, and title block.",
    )

    rev: Optional[RevisionRecord] = st.session_state.get("active_revision")
    model: Optional[CADModelResult] = st.session_state.get("active_model")
    proj: Optional[ProjectRecord] = st.session_state.get("active_project")
    if rev is None or model is None or proj is None:
        render_empty_state(
            "No Active CAD Model for Drawing",
            "Generate a parametric 3D model first to project 2D orthographic and isometric engineering views.",
            cta_label="Go to AI Text-to-CAD",
            cta_page="AI Text-to-CAD",
            key_prefix="draw",
        )
        return

    drawing: Optional[DrawingResult] = st.session_state.get("active_drawing")
    regen_clicked = st.button("Regenerate 2D Drawing from 3D Solid", type="primary", key="btn_regen_drawing")
    if regen_clicked or drawing is None:
        try:
            with st.spinner("Projecting 3D B-Rep solid to Front, Top, Right Side & Isometric views..."):
                wp = ensure_workplane(rev)
                out_dir = get_exports_root() / f"{proj.project_id}_rev{rev.revision_number:02d}"
                drawing = generate_engineering_drawing(
                    wp=wp,
                    model=model,
                    output_dir=out_dir,
                    revision_number=rev.revision_number,
                    file_stem=f"{proj.project_id}_rev{rev.revision_number:02d}_drawing",
                )
                st.session_state["active_drawing"] = drawing
        except Exception as exc:
            st.error(f"2D drawing generation failed: {exc}")
            return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Drawing Scale", drawing.scale_label)
    c2.metric("HLR Projection", "Active" if drawing.hlr_used else "Parametric")
    c3.metric("DXF DIMENSION Entities", drawing.dimension_entities_count)
    c4.metric("3D ↔ 2D Parity", "VERIFIED" if drawing.all_dimensions_match else "MISMATCH")

    # View Tabs Summary + Full Multi-View Sheet Preview
    tab_sheet, tab_views, tab_checks = st.tabs(
        ["4-View Drawing Sheet Preview", "Projected Views Breakdown", "Dimension Parity Verification"]
    )

    with tab_sheet:
        st.image(
            drawing.png_path,
            caption=f"Front, Top, Right Side & Isometric Drawing Sheet ({drawing.scale_label}, Units: mm)",
            width="stretch",
        )

    with tab_views:
        v1, v2 = st.columns(2)
        with v1:
            with st.container(border=True):
                st.markdown("**Front View** (XY / XZ Elevation)")
                st.caption("Primary silhouette projection along +Y/-Y with centerlines and overall length/height dimensions.")
            with st.container(border=True):
                st.markdown("**Right Side View** (Profile Projection)")
                st.caption("Orthographic side profile projected from the OpenCASCADE B-Rep solid with width/height cross-check.")
        with v2:
            with st.container(border=True):
                st.markdown("**Top View** (Plan Projection)")
                st.caption("Plan projection showing hole patterns, keyways, and width/depth dimensions in millimeters.")
            with st.container(border=True):
                st.markdown("**Isometric View** (3D Axonometric Linework)")
                st.caption("Hidden-line-removed isometric line projection for shop-floor visual clarity.")

    with tab_checks:
        df_checks = pd.DataFrame(
            [
                {
                    "Dimension": d.label,
                    "3D Solid (mm)": d.model_value_mm,
                    "DXF DIMENSION (mm)": d.drawing_value_mm,
                    "Matches": "PASS" if d.matches else "FAIL",
                }
                for d in drawing.dimension_checks
            ]
        )
        st.dataframe(df_checks, width="stretch", hide_index=True)

    # Direct DXF / PDF / PNG Export Section right on Engineering Drawing page
    render_section_header("EXPORT", "Drawing Exports (DXF / PDF / PNG)")
    with st.container(border=True):
        bundle: Optional[ExportBundle] = st.session_state.get("active_export_bundle")
        dxf_path = Path(drawing.dxf_path)
        pdf_path = Path(drawing.pdf_path)
        png_path = Path(drawing.png_path)

        d1, d2, d3 = st.columns(3)
        if dxf_path.exists():
            with open(dxf_path, "rb") as fh:
                d1.download_button(
                    f"Download DXF ({dxf_path.stat().st_size:,} B)",
                    data=fh.read(),
                    file_name=dxf_path.name,
                    mime="application/dxf",
                    width="stretch",
                    key=f"draw_dl_dxf_{rev.revision_number}",
                )
        if pdf_path.exists():
            with open(pdf_path, "rb") as fh:
                d2.download_button(
                    f"Download PDF ({pdf_path.stat().st_size:,} B)",
                    data=fh.read(),
                    file_name=pdf_path.name,
                    mime="application/pdf",
                    width="stretch",
                    key=f"draw_dl_pdf_{rev.revision_number}",
                )
        if png_path.exists():
            with open(png_path, "rb") as fh:
                d3.download_button(
                    f"Download PNG ({png_path.stat().st_size:,} B)",
                    data=fh.read(),
                    file_name=png_path.name,
                    mime="image/png",
                    width="stretch",
                    key=f"draw_dl_png_{rev.revision_number}",
                )

        if bundle is None:
            if st.button("Run Full Re-Import Audit Across All 6 Formats", width="stretch", key="draw_verify_all"):
                try:
                    with st.spinner("Auditing STEP, STL, DXF, PDF, PNG and building ZIP..."):
                        wp = ensure_workplane(rev)
                        out_dir = get_exports_root() / f"{proj.project_id}_rev{rev.revision_number:02d}"
                        bundle, _ = export_all_verified(
                            wp=wp,
                            model=model,
                            export_dir=out_dir,
                            revision_number=rev.revision_number,
                            drawing_result=drawing,
                        )
                        st.session_state["active_export_bundle"] = bundle
                    st.success("All formats re-imported and verified successfully.")
                except Exception as exc:
                    st.error(f"Export audit failed: {exc}")

    cfg = load_rules_config()
    render_disclaimer(cfg.get("disclaimer", ""))
