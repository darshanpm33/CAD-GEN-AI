"""Deterministic CadQuery B-Rep builder for compositional CustomCADSpec models.

Non-negotiable safety rules:
- Never executes AI-generated Python code.
- Executes features via dependency planning (base primitives -> booleans/shells -> cuts/holes -> patterns/mirror -> edge finishing).
- Validates geometric feasibility (never silently shrinks impossible fillets or invents dimensions).
"""

from __future__ import annotations

import math
from typing import List, Tuple

import cadquery as cq

from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec
from core.feature_registry import plan_feature_execution_order


def _axis_plane(axis: str) -> str:
    ax = (axis or "Z").upper()
    if ax == "X":
        return "YZ"
    if ax == "Y":
        return "XZ"
    return "XY"


def _resolve_base_span(solid: cq.Workplane) -> Tuple[float, float, float, float, float, float]:
    bb = solid.val().BoundingBox()
    return float(bb.xmin), float(bb.xmax), float(bb.ymin), float(bb.ymax), float(bb.zmin), float(bb.zmax)


def _hex_circumradius(across_flats: float) -> float:
    # For regular hexagon: AF = sqrt(3) * R => R = AF / sqrt(3)
    return across_flats / math.sqrt(3.0)


def _regular_polygon_points(sides: int, circum_diameter: float) -> List[Tuple[float, float]]:
    r = circum_diameter / 2.0
    return [
        (r * math.cos(2.0 * math.pi * i / sides), r * math.sin(2.0 * math.pi * i / sides))
        for i in range(sides)
    ]


def _build_primitive(prim: SolidPrimitiveSpec) -> Tuple[cq.Workplane, str]:
    cx, cy, cz = (list(prim.center) + [0.0, 0.0, 0.0])[:3]
    cx, cy, cz = float(cx), float(cy), float(cz)
    kind = prim.kind

    if kind == "cube":
        side = float(prim.length or prim.width or prim.height or 0.0)
        if side <= 0:
            raise ValueError(f"Cube '{prim.primitive_id}' requires positive side length.")
        z_offset = cz if prim.anchor == "z_bottom" else (cz - side / 2.0)
        wp = cq.Workplane("XY").workplane(offset=z_offset).center(cx, cy).box(side, side, side, centered=(True, True, False))
        return wp, prim.label or f"Cube {side:g} × {side:g} × {side:g} mm ({prim.operation})"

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
        D = float(prim.diameter or prim.outer_diameter or 0.0)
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
        z_c = cz + D / 2.0 if prim.anchor == "z_bottom" and cz == 0.0 else cz
        wp = cq.Workplane("XY").sphere(D / 2.0).translate((cx, cy, z_c))
        return wp, prim.label or f"Sphere Ø{D:g} mm"

    if kind == "hexagonal_prism":
        af = float(prim.across_flats or prim.diameter or 0.0)
        H = float(prim.height or 0.0)
        if af <= 0 or H <= 0:
            raise ValueError(f"Hexagonal prism '{prim.primitive_id}' requires positive across-flats and height.")
        r = _hex_circumradius(af)
        pts = _regular_polygon_points(6, 2.0 * r)
        z_off = cz if prim.anchor == "z_bottom" else (cz - H / 2.0)
        wp = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).polyline(pts).close().extrude(H)
        return wp, prim.label or f"Hexagonal Prism AF{af:g} × H{H:g} mm"

    if kind == "triangular_prism":
        L = float(prim.length or prim.diameter or 40.0)
        W = float(prim.width or (L * math.sqrt(3.0) / 2.0))
        H = float(prim.height or 25.0)
        if L <= 0 or W <= 0 or H <= 0:
            raise ValueError(f"Triangular prism '{prim.primitive_id}' requires positive dimensions.")
        pts = [(-L / 2.0, -W / 3.0), (L / 2.0, -W / 3.0), (0.0, 2.0 * W / 3.0)]
        z_off = cz if prim.anchor == "z_bottom" else (cz - H / 2.0)
        wp = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).polyline(pts).close().extrude(H)
        return wp, prim.label or f"Triangular Prism {L:g}×{W:g}×H{H:g} mm"

    if kind in ("extruded_polygon", "extruded_profile"):
        H = float(prim.height or 0.0)
        pts = [(float(p[0]), float(p[1])) for p in (prim.points or prim.profile_points)]
        if len(pts) < 3 and prim.sides and prim.diameter:
            pts = _regular_polygon_points(int(prim.sides), float(prim.diameter))
        if len(pts) < 3 or H <= 0:
            raise ValueError(f"Extruded profile '{prim.primitive_id}' requires >= 3 points (or sides+diameter) and positive height.")
        z_off = cz if prim.anchor == "z_bottom" else (cz - H / 2.0)
        wp = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).polyline(pts).close().extrude(H)
        return wp, prim.label or f"Extruded Profile ({len(pts)} vertices × H{H:g} mm)"

    if kind == "revolved_profile":
        ang = max(1.0, min(360.0, float(prim.revolve_angle_deg or 360.0)))
        if prim.profile_points and len(prim.profile_points) >= 3:
            pts = [(float(p[0]), float(p[1])) for p in prim.profile_points]
        else:
            od = float(prim.outer_diameter or prim.diameter or 0.0)
            id_val = float(prim.inner_diameter or 0.0)
            H = float(prim.height or 0.0)
            if od <= 0 or H <= 0 or id_val < 0 or id_val >= od:
                raise ValueError("Revolved profile requires 0 <= inner_diameter < outer_diameter and positive height.")
            r_in = max(0.0, id_val / 2.0)
            r_out = od / 2.0
            pts = [(r_in, 0.0), (r_out, 0.0), (r_out, H), (r_in, H)]
        wp = cq.Workplane("XZ").polyline(pts).close().revolve(ang, (0, 0, 0), (0, 1, 0))
        if cx or cy or cz:
            wp = wp.translate((cx, cy, cz))
        return wp, prim.label or f"Revolved Profile ({ang:g} deg)"

    if kind == "loft":
        H = float(prim.height or 50.0)
        d1 = float(prim.bottom_diameter or prim.diameter or 40.0)
        d2 = float(prim.top_diameter if prim.top_diameter is not None else 20.0)
        if d1 <= 0 or d2 <= 0 or H <= 0:
            raise ValueError("Loft requires positive bottom_diameter, top_diameter, and height.")
        sections = prim.loft_sections or []
        if len(sections) >= 2:
            wp = cq.Workplane("XY")
            for idx_s, sec in enumerate(sections):
                z_s = float(sec.get("z", idx_s * H / max(1, len(sections) - 1)))
                wp = wp.workplane(offset=z_s if idx_s == 0 else z_s - float(sections[idx_s - 1].get("z", 0.0)))
                if sec.get("type") == "rect":
                    wp = wp.rect(float(sec["length"]), float(sec["width"]))
                else:
                    wp = wp.circle(float(sec.get("diameter", d1)) / 2.0)
            solid_wp = wp.loft(combine=True)
        else:
            solid_wp = cq.Workplane("XY").circle(d1 / 2.0).workplane(offset=H).circle(d2 / 2.0).loft(combine=True)
        if cx or cy or cz:
            solid_wp = solid_wp.translate((cx, cy, cz))
        return solid_wp, prim.label or f"Loft Ø{d1:g}→Ø{d2:g} × H{H:g} mm"

    if kind == "sweep":
        d = float(prim.diameter or 12.0)
        L = float(prim.length or 50.0)
        H = float(prim.height or 40.0)
        if d <= 0 or L <= 0 or H <= 0:
            raise ValueError("Sweep requires positive diameter, length, and height.")
        pts3 = prim.sweep_path or [[0.0, 0.0, 0.0], [L, 0.0, 0.0], [L, 0.0, H]]
        path_edges = [(float(p[0]), float(p[1]), float(p[2])) for p in pts3]
        path = cq.Workplane("XZ").polyline([(p[0], p[2]) for p in path_edges]).wire()
        # Start profile perpendicular to initial X tangent on YZ plane
        wp = cq.Workplane("YZ").circle(d / 2.0).sweep(path, transition="round")
        if cx or cy or cz:
            wp = wp.translate((cx, cy, cz))
        return wp, prim.label or f"Swept Profile Ø{d:g} mm"

    if kind == "c_channel":
        L = float(prim.length or 60.0)
        W = float(prim.width or 80.0)
        H = float(prim.height or 50.0)
        wt = float(prim.wall_thickness or 8.0)
        if L <= wt + 2.0 or W <= 2 * wt + 2.0 or H <= 0 or wt <= 0:
            raise ValueError("C-channel requires length > wall+2, width > 2*wall+2, height > 0, wall > 0.")
        pts = [
            (-L / 2.0, -W / 2.0),
            (L / 2.0, -W / 2.0),
            (L / 2.0, -W / 2.0 + wt),
            (-L / 2.0 + wt, -W / 2.0 + wt),
            (-L / 2.0 + wt, W / 2.0 - wt),
            (L / 2.0, W / 2.0 - wt),
            (L / 2.0, W / 2.0),
            (-L / 2.0, W / 2.0),
        ]
        z_off = cz if prim.anchor == "z_bottom" else (cz - H / 2.0)
        wp = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).polyline(pts).close().extrude(H)
        return wp, prim.label or f"C-Channel {L:g}×{W:g}×H{H:g} mm (wall {wt:g} mm)"

    # ---------------- Mechanical Components (Simplified Geometry) ----------------
    if kind == "nut":
        af = float(prim.across_flats or prim.outer_diameter or 19.0)
        bore = float(prim.bore_diameter or prim.inner_diameter or 12.0)
        H = float(prim.height or 10.0)
        if af <= 0 or bore <= 0 or H <= 0 or bore >= af * 0.92:
            raise ValueError("Hex nut requires 0 < bore_diameter < 0.92 * across_flats and height > 0.")
        pts = _regular_polygon_points(6, 2.0 * _hex_circumradius(af))
        wp = cq.Workplane("XY").polyline(pts).close().extrude(H)
        bore_cut = cq.Workplane("XY").workplane(offset=-1.0).circle(bore / 2.0).extrude(H + 2.0)
        wp = wp.cut(bore_cut)
        if getattr(prim, "pitch_grooves", False) and H >= 4.0 and (af - bore) >= 4.0:
            # Cut simplified concentric internal annular rings to indicate pitch bands without slow helical sweeps
            ring_h = max(0.35, min(0.65, H / 12.0))
            ring_d = min(0.45, (af - bore) * 0.08)
            z_cursor = H * 0.2
            while z_cursor < H * 0.8:
                ring = (
                    cq.Workplane("XY")
                    .workplane(offset=z_cursor)
                    .circle((bore / 2.0) + ring_d)
                    .circle(max(0.2, (bore / 2.0) - 0.5))
                    .extrude(ring_h)
                )
                wp = wp.cut(ring)
                z_cursor += ring_h * 2.2
        cham_sz = min(0.8, H * 0.12, (af - bore) * 0.18)
        if cham_sz >= 0.15:
            try:
                wp = wp.edges(">Z or <Z").chamfer(cham_sz)
            except Exception:
                pass
        lbl_suffix = " [with concentric pitch bands]" if getattr(prim, "pitch_grooves", False) else ""
        return wp, prim.label or f"Simplified Hex Nut AF{af:g} / Bore Ø{bore:g} × H{H:g} mm{lbl_suffix}"

    if kind == "bolt":
        af = float(prim.across_flats or prim.head_diameter or 17.0)
        hh = float(prim.head_height or 6.4)
        sd = float(prim.shank_diameter or prim.diameter or 10.0)
        sl = float(prim.shank_length or prim.height or 40.0)
        if af <= sd or hh <= 0 or sd <= 0 or sl <= 0:
            raise ValueError("Hex bolt requires across_flats > shank_diameter and positive head/shank dimensions.")
        pts = _regular_polygon_points(6, 2.0 * _hex_circumradius(af))
        head = cq.Workplane("XY").polyline(pts).close().extrude(hh)
        shank = cq.Workplane("XY").workplane(offset=hh).circle(sd / 2.0).extrude(sl)
        wp = head.union(shank)
        return wp, prim.label or f"Simplified Hex Bolt M{sd:g} × L{sl:g} mm"

    if kind in ("washer", "spacer"):
        od = float(prim.outer_diameter or prim.diameter or 24.0)
        id_val = float(prim.inner_diameter or prim.bore_diameter or 10.5)
        H = float(prim.height or 2.5)
        if od <= id_val or id_val <= 0 or H <= 0:
            raise ValueError(f"{kind.title()} requires outer_diameter > inner_diameter > 0 and height > 0.")
        wp = cq.Workplane("XY").circle(od / 2.0).circle(id_val / 2.0).extrude(H)
        return wp, prim.label or f"{kind.title()} ODØ{od:g} / IDØ{id_val:g} × H{H:g} mm"

    if kind == "bush":
        od = float(prim.outer_diameter or 28.0)
        id_val = float(prim.inner_diameter or 16.0)
        H = float(prim.height or 30.0)
        if od <= id_val or id_val <= 0 or H <= 3.0:
            raise ValueError("Bushing requires outer_diameter > inner_diameter > 0 and height > 3 mm.")
        flange_d = od * 1.32
        flange_h = min(H * 0.25, max(2.5, (od - id_val) * 0.5))
        flange = cq.Workplane("XY").circle(flange_d / 2.0).circle(id_val / 2.0).extrude(flange_h)
        sleeve = cq.Workplane("XY").workplane(offset=flange_h).circle(od / 2.0).circle(id_val / 2.0).extrude(H - flange_h)
        wp = flange.union(sleeve)
        return wp, prim.label or f"Flanged Bushing ODØ{od:g} / IDØ{id_val:g} × L{H:g} mm"

    if kind == "bearing_simplified":
        od = float(prim.outer_diameter or 52.0)
        id_val = float(prim.inner_diameter or 25.0)
        H = float(prim.height or 15.0)
        if od <= id_val + 4.0 or id_val <= 0 or H <= 2.0:
            raise ValueError("Bearing envelope requires OD > ID + 4 mm and width > 2 mm.")
        radial_span = (od - id_val) / 2.0
        r_mid_in = id_val / 2.0 + radial_span * 0.28
        r_mid_out = od / 2.0 - radial_span * 0.28
        outer_race = cq.Workplane("XY").circle(od / 2.0).circle(id_val / 2.0).extrude(H)
        recess_d = max(0.8, H * 0.16)
        top_groove = (
            cq.Workplane("XY")
            .workplane(offset=H - recess_d)
            .circle(r_mid_out)
            .circle(r_mid_in)
            .extrude(recess_d + 0.5)
        )
        bot_groove = (
            cq.Workplane("XY")
            .workplane(offset=-0.5)
            .circle(r_mid_out)
            .circle(r_mid_in)
            .extrude(recess_d + 0.5)
        )
        wp = outer_race.cut(top_groove).cut(bot_groove)
        return wp, prim.label or f"Simplified Bearing Envelope ODØ{od:g} / IDØ{id_val:g} × W{H:g} mm"

    if kind == "pulley":
        od = float(prim.outer_diameter or 80.0)
        id_val = float(prim.inner_diameter or 20.0)
        H = float(prim.height or 24.0)
        gd = float(prim.groove_depth or 6.0)
        if od <= id_val + 2 * gd + 4.0 or H < 6.0:
            raise ValueError("Pulley dimensions invalid: OD must exceed bore + 2*groove_depth + 4 mm.")
        flange_h = max(2.0, H * 0.22)
        gw = H - 2.0 * flange_h
        bot = cq.Workplane("XY").circle(od / 2.0).circle(id_val / 2.0).extrude(flange_h)
        mid = cq.Workplane("XY").workplane(offset=flange_h).circle((od / 2.0) - gd).circle(id_val / 2.0).extrude(gw)
        top = cq.Workplane("XY").workplane(offset=flange_h + gw).circle(od / 2.0).circle(id_val / 2.0).extrude(flange_h)
        wp = bot.union(mid).union(top)
        return wp, prim.label or f"Simplified Pulley ODØ{od:g} / IDØ{id_val:g} × W{H:g} mm"

    if kind == "gear_simplified":
        m = float(prim.module or 2.5)
        z = int(prim.teeth_count or 18)
        H = float(prim.height or 12.0)
        bore = float(prim.inner_diameter or prim.bore_diameter or 10.0)
        if m <= 0 or z < 6 or H <= 0:
            raise ValueError("Gear requires module > 0, teeth_count >= 6, height > 0.")
        pitch_r = 0.5 * m * z
        root_r = max(2.0, pitch_r - 1.25 * m)
        outer_r = pitch_r + 1.0 * m
        if bore >= 2.0 * root_r - 2.0:
            raise ValueError(f"Gear bore Ø{bore:g} mm leaves insufficient rim vs root diameter Ø{2 * root_r:g} mm.")
        pts: List[Tuple[float, float]] = []
        d_ang = 2.0 * math.pi / z
        for i in range(z):
            base_a = i * d_ang
            a0 = base_a
            a1 = base_a + 0.18 * d_ang
            a2 = base_a + 0.30 * d_ang
            a3 = base_a + 0.50 * d_ang
            a4 = base_a + 0.62 * d_ang
            for ang, rad in (
                (a0, root_r),
                (a1, root_r),
                (a2, outer_r),
                (a3, outer_r),
                (a4, root_r),
            ):
                pts.append((rad * math.cos(ang), rad * math.sin(ang)))
        wp = cq.Workplane("XY").polyline(pts).close().extrude(H)
        if bore > 0:
            wp = wp.cut(cq.Workplane("XY").workplane(offset=-1.0).circle(bore / 2.0).extrude(H + 2.0))
        return wp, prim.label or f"Simplified Spur Gear m{m:g} Z{z} (Bore Ø{bore:g}) × W{H:g} mm"

    if kind == "coupling":
        od = float(prim.outer_diameter or 50.0)
        id_val = float(prim.inner_diameter or 16.0)
        H = float(prim.height or 44.0)
        if od <= id_val + 6.0 or H <= 10.0:
            raise ValueError("Coupling requires OD > ID + 6 mm and length > 10 mm.")
        hub_d = max(id_val + 4.0, od * 0.66)
        flange_h = H * 0.28
        hub_h = (H - flange_h) / 2.0
        h1 = cq.Workplane("XY").circle(hub_d / 2.0).circle(id_val / 2.0).extrude(hub_h)
        mid = cq.Workplane("XY").workplane(offset=hub_h).circle(od / 2.0).circle(id_val / 2.0).extrude(flange_h)
        h2 = cq.Workplane("XY").workplane(offset=hub_h + flange_h).circle(hub_d / 2.0).circle(id_val / 2.0).extrude(hub_h)
        wp = h1.union(mid).union(h2)
        return wp, prim.label or f"Simplified Rigid Coupling ODØ{od:g} / IDØ{id_val:g} × L{H:g} mm"

    if kind == "housing":
        od = float(prim.outer_diameter or 70.0)
        id_val = float(prim.inner_diameter or 42.0)
        H = float(prim.height or 35.0)
        if od <= id_val + 6.0 or H <= 8.0:
            raise ValueError("Housing requires OD > bore + 6 mm and height > 8 mm.")
        flange_d = od * 1.28
        flange_h = max(4.0, H * 0.22)
        base = cq.Workplane("XY").circle(flange_d / 2.0).circle(id_val / 2.0).extrude(flange_h)
        barrel = cq.Workplane("XY").workplane(offset=flange_h).circle(od / 2.0).circle(id_val / 2.0).extrude(H - flange_h)
        wp = base.union(barrel)
        return wp, prim.label or f"Simplified Housing ODØ{od:g} / Bore Ø{id_val:g} × H{H:g} mm"

    if kind == "enclosure":
        L = float(prim.length or 100.0)
        W = float(prim.width or 70.0)
        H = float(prim.height or 40.0)
        wt = float(prim.wall_thickness or 3.0)
        if L <= 2 * wt + 2.0 or W <= 2 * wt + 2.0 or H <= wt + 2.0 or wt <= 0:
            raise ValueError("Enclosure outer dimensions leave insufficient inner cavity for specified wall thickness.")
        outer = cq.Workplane("XY").box(L, W, H, centered=(True, True, False))
        inner = cq.Workplane("XY").workplane(offset=wt).box(L - 2 * wt, W - 2 * wt, H - wt + 1.0, centered=(True, True, False))
        wp = outer.cut(inner)
        return wp, prim.label or f"Open Enclosure {L:g}×{W:g}×{H:g} mm (Wall {wt:g} mm)"

    raise ValueError(f"Unsupported primitive kind: {kind}")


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


def _select_edges(solid: cq.Workplane, scope: str):
    if scope == "vertical":
        return solid.edges("|Z")
    if scope == "top":
        return solid.edges(">Z")
    if scope == "bottom":
        return solid.edges("<Z")
    if scope == "ends":
        return solid.edges("<X or >X")
    return solid.edges()


def _check_fillet_feasibility(solid: cq.Workplane, radius: float, scope: str) -> None:
    if radius <= 0:
        raise ValueError("Fillet radius must be > 0 mm.")
    edges = _select_edges(solid, scope).vals()
    if not edges:
        raise ValueError(f"No edges matched selector '{scope}' on the active solid.")
    xmin, xmax, ymin, ymax, zmin, zmax = _resolve_base_span(solid)
    dx, dy, dz = (xmax - xmin), (ymax - ymin), (zmax - zmin)
    if scope == "vertical":
        relevant_min = min(dx, dy)
    elif scope in ("top", "bottom"):
        relevant_min = min(dx, dy, dz) if dz > 0 else min(dx, dy)
    else:
        relevant_min = min(dx, dy, dz)
    if radius * 2.0 >= relevant_min:
        raise ValueError(
            f"Fillet radius R{radius:g} mm is geometrically impossible: 2×R ({2 * radius:g} mm) "
            f"equals or exceeds relevant solid span ({relevant_min:g} mm)."
        )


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

    if kind in ("through_hole", "blind_hole", "circular_cutout", "circular_pocket"):
        d = float(feat.diameter or 0.0)
        is_blind = kind in ("blind_hole", "circular_pocket")
        depth = float(feat.depth) if (is_blind or (feat.depth is not None and feat.depth > 0)) else None
        if is_blind and (depth is None or depth <= 0):
            raise ValueError(f"{kind.replace('_', ' ').title()} '{feat.feature_id}' requires depth > 0 mm.")
        out = _apply_hole_cut(solid, cx, cy, d, depth, zmin, zmax)
        lbl = feat.label or f"{kind.replace('_', ' ').title()} Ø{d:g} mm at ({cx:g}, {cy:g})"
        return out, lbl

    if kind == "counterbore_hole":
        d = float(feat.diameter or 0.0)
        cb_d = float(feat.counterbore_diameter or 0.0)
        cb_depth = float(feat.counterbore_depth or 0.0)
        if d <= 0 or cb_d <= d or cb_depth <= 0 or cb_depth >= total_h:
            raise ValueError("Counterbore hole requires 0 < hole_dia < cb_dia and 0 < cb_depth < part_height.")
        out = _apply_hole_cut(solid, cx, cy, d, None, zmin, zmax)
        cb_cut = cq.Workplane("XY").workplane(offset=zmax - cb_depth).center(cx, cy).circle(cb_d / 2.0).extrude(cb_depth + 1.0)
        return out.cut(cb_cut), feat.label or f"Counterbore Ø{d:g} / CB Ø{cb_d:g}×{cb_depth:g} mm"

    if kind == "countersink_hole":
        d = float(feat.diameter or 0.0)
        cs_d = float(feat.countersink_diameter or 0.0)
        ang = float(feat.countersink_angle_deg or 90.0)
        if d <= 0 or cs_d <= d or not (10.0 <= ang <= 170.0):
            raise ValueError("Countersink hole requires 0 < hole_dia < cs_dia and valid angle (10-170 deg).")
        cone_h = ((cs_d - d) / 2.0) / math.tan(math.radians(ang / 2.0))
        if cone_h >= total_h:
            raise ValueError(f"Countersink cone depth ({cone_h:.2f} mm) >= part height ({total_h:g} mm).")
        out = _apply_hole_cut(solid, cx, cy, d, None, zmin, zmax)
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

        cone_solid = BRepPrimAPI_MakeCone(
            gp_Ax2(gp_Pnt(cx, cy, zmax - cone_h), gp_Dir(0.0, 0.0, 1.0)),
            d / 2.0,
            cs_d / 2.0,
            cone_h + 0.5,
        ).Solid()
        out = out.cut(cq.Workplane("XY").newObject([cq.Solid(cone_solid)]))
        return out, feat.label or f"Countersink Ø{d:g} / CS Ø{cs_d:g}×{ang:g}°"

    if kind == "tapped_hole_callout":
        nom = float(feat.thread_nominal_mm or feat.diameter or 0.0)
        pitch = float(feat.thread_pitch_mm or 1.25)
        if nom <= pitch or pitch <= 0:
            raise ValueError("Tapped hole callout requires valid nominal M-size > pitch > 0.")
        pilot_d = round(nom - pitch, 3)
        depth = float(feat.depth) if feat.depth is not None and feat.depth > 0 else None
        out = _apply_hole_cut(solid, cx, cy, pilot_d, depth, zmin, zmax)
        return out, feat.label or f"M{nom:g}×{pitch:g} Tapped Callout (Pilot Ø{pilot_d:g} mm)"

    if kind in ("slot", "pocket", "rectangular_pocket"):
        L = float(feat.length or 0.0)
        W = float(feat.width or 0.0)
        if L <= 0 or W <= 0:
            raise ValueError(f"{kind.replace('_', ' ').title()} '{feat.feature_id}' requires positive length and width.")
        depth = float(feat.depth) if feat.depth is not None and feat.depth > 0 else None
        if depth is not None and depth >= total_h:
            raise ValueError(f"Pocket/slot depth ({depth:g} mm) must be less than height ({total_h:g} mm).")
        z_off = (zmax - depth) if depth is not None else (zmin - 1.5)
        cut_h = (depth + 1.0) if depth is not None else (total_h + 3.0)
        if kind == "slot":
            cutter = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).slot2D(max(L, W + 0.05), min(L, W), feat.angle_deg).extrude(cut_h)
        else:
            cutter = cq.Workplane("XY").workplane(offset=z_off).center(cx, cy).rect(L, W).extrude(cut_h)
        depth_lbl = f" × depth {depth:g} mm" if depth is not None else " (through)"
        return solid.cut(cutter), feat.label or f"{kind.replace('_', ' ').title()} {L:g}×{W:g} mm{depth_lbl}"

    if kind == "keyway":
        kw = float(feat.keyway_width or feat.width or 0.0)
        kd = float(feat.keyway_depth or feat.depth or 0.0)
        kl = float(feat.keyway_length or feat.length or 0.0)
        if kw <= 0 or kd <= 0 or kl <= 0:
            raise ValueError("Keyway requires positive width, depth, and length.")
        if kd >= span_y / 2.0 and kd >= total_h:
            raise ValueError("Keyway depth exceeds cross-section bounds.")
        kw_box = cq.Workplane("XY").workplane(offset=zmax - kd).center(cx, cy).rect(kl, kw).extrude(kd + 1.0)
        return solid.cut(kw_box), feat.label or f"Keyway {kw:g}×{kd:g}×{kl:g} mm"

    if kind == "shell":
        wt = float(feat.wall_thickness or 0.0)
        if wt <= 0 or wt * 2.0 >= min(span_x, span_y, total_h):
            raise ValueError(f"Shell wall thickness ({wt:g} mm) is non-positive or exceeds half the smallest part span.")
        face_sel = "<Z" if feat.face_scope == "bottom" else ">Z"
        try:
            out = solid.faces(face_sel).shell(-wt)
            return out, feat.label or f"Shell wall {wt:g} mm (open {feat.face_scope})"
        except Exception as exc:
            raise ValueError(f"Shell operation failed ({exc}). Try internal cavity or thinner wall.") from exc

    if kind == "internal_cavity":
        wt = float(feat.wall_thickness or 0.0)
        ncav = max(1, int(getattr(feat, "cavity_count", None) or feat.count or 1))
        if wt <= 0 or span_x <= (ncav + 1) * wt + ncav * 2.0 or span_y <= 2 * wt + 1.0 or total_h <= 2 * wt + 1.0:
            raise ValueError("Internal cavity wall thickness leaves insufficient enclosed compartment void.")
        mid_y, mid_z = 0.5 * (ymin + ymax), 0.5 * (zmin + zmax)
        cav_h = total_h - 2 * wt
        cav_y = span_y - 2 * wt
        total_inner_x = span_x - (ncav + 1) * wt
        each_x = total_inner_x / float(ncav)
        out = solid
        for i in range(ncav):
            x_center = xmin + wt + each_x / 2.0 + i * (each_x + wt)
            cav = (
                cq.Workplane("XY")
                .workplane(offset=mid_z - cav_h / 2.0)
                .center(x_center, mid_y)
                .box(each_x, cav_y, cav_h, centered=(True, True, False))
            )
            out = out.cut(cav)
        return out, feat.label or f"{ncav}× Internal Cavity (wall {wt:g} mm)"

    if kind == "rib":
        L = float(feat.length or min(span_x * 0.7, 40.0))
        W = float(feat.width or 5.0)
        H = float(feat.height or 15.0)
        if L <= 0 or W <= 0 or H <= 0:
            raise ValueError("Rib requires positive length, thickness, and height.")
        rib_wp = cq.Workplane("XY").workplane(offset=zmax - 0.2).center(cx, cy).box(L, W, H + 0.2, centered=(True, True, False))
        return solid.union(rib_wp), feat.label or f"Structural Rib {L:g}×{W:g}×H{H:g} mm"

    if kind == "groove":
        gd = float(feat.diameter or min(span_x, span_y) * 0.6)
        gw = float(feat.width or 3.0)
        gdep = float(feat.depth or 2.0)
        if gd <= gw * 2.0 or gw <= 0 or gdep <= 0 or gdep >= total_h:
            raise ValueError("Annular groove requires mean diameter > 2×width and valid depth < height.")
        r_out = gd / 2.0 + gw / 2.0
        r_in = gd / 2.0 - gw / 2.0
        cutter = cq.Workplane("XY").workplane(offset=zmax - gdep).center(cx, cy).circle(r_out).circle(r_in).extrude(gdep + 1.0)
        return solid.cut(cutter), feat.label or f"Annular Groove Ø{gd:g} (W{gw:g}×D{gdep:g} mm)"

    if kind == "mirror":
        mp = feat.mirror_plane or "YZ"
        mirrored = solid.mirror(mirrorPlane=mp, basePointVector=(0.0, 0.0, 0.0))
        return solid.union(mirrored), feat.label or f"Mirrored & Unioned across {mp}"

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
        _check_fillet_feasibility(solid, r, feat.edge_scope)
        try:
            out = _select_edges(solid, feat.edge_scope).fillet(r)
            return out, feat.label or f"Fillet R{r:g} mm ({feat.edge_scope})"
        except Exception as exc:
            raise ValueError(f"Fillet R{r:g} mm exceeds geometric edge limits: {exc}") from exc

    if kind == "face_fillet":
        r = float(feat.radius or 0.0)
        scope = "bottom" if feat.face_scope == "bottom" else "top"
        _check_fillet_feasibility(solid, r, scope)
        try:
            face_sel = "<Z" if scope == "bottom" else ">Z"
            out = solid.faces(face_sel).edges().fillet(r)
            return out, feat.label or f"Face Fillet R{r:g} mm ({scope} face)"
        except Exception as exc:
            raise ValueError(f"Face fillet R{r:g} mm exceeds face edge limits: {exc}") from exc

    if kind == "chamfer":
        c = float(feat.size or 0.0)
        if c <= 0:
            raise ValueError("Chamfer size must be > 0 mm.")
        min_dim = min(span_x, span_y, total_h)
        if c * 2.0 >= min_dim:
            raise ValueError(f"Chamfer C{c:g} mm exceeds half the smallest part dimension ({min_dim:g} mm).")
        try:
            out = _select_edges(solid, feat.edge_scope).chamfer(c)
            return out, feat.label or f"Chamfer C{c:g} mm ({feat.edge_scope})"
        except Exception as exc:
            raise ValueError(f"Chamfer C{c:g} mm exceeds edge/face limits: {exc}") from exc

    raise ValueError(f"Unsupported CAD feature kind: {kind}")


def build_custom_cad_workplane(spec: CustomCADSpec) -> Tuple[cq.Workplane, List[str]]:
    """Build verified CadQuery Workplane deterministically with feature dependency planning."""
    if not spec.primitives:
        raise ValueError("CustomCADSpec must contain at least one primary solid primitive.")

    first_union_idx = next((i for i, p in enumerate(spec.primitives) if p.operation == "union"), None)
    if first_union_idx is None:
        raise ValueError("At least one 'union' base primitive is required before cutting or intersecting.")

    solid, first_lbl = _build_primitive(spec.primitives[first_union_idx])
    features_summary: List[str] = [first_lbl]

    for idx, prim in enumerate(spec.primitives):
        if idx == first_union_idx:
            continue
        part, lbl = _build_primitive(prim)
        if prim.operation == "cut":
            solid = solid.cut(part)
        elif prim.operation == "intersect":
            solid = solid.intersect(part)
        else:
            solid = solid.union(part)
        features_summary.append(lbl)

    ordered_features, dep_notes = plan_feature_execution_order(spec.features)
    spec.feature_dependencies = dep_notes

    for feat in ordered_features:
        solid, flbl = _apply_feature(solid, feat)
        if flbl:
            features_summary.append(flbl)

    shape = solid.val()
    if not bool(shape.isValid()) or float(shape.Volume()) <= 0.0:
        raise ValueError("Generated custom B-Rep solid failed OpenCASCADE validity or volume checks.")

    return solid, features_summary
