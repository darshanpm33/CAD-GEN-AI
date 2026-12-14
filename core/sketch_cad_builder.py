"""Stage 5 Deterministic CadQuery B-Rep Builder for 2D-to-3D geometry.

Synthesizes solids strictly from validated StructuredGeometry2D JSON:
- Extrudes single or multiple closed outer profiles (rectangle, circle, L-profile, polygon).
- Subtracts circular holes (through or blind) and closed interior slots/cutouts.
- Unions multiple disjoint solids cleanly when requested.
- Applies optional fillets / chamfers with topological checks.
- Rejects open profiles, uncalibrated scale, or zero/non-positive extrusion depths.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

import cadquery as cq

from core.sketch_schemas import HoleFeature2D, Profile2D, StructuredGeometry2D


def _signed_area(pts: List[Tuple[float, float]]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def _segments_intersect_proper(
    a1: Tuple[float, float], a2: Tuple[float, float], b1: Tuple[float, float], b2: Tuple[float, float]
) -> bool:
    """Return True if closed segments a1-a2 and b1-b2 properly cross or strictly overlap."""
    def _orient(p: Tuple[float, float], q: Tuple[float, float], r: Tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    # Bounding-box reject
    if (
        max(a1[0], a2[0]) < min(b1[0], b2[0]) - 1e-6
        or max(b1[0], b2[0]) < min(a1[0], a2[0]) - 1e-6
        or max(a1[1], a2[1]) < min(b1[1], b2[1]) - 1e-6
        or max(b1[1], b2[1]) < min(a1[1], a2[1]) - 1e-6
    ):
        return False

    o1 = _orient(a1, a2, b1)
    o2 = _orient(a1, a2, b2)
    o3 = _orient(b1, b2, a1)
    o4 = _orient(b1, b2, a2)
    return (o1 * o2 < -1e-9) and (o3 * o4 < -1e-9)


def has_polygon_self_intersection(pts: List[Tuple[float, float]]) -> bool:
    """Detect non-adjacent crossing edges or pinch points in a 2D closed polygon."""
    n = len(pts)
    if n < 4:
        return False
    # Duplicate vertex check (pinched figure-8 touching at a point)
    seen: List[Tuple[float, float]] = []
    for p in pts:
        for s in seen:
            if math.hypot(p[0] - s[0], p[1] - s[1]) <= 1e-4:
                return True
        seen.append(p)
    # Non-adjacent segment intersection check
    for i in range(n):
        a1, a2 = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # adjacent closing edge
            b1, b2 = pts[j], pts[(j + 1) % n]
            if _segments_intersect_proper(a1, a2, b1, b2):
                return True
    return False


def sanitize_closed_polygon(pts: List[List[float]] | List[Tuple[float, float]]) -> Tuple[List[Tuple[float, float]], bool]:
    """Deduplicate vertices, strip hairline spikes, enforce CCW winding, and detect self-intersections."""
    clean: List[Tuple[float, float]] = []
    for p in pts:
        cand = (float(p[0]), float(p[1]))
        if not clean or math.hypot(cand[0] - clean[-1][0], cand[1] - clean[-1][1]) > 1e-3:
            clean.append(cand)
    if len(clean) >= 2 and math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) <= 1e-3:
        clean.pop()

    # Iteratively prune 180-deg hairline spikes & redundant collinear points
    changed = True
    while changed and len(clean) >= 3:
        changed = False
        nxt: List[Tuple[float, float]] = []
        n = len(clean)
        for i in range(n):
            p_prev = clean[(i - 1) % n]
            p_cur = clean[i]
            p_next = clean[(i + 1) % n]
            v1 = (p_cur[0] - p_prev[0], p_cur[1] - p_prev[1])
            v2 = (p_next[0] - p_cur[0], p_next[1] - p_cur[1])
            l1, l2 = math.hypot(*v1), math.hypot(*v2)
            if l1 <= 1e-4 or l2 <= 1e-4:
                changed = True
                continue
            dot = (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)
            if dot <= -0.998 or dot >= 0.9999:
                # 180-deg spike reversal or exact collinear midpoint
                changed = True
                continue
            nxt.append(p_cur)
        if len(nxt) < len(clean):
            clean = nxt
            if len(clean) < 3:
                break

    if len(clean) >= 3 and _signed_area(clean) < 0.0:
        clean.reverse()

    self_x = has_polygon_self_intersection(clean) if len(clean) >= 3 else True
    return clean, self_x


def _try_occ_shape_fix(part: cq.Workplane) -> cq.Workplane:
    """Attempt deterministic OpenCASCADE ShapeFix_Shape repair if minor seam/orientation issue occurred."""
    try:
        from OCP.ShapeFix import ShapeFix_Shape

        raw_shape = part.val()
        if bool(raw_shape.isValid()) and float(raw_shape.Volume()) > 0.0:
            return part
        fixer = ShapeFix_Shape(raw_shape.wrapped)
        fixer.SetPrecision(1e-3)
        fixer.SetMaxTolerance(1e-1)
        fixer.Perform()
        fixed = fixer.Shape()
        rebuilt = cq.Workplane("XY").newObject([cq.Shape(fixed)])
        return rebuilt
    except Exception:
        return part


def _extrude_single_profile(prof: Profile2D, depth: float) -> cq.Workplane:
    if not prof.closed:
        raise ValueError(f"Profile '{prof.profile_id}' is open and cannot be extruded into a solid.")

    if prof.shape_kind == "circle" and prof.center and prof.radius and prof.radius > 0:
        cx, cy = float(prof.center[0]), float(prof.center[1])
        return cq.Workplane("XY").center(cx, cy).circle(float(prof.radius)).extrude(depth)

    pts = prof.outer_points
    if len(pts) < 3:
        raise ValueError(f"Profile '{prof.profile_id}' has fewer than 3 points.")

    clean_pts, is_self_intersecting = sanitize_closed_polygon(pts)
    if len(clean_pts) < 3:
        raise ValueError(f"Profile '{prof.profile_id}' collapsed after deduplicating collinear/duplicate points.")
    if is_self_intersecting or abs(_signed_area(clean_pts)) <= 1e-3:
        raise ValueError(
            f"Profile '{prof.profile_id}' contains a self-intersecting or zero-area contour. "
            f"Uncheck '{prof.profile_id}' in Step 3 Detected Profiles or upload a cleaner DXF/contour."
        )

    part = cq.Workplane("XY").polyline(clean_pts).close().extrude(depth)
    if not bool(part.val().isValid()) or float(part.val().Volume()) <= 0.0:
        part = _try_occ_shape_fix(part)
    return part


def _subtract_hole(solid: cq.Workplane, hole: HoleFeature2D, total_depth: float) -> Tuple[cq.Workplane, str]:
    cx, cy = float(hole.center_mm[0]), float(hole.center_mm[1])
    cut_depth = (
        float(hole.depth_mm)
        if hole.depth_mode == "blind" and hole.depth_mm and hole.depth_mm > 0
        else (total_depth + 2.0)
    )
    z_start = (total_depth - cut_depth) if (hole.depth_mode == "blind" and hole.depth_mm) else -1.0

    if hole.feature_kind == "circle_hole":
        d = float(hole.diameter_mm or 0.0)
        if d <= 0:
            raise ValueError(f"Hole '{hole.hole_id}' diameter must be > 0 mm.")
        cutter = (
            cq.Workplane("XY")
            .workplane(offset=z_start)
            .center(cx, cy)
            .circle(d / 2.0)
            .extrude(cut_depth + (1.0 if hole.depth_mode == "blind" else 0.0))
        )
        desc = f"Hole Ø{d:g} mm at ({cx:.1f}, {cy:.1f}) [{hole.depth_mode}]"
        return solid.cut(cutter), desc

    # Slot / rectangular cutout
    sl = float(hole.length_mm or 10.0)
    sw = float(hole.width_mm or 5.0)
    if sl <= 0 or sw <= 0:
        raise ValueError(f"Slot/cutout '{hole.hole_id}' dimensions must be > 0 mm.")
    cutter = (
        cq.Workplane("XY")
        .workplane(offset=z_start)
        .center(cx, cy)
        .slot2D(max(sl, sw + 0.1), min(sl, sw))
        .extrude(cut_depth + (1.0 if hole.depth_mode == "blind" else 0.0))
    )
    return solid.cut(cutter), f"Cutout {sl:g}×{sw:g} mm at ({cx:.1f}, {cy:.1f})"


def build_sketch_cad_workplane(geom: StructuredGeometry2D) -> Tuple[cq.Workplane, List[str]]:
    """Build a verified CadQuery Workplane from StructuredGeometry2D JSON."""
    if not geom.calibration.calibrated:
        raise ValueError("Scale calibration is missing. Specify unit or Reference Span (mm) first.")

    depth = geom.extrusion.extrusion_depth_mm
    if depth is None or float(depth) <= 0.0:
        raise ValueError("Extrusion depth must be > 0 mm before generating 3D geometry.")
    depth_f = float(depth)

    open_selected = [p for p in geom.profiles if p.role == "open_warning" and p.selected_for_cad]
    if open_selected:
        raise ValueError("Open contour is selected. Close open loops or exclude open contours first.")

    outers = [p for p in geom.profiles if p.role == "outer" and p.selected_for_cad]
    if not outers:
        raise ValueError("No closed outer profile selected for 3D extrusion.")

    features: List[str] = []
    combined: cq.Workplane | None = None
    for idx, prof in enumerate(outers):
        part = _extrude_single_profile(prof, depth_f)
        if not bool(part.val().isValid()) or float(part.val().Volume()) <= 0.0:
            raise ValueError(f"Extruded profile '{prof.profile_id}' failed B-Rep validity check.")
        combined = part if combined is None else combined.union(part)
        w = prof.bounds_mm.get("width", 0.0)
        h = prof.bounds_mm.get("height", 0.0)
        features.append(f"Profile {idx + 1} ({prof.shape_kind}): {w:g} × {h:g} × {depth_f:g} mm")

    assert combined is not None

    # Subtract interior holes / polygonal cutouts
    active_holes = [h for h in geom.holes if h.selected_for_cad]
    hole_profiles_noncircle = [
        p for p in geom.profiles if p.role == "hole" and p.selected_for_cad and p.shape_kind != "circle"
    ]
    for hole in active_holes:
        if hole.feature_kind == "circle_hole":
            combined, h_desc = _subtract_hole(combined, hole, depth_f)
            features.append(h_desc)
    for hp in hole_profiles_noncircle:
        cutter = _extrude_single_profile(hp, depth_f + 2.0).translate((0.0, 0.0, -1.0))
        combined = combined.cut(cutter)
        features.append(f"Interior cutout ({hp.shape_kind}): area {hp.area_mm2:g} mm²")

    # Optional edge fillet / chamfer
    fillet_r = float(geom.extrusion.fillet_radius_mm or 0.0)
    if fillet_r > 0.0:
        try:
            combined = combined.edges("|Z").fillet(fillet_r)
            features.append(f"Vertical edge fillet: R{fillet_r:g} mm")
        except Exception as exc:
            raise ValueError(f"Fillet radius {fillet_r:g} mm is too large for contour edges: {exc}") from exc

    chamfer_c = float(geom.extrusion.chamfer_size_mm or 0.0)
    if chamfer_c > 0.0:
        try:
            combined = combined.faces(">Z").edges().chamfer(chamfer_c)
            features.append(f"Top face chamfer: C{chamfer_c:g} mm")
        except Exception as exc:
            raise ValueError(f"Chamfer size {chamfer_c:g} mm failed topology limits: {exc}") from exc

    # Center overall solid along Z=[0, depth] while ensuring B-Rep validity
    shape = combined.val()
    if not bool(shape.isValid()) or float(shape.Volume()) <= 0.0:
        raise ValueError("Final boolean/feature 3D solid failed OpenCASCADE B-Rep validity check.")

    return combined, features


def structured_geometry_to_params(geom: StructuredGeometry2D) -> Dict[str, Any]:
    """Serialize StructuredGeometry2D cleanly into RevisionRecord.parameters JSON dict."""
    payload = geom.model_dump(mode="json")
    return {
        "extrusion_depth": float(geom.extrusion.extrusion_depth_mm or 0.0),
        "fillet_radius": float(geom.extrusion.fillet_radius_mm or 0.0),
        "chamfer_size": float(geom.extrusion.chamfer_size_mm or 0.0),
        "profile_count": sum(1 for p in geom.profiles if p.role == "outer" and p.selected_for_cad),
        "hole_count": sum(1 for h in geom.holes if h.selected_for_cad),
        "source_format": geom.input_metadata.file_format,
        "source_mode": geom.mode,
        "structured_geometry": payload,
    }
