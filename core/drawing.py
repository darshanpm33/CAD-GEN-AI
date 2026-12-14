"""2D Engineering Drawing generator derived directly from the 3D CadQuery solid.

Uses OpenCASCADE HLR (Hidden Line Removal) projection for Front, Top, Right Side,
and Isometric views, exports DXF with real ezdxf DIMENSION entities, centerlines,
notes, and title block, and renders PDF + PNG previews via matplotlib.
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cadquery as cq
import ezdxf
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.enums import TextEntityAlignment
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from OCP.BRepLib import BRepLib
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape

from core.schemas import (
    CADModelResult,
    DrawingDimensionCheck,
    DrawingResult,
    TemplateType,
)


_VIEW_SPECS: List[Tuple[str, Tuple[float, float, float], Tuple[float, float, float]]] = [
    ("front", (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    ("top", (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    ("side", (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    ("iso", (1.0, -1.0, 1.0), (1.0, 1.0, 0.0)),
]


def _sample_shape_polylines(topo_shape: Any) -> List[List[Tuple[float, float]]]:
    if topo_shape is None or topo_shape.IsNull():
        return []
    BRepLib.BuildCurves3d_s(topo_shape)
    cq_shape = cq.Shape.cast(topo_shape)
    polylines: List[List[Tuple[float, float]]] = []
    for edge in cq_shape.Edges():
        gtype = edge.geomType()
        if gtype == "LINE":
            p0 = edge.startPoint()
            p1 = edge.endPoint()
            polylines.append([(p0.x, p0.y), (p1.x, p1.y)])
        else:
            n = 73  # divisible by 4 intervals -> hits 0, 90, 180, 270 deg cleanly
            pts: List[Tuple[float, float]] = []
            for i in range(n):
                t = i / (n - 1)
                p = edge.positionAt(t)
                pts.append((p.x, p.y))
            if len(pts) >= 2:
                polylines.append(pts)
    return polylines


def project_solid_hlr(
    wp: cq.Workplane,
) -> Dict[str, Dict[str, Any]]:
    """Run OpenCASCADE HLR projection on the 3D solid for Front, Top, Side, Isometric views."""
    raw_shape = wp.val().wrapped
    views: Dict[str, Dict[str, Any]] = {}

    for name, dir_vec, vx_vec in _VIEW_SPECS:
        algo = HLRBRep_Algo()
        algo.Add(raw_shape)
        ax2 = gp_Ax2(gp_Pnt(0.0, 0.0, 0.0), gp_Dir(*dir_vec), gp_Dir(*vx_vec))
        algo.Projector(HLRAlgo_Projector(ax2))
        algo.Update()
        algo.Hide()

        hlr = HLRBRep_HLRToShape(algo)
        visible_polys: List[List[Tuple[float, float]]] = []
        for comp in (hlr.VCompound(), hlr.OutLineVCompound()):
            visible_polys.extend(_sample_shape_polylines(comp))

        hidden_polys: List[List[Tuple[float, float]]] = []
        for comp in (hlr.HCompound(), hlr.OutLineHCompound()):
            hidden_polys.extend(_sample_shape_polylines(comp))

        all_pts = [pt for poly in visible_polys for pt in poly]
        if not all_pts:
            all_pts = [pt for poly in hidden_polys for pt in poly]
        if all_pts:
            xs = [p[0] for p in all_pts]
            ys = [p[1] for p in all_pts]
            xmin, xmax = min(xs), max(xs)
            ymin, ymax = min(ys), max(ys)
        else:
            xmin = xmax = ymin = ymax = 0.0

        views[name] = {
            "visible": visible_polys,
            "hidden": hidden_polys,
            "xmin": xmin,
            "xmax": xmax,
            "ymin": ymin,
            "ymax": ymax,
            "width": xmax - xmin,
            "height": ymax - ymin,
        }

    return views


def _choose_engineering_scale(
    front_w: float, front_h: float, top_h: float, side_w: float, iso_w: float, iso_h: float
) -> Tuple[float, str]:
    candidates = [
        (2.0, "2:1"),
        (1.0, "1:1"),
        (0.5, "1:2"),
        (0.25, "1:4"),
        (0.2, "1:5"),
        (0.1, "1:10"),
        (0.05, "1:20"),
    ]
    # Usable layout box inside A3 (420 x 297): roughly 330 x 175 mm with padding for dims
    for factor, label in candidates:
        total_w = factor * (max(front_w, 1.0) + max(side_w, iso_w, 1.0))
        total_h = factor * (max(front_h, 1.0) + max(top_h, iso_h, 1.0))
        if total_w <= 270.0 and total_h <= 155.0:
            return factor, label
    return 0.02, "1:50"


def _setup_dxf_document() -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM

    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[0.6, 0.4, -0.2])
    if "CENTER" not in doc.linetypes:
        doc.linetypes.add("CENTER", pattern=[1.25, 0.8, -0.15, 0.15, -0.15])

    doc.layers.add("VISIBLE", color=7, lineweight=35)
    doc.layers.add("HIDDEN", color=8, linetype="DASHED", lineweight=18)
    doc.layers.add("CENTER", color=1, linetype="CENTER", lineweight=18)
    doc.layers.add("DIMENSIONS", color=5, lineweight=18)
    doc.layers.add("TITLE_BLOCK", color=7, lineweight=25)
    doc.layers.add("TEXT", color=7, lineweight=18)
    return doc


def _draw_view_polylines(
    msp: Any,
    view: Dict[str, Any],
    origin_x: float,
    origin_y: float,
    scale: float,
    include_hidden: bool = True,
) -> Tuple[float, float, float, float]:
    """Place a projected view so its bottom-left corner starts at (origin_x, origin_y)."""
    vx0 = view["xmin"]
    vy0 = view["ymin"]

    def tx(pt: Tuple[float, float]) -> Tuple[float, float]:
        return (origin_x + (pt[0] - vx0) * scale, origin_y + (pt[1] - vy0) * scale)

    for poly in view["visible"]:
        pts = [tx(p) for p in poly]
        if len(pts) == 2:
            msp.add_line(pts[0], pts[1], dxfattribs={"layer": "VISIBLE"})
        elif len(pts) > 2:
            msp.add_lwpolyline(pts, dxfattribs={"layer": "VISIBLE"})

    if include_hidden:
        for poly in view["hidden"]:
            pts = [tx(p) for p in poly]
            if len(pts) == 2:
                msp.add_line(pts[0], pts[1], dxfattribs={"layer": "HIDDEN"})
            elif len(pts) > 2:
                msp.add_lwpolyline(pts, dxfattribs={"layer": "HIDDEN"})

    w = view["width"] * scale
    h = view["height"] * scale
    return (origin_x, origin_y, origin_x + w, origin_y + h)


def _add_dim_linear(
    msp: Any,
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    base: Tuple[float, float],
    angle: float,
    dimlfac: float,
    text_prefix: str = "",
) -> Tuple[float, Any]:
    override = {
        "dimtxt": 3.5,
        "dimasz": 2.4,
        "dimexe": 1.5,
        "dimexo": 1.0,
        "dimdec": 2,
        "dimlfac": dimlfac,
        "dimclrd": 5,
        "dimclre": 5,
        "dimclrt": 5,
    }
    text = f"{text_prefix}<>" if text_prefix else "<>"
    dim = msp.add_linear_dim(
        base=base,
        p1=p1,
        p2=p2,
        angle=angle,
        text=text,
        dimstyle="EZDXF",
        override=override,
        dxfattribs={"layer": "DIMENSIONS"},
    )
    dim.render()
    # get_measurement() returns the exact geometric distance in modelspace DXF units; multiply by dimlfac for true mm
    actual_dx = float(dim.dimension.get_measurement())
    measured_mm = round(actual_dx * dimlfac, 3)
    return measured_mm, dim


def _add_centerlines(
    msp: Any,
    model: CADModelResult,
    front_box: Tuple[float, float, float, float],
    top_box: Tuple[float, float, float, float],
    side_box: Tuple[float, float, float, float],
    scale: float,
) -> None:
    fx0, fy0, fx1, fy1 = front_box
    tx0, ty0, tx1, ty1 = top_box
    sx0, sy0, sx1, sy1 = side_box
    ext = 4.0

    if model.template in (TemplateType.SHAFT, TemplateType.STEPPED_SHAFT):
        # Axial centerlines on front and top views, crosshairs on side circle
        f_cy = (fy0 + fy1) / 2.0
        t_cy = (ty0 + ty1) / 2.0
        s_cx = (sx0 + sx1) / 2.0
        s_cy = (sy0 + sy1) / 2.0
        msp.add_line((fx0 - ext, f_cy), (fx1 + ext, f_cy), dxfattribs={"layer": "CENTER"})
        msp.add_line((tx0 - ext, t_cy), (tx1 + ext, t_cy), dxfattribs={"layer": "CENTER"})
        msp.add_line((sx0 - ext, s_cy), (sx1 + ext, s_cy), dxfattribs={"layer": "CENTER"})
        msp.add_line((s_cx, sy0 - ext), (s_cx, sy1 + ext), dxfattribs={"layer": "CENTER"})

    elif model.template == TemplateType.CIRCULAR_FLANGE:
        pcd = float(model.parameters["bolt_circle_diameter"])
        t_cx = (tx0 + tx1) / 2.0
        t_cy = (ty0 + ty1) / 2.0
        msp.add_line((tx0 - ext, t_cy), (tx1 + ext, t_cy), dxfattribs={"layer": "CENTER"})
        msp.add_line((t_cx, ty0 - ext), (t_cx, ty1 + ext), dxfattribs={"layer": "CENTER"})
        msp.add_circle((t_cx, t_cy), radius=(pcd / 2.0) * scale, dxfattribs={"layer": "CENTER"})
        f_cx = (fx0 + fx1) / 2.0
        msp.add_line((f_cx, fy0 - ext), (f_cx, fy1 + ext), dxfattribs={"layer": "CENTER"})

    elif model.template == TemplateType.MOUNTING_PLATE:
        params = model.parameters
        length = float(params["length"])
        width = float(params["width"])
        ox = float(params["hole_edge_offset_x"])
        oy = float(params["hole_edge_offset_y"])
        hc = int(params.get("hole_count", 4))
        hd = float(params["hole_diameter"])
        r_cross = max(hd * scale * 0.8, 4.0)

        # Symmetry centerlines on top view
        t_cx = (tx0 + tx1) / 2.0
        t_cy = (ty0 + ty1) / 2.0
        msp.add_line((tx0 - ext, t_cy), (tx1 + ext, t_cy), dxfattribs={"layer": "CENTER"})
        msp.add_line((t_cx, ty0 - ext), (t_cx, ty1 + ext), dxfattribs={"layer": "CENTER"})

        # Hole crosshairs on top view
        hx_list = [ox * scale, (length - ox) * scale]
        hy_list = [oy * scale, (width - oy) * scale] if hc == 4 else [(width / 2.0) * scale]
        for hx in hx_list:
            for hy in hy_list:
                cx = tx0 + hx
                cy = ty0 + hy
                msp.add_line((cx - r_cross, cy), (cx + r_cross, cy), dxfattribs={"layer": "CENTER"})
                msp.add_line((cx, cy - r_cross), (cx, cy + r_cross), dxfattribs={"layer": "CENTER"})

    else:
        # Generic symmetry centerline on front & top views
        f_cx = (fx0 + fx1) / 2.0
        t_cx = (tx0 + tx1) / 2.0
        t_cy = (ty0 + ty1) / 2.0
        msp.add_line((f_cx, fy0 - ext), (f_cx, fy1 + ext), dxfattribs={"layer": "CENTER"})
        msp.add_line((tx0 - ext, t_cy), (tx1 + ext, t_cy), dxfattribs={"layer": "CENTER"})
        msp.add_line((t_cx, ty0 - ext), (t_cx, ty1 + ext), dxfattribs={"layer": "CENTER"})


def _draw_sheet_and_title_block(
    msp: Any,
    model: CADModelResult,
    scale_label: str,
    revision_number: int,
) -> Dict[str, str]:
    # A3 landscape frame: 420 x 297 mm, inner border 10..410 x 10..287
    msp.add_lwpolyline([(10, 10), (410, 10), (410, 287), (10, 287)], close=True, dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_lwpolyline([(13, 13), (407, 13), (407, 284), (13, 284)], close=True, dxfattribs={"layer": "TITLE_BLOCK"})

    # Title block box (bottom right: 250..407, 13..53)
    tb_x0, tb_y0, tb_x1, tb_y1 = 250.0, 13.0, 407.0, 53.0
    msp.add_lwpolyline(
        [(tb_x0, tb_y0), (tb_x1, tb_y0), (tb_x1, tb_y1), (tb_x0, tb_y1)],
        close=True,
        dxfattribs={"layer": "TITLE_BLOCK"},
    )
    msp.add_line((tb_x0, 39.0), (tb_x1, 39.0), dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_line((tb_x0, 26.0), (tb_x1, 26.0), dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_line((328.0, tb_y0), (328.0, 39.0), dxfattribs={"layer": "TITLE_BLOCK"})

    today_str = date.today().isoformat()
    rev_str = f"REV {revision_number:02d}"
    title_block = {
        "part_name": model.part_name,
        "template": model.template.value,
        "scale": scale_label,
        "units": "mm",
        "revision": rev_str,
        "date": today_str,
        "generator": "CADGEN AI",
    }

    def add_txt(txt: str, x: float, y: float, h: float = 3.2, layer: str = "TEXT"):
        msp.add_text(txt, height=h, dxfattribs={"layer": layer}).set_placement(
            (x, y), align=TextEntityAlignment.MIDDLE_LEFT
        )

    add_txt(f"PART: {model.part_name[:34]}", tb_x0 + 3.0, 46.0, h=3.8)
    add_txt(f"SCALE: {scale_label}", tb_x0 + 3.0, 32.5, h=3.0)
    add_txt("UNITS: mm", 331.0, 32.5, h=3.0)
    add_txt(f"REVISION: {rev_str}", tb_x0 + 3.0, 19.5, h=3.0)
    add_txt(f"DATE: {today_str} | CADGEN AI", 331.0, 19.5, h=2.6)

    # Engineering notes (bottom left)
    add_txt("ENGINEERING NOTES:", 16.0, 46.0, h=3.0)
    add_txt("1. ALL DIMENSIONS ARE IN MILLIMETERS (mm) UNLESS NOTED.", 16.0, 40.0, h=2.5)
    add_txt("2. 2D PROJECTIONS DERIVED FROM DETERMINISTIC 3D CADQUERY SOLID (HLR).", 16.0, 34.5, h=2.5)
    add_txt("3. PROTOTYPE DRAWING — VERIFY TOLERANCES & MATERIAL SPECS BEFORE MACHINING.", 16.0, 29.0, h=2.5)
    add_txt(f"4. 3D VOLUME: {model.volume_mm3:.2f} mm3 | AREA: {model.surface_area_mm2:.2f} mm2", 16.0, 23.5, h=2.5)

    return title_block


def generate_engineering_drawing(
    wp: cq.Workplane,
    model: CADModelResult,
    output_dir: Path,
    revision_number: int = 1,
    file_stem: str = "drawing",
) -> DrawingResult:
    """Create 2D orthographic + isometric engineering drawing DXF, PDF, and PNG preview."""
    output_dir.mkdir(parents=True, exist_ok=True)
    dxf_path = output_dir / f"{file_stem}.dxf"
    pdf_path = output_dir / f"{file_stem}.pdf"
    png_path = output_dir / f"{file_stem}.png"

    views = project_solid_hlr(wp)
    front = views["front"]
    top = views["top"]
    side = views["side"]
    iso = views["iso"]

    scale, scale_label = _choose_engineering_scale(
        front["width"], front["height"], top["height"], side["width"], iso["width"], iso["height"]
    )
    dimlfac = 1.0 / scale

    doc = _setup_dxf_document()
    msp = doc.modelspace()

    # Place views cleanly inside A3 usable region (X: 25..395, Y: 75..272)
    fx0 = 36.0
    fy0 = 84.0
    front_box = _draw_view_polylines(msp, front, fx0, fy0, scale, include_hidden=True)

    # Top view directly above Front view (aligned along X!)
    tx0 = fx0
    ty0 = max(front_box[3] + 32.0, 165.0)
    top_box = _draw_view_polylines(msp, top, tx0, ty0, scale, include_hidden=True)

    # Right Side view directly to the right of Front view (aligned along Y!)
    sx0 = max(front_box[2] + 42.0, 220.0)
    sy0 = fy0
    side_box = _draw_view_polylines(msp, side, sx0, sy0, scale, include_hidden=True)

    # Isometric view in top-right quadrant
    ix0 = max(sx0, 235.0)
    iy0 = max(top_box[1], 165.0)
    iso_box = _draw_view_polylines(msp, iso, ix0, iy0, scale * 0.9, include_hidden=False)

    # View titles (centered cleanly under each view away from corner extension lines)
    for label, (vx0, vy0, vx1, _) in [
        ("FRONT VIEW", front_box),
        ("TOP VIEW", top_box),
        ("RIGHT SIDE VIEW", side_box),
        ("ISOMETRIC VIEW", iso_box),
    ]:
        msp.add_text(label, height=3.2, dxfattribs={"layer": "TEXT"}).set_placement(
            ((vx0 + vx1) / 2.0, vy0 - 7.5), align=TextEntityAlignment.MIDDLE_CENTER
        )

    _add_centerlines(msp, model, front_box, top_box, side_box, scale)

    # Add real DIMENSION entities derived from actual view extents & verified against 3D solid bbox
    dim_checks: List[DrawingDimensionCheck] = []
    bbox = model.bounding_box

    # Overall X length on Front view
    m_x, _ = _add_dim_linear(
        msp,
        p1=(front_box[0], front_box[1]),
        p2=(front_box[2], front_box[1]),
        base=(front_box[0], front_box[1] - 18.0),
        angle=0.0,
        dimlfac=dimlfac,
    )
    dim_checks.append(
        DrawingDimensionCheck(
            label="Overall Length (X)",
            drawing_value_mm=m_x,
            model_value_mm=bbox.dx,
            matches=abs(m_x - bbox.dx) <= 0.25,
        )
    )

    # Overall Z height on Front view (or diameter for shaft/stepped shaft)
    prefix_z = "Ø" if model.template in (TemplateType.SHAFT, TemplateType.STEPPED_SHAFT) else ""
    m_z, _ = _add_dim_linear(
        msp,
        p1=(front_box[2], front_box[1]),
        p2=(front_box[2], front_box[3]),
        base=(front_box[2] + 15.0, front_box[1]),
        angle=90.0,
        dimlfac=dimlfac,
        text_prefix=prefix_z,
    )
    dim_checks.append(
        DrawingDimensionCheck(
            label="Overall Height/Dia (Z)",
            drawing_value_mm=m_z,
            model_value_mm=bbox.dz,
            matches=abs(m_z - bbox.dz) <= 0.25,
        )
    )

    # Overall Y width on Top view
    prefix_y = "Ø" if model.template in (TemplateType.SHAFT, TemplateType.STEPPED_SHAFT, TemplateType.CIRCULAR_FLANGE) else ""
    m_y, _ = _add_dim_linear(
        msp,
        p1=(top_box[2], top_box[1]),
        p2=(top_box[2], top_box[3]),
        base=(top_box[2] + 15.0, top_box[1]),
        angle=90.0,
        dimlfac=dimlfac,
        text_prefix=prefix_y,
    )
    dim_checks.append(
        DrawingDimensionCheck(
            label="Overall Width/Dia (Y)",
            drawing_value_mm=m_y,
            model_value_mm=bbox.dy,
            matches=abs(m_y - bbox.dy) <= 0.25,
        )
    )

    # Feature-specific dimension callout on drawing
    params = model.parameters
    if model.template == TemplateType.SHAFT and bool(params.get("has_keyway")):
        kw_l = float(params["keyway_length"])
        kw_w = float(params["keyway_width"])
        kw_off = float(params["keyway_offset"])
        # Keyway length dimension on Top view
        p1_kw = (top_box[0] + kw_off * scale, top_box[3])
        p2_kw = (top_box[0] + (kw_off + kw_l) * scale, top_box[3])
        m_kwl, _ = _add_dim_linear(
            msp, p1=p1_kw, p2=p2_kw, base=(p1_kw[0], top_box[3] + 12.0), angle=0.0, dimlfac=dimlfac
        )
        dim_checks.append(
            DrawingDimensionCheck(
                label="Keyway Length",
                drawing_value_mm=m_kwl,
                model_value_mm=kw_l,
                matches=abs(m_kwl - kw_l) <= 0.25,
            )
        )
        # Keyway offset dimension from shaft left end
        if kw_off > 0.0:
            m_kwo, _ = _add_dim_linear(
                msp,
                p1=(top_box[0], top_box[3]),
                p2=p1_kw,
                base=(top_box[0], top_box[3] + 22.0),
                angle=0.0,
                dimlfac=dimlfac,
            )
            dim_checks.append(
                DrawingDimensionCheck(
                    label="Keyway Offset",
                    drawing_value_mm=m_kwo,
                    model_value_mm=kw_off,
                    matches=abs(m_kwo - kw_off) <= 0.25,
                )
            )
        # Keyway width note on top view
        msp.add_text(
            f"KEYWAY: {kw_w:g}W x {float(params['keyway_depth']):g}D x {kw_l:g}L mm",
            height=2.8,
            dxfattribs={"layer": "DIMENSIONS"},
        ).set_placement(((top_box[0] + top_box[2]) / 2.0, top_box[1] - 14.5), align=TextEntityAlignment.MIDDLE_CENTER)

    elif model.template == TemplateType.STEPPED_SHAFT:
        l1 = float(params["length_1"])
        d1 = float(params["diameter_1"])
        l2 = float(params["length_2"])
        d2 = float(params["diameter_2"])
        note_txt = f"STAGE 1: Ø{d1:g}x{l1:g}L | STAGE 2: Ø{d2:g}x{l2:g}L mm"
        if bool(params.get("has_keyway")):
            kw_l = float(params["keyway_length"])
            kw_w = float(params["keyway_width"])
            kw_d = float(params["keyway_depth"])
            kw_off = float(params["keyway_offset"])
            p1_kw = (top_box[0] + kw_off * scale, top_box[3])
            p2_kw = (top_box[0] + (kw_off + kw_l) * scale, top_box[3])
            m_kwl, _ = _add_dim_linear(
                msp, p1=p1_kw, p2=p2_kw, base=(p1_kw[0], top_box[3] + 12.0), angle=0.0, dimlfac=dimlfac
            )
            dim_checks.append(
                DrawingDimensionCheck(
                    label="Keyway Length",
                    drawing_value_mm=m_kwl,
                    model_value_mm=kw_l,
                    matches=abs(m_kwl - kw_l) <= 0.25,
                )
            )
            note_txt += f" | KW {kw_w:g}Wx{kw_d:g}Dx{kw_l:g}L"
        msp.add_text(
            note_txt,
            height=2.6,
            dxfattribs={"layer": "DIMENSIONS"},
        ).set_placement(((top_box[0] + top_box[2]) / 2.0, top_box[1] - 14.5), align=TextEntityAlignment.MIDDLE_CENTER)

    elif model.template == TemplateType.CIRCULAR_FLANGE:
        od = float(params["outer_diameter"])
        bore = float(params["bore_diameter"])
        pcd = float(params["bolt_circle_diameter"])
        hd = float(params["hole_diameter"])
        hc = int(params.get("hole_count", 4))
        msp.add_text(
            f"OD Ø{od:g} | BORE Ø{bore:g} | {hc}x Ø{hd:g} ON PCD Ø{pcd:g} mm",
            height=2.6,
            dxfattribs={"layer": "DIMENSIONS"},
        ).set_placement(((top_box[0] + top_box[2]) / 2.0, top_box[1] - 14.5), align=TextEntityAlignment.MIDDLE_CENTER)

    elif model.template == TemplateType.MOUNTING_PLATE:
        ox = float(params["hole_edge_offset_x"])
        hd = float(params["hole_diameter"])
        hc = int(params.get("hole_count", 4))
        p_edge = (top_box[0], top_box[3])
        p_hole = (top_box[0] + ox * scale, top_box[3])
        m_ox, _ = _add_dim_linear(
            msp, p1=p_edge, p2=p_hole, base=(top_box[0], top_box[3] + 12.0), angle=0.0, dimlfac=dimlfac
        )
        dim_checks.append(
            DrawingDimensionCheck(
                label="Hole Edge Offset X",
                drawing_value_mm=m_ox,
                model_value_mm=ox,
                matches=abs(m_ox - ox) <= 0.25,
            )
        )
        msp.add_text(
            f"{hc}x THRU HOLES Ø{hd:g} mm",
            height=2.8,
            dxfattribs={"layer": "DIMENSIONS"},
        ).set_placement(((top_box[0] + top_box[2]) / 2.0, top_box[1] - 14.5), align=TextEntityAlignment.MIDDLE_CENTER)

    elif model.template == TemplateType.SKETCH_2D:
        depth_v = float(params.get("extrusion_depth", bbox.dz))
        prof_cnt = int(params.get("profile_count", 1))
        h_cnt = int(params.get("hole_count", 0))
        msp.add_text(
            f"2D->3D EXTRUDE {depth_v:g} mm | {prof_cnt} PROFILE(S) | {h_cnt} HOLE(S)",
            height=2.6,
            dxfattribs={"layer": "DIMENSIONS"},
        ).set_placement(((top_box[0] + top_box[2]) / 2.0, top_box[1] - 14.5), align=TextEntityAlignment.MIDDLE_CENTER)

    elif model.template == TemplateType.CUSTOM_CAD:
        p_cnt = int(params.get("primitive_count", 1))
        f_cnt = int(params.get("feature_count", 0))
        msp.add_text(
            f"CUSTOM CAD | {p_cnt} PRIMITIVE(S) | {f_cnt} FEATURE(S) | UNITS: mm",
            height=2.6,
            dxfattribs={"layer": "DIMENSIONS"},
        ).set_placement(((top_box[0] + top_box[2]) / 2.0, top_box[1] - 14.5), align=TextEntityAlignment.MIDDLE_CENTER)

    title_block = _draw_sheet_and_title_block(msp, model, scale_label, revision_number)
    doc.saveas(str(dxf_path))

    # Render DXF to PDF and PNG via matplotlib backend with crisp light engineering paper styling
    _render_dxf_to_pdf_and_png(doc, pdf_path, png_path)

    dim_entities = [e for e in msp if e.dxftype() == "DIMENSION"]
    all_match = all(c.matches for c in dim_checks)

    return DrawingResult(
        dxf_path=str(dxf_path),
        pdf_path=str(pdf_path),
        png_path=str(png_path),
        views_included=["Front", "Top", "Right Side", "Isometric"],
        hlr_used=True,
        dimension_entities_count=len(dim_entities),
        dimension_checks=dim_checks,
        all_dimensions_match=all_match,
        scale_label=scale_label,
        title_block=title_block,
    )


def _render_dxf_to_pdf_and_png(
    doc: ezdxf.document.Drawing, pdf_path: Path, png_path: Path
) -> None:
    fig = plt.figure(figsize=(14, 9.9), dpi=160)
    ax = fig.add_axes([0.01, 0.01, 0.98, 0.98])
    ctx = RenderContext(doc)
    cfg = Configuration().with_changes(
        background_policy=BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.BLACK,
    )
    out = MatplotlibBackend(ax)
    Frontend(ctx, out, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.savefig(str(pdf_path), format="pdf", bbox_inches="tight", facecolor="white")
    fig.savefig(str(png_path), format="png", dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
