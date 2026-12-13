"""Page 7: Export Centre (STEP, STL, DXF, PDF, PNG, ZIP)."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

import streamlit as st

from app.ui.components import (
    render_disclaimer,
    render_empty_state,
    render_header,
    render_section_header,
)
from app.ui.state import ensure_workplane, get_revision_export_dir, get_storage
from core.exporter import export_all_verified
from core.rules import load_rules_config
from core.schemas import CADModelResult, ExportBundle, ProjectRecord, RevisionRecord

_FORMAT_META = [
    ("STEP", "ISO 10303 B-Rep CAD Interchange", "application/step"),
    ("STL", "Triangulated 3D Mesh for Slicers", "application/sla"),
    ("DXF", "AutoCAD 2D Drawing with DIMENSIONs", "application/dxf"),
    ("PDF", "Printable Vector Engineering Sheet", "application/pdf"),
    ("PNG", "High-DPI Drawing Sheet Image", "image/png"),
]


def render_page() -> None:
    render_header(
        "Validated Export Centre",
        "Export STEP, STL, DXF, PDF, PNG, and a verified .ZIP package. Every artifact is re-imported and audited before its download button unlocks.",
    )

    proj: Optional[ProjectRecord] = st.session_state.get("active_project")
    rev: Optional[RevisionRecord] = st.session_state.get("active_revision")
    model: Optional[CADModelResult] = st.session_state.get("active_model")
    if proj is None or rev is None or model is None:
        render_empty_state(
            "No Active Model to Export",
            "Generate a 3D model in AI Text-to-CAD or load a revision from Project History before exporting.",
            cta_label="Go to AI Text-to-CAD",
            cta_page="AI Text-to-CAD",
            key_prefix="exp",
        )
        return

    with st.container(border=True):
        c_info, c_act = st.columns([1.6, 1])
        c_info.markdown(f"**Active Package:** {proj.name} (`{proj.project_id}` — `Rev {rev.revision_number:02d}`)")
        c_info.caption("Verification checks re-open STEP in CadQuery, mesh STL in Trimesh, audit DXF in ezdxf, and validate PDF/PNG headers.")
        if c_act.button("Export & Verify All Formats (STEP / STL / DXF / PDF / PNG)", type="primary", width="stretch"):
            try:
                with st.spinner("Exporting and running re-import validation checks across all 6 formats..."):
                    wp = ensure_workplane(rev)
                    out_dir = get_revision_export_dir(proj.project_id, rev.revision_number)
                    bundle, drawing_res = export_all_verified(
                        wp=wp,
                        model=model,
                        export_dir=out_dir,
                        revision_number=rev.revision_number,
                        drawing_result=st.session_state.get("active_drawing"),
                    )
                    storage = get_storage()
                    if hasattr(storage, "upload_and_record_bundle"):
                        storage.upload_and_record_bundle(proj.project_id, rev.revision_number, bundle)
                    st.session_state["active_export_bundle"] = bundle
                    st.session_state["active_drawing"] = drawing_res
            except Exception as exc:
                st.error(f"Export generation failed: {exc}")

    bundle: Optional[ExportBundle] = st.session_state.get("active_export_bundle")
    if bundle is None:
        st.info("Click **Export & Verify All Formats** above to generate and validate STEP, STL, DXF, PDF, PNG, and ZIP downloads.")
        return

    render_section_header("ARTIFACTS", "Individual Verified Export Sections")
    # Clean 2-row responsive card grid (3 + 2 columns) instead of 5 cramped skinny columns
    for row in (_FORMAT_META[:3], _FORMAT_META[3:]):
        cols = st.columns(len(row))
        for col, (fmt, desc, mime_type) in zip(cols, row):
            status = bundle.files[fmt]
            file_name = Path(status.path).name
            with col:
                with st.container(border=True):
                    badge_cls = "badge-green" if status.verified else "badge-red"
                    badge_txt = "VERIFIED" if status.verified else "FAILED"
                    st.markdown(f"**{fmt}** &nbsp; <span class='badge {badge_cls}'>{badge_txt}</span>", unsafe_allow_html=True)
                    st.caption(desc)
                    st.markdown(f"`{file_name}`")
                    st.caption(f"Size: **{status.file_size_bytes:,} bytes** | {status.verification_details}")
                    if status.verified and Path(status.path).exists():
                        with open(status.path, "rb") as fh:
                            st.download_button(
                                label=f"Download {fmt}",
                                data=fh.read(),
                                file_name=file_name,
                                mime=mime_type,
                                width="stretch",
                                key=f"dl_{fmt}_{rev.revision_number}",
                            )
                    else:
                        st.error(status.error or "Validation failed; download disabled.")

    render_section_header("BUNDLE", "Complete Verified ZIP Archive")
    with st.container(border=True):
        if bundle.all_verified and bundle.zip_path and Path(bundle.zip_path).exists():
            zip_name = Path(bundle.zip_path).name
            safe_zip = html.escape(zip_name)
            z1, z2 = st.columns([1.6, 1])
            z1.markdown(f"**{safe_zip}** &nbsp; <span class='badge badge-green'>ALL 5 FORMATS VERIFIED</span>", unsafe_allow_html=True)
            z1.caption(f"Archive size: **{bundle.zip_size_bytes:,} bytes** — Includes verified STEP, STL, DXF, PDF, and PNG files.")
            with open(bundle.zip_path, "rb") as zf:
                z2.download_button(
                    label=f"Download All Verified Files (.ZIP — {bundle.zip_size_bytes:,} bytes)",
                    data=zf.read(),
                    file_name=zip_name,
                    mime="application/zip",
                    type="primary",
                    width="stretch",
                    key=f"dl_zip_{rev.revision_number}",
                )
        else:
            st.warning("ZIP bundle requires all individual formats to pass verification first.")

    cfg = load_rules_config()
    render_disclaimer(cfg.get("disclaimer", ""))
