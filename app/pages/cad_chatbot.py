"""Page: CADGEN AI Chatbot — Real-Time Conversational CAD Design Assistant."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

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
    get_auth_user,
    get_revision_export_dir,
    get_storage,
    is_gemini_configured,
    navigate_to,
    sync_param_widgets,
)
from core.cad_engine import build_cadquery_workplane, generate_cad_model
from core.chatbot_agent import (
    custom_spec_to_model_params,
    init_new_conversation,
    load_quick_start_template,
    process_chat_message,
    stream_explanation_with_gemini,
)
from core.chatbot_schemas import ChatbotConversationState, ChatTurnOutcome
from core.chatbot_storage import resolve_conversation_storage
from core.exporter import export_all_verified
from core.materials import estimate_mass
from core.rules import evaluate_design_rules, load_rules_config
from core.schemas import ProjectRecord, RevisionRecord, TemplateType

_QUICK_STARTS: Dict[TemplateType, tuple[str, Dict[str, Any]]] = {
    TemplateType.SHAFT: (
        "Shaft (Ø30 × 150 mm)",
        {"length": 150.0, "diameter": 30.0, "has_keyway": False, "chamfer": 0.0},
    ),
    TemplateType.STEPPED_SHAFT: (
        "Stepped Shaft (2-Stage)",
        {"length_1": 60.0, "diameter_1": 30.0, "length_2": 40.0, "diameter_2": 20.0, "has_keyway": False, "chamfer": 0.0},
    ),
    TemplateType.RECTANGULAR_PLATE: (
        "Rectangular Plate (120×80×10)",
        {"length": 120.0, "width": 80.0, "thickness": 10.0, "corner_fillet": 0.0, "chamfer": 0.0, "has_slot": False},
    ),
    TemplateType.MOUNTING_PLATE: (
        "Mounting Plate (4× Ø8 Holes)",
        {
            "length": 120.0,
            "width": 80.0,
            "thickness": 10.0,
            "hole_diameter": 8.0,
            "hole_count": 4,
            "hole_edge_offset_x": 15.0,
            "hole_edge_offset_y": 15.0,
            "corner_fillet": 0.0,
        },
    ),
    TemplateType.CIRCULAR_FLANGE: (
        "Circular Flange (6-Bolt)",
        {
            "outer_diameter": 110.0,
            "bore_diameter": 32.0,
            "thickness": 12.0,
            "bolt_circle_diameter": 80.0,
            "hole_diameter": 8.5,
            "hole_count": 6,
            "chamfer": 0.0,
        },
    ),
    TemplateType.L_BRACKET: (
        "L-Bracket (70×70×60)",
        {"leg_a": 70.0, "leg_b": 70.0, "width": 60.0, "thickness": 8.0, "inner_fillet": 0.0, "has_holes": False},
    ),
}


def _current_user_id() -> str:
    u = get_auth_user()
    return u.user_id if u is not None else "local_dev"


def _sync_workspace_from_chat(state: ChatbotConversationState) -> None:
    """Propagate latest valid chatbot CAD solid cleanly to shared 3D Viewer / Drawing / Export workspace."""
    spec = state.current_spec
    model = state.last_valid_model
    if model is None or spec.template is None:
        return
    params = (
        custom_spec_to_model_params(spec.custom_spec)
        if spec.template == TemplateType.CUSTOM_CAD and spec.custom_spec is not None
        else dict(spec.template_parameters)
    )
    try:
        wp, _ = build_cadquery_workplane(spec.template, params)
    except Exception:
        return
    rev_num = state.revision_stack[-1].revision_number if state.revision_stack else 1
    report = evaluate_design_rules(spec.template, params, model=model)
    rev = RevisionRecord(
        revision_number=rev_num,
        instruction=spec.last_change_summary or f"Chatbot design ({spec.part_name})",
        template=spec.template,
        part_name=spec.part_name,
        parameters=params,
        is_valid_solid=model.is_valid,
        volume_mm3=model.volume_mm3,
        surface_area_mm2=model.surface_area_mm2,
        bounding_box=model.bounding_box,
        feature_summary=model.feature_summary,
        rule_report=report,
        confirmed=True,
    )
    st.session_state["active_model"] = model
    st.session_state["active_wp"] = wp
    st.session_state["active_revision"] = rev
    st.session_state["active_rule_report"] = report
    st.session_state["active_drawing"] = None
    st.session_state["active_export_bundle"] = None
    if spec.template not in (TemplateType.SKETCH_2D, TemplateType.CUSTOM_CAD):
        sync_param_widgets(spec.template, params, part_name=spec.part_name)


def _ensure_chat_state() -> ChatbotConversationState:
    uid = _current_user_id()
    cur: Optional[ChatbotConversationState] = st.session_state.get("chat_state")
    if cur is None or cur.user_id != uid:
        cur = init_new_conversation(user_id=uid)
        st.session_state["chat_state"] = cur
    return cur


def _persist_chat(state: ChatbotConversationState) -> None:
    try:
        repo = resolve_conversation_storage(get_auth_user())
        repo.save_conversation(state)
    except Exception:
        pass


def render_page() -> None:
    render_header(
        "CADGEN AI Chatbot",
        "Intelligent conversational CAD design assistant — describe parts, answer clarifications, modify features through chat, and export verified 3D models.",
    )

    state = _ensure_chat_state()
    mat_name = get_active_material()
    repo = resolve_conversation_storage(get_auth_user())

    # Top controls: conversation history switcher, new chat, undo, redo, clear confirmation
    with st.container(border=True):
        c1, c2, c3, c3b, c4, c5 = st.columns([1.3, 0.8, 0.72, 0.72, 0.9, 0.8])
        saved_convs = []
        try:
            saved_convs = repo.list_conversations(limit=15)
        except Exception:
            saved_convs = []
        conv_opts = {c["conversation_id"]: f"{c['title']} ({c['conversation_id'][:6]})" for c in saved_convs}
        if state.conversation_id not in conv_opts:
            conv_opts[state.conversation_id] = f"{state.title} ({state.conversation_id[:6]})"

        chosen_cid = c1.selectbox(
            "Conversation History",
            options=list(conv_opts.keys()),
            format_func=lambda k: conv_opts.get(k, k),
            index=list(conv_opts.keys()).index(state.conversation_id),
            key="chat_history_selector",
            label_visibility="collapsed",
        )
        if chosen_cid != state.conversation_id:
            loaded = repo.load_conversation(chosen_cid)
            if loaded is not None:
                st.session_state["chat_state"] = loaded
                _sync_workspace_from_chat(loaded)
                st.rerun()

        if c2.button("New Chat", width="stretch", key="chat_btn_new"):
            fresh = init_new_conversation(user_id=_current_user_id())
            st.session_state["chat_state"] = fresh
            st.session_state["chat_last_failed_prompt"] = None
            _persist_chat(fresh)
            st.rerun()

        can_undo = len(state.revision_stack) >= 2
        if c3.button("Undo", width="stretch", disabled=not can_undo, key="chat_btn_undo"):
            out = process_chat_message(state, "undo", prefer_gemini=False, material=mat_name)
            st.session_state["chat_state"] = out.state
            _sync_workspace_from_chat(out.state)
            _persist_chat(out.state)
            st.rerun()

        can_redo = bool(getattr(state, "redo_stack", None))
        if c3b.button("Redo", width="stretch", disabled=not can_redo, key="chat_btn_redo"):
            out = process_chat_message(state, "redo", prefer_gemini=False, material=mat_name)
            st.session_state["chat_state"] = out.state
            _sync_workspace_from_chat(out.state)
            _persist_chat(out.state)
            st.rerun()

        confirm_clr = c4.checkbox("Confirm clear", key="chat_confirm_clear")
        if c5.button("Clear", width="stretch", disabled=not confirm_clr, key="chat_btn_clear"):
            fresh = init_new_conversation(user_id=_current_user_id())
            st.session_state["chat_state"] = fresh
            st.session_state["chat_last_failed_prompt"] = None
            _persist_chat(fresh)
            st.rerun()

    col_chat, col_studio = st.columns([1.2, 1.0])

    # ------------------------------------------------------------------
    # LEFT COLUMN — CONVERSATION + QUICK-START + MESSAGE SUBMISSION
    # ------------------------------------------------------------------
    with col_chat:
        with st.expander("Quick-Start Predefined CAD Templates (Click to Load into Chat)", expanded=False):
            qcols = st.columns(3)
            for idx, (tpl, (lbl, def_params)) in enumerate(_QUICK_STARTS.items()):
                if qcols[idx % 3].button(lbl, width="stretch", key=f"chat_qs_{tpl.value}"):
                    fresh = init_new_conversation(user_id=_current_user_id())
                    out = load_quick_start_template(fresh, tpl, def_params, part_name=lbl.split("(")[0].strip())
                    st.session_state["chat_state"] = out.state
                    _sync_workspace_from_chat(out.state)
                    _persist_chat(out.state)
                    st.rerun()

        c_tog, c_stat = st.columns([1, 1])
        prefer_gemini = c_tog.checkbox(
            "Use Gemini AI Conversational Extraction",
            value=is_gemini_configured(),
            disabled=not is_gemini_configured(),
            key="chat_prefer_gemini",
        )
        status_map = {
            "idle": "Status: Ready for instructions",
            "awaiting_clarification": "Status: Waiting for missing dimensions",
            "generated": "Status: 3D CAD Model Active",
            "error": "Status: Error (last valid CAD preserved)",
        }
        c_stat.caption(status_map.get(state.generation_status, "Status: Ready"))

        with st.container(border=True, height=430):
            for msg in state.messages:
                with st.chat_message(msg.role):
                    st.markdown(msg.content)
                    if msg.role == "assistant" and (msg.revision_number or msg.parser_mode):
                        meta_parts = []
                        if msg.revision_number:
                            meta_parts.append(f"Rev {msg.revision_number:02d}")
                        if msg.intent:
                            meta_parts.append(msg.intent)
                        if msg.parser_mode:
                            meta_parts.append(msg.parser_mode)
                        st.caption(" • ".join(meta_parts))

        # Stream real Gemini response if requested for pure explanation without regenerating CAD
        stream_pending = st.session_state.pop("chat_stream_question_prompt", None)
        if stream_pending and prefer_gemini:
            gen_iter = stream_explanation_with_gemini(state, stream_pending, mat_name)
            if gen_iter is not None:
                with st.chat_message("assistant"):
                    streamed_txt = st.write_stream(gen_iter)
                state.messages[-1].content = str(streamed_txt)
                state.messages[-1].parser_mode = "gemini_stream"
                _persist_chat(state)

        with st.form("chat_prompt_form", clear_on_submit=True):
            prompt_col, btn_col = st.columns([4.2, 1])
            user_prompt = prompt_col.text_input(
                "Describe a design, change, or question",
                placeholder="e.g., Create a plate 120 x 80 x 10 mm with four holes of 8 mm diameter",
                key="chat_user_input",
                label_visibility="collapsed",
            )
            send_clicked = btn_col.form_submit_button("Send", type="primary", width="stretch")

        failed_retry: Optional[str] = st.session_state.get("chat_last_failed_prompt")
        retry_clicked = False
        if failed_retry:
            if st.button(f"Retry Last Prompt ({failed_retry[:40]}...)", key="chat_retry_btn"):
                user_prompt = failed_retry
                retry_clicked = True

        if (send_clicked or retry_clicked) and user_prompt.strip():
            with st.spinner("Step 1/2: Understanding design requirements → Step 2/2: Updating CAD geometry..."):
                outcome: ChatTurnOutcome = process_chat_message(
                    state,
                    user_prompt,
                    prefer_gemini=prefer_gemini,
                    material=mat_name,
                )
            st.session_state["chat_state"] = outcome.state
            if outcome.error_message:
                st.session_state["chat_last_failed_prompt"] = user_prompt
            else:
                st.session_state["chat_last_failed_prompt"] = None
            if outcome.regenerated:
                _sync_workspace_from_chat(outcome.state)
            if outcome.intent == "question" and prefer_gemini and is_gemini_configured():
                st.session_state["chat_stream_question_prompt"] = user_prompt
            _persist_chat(outcome.state)
            st.rerun()

    # ------------------------------------------------------------------
    # RIGHT COLUMN — LIVE 3D PREVIEW, SPECS, REVISIONS & EXPORTS
    # ------------------------------------------------------------------
    with col_studio:
        model = state.last_valid_model
        if model is None:
            with st.container(border=True):
                st.markdown("#### Live 3D CAD Preview")
                st.info(
                    "Describe a mechanical part in chat (for example, *'Create a plate 120 x 80 x 10 mm with four holes of 8 mm diameter'*) "
                    "or pick a Quick-Start template to view the interactive 3D solid here."
                )
        else:
            with st.container(border=True):
                cam = st.radio(
                    "Camera View",
                    ["Isometric", "Front", "Top", "Right Side"],
                    horizontal=True,
                    key="chat_3d_cam",
                )
                fig = build_plotly_mesh_figure(
                    model,
                    show_wireframe=True,
                    show_bbox=True,
                    height=350,
                    camera_preset=cam,
                )
                st.plotly_chart(fig, width="stretch")

            bb = model.bounding_box
            mass_g, mass_kg = estimate_mass(model.volume_mm3, mat_name)
            k1, k2, k3 = st.columns(3)
            with k1:
                render_kpi_card("Volume", f"{model.volume_mm3:,.1f} mm³", "B-Rep Solid")
            with k2:
                render_kpi_card("Envelope", f"{bb.dx:.1f}×{bb.dy:.1f}×{bb.dz:.1f}", "mm (X×Y×Z)")
            with k3:
                render_kpi_card("Est. Mass", f"{mass_g:,.1f} g", mat_name.split("(")[0].strip())

            tab_spec, tab_rev, tab_exp = st.tabs(["Specifications", "Revisions", "Save & Export"])
            with tab_spec:
                spec = state.current_spec
                st.markdown(f"**Part:** {spec.part_name} (`{spec.template.value if spec.template else '-'}`)")
                if state.current_features:
                    st.markdown("**Active Features:**")
                    for feat in state.current_features:
                        st.markdown(f"- {feat}")
                if spec.explicit_requirements:
                    st.caption("Explicit: " + ", ".join(f"{k}={v}" for k, v in spec.explicit_requirements.items()))
                if spec.suggested_defaults:
                    st.caption("Suggested Defaults: " + ", ".join(f"{k}={v}" for k, v in spec.suggested_defaults.items()))
                if st.session_state.get("active_rule_report"):
                    render_rule_badges(st.session_state["active_rule_report"], compact=True)

            with tab_rev:
                if state.revision_stack:
                    df_rev = pd.DataFrame(
                        [
                            {
                                "Rev": f"Rev {r.revision_number:02d}",
                                "Summary": r.summary,
                                "Volume (mm³)": round(r.model.volume_mm3, 2) if r.model else 0.0,
                                "Time": r.timestamp,
                            }
                            for r in state.revision_stack
                        ]
                    )
                    st.dataframe(df_rev, width="stretch", hide_index=True)

            with tab_exp:
                active_rev: Optional[RevisionRecord] = st.session_state.get("active_revision")
                active_wp = st.session_state.get("active_wp")
                if active_rev is not None:
                    if st.button("Save Current Model as Project", width="stretch", key="chat_btn_save_proj"):
                        try:
                            storage = get_storage()
                            proj = storage.create_project(
                                state.current_spec.part_name,
                                active_rev,
                                material=mat_name,
                                description=active_rev.instruction,
                            )
                            state.current_design_id = proj.project_id
                            st.session_state["active_project"] = proj
                            _persist_chat(state)
                            st.success(f"Saved project '{proj.name}' (`{proj.project_id[:10]}`).")
                        except Exception as exc:
                            st.error(f"Save failed: {exc}")

                    if st.button(
                        "Export Verified STEP / STL / DXF / PDF / PNG / ZIP",
                        type="primary",
                        width="stretch",
                        key="chat_btn_export_all",
                    ):
                        try:
                            with st.spinner("Exporting & verifying all 6 formats..."):
                                active_proj: Optional[ProjectRecord] = st.session_state.get("active_project")
                                pid = active_proj.project_id if active_proj is not None else f"chat_{state.conversation_id}"
                                out_dir = get_revision_export_dir(pid, active_rev.revision_number)
                                bundle, drw = export_all_verified(
                                    wp=active_wp,
                                    model=model,
                                    export_dir=out_dir,
                                    revision_number=active_rev.revision_number,
                                )
                                st.session_state["active_export_bundle"] = bundle
                                st.session_state["active_drawing"] = drw
                            st.success("All 6 formats verified!")
                        except Exception as exc:
                            st.error(f"Export failed: {exc}")

                    bundle = st.session_state.get("active_export_bundle")
                    if bundle is not None:
                        d1, d2, d3 = st.columns(3)
                        for fmt, col in (("STEP", d1), ("STL", d2), ("DXF", d3)):
                            st_f = bundle.files[fmt]
                            if st_f.verified and Path(st_f.path).exists():
                                with open(st_f.path, "rb") as fh:
                                    col.download_button(fmt, data=fh.read(), file_name=Path(st_f.path).name, width="stretch", key=f"chat_dl_{fmt}")
                        if bundle.zip_path and Path(bundle.zip_path).exists():
                            with open(bundle.zip_path, "rb") as zf:
                                st.download_button(
                                    f"Download Verified ZIP ({bundle.zip_size_bytes:,} bytes)",
                                    data=zf.read(),
                                    file_name=Path(bundle.zip_path).name,
                                    mime="application/zip",
                                    width="stretch",
                                    key="chat_dl_zip",
                                )
                    b1, b2, b3 = st.columns(3)
                    b1.button("Feature Tools", width="stretch", key="chat_nav_ft", on_click=navigate_to, args=("CAD Feature Tools",))
                    b2.button("Engineering Drawing", width="stretch", key="chat_nav_draw", on_click=navigate_to, args=("Engineering Drawing",))
                    b3.button("Export Centre", width="stretch", key="chat_nav_exp", on_click=navigate_to, args=("Export Centre",))

    render_disclaimer(load_rules_config().get("disclaimer", ""))
