"""YAML-configurable Design Rule Checker (Green / Yellow / Red with reason + suggested fix)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from core.schemas import (
    CADModelResult,
    RuleCheckItem,
    RuleCheckReport,
    RuleSeverity,
    TemplateType,
)
from core.validators import validate_parameters

DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "design_rules.yaml"


def load_rules_config(config_path: Optional[Path] = None) -> Dict[str, Any]:
    path = config_path or DEFAULT_RULES_PATH
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def evaluate_design_rules(
    template: TemplateType,
    params: Dict[str, Any],
    model: Optional[CADModelResult] = None,
    config_path: Optional[Path] = None,
) -> RuleCheckReport:
    """Run all configured engineering design rules deterministically."""
    cfg = load_rules_config(config_path)
    rules_cfg = cfg.get("rules", {})
    disclaimer = cfg.get(
        "disclaimer",
        "Passing automated checks never certifies a part as manufacturing-ready.",
    )

    checks: List[RuleCheckItem] = []

    # 1. Missing critical dims & positive numeric dims
    validation = validate_parameters(template, params)
    if validation.missing_parameters:
        checks.append(
            RuleCheckItem(
                rule_id="MISSING_CRITICAL_DIMS",
                title="Missing Critical Dimensions",
                severity=RuleSeverity.RED,
                measured=f"Missing: {', '.join(validation.missing_parameters)}",
                threshold="All required dimensions specified",
                reason="One or more required geometric parameters are absent.",
                suggested_fix="Supply every missing dimension in mm before generating or exporting.",
            )
        )
    else:
        checks.append(
            RuleCheckItem(
                rule_id="MISSING_CRITICAL_DIMS",
                title="Critical Dimensions Completeness",
                severity=RuleSeverity.GREEN,
                measured="All required dimensions present",
                threshold="0 missing",
                reason="Every mandatory dimension for this template is supplied.",
                suggested_fix="No action required.",
            )
        )

    non_pos = [i for i in validation.issues if i.code in ("non_positive", "invalid_type", "below_minimum")]
    if non_pos:
        checks.append(
            RuleCheckItem(
                rule_id="POSITIVE_DIMENSIONS",
                title="Positive Dimension Sanity",
                severity=RuleSeverity.RED,
                measured="; ".join(i.message for i in non_pos),
                threshold="All dimensions > 0 mm",
                reason="Zero, negative, or non-numeric dimensions cannot form physical geometry.",
                suggested_fix="Enter positive millimeter values for all physical dimensions.",
            )
        )
    else:
        checks.append(
            RuleCheckItem(
                rule_id="POSITIVE_DIMENSIONS",
                title="Positive Dimension Sanity",
                severity=RuleSeverity.GREEN,
                measured="All dimensions > 0 mm",
                threshold="> 0 mm",
                reason="All supplied dimensions are valid positive numbers.",
                suggested_fix="No action required.",
            )
        )

    # 2. Solid validity
    if model is not None:
        if model.is_valid and model.volume_mm3 > 0 and model.solid_count >= 1:
            checks.append(
                RuleCheckItem(
                    rule_id="SOLID_VALIDITY",
                    title="3D Solid Topological Validity",
                    severity=RuleSeverity.GREEN,
                    measured=f"isValid={model.is_valid}, volume={model.volume_mm3:.2f} mm³",
                    threshold="isValid=True and volume > 0",
                    reason="OpenCASCADE B-Rep solid is closed, manifold, and has positive volume.",
                    suggested_fix="No action required.",
                )
            )
        else:
            checks.append(
                RuleCheckItem(
                    rule_id="SOLID_VALIDITY",
                    title="3D Solid Topological Validity",
                    severity=RuleSeverity.RED,
                    measured=f"isValid={model.is_valid}, volume={model.volume_mm3:.2f} mm³",
                    threshold="isValid=True and volume > 0",
                    reason="Generated B-Rep solid failed topology or volume validation.",
                    suggested_fix="Inspect conflicting feature dimensions and regenerate.",
                )
            )

    # Skip geometric proportion checks if dimensions are incomplete
    if validation.missing_parameters or non_pos:
        return _summarize_report(checks, disclaimer)

    thin_cfg = rules_cfg.get("thin_wall", {})
    min_t_red = float(thin_cfg.get("min_thickness_red_mm", 1.0))
    min_t_yel = float(thin_cfg.get("min_thickness_yellow_mm", 2.0))

    # 3. Template-specific checks
    if template in (
        TemplateType.RECTANGULAR_PLATE,
        TemplateType.MOUNTING_PLATE,
        TemplateType.CIRCULAR_FLANGE,
        TemplateType.L_BRACKET,
        TemplateType.SKETCH_2D,
    ):
        t = float(params.get("thickness") if template != TemplateType.SKETCH_2D else params["extrusion_depth"])
        if t < min_t_red:
            checks.append(
                RuleCheckItem(
                    rule_id="THIN_WALL",
                    title="Minimum Wall / Plate Thickness",
                    severity=RuleSeverity.RED,
                    measured=f"{t:.2f} mm",
                    threshold=f">= {min_t_red:.2f} mm (recommended >= {min_t_yel:.2f} mm)",
                    reason="Wall thickness is too thin for typical workshop milling/bending and risks warping.",
                    suggested_fix=f"Increase thickness to at least {min_t_yel:.1f} mm.",
                )
            )
        elif t < min_t_yel:
            checks.append(
                RuleCheckItem(
                    rule_id="THIN_WALL",
                    title="Minimum Wall / Plate Thickness",
                    severity=RuleSeverity.YELLOW,
                    measured=f"{t:.2f} mm",
                    threshold=f">= {min_t_yel:.2f} mm",
                    reason="Sheet/plate is relatively thin and may vibrate or deflect during machining.",
                    suggested_fix=f"Consider increasing thickness to >= {min_t_yel:.1f} mm or use laser/waterjet cutting.",
                )
            )
        else:
            checks.append(
                RuleCheckItem(
                    rule_id="THIN_WALL",
                    title="Minimum Wall / Plate Thickness",
                    severity=RuleSeverity.GREEN,
                    measured=f"{t:.2f} mm",
                    threshold=f">= {min_t_yel:.2f} mm",
                    reason="Thickness is adequate for standard workshop fabrication.",
                    suggested_fix="No action required.",
                )
            )

    if template == TemplateType.MOUNTING_PLATE:
        length = float(params["length"])
        width = float(params["width"])
        hd = float(params["hole_diameter"])
        ox = float(params["hole_edge_offset_x"])
        oy = float(params["hole_edge_offset_y"])
        hc = int(params.get("hole_count", 4))

        hole_cfg = rules_cfg.get("hole_to_edge", {})
        ratio_red = float(hole_cfg.get("min_ratio_red", 1.2))
        ratio_yel = float(hole_cfg.get("min_ratio_yellow", 1.5))
        min_edge_center = min(ox, oy) if hc == 4 else min(ox, width / 2.0)
        actual_ratio = min_edge_center / hd

        if actual_ratio < ratio_red:
            checks.append(
                RuleCheckItem(
                    rule_id="HOLE_TO_EDGE_DISTANCE",
                    title="Hole-Center-to-Edge Distance",
                    severity=RuleSeverity.RED,
                    measured=f"{min_edge_center:.2f} mm ({actual_ratio:.2f} × Ø)",
                    threshold=f">= {ratio_red:.2f} × Ø ({ratio_red * hd:.2f} mm)",
                    reason="Hole is too close to the plate edge; risk of tear-out or distortion.",
                    suggested_fix=f"Increase edge offset to at least {ratio_yel * hd:.1f} mm.",
                )
            )
        elif actual_ratio < ratio_yel:
            checks.append(
                RuleCheckItem(
                    rule_id="HOLE_TO_EDGE_DISTANCE",
                    title="Hole-Center-to-Edge Distance",
                    severity=RuleSeverity.YELLOW,
                    measured=f"{min_edge_center:.2f} mm ({actual_ratio:.2f} × Ø)",
                    threshold=f">= {ratio_yel:.2f} × Ø ({ratio_yel * hd:.2f} mm)",
                    reason="Edge margin is tight; watch clamping forces and washer clearance.",
                    suggested_fix=f"Increase edge offset to >= {ratio_yel * hd:.1f} mm if space permits.",
                )
            )
        else:
            checks.append(
                RuleCheckItem(
                    rule_id="HOLE_TO_EDGE_DISTANCE",
                    title="Hole-Center-to-Edge Distance",
                    severity=RuleSeverity.GREEN,
                    measured=f"{min_edge_center:.2f} mm ({actual_ratio:.2f} × Ø)",
                    threshold=f">= {ratio_yel:.2f} × Ø",
                    reason="Sufficient material web between holes and plate edges.",
                    suggested_fix="No action required.",
                )
            )

        _check_standard_drill(hd, rules_cfg, checks)

    elif template == TemplateType.L_BRACKET and bool(params.get("has_holes")):
        hd = float(params["hole_diameter"])
        leg_a = float(params["leg_a"])
        leg_b = float(params["leg_b"])
        width = float(params["width"])
        t = float(params["thickness"])
        min_clear = min(width / 2.0, (leg_a - t) / 2.0, (leg_b - t) / 2.0)
        ratio = min_clear / hd
        hole_cfg = rules_cfg.get("hole_to_edge", {})
        ratio_red = float(hole_cfg.get("min_ratio_red", 1.2))
        ratio_yel = float(hole_cfg.get("min_ratio_yellow", 1.5))
        if ratio < ratio_red:
            checks.append(
                RuleCheckItem(
                    rule_id="HOLE_TO_EDGE_DISTANCE",
                    title="Bracket Hole Edge Clearance",
                    severity=RuleSeverity.RED,
                    measured=f"{min_clear:.2f} mm ({ratio:.2f} × Ø)",
                    threshold=f">= {ratio_red:.2f} × Ø",
                    reason="Bracket hole is too close to edge or inner bend wall.",
                    suggested_fix="Reduce hole diameter or increase bracket width/leg length.",
                )
            )
        elif ratio < ratio_yel:
            checks.append(
                RuleCheckItem(
                    rule_id="HOLE_TO_EDGE_DISTANCE",
                    title="Bracket Hole Edge Clearance",
                    severity=RuleSeverity.YELLOW,
                    measured=f"{min_clear:.2f} mm ({ratio:.2f} × Ø)",
                    threshold=f">= {ratio_yel:.2f} × Ø",
                    reason="Tight clearance around bracket mounting hole for nut/washer.",
                    suggested_fix="Verify fastener head/washer clearance or widen leg.",
                )
            )
        else:
            checks.append(
                RuleCheckItem(
                    rule_id="HOLE_TO_EDGE_DISTANCE",
                    title="Bracket Hole Edge Clearance",
                    severity=RuleSeverity.GREEN,
                    measured=f"{min_clear:.2f} mm ({ratio:.2f} × Ø)",
                    threshold=f">= {ratio_yel:.2f} × Ø",
                    reason="Adequate hole clearance on L-bracket legs.",
                    suggested_fix="No action required.",
                )
            )
        _check_standard_drill(hd, rules_cfg, checks)

    elif template == TemplateType.CIRCULAR_FLANGE:
        import math

        od = float(params["outer_diameter"])
        bore = float(params["bore_diameter"])
        pcd = float(params["bolt_circle_diameter"])
        hd = float(params["hole_diameter"])
        hc = int(params.get("hole_count", 4))

        outer_margin_center = (od - pcd) / 2.0
        inner_margin_center = (pcd - bore) / 2.0
        min_edge_center = min(outer_margin_center, inner_margin_center)
        hole_cfg = rules_cfg.get("hole_to_edge", {})
        ratio_red = float(hole_cfg.get("min_ratio_red", 1.2))
        ratio_yel = float(hole_cfg.get("min_ratio_yellow", 1.5))
        actual_ratio = min_edge_center / hd

        if actual_ratio < ratio_red:
            checks.append(
                RuleCheckItem(
                    rule_id="FLANGE_RADIAL_WEB",
                    title="Flange Bolt Radial Wall Margin",
                    severity=RuleSeverity.RED,
                    measured=f"{min_edge_center:.2f} mm ({actual_ratio:.2f} × Ø)",
                    threshold=f">= {ratio_red:.2f} × Ø",
                    reason="Bolt holes sit too close to the outer perimeter or center bore.",
                    suggested_fix="Adjust PCD, reduce hole diameter, or increase outer diameter.",
                )
            )
        elif actual_ratio < ratio_yel:
            checks.append(
                RuleCheckItem(
                    rule_id="FLANGE_RADIAL_WEB",
                    title="Flange Bolt Radial Wall Margin",
                    severity=RuleSeverity.YELLOW,
                    measured=f"{min_edge_center:.2f} mm ({actual_ratio:.2f} × Ø)",
                    threshold=f">= {ratio_yel:.2f} × Ø",
                    reason="Radial web around bolt holes is tight for standard washers/nuts.",
                    suggested_fix="Verify washer/socket clearance or widen radial flange ring.",
                )
            )
        else:
            checks.append(
                RuleCheckItem(
                    rule_id="FLANGE_RADIAL_WEB",
                    title="Flange Bolt Radial Wall Margin",
                    severity=RuleSeverity.GREEN,
                    measured=f"{min_edge_center:.2f} mm ({actual_ratio:.2f} × Ø)",
                    threshold=f">= {ratio_yel:.2f} × Ø",
                    reason="Healthy radial web between bolt holes, bore, and OD.",
                    suggested_fix="No action required.",
                )
            )

        chord = pcd * math.sin(math.pi / max(hc, 2))
        if chord / hd < float(hole_cfg.get("min_spacing_ratio_red", 2.0)):
            checks.append(
                RuleCheckItem(
                    rule_id="BOLT_CHORD_SPACING",
                    title="Adjacent Bolt-Hole Pitch Spacing",
                    severity=RuleSeverity.YELLOW,
                    measured=f"{chord:.2f} mm ({chord / hd:.2f} × Ø)",
                    threshold=">= 2.0 × Ø",
                    reason="Adjacent bolt holes are closely pitched on the PCD.",
                    suggested_fix="Reduce bolt count or increase PCD.",
                )
            )
        _check_standard_drill(hd, rules_cfg, checks)

    elif template in (TemplateType.SHAFT, TemplateType.STEPPED_SHAFT):
        if template == TemplateType.STEPPED_SHAFT:
            d1 = float(params["diameter_1"])
            d2 = float(params["diameter_2"])
            ratio_step = max(d1, d2) / min(d1, d2)
            if ratio_step > 2.5:
                checks.append(
                    RuleCheckItem(
                        rule_id="STEPPED_SHAFT_SHOULDER",
                        title="Stepped Shaft Diameter Ratio",
                        severity=RuleSeverity.YELLOW,
                        measured=f"Ratio {ratio_step:.2f}:1 (Ø{d1:g} / Ø{d2:g} mm)",
                        threshold="<= 2.50:1 advisory",
                        reason="Large abrupt diameter transition increases bending/torsional stress concentration.",
                        suggested_fix="Consider an intermediate step or generous shoulder relief fillet during machining.",
                    )
                )
            else:
                checks.append(
                    RuleCheckItem(
                        rule_id="STEPPED_SHAFT_SHOULDER",
                        title="Stepped Shaft Diameter Ratio",
                        severity=RuleSeverity.GREEN,
                        measured=f"Ratio {ratio_step:.2f}:1 (Ø{d1:g} / Ø{d2:g} mm)",
                        threshold="<= 2.50:1",
                        reason="Step transition ratio is well within typical shaft proportions.",
                        suggested_fix="No action required.",
                    )
                )

        if bool(params.get("has_keyway")):
            length = float(params["length"] if template == TemplateType.SHAFT else params["length_1"])
            diameter = float(params["diameter"] if template == TemplateType.SHAFT else params["diameter_1"])
            kw_w = float(params["keyway_width"])
            kw_d = float(params["keyway_depth"])
            kw_l = float(params["keyway_length"])

            kw_cfg = rules_cfg.get("keyway_proportion", {})
            w_ratio = kw_w / diameter
            d_ratio = kw_d / diameter
            remaining_radius_wall = (diameter / 2.0) - kw_d

            # Keyway width vs shaft diameter
            max_w_red = float(kw_cfg.get("max_width_to_diameter_red", 0.45))
            max_w_yel = float(kw_cfg.get("max_width_to_diameter_yellow", 0.35))
            min_w_yel = float(kw_cfg.get("min_width_to_diameter_yellow", 0.12))
            if w_ratio > max_w_red:
                checks.append(
                    RuleCheckItem(
                        rule_id="KEYWAY_WIDTH_PROPORTION",
                        title="Keyway Width vs Shaft Diameter",
                        severity=RuleSeverity.RED,
                        measured=f"{kw_w:.2f} mm / Ø{diameter:.2f} mm ({w_ratio:.2f})",
                        threshold=f"<= {max_w_red:.2f} × Ø",
                        reason="Keyway width is excessively wide relative to shaft diameter, severely weakening torsional strength.",
                        suggested_fix=f"Reduce keyway width to <= {max_w_yel * diameter:.1f} mm (e.g. DIN 6885 standard key) or increase shaft diameter.",
                    )
                )
            elif w_ratio > max_w_yel or w_ratio < min_w_yel:
                checks.append(
                    RuleCheckItem(
                        rule_id="KEYWAY_WIDTH_PROPORTION",
                        title="Keyway Width vs Shaft Diameter",
                        severity=RuleSeverity.YELLOW,
                        measured=f"{kw_w:.2f} mm / Ø{diameter:.2f} mm ({w_ratio:.2f})",
                        threshold=f"{min_w_yel:.2f}–{max_w_yel:.2f} × Ø",
                        reason="Keyway width ratio falls outside typical DIN 6885 proportion range.",
                        suggested_fix="Check standard parallel key chart (e.g., 6×6 key for Ø17–22 mm shaft).",
                    )
                )
            else:
                checks.append(
                    RuleCheckItem(
                        rule_id="KEYWAY_WIDTH_PROPORTION",
                        title="Keyway Width vs Shaft Diameter",
                        severity=RuleSeverity.GREEN,
                        measured=f"{kw_w:.2f} mm / Ø{diameter:.2f} mm ({w_ratio:.2f})",
                        threshold=f"{min_w_yel:.2f}–{max_w_yel:.2f} × Ø",
                        reason="Keyway width is well-proportioned to shaft diameter.",
                        suggested_fix="No action required.",
                    )
                )

            # Keyway depth & remaining shaft wall
            max_d_red = float(kw_cfg.get("max_depth_to_diameter_red", 0.30))
            max_d_yel = float(kw_cfg.get("max_depth_to_diameter_yellow", 0.22))
            min_shaft_wall_red = float(thin_cfg.get("min_remaining_shaft_wall_red_mm", 2.0))
            min_shaft_wall_yel = float(thin_cfg.get("min_remaining_shaft_wall_yellow_mm", 3.5))

            if d_ratio > max_d_red or remaining_radius_wall < min_shaft_wall_red:
                checks.append(
                    RuleCheckItem(
                        rule_id="KEYWAY_DEPTH_PROPORTION",
                        title="Keyway Depth & Remaining Shaft Core",
                        severity=RuleSeverity.RED,
                        measured=f"depth={kw_d:.2f} mm ({d_ratio:.2f} × Ø), remaining core radius={remaining_radius_wall:.2f} mm",
                        threshold=f"depth <= {max_d_red:.2f} × Ø & core >= {min_shaft_wall_red:.1f} mm",
                        reason="Keyway cuts too deeply into the shaft core, creating a severe stress concentration.",
                        suggested_fix=f"Reduce keyway depth to <= {max_d_yel * diameter:.1f} mm or increase shaft diameter.",
                    )
                )
            elif d_ratio > max_d_yel or remaining_radius_wall < min_shaft_wall_yel:
                checks.append(
                    RuleCheckItem(
                        rule_id="KEYWAY_DEPTH_PROPORTION",
                        title="Keyway Depth & Remaining Shaft Core",
                        severity=RuleSeverity.YELLOW,
                        measured=f"depth={kw_d:.2f} mm ({d_ratio:.2f} × Ø), remaining core radius={remaining_radius_wall:.2f} mm",
                        threshold=f"depth <= {max_d_yel:.2f} × Ø & core >= {min_shaft_wall_yel:.1f} mm",
                        reason="Keyway depth is slightly deeper than typical standard keyways.",
                        suggested_fix="Verify torsional shear & keyway corner fillet radius.",
                    )
                )
            else:
                checks.append(
                    RuleCheckItem(
                        rule_id="KEYWAY_DEPTH_PROPORTION",
                        title="Keyway Depth & Remaining Shaft Core",
                        severity=RuleSeverity.GREEN,
                        measured=f"depth={kw_d:.2f} mm ({d_ratio:.2f} × Ø), remaining core radius={remaining_radius_wall:.2f} mm",
                        threshold=f"depth <= {max_d_yel:.2f} × Ø",
                        reason="Keyway depth leaves healthy shaft core thickness.",
                        suggested_fix="No action required.",
                    )
                )

            # Keyway length vs shaft length
            max_l_ratio = float(kw_cfg.get("max_length_to_shaft_yellow", 0.85))
            if kw_l / length > max_l_ratio:
                checks.append(
                    RuleCheckItem(
                        rule_id="KEYWAY_LENGTH_SPAN",
                        title="Keyway Length vs Shaft Span",
                        severity=RuleSeverity.YELLOW,
                        measured=f"{kw_l:.2f} mm / {length:.2f} mm ({kw_l / length:.2f})",
                        threshold=f"<= {max_l_ratio:.2f} × shaft length",
                        reason="Keyway spans nearly the full shaft length, leaving short bearing/shoulder lands.",
                        suggested_fix="Leave end shoulders for bearings, retaining rings, or shaft chamfers.",
                    )
                )

    if template == TemplateType.SKETCH_2D and params.get("structured_geometry"):
        from core.sketch_schemas import StructuredGeometry2D

        sg_raw = params["structured_geometry"]
        sg = StructuredGeometry2D.model_validate(sg_raw) if not isinstance(sg_raw, StructuredGeometry2D) else sg_raw
        for h in sg.holes:
            if h.selected_for_cad and h.feature_kind == "circle_hole" and h.diameter_mm:
                _check_standard_drill(float(h.diameter_mm), rules_cfg, checks)
                break

    if template == TemplateType.CUSTOM_CAD and params.get("custom_spec"):
        from core.custom_cad_schemas import CustomCADSpec

        cs_raw = params["custom_spec"]
        spec = CustomCADSpec.model_validate(cs_raw) if not isinstance(cs_raw, CustomCADSpec) else cs_raw
        for feat in spec.features:
            if feat.enabled and feat.diameter and float(feat.diameter) > 0:
                _check_standard_drill(float(feat.diameter), rules_cfg, checks)
                break
        heights = [float(p.height) for p in spec.primitives if p.height and float(p.height) > 0]
        if heights:
            min_h = min(heights)
            checks.append(
                RuleCheckItem(
                    rule_id="THIN_WALL",
                    title="Minimum Section / Wall Thickness",
                    severity=RuleSeverity.RED if min_h < min_t_red else (RuleSeverity.YELLOW if min_h < min_t_yel else RuleSeverity.GREEN),
                    measured=f"{min_h:.2f} mm",
                    threshold=f">= {min_t_yel:.2f} mm",
                    reason="Evaluated smallest primitive section height/thickness against workshop minimum.",
                    suggested_fix="Increase thin section above 2.0 mm if structural stiffness is needed." if min_h < min_t_yel else "No action required.",
                )
            )

    return _summarize_report(checks, disclaimer)


def _check_standard_drill(hole_d: float, rules_cfg: Dict[str, Any], checks: List[RuleCheckItem]) -> None:
    drill_cfg = rules_cfg.get("standard_drill_sizes", {})
    tol = float(drill_cfg.get("tolerance_mm", 0.05))
    sizes = [float(s) for s in drill_cfg.get("metric_mm", [])]
    if not sizes:
        return
    nearest = min(sizes, key=lambda s: abs(s - hole_d))
    if abs(nearest - hole_d) <= tol:
        checks.append(
            RuleCheckItem(
                rule_id="STANDARD_DRILL_SIZE",
                title="Standard Metric Drill Size",
                severity=RuleSeverity.GREEN,
                measured=f"Ø{hole_d:.2f} mm",
                threshold=f"Matches standard Ø{nearest:g} mm drill",
                reason="Hole diameter matches an off-the-shelf metric drill bit.",
                suggested_fix="No action required.",
            )
        )
    else:
        checks.append(
            RuleCheckItem(
                rule_id="STANDARD_DRILL_SIZE",
                title="Standard Metric Drill Size",
                severity=RuleSeverity.YELLOW,
                measured=f"Ø{hole_d:.2f} mm",
                threshold=f"Nearest standard drill: Ø{nearest:g} mm",
                reason="Non-standard hole diameter requires boring/reaming or CNC interpolation instead of a standard drill bit.",
                suggested_fix=f"Use nearest standard metric drill Ø{nearest:g} mm if clearance allows.",
            )
        )


def _summarize_report(checks: List[RuleCheckItem], disclaimer: str) -> RuleCheckReport:
    greens = sum(1 for c in checks if c.severity == RuleSeverity.GREEN)
    yellows = sum(1 for c in checks if c.severity == RuleSeverity.YELLOW)
    reds = sum(1 for c in checks if c.severity == RuleSeverity.RED)

    if reds > 0:
        overall = RuleSeverity.RED
    elif yellows > 0:
        overall = RuleSeverity.YELLOW
    else:
        overall = RuleSeverity.GREEN

    return RuleCheckReport(
        overall_status=overall,
        green_count=greens,
        yellow_count=yellows,
        red_count=reds,
        checks=checks,
        disclaimer=disclaimer,
    )
