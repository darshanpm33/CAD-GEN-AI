"""Page: CAD Feature Tools — Interactive Registry of Primitives, Features & Simplified Mechanical Components."""

from __future__ import annotations

import copy
from typing import Any, Dict, List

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
    navigate_to,
)
from core.chatbot_agent import convert_template_to_custom_spec, custom_spec_to_model_params
from core.custom_cad_schemas import CustomCADSpec
from core.exporter import export_all_verified
from core.feature_registry import (
    FEATURE_REGISTRY,
    build_feature_spec_from_registry,
    list_feature_categories,
    list_feature_definitions,
    make_custom_spec_with_primitive,
)
from core.materials import estimate_mass
from core.revisions import build_revision_record
from core.rules import load_rules_config
from core.schemas import ProjectRecord, RevisionRecord, TemplateType


def _render_param_inputs(defn, key_prefix: str) -> Dict[str, Any]:
    vals: Dict[str, Any] = {}
    cols = st.columns(2)
    for idx, pm in enumerate(defn.params):
        col = cols[idx % 2]
        wkey = f"{key_prefix}_{defn.feature_id}_{pm.name}"
        lbl = f"{pm.label} ({pm.unit})" if pm.unit else pm.label
        if pm.param_type == "choice":
            default_idx = pm.choices.index(pm.default) if pm.default in pm.choices else 0
            vals[pm.name] = col.selectbox(lbl, options=list(pm.choices), index=default_idx, key=wkey)
        elif pm.param_type == "int":
            min_v = int(pm.min_value) if pm.min_value is not None else 1
            vals[pm.name] = int(col.number_input(lbl, min_value=min_v, value=int(pm.default or min_v), step=1, key=wkey))
        else:
            min_v = float(pm.min_value) if pm.min_value is not None else None
            kwargs: Dict[str, Any] = {"value": float(pm.default if pm.default is not None else 10.0), "step": 1.0, "format": "%.2f", "key": wkey}
            if min_v is not None:
                kwargs["min_value"] = min_v
            vals[pm.name] = float(col.number_input(lbl, **kwargs))
    return vals


def _commit_custom_spec(cs: CustomCADSpec, instruction: str, part_name: str) -> None:
    params = custom_spec_to_model_params(cs)
    proj: ProjectRecord | None = st.session_state.get("active_project")
    storage = get_storage()
    next_rev = 1 if proj is None else (proj.current_revision + 1)

    rev, model, wp, rule_report = build_revision_record(
        revision_number=next_rev,
        instruction=instruction,
        template=TemplateType.CUSTOM_CAD,
        part_name=part_name,
        parameters=params,
        include_mesh=True,
    )
    if proj is None:
        proj = storage.create_project(part_name, rev, material=get_active_material(), description=instruction)
    else:
        proj = storage.add_confirmed_revision(proj.project_id, rev)

    st.session_state["active_project"] = proj
    st.session_state["active_revision"] = rev
    st.session_state["active_model"] = model
    st.session_state["active_workplane"] = wp
    st.session_state["active_rule_report"] = rule_report
    st.session_state["active_drawing"] = None
    st.session_state["active_export_bundle"] = None


def render_page() -> None:
    render_header(
        "CAD Feature Tools",
        "Create parametric primitives, apply direct holes/fillets/chamfers/shells/patterns, or generate simplified mechanical components.",
    )

    mat_name = get_active_material()
    col_tools, col_preview = st.columns([1.05, 1.15])

    with col_tools:
        render_section_header("CREATE", "1. Base Primitives & Mechanical Components")
        with st.container(border=True):
            create_cats = [
                "Basic 3D Geometry",
                "Advanced Operations",
                "Mechanical Components (Simplified)",
            ]
            chosen_create_cat = st.selectbox("Category", options=create_cats, key="ft_create_cat")
            prim_defs = [d for d in list_feature_definitions(chosen_create_cat) if d.operation_role == "primitive"]
            prim_map = {d.feature_id: d for d in prim_defs}
            chosen_prim_id = st.selectbox(
                "Component / Primitive Type",
                options=list(prim_map.keys()),
                format_func=lambda k: prim_map[k].display_name,
                key="ft_create_kind",
            )
            p_def = prim_map[chosen_prim_id]
            st.caption(p_def.description)
            if p_def.category == "Mechanical Components (Simplified)":
                st.warning(f"Engineering Notice: {p_def.honest_capability_note}")

            p_vals = _render_param_inputs(p_def, "ft_prim")
            custom_name = st.text_input("Part Name", value=p_def.display_name, key="ft_prim_name")

            if st.button("Generate Solid from Registry", type="primary", width="stretch", key="ft_btn_create"):
                try:
                    with st.spinner("Generating OpenCASCADE B-Rep solid..."):
                        cs = make_custom_spec_with_primitive(chosen_prim_id, p_vals, part_name=custom_name.strip() or p_def.display_name)
                        # Reset active project context for a fresh standalone primitive
                        st.session_state["active_project"] = None
                        _commit_custom_spec(cs, f"Created {p_def.display_name} via CAD Feature Tools", cs.part_name)
                    st.success(f"Generated valid 3D solid: {cs.part_name}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Solid generation failed: {exc}")

        render_section_header("MODIFY", "2. Apply Feature Operation to Active Model")
        with st.container(border=True):
            active_rev: RevisionRecord | None = st.session_state.get("active_revision")
            mod_cats = ["Holes & Cutting", "Edge & Face Operations", "Advanced Operations"]
            chosen_mod_cat = st.selectbox("Feature Category", options=mod_cats, key="ft_mod_cat")
            feat_defs = [d for d in list_feature_definitions(chosen_mod_cat) if d.operation_role == "feature"]
            feat_map = {d.feature_id: d for d in feat_defs}
            chosen_feat_id = st.selectbox(
                "Feature Operation",
                options=list(feat_map.keys()),
                format_func=lambda k: feat_map[k].display_name,
                key="ft_mod_kind",
            )
            f_def = feat_map[chosen_feat_id]
            st.caption(f_def.description)
            if "Pilot Bore" in f_def.display_name:
                st.info(f_def.honest_capability_note)

            f_vals = _render_param_inputs(f_def, "ft_feat")
            if st.button(
                f"Apply {f_def.display_name} to Active Model",
                type="secondary",
                width="stretch",
                disabled=active_rev is None,
                key="ft_btn_apply_feat",
            ):
                try:
                    with st.spinner(f"Applying {f_def.display_name}..."):
                        if active_rev.template == TemplateType.CUSTOM_CAD and isinstance(active_rev.parameters.get("custom_spec"), dict):
                            cs = CustomCADSpec.model_validate(active_rev.parameters["custom_spec"])
                        else:
                            cs = convert_template_to_custom_spec(
                                active_rev.template,
                                active_rev.parameters,
                                st.session_state["active_project"].part_name if st.session_state.get("active_project") else "Custom Part",
                            )
                        new_feat = build_feature_spec_from_registry(
                            chosen_feat_id,
                            f_vals,
                            feature_id=f"{chosen_feat_id}_{len(cs.features) + 1}",
                        )
                        cs = copy.deepcopy(cs)
                        cs.features.append(new_feat)
                        _commit_custom_spec(cs, f"Applied {f_def.display_name}", cs.part_name)
                    st.success(f"Applied {f_def.display_name} successfully.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Feature operation rejected: {exc}")

            if active_rev is None:
                st.caption("Generate a base solid above (or via AI Text-to-CAD / Chatbot) to enable feature modifications.")

    # ------------------------------------------------------------------
    # RIGHT COLUMN — LIVE 3D VIEWER, GEOMETRY AUDIT & FEATURE TIMELINE
    # ------------------------------------------------------------------
    with col_preview:
        render_section_header("VIEWPORT", "Live 3D B-Rep Solid & Topology Audit")
        model = st.session_state.get("active_model")
        rev: RevisionRecord | None = st.session_state.get("active_revision")
        if model is None or rev is None:
            with st.container(border=True):
                st.info("Select a primitive or mechanical component on the left and click **Generate Solid from Registry**.")
        else:
            fig = build_plotly_mesh_figure(model, height=440)
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": True})

            bb = model.bounding_box
            mass_g, mass_kg = estimate_mass(model.volume_mm3, mat_name)
            m1, m2, m3 = st.columns(3)
            with m1:
                render_kpi_card("Volume", f"{model.volume_mm3:,.1f} mm³", f"Mass: {mass_g:,.1f} g")
            with m2:
                render_kpi_card("Bounding Box", f"{bb.dx:.1f}×{bb.dy:.1f}×{bb.dz:.1f}", "mm (X × Y × Z)")
            with m3:
                render_kpi_card("Topology", f"{model.face_count}F / {model.edge_count}E", f"isValid={model.is_valid}")

            if model.requested_vs_actual and model.requested_vs_actual.get("requested_mm"):
                with st.expander("Requested vs. Actual Dimensions Verification", expanded=True):
                    rva = model.requested_vs_actual
                    rows = []
                    for ax, exp_v in rva["requested_mm"].items():
                        act_v = rva["actual_bbox_mm"].get(ax)
                        delta_v = rva["abs_delta_mm"].get(ax)
                        rows.append({"Axis": ax, "Requested (mm)": exp_v, "Actual BBox (mm)": act_v, "Abs Error (mm)": delta_v})
                    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

            with st.expander("Executed Features & Dependency Timeline", expanded=False):
                for item in model.feature_summary:
                    st.markdown(f"- {item}")

            rule_report = st.session_state.get("active_rule_report")
            if rule_report is not None:
                render_rule_badges(rule_report)

            b1, b2, b3 = st.columns(3)
            if b1.button("Verify & Export CAD", width="stretch", key="ft_btn_export"):
                proj = st.session_state["active_project"]
                wp = st.session_state["active_workplane"]
                out_dir = get_revision_export_dir(proj.project_id, rev.revision_number)
                bundle, drawing = export_all_verified(wp=wp, model=model, export_dir=out_dir, revision_number=rev.revision_number)
                st.session_state["active_export_bundle"] = bundle
                st.session_state["active_drawing"] = drawing
                st.success("STEP, STL, DXF, PDF, PNG, ZIP verified.")
            b2.button("Engineering Drawing", width="stretch", on_click=navigate_to, args=("Engineering Drawing",), key="ft_goto_dwg")
            b3.button("Export Centre", width="stretch", on_click=navigate_to, args=("Export Centre",), key="ft_goto_exp")

    cfg = load_rules_config()
    render_disclaimer(cfg.get("disclaimer", ""))
