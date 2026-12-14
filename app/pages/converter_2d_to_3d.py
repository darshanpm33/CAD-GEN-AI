"""Page: 2D to 3D Converter (Mode A: Sketch to 3D | Mode B: Engineering Drawing to 3D)."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import ezdxf
import pandas as pd
import streamlit as st

from app.ui.components import (
    build_plotly_mesh_figure,
    render_disclaimer,
    render_header,
    render_kpi_card,
    render_rule_badges,
    render_section_header,
)
from app.ui.state import (
    get_active_material,
    get_revision_export_dir,
    get_storage,
    is_gemini_configured,
    navigate_to,
    sync_param_widgets,
)
from core.materials import estimate_mass
from core.multiview_reconstructor import analyze_multiview_drawing
from core.revisions import build_revision_record
from core.rules import load_rules_config
from core.schemas import ProjectRecord, RevisionRecord, TemplateType
from core.sketch_analyzer import analyze_2d_upload
from core.sketch_cad_builder import structured_geometry_to_params
from core.sketch_schemas import UNIT_TO_MM, StructuredGeometry2D
from core.templates import get_template_display_name, get_template_specs
from core.validators import validate_parameters
from core.exporter import export_all_verified


def _sample_plate_with_holes_dxf() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (120, 0), (120, 80), (0, 80)], close=True)
    for cx, cy in [(15, 15), (105, 15), (105, 65), (15, 65)]:
        msp.add_circle((cx, cy), radius=4.25)
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _sample_l_profile_dxf() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (80, 0), (80, 12), (12, 12), (12, 65), (0, 65)], close=True)
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _sample_flange_dxf() -> bytes:
    import math

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_circle((0, 0), radius=55.0)
    msp.add_circle((0, 0), radius=16.0)
    for i in range(6):
        ang = 2.0 * math.pi * i / 6.0
        msp.add_circle((40.0 * math.cos(ang), 40.0 * math.sin(ang)), radius=4.25)
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _apply_unit_rescale(geom: StructuredGeometry2D, new_unit: str, target_span_mm: float) -> StructuredGeometry2D:
    """Re-scale normalized sketch coordinates when user edits unit or reference calibration span."""
    outers = [p for p in geom.profiles if p.role == "outer" and p.bounds_mm]
    if not outers:
        return geom
    xs = [p.bounds_mm["xmin"] for p in outers] + [p.bounds_mm["xmax"] for p in outers]
    ys = [p.bounds_mm["ymin"] for p in outers] + [p.bounds_mm["ymax"] for p in outers]
    cur_span = max(max(xs) - min(xs), max(ys) - min(ys))

    ratio = 1.0
    if target_span_mm > 0 and cur_span > 1e-6:
        ratio = float(target_span_mm) / cur_span
        geom.calibration.calibration_method = "reference_dimension"
        geom.calibration.reference_target_mm = round(float(target_span_mm), 4)
        geom.calibration.calibrated = True
        geom.calibration.source_unit = "mm"
    elif new_unit in UNIT_TO_MM and geom.calibration.source_unit in UNIT_TO_MM:
        old_f = UNIT_TO_MM[geom.calibration.source_unit]
        new_f = UNIT_TO_MM[new_unit]
        if old_f > 0 and abs(new_f - old_f) > 1e-9:
            ratio = new_f / old_f
            geom.calibration.source_unit = new_unit  # type: ignore[assignment]
            geom.calibration.calibrated = True

    if abs(ratio - 1.0) > 1e-6:
        for prof in geom.profiles:
            prof.outer_points = [[round(pt[0] * ratio, 4), round(pt[1] * ratio, 4)] for pt in prof.outer_points]
            if prof.center:
                prof.center = [round(prof.center[0] * ratio, 4), round(prof.center[1] * ratio, 4)]
            if prof.radius is not None:
                prof.radius = round(prof.radius * ratio, 4)
            if prof.bounds_mm:
                prof.bounds_mm = {
                    "xmin": round(prof.bounds_mm["xmin"] * ratio, 4),
                    "xmax": round(prof.bounds_mm["xmax"] * ratio, 4),
                    "ymin": round(prof.bounds_mm["ymin"] * ratio, 4),
                    "ymax": round(prof.bounds_mm["ymax"] * ratio, 4),
                    "width": round(prof.bounds_mm["width"] * ratio, 4),
                    "height": round(prof.bounds_mm["height"] * ratio, 4),
                }
            prof.area_mm2 = round(prof.area_mm2 * (ratio ** 2), 4)
        for hole in geom.holes:
            hole.center_mm = [round(hole.center_mm[0] * ratio, 4), round(hole.center_mm[1] * ratio, 4)]
            if hole.diameter_mm is not None:
                hole.diameter_mm = round(hole.diameter_mm * ratio, 4)
            if hole.length_mm is not None:
                hole.length_mm = round(hole.length_mm * ratio, 4)
            if hole.width_mm is not None:
                hole.width_mm = round(hole.width_mm * ratio, 4)
    return geom


def _safe_error_text(exc: Exception) -> str:
    msg = re.sub(r"[A-Za-z]:\\[^\s'\"]+|/(?:app|tmp|usr|var|home)/[^\s'\"]+", "[server-path]", str(exc))
    return msg[:200]


def _reset_conv_correction_widgets() -> None:
    for wk in (
        "conv_corr_unit",
        "conv_corr_ref_span",
        "conv_corr_depth",
        "conv_corr_fillet",
        "conv_corr_chamfer",
        "conv_part_name_edit",
    ):
        st.session_state.pop(wk, None)


def _save_converted_revision(rev: RevisionRecord, model: Any, rule_report: Any, part_name: str, save_mode: str) -> None:
    storage = get_storage()
    mat_name = get_active_material()
    existing_proj: Optional[ProjectRecord] = st.session_state.get("active_project")

    if save_mode == "new_revision" and existing_proj is not None:
        next_num = existing_proj.current_revision + 1
        updated_rev = rev.model_copy(update={"revision_number": next_num, "part_name": part_name})
        proj = storage.add_confirmed_revision(existing_proj.project_id, updated_rev)
        final_rev = updated_rev
    else:
        proj = storage.create_project(part_name, rev, material=mat_name, description=rev.instruction)
        final_rev = rev

    if hasattr(storage, "record_generation_history"):
        safe_params = {k: v for k, v in final_rev.parameters.items() if k != "structured_geometry"}
        storage.record_generation_history(
            input_prompt=final_rev.instruction,
            extracted_parameters=safe_params,
            parser_used="converter_2d_to_3d",
            generation_status="valid" if model.is_valid else "invalid",
            validation_status=rule_report.overall_status.value if rule_report else "UNKNOWN",
            project_id=proj.project_id,
        )

    st.session_state["active_project"] = proj
    st.session_state["active_revision"] = final_rev
    st.session_state["active_model"] = model
    st.session_state["active_rule_report"] = rule_report
    st.session_state["active_drawing"] = None
    st.session_state["active_export_bundle"] = None
    st.session_state["session_generated_count"] = int(st.session_state.get("session_generated_count", 0)) + 1


def render_page() -> None:
    render_header(
        "2D to 3D Converter",
        "Convert DXF sketches, raster drawings (PNG/JPG), and PDF engineering sheets into verified CadQuery B-Rep 3D solids and exports.",
    )

    # 1. Mode Selection
    render_section_header("STEP 1", "Select Conversion Mode & Upload Drawing")
    with st.container(border=True):
        c_mode, c_opt = st.columns([1.4, 1])
        mode_choice = c_mode.radio(
            "Conversion Mode",
            ["A. Sketch to 3D", "B. Engineering Drawing to 3D"],
            horizontal=True,
            key="conv_mode_radio",
        )
        is_multiview = mode_choice.startswith("B.")
        prefer_gemini = True
        if is_multiview:
            prefer_gemini = c_opt.checkbox(
                "Use Gemini Vision Interpretation (when configured)",
                value=is_gemini_configured(),
                disabled=not is_gemini_configured(),
                key="conv_prefer_gemini",
            )
        else:
            c_opt.caption("Extracts DXF vectors, OpenCV contours, or PDF paths with holes & multi-profile support.")

        u1, u2 = st.columns([1.4, 1])
        uploaded_primary = u1.file_uploader(
            "Upload Drawing / Sketch (DXF, PNG, JPG, JPEG, PDF — max 10 MB)",
            type=["dxf", "png", "jpg", "jpeg", "pdf"],
            key="conv_primary_uploader",
        )
        uploaded_side = None
        if is_multiview:
            uploaded_side = u2.file_uploader(
                "Optional Elevation / Side View (for thickness/depth cross-check)",
                type=["dxf", "png", "jpg", "jpeg", "pdf"],
                key="conv_side_uploader",
            )

        st.caption("Quick Sample Drawings (real generated DXF files for immediate testing):")
        s1, s2, s3 = st.columns(3)
        if s1.button("Sample: Mounting Plate DXF (4 Holes)", width="stretch", key="conv_sample_plate"):
            st.session_state["conv_source_name"] = "sample_mounting_plate.dxf"
            st.session_state["conv_source_bytes"] = _sample_plate_with_holes_dxf()
            st.session_state["conv_side_name"] = None
            st.session_state["conv_side_bytes"] = None
            st.session_state["conv_geom"] = None
        if s2.button("Sample: L-Profile Bracket DXF", width="stretch", key="conv_sample_l"):
            st.session_state["conv_source_name"] = "sample_l_profile.dxf"
            st.session_state["conv_source_bytes"] = _sample_l_profile_dxf()
            st.session_state["conv_side_name"] = None
            st.session_state["conv_side_bytes"] = None
            st.session_state["conv_geom"] = None
        if s3.button("Sample: Circular Flange DXF (6 Bolts)", width="stretch", key="conv_sample_flange"):
            st.session_state["conv_source_name"] = "sample_circular_flange.dxf"
            st.session_state["conv_source_bytes"] = _sample_flange_dxf()
            st.session_state["conv_side_name"] = None
            st.session_state["conv_side_bytes"] = None
            st.session_state["conv_geom"] = None

        if uploaded_primary is not None:
            st.session_state["conv_source_name"] = uploaded_primary.name
            st.session_state["conv_source_bytes"] = uploaded_primary.getvalue()
        if uploaded_side is not None:
            st.session_state["conv_side_name"] = uploaded_side.name
            st.session_state["conv_side_bytes"] = uploaded_side.getvalue()

        src_name: Optional[str] = st.session_state.get("conv_source_name")
        src_bytes: Optional[bytes] = st.session_state.get("conv_source_bytes")

        # Pre-analysis unit/calibration/depth controls
        saved_mm_px = float(st.session_state.get("conv_saved_mm_per_px") or 0.0)
        p1, p2, p3, p4, p5 = st.columns([0.9, 1.0, 1.0, 1.0, 1.1])
        init_unit = p1.selectbox("Source Units", ["auto", "mm", "cm", "m", "inch"], index=0, key="conv_init_unit")
        init_ref_span = p2.number_input("Reference Span (mm)", min_value=0.0, value=0.0, step=5.0, key="conv_init_ref_mm")
        init_mm_px = p3.number_input(
            "Scale (mm/px, opt.)",
            min_value=0.0,
            value=saved_mm_px,
            step=0.01,
            format="%.4f",
            key="conv_init_mm_px",
        )
        init_depth = p4.number_input("Depth (mm, 0=ask)", min_value=0.0, value=10.0, step=1.0, key="conv_init_depth")
        with p5:
            st.markdown("<div style='height:1.7rem;'></div>", unsafe_allow_html=True)
            analyse_clicked = st.button(
                "Analyse 2D Geometry",
                type="primary",
                width="stretch",
                disabled=src_bytes is None,
                key="conv_btn_analyse",
            )

        if analyse_clicked and src_name and src_bytes:
            try:
                with st.spinner("Analyzing uploaded drawing geometry..."):
                    unit_arg = None if init_unit == "auto" else init_unit
                    ref_arg = float(init_ref_span) if init_ref_span > 0 else None
                    mmpx_arg = float(init_mm_px) if init_mm_px > 0 else None
                    depth_arg = float(init_depth) if init_depth > 0 else None
                    if mmpx_arg:
                        st.session_state["conv_saved_mm_per_px"] = mmpx_arg
                    if is_multiview:
                        geom = analyze_multiview_drawing(
                            primary_filename=src_name,
                            primary_bytes=src_bytes,
                            side_filename=st.session_state.get("conv_side_name"),
                            side_bytes=st.session_state.get("conv_side_bytes"),
                            source_unit=unit_arg,
                            mm_per_px=mmpx_arg,
                            reference_target_mm=ref_arg,
                            extrusion_depth_mm=depth_arg,
                            prefer_gemini=prefer_gemini,
                        )
                    else:
                        geom = analyze_2d_upload(
                            filename=src_name,
                            raw_bytes=src_bytes,
                            source_unit=unit_arg,
                            mm_per_px=mmpx_arg,
                            reference_target_mm=ref_arg,
                            extrusion_depth_mm=depth_arg,
                            mode="sketch",
                        )
                    _reset_conv_correction_widgets()
                    st.session_state["conv_geom"] = geom
                    st.session_state["conv_result"] = None
            except Exception as exc:
                st.error(f"2D analysis rejected or failed: {_safe_error_text(exc)}")

    geom: Optional[StructuredGeometry2D] = st.session_state.get("conv_geom")
    if geom is None:
        st.info("Upload a DXF, PNG, JPG, or PDF drawing (or click a Sample button above), then click **Analyse 2D Geometry**.")
        return

    # 2. Original & Analyzed Preview + Detected Geometry Summary
    render_section_header("STEP 2", "Original Drawing & Detected Geometry")
    with st.container(border=True):
        img_c1, img_c2 = st.columns(2)
        with img_c1:
            st.markdown("**Source Drawing / Rendered View**")
            if geom.source_preview_png:
                st.image(geom.source_preview_png, width="stretch")
            else:
                st.caption("Raster preview unavailable.")
        with img_c2:
            st.markdown("**Detected Contours & Entities**")
            if geom.preview_overlay_png:
                st.image(geom.preview_overlay_png, width="stretch")
            else:
                st.caption("Overlay preview unavailable.")

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_kpi_card("Parser Engine", geom.parser_mode, f"Format: {geom.input_metadata.file_format.upper()}")
        with k2:
            outer_n = sum(1 for p in geom.profiles if p.role == "outer")
            render_kpi_card("Closed Profiles", str(outer_n), f"Holes / cutouts: {len(geom.holes)}")
        with k3:
            cal_txt = "Calibrated" if geom.calibration.calibrated else "Needs Calibration"
            render_kpi_card("Scale Status", cal_txt, f"Unit: {geom.calibration.source_unit} ({geom.calibration.calibration_method})")
        with k4:
            render_kpi_card("Confidence", geom.overall_confidence.upper(), f"Entities: {geom.input_metadata.vector_entity_count}")

        for warn in geom.reconstruction_warnings:
            st.warning(warn)

        if getattr(geom, "calibration_guidance", ""):
            if geom.calibration.calibrated:
                st.caption(f"Calibration: {geom.calibration_guidance}")
            else:
                st.info(geom.calibration_guidance)

        # Interactive Calibration Assistant (Two-Point Picker, Reference Span, or Manual mm/px)
        if geom.input_metadata.file_format in ("png", "jpg", "jpeg", "pdf"):
            with st.expander(
                "Scale & Two-Point Drawing Calibration",
                expanded=not geom.calibration.calibrated,
            ):
                img_w_px = int(geom.input_metadata.image_width_px or 600)
                img_h_px = int(geom.input_metadata.image_height_px or 400)
                cal_mode = st.radio(
                    "Calibration Method",
                    ["Reference Span (mm)", "Two-Point Pixel Calibration", "Manual Scale (mm/px)"],
                    horizontal=True,
                    key="conv_cal_method_ui",
                )
                if cal_mode == "Two-Point Pixel Calibration":
                    import math as _math
                    from PIL import Image as _PILImage
                    import plotly.express as _px

                    if geom.source_preview_png:
                        pil_img = _PILImage.open(io.BytesIO(geom.source_preview_png))
                        fig_cal = _px.imshow(pil_img)
                        fig_cal.update_layout(
                            height=320,
                            margin=dict(l=10, r=10, t=25, b=10),
                            title="Hover over two known corners to read pixel coordinates (x, y)",
                        )
                        st.plotly_chart(fig_cal, width="stretch")

                    tp1, tp2, tp3, tp4, tp5 = st.columns(5)
                    x1 = tp1.number_input("Point 1 X (px)", min_value=0.0, value=float(round(img_w_px * 0.2, 1)), step=5.0, key="conv_tp_x1")
                    y1 = tp2.number_input("Point 1 Y (px)", min_value=0.0, value=float(round(img_h_px * 0.5, 1)), step=5.0, key="conv_tp_y1")
                    x2 = tp3.number_input("Point 2 X (px)", min_value=0.0, value=float(round(img_w_px * 0.8, 1)), step=5.0, key="conv_tp_x2")
                    y2 = tp4.number_input("Point 2 Y (px)", min_value=0.0, value=float(round(img_h_px * 0.5, 1)), step=5.0, key="conv_tp_y2")
                    actual_mm = tp5.number_input("Actual Distance (mm)", min_value=0.1, value=100.0, step=5.0, key="conv_tp_dist_mm")
                    pix_dist = _math.hypot(x2 - x1, y2 - y1)
                    if pix_dist > 1.0:
                        calc_scale = actual_mm / pix_dist
                        st.caption(f"Preview: Pixel distance = `{pix_dist:.2f} px` → Scale = `{calc_scale:.6f} mm/px`")
                    else:
                        calc_scale = 0.0
                        st.warning("Select two distinct points (> 1 px apart).")
                    if st.button("Confirm & Apply Two-Point Calibration", type="primary", disabled=calc_scale <= 0, key="conv_btn_apply_2pt"):
                        s_name = st.session_state.get("conv_source_name")
                        s_bytes = st.session_state.get("conv_source_bytes")
                        if s_name and s_bytes:
                            st.session_state["conv_saved_mm_per_px"] = round(calc_scale, 6)
                            cur_d = geom.extrusion.extrusion_depth_mm
                            geom2 = (
                                analyze_multiview_drawing(s_name, s_bytes, point1_px=[x1, y1], point2_px=[x2, y2], reference_target_mm=actual_mm, extrusion_depth_mm=cur_d, prefer_gemini=prefer_gemini)
                                if is_multiview
                                else analyze_2d_upload(s_name, s_bytes, point1_px=[x1, y1], point2_px=[x2, y2], reference_target_mm=actual_mm, extrusion_depth_mm=cur_d, mode="sketch")
                            )
                            st.session_state["conv_geom"] = geom2
                            _reset_conv_correction_widgets()
                            st.rerun()
                elif cal_mode == "Manual Scale (mm/px)":
                    ms1, ms2 = st.columns([1.4, 1.0])
                    manual_mm_px = ms1.number_input(
                        "Manual Scale Factor (mm per pixel)",
                        min_value=0.0001,
                        value=float(st.session_state.get("conv_saved_mm_per_px") or (geom.calibration.scale_factor_mm_per_unit if geom.calibration.calibrated else 0.25)),
                        step=0.01,
                        format="%.5f",
                        key="conv_manual_mmpx_val",
                    )
                    if ms2.button("Apply Manual mm/px Scale", type="primary", key="conv_btn_apply_mmpx"):
                        s_name = st.session_state.get("conv_source_name")
                        s_bytes = st.session_state.get("conv_source_bytes")
                        if s_name and s_bytes:
                            st.session_state["conv_saved_mm_per_px"] = round(float(manual_mm_px), 6)
                            cur_d = geom.extrusion.extrusion_depth_mm
                            geom2 = (
                                analyze_multiview_drawing(s_name, s_bytes, mm_per_px=float(manual_mm_px), extrusion_depth_mm=cur_d, prefer_gemini=prefer_gemini)
                                if is_multiview
                                else analyze_2d_upload(s_name, s_bytes, mm_per_px=float(manual_mm_px), extrusion_depth_mm=cur_d, mode="sketch")
                            )
                            st.session_state["conv_geom"] = geom2
                            _reset_conv_correction_widgets()
                            st.rerun()
                else:
                    rs1, rs2 = st.columns([1.4, 1.0])
                    ref_mm_quick = rs1.number_input(
                        "Known Overall Outer Span (mm)",
                        min_value=0.5,
                        value=float(geom.calibration.reference_target_mm or 120.0),
                        step=5.0,
                        key="conv_quick_ref_mm",
                    )
                    if rs2.button("Apply Reference Span Calibration", type="primary", key="conv_btn_apply_ref"):
                        s_name = st.session_state.get("conv_source_name")
                        s_bytes = st.session_state.get("conv_source_bytes")
                        if s_name and s_bytes:
                            cur_d = geom.extrusion.extrusion_depth_mm
                            geom2 = (
                                analyze_multiview_drawing(s_name, s_bytes, reference_target_mm=float(ref_mm_quick), extrusion_depth_mm=cur_d, prefer_gemini=prefer_gemini)
                                if is_multiview
                                else analyze_2d_upload(s_name, s_bytes, reference_target_mm=float(ref_mm_quick), extrusion_depth_mm=cur_d, mode="sketch")
                            )
                            if geom2.calibration.calibrated:
                                st.session_state["conv_saved_mm_per_px"] = geom2.calibration.scale_factor_mm_per_unit
                            st.session_state["conv_geom"] = geom2
                            _reset_conv_correction_widgets()
                            st.rerun()

        if geom.detected_views:
            st.markdown("**Detected Drawing Views**")
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "View": v.view_name.title(),
                            "Features": ", ".join(v.detected_features) or "Projected region",
                            "Confidence": f"{v.confidence:.2f}",
                        }
                        for v in geom.detected_views
                    ]
                ),
                width="stretch",
                hide_index=True,
            )

        if geom.detected_dimensions:
            st.markdown("**Extracted Dimension Annotations**")
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Label": d.label, "Value (mm)": d.value_mm, "Raw": d.raw_text, "Source": d.source}
                        for d in geom.detected_dimensions
                    ]
                ),
                width="stretch",
                hide_index=True,
            )

    # 3. User Corrections & Parameter Confirmation Gate
    render_section_header("STEP 3", "Verify & Correct Extracted Geometry / Dimensions")
    with st.container(border=True):
        part_name = st.text_input("Part / Project Name", value=geom.part_name, key="conv_part_name_edit")
        geom.part_name = part_name.strip() or geom.part_name

        # If Stage 2 matched one of the 6 standard templates cleanly
        matched_tpl = geom.matched_template if (geom.mode == "multiview" and geom.matched_template not in (None, TemplateType.SKETCH_2D)) else None
        use_template_path = False
        if matched_tpl is not None:
            use_template_path = st.checkbox(
                f"Reconstruct using matched parametric template: {get_template_display_name(matched_tpl)} ({matched_tpl.value})",
                value=True,
                key="conv_use_matched_template",
            )

        selected_template: TemplateType = TemplateType.SKETCH_2D
        ready_params: Dict[str, Any] = {}
        gen_block_errors: List[str] = []

        if use_template_path and matched_tpl is not None:
            selected_template = matched_tpl
            specs = get_template_specs(matched_tpl)
            tcols = st.columns(2)
            for idx, spec in enumerate(specs):
                with tcols[idx % 2]:
                    cur_val = geom.template_parameters.get(spec.name, spec.default_value)
                    if spec.param_type == "bool":
                        ready_params[spec.name] = st.checkbox(
                            spec.label, value=bool(cur_val), key=f"conv_tpl_{matched_tpl.value}_{spec.name}"
                        )
                    else:
                        txt = st.text_input(
                            f"{spec.label} ({spec.unit}){' *' if spec.required else ''}",
                            value="" if cur_val is None else str(cur_val),
                            key=f"conv_tpl_{matched_tpl.value}_{spec.name}",
                        ).strip()
                        if txt == "":
                            ready_params[spec.name] = None
                        else:
                            try:
                                ready_params[spec.name] = int(round(float(txt))) if spec.param_type == "int" else float(txt)
                            except ValueError:
                                gen_block_errors.append(f"{spec.label} must be numeric (got '{txt}').")
                                ready_params[spec.name] = txt
        else:
            # General SKETCH_2D correction controls
            c_u, c_ref, c_ext, c_fil, c_ch = st.columns(5)
            new_unit = c_u.selectbox(
                "Coordinate Unit",
                ["mm", "cm", "m", "inch"],
                index=["mm", "cm", "m", "inch"].index(geom.calibration.source_unit if geom.calibration.source_unit in ("mm", "cm", "m", "inch") else "mm"),
                key="conv_corr_unit",
            )
            cur_outers = [p for p in geom.profiles if p.role == "outer" and p.bounds_mm]
            default_span = 0.0
            if cur_outers:
                xs = [p.bounds_mm["xmin"] for p in cur_outers] + [p.bounds_mm["xmax"] for p in cur_outers]
                ys = [p.bounds_mm["ymin"] for p in cur_outers] + [p.bounds_mm["ymax"] for p in cur_outers]
                default_span = round(max(max(xs) - min(xs), max(ys) - min(ys)), 3)

            ref_span_mm = c_ref.number_input(
                "Calibrate Overall Span (mm)",
                min_value=0.0,
                value=float(default_span) if geom.calibration.calibrated else 0.0,
                step=5.0,
                key="conv_corr_ref_span",
            )
            ext_depth = c_ext.number_input(
                "Extrusion Depth (mm) *",
                min_value=0.0,
                value=float(geom.extrusion.extrusion_depth_mm or 0.0),
                step=1.0,
                key="conv_corr_depth",
            )
            fil_r = c_fil.number_input(
                "Edge Fillet R (mm)",
                min_value=0.0,
                value=float(geom.extrusion.fillet_radius_mm or 0.0),
                step=0.5,
                key="conv_corr_fillet",
            )
            cham_c = c_ch.number_input(
                "Top Chamfer C (mm)",
                min_value=0.0,
                value=float(geom.extrusion.chamfer_size_mm or 0.0),
                step=0.5,
                key="conv_corr_chamfer",
            )

            if ref_span_mm > 0 and abs(ref_span_mm - default_span) > 1e-4:
                geom = _apply_unit_rescale(geom, new_unit, ref_span_mm)
            elif new_unit != geom.calibration.source_unit:
                geom = _apply_unit_rescale(geom, new_unit, 0.0)

            geom.extrusion.extrusion_depth_mm = ext_depth if ext_depth > 0 else None
            geom.extrusion.fillet_radius_mm = fil_r
            geom.extrusion.chamfer_size_mm = cham_c

            # Interactive profile toggles
            if geom.profiles:
                st.markdown("**Detected Profiles (uncheck open or unwanted contours)**")
                for idx_p, prof in enumerate(geom.profiles):
                    b = prof.bounds_mm
                    dim_str = f"{b.get('width', 0):.2f} × {b.get('height', 0):.2f} mm" if b else "-"
                    lbl = f"{prof.profile_id} [{prof.role.upper()} — {prof.shape_kind}] • {dim_str} • area={prof.area_mm2:.1f} mm² • closed={prof.closed}"
                    prof.selected_for_cad = st.checkbox(
                        lbl,
                        value=bool(prof.selected_for_cad),
                        key=f"conv_prof_sel_{idx_p}_{prof.profile_id}",
                    )

            # Interactive hole adjustments
            if geom.holes:
                st.markdown("**Detected Holes & Cutouts (confirm diameters / blind depth)**")
                for idx_h, hole in enumerate(geom.holes):
                    hc1, hc2, hc3, hc4 = st.columns([1.4, 1, 1, 1])
                    hole.selected_for_cad = hc1.checkbox(
                        f"{hole.hole_id} at ({hole.center_mm[0]:.1f}, {hole.center_mm[1]:.1f}) mm",
                        value=bool(hole.selected_for_cad),
                        key=f"conv_hole_sel_{idx_h}",
                    )
                    if hole.feature_kind == "circle_hole":
                        hole.diameter_mm = hc2.number_input(
                            "Diameter (mm)",
                            min_value=0.1,
                            value=float(hole.diameter_mm or 5.0),
                            step=0.5,
                            key=f"conv_hole_dia_{idx_h}",
                        )
                    hole.depth_mode = hc3.selectbox(
                        "Cut Mode",
                        ["through", "blind"],
                        index=0 if hole.depth_mode == "through" else 1,
                        key=f"conv_hole_mode_{idx_h}",
                    )  # type: ignore[assignment]
                    if hole.depth_mode == "blind":
                        hole.depth_mm = hc4.number_input(
                            "Blind Depth (mm)",
                            min_value=0.1,
                            value=float(hole.depth_mm or max(1.0, (ext_depth or 10.0) / 2.0)),
                            step=0.5,
                            key=f"conv_hole_bdepth_{idx_h}",
                        )

            ready_params = structured_geometry_to_params(geom)
            ready_params["extrusion_depth"] = ext_depth if ext_depth > 0 else None

        validation = validate_parameters(selected_template, ready_params)
        for q in validation.clarification_questions:
            st.warning(f"**Missing dimension (`{q.parameter}`):** {q.prompt} — {q.reason}")
        for iss in validation.issues:
            st.error(iss.message)
        for err in gen_block_errors:
            st.error(err)

        can_generate = validation.is_valid and not gen_block_errors
        if st.button(
            "Generate Verified 3D CAD Model",
            type="primary",
            disabled=not can_generate,
            width="stretch",
            key="conv_btn_generate_3d",
        ):
            try:
                with st.spinner("Generating CadQuery/OpenCASCADE 3D solid & running design-rule checks..."):
                    rev_num = 1
                    instruction = (
                        f"2D-to-3D ({geom.mode}): {geom.input_metadata.filename} [{geom.parser_mode}]"
                    )
                    rev, model, wp, rule_report = build_revision_record(
                        revision_number=rev_num,
                        instruction=instruction,
                        template=selected_template,
                        part_name=part_name,
                        parameters=ready_params,
                        include_mesh=True,
                    )
                    st.session_state["conv_result"] = (rev, model, wp, rule_report)
                    st.session_state["active_model"] = model
                    st.session_state["active_wp"] = wp
                    st.session_state["active_revision"] = rev
                    st.session_state["active_rule_report"] = rule_report
                    st.session_state["active_drawing"] = None
                    st.session_state["active_export_bundle"] = None
                    if selected_template != TemplateType.SKETCH_2D:
                        sync_param_widgets(selected_template, ready_params, part_name=part_name)
                    st.success(
                        f"3D solid verified (`isValid={model.is_valid}`, volume={model.volume_mm3:,.2f} mm³)."
                    )
            except Exception as exc:
                st.error(f"3D solid generation failed: {_safe_error_text(exc)}")

    # 4. 3D Preview, Save & Export
    conv_res = st.session_state.get("conv_result")
    if not conv_res:
        return

    rev, model, wp, rule_report = conv_res
    render_section_header("STEP 4", "Interactive 3D Preview, Project Persistence & Exports")
    col_v, col_s = st.columns([1.45, 1])

    with col_v:
        with st.container(border=True):
            cam_view = st.radio(
                "3D Camera Preset",
                ["Isometric", "Front", "Top", "Right Side"],
                horizontal=True,
                key="conv_cam_preset",
            )
            fig = build_plotly_mesh_figure(model, show_wireframe=True, show_bbox=True, height=460, camera_preset=cam_view)
            st.plotly_chart(fig, width="stretch")

    with col_s:
        mat_name = get_active_material()
        mass_g, mass_kg = estimate_mass(model.volume_mm3, mat_name)
        bb = model.bounding_box
        with st.container(border=True):
            st.markdown(f"**Solid Volume:** `{model.volume_mm3:,.2f} mm³`")
            st.markdown(f"**Bounding Box:** `{bb.dx:.1f} × {bb.dy:.1f} × {bb.dz:.1f} mm`")
            st.markdown(f"**Material / Est. Mass:** {mat_name} — `{mass_g:,.2f} g` (`{mass_kg:.4f} kg`)")
            render_rule_badges(rule_report)

            st.markdown("---")
            active_proj: Optional[ProjectRecord] = st.session_state.get("active_project")
            save_opts = ["Create New Project"]
            if active_proj is not None and active_proj.revisions and active_proj.revisions[0].template == rev.template:
                save_opts.append(f"Append Revision to '{active_proj.name}'")
            save_choice = st.radio("Save Destination", save_opts, key="conv_save_dest")
            if st.button("Save Converted Project", width="stretch", key="conv_btn_save_proj"):
                try:
                    mode_tag = "new_revision" if save_choice.startswith("Append") else "new_project"
                    _save_converted_revision(rev, model, rule_report, part_name, mode_tag)
                    st.success(f"Saved project '{part_name}' cleanly.")
                except Exception as exc:
                    st.error(f"Project save failed: {_safe_error_text(exc)}")

            if st.button("Prepare & Verify All Exports (STEP / STL / DXF / PDF / PNG / ZIP)", type="primary", width="stretch", key="conv_btn_export"):
                try:
                    with st.spinner("Generating & verifying STEP, STL, DXF, PDF, PNG, ZIP..."):
                        proj_cur: Optional[ProjectRecord] = st.session_state.get("active_project")
                        pid = proj_cur.project_id if proj_cur is not None else "conv2d"
                        out_dir = get_revision_export_dir(pid, rev.revision_number)
                        bundle, drw = export_all_verified(wp=wp, model=model, export_dir=out_dir, revision_number=rev.revision_number)
                        storage = get_storage()
                        if proj_cur is not None and hasattr(storage, "upload_and_record_bundle"):
                            storage.upload_and_record_bundle(proj_cur.project_id, rev.revision_number, bundle)
                        st.session_state["active_export_bundle"] = bundle
                        st.session_state["active_drawing"] = drw
                    st.success("All 6 export formats verified!")
                except Exception as exc:
                    st.error(f"Export failed: {_safe_error_text(exc)}")

            bundle = st.session_state.get("active_export_bundle")
            if bundle is not None:
                d_step, d_stl = st.columns(2)
                for fmt, col in (("STEP", d_step), ("STL", d_stl)):
                    st_f = bundle.files[fmt]
                    if st_f.verified and Path(st_f.path).exists():
                        with open(st_f.path, "rb") as fh:
                            col.download_button(
                                f"Download {fmt}",
                                data=fh.read(),
                                file_name=Path(st_f.path).name,
                                width="stretch",
                                key=f"conv_dl_{fmt}",
                            )
                if bundle.zip_path and Path(bundle.zip_path).exists():
                    with open(bundle.zip_path, "rb") as zf:
                        st.download_button(
                            f"Download Verified ZIP ({bundle.zip_size_bytes:,} bytes)",
                            data=zf.read(),
                            file_name=Path(bundle.zip_path).name,
                            mime="application/zip",
                            width="stretch",
                            key="conv_dl_zip",
                        )

            n1, n2 = st.columns(2)
            n1.button("Open Drawing Sheet", width="stretch", key="conv_nav_draw", on_click=navigate_to, args=("Engineering Drawing",))
            n2.button("Open Export Centre", width="stretch", key="conv_nav_exp", on_click=navigate_to, args=("Export Centre",))

    render_disclaimer(load_rules_config().get("disclaimer", ""))
