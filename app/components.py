"""Compatibility re-export of shared UI components from app.ui.components."""

from app.ui.components import (
    build_plotly_mesh_figure,
    render_disclaimer,
    render_empty_state,
    render_header,
    render_kpi_card,
    render_rule_badges,
    render_section_header,
)

__all__ = [
    "build_plotly_mesh_figure",
    "render_disclaimer",
    "render_empty_state",
    "render_header",
    "render_kpi_card",
    "render_rule_badges",
    "render_section_header",
]
