"""Shared Streamlit UI rendering components for CADGEN AI."""

from __future__ import annotations

import html
from typing import Optional

import numpy as np
import plotly.graph_objects as go
import streamlit as st

from app.ui.state import BRAND_NAME, BRAND_TAGLINE, navigate_to
from core.schemas import CADModelResult, RuleCheckReport, RuleSeverity


def render_header(title: str, subtitle: str, kicker: str = f"{BRAND_NAME} — {BRAND_TAGLINE}") -> None:
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    safe_kicker = html.escape(kicker)
    st.markdown(
        f"""
        <div class="cadgen-header">
            <div class="cadgen-header-kicker" style="color:#93C5FD !important;">{safe_kicker}</div>
            <h1 style="color:#FFFFFF !important;">{safe_title}</h1>
            <p style="color:#E2E8F0 !important;">{safe_sub}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_section_header(badge: str, title: str) -> None:
    st.markdown(
        f"""
        <div class="section-header-bar">
            <span class="section-pill">{html.escape(badge)}</span>
            <span class="section-title">{html.escape(title)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(label: str, value: str, sub: str = "") -> None:
    st.markdown(
        f"""
        <div class="kpi-card">
            <div class="kpi-label">{html.escape(label)}</div>
            <div class="kpi-value">{html.escape(value)}</div>
            <div class="kpi-sub">{html.escape(sub)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_disclaimer(text: str) -> None:
    st.markdown(
        f"""
        <div class="disclaimer-box">
            <strong>Engineering Notice:</strong> {html.escape(text)}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state(
    title: str,
    description: str,
    cta_label: Optional[str] = None,
    cta_page: Optional[str] = None,
    key_prefix: str = "empty",
) -> None:
    with st.container(border=True):
        st.markdown(f"#### {title}")
        st.caption(description)
        if cta_label and cta_page:
            st.button(
                cta_label,
                type="primary",
                key=f"{key_prefix}_cta",
                on_click=navigate_to,
                args=(cta_page,),
            )


_CAMERA_PRESETS = {
    "Isometric": dict(eye=dict(x=1.45, y=-1.45, z=1.15)),
    "Front": dict(eye=dict(x=0.0, y=-2.25, z=0.05)),
    "Top": dict(eye=dict(x=0.0, y=-0.01, z=2.35)),
    "Right Side": dict(eye=dict(x=2.25, y=0.0, z=0.05)),
}


def build_plotly_mesh_figure(
    model: CADModelResult,
    show_wireframe: bool = False,
    show_bbox: bool = False,
    height: int = 500,
    camera_preset: str = "Isometric",
) -> go.Figure:
    """Create interactive Plotly Mesh3d figure from trimesh-loaded STL vertices/faces."""
    fig = go.Figure()

    if model.mesh and model.mesh.vertices and model.mesh.faces:
        verts = np.array(model.mesh.vertices)
        faces = np.array(model.mesh.faces)

        fig.add_trace(
            go.Mesh3d(
                x=verts[:, 0],
                y=verts[:, 1],
                z=verts[:, 2],
                i=faces[:, 0],
                j=faces[:, 1],
                k=faces[:, 2],
                color="#2563EB",
                opacity=0.92 if not show_wireframe else 0.58,
                flatshading=True,
                lighting=dict(ambient=0.58, diffuse=0.82, specular=0.35, roughness=0.38),
                lightposition=dict(x=100, y=150, z=200),
                name=model.part_name,
            )
        )

        if show_wireframe:
            edge_x, edge_y, edge_z = [], [], []
            step = max(1, len(faces) // 3500)
            for tri in faces[::step]:
                p0, p1, p2 = verts[tri[0]], verts[tri[1]], verts[tri[2]]
                for a, b in ((p0, p1), (p1, p2), (p2, p0)):
                    edge_x.extend([a[0], b[0], None])
                    edge_y.extend([a[1], b[1], None])
                    edge_z.extend([a[2], b[2], None])
            fig.add_trace(
                go.Scatter3d(
                    x=edge_x,
                    y=edge_y,
                    z=edge_z,
                    mode="lines",
                    line=dict(color="#14213D", width=1.5),
                    name="Mesh Edges",
                )
            )

    if show_bbox:
        bb = model.bounding_box
        corners = [
            (bb.xmin, bb.ymin, bb.zmin),
            (bb.xmax, bb.ymin, bb.zmin),
            (bb.xmax, bb.ymax, bb.zmin),
            (bb.xmin, bb.ymax, bb.zmin),
            (bb.xmin, bb.ymin, bb.zmax),
            (bb.xmax, bb.ymin, bb.zmax),
            (bb.xmax, bb.ymax, bb.zmax),
            (bb.xmin, bb.ymax, bb.zmax),
        ]
        edges_idx = [
            (0, 1), (1, 2), (2, 3), (3, 0),
            (4, 5), (5, 6), (6, 7), (7, 4),
            (0, 4), (1, 5), (2, 6), (3, 7),
        ]
        bx, by, bz = [], [], []
        for i0, i1 in edges_idx:
            bx.extend([corners[i0][0], corners[i1][0], None])
            by.extend([corners[i0][1], corners[i1][1], None])
            bz.extend([corners[i0][2], corners[i1][2], None])
        fig.add_trace(
            go.Scatter3d(
                x=bx,
                y=by,
                z=bz,
                mode="lines",
                line=dict(color="#DC2626", width=3, dash="dash"),
                name="Bounding Box",
            )
        )

    camera = _CAMERA_PRESETS.get(camera_preset, _CAMERA_PRESETS["Isometric"])
    fig.update_layout(
        height=height,
        margin=dict(l=0, r=0, t=28, b=0),
        paper_bgcolor="#FFFFFF",
        scene=dict(
            aspectmode="data",
            camera=camera,
            xaxis=dict(title="X (mm)", backgroundcolor="#F5F7FB", gridcolor="#CBD5E1"),
            yaxis=dict(title="Y (mm)", backgroundcolor="#F5F7FB", gridcolor="#CBD5E1"),
            zaxis=dict(title="Z (mm)", backgroundcolor="#F5F7FB", gridcolor="#CBD5E1"),
        ),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0),
    )
    return fig


def render_rule_badges(report: RuleCheckReport, compact: bool = False) -> None:
    overall_cls = {
        RuleSeverity.GREEN: "badge-green",
        RuleSeverity.YELLOW: "badge-yellow",
        RuleSeverity.RED: "badge-red",
    }[report.overall_status]

    st.markdown(
        f"""
        <div style="margin-bottom:10px;">
            <span class="badge {overall_cls}">OVERALL: {report.overall_status.value}</span>
            <span class="badge badge-green">GREEN: {report.green_count}</span>
            <span class="badge badge-yellow">YELLOW: {report.yellow_count}</span>
            <span class="badge badge-red">RED: {report.red_count}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    for item in report.checks:
        cls = {
            RuleSeverity.GREEN: "badge-green",
            RuleSeverity.YELLOW: "badge-yellow",
            RuleSeverity.RED: "badge-red",
        }[item.severity]
        if compact and item.severity == RuleSeverity.GREEN:
            st.markdown(
                f"<div style='margin-bottom:4px;'><span class='badge {cls}'>{item.severity.value}</span> "
                f"<strong>{html.escape(item.title)}</strong> — {html.escape(item.measured)}</div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f"""
                <div class="eng-card" style="padding:12px 14px; margin-bottom:8px;">
                    <div>
                        <span class="badge {cls}">{item.severity.value}</span>
                        <strong>{html.escape(item.title)}</strong>
                        <span style="color:#64748B;font-size:0.8rem;">({html.escape(item.rule_id)})</span>
                    </div>
                    <div style="font-size:0.86rem; margin-top:6px; line-height:1.5;">
                        <strong>Measured:</strong> {html.escape(item.measured)} &nbsp;|&nbsp;
                        <strong>Threshold:</strong> {html.escape(item.threshold)}<br/>
                        <strong>Assessment:</strong> {html.escape(item.reason)}<br/>
                        <strong>Recommendation:</strong> {html.escape(item.suggested_fix)}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
    render_disclaimer(report.disclaimer)
