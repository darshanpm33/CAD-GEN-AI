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


def _extrude_single_profile(prof: Profile2D, depth: float) -> cq.Workplane:
    if not prof.closed:
        raise ValueError(f"Profile '{prof.profile_id}' is open and cannot be extruded into a solid.")

    if prof.shape_kind == "circle" and prof.center and prof.radius and prof.radius > 0:
        cx, cy = float(prof.center[0]), float(prof.center[1])
        return cq.Workplane("XY").center(cx, cy).circle(float(prof.radius)).extrude(depth)

    pts = prof.outer_points
    if len(pts) < 3:
        raise ValueError(f"Profile '{prof.profile_id}' has fewer than 3 points.")

    # Deduplicate consecutive near-identical points before OpenCASCADE wire creation
    clean_pts: List[Tuple[float, float]] = []
    for p in pts:
        cand = (float(p[0]), float(p[1]))
        if not clean_pts or math.hypot(cand[0] - clean_pts[-1][0], cand[1] - clean_pts[-1][1]) > 1e-4:
            clean_pts.append(cand)
    if len(clean_pts) >= 2 and math.hypot(clean_pts[0][0] - clean_pts[-1][0], clean_pts[0][1] - clean_pts[-1][1]) <= 1e-4:
        clean_pts.pop()
    if len(clean_pts) < 3:
        raise ValueError(f"Profile '{prof.profile_id}' collapsed after deduplicating points.")

    return cq.Workplane("XY").polyline(clean_pts).close().extrude(depth)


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
