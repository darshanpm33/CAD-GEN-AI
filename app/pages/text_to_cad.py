"""Page 2: AI Text-to-CAD Primary Workspace (A -> B -> C -> D)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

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
    apply_prompt_preset,
    clear_pending_revision,
    get_active_material,
    get_gemini_model_name,
    get_storage,
    is_gemini_configured,
    navigate_to,
    sync_param_widgets,
)
from core.llm_parser import parse_natural_language
from core.materials import estimate_mass, get_din6885_advisory
from core.revisions import build_revision_record
from core.rules import evaluate_design_rules, load_rules_config
from core.schemas import ParseResult, TemplateType
from core.templates import TEXT_TO_CAD_TEMPLATES, get_template_display_name, get_template_specs
from core.validators import validate_parameters

_DEMO_PROMPTS = [
    (
        "Shaft + Keyway (Incomplete)",
        "Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway",
    ),
    (
        "Shaft + Complete Keyway",
        "Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm wide keyway, 3 mm deep, 40 mm long, 15 mm from shaft end",
    ),
    (
        "Stepped Shaft (2-Stage)",
        "Stepped shaft with stage 1 length 60 mm diameter 20 mm, stage 2 length 40 mm diameter 30 mm",
    ),
    (
        "Mounting Plate (4 Holes)",
        "Mounting plate 140 mm by 90 mm, thickness 10 mm, 4 mounting holes of 8.5 mm diameter, edge margin 15 mm",
    ),
    (
        "Circular Flange (6 Bolts)",
        "Circular flange outer diameter 110 mm, center bore 32 mm, thickness 12 mm, bolt circle diameter 80 mm, 6 holes of 8.5 mm diameter",
    ),
    (
        "L-Bracket",
        "L-bracket width 60 mm, height 80 mm, leg length 70 mm, thickness 8 mm, 2 holes of 8.5 mm diameter",
    ),
]


def _on_template_select_change() -> None:
    chosen = st.session_state["template_selector"]
    sync_param_widgets(chosen, {}, part_name=get_template_display_name(chosen), set_template_widget=False)
    st.session_state["parse_result"] = None


def _collect_editable_parameters(template: TemplateType) -> tuple[Dict[str, Any], List[str]]:
    raw_params: Dict[str, Any] = {}
    parse_errors: List[str] = []
    specs = get_template_specs(template)

    cols = st.columns(2)
    for idx, spec in enumerate(specs):
        col = cols[idx % 2]
        with col:
            if spec.param_type == "bool":
                w_key = f"param_{template.value}_{spec.name}"
                if w_key not in st.session_state:
                    st.session_state[w_key] = bool(spec.default_value or False)
                val = st.checkbox(
                    spec.label,
                    help=spec.description,
                    key=w_key,
                )
                raw_params[spec.name] = bool(val)
            else:
                w_key = f"param_text_{template.value}_{spec.name}"
                if w_key not in st.session_state:
                    default_raw = spec.default_value if (spec.default_value is not None and not spec.required and not spec.required_if) else None
                    st.session_state[w_key] = "" if default_raw is None else str(default_raw)
                unit_lbl = f" ({spec.unit})" if spec.unit else ""
                req_tag = " *" if spec.required else ""
                text_val = st.text_input(
                    f"{spec.label}{unit_lbl}{req_tag}",
                    help=spec.description,
                    placeholder="Enter value in mm" if spec.unit == "mm" else "Enter value",
                    key=w_key,
                )
                stripped = text_val.strip()
                if stripped == "":
                    raw_params[spec.name] = None
                elif spec.param_type == "int":
                    try:
                        fval = float(stripped)
                        if abs(fval - round(fval)) > 1e-6:
                            parse_errors.append(f"{spec.label} must be a whole integer (got '{stripped}').")
                            raw_params[spec.name] = stripped
                        else:
                            raw_params[spec.name] = int(round(fval))
                    except ValueError:
                        parse_errors.append(f"{spec.label} must be numeric (got '{stripped}').")
                        raw_params[spec.name] = stripped
                else:
                    try:
                        raw_params[spec.name] = float(stripped)
                    except ValueError:
                        parse_errors.append(f"{spec.label} must be numeric (got '{stripped}').")
                        raw_params[spec.name] = stripped
    return raw_params, parse_errors


def render_page() -> None:
    render_header(
        "AI Text-to-CAD Workspace",
        "Describe your mechanical part, review extracted millimeter parameters, and generate deterministic 3D CAD geometry.",
    )

    # ------------------------------------------------------------------
    # SECTION A — PART DESCRIPTION
    # ------------------------------------------------------------------
    render_section_header("SECTION A", "Part Description")
    with st.container(border=True):
        # Keep this text_area first on the page so UI workflows find it cleanly
        prompt_text = st.text_area(
            "Mechanical Part Description (Units: mm)",
            height=96,
            placeholder="Example: Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm wide keyway, 3 mm deep, 40 mm long, 15 mm from shaft end",
            key="nl_prompt_input",
        )
        st.session_state["prompt_text"] = prompt_text

        ctrl_left, ctrl_right = st.columns([1.4, 1])
        with ctrl_left:
            prefer_gemini = st.checkbox(
                "Use Gemini AI Extraction (automatically falls back to deterministic offline parser if unavailable)",
                key="prefer_gemini",
                help=f"Model: {get_gemini_model_name()}" if is_gemini_configured() else "GEMINI_API_KEY not configured — offline regex parser active.",
            )
        with ctrl_right:
            extract_clicked = st.button(
                "Extract Parameters",
                type="primary",
                width="stretch",
                key="btn_extract_params",
            )

        with st.expander("Example Prompts (Click to Load)", expanded=False):
            for row_start in range(0, len(_DEMO_PROMPTS), 3):
                cols = st.columns(3)
                for c_idx, (label, sample_txt) in enumerate(_DEMO_PROMPTS[row_start : row_start + 3]):
                    cols[c_idx].button(
                        label,
                        key=f"demo_prompt_{row_start + c_idx}",
                        width="stretch",
                        on_click=apply_prompt_preset,
                        args=(sample_txt,),
                    )

        if extract_clicked:
            if not prompt_text.strip():
                st.warning("Please enter a part description or load an example prompt before extracting parameters.")
            else:
                try:
                    with st.spinner("Extracting structured millimeter parameters..."):
                        res = parse_natural_language(prompt_text, prefer_gemini=bool(prefer_gemini))
                    st.session_state["parse_result"] = res
                    sync_param_widgets(
                        res.template,
                        res.parameters,
                        part_name=res.part_name or get_template_display_name(res.template),
                    )
                    st.success(f"Parameters extracted via `{res.parser_mode}` mode for `{res.template.value}`.")
                except Exception as exc:
                    st.error(f"Parameter extraction failed: {exc}")

        pr: Optional[ParseResult] = st.session_state.get("parse_result")
        if pr is not None:
            tpl_lbl = pr.template.value if pr.template else "unclassified"
            units_lbl = ", ".join(pr.detected_units or ["mm"])
            st.caption(
                f"Active extraction source: `{pr.parser_mode}` | Detected template: `{tpl_lbl}` | "
                f"Units: `{units_lbl}` → internal `mm` | Extraction coverage: `{pr.extraction_confidence}`"
            )
            if pr.parameter_sources:
                with st.expander("Extraction Provenance & Spatial Metadata", expanded=False):
                    st.json(
                        {
                            "parameter_sources": pr.parameter_sources,
                            "spatial_relationships": pr.spatial_relationships.model_dump(),
                            "confidence_note": pr.confidence_note,
                        }
                    )
            for note in pr.notes:
                st.info(note)

    # ------------------------------------------------------------------
    # SECTION B — PARAMETER EDITOR
    # ------------------------------------------------------------------
    render_section_header("SECTION B", "Parameter Editor (Units: mm)")
    with st.container(border=True):
        sel_col, name_col = st.columns([1, 1.3])
        with sel_col:
            template_options = list(TEXT_TO_CAD_TEMPLATES)
            if "template_selector" not in st.session_state:
                st.session_state["template_selector"] = st.session_state["selected_template"]
            selected_template: TemplateType = st.selectbox(
                "CAD Template",
                options=template_options,
                format_func=lambda t: f"{get_template_display_name(t)} ({t.value})",
                key="template_selector",
                on_change=_on_template_select_change,
            )
            st.session_state["selected_template"] = selected_template

        with name_col:
            part_name = st.text_input(
                "Part Name",
                key="part_name_input",
            )
            st.session_state["part_name"] = part_name

        st.caption("All dimensional fields use **millimeters (mm)**; hole/bolt counts use whole integers. Required fields are marked `*`.")

        raw_params, type_errors = _collect_editable_parameters(selected_template)
        validation = validate_parameters(selected_template, raw_params)

        if selected_template == TemplateType.SHAFT and isinstance(raw_params.get("diameter"), (int, float)):
            din_adv = get_din6885_advisory(float(raw_params["diameter"]))
            if din_adv:
                st.info(din_adv)

        all_missing = list(validation.missing_parameters)
        clar_lines = [
            f"- **{q.prompt}** ({q.reason})"
            for q in validation.clarification_questions
        ]
        if clar_lines or all_missing:
            bullet_block = "\n".join(clar_lines) if clar_lines else "\n".join(
                f"- Please specify `{f}`." for f in all_missing
            )
            st.warning(
                "**Missing Dimensions Detected — CAD generation is paused until you enter these values:**\n\n"
                + bullet_block
            )

        val_errors = [iss.message for iss in validation.issues if iss.severity == "error"]
        val_warnings = [iss.message for iss in validation.issues if iss.severity == "warning"]
        for err in type_errors + val_errors:
            st.error(err)
        for warn in val_warnings:
            st.info(warn)

    # ------------------------------------------------------------------
    # SECTION C — CAD GENERATION
    # ------------------------------------------------------------------
    render_section_header("SECTION C", "CAD Generation")
    with st.container(border=True):
        can_generate = validation.is_valid and not type_errors
        gen_c1, gen_c2 = st.columns([1.4, 2])
        with gen_c1:
            gen_clicked = st.button(
                "Generate 3D CAD Model",
                type="primary",
                disabled=not can_generate,
                width="stretch",
                key="btn_generate_3d",
            )
        with gen_c2:
            if can_generate:
                st.success("All required millimeter dimensions are valid and ready for CadQuery generation.")
            else:
                st.caption("Complete all missing or invalid parameters in Section B above to unlock 3D generation.")

        if gen_clicked and can_generate:
            try:
                with st.spinner("Generating deterministic 3D solid via CadQuery/OpenCASCADE..."):
                    clean_params = {k: v for k, v in raw_params.items() if v is not None}
                    rev, model, wp, report = build_revision_record(
                        revision_number=1,
                        instruction=prompt_text.strip() or f"Initial {selected_template.value} design",
                        template=selected_template,
                        part_name=part_name.strip() or get_template_display_name(selected_template),
                        parameters=clean_params,
                        include_mesh=True,
                    )
                    storage = get_storage()
                    proj = storage.create_project(
                        name=rev.part_name,
                        initial_revision=rev,
                    )
                    st.session_state["active_project"] = proj
                    st.session_state["active_revision"] = rev
                    st.session_state["active_model"] = model
                    st.session_state["active_wp"] = wp
                    st.session_state["active_rule_report"] = report
                    st.session_state["active_drawing"] = None
                    st.session_state["active_export_bundle"] = None
                    st.session_state["session_generated_count"] = int(st.session_state.get("session_generated_count", 0)) + 1
                    if hasattr(storage, "record_generation_history"):
                        storage.record_generation_history(
                            input_prompt=prompt_text.strip() or rev.instruction,
                            extracted_parameters=clean_params,
                            parser_used=st.session_state["parse_result"].parser_mode if st.session_state.get("parse_result") else "manual",
                            generation_status="generated",
                            validation_status=report.overall_status.value,
                            project_id=proj.project_id,
                        )
                    clear_pending_revision()
                st.success(f"3D CAD Model generated and saved as **{proj.name}** (`Rev 01`, ID `{proj.project_id}`).")
            except Exception as exc:
                st.error(f"3D CAD generation failed: {exc}")

    # ------------------------------------------------------------------
    # SECTION D — MODEL INFORMATION & QUICK PREVIEW
    # ------------------------------------------------------------------
    active_model = st.session_state.get("active_model")
    active_rev = st.session_state.get("active_revision")
    active_report = st.session_state.get("active_rule_report")

    if active_model is not None and active_rev is not None:
        render_section_header("SECTION D", "Model Information")
        mat_name = get_active_material()
        mass_g, mass_kg = estimate_mass(active_model.volume_mm3, mat_name)
        bb = active_model.bounding_box

        m1, m2, m3, m4 = st.columns(4)
        with m1:
            render_kpi_card("Volume", f"{active_model.volume_mm3:,.2f} mm³", "Verified B-Rep calculation")
        with m2:
            render_kpi_card("Bounding Box", f"{bb.dx:.1f} × {bb.dy:.1f} × {bb.dz:.1f} mm", "X × Y × Z envelope")
        with m3:
            render_kpi_card("Material", mat_name, "Configurable in sidebar")
        with m4:
            render_kpi_card("Estimated Mass", f"{mass_g:,.2f} g", f"{mass_kg:.4f} kg • {'Valid Solid' if active_model.is_valid else 'Invalid'}")

        with st.container(border=True):
            prev_col, info_col = st.columns([1.35, 1])
            with prev_col:
                fig = build_plotly_mesh_figure(
                    active_model,
                    show_wireframe=False,
                    show_bbox=False,
                    height=380,
                    camera_preset="Isometric",
                )
                st.plotly_chart(fig, width="stretch")
            with info_col:
                st.markdown("**Active Revision Summary**")
                st.caption(f"Template: `{active_rev.template.value}` • Revision: `Rev {active_rev.revision_number:02d}`")
                if active_report:
                    render_rule_badges(active_report, compact=True)
                n1, n2 = st.columns(2)
                n1.button(
                    "Open 3D Model Viewer",
                    width="stretch",
                    key="sec_d_3d",
                    on_click=navigate_to,
                    args=("3D Model Viewer",),
                )
                n2.button(
                    "View 2D Drawing",
                    width="stretch",
                    key="sec_d_draw",
                    on_click=navigate_to,
                    args=("Engineering Drawing",),
                )
                n3, n4 = st.columns(2)
                n3.button(
                    "Design Rules",
                    width="stretch",
                    key="sec_d_rules",
                    on_click=navigate_to,
                    args=("Design Rule Checker",),
                )
                n4.button(
                    "Export CAD Files",
                    type="primary",
                    width="stretch",
                    key="sec_d_exp",
                    on_click=navigate_to,
                    args=("Export Centre",),
                )
    else:
        cfg = load_rules_config()
        render_disclaimer(cfg.get("disclaimer", ""))
