"""Page 5: Advisory Design Rule Checker."""

from __future__ import annotations

from typing import Optional

import streamlit as st

from app.ui.components import (
    render_empty_state,
    render_header,
    render_kpi_card,
    render_rule_badges,
    render_section_header,
)
from core.materials import get_din6885_advisory
from core.rules import evaluate_design_rules
from core.schemas import CADModelResult, RevisionRecord, TemplateType


def render_page() -> None:
    render_header(
        "Design Rule Checker",
        "Automated YAML-configurable manufacturing advisories (config/design_rules.yaml). Informational workshop checks only — not engineering certification.",
    )

    rev: Optional[RevisionRecord] = st.session_state.get("active_revision")
    model: Optional[CADModelResult] = st.session_state.get("active_model")
    if rev is None or model is None:
        render_empty_state(
            "No Active CAD Model to Inspect",
            "Generate a 3D CAD model first to run automated design-for-manufacturing rule checks.",
            cta_label="Go to AI Text-to-CAD",
            cta_page="AI Text-to-CAD",
            key_prefix="rules",
        )
        return

    report = evaluate_design_rules(rev.template, rev.parameters, model=model)
    st.session_state["active_rule_report"] = report

    # Validation Summary KPIs
    render_section_header("SUMMARY", "Validation Summary")
    s1, s2, s3, s4 = st.columns(4)
    with s1:
        render_kpi_card("Overall Status", report.overall_status.value, f"{rev.part_name} (Rev {rev.revision_number:02d})")
    with s2:
        render_kpi_card("Green (Pass)", str(report.green_count), "Checks within recommended limits")
    with s3:
        render_kpi_card("Yellow (Warning)", str(report.yellow_count), "Advisory review recommended")
    with s4:
        render_kpi_card("Red (Error)", str(report.red_count), "Critical geometry or rule failure")

    if rev.template == TemplateType.SHAFT and isinstance(rev.parameters.get("diameter"), (int, float)):
        din_adv = get_din6885_advisory(float(rev.parameters["diameter"]))
        if din_adv:
            st.info(din_adv)

    render_section_header("RULES", "Rule Descriptions & Manufacturing Recommendations")
    render_rule_badges(report, compact=False)
