"""Deterministic CadQuery B-Rep builder for compositional CustomCADSpec models.

Non-negotiable safety rules:
- Never executes AI-generated Python code.
- Validates all primitives, pattern dimensions, fillets/chamfers, and resulting B-Rep solids.
"""

from __future__ import annotations

import math
from typing import List, Tuple

import cadquery as cq

from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec


def _axis_plane(axis: str) -> str:
    ax = (axis or "Z").upper()
    if ax == "X":
        return "YZ"
    if ax == "Y":
        return "XZ"
    return "XY"


def _build_primitive(prim: SolidPrimitiveSpec) -> Tuple[cq.Workplane, str]:
    cx, cy, cz = (list(prim.center) + [0.0, 0.0, 0.0])[:3]
    cx, cy, cz = float(cx), float(cy), float(cz)
    kind = prim.kind

    if kind == "box":
        L = float(prim.length or 0.0)
        W = float(prim.width or 0.0)
        H = float(prim.height or 0.0)
        if L <= 0 or W <= 0 or H <= 0:
            raise ValueError(f"Box '{prim.primitive_id}' requires positive length, width, and height.")
        z_offset = cz if prim.anchor == "z_bottom" else (cz - H / 2.0)
        wp = cq.Workplane("XY").workplane(offset=z_offset).center(cx, cy).box(L, W, H, centered=(True, True, False))
        return wp, prim.label or f"Box {L:g} × {W:g} × {H:g} mm ({prim.operation})"

    if kind in ("cylinder", "circular_profile"):
        D = float(prim.diameter or 0.0)
        H = float(prim.height or 0.0)
        if D <= 0 or H <= 0:
            raise ValueError(f"Cylinder '{prim.primitive_id}' requires positive diameter and height.")
        plane = _axis_plane(prim.axis)
        ax = (prim.axis or "Z").upper()
        if ax == "X":
            x_off = cx if prim.anchor == "z_bottom" else (cx - H / 2.0)
            wp = cq.Workplane(plane).workplane(offset=x_off).center(cy, cz).circle(D / 2.0).extrude(H)
        elif ax == "Y":
            y_off = cy if prim.anchor == "z_bottom" else (cy - H / 2.0)
            wp = cq.Workplane(plane).workplane(offset=-y_off).center(cx, cz).circle(D / 2.0).extrude(H)
        else:
            z_off = cz if prim.anchor == "z_bottom" else (cz - H / 2.0)
            wp = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).circle(D / 2.0).extrude(H)
        return wp, prim.label or f"Cylinder Ø{D:g} × {H:g} mm ({prim.operation})"

    if kind == "cone":
        d_bot = float(prim.bottom_diameter or prim.diameter or 0.0)
        d_top = float(prim.top_diameter if prim.top_diameter is not None else 0.0)
        H = float(prim.height or 0.0)
        if d_bot <= 0 or d_top < 0 or H <= 0 or (d_bot == d_top and d_bot <= 0):
            raise ValueError(f"Cone '{prim.primitive_id}' requires positive bottom diameter and height.")
        r1 = d_bot / 2.0
        r2 = max(0.05, d_top / 2.0) if d_top <= 0.0 else d_top / 2.0
        z_off = cz if prim.anchor == "z_bottom" else (cz - H / 2.0)
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

        solid = BRepPrimAPI_MakeCone(
            gp_Ax2(gp_Pnt(cx, cy, z_off), gp_Dir(0.0, 0.0, 1.0)),
            r1,
            0.0 if d_top == 0.0 else r2,
            H,
        ).Solid()
        wp = cq.Workplane("XY").newObject([cq.Solid(solid)])
        return wp, prim.label or f"Cone Ø{d_bot:g}→Ø{d_top:g} × H{H:g} mm"

    if kind == "sphere":
        D = float(prim.diameter or 0.0)
        if D <= 0:
            raise ValueError(f"Sphere '{prim.primitive_id}' requires positive diameter.")
        wp = cq.Workplane("XY").sphere(D / 2.0).translate((cx, cy, cz))
        return wp, prim.label or f"Sphere Ø{D:g} mm"

    if kind == "extruded_polygon":
        pts = [(float(p[0]), float(p[1])) for p in prim.points]
        H = float(prim.height or 0.0)
        if len(pts) < 3 or H <= 0:
            raise ValueError(f"Extruded polygon '{prim.primitive_id}' requires >= 3 points and positive height.")
        z_off = cz if prim.anchor == "z_bottom" else (cz - H / 2.0)
        wp = cq.Workplane("XY").workplane(offset=z_off).polyline(pts).close().extrude(H)
        return wp, prim.label or f"Extruded polygon ({len(pts)} vertices × H{H:g} mm)"

    raise ValueError(f"Unsupported primitive kind: {kind}")


def _resolve_base_span(solid: cq.Workplane) -> Tuple[float, float, float, float, float, float]:
    bb = solid.val().BoundingBox()
    return float(bb.xmin), float(bb.xmax), float(bb.ymin), float(bb.ymax), float(bb.zmin), float(bb.zmax)


def _apply_hole_cut(solid: cq.Workplane, cx: float, cy: float, diam: float, depth: float | None, zmin: float, zmax: float) -> cq.Workplane:
    if diam <= 0:
        raise ValueError(f"Hole diameter must be > 0 mm (got {diam}).")
    total_h = max(0.5, zmax - zmin)
    if depth is not None and depth > 0:
        if depth >= total_h:
            raise ValueError(f"Blind hole depth ({depth:g} mm) must be less than part height ({total_h:g} mm).")
        cutter = cq.Workplane("XY").workplane(offset=zmax - depth).center(cx, cy).circle(diam / 2.0).extrude(depth + 1.0)
    else:
        cutter = cq.Workplane("XY").workplane(offset=zmin - 1.5).center(cx, cy).circle(diam / 2.0).extrude(total_h + 3.0)
    return solid.cut(cutter)


def _apply_feature(solid: cq.Workplane, feat: CADFeatureSpec) -> Tuple[cq.Workplane, str]:
    if not feat.enabled:
        return solid, ""
    xmin, xmax, ymin, ymax, zmin, zmax = _resolve_base_span(solid)
    span_x = xmax - xmin
    span_y = ymax - ymin
    total_h = max(0.5, zmax - zmin)
    cx = float(feat.center[0]) if len(feat.center) >= 1 else 0.0
    cy = float(feat.center[1]) if len(feat.center) >= 2 else 0.0
    kind = feat.kind

    if kind in ("through_hole", "blind_hole", "circular_cutout"):
        d = float(feat.diameter or 0.0)
        depth = float(feat.depth) if (kind == "blind_hole" or (feat.depth is not None and feat.depth > 0)) else None
        if kind == "blind_hole" and (depth is None or depth <= 0):
            raise ValueError(f"Blind hole '{feat.feature_id}' requires depth > 0 mm.")
        out = _apply_hole_cut(solid, cx, cy, d, depth, zmin, zmax)
        lbl = feat.label or f"{kind.replace('_', ' ').title()} Ø{d:g} mm at ({cx:g}, {cy:g})"
        return out, lbl

    if kind in ("slot", "pocket"):
        L = float(feat.length or 0.0)
        W = float(feat.width or 0.0)
        if L <= 0 or W <= 0:
            raise ValueError(f"{kind.title()} '{feat.feature_id}' requires positive length and width.")
        depth = float(feat.depth) if feat.depth is not None and feat.depth > 0 else None
        if depth is not None and depth >= total_h:
            raise ValueError(f"Pocket/slot depth ({depth:g} mm) must be less than height ({total_h:g} mm).")
        z_off = (zmax - depth) if depth is not None else (zmin - 1.5)
        cut_h = (depth + 1.0) if depth is not None else (total_h + 3.0)
        if kind == "slot":
            cutter = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).slot2D(max(L, W + 0.05), min(L, W), feat.angle_deg).extrude(cut_h)
        else:
            cutter = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).rect(L, W).extrude(cut_h)
        return solid.cut(cutter), feat.label or f"{kind.title()} {L:g}×{W:g} mm"

    if kind == "linear_hole_pattern":
        d = float(feat.diameter or 0.0)
        if d <= 0:
            raise ValueError("Linear hole pattern requires hole diameter > 0 mm.")
        pts: List[Tuple[float, float]] = []
        cnt = feat.count
        if feat.count_x and feat.count_y:
            nx, ny = int(feat.count_x), int(feat.count_y)
            sx = float(feat.spacing_x or max(d * 2.0, span_x / max(1, nx)))
            sy = float(feat.spacing_y or max(d * 2.0, span_y / max(1, ny)))
            x0 = cx - 0.5 * (nx - 1) * sx
            y0 = cy - 0.5 * (ny - 1) * sy
            for ix in range(nx):
                for iy in range(ny):
                    pts.append((x0 + ix * sx, y0 + iy * sy))
        elif cnt in (2, 4):
            ox = float(feat.edge_offset_x if feat.edge_offset_x is not None else min(span_x / 4.0, max(12.0, 1.8 * d)))
            oy = float(feat.edge_offset_y if feat.edge_offset_y is not None else min(span_y / 4.0, max(12.0, 1.8 * d)))
            hx = max(d / 2.0 + 1.0, span_x / 2.0 - ox)
            hy = max(d / 2.0 + 1.0, span_y / 2.0 - oy)
            mid_x = 0.5 * (xmin + xmax)
            mid_y = 0.5 * (ymin + ymax)
            if cnt == 4:
                pts = [(mid_x - hx, mid_y - hy), (mid_x + hx, mid_y - hy), (mid_x + hx, mid_y + hy), (mid_x - hx, mid_y + hy)]
            else:
                pts = [(mid_x - hx, mid_y), (mid_x + hx, mid_y)]
        else:
            n = max(1, int(cnt or 2))
            sx = float(feat.spacing_x or max(d * 2.0, (span_x * 0.6) / max(1, n - 1)))
            x0 = cx - 0.5 * (n - 1) * sx
            pts = [(x0 + i * sx, cy) for i in range(n)]

        depth = float(feat.depth) if feat.depth is not None and feat.depth > 0 else None
        out = solid
        for px, py in pts:
            out = _apply_hole_cut(out, px, py, d, depth, zmin, zmax)
        return out, feat.label or f"{len(pts)}× Ø{d:g} mm linear hole pattern"

    if kind == "circular_hole_pattern":
        d = float(feat.diameter or 0.0)
        n = int(feat.count or 0)
        pcd = float(feat.pcd or 0.0)
        if d <= 0 or n <= 0 or pcd <= 0:
            raise ValueError("Circular hole pattern requires positive count, pcd, and diameter.")
        depth = float(feat.depth) if feat.depth is not None and feat.depth > 0 else None
        out = solid
        for i in range(n):
            ang = math.radians(float(feat.start_angle_deg) + (360.0 * i / n))
            px = cx + (pcd / 2.0) * math.cos(ang)
            py = cy + (pcd / 2.0) * math.sin(ang)
            out = _apply_hole_cut(out, px, py, d, depth, zmin, zmax)
        return out, feat.label or f"{n}× Ø{d:g} mm holes on PCD Ø{pcd:g} mm"

    if kind == "fillet":
        r = float(feat.radius or 0.0)
        if r <= 0:
            raise ValueError("Fillet radius must be > 0 mm.")
        try:
            selector = "|Z" if feat.edge_scope == "vertical" else (">Z" if feat.edge_scope == "top" else ("<Z" if feat.edge_scope == "bottom" else None))
            out = (solid.edges(selector) if selector else solid.edges()).fillet(r)
            return out, feat.label or f"Fillet R{r:g} mm ({feat.edge_scope})"
        except Exception as exc:
            raise ValueError(f"Fillet R{r:g} mm exceeds geometric edge limits: {exc}") from exc

    if kind == "chamfer":
        c = float(feat.size or 0.0)
        if c <= 0:
            raise ValueError("Chamfer size must be > 0 mm.")
        try:
            if feat.edge_scope == "top":
                sel = ">Z"
            elif feat.edge_scope == "bottom":
                sel = "<Z"
            elif feat.edge_scope == "vertical":
                sel = "|Z"
            elif feat.edge_scope == "ends":
                sel = "<X or >X"
            else:
                sel = None
            out = (solid.edges(sel) if sel else solid.edges()).chamfer(c)
            return out, feat.label or f"Chamfer C{c:g} mm ({feat.edge_scope})"
        except Exception as exc:
            raise ValueError(f"Chamfer C{c:g} mm exceeds edge/face limits: {exc}") from exc

    raise ValueError(f"Unsupported CAD feature kind: {kind}")


def build_custom_cad_workplane(spec: CustomCADSpec) -> Tuple[cq.Workplane, List[str]]:
    """Build verified CadQuery Workplane deterministically from CustomCADSpec JSON."""
    if not spec.primitives:
        raise ValueError("CustomCADSpec must contain at least one primary solid primitive.")

    first_union_idx = next((i for i, p in enumerate(spec.primitives) if p.operation == "union"), None)
    if first_union_idx is None:
        raise ValueError("At least one 'union' base primitive is required before cutting features.")

    solid, first_lbl = _build_primitive(spec.primitives[first_union_idx])
    features_summary: List[str] = [first_lbl]

    for idx, prim in enumerate(spec.primitives):
        if idx == first_union_idx:
            continue
        part, lbl = _build_primitive(prim)
        solid = solid.cut(part) if prim.operation == "cut" else solid.union(part)
        features_summary.append(lbl)

    for feat in spec.features:
        solid, flbl = _apply_feature(solid, feat)
        if flbl:
            features_summary.append(flbl)

    shape = solid.val()
    if not bool(shape.isValid()) or float(shape.Volume()) <= 0.0:
        raise ValueError("Generated custom B-Rep solid failed OpenCASCADE validity or volume checks.")

    return solid, features_summary
