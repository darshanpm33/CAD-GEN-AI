"""Page 3: Dedicated Interactive 3D Model Viewer."""

from __future__ import annotations

from pathlib import Path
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
    ensure_workplane,
    get_active_material,
    get_exports_root,
    navigate_to,
)
from core.exporter import export_all_verified
from core.materials import MATERIALS_G_PER_CM3, estimate_mass
from core.rules import load_rules_config
from core.schemas import CADModelResult, ExportBundle, ProjectRecord, RevisionRecord


def render_page() -> None:
    render_header(
        "Interactive 3D Model Viewer",
        "Inspect CadQuery/OpenCASCADE solid geometry in real time with standard orthographic camera presets and download options.",
    )

    model: Optional[CADModelResult] = st.session_state.get("active_model")
    rev: Optional[RevisionRecord] = st.session_state.get("active_revision")
    proj: Optional[ProjectRecord] = st.session_state.get("active_project")
    if model is None or rev is None or proj is None:
        render_empty_state(
            "No Active 3D CAD Model",
            "Generate a parametric part in AI Text-to-CAD or load a saved revision from Project History to inspect it here.",
            cta_label="Go to AI Text-to-CAD",
            cta_page="AI Text-to-CAD",
            key_prefix="v3d",
        )
        return

    bb = model.bounding_box
    mat_name = get_active_material()
    density = MATERIALS_G_PER_CM3[mat_name]
    mass_g, mass_kg = estimate_mass(model.volume_mm3, mat_name)

    # Interactive Controls
    with st.container(border=True):
        c_cam, c_opt1, c_opt2 = st.columns([2, 1, 1])
        cam_preset = c_cam.radio(
            "Camera View",
            ["Isometric", "Front", "Top", "Right Side"],
            horizontal=True,
            key="viewer_camera_preset",
        )
        show_wire = c_opt1.checkbox("Show Mesh Edges", value=True, key="viewer_wireframe")
        show_bbox = c_opt2.checkbox("Show Bounding Box", value=True, key="viewer_bbox")

        fig = build_plotly_mesh_figure(
            model,
            show_wireframe=show_wire,
            show_bbox=show_bbox,
            height=540,
            camera_preset=cam_preset,
        )
        st.plotly_chart(fig, width="stretch")

    # Dimensions & Material Summary
    col_dims, col_mat = st.columns([1.15, 1])
    with col_dims:
        render_section_header("DIMENSIONS", "Model Dimensions & Geometry")
        k1, k2 = st.columns(2)
        with k1:
            render_kpi_card("Volume", f"{model.volume_mm3:,.2f} mm³", f"Template: {rev.template.value}")
        with k2:
            render_kpi_card("Bounding Box", f"{bb.dx:.1f} × {bb.dy:.1f} × {bb.dz:.1f} mm", "Width × Depth × Height")

        with st.container(border=True):
            param_rows = [
                {"Parameter": k, "Value": str(v)}
                for k, v in rev.parameters.items()
            ]
            st.dataframe(pd.DataFrame(param_rows), width="stretch", hide_index=True)

    with col_mat:
        render_section_header("MATERIAL", "Material & Quick Downloads")
        with st.container(border=True):
            st.markdown(f"**Selected Material:** {mat_name}")
            st.caption(f"Reference Density: `{density:.2f} g/cm³` | Estimated Mass: `{mass_g:,.2f} g` (`{mass_kg:.4f} kg`)")
            st.caption(f"Mesh Statistics: `{len(model.mesh.vertices):,}` vertices, `{len(model.mesh.faces):,}` triangular faces" if model.mesh else "Mesh preview unavailable")

            bundle: Optional[ExportBundle] = st.session_state.get("active_export_bundle")
            if st.button("Prepare STEP / STL / Full Package Downloads", type="primary", width="stretch", key="v3d_prep_dl"):
                try:
                    with st.spinner("Exporting and verifying STEP/STL/DXF/PDF..."):
                        wp = ensure_workplane(rev)
                        out_dir = get_exports_root() / f"{proj.project_id}_rev{rev.revision_number:02d}"
                        bundle, drawing = export_all_verified(
                            wp=wp,
                            model=model,
                            export_dir=out_dir,
                            revision_number=rev.revision_number,
                            drawing_result=st.session_state.get("active_drawing"),
                        )
                        st.session_state["active_export_bundle"] = bundle
                        st.session_state["active_drawing"] = drawing
                    st.success("Verified export files are ready to download below.")
                except Exception as exc:
                    st.error(f"Export preparation failed: {exc}")

            if bundle is not None:
                d1, d2 = st.columns(2)
                for col, fmt in zip((d1, d2), ("STEP", "STL")):
                    art = bundle.files.get(fmt)
                    if art and art.verified and Path(art.path).exists():
                        with open(art.path, "rb") as fh:
                            col.download_button(
                                label=f"Download {fmt} ({art.file_size_bytes:,} B)",
                                data=fh.read(),
                                file_name=Path(art.path).name,
                                width="stretch",
                                key=f"v3d_dl_{fmt}_{rev.revision_number}",
                            )
            st.button(
                "Open Full Export Centre",
                width="stretch",
                key="v3d_goto_exp",
                on_click=navigate_to,
                args=("Export Centre",),
            )

    cfg = load_rules_config()
    render_disclaimer(cfg.get("disclaimer", ""))
