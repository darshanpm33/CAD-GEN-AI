"""Parameter completeness and geometric sanity validation (never guesses missing values)."""

from __future__ import annotations

from typing import Any, Dict, List

from core.schemas import (
    ClarificationQuestion,
    TemplateType,
    ValidationIssue,
    ValidationResult,
)
from core.templates import get_required_parameters, get_template_specs


_EXAMPLE_HINTS: Dict[str, float] = {
    "length": 100.0,
    "diameter": 20.0,
    "keyway_width": 5.0,
    "keyway_depth": 3.0,
    "keyway_length": 40.0,
    "keyway_offset": 15.0,
    "width": 60.0,
    "thickness": 8.0,
    "hole_diameter": 6.5,
    "hole_edge_offset_x": 12.0,
    "hole_edge_offset_y": 12.0,
    "leg_a": 50.0,
    "leg_b": 50.0,
    "length_1": 60.0,
    "diameter_1": 20.0,
    "length_2": 40.0,
    "diameter_2": 28.0,
    "outer_diameter": 100.0,
    "bore_diameter": 30.0,
    "bolt_circle_diameter": 70.0,
}


def _is_missing(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str) and val.strip() == "":
        return True
    return False


def validate_parameters(template: TemplateType, params: Dict[str, Any]) -> ValidationResult:
    """Validate completeness, numeric bounds, and geometric feasibility."""
    specs_by_name = {s.name: s for s in get_template_specs(template)}
    required_specs = get_required_parameters(template, params)

    missing_parameters: List[str] = []
    clarification_questions: List[ClarificationQuestion] = []
    issues: List[ValidationIssue] = []

    for spec in required_specs:
        val = params.get(spec.name)
        if _is_missing(val):
            missing_parameters.append(spec.name)
            clarification_questions.append(
                ClarificationQuestion(
                    parameter=spec.name,
                    prompt=f"Please specify {spec.label} ({spec.unit}).",
                    unit=spec.unit,
                    reason=spec.description or f"{spec.label} is required for {template.value}.",
                    example_value=_EXAMPLE_HINTS.get(spec.name),
                )
            )

    # Numeric type and range checks for provided parameters
    for name, spec in specs_by_name.items():
        val = params.get(name)
        if _is_missing(val):
            continue
        if spec.param_type == "bool":
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            issues.append(
                ValidationIssue(
                    parameter=name,
                    code="invalid_type",
                    message=f"{spec.label} must be numeric (got {val!r}).",
                )
            )
            continue

        if spec.min_value is not None and num < spec.min_value:
            # Differentiate <= 0 vs below min threshold
            if num <= 0 and spec.min_value > 0:
                issues.append(
                    ValidationIssue(
                        parameter=name,
                        code="non_positive",
                        message=f"{spec.label} must be > 0 mm (got {num} mm).",
                    )
                )
            else:
                issues.append(
                    ValidationIssue(
                        parameter=name,
                        code="below_minimum",
                        message=f"{spec.label} must be >= {spec.min_value} {spec.unit} (got {num}).",
                    )
                )
        if spec.max_value is not None and num > spec.max_value:
            issues.append(
                ValidationIssue(
                    parameter=name,
                    code="above_maximum",
                    message=f"{spec.label} must be <= {spec.max_value} {spec.unit} (got {num}).",
                )
            )

    # Geometric feasibility checks (only when required inputs exist and are positive)
    if not missing_parameters and not any(i.code in ("invalid_type", "non_positive") for i in issues):
        _check_geometric_feasibility(template, params, issues)

    is_valid = len(missing_parameters) == 0 and not any(i.severity == "error" for i in issues)
    return ValidationResult(
        is_valid=is_valid,
        missing_parameters=missing_parameters,
        clarification_questions=clarification_questions,
        issues=issues,
    )


def _check_geometric_feasibility(
    template: TemplateType, params: Dict[str, Any], issues: List[ValidationIssue]
) -> None:
    if template == TemplateType.SHAFT:
        length = float(params["length"])
        diameter = float(params["diameter"])
        chamfer = float(params.get("chamfer") or 0.0)
        if chamfer > 0 and chamfer >= min(diameter / 4.0, length / 4.0):
            issues.append(
                ValidationIssue(
                    parameter="chamfer",
                    code="geometry_conflict",
                    message=f"End chamfer ({chamfer} mm) is too large for Ø{diameter} mm × L{length} mm shaft.",
                )
            )
        if bool(params.get("has_keyway")):
            kw_w = float(params["keyway_width"])
            kw_d = float(params["keyway_depth"])
            kw_l = float(params["keyway_length"])
            kw_off = float(params["keyway_offset"])

            if kw_w >= diameter:
                issues.append(
                    ValidationIssue(
                        parameter="keyway_width",
                        code="geometry_conflict",
                        message=f"Keyway width ({kw_w} mm) must be strictly less than shaft diameter ({diameter} mm).",
                    )
                )
            if kw_d >= diameter / 2.0:
                issues.append(
                    ValidationIssue(
                        parameter="keyway_depth",
                        code="geometry_conflict",
                        message=f"Keyway depth ({kw_d} mm) must be less than shaft radius ({diameter / 2.0:.2f} mm).",
                    )
                )
            if kw_off + kw_l > length:
                issues.append(
                    ValidationIssue(
                        parameter="keyway_length",
                        code="geometry_conflict",
                        message=(
                            f"Keyway offset + length ({kw_off + kw_l:.2f} mm) exceeds shaft length ({length:.2f} mm)."
                        ),
                    )
                )

    elif template == TemplateType.STEPPED_SHAFT:
        l1 = float(params["length_1"])
        d1 = float(params["diameter_1"])
        l2 = float(params["length_2"])
        d2 = float(params["diameter_2"])
        chamfer = float(params.get("chamfer") or 0.0)
        if chamfer > 0 and chamfer >= min(d1 / 4.0, d2 / 4.0, l1 / 3.0, l2 / 3.0):
            issues.append(
                ValidationIssue(
                    parameter="chamfer",
                    code="geometry_conflict",
                    message=f"End chamfer ({chamfer} mm) is too large for stepped shaft diameters.",
                )
            )
        if bool(params.get("has_keyway")):
            kw_w = float(params["keyway_width"])
            kw_d = float(params["keyway_depth"])
            kw_l = float(params["keyway_length"])
            kw_off = float(params["keyway_offset"])
            if kw_w >= d1:
                issues.append(
                    ValidationIssue(
                        parameter="keyway_width",
                        code="geometry_conflict",
                        message=f"Keyway width ({kw_w} mm) must be < Stage 1 diameter ({d1} mm).",
                    )
                )
            if kw_d >= d1 / 2.0:
                issues.append(
                    ValidationIssue(
                        parameter="keyway_depth",
                        code="geometry_conflict",
                        message=f"Keyway depth ({kw_d} mm) must be < Stage 1 radius ({d1 / 2.0:.2f} mm).",
                    )
                )
            if kw_off + kw_l > l1:
                issues.append(
                    ValidationIssue(
                        parameter="keyway_length",
                        code="geometry_conflict",
                        message=f"Keyway offset + length ({kw_off + kw_l:.2f} mm) exceeds Stage 1 length ({l1:.2f} mm).",
                    )
                )

    elif template == TemplateType.CIRCULAR_FLANGE:
        import math

        od = float(params["outer_diameter"])
        bore = float(params["bore_diameter"])
        pcd = float(params["bolt_circle_diameter"])
        hd = float(params["hole_diameter"])
        hc = int(params.get("hole_count", 4))

        if bore >= od:
            issues.append(
                ValidationIssue(
                    parameter="bore_diameter",
                    code="geometry_conflict",
                    message=f"Center bore ({bore} mm) must be < outer diameter ({od} mm).",
                )
            )
        if pcd - hd <= bore:
            issues.append(
                ValidationIssue(
                    parameter="bolt_circle_diameter",
                    code="geometry_conflict",
                    message=f"Bolt holes break into the center bore (PCD - hole Ø = {pcd - hd:.2f} mm <= bore {bore} mm).",
                )
            )
        if pcd + hd >= od:
            issues.append(
                ValidationIssue(
                    parameter="bolt_circle_diameter",
                    code="geometry_conflict",
                    message=f"Bolt holes break through the outer edge (PCD + hole Ø = {pcd + hd:.2f} mm >= OD {od} mm).",
                )
            )
        if hc >= 2:
            chord = pcd * math.sin(math.pi / hc)
            if chord <= hd:
                issues.append(
                    ValidationIssue(
                        parameter="hole_count",
                        code="geometry_conflict",
                        message=f"{hc} holes of Ø{hd} mm overlap on PCD Ø{pcd} mm (chord = {chord:.2f} mm).",
                    )
                )
        chamfer = float(params.get("chamfer") or 0.0)
        thickness = float(params["thickness"])
        if chamfer > 0 and (chamfer >= thickness / 2.0 or chamfer >= (od - bore) / 4.0):
            issues.append(
                ValidationIssue(
                    parameter="chamfer",
                    code="geometry_conflict",
                    message=f"Flange chamfer ({chamfer} mm) must be < half thickness and fit outer wall.",
                )
            )

    elif template == TemplateType.RECTANGULAR_PLATE:
        length = float(params["length"])
        width = float(params["width"])
        thickness = float(params["thickness"])
        fillet = float(params.get("corner_fillet") or 0.0)
        chamfer = float(params.get("chamfer") or 0.0)
        max_fillet = min(length, width) / 2.0
        if fillet >= max_fillet:
            issues.append(
                ValidationIssue(
                    parameter="corner_fillet",
                    code="geometry_conflict",
                    message=f"Corner fillet ({fillet} mm) must be < half the smallest side ({max_fillet:.2f} mm).",
                )
            )
        if chamfer > 0 and chamfer >= thickness / 2.0:
            issues.append(
                ValidationIssue(
                    parameter="chamfer",
                    code="geometry_conflict",
                    message=f"Plate chamfer ({chamfer} mm) must be strictly less than half thickness ({thickness / 2.0:.2f} mm).",
                )
            )
        if bool(params.get("has_slot")):
            sl = float(params["slot_length"])
            sw = float(params["slot_width"])
            if sw > sl:
                issues.append(
                    ValidationIssue(
                        parameter="slot_width",
                        code="geometry_conflict",
                        message=f"Slot width ({sw} mm) cannot exceed slot length ({sl} mm).",
                    )
                )
            if sl >= length - 2.0 or sw >= width - 2.0:
                issues.append(
                    ValidationIssue(
                        parameter="slot_length",
                        code="geometry_conflict",
                        message=f"Centered slot ({sl} × {sw} mm) leaves insufficient margin inside {length} × {width} mm plate.",
                    )
                )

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

        if fillet >= min(length, width) / 2.0:
            issues.append(
                ValidationIssue(
                    parameter="corner_fillet",
                    code="geometry_conflict",
                    message=f"Corner fillet ({fillet} mm) must be < half the smallest side ({min(length, width) / 2.0:.2f} mm).",
                )
            )
        if hole_depth is not None and float(hole_depth) >= thickness:
            issues.append(
                ValidationIssue(
                    parameter="hole_depth",
                    code="geometry_conflict",
                    message=f"Blind hole depth ({hole_depth} mm) must be < plate thickness ({thickness} mm); leave blank for through-holes.",
                )
            )

        if hc not in (2, 4):
            issues.append(
                ValidationIssue(
                    parameter="hole_count",
                    code="unsupported_value",
                    message="Mounting plate supports 2 or 4 symmetric holes.",
                )
            )
        if ox <= hd / 2.0:
            issues.append(
                ValidationIssue(
                    parameter="hole_edge_offset_x",
                    code="geometry_conflict",
                    message=f"Hole X edge offset ({ox} mm) must exceed hole radius ({hd / 2.0:.2f} mm) so the hole stays inside the plate.",
                )
            )
        if oy <= hd / 2.0:
            issues.append(
                ValidationIssue(
                    parameter="hole_edge_offset_y",
                    code="geometry_conflict",
                    message=f"Hole Y edge offset ({oy} mm) must exceed hole radius ({hd / 2.0:.2f} mm) so the hole stays inside the plate.",
                )
            )
        if 2.0 * ox >= length:
            issues.append(
                ValidationIssue(
                    parameter="hole_edge_offset_x",
                    code="geometry_conflict",
                    message=f"2 × X edge offset ({2.0 * ox:.2f} mm) must be less than plate length ({length} mm).",
                )
            )
        if hc == 4 and 2.0 * oy >= width:
            issues.append(
                ValidationIssue(
                    parameter="hole_edge_offset_y",
                    code="geometry_conflict",
                    message=f"2 × Y edge offset ({2.0 * oy:.2f} mm) must be less than plate width ({width} mm).",
                )
            )
        if hc == 4 and (length - 2.0 * ox) <= hd:
            issues.append(
                ValidationIssue(
                    parameter="hole_diameter",
                    code="geometry_conflict",
                    message="Opposing holes overlap along X.",
                )
            )
        if hc == 4 and (width - 2.0 * oy) <= hd:
            issues.append(
                ValidationIssue(
                    parameter="hole_diameter",
                    code="geometry_conflict",
                    message="Opposing holes overlap along Y.",
                )
            )

    elif template == TemplateType.L_BRACKET:
        leg_a = float(params["leg_a"])
        leg_b = float(params["leg_b"])
        width = float(params["width"])
        t = float(params["thickness"])
        fillet = float(params.get("inner_fillet") or 0.0)

        if t >= leg_a:
            issues.append(
                ValidationIssue(
                    parameter="thickness",
                    code="geometry_conflict",
                    message=f"Thickness ({t} mm) must be less than Base Leg A ({leg_a} mm).",
                )
            )
        if t >= leg_b:
            issues.append(
                ValidationIssue(
                    parameter="thickness",
                    code="geometry_conflict",
                    message=f"Thickness ({t} mm) must be less than Vertical Leg B ({leg_b} mm).",
                )
            )
        if fillet > 0 and fillet >= min(leg_a - t, leg_b - t):
            issues.append(
                ValidationIssue(
                    parameter="inner_fillet",
                    code="geometry_conflict",
                    message=f"Inner fillet ({fillet} mm) is too large for leg lengths and thickness.",
                )
            )
        if bool(params.get("has_holes")):
            hd = float(params["hole_diameter"])
            if hd >= width or hd >= (leg_a - t) or hd >= (leg_b - t):
                issues.append(
                    ValidationIssue(
                        parameter="hole_diameter",
                        code="geometry_conflict",
                        message=f"Hole diameter ({hd} mm) does not fit cleanly on the L-bracket legs.",
                    )
                )

    elif template == TemplateType.SKETCH_2D:
        sg_raw = params.get("structured_geometry")
        if not sg_raw:
            issues.append(
                ValidationIssue(
                    parameter="structured_geometry",
                    code="missing_geometry",
                    message="Structured 2D sketch geometry payload is missing.",
                )
            )
            return
        from core.sketch_schemas import StructuredGeometry2D

        sg = StructuredGeometry2D.model_validate(sg_raw) if not isinstance(sg_raw, StructuredGeometry2D) else sg_raw
        if not sg.calibration.calibrated:
            issues.append(
                ValidationIssue(
                    parameter="scale_calibration",
                    code="uncalibrated_scale",
                    message="2D sketch scale is uncalibrated. Supply Reference Span (mm) or mm/px scale.",
                )
            )
        open_sel = [p for p in sg.profiles if p.role == "open_warning" and p.selected_for_cad]
        if open_sel:
            issues.append(
                ValidationIssue(
                    parameter="closed_outer_profile",
                    code="open_contour",
                    message="Open contour selected; close or deselect open contours before generating 3D.",
                )
            )
        outers = [p for p in sg.profiles if p.role == "outer" and p.closed and p.selected_for_cad]
        if not outers:
            issues.append(
                ValidationIssue(
                    parameter="closed_outer_profile",
                    code="missing_profile",
                    message="At least one closed outer 2D profile must be selected.",
                )
            )
        depth = float(params.get("extrusion_depth") or 0.0)
        for h in sg.holes:
            if not h.selected_for_cad:
                continue
            if h.feature_kind == "circle_hole" and (h.diameter_mm is None or float(h.diameter_mm) <= 0.0):
                issues.append(
                    ValidationIssue(
                        parameter=f"hole_{h.hole_id}",
                        code="non_positive",
                        message=f"Hole '{h.hole_id}' diameter must be > 0 mm.",
                    )
                )
            if h.depth_mode == "blind" and h.depth_mm is not None and float(h.depth_mm) >= depth > 0:
                issues.append(
                    ValidationIssue(
                        parameter=f"hole_{h.hole_id}",
                        code="geometry_conflict",
                        message=f"Blind hole '{h.hole_id}' depth ({h.depth_mm} mm) must be < extrusion depth ({depth} mm).",
                    )
                )

    elif template == TemplateType.CUSTOM_CAD:
        cs_raw = params.get("custom_spec")
        if not cs_raw:
            issues.append(
                ValidationIssue(
                    parameter="custom_spec",
                    code="missing_geometry",
                    message="Custom CAD specification JSON is missing.",
                )
            )
            return
        from core.custom_cad_schemas import CustomCADSpec

        spec = CustomCADSpec.model_validate(cs_raw) if not isinstance(cs_raw, CustomCADSpec) else cs_raw
        if not any(p.operation == "union" for p in spec.primitives):
            issues.append(
                ValidationIssue(
                    parameter="primitives",
                    code="missing_base",
                    message="At least one base 'union' primitive is required.",
                )
            )
        for p in spec.primitives:
            if p.kind == "cube":
                val = p.length or p.width or p.height
                if val is None or float(val) <= 0.0:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{p.primitive_id}.length",
                            code="non_positive",
                            message=f"{p.primitive_id} side length must be > 0 mm.",
                        )
                    )
            elif p.kind == "box":
                for dim_name in ("length", "width", "height"):
                    val = getattr(p, dim_name)
                    if val is None or float(val) <= 0.0:
                        issues.append(
                            ValidationIssue(
                                parameter=f"{p.primitive_id}.{dim_name}",
                                code="non_positive",
                                message=f"{p.primitive_id} {dim_name} must be > 0 mm.",
                            )
                        )
            elif p.kind in ("cylinder", "circular_profile"):
                val_d = p.diameter or p.outer_diameter
                if val_d is None or float(val_d) <= 0.0:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{p.primitive_id}.diameter",
                            code="non_positive",
                            message=f"{p.primitive_id} diameter must be > 0 mm.",
                        )
                    )
                if p.height is None or float(p.height) <= 0.0:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{p.primitive_id}.height",
                            code="non_positive",
                            message=f"{p.primitive_id} height must be > 0 mm.",
                        )
                    )
            elif p.kind == "cone":
                for dim_name in ("bottom_diameter", "height"):
                    val = getattr(p, dim_name)
                    if val is None or float(val) <= 0.0:
                        issues.append(
                            ValidationIssue(
                                parameter=f"{p.primitive_id}.{dim_name}",
                                code="non_positive",
                                message=f"{p.primitive_id} {dim_name} must be > 0 mm.",
                            )
                        )
            elif p.kind == "sphere":
                if p.diameter is None or float(p.diameter) <= 0.0:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{p.primitive_id}.diameter",
                            code="non_positive",
                            message=f"{p.primitive_id} diameter must be > 0 mm.",
                        )
                    )
            elif p.kind == "hexagonal_prism":
                af = p.across_flats or p.diameter
                if af is None or float(af) <= 0.0 or p.height is None or float(p.height) <= 0.0:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{p.primitive_id}.across_flats",
                            code="non_positive",
                            message=f"{p.primitive_id} across_flats and height must be > 0 mm.",
                        )
                    )
            elif p.kind == "enclosure":
                wt = float(p.wall_thickness or 0.0)
                L, W, H = float(p.length or 0.0), float(p.width or 0.0), float(p.height or 0.0)
                if wt <= 0 or L <= 2 * wt + 1.0 or W <= 2 * wt + 1.0 or H <= wt + 1.0:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{p.primitive_id}.wall_thickness",
                            code="invalid_enclosure",
                            message="Enclosure dimensions leave insufficient cavity for wall thickness.",
                        )
                    )
            elif p.kind == "c_channel":
                wt = float(p.wall_thickness or 0.0)
                L, W, H = float(p.length or 0.0), float(p.width or 0.0), float(p.height or 0.0)
                if wt <= 0 or L <= wt + 2.0 or W <= 2 * wt + 2.0 or H <= 0:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{p.primitive_id}.wall_thickness",
                            code="invalid_c_channel",
                            message="C-channel requires length > wall+2, width > 2*wall+2, and positive height/wall.",
                        )
                    )
        for f in spec.features:
            if not f.enabled:
                continue
            if f.kind in ("through_hole", "blind_hole", "circular_cutout", "circular_pocket", "linear_hole_pattern", "circular_hole_pattern"):
                if f.diameter is None or float(f.diameter) <= 0.0:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{f.feature_id}.diameter",
                            code="non_positive",
                            message=f"{f.feature_id} hole/pocket diameter must be > 0 mm.",
                        )
                    )
            if f.kind in ("blind_hole", "circular_pocket") and (f.depth is None or float(f.depth) <= 0.0):
                issues.append(
                    ValidationIssue(
                        parameter=f"{f.feature_id}.depth",
                        code="non_positive",
                        message=f"{f.feature_id} depth must be > 0 mm.",
                    )
                )
            if f.kind in ("rectangular_pocket", "pocket", "slot"):
                if (f.length is None or float(f.length) <= 0.0) or (f.width is None or float(f.width) <= 0.0):
                    issues.append(
                        ValidationIssue(
                            parameter=f"{f.feature_id}.length",
                            code="non_positive",
                            message=f"{f.feature_id} length and width must be > 0 mm.",
                        )
                    )
            if f.kind in ("fillet", "face_fillet") and (f.radius is None or float(f.radius) <= 0.0):
                issues.append(
                    ValidationIssue(
                        parameter=f"{f.feature_id}.radius",
                        code="non_positive",
                        message=f"{f.feature_id} fillet radius must be > 0 mm.",
                    )
                )
            if f.kind == "chamfer" and (f.size is None or float(f.size) <= 0.0):
                issues.append(
                    ValidationIssue(
                        parameter=f"{f.feature_id}.size",
                        code="non_positive",
                        message=f"{f.feature_id} chamfer size must be > 0 mm.",
                    )
                )
            if f.kind == "counterbore_hole":
                d = float(f.diameter or 0.0)
                cbd = float(f.counterbore_diameter or 0.0)
                if d <= 0 or cbd <= d or (f.counterbore_depth is None or float(f.counterbore_depth) <= 0.0):
                    issues.append(
                        ValidationIssue(
                            parameter=f"{f.feature_id}.counterbore_diameter",
                            code="invalid_counterbore",
                            message="Counterbore requires 0 < hole diameter < counterbore diameter and positive depth.",
                        )
                    )
            if f.kind == "countersink_hole":
                d = float(f.diameter or 0.0)
                csd = float(f.countersink_diameter or 0.0)
                if d <= 0 or csd <= d:
                    issues.append(
                        ValidationIssue(
                            parameter=f"{f.feature_id}.countersink_diameter",
                            code="invalid_countersink",
                            message="Countersink requires 0 < hole diameter < countersink diameter.",
                        )
                    )
