"""Deterministic CadQuery 3D CAD engine.

Non-negotiable rule:
- Geometry is 100% deterministic Python/CadQuery code driven by validated JSON parameters.
- The LLM never invents geometry.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
import tempfile
import threading
from typing import Any, Dict, Iterator, List, Tuple

_CAD_EXEC_SEM = threading.BoundedSemaphore(value=1)


@contextmanager
def cad_execution_slot(timeout_seconds: float = 45.0) -> Iterator[None]:
    """Serialize heavy OpenCASCADE / image-analysis work to protect 512 MB RAM containers."""
    acquired = _CAD_EXEC_SEM.acquire(timeout=timeout_seconds)
    if not acquired:
        raise TimeoutError("CAD processing queue is busy. Please retry in a few seconds.")
    try:
        yield
    finally:
        _CAD_EXEC_SEM.release()

import cadquery as cq
import trimesh

from core.schemas import BoundingBox, CADModelResult, MeshData, TemplateType
from core.validators import validate_parameters


def build_cadquery_workplane(template: TemplateType, params: Dict[str, Any]) -> Tuple[cq.Workplane, List[str]]:
    """Build deterministic CadQuery solid from validated parameters.

    Returns (workplane, feature_summary).
    """
    validation = validate_parameters(template, params)
    if not validation.is_valid:
        missing = ", ".join(validation.missing_parameters)
        issue_msgs = "; ".join(i.message for i in validation.issues)
        raise ValueError(
            f"Cannot generate geometry until parameters are complete and valid. "
            f"Missing: [{missing}]. Issues: [{issue_msgs}]"
        )

    features: List[str] = []

    if template == TemplateType.SHAFT:
        length = float(params["length"])
        diameter = float(params["diameter"])
        radius = diameter / 2.0
        wp = cq.Workplane("YZ").circle(radius).extrude(length)
        features.append(f"Cylindrical shaft: Ø{diameter:g} mm × L{length:g} mm")

        if bool(params.get("has_keyway")):
            kw_w = float(params["keyway_width"])
            kw_d = float(params["keyway_depth"])
            kw_l = float(params["keyway_length"])
            kw_off = float(params["keyway_offset"])

            # Cut rectangular keyway slot radially from top crest (z = +radius) down by kw_d
            cut_height = kw_d + 4.0
            cutter = (
                cq.Workplane("XY")
                .box(kw_l, kw_w, cut_height, centered=(False, True, False))
                .translate((kw_off, 0.0, radius - kw_d))
            )
            wp = wp.cut(cutter)
            features.append(
                f"Keyway slot: W{kw_w:g} × D{kw_d:g} × L{kw_l:g} mm @ offset {kw_off:g} mm"
            )

        chamfer = float(params.get("chamfer") or 0.0)
        if chamfer > 0.0:
            wp = wp.edges("<X or >X").chamfer(chamfer)
            features.append(f"End chamfers: C{chamfer:g} mm")

    elif template == TemplateType.STEPPED_SHAFT:
        l1 = float(params["length_1"])
        d1 = float(params["diameter_1"])
        l2 = float(params["length_2"])
        d2 = float(params["diameter_2"])

        wp1 = cq.Workplane("YZ").circle(d1 / 2.0).extrude(l1)
        wp2 = cq.Workplane("YZ").workplane(offset=l1).circle(d2 / 2.0).extrude(l2)
        wp = wp1.union(wp2)
        features.append(f"Stepped shaft Stage 1: Ø{d1:g} mm × L{l1:g} mm")
        features.append(f"Stepped shaft Stage 2: Ø{d2:g} mm × L{l2:g} mm")

        if bool(params.get("has_keyway")):
            kw_w = float(params["keyway_width"])
            kw_d = float(params["keyway_depth"])
            kw_l = float(params["keyway_length"])
            kw_off = float(params["keyway_offset"])
            cut_height = kw_d + 4.0
            cutter = (
                cq.Workplane("XY")
                .box(kw_l, kw_w, cut_height, centered=(False, True, False))
                .translate((kw_off, 0.0, (d1 / 2.0) - kw_d))
            )
            wp = wp.cut(cutter)
            features.append(
                f"Stage 1 Keyway: W{kw_w:g} × D{kw_d:g} × L{kw_l:g} mm @ offset {kw_off:g} mm"
            )

        chamfer = float(params.get("chamfer") or 0.0)
        if chamfer > 0.0:
            wp = wp.edges("<X or >X").chamfer(chamfer)
            features.append(f"End chamfers: C{chamfer:g} mm")

    elif template == TemplateType.CIRCULAR_FLANGE:
        import math

        od = float(params["outer_diameter"])
        bore = float(params["bore_diameter"])
        thickness = float(params["thickness"])
        pcd = float(params["bolt_circle_diameter"])
        hd = float(params["hole_diameter"])
        hc = int(params.get("hole_count", 4))

        wp = (
            cq.Workplane("XY")
            .circle(od / 2.0)
            .circle(bore / 2.0)
            .extrude(thickness)
        )
        pts = [
            (
                (pcd / 2.0) * math.cos(2.0 * math.pi * i / hc),
                (pcd / 2.0) * math.sin(2.0 * math.pi * i / hc),
            )
            for i in range(hc)
        ]
        wp = wp.faces(">Z").workplane().pushPoints(pts).hole(hd)
        features.append(f"Circular flange: OD Ø{od:g} mm, Bore Ø{bore:g} mm, T={thickness:g} mm")
        features.append(f"{hc}× Ø{hd:g} mm bolt holes on PCD Ø{pcd:g} mm")

        chamfer = float(params.get("chamfer") or 0.0)
        if chamfer > 0.0:
            wp = wp.faces(">Z").edges().chamfer(chamfer)
            features.append(f"Top face chamfers: C{chamfer:g} mm")

    elif template == TemplateType.RECTANGULAR_PLATE:
        length = float(params["length"])
        width = float(params["width"])
        thickness = float(params["thickness"])
        fillet = float(params.get("corner_fillet") or 0.0)
        chamfer = float(params.get("chamfer") or 0.0)

        wp = cq.Workplane("XY").box(length, width, thickness, centered=(True, True, False))
        features.append(f"Rectangular plate: {length:g} × {width:g} × {thickness:g} mm")
        if fillet > 0.0:
            wp = wp.edges("|Z").fillet(fillet)
            features.append(f"Corner fillets: R{fillet:g} mm")
        if chamfer > 0.0:
            wp = wp.faces(">Z").edges().chamfer(chamfer)
            features.append(f"Top perimeter chamfer: C{chamfer:g} mm")
        if bool(params.get("has_slot")):
            sl = float(params["slot_length"])
            sw = float(params["slot_width"])
            wp = wp.faces(">Z").workplane().slot2D(sl, sw).cutThruAll()
            features.append(f"Centered slot: {sl:g} × {sw:g} mm")

    elif template == TemplateType.MOUNTING_PLATE:
        length = float(params["length"])
        width = float(params["width"])
        thickness = float(params["thickness"])
        hd = float(params["hole_diameter"])
        ox = float(params["hole_edge_offset_x"])
        oy = float(params["hole_edge_offset_y"])
        hc = int(params.get("hole_count", 4))
        fillet = float(params.get("corner_fillet") or 0.0)
        hole_depth = params.get("hole_depth")

        wp = cq.Workplane("XY").box(length, width, thickness, centered=(True, True, False))
        features.append(f"Base plate: {length:g} × {width:g} × {thickness:g} mm")
        if fillet > 0.0:
            wp = wp.edges("|Z").fillet(fillet)
            features.append(f"Corner fillets: R{fillet:g} mm")

        hx = length / 2.0 - ox
        hy = width / 2.0 - oy
        if hc == 4:
            pts = [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]
        else:
            pts = [(-hx, 0.0), (hx, 0.0)]

        if hole_depth is not None and float(hole_depth) > 0.0:
            hd_depth = float(hole_depth)
            wp = wp.faces(">Z").workplane().pushPoints(pts).hole(hd, depth=hd_depth)
            features.append(
                f"{hc}× Ø{hd:g} mm blind holes (depth={hd_depth:g} mm, edge offset X={ox:g} mm, Y={oy:g} mm)"
            )
        else:
            wp = wp.faces(">Z").workplane().pushPoints(pts).hole(hd)
            features.append(f"{hc}× Ø{hd:g} mm mounting holes (edge offset X={ox:g} mm, Y={oy:g} mm)")

    elif template == TemplateType.L_BRACKET:
        leg_a = float(params["leg_a"])
        leg_b = float(params["leg_b"])
        width = float(params["width"])
        t = float(params["thickness"])
        fillet = float(params.get("inner_fillet") or 0.0)

        profile_pts = [
            (0.0, 0.0),
            (leg_a, 0.0),
            (leg_a, t),
            (t, t),
            (t, leg_b),
            (0.0, leg_b),
        ]
        wp = (
            cq.Workplane("XZ")
            .polyline(profile_pts)
            .close()
            .extrude(width / 2.0, both=True)
        )
        features.append(f"L-bracket: leg A={leg_a:g} mm, leg B={leg_b:g} mm, W={width:g} mm, T={t:g} mm")

        if fillet > 0.0:
            wp = wp.edges(cq.selectors.NearestToPointSelector((t, 0.0, t))).fillet(fillet)
            features.append(f"Inner bend fillet: R{fillet:g} mm")

        if bool(params.get("has_holes")):
            hd = float(params["hole_diameter"])
            cx_a = t + (leg_a - t) / 2.0
            cz_b = t + (leg_b - t) / 2.0
            # Cut horizontal leg hole along Z
            hole_a = (
                cq.Workplane("XY")
                .circle(hd / 2.0)
                .extrude(t + 4.0)
                .translate((cx_a, 0.0, -2.0))
            )
            # Cut vertical leg hole along X
            hole_b = (
                cq.Workplane("YZ")
                .circle(hd / 2.0)
                .extrude(t + 4.0)
                .translate((-2.0, 0.0, cz_b))
            )
            wp = wp.cut(hole_a).cut(hole_b)
            features.append(f"2× Ø{hd:g} mm leg mounting holes")

    elif template == TemplateType.SKETCH_2D:
        from core.sketch_cad_builder import build_sketch_cad_workplane
        from core.sketch_schemas import StructuredGeometry2D

        sg_raw = params.get("structured_geometry")
        sg = StructuredGeometry2D.model_validate(sg_raw) if not isinstance(sg_raw, StructuredGeometry2D) else sg_raw
        # Sync top-level editable extrusion/fillet/chamfer parameters onto structured model
        if params.get("extrusion_depth") is not None:
            sg.extrusion.extrusion_depth_mm = float(params["extrusion_depth"])
        if params.get("fillet_radius") is not None:
            sg.extrusion.fillet_radius_mm = float(params["fillet_radius"])
        if params.get("chamfer_size") is not None:
            sg.extrusion.chamfer_size_mm = float(params["chamfer_size"])
        wp, features = build_sketch_cad_workplane(sg)
    elif template == TemplateType.CUSTOM_CAD:
        from core.custom_cad_engine import build_custom_cad_workplane
        from core.custom_cad_schemas import CustomCADSpec

        cs_raw = params.get("custom_spec")
        spec = CustomCADSpec.model_validate(cs_raw) if not isinstance(cs_raw, CustomCADSpec) else cs_raw
        wp, features = build_custom_cad_workplane(spec)
    else:
        raise ValueError(f"Unsupported template: {template}")

    return wp, features


def extract_mesh_via_stl(wp: cq.Workplane, tolerance: float = 0.05) -> MeshData:
    """Export workplane to temporary STL and parse via trimesh for reliable Plotly Mesh3d rendering."""
    with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        cq.exporters.export(wp, tmp_path, exportType="STL", tolerance=tolerance, angularTolerance=0.1)
        loaded = trimesh.load(tmp_path, force="mesh")
        if isinstance(loaded, trimesh.Scene):
            loaded = loaded.dump(concatenate=True)
        vertices = loaded.vertices.tolist()
        faces = loaded.faces.tolist()
        return MeshData(
            vertices=vertices,
            faces=faces,
            vertex_count=len(vertices),
            face_count=len(faces),
        )
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _compute_requested_vs_actual(
    template: TemplateType,
    params: Dict[str, Any],
    bbox: BoundingBox,
    dim_tolerance_mm: float = 0.05,
) -> Dict[str, Any]:
    """Build factual requested-vs-actual dimensional audit dictionary in mm with configurable tolerance."""
    actual = {"dx": bbox.dx, "dy": bbox.dy, "dz": bbox.dz}
    expected: Dict[str, float] = {}
    if template == TemplateType.CUSTOM_CAD and isinstance(params.get("custom_spec"), dict):
        prims = params["custom_spec"].get("primitives") or []
        feats = params["custom_spec"].get("features") or []
        has_envelope_expand = any(
            f.get("enabled", True) and f.get("kind") in ("mirror", "rib")
            for f in feats
        )
        if len(prims) == 1 and prims[0].get("operation", "union") == "union" and not has_envelope_expand:
            p = prims[0]
            k = p.get("kind")
            if k in ("cube", "box", "c_channel", "enclosure"):
                for fld, ax in (("length", "dx"), ("width", "dy"), ("height", "dz")):
                    if p.get(fld) is not None:
                        expected[ax] = round(float(p[fld]), 4)
            elif k in ("cylinder", "circular_profile", "nut", "washer", "spacer"):
                d_val = p.get("outer_diameter") or p.get("diameter")
                h_val = p.get("height")
                if d_val is not None:
                    expected["dx"] = round(float(d_val), 4)
                    expected["dy"] = round(float(d_val), 4)
                if h_val is not None:
                    expected["dz"] = round(float(h_val), 4)
            elif k == "bush":
                # Flanged bushing collar OD is 1.32 × sleeve OD by construction
                d_val = p.get("outer_diameter") or p.get("diameter")
                h_val = p.get("height")
                if d_val is not None:
                    collar = round(float(d_val) * 1.32, 4)
                    expected["dx"] = collar
                    expected["dy"] = collar
                if h_val is not None:
                    expected["dz"] = round(float(h_val), 4)
    elif template == TemplateType.L_BRACKET:
        if params.get("leg_a") is not None:
            expected["dx"] = round(float(params["leg_a"]), 4)
        if params.get("width") is not None:
            expected["dy"] = round(float(params["width"]), 4)
        if params.get("leg_b") is not None:
            expected["dz"] = round(float(params["leg_b"]), 4)
    elif template == TemplateType.CIRCULAR_FLANGE:
        if params.get("outer_diameter") is not None:
            od = round(float(params["outer_diameter"]), 4)
            expected["dx"] = od
            expected["dy"] = od
        if params.get("thickness") is not None:
            expected["dz"] = round(float(params["thickness"]), 4)
    elif template in (TemplateType.SHAFT, TemplateType.STEPPED_SHAFT):
        if params.get("length") is not None:
            expected["dx"] = round(float(params["length"]), 4)
        elif params.get("length_1") is not None and params.get("length_2") is not None:
            expected["dx"] = round(float(params["length_1"]) + float(params["length_2"]), 4)
    elif template in (TemplateType.RECTANGULAR_PLATE, TemplateType.MOUNTING_PLATE):
        for fld, ax in (("length", "dx"), ("width", "dy"), ("thickness", "dz")):
            if params.get(fld) is not None:
                expected[ax] = round(float(params[fld]), 4)
    deltas = {
        ax: round(abs(actual[ax] - exp_v), 4)
        for ax, exp_v in expected.items()
        if ax in actual
    }
    mismatches = [
        f"{ax}: requested {expected[ax]:g} mm vs actual {actual[ax]:g} mm (delta={d:g} mm > tol={dim_tolerance_mm:g} mm)"
        for ax, d in deltas.items()
        if d > float(dim_tolerance_mm)
    ]
    return {
        "requested_mm": expected,
        "actual_bbox_mm": actual,
        "abs_delta_mm": deltas,
        "tolerance_mm": float(dim_tolerance_mm),
        "within_tolerance": len(mismatches) == 0,
        "tolerance_mismatches": mismatches,
    }


def generate_cad_model(
    template: TemplateType,
    part_name: str,
    params: Dict[str, Any],
    include_mesh: bool = True,
    dim_tolerance_mm: float = 0.05,
) -> Tuple[CADModelResult, cq.Workplane]:
    """Generate and validate the 3D solid, returning structured CADModelResult + Workplane."""
    with cad_execution_slot():
        wp, features = build_cadquery_workplane(template, params)
        shape = wp.val()
        solids = wp.solids().vals()
        faces = wp.faces().vals()
        edges = wp.edges().vals()

        is_valid = bool(shape.isValid())
        volume = float(shape.Volume())
        area = float(shape.Area())
        bb = shape.BoundingBox()
        com = shape.Center()

        if not is_valid or volume <= 0.0 or len(solids) == 0:
            raise RuntimeError(
                f"Generated CAD solid failed validity check (isValid={is_valid}, volume={volume}, solids={len(solids)})."
            )

        bbox = BoundingBox(
            xmin=round(float(bb.xmin), 4),
            xmax=round(float(bb.xmax), 4),
            ymin=round(float(bb.ymin), 4),
            ymax=round(float(bb.ymax), 4),
            zmin=round(float(bb.zmin), 4),
            zmax=round(float(bb.zmax), 4),
            dx=round(float(bb.xlen), 4),
            dy=round(float(bb.ylen), 4),
            dz=round(float(bb.zlen), 4),
        )

        mesh = extract_mesh_via_stl(wp) if include_mesh else None

    result = CADModelResult(
        template=template,
        part_name=part_name,
        parameters=dict(params),
        is_valid=is_valid,
        solid_count=len(solids),
        volume_mm3=round(volume, 4),
        surface_area_mm2=round(area, 4),
        bounding_box=bbox,
        center_of_mass=[round(float(com.x), 4), round(float(com.y), 4), round(float(com.z), 4)],
        mesh=mesh,
        feature_summary=features,
        face_count=len(faces),
        edge_count=len(edges),
        requested_vs_actual=_compute_requested_vs_actual(
            template, params, bbox, dim_tolerance_mm=dim_tolerance_mm
        ),
    )
    return result, wp
