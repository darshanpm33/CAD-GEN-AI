"""Stage 1 2D Sketch Analyzer: DXF (ezdxf), Image (OpenCV headless), PDF (PyMuPDF).

Security & reliability controls:
- Strict extension + magic-byte validation and 10 MB upload cap.
- Bounded PDF page/pixel rasterization for Render Free 512 MB RAM headroom.
- Deterministic contour chaining, hole/island nesting, open-contour rejection,
  and explicit scale calibration (never guesses real-world mm from raw pixels).
"""

from __future__ import annotations

import hashlib
import io
import logging
import math
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ezdxf
import numpy as np
from PIL import Image

from core.sketch_schemas import (
    UNIT_TO_MM,
    DetectedDimension2D,
    Entity2D,
    ExtrusionParameters,
    HoleFeature2D,
    InputFileMetadata,
    Profile2D,
    ScaleCalibration,
    StructuredGeometry2D,
)

logger = logging.getLogger("cadgen.sketch_analyzer")

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB cap
MAX_PDF_PAGES = 10
MAX_IMAGE_SIDE_PX = 2000
MAX_DXF_ENTITIES = 10000
ALLOWED_FORMATS = {"dxf", "png", "jpg", "jpeg", "pdf"}

_DXF_INSUNITS_MAP: Dict[int, Tuple[str, float]] = {
    0: ("mm", 1.0),
    1: ("inch", 25.4),
    2: ("inch", 25.4 * 12.0),
    4: ("mm", 1.0),
    5: ("cm", 10.0),
    6: ("m", 1000.0),
}


def sanitize_upload_filename(filename: str) -> str:
    base = Path(filename or "upload.dxf").name
    clean = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    return clean or "upload_part.dxf"


def validate_upload_bytes(filename: str, raw_bytes: bytes) -> Tuple[str, str]:
    """Validate file size, allowed extension, and magic-byte header."""
    safe_name = sanitize_upload_filename(filename)
    if not raw_bytes:
        raise ValueError("Uploaded file is empty (0 bytes).")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        mb = len(raw_bytes) / (1024 * 1024)
        raise ValueError(f"File '{safe_name}' is {mb:.1f} MB, exceeding the 10 MB upload limit.")

    ext = Path(safe_name).suffix.lower().lstrip(".")
    if ext not in ALLOWED_FORMATS:
        raise ValueError(f"Unsupported format '.{ext}'. Allowed: DXF, PNG, JPG, JPEG, PDF.")

    head = raw_bytes[:16]
    if ext == "png" and not head.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG file header (corrupt or renamed file).")
    if ext in ("jpg", "jpeg") and not head.startswith(b"\xff\xd8"):
        raise ValueError("Invalid JPEG file header (corrupt or renamed file).")
    if ext == "pdf" and not raw_bytes[:1024].lstrip().startswith(b"%PDF-"):
        raise ValueError("Invalid PDF header (corrupt or non-PDF file).")
    if ext == "dxf":
        txt_head = raw_bytes[:4096].decode("latin-1", errors="ignore")
        if "SECTION" not in txt_head and "AutoCAD Binary DXF" not in txt_head and "ENTITIES" not in txt_head:
            raise ValueError("File does not appear to contain valid DXF sections.")

    return safe_name, ext  # type: ignore[return-value]


def _poly_signed_area(pts: List[List[float]]) -> float:
    if len(pts) < 3:
        return 0.0
    area = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i][0], pts[i][1]
        x2, y2 = pts[(i + 1) % n][0], pts[(i + 1) % n][1]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def _point_in_poly(pt: Tuple[float, float], poly: List[List[float]]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i][0], poly[i][1]
        xj, yj = poly[j][0], poly[j][1]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _bounds_from_pts(pts: List[List[float]]) -> Dict[str, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    return {
        "xmin": round(xmin, 4),
        "xmax": round(xmax, 4),
        "ymin": round(ymin, 4),
        "ymax": round(ymax, 4),
        "width": round(xmax - xmin, 4),
        "height": round(ymax - ymin, 4),
    }


def _classify_polygon_shape(pts: List[List[float]], circularity_hint: Optional[float] = None) -> str:
    """Classify closed polygon into rectangle, l_profile, circle, or polygon."""
    if len(pts) < 3:
        return "polygon"
    # Simplify collinear points slightly for vertex count analysis
    cleaned = _simplify_collinear(pts, angle_tol_deg=3.0)
    n = len(cleaned)
    if circularity_hint is not None and circularity_hint >= 0.85 and n >= 8:
        return "circle"
    if n == 4:
        # Check near-orthogonal corners
        angles_ok = _all_angles_near_90(cleaned, tol_deg=10.0)
        if angles_ok:
            return "rectangle"
    if n == 6:
        angles_ok = _all_angles_near_90(cleaned, tol_deg=12.0)
        if angles_ok:
            return "l_profile"
    if n == 8:
        angles_ok = _all_angles_near_90(cleaned, tol_deg=12.0)
        if angles_ok:
            return "c_profile"
    return "polygon"


def _simplify_collinear(pts: List[List[float]], angle_tol_deg: float = 3.0) -> List[List[float]]:
    if len(pts) <= 4:
        return pts
    out: List[List[float]] = []
    n = len(pts)
    cos_thresh = math.cos(math.radians(angle_tol_deg))
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p_curr = pts[i]
        p_next = pts[(i + 1) % n]
        v1 = (p_curr[0] - p_prev[0], p_curr[1] - p_prev[1])
        v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
        l1 = math.hypot(*v1)
        l2 = math.hypot(*v2)
        if l1 < 1e-6 or l2 < 1e-6:
            continue
        dot = (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)
        if dot < cos_thresh:  # direction changed -> real corner
            out.append(p_curr)
    return out if len(out) >= 3 else pts


def _all_angles_near_90(pts: List[List[float]], tol_deg: float = 10.0) -> bool:
    n = len(pts)
    if n < 3:
        return False
    for i in range(n):
        a = pts[(i - 1) % n]
        b = pts[i]
        c = pts[(i + 1) % n]
        v1 = (a[0] - b[0], a[1] - b[1])
        v2 = (c[0] - b[0], c[1] - b[1])
        l1 = math.hypot(*v1)
        l2 = math.hypot(*v2)
        if l1 < 1e-6 or l2 < 1e-6:
            return False
        cos_ang = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
        ang = math.degrees(math.acos(cos_ang))
        if abs(ang - 90.0) > tol_deg:
            return False
    return True


def _sample_arc_points(cx: float, cy: float, r: float, a0_deg: float, a1_deg: float, steps: int = 24) -> List[List[float]]:
    span = (a1_deg - a0_deg) % 360.0
    if span <= 1e-6:
        span = 360.0
    pts: List[List[float]] = []
    for i in range(steps + 1):
        ang = math.radians(a0_deg + span * (i / steps))
        pts.append([cx + r * math.cos(ang), cy + r * math.sin(ang)])
    return pts


def _chain_open_segments(
    segments: List[List[List[float]]], tol: float = 0.25
) -> Tuple[List[List[List[float]]], List[List[List[float]]]]:
    """Chain line/arc polylines into closed loops; return (closed_loops, leftover_open_chains)."""
    remaining = [list(seg) for seg in segments if len(seg) >= 2]
    closed_loops: List[List[List[float]]] = []
    open_chains: List[List[List[float]]] = []

    def dist(a: List[float], b: List[float]) -> float:
        return math.hypot(a[0] - b[0], a[1] - b[1])

    while remaining:
        chain = remaining.pop(0)
        changed = True
        while changed:
            changed = False
            if dist(chain[0], chain[-1]) <= tol and len(chain) >= 3:
                break
            for idx, cand in enumerate(remaining):
                if dist(chain[-1], cand[0]) <= tol:
                    chain.extend(cand[1:])
                    remaining.pop(idx)
                    changed = True
                    break
                if dist(chain[-1], cand[-1]) <= tol:
                    rev = list(reversed(cand))
                    chain.extend(rev[1:])
                    remaining.pop(idx)
                    changed = True
                    break
                if dist(chain[0], cand[-1]) <= tol:
                    chain = cand[:-1] + chain
                    remaining.pop(idx)
                    changed = True
                    break
                if dist(chain[0], cand[0]) <= tol:
                    rev = list(reversed(cand))
                    chain = rev[:-1] + chain
                    remaining.pop(idx)
                    changed = True
                    break

        if len(chain) >= 3 and dist(chain[0], chain[-1]) <= tol:
            closed_loops.append(chain[:-1])
        else:
            open_chains.append(chain)

    return closed_loops, open_chains


def _assign_outer_and_holes(
    raw_loops: List[Dict[str, Any]],
) -> Tuple[List[Profile2D], List[HoleFeature2D]]:
    """Nest closed loops into outer islands and interior holes via containment + area."""
    if not raw_loops:
        return [], []

    # Sort descending by absolute area so parents precede children
    sorted_loops = sorted(raw_loops, key=lambda item: float(item["area"]), reverse=True)
    max_loop_area = float(sorted_loops[0]["area"]) if sorted_loops else 0.0
    profiles: List[Profile2D] = []
    holes: List[HoleFeature2D] = []
    outer_polygons: List[Tuple[int, List[List[float]]]] = []

    for idx, loop in enumerate(sorted_loops):
        pts = loop["pts"]
        shape_kind = loop["shape_kind"]
        area = float(loop["area"])
        center = loop.get("center")
        radius = loop.get("radius")
        bounds = _bounds_from_pts(pts) if pts else {
            "xmin": center[0] - radius,
            "xmax": center[0] + radius,
            "ymin": center[1] - radius,
            "ymax": center[1] + radius,
            "width": 2.0 * radius,
            "height": 2.0 * radius,
        }
        test_pt = (
            (center[0], center[1])
            if center is not None
            else (
                (bounds["xmin"] + bounds["xmax"]) / 2.0,
                (bounds["ymin"] + bounds["ymax"]) / 2.0,
            )
        )
        containment_depth = 0
        for _, outer_pts in outer_polygons:
            if len(outer_pts) >= 3 and _point_in_poly(test_pt, outer_pts):
                containment_depth += 1

        is_hole = containment_depth % 2 == 1
        pid = f"prof_{idx + 1}"
        if is_hole:
            profiles.append(
                Profile2D(
                    profile_id=pid,
                    shape_kind=shape_kind,
                    role="hole",
                    outer_points=[[round(p[0], 4), round(p[1], 4)] for p in pts],
                    center=[round(center[0], 4), round(center[1], 4)] if center else [round(test_pt[0], 4), round(test_pt[1], 4)],
                    radius=round(float(radius), 4) if radius is not None else None,
                    bounds_mm=bounds,
                    area_mm2=round(area, 4),
                    closed=True,
                    confidence=float(loop.get("confidence", 0.9)),
                    selected_for_cad=bool(loop.get("selected_default", True)),
                )
            )
            if shape_kind == "circle" and radius is not None and center is not None:
                holes.append(
                    HoleFeature2D(
                        hole_id=f"hole_{len(holes) + 1}",
                        feature_kind="circle_hole",
                        center_mm=[round(center[0], 4), round(center[1], 4)],
                        diameter_mm=round(2.0 * float(radius), 4),
                        depth_mode="through",
                        confidence=float(loop.get("confidence", 0.92)),
                        selected_for_cad=bool(loop.get("selected_default", True)),
                    )
                )
            else:
                holes.append(
                    HoleFeature2D(
                        hole_id=f"hole_{len(holes) + 1}",
                        feature_kind="slot",
                        center_mm=[round(test_pt[0], 4), round(test_pt[1], 4)],
                        length_mm=bounds["width"],
                        width_mm=bounds["height"],
                        depth_mode="through",
                        confidence=float(loop.get("confidence", 0.85)),
                        selected_for_cad=bool(loop.get("selected_default", True)),
                    )
                )
        else:
            poly_for_check = pts
            if not poly_for_check and center is not None and radius is not None:
                poly_for_check = _sample_arc_points(center[0], center[1], radius, 0.0, 360.0, steps=36)[:-1]
            # Auto-deselect tiny exterior text/arrow/noise islands (< 1.5% of largest contour)
            is_minor_fragment = (idx > 0 and max_loop_area > 0 and area < 0.015 * max_loop_area and bool(loop.get("from_raster", False)))
            outer_sel = bool(loop.get("selected_default", True)) and not is_minor_fragment
            if outer_sel:
                outer_polygons.append((idx, poly_for_check))
            profiles.append(
                Profile2D(
                    profile_id=pid,
                    shape_kind=shape_kind,
                    role="outer",
                    outer_points=[[round(p[0], 4), round(p[1], 4)] for p in poly_for_check],
                    center=[round(center[0], 4), round(center[1], 4)] if center else [round(test_pt[0], 4), round(test_pt[1], 4)],
                    radius=round(float(radius), 4) if radius is not None else None,
                    bounds_mm=bounds,
                    area_mm2=round(area, 4),
                    closed=True,
                    confidence=float(loop.get("confidence", 0.94)),
                    selected_for_cad=outer_sel,
                )
            )

    return profiles, holes


def _render_vector_preview_png(
    profiles: List[Profile2D],
    open_chains: List[List[List[float]]],
    width_px: int = 720,
    height_px: int = 520,
) -> bytes:
    """Render analyzed vector loops and open-contour warnings as crisp RGB PNG bytes."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(width_px / 100.0, height_px / 100.0), dpi=100)
    ax.set_facecolor("#FFFFFF")
    fig.patch.set_facecolor("#FFFFFF")

    has_any = False
    for prof in profiles:
        pts = prof.outer_points
        if prof.shape_kind == "circle" and prof.center and prof.radius:
            circle = plt.Circle(
                (prof.center[0], prof.center[1]),
                prof.radius,
                fill=False,
                edgecolor="#DC2626" if prof.role == "hole" else "#2563EB",
                linewidth=2.0,
                linestyle="--" if prof.role == "hole" else "-",
            )
            ax.add_patch(circle)
            has_any = True
        elif len(pts) >= 3:
            xs = [p[0] for p in pts] + [pts[0][0]]
            ys = [p[1] for p in pts] + [pts[0][1]]
            color = "#DC2626" if prof.role == "hole" else "#2563EB"
            ls = "--" if prof.role == "hole" else "-"
            ax.plot(xs, ys, color=color, linewidth=2.0, linestyle=ls)
            has_any = True

    for chain in open_chains:
        if len(chain) >= 2:
            xs = [p[0] for p in chain]
            ys = [p[1] for p in chain]
            ax.plot(xs, ys, color="#D97706", linewidth=2.2, linestyle=":")
            has_any = True

    if has_any:
        ax.autoscale()
    ax.set_aspect("equal", adjustable="datalim")
    ax.grid(True, linestyle=":", alpha=0.35, color="#94A3B8")
    ax.set_xlabel("X (mm)")
    ax.set_ylabel("Y (mm)")
    ax.set_title("Detected 2D Contours (Blue=Solid, Red=Hole, Amber=Open)")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=110)
    plt.close(fig)
    return buf.getvalue()


def _normalize_origin(
    profiles: List[Profile2D], holes: List[HoleFeature2D]
) -> Tuple[List[Profile2D], List[HoleFeature2D]]:
    """Center detected XY coordinates around global bounding-box midpoint for clean 3D preview & drawings."""
    outer_pts = [
        p
        for prof in profiles
        if prof.role == "outer" and prof.selected_for_cad
        for p in prof.outer_points
    ]
    if not outer_pts:
        outer_pts = [p for prof in profiles if prof.role == "outer" for p in prof.outer_points]
    if not outer_pts:
        return profiles, holes
    xs = [p[0] for p in outer_pts]
    ys = [p[1] for p in outer_pts]
    cx = 0.5 * (min(xs) + max(xs))
    cy = 0.5 * (min(ys) + max(ys))

    for prof in profiles:
        prof.outer_points = [[round(p[0] - cx, 4), round(p[1] - cy, 4)] for p in prof.outer_points]
        if prof.center:
            prof.center = [round(prof.center[0] - cx, 4), round(prof.center[1] - cy, 4)]
        if prof.bounds_mm:
            prof.bounds_mm = {
                "xmin": round(prof.bounds_mm["xmin"] - cx, 4),
                "xmax": round(prof.bounds_mm["xmax"] - cx, 4),
                "ymin": round(prof.bounds_mm["ymin"] - cy, 4),
                "ymax": round(prof.bounds_mm["ymax"] - cy, 4),
                "width": prof.bounds_mm["width"],
                "height": prof.bounds_mm["height"],
            }
    for hole in holes:
        hole.center_mm = [round(hole.center_mm[0] - cx, 4), round(hole.center_mm[1] - cy, 4)]
    return profiles, holes


def analyze_dxf_bytes(
    filename: str,
    raw_bytes: bytes,
    source_unit: Optional[str] = None,
    extrusion_depth_mm: Optional[float] = None,
    reference_target_mm: Optional[float] = None,
    mode: str = "sketch",
) -> StructuredGeometry2D:
    """Parse a DXF file with ezdxf into validated StructuredGeometry2D."""
    safe_name, ext = validate_upload_bytes(filename, raw_bytes)
    sha_prefix = hashlib.sha256(raw_bytes).hexdigest()[:12]

    with tempfile.TemporaryDirectory(prefix="cadgen_dxf_") as tmp_dir:
        dxf_path = Path(tmp_dir) / safe_name
        dxf_path.write_bytes(raw_bytes)
        try:
            doc = ezdxf.readfile(str(dxf_path))
        except Exception as exc:
            raise ValueError(f"Unable to parse DXF file '{safe_name}': {exc}") from exc

    ins_code = int(doc.header.get("$INSUNITS", 4) or 4)
    auto_unit, auto_scale = _DXF_INSUNITS_MAP.get(ins_code, ("mm", 1.0))
    chosen_unit = (source_unit or auto_unit).lower()
    if chosen_unit not in UNIT_TO_MM:
        chosen_unit = "mm"
    unit_scale = UNIT_TO_MM[chosen_unit] if source_unit else auto_scale

    msp = doc.modelspace()
    entities: List[Entity2D] = []
    open_segments_raw: List[List[List[float]]] = []
    raw_loops: List[Dict[str, Any]] = []
    detected_dims: List[DetectedDimension2D] = []
    warnings: List[str] = []

    for idx, ent in enumerate(msp):
        if idx >= MAX_DXF_ENTITIES:
            warnings.append(
                f"DXF entity cap ({MAX_DXF_ENTITIES}) reached; remaining entities were truncated for safety."
            )
            break
        etype = ent.dxftype()
        layer = str(getattr(ent.dxf, "layer", "0"))
        if etype == "LINE":
            p0 = [float(ent.dxf.start.x), float(ent.dxf.start.y)]
            p1 = [float(ent.dxf.end.x), float(ent.dxf.end.y)]
            open_segments_raw.append([p0, p1])
            entities.append(
                Entity2D(entity_id=f"e_{idx}", entity_type="line", points=[p0, p1], layer=layer, closed=False)
            )
        elif etype == "ARC":
            cx, cy = float(ent.dxf.center.x), float(ent.dxf.center.y)
            r = float(ent.dxf.radius)
            a0, a1 = float(ent.dxf.start_angle), float(ent.dxf.end_angle)
            arc_pts = _sample_arc_points(cx, cy, r, a0, a1)
            open_segments_raw.append(arc_pts)
            entities.append(
                Entity2D(
                    entity_id=f"e_{idx}",
                    entity_type="arc",
                    points=arc_pts,
                    center=[cx, cy],
                    radius=r,
                    start_angle=a0,
                    end_angle=a1,
                    layer=layer,
                    closed=False,
                )
            )
        elif etype == "CIRCLE":
            cx, cy = float(ent.dxf.center.x), float(ent.dxf.center.y)
            r = float(ent.dxf.radius)
            if r > 1e-6:
                raw_loops.append(
                    {
                        "pts": [],
                        "center": [cx, cy],
                        "radius": r,
                        "area": math.pi * r * r,
                        "shape_kind": "circle",
                        "confidence": 0.98,
                    }
                )
                entities.append(
                    Entity2D(
                        entity_id=f"e_{idx}",
                        entity_type="circle",
                        center=[cx, cy],
                        radius=r,
                        layer=layer,
                        closed=True,
                    )
                )
        elif etype == "LWPOLYLINE":
            raw_pts = [[float(p[0]), float(p[1])] for p in ent.get_points("xy")]
            is_closed = bool(ent.closed) or (
                len(raw_pts) >= 3 and math.hypot(raw_pts[0][0] - raw_pts[-1][0], raw_pts[0][1] - raw_pts[-1][1]) <= 0.1
            )
            if is_closed and len(raw_pts) >= 3:
                if math.hypot(raw_pts[0][0] - raw_pts[-1][0], raw_pts[0][1] - raw_pts[-1][1]) <= 1e-4:
                    raw_pts = raw_pts[:-1]
                area = abs(_poly_signed_area(raw_pts))
                if area > 1e-4:
                    kind = _classify_polygon_shape(raw_pts)
                    raw_loops.append(
                        {"pts": raw_pts, "area": area, "shape_kind": kind, "confidence": 0.96}
                    )
                    entities.append(
                        Entity2D(entity_id=f"e_{idx}", entity_type="polyline", points=raw_pts, layer=layer, closed=True)
                    )
            elif len(raw_pts) >= 2:
                open_segments_raw.append(raw_pts)
                entities.append(
                    Entity2D(entity_id=f"e_{idx}", entity_type="polyline", points=raw_pts, layer=layer, closed=False)
                )
        elif etype == "POLYLINE":
            raw_pts = [[float(v.dxf.location.x), float(v.dxf.location.y)] for v in ent.vertices]
            if ent.is_closed and len(raw_pts) >= 3:
                area = abs(_poly_signed_area(raw_pts))
                if area > 1e-4:
                    raw_loops.append(
                        {"pts": raw_pts, "area": area, "shape_kind": _classify_polygon_shape(raw_pts), "confidence": 0.94}
                    )
            elif len(raw_pts) >= 2:
                open_segments_raw.append(raw_pts)
        elif etype == "DIMENSION":
            try:
                meas = float(ent.get_measurement())
                detected_dims.append(
                    DetectedDimension2D(
                        dim_id=f"dim_{idx}",
                        label=str(getattr(ent.dxf, "text", "") or f"DXF Dimension {len(detected_dims) + 1}"),
                        value_mm=round(meas * unit_scale, 4),
                        raw_text=str(getattr(ent.dxf, "text", "") or ""),
                        unit=chosen_unit,
                        confidence=0.98,
                        source="dxf_dim",
                    )
                )
            except Exception:
                pass
        elif etype in ("TEXT", "MTEXT"):
            txt = ent.dxf.text if etype == "TEXT" else ent.plain_text()
            if txt:
                detected_dims.extend(_parse_text_dimension_notes(txt, chosen_unit, source="dxf_dim"))
        elif etype in ("SPLINE", "ELLIPSE"):
            msg = f"Unsupported DXF {etype} entity skipped; convert splines/ellipses to polylines or arcs."
            if msg not in warnings:
                warnings.append(msg)

    closed_chains, open_chains = _chain_open_segments(open_segments_raw, tol=0.25)
    for chain in closed_chains:
        area = abs(_poly_signed_area(chain))
        if area > 1e-4:
            raw_loops.append(
                {
                    "pts": chain,
                    "area": area,
                    "shape_kind": _classify_polygon_shape(chain),
                    "confidence": 0.94,
                }
            )

    # Apply unit scale + optional reference calibration
    all_raw_pts = [p for loop in raw_loops for p in loop["pts"]]
    for loop in raw_loops:
        if loop.get("center") is not None and loop.get("radius") is not None:
            cx, cy = loop["center"]
            r = loop["radius"]
            all_raw_pts.extend([[cx - r, cy - r], [cx + r, cy + r]])

    scale_factor = unit_scale
    calib_method = "user_unit" if source_unit else "dxf_insunits"
    ref_raw: Optional[float] = None
    if reference_target_mm is not None and reference_target_mm > 0 and all_raw_pts:
        xs = [p[0] for p in all_raw_pts]
        ys = [p[1] for p in all_raw_pts]
        raw_span = max(max(xs) - min(xs), max(ys) - min(ys))
        if raw_span > 1e-6:
            ref_raw = raw_span
            scale_factor = float(reference_target_mm) / raw_span
            calib_method = "reference_dimension"

    for loop in raw_loops:
        loop["pts"] = [[p[0] * scale_factor, p[1] * scale_factor] for p in loop["pts"]]
        if loop.get("center") is not None:
            loop["center"] = [loop["center"][0] * scale_factor, loop["center"][1] * scale_factor]
        if loop.get("radius") is not None:
            loop["radius"] = loop["radius"] * scale_factor
        loop["area"] = loop["area"] * (scale_factor ** 2)

    scaled_open = [[[p[0] * scale_factor, p[1] * scale_factor] for p in ch] for ch in open_chains]
    profiles, holes = _assign_outer_and_holes(raw_loops)

    for idx_o, chain in enumerate(scaled_open):
        b = _bounds_from_pts(chain)
        warnings.append(
            f"Open contour detected ({len(chain)} vertices, span {b['width']:.2f} × {b['height']:.2f} mm) — close the DXF loop or deselect open segments."
        )
        profiles.append(
            Profile2D(
                profile_id=f"open_{idx_o + 1}",
                shape_kind="polygon",
                role="open_warning",
                outer_points=chain,
                bounds_mm=b,
                area_mm2=0.0,
                closed=False,
                confidence=0.25,
                selected_for_cad=False,
            )
        )

    profiles, holes = _normalize_origin(profiles, holes)
    outer_count = sum(1 for p in profiles if p.role == "outer" and p.closed)
    missing: List[str] = []
    if outer_count == 0:
        warnings.append("No closed outer 2D profile was detected in the DXF file.")
        missing.append("closed_outer_profile")
    if scaled_open and outer_count == 0:
        missing.append("close_open_contours")
    if extrusion_depth_mm is None or extrusion_depth_mm <= 0:
        missing.append("extrusion_depth")

    preview_png = _render_vector_preview_png(profiles, scaled_open)
    valid = outer_count > 0 and extrusion_depth_mm is not None and extrusion_depth_mm > 0 and not (scaled_open and outer_count == 0)

    return StructuredGeometry2D(
        mode=mode,  # type: ignore[arg-type]
        part_name=Path(safe_name).stem.replace("_", " ").title(),
        input_metadata=InputFileMetadata(
            filename=safe_name,
            file_format="dxf",
            file_size_bytes=len(raw_bytes),
            sha256_prefix=sha_prefix,
            page_count=1,
            vector_entity_count=len(entities),
        ),
        calibration=ScaleCalibration(
            source_unit=chosen_unit,  # type: ignore[arg-type]
            scale_factor_mm_per_unit=round(scale_factor, 6),
            calibration_method=calib_method,  # type: ignore[arg-type]
            calibrated=True,
            reference_measured_raw=ref_raw,
            reference_target_mm=reference_target_mm,
        ),
        entities=entities,
        profiles=profiles,
        holes=holes,
        detected_dimensions=detected_dims,
        extrusion=ExtrusionParameters(extrusion_depth_mm=extrusion_depth_mm),
        missing_parameters=missing,
        reconstruction_warnings=warnings,
        overall_confidence="high" if valid and not warnings else ("partial" if outer_count > 0 else "low"),
        parser_mode="dxf_vector",
        valid_for_cad=valid,
        source_preview_png=preview_png,
        preview_overlay_png=preview_png,
    )


def _parse_text_dimension_notes(
    text: str, default_unit: str = "mm", source: str = "pdf_text"
) -> List[DetectedDimension2D]:
    dims: List[DetectedDimension2D] = []
    pattern = re.compile(
        r"(?P<prefix>[øØR]|DIA\s*)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>mm|cm|m|in|inch)?\b",
        re.IGNORECASE,
    )
    for m in pattern.finditer(text):
        try:
            v = float(m.group("val"))
        except ValueError:
            continue
        if v <= 0 or v > 50000:
            continue
        unit = (m.group("unit") or default_unit).lower()
        if unit == "in":
            unit = "inch"
        mm_val = v * UNIT_TO_MM.get(unit, 1.0)
        prefix = (m.group("prefix") or "").strip()
        lbl = f"Diameter Ø{mm_val:g} mm" if "ø" in prefix.lower() or "dia" in prefix.lower() else (
            f"Radius R{mm_val:g} mm" if prefix.upper() == "R" else f"Dimension {mm_val:g} mm"
        )
        dims.append(
            DetectedDimension2D(
                dim_id=f"txt_{len(dims) + 1}",
                label=lbl,
                value_mm=round(mm_val, 4),
                raw_text=m.group(0).strip(),
                unit=unit,
                confidence=0.72,
                source=source,  # type: ignore[arg-type]
            )
        )
    return dims[:25]


def analyze_image_bytes(
    filename: str,
    raw_bytes: bytes,
    mm_per_px: Optional[float] = None,
    reference_target_mm: Optional[float] = None,
    extrusion_depth_mm: Optional[float] = None,
    mode: str = "sketch",
    point1_px: Optional[List[float]] = None,
    point2_px: Optional[List[float]] = None,
    known_annotations: Optional[List[DetectedDimension2D]] = None,
) -> StructuredGeometry2D:
    """Analyze PNG/JPG/JPEG image using OpenCV contour extraction + strict calibration rules."""
    import cv2

    safe_name, ext = validate_upload_bytes(filename, raw_bytes)
    sha_prefix = hashlib.sha256(raw_bytes).hexdigest()[:12]

    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError(f"Unable to decode image '{safe_name}'.")

    h0, w0 = bgr.shape[:2]
    resize_ratio = 1.0
    if max(h0, w0) > MAX_IMAGE_SIDE_PX:
        resize_ratio = MAX_IMAGE_SIDE_PX / float(max(h0, w0))
        bgr = cv2.resize(bgr, (int(w0 * resize_ratio), int(h0 * resize_ratio)), interpolation=cv2.INTER_AREA)

    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    # Polarity check: bright paper background -> invert binary so ink lines/shapes are foreground
    _, binary = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if float(np.mean(binary)) > 127.0:
        binary = cv2.bitwise_not(binary)

    # Close tiny 1-2px aliasing breaks without merging holes; separate morphology preserves topology
    kernel = np.ones((3, 3), np.uint8)
    cleaned = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=1)

    contours, hierarchy = cv2.findContours(cleaned, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    min_area_px = max(80.0, 0.0005 * float(w * h))

    raw_loops: List[Dict[str, Any]] = []
    entities: List[Entity2D] = []
    warnings: List[str] = []
    overlay = bgr.copy()

    # Track contours whose bounding box touches image frame margins (likely frame border)
    hier = hierarchy[0] if hierarchy is not None and len(hierarchy) > 0 else []
    from core.sketch_cad_builder import sanitize_closed_polygon

    skipped_artifacts = 0
    for idx, cnt in enumerate(contours):
        area_px = float(cv2.contourArea(cnt))
        perim_px = float(cv2.arcLength(cnt, True))
        if area_px < min_area_px or perim_px < 12.0:
            continue
        bx, by, bw, bh = cv2.boundingRect(cnt)
        # Skip full-canvas border rectangles touching >94% of image
        if bw >= int(0.95 * w) and bh >= int(0.95 * h):
            continue
        # Skip thin hairline strokes / annotation dimension lines / glyphs
        aspect = max(bw, bh) / float(max(1, min(bw, bh)))
        circularity = (4.0 * math.pi * area_px) / (perim_px * perim_px) if perim_px > 0 else 0.0
        if min(bw, bh) < 5 or aspect > 22.0 or circularity < 0.025:
            skipped_artifacts += 1
            continue

        eps = 0.015 * perim_px
        approx = cv2.approxPolyDP(cnt, eps, True)
        pts_px = [[float(pt[0][0]), float(h - pt[0][1])] for pt in approx]

        parent_idx = int(hier[idx][3]) if len(hier) > idx else -1
        is_circle = circularity >= 0.84 and len(pts_px) >= 6
        if is_circle:
            (cx, cy_img), radius_px = cv2.minEnclosingCircle(cnt)
            cy = float(h - cy_img)
            raw_loops.append(
                {
                    "pts": pts_px,
                    "center": [float(cx), cy],
                    "radius": float(radius_px),
                    "area": math.pi * radius_px * radius_px,
                    "shape_kind": "circle",
                    "confidence": round(min(0.96, circularity), 3),
                    "from_raster": True,
                    "selected_default": True,
                }
            )
            entities.append(
                Entity2D(
                    entity_id=f"cv_{idx}",
                    entity_type="circle",
                    center=[float(cx), cy],
                    radius=float(radius_px),
                    closed=True,
                )
            )
        else:
            clean_tup, is_self_x = sanitize_closed_polygon(pts_px)
            if len(clean_tup) < 3:
                skipped_artifacts += 1
                continue
            pts_px = [[p[0], p[1]] for p in clean_tup]
            shape_kind = _classify_polygon_shape(pts_px, circularity_hint=circularity)
            raw_loops.append(
                {
                    "pts": pts_px,
                    "area": area_px,
                    "shape_kind": shape_kind,
                    "confidence": 0.4 if is_self_x else (0.88 if shape_kind in ("rectangle", "l_profile", "c_profile") else 0.78),
                    "from_raster": True,
                    "selected_default": not is_self_x,
                }
            )
            entities.append(
                Entity2D(
                    entity_id=f"cv_{idx}",
                    entity_type="polygon",
                    points=pts_px,
                    closed=True,
                )
            )

        color = (38, 38, 220) if parent_idx >= 0 else (235, 99, 37)  # BGR: red hole / blue outer
        cv2.drawContours(overlay, [cnt], -1, color, 2)

    if skipped_artifacts > 0 and raw_loops:
        warnings.append(
            f"Filtered {skipped_artifacts} thin annotation strokes/noise contours so only primary closed geometry is selected."
        )

    # Detect obvious open contours if no closed loop survived
    if not raw_loops:
        edges = cv2.Canny(blurred, 50, 150)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 180.0, threshold=40, minLineLength=25, maxLineGap=8)
        if lines is not None and len(lines) > 0:
            for l_item in lines[:20]:
                x1, y1, x2, y2 = [int(v) for v in l_item[0]]
                cv2.line(overlay, (x1, y1), (x2, y2), (11, 119, 217), 2)
            warnings.append(
                "Detected open edge strokes without any closed contour boundary. Provide a closed sketch profile."
            )
        else:
            warnings.append("No detectable 2D geometry or closed contours found in the uploaded image.")

    # Compute raw outer pixel bounds (in original upload resolution pixels) before calibration
    all_raw_pts = [p for loop in raw_loops for p in loop["pts"]]
    for loop in raw_loops:
        if loop.get("center") and loop.get("radius"):
            cx, cy = loop["center"]
            r = loop["radius"]
            all_raw_pts.extend([[cx - r, cy - r], [cx + r, cy + r]])

    raw_w_px = 0.0
    raw_h_px = 0.0
    raw_span_resized = 0.0
    if all_raw_pts:
        xs = [p[0] for p in all_raw_pts]
        ys = [p[1] for p in all_raw_pts]
        raw_w_px = round((max(xs) - min(xs)) / resize_ratio, 2)
        raw_h_px = round((max(ys) - min(ys)) / resize_ratio, 2)
        raw_span_resized = max(max(xs) - min(xs), max(ys) - min(ys))

    # Pixel-to-mm calibration (NEVER invent scale without explicit span, scale, 2-point ref, or verified annotation)
    calibrated = False
    calib_method = "uncalibrated_px"
    scale_factor = 1.0
    ref_raw: Optional[float] = None
    two_pt_dist_px: Optional[float] = None

    if point1_px and point2_px and reference_target_mm is not None and reference_target_mm > 0:
        dx_p = float(point2_px[0]) - float(point1_px[0])
        dy_p = float(point2_px[1]) - float(point1_px[1])
        two_pt_dist_orig = math.hypot(dx_p, dy_p)
        if two_pt_dist_orig > 1.0:
            two_pt_dist_px = round(two_pt_dist_orig, 4)
            mm_px_orig = float(reference_target_mm) / two_pt_dist_orig
            scale_factor = mm_px_orig / resize_ratio
            ref_raw = two_pt_dist_px
            calibrated = True
            calib_method = "two_point_calibration"
    elif reference_target_mm is not None and reference_target_mm > 0 and raw_span_resized > 1e-6:
        ref_raw = round(raw_span_resized / resize_ratio, 4)
        scale_factor = float(reference_target_mm) / raw_span_resized
        calibrated = True
        calib_method = "reference_dimension"
    elif mm_per_px is not None and mm_per_px > 0:
        scale_factor = float(mm_per_px) / resize_ratio
        calibrated = True
        calib_method = "pixel_scale"
    elif known_annotations and raw_span_resized > 1e-6:
        # Use largest high-confidence linear dimension annotation as tentative auto-scale reference
        lin_vals = [float(d.value_mm) for d in known_annotations if d.value_mm > 0 and "Diameter" not in d.label]
        best_span = max(lin_vals) if lin_vals else max((float(d.value_mm) for d in known_annotations if d.value_mm > 0), default=0.0)
        if best_span > 0:
            ref_raw = round(raw_span_resized / resize_ratio, 4)
            scale_factor = best_span / raw_span_resized
            reference_target_mm = round(best_span, 4)
            calibrated = True
            calib_method = "auto_annotation_dimension"

    for loop in raw_loops:
        loop["pts"] = [[p[0] * scale_factor, p[1] * scale_factor] for p in loop["pts"]]
        if loop.get("center") is not None:
            loop["center"] = [loop["center"][0] * scale_factor, loop["center"][1] * scale_factor]
        if loop.get("radius") is not None:
            loop["radius"] = loop["radius"] * scale_factor
        loop["area"] = loop["area"] * (scale_factor ** 2)

    profiles, holes = _assign_outer_and_holes(raw_loops)
    profiles, holes = _normalize_origin(profiles, holes)

    src_ok, src_buf = cv2.imencode(".png", bgr)
    ov_ok, ov_buf = cv2.imencode(".png", overlay)
    src_png = bytes(src_buf) if src_ok else None
    ov_png = bytes(ov_buf) if ov_ok else src_png

    missing: List[str] = []
    if not any(p.role == "outer" and p.closed and p.selected_for_cad for p in profiles):
        missing.append("closed_outer_profile")
    calib_hint = ""
    if not calibrated:
        missing.append("scale_calibration")
        span_desc = f"{raw_w_px:.1f} × {raw_h_px:.1f} px" if raw_w_px > 0 else "unknown px"
        calib_hint = (
            f"Image resolution: {w0}×{h0} px | Detected outer contour span: {span_desc}. "
            "No embedded CAD unit scale was found — calibrate below using (1) Reference Span (mm), "
            "(2) Manual mm/px scale, or (3) Two-Point Drawing Calibration."
        )
        warnings.append(
            "Image pixel dimensions are uncalibrated. Supply Reference Span (mm), two-point calibration, or mm/px scale before 3D generation."
        )
    else:
        mm_px_eff = round(scale_factor * resize_ratio, 6)
        calib_hint = f"Calibrated via {calib_method} ({mm_px_eff:g} mm/px | raw contour {raw_w_px:.1f}×{raw_h_px:.1f} px)."
    if extrusion_depth_mm is None or extrusion_depth_mm <= 0:
        missing.append("extrusion_depth")

    valid = len(missing) == 0 and any(p.role == "outer" and p.closed and p.selected_for_cad for p in profiles)

    return StructuredGeometry2D(
        mode=mode,  # type: ignore[arg-type]
        part_name=Path(safe_name).stem.replace("_", " ").title(),
        input_metadata=InputFileMetadata(
            filename=safe_name,
            file_format=ext,  # type: ignore[arg-type]
            file_size_bytes=len(raw_bytes),
            sha256_prefix=sha_prefix,
            page_count=1,
            image_width_px=w0,
            image_height_px=h0,
            vector_entity_count=len(entities),
        ),
        calibration=ScaleCalibration(
            source_unit="mm" if calibrated else "px",
            scale_factor_mm_per_unit=round(scale_factor * resize_ratio, 6),
            calibration_method=calib_method,  # type: ignore[arg-type]
            calibrated=calibrated,
            reference_measured_raw=ref_raw,
            reference_target_mm=reference_target_mm,
            raw_outer_width_px=raw_w_px or None,
            raw_outer_height_px=raw_h_px or None,
            point1_px=point1_px,
            point2_px=point2_px,
            two_point_distance_px=two_pt_dist_px,
        ),
        calibration_guidance=calib_hint,
        drawing_orientation="single_view" if raw_loops else "unknown",
        entities=entities,
        profiles=profiles,
        holes=holes,
        detected_dimensions=list(known_annotations or []),
        extrusion=ExtrusionParameters(extrusion_depth_mm=extrusion_depth_mm),
        missing_parameters=missing,
        reconstruction_warnings=warnings,
        overall_confidence="high" if valid else ("partial" if raw_loops else "low"),
        parser_mode="opencv_contour",
        valid_for_cad=valid,
        source_preview_png=src_png,
        preview_overlay_png=ov_png,
    )


def analyze_pdf_bytes(
    filename: str,
    raw_bytes: bytes,
    page_index: int = 0,
    mm_per_px: Optional[float] = None,
    reference_target_mm: Optional[float] = None,
    extrusion_depth_mm: Optional[float] = None,
    mode: str = "sketch",
) -> StructuredGeometry2D:
    """Analyze a PDF drawing using PyMuPDF vector path/text extraction with OpenCV raster fallback."""
    import pymupdf as fitz  # PyMuPDF

    safe_name, _ = validate_upload_bytes(filename, raw_bytes)
    sha_prefix = hashlib.sha256(raw_bytes).hexdigest()[:12]

    try:
        doc = fitz.open(stream=raw_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"Unable to open PDF '{safe_name}': {exc}") from exc

    try:
        page_count = len(doc)
        if page_count == 0:
            raise ValueError("PDF contains zero pages.")
        if page_count > MAX_PDF_PAGES:
            logger.warning("PDF has %d pages; capping analysis to first %d pages.", page_count, MAX_PDF_PAGES)
        idx = max(0, min(page_index, min(page_count, MAX_PDF_PAGES) - 1))
        page = doc[idx]

        # Bounded pixmap render for UI preview & optional raster fallback
        rect = page.rect
        max_dim = max(float(rect.width), float(rect.height), 1.0)
        zoom = min(2.5, MAX_IMAGE_SIDE_PX / max_dim)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        rendered_png = pix.tobytes("png")

        page_text = page.get_text("text") or ""
        text_dims = _parse_text_dimension_notes(page_text, "mm", source="pdf_text")
        drawings = page.get_drawings() or []
        page_h = float(rect.height)

        # Extract closed/open vector paths from PyMuPDF drawing commands (1 pt = 25.4/72 mm)
        pt_to_mm = 25.4 / 72.0
        raw_loops: List[Dict[str, Any]] = []
        open_segments: List[List[List[float]]] = []
        entities: List[Entity2D] = []

        for d_idx, item in enumerate(drawings):
            d_rect = item.get("rect")
            if d_rect is not None:
                rw = float(d_rect.width)
                rh = float(d_rect.height)
                # Skip border frame touching >92% of full PDF sheet
                if rw >= 0.92 * float(rect.width) and rh >= 0.92 * float(rect.height):
                    continue
            path_pts: List[List[float]] = []
            for seg in item.get("items", []):
                op = seg[0]
                if op == "l":
                    p0 = [float(seg[1].x), page_h - float(seg[1].y)]
                    p1 = [float(seg[2].x), page_h - float(seg[2].y)]
                    open_segments.append([p0, p1])
                    path_pts.extend([p0, p1])
                elif op == "re":
                    r_box = seg[1]
                    x0, y0 = float(r_box.x0), page_h - float(r_box.y1)
                    x1, y1 = float(r_box.x1), page_h - float(r_box.y0)
                    poly = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
                    area = abs((x1 - x0) * (y1 - y0))
                    if area > 4.0:
                        raw_loops.append(
                            {"pts": poly, "area": area, "shape_kind": "rectangle", "confidence": 0.94}
                        )
                        entities.append(
                            Entity2D(entity_id=f"pdf_{d_idx}", entity_type="rectangle", points=poly, closed=True)
                        )
                elif op == "c":
                    # Cubic Bezier endpoint approximation into segment list
                    p0 = [float(seg[1].x), page_h - float(seg[1].y)]
                    p3 = [float(seg[4].x), page_h - float(seg[4].y)]
                    open_segments.append([p0, p3])
                    path_pts.extend([p0, p3])

        closed_chains, open_chains = _chain_open_segments(open_segments, tol=1.0)
        for ch in closed_chains:
            area = abs(_poly_signed_area(ch))
            if area > 16.0:
                raw_loops.append(
                    {"pts": ch, "area": area, "shape_kind": _classify_polygon_shape(ch), "confidence": 0.9}
                )
                entities.append(Entity2D(entity_id=f"pdf_ch_{len(entities)}", entity_type="polyline", points=ch, closed=True))

        # If vector paths formed usable closed loops, synthesize StructuredGeometry2D directly from PDF vectors
        if raw_loops:
            all_raw = [p for lp in raw_loops for p in lp["pts"]]
            scale_factor = pt_to_mm
            calib_method = "user_unit"
            calibrated = True
            ref_raw: Optional[float] = None
            if reference_target_mm is not None and reference_target_mm > 0 and all_raw:
                xs = [p[0] for p in all_raw]
                ys = [p[1] for p in all_raw]
                span = max(max(xs) - min(xs), max(ys) - min(ys))
                if span > 1e-6:
                    ref_raw = round(span, 4)
                    scale_factor = float(reference_target_mm) / span
                    calib_method = "reference_dimension"

            for lp in raw_loops:
                lp["pts"] = [[p[0] * scale_factor, p[1] * scale_factor] for p in lp["pts"]]
                lp["area"] = lp["area"] * (scale_factor ** 2)

            profiles, holes = _assign_outer_and_holes(raw_loops)
            profiles, holes = _normalize_origin(profiles, holes)
            missing: List[str] = []
            warnings: List[str] = []
            if open_chains and not any(p.role == "outer" and p.closed for p in profiles):
                missing.append("close_open_contours")
                warnings.append("PDF contained unclosed vector strokes.")
            if extrusion_depth_mm is None or extrusion_depth_mm <= 0:
                missing.append("extrusion_depth")

            overlay_png = _render_vector_preview_png(profiles, [])
            return StructuredGeometry2D(
                mode=mode,  # type: ignore[arg-type]
                part_name=Path(safe_name).stem.replace("_", " ").title(),
                input_metadata=InputFileMetadata(
                    filename=safe_name,
                    file_format="pdf",
                    file_size_bytes=len(raw_bytes),
                    sha256_prefix=sha_prefix,
                    page_count=page_count,
                    image_width_px=int(pix.width),
                    image_height_px=int(pix.height),
                    vector_entity_count=len(entities),
                ),
                calibration=ScaleCalibration(
                    source_unit="mm",
                    scale_factor_mm_per_unit=round(scale_factor, 6),
                    calibration_method=calib_method,  # type: ignore[arg-type]
                    calibrated=calibrated,
                    reference_measured_raw=ref_raw,
                    reference_target_mm=reference_target_mm,
                ),
                entities=entities,
                profiles=profiles,
                holes=holes,
                detected_dimensions=text_dims,
                extrusion=ExtrusionParameters(extrusion_depth_mm=extrusion_depth_mm),
                missing_parameters=missing,
                reconstruction_warnings=warnings,
                overall_confidence="high" if not missing else "partial",
                parser_mode="pdf_vector",
                valid_for_cad=len(missing) == 0 and any(p.role == "outer" and p.closed for p in profiles),
                source_preview_png=rendered_png,
                preview_overlay_png=overlay_png,
            )

        # Fallback: raster scanned PDF -> OpenCV contour extraction
        res = analyze_image_bytes(
            filename=f"{Path(safe_name).stem}.png",
            raw_bytes=rendered_png,
            mm_per_px=mm_per_px,
            reference_target_mm=reference_target_mm,
            extrusion_depth_mm=extrusion_depth_mm,
            mode=mode,
        )
        res.input_metadata.filename = safe_name
        res.input_metadata.file_format = "pdf"
        res.input_metadata.file_size_bytes = len(raw_bytes)
        res.input_metadata.sha256_prefix = sha_prefix
        res.input_metadata.page_count = page_count
        res.detected_dimensions = text_dims
        return res
    finally:
        doc.close()


def analyze_2d_upload(
    filename: str,
    raw_bytes: bytes,
    source_unit: Optional[str] = None,
    mm_per_px: Optional[float] = None,
    reference_target_mm: Optional[float] = None,
    extrusion_depth_mm: Optional[float] = None,
    mode: str = "sketch",
    point1_px: Optional[List[float]] = None,
    point2_px: Optional[List[float]] = None,
) -> StructuredGeometry2D:
    """Dispatch uploaded 2D file (DXF, PNG, JPG, JPEG, PDF) to its validated analyzer."""
    from core.cad_engine import cad_execution_slot

    _, ext = validate_upload_bytes(filename, raw_bytes)
    with cad_execution_slot():
        if ext == "dxf":
            return analyze_dxf_bytes(
                filename,
                raw_bytes,
                source_unit=source_unit,
                extrusion_depth_mm=extrusion_depth_mm,
                reference_target_mm=reference_target_mm,
                mode=mode,
            )
        if ext == "pdf":
            return analyze_pdf_bytes(
                filename,
                raw_bytes,
                mm_per_px=mm_per_px,
                reference_target_mm=reference_target_mm,
                extrusion_depth_mm=extrusion_depth_mm,
                mode=mode,
            )
        return analyze_image_bytes(
            filename,
            raw_bytes,
            mm_per_px=mm_per_px,
            reference_target_mm=reference_target_mm,
            extrusion_depth_mm=extrusion_depth_mm,
            mode=mode,
            point1_px=point1_px,
            point2_px=point2_px,
        )
