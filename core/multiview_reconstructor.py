"""Stage 2 Multi-View Engineering Drawing to 3D Reconstructor.

Supports:
- Single engineering drawing sheets (Front, Top, Right Side, Isometric quadrants)
- Separate uploaded view images/DXFs (Front + Top + optional Side)
- Gemini Vision strict JSON schema extraction (with GEMINI_RATE_LIMITER and zero-guess rule)
- Deterministic cross-view bounding-box & hole/feature reconstruction fallback
- Reuse of CADGEN AI's 6 parametric templates when recognized, plus general SKETCH_2D solids
"""

from __future__ import annotations

import logging
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from pydantic import BaseModel, Field

from core.gemini_gateway import invoke_gemini_structured
from core.llm_parser import _get_gemini_client, _get_gemini_models
from core.schemas import TemplateType
from core.sketch_analyzer import analyze_2d_upload, analyze_image_bytes, _parse_text_dimension_notes
from core.sketch_schemas import (
    DetectedDimension2D,
    ExtrusionParameters,
    StructuredGeometry2D,
    ViewDetection2D,
)
from core.validators import validate_parameters

logger = logging.getLogger("cadgen.multiview")


class _GeminiMultiViewPayload(BaseModel):
    matched_template: Optional[str] = Field(
        default=None,
        description=(
            "One of: shaft, stepped_shaft, rectangular_plate, mounting_plate, "
            "circular_flange, l_bracket, sketch_2d. Null if unclear."
        ),
    )
    part_name: Optional[str] = None
    views_detected: List[str] = Field(default_factory=list)
    # Template parameters (all null if not clearly readable in the drawing)
    length: Optional[float] = None
    diameter: Optional[float] = None
    length_1: Optional[float] = None
    diameter_1: Optional[float] = None
    length_2: Optional[float] = None
    diameter_2: Optional[float] = None
    has_keyway: Optional[bool] = None
    keyway_width: Optional[float] = None
    keyway_depth: Optional[float] = None
    keyway_length: Optional[float] = None
    keyway_offset: Optional[float] = None
    width: Optional[float] = None
    thickness: Optional[float] = None
    corner_fillet: Optional[float] = None
    has_slot: Optional[bool] = None
    slot_length: Optional[float] = None
    slot_width: Optional[float] = None
    hole_diameter: Optional[float] = None
    hole_edge_offset_x: Optional[float] = None
    hole_edge_offset_y: Optional[float] = None
    hole_count: Optional[int] = None
    hole_depth: Optional[float] = None
    outer_diameter: Optional[float] = None
    bore_diameter: Optional[float] = None
    bolt_circle_diameter: Optional[float] = None
    leg_a: Optional[float] = None
    leg_b: Optional[float] = None
    inner_fillet: Optional[float] = None
    has_holes: Optional[bool] = None
    extrusion_depth: Optional[float] = None
    ambiguity_notes: List[str] = Field(default_factory=list)
    confidence: str = Field(default="partial", description="high, partial, or low")


_MULTIVIEW_SYSTEM_PROMPT = """You are a senior mechanical engineering drawing interpreter.
Analyze the provided 2D engineering drawing (Front, Top, Right Side, Isometric views) and extract ONLY explicitly legible dimensions in millimeters (mm).

STRICT ENGINEERING RULES:
1. Identify the part family if clear: shaft, stepped_shaft, rectangular_plate, mounting_plate, circular_flange, l_bracket, or sketch_2d.
2. NEVER invent, estimate, or guess any dimension not explicitly written or clearly dimensioned on the drawing. Set missing dimensions to null.
3. Convert cm/m/inches to mm if explicitly labeled with units; otherwise assume mm if title block specifies mm.
4. Report any ambiguities (e.g., missing thickness view, unlabelled hole offset, unclear third view) in ambiguity_notes.
"""


def detect_drawing_views_from_preview(png_bytes: Optional[bytes]) -> List[ViewDetection2D]:
    """Cluster major view regions across a sheet preview image into quadrants."""
    if not png_bytes:
        return []
    try:
        import cv2
    except Exception:
        return []

    arr = np.frombuffer(png_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return []
    h, w = img.shape[:2]
    _, binary = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if float(np.mean(binary)) > 127.0:
        binary = cv2.bitwise_not(binary)

    # Dilate generously so edges belonging to the same orthographic view merge into one region
    kw = max(9, int(w * 0.025))
    kh = max(9, int(h * 0.025))
    dilated = cv2.dilate(binary, np.ones((kh, kw), np.uint8), iterations=2)
    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    regions: List[Tuple[int, int, int, int]] = []
    min_region_area = 0.01 * float(w * h)
    for cnt in contours:
        x, y, bw, bh = cv2.boundingRect(cnt)
        # Skip sheet border and title block strip at very bottom
        if bw >= 0.92 * w and bh >= 0.92 * h:
            continue
        if bw * bh < min_region_area:
            continue
        regions.append((x, y, bw, bh))

    views: List[ViewDetection2D] = []
    for x, y, bw, bh in sorted(regions, key=lambda b: (b[1], b[0]))[:6]:
        cx = (x + bw / 2.0) / float(w)
        cy = (y + bh / 2.0) / float(h)
        # Standard third-angle projection layout heuristics
        if cy < 0.48 and cx < 0.52:
            vname = "top"
        elif cy >= 0.48 and cx < 0.52:
            vname = "front"
        elif cy >= 0.45 and cx >= 0.52:
            vname = "side"
        elif cy < 0.48 and cx >= 0.52:
            vname = "isometric"
        else:
            vname = "unknown"
        views.append(
            ViewDetection2D(
                view_name=vname,  # type: ignore[arg-type]
                bbox_px=[int(x), int(y), int(bw), int(bh)],
                detected_features=[f"{bw}x{bh} px view cluster"],
                confidence=0.65,
            )
        )
    return views


def _try_gemini_vision_extract(
    preview_png: Optional[bytes],
    text_notes: List[DetectedDimension2D],
    prefer_gemini: bool = True,
) -> Tuple[Optional[_GeminiMultiViewPayload], Optional[str]]:
    if not prefer_gemini or not preview_png:
        return None, None
    client = _get_gemini_client()
    if client is None:
        return None, "GEMINI_API_KEY not configured."

    from google.genai import types  # type: ignore

    dim_summary = ", ".join(d.raw_text or d.label for d in text_notes[:20]) or "None extracted"
    prompt = (
        "Inspect this mechanical engineering drawing and extract structured 3D parameters in mm. "
        f"Any OCR/PDF text annotations found: {dim_summary}. "
        "Note whether isometric view is present (treat isometric ONLY as supplementary reference, never invent hidden dimensions). "
        "Leave missing dimensions null and describe ambiguities."
    )
    payload, err_msg, _ = invoke_gemini_structured(
        operation="multiview_vision_extract",
        contents=[types.Part.from_bytes(data=preview_png, mime_type="image/png"), prompt],
        system_instruction=_MULTIVIEW_SYSTEM_PROMPT,
        response_schema=_GeminiMultiViewPayload,
        client=client,
        models=_get_gemini_models(),
        rate_limit_key="gemini:multiview",
    )
    return payload, err_msg


def _payload_to_template_params(template: TemplateType, payload: _GeminiMultiViewPayload) -> Dict[str, Any]:
    raw: Dict[str, Any] = {}
    for field_name in _GeminiMultiViewPayload.model_fields:
        if field_name in ("matched_template", "part_name", "views_detected", "ambiguity_notes", "confidence", "extrusion_depth"):
            continue
        val = getattr(payload, field_name, None)
        if val is not None:
            raw[field_name] = val

    if template in (TemplateType.SHAFT, TemplateType.STEPPED_SHAFT) and "has_keyway" not in raw:
        raw["has_keyway"] = any(
            raw.get(k) is not None
            for k in ("keyway_width", "keyway_depth", "keyway_length", "keyway_offset")
        )
    if template == TemplateType.RECTANGULAR_PLATE and "has_slot" not in raw:
        raw["has_slot"] = any(raw.get(k) is not None for k in ("slot_length", "slot_width"))
    if template == TemplateType.L_BRACKET and "has_holes" not in raw:
        raw["has_holes"] = raw.get("hole_diameter") is not None
    return raw


def _infer_deterministic_template_from_geometry(
    geom: StructuredGeometry2D,
    side_geom: Optional[StructuredGeometry2D] = None,
) -> Tuple[Optional[TemplateType], Dict[str, Any], List[str]]:
    """Infer mechanical template cleanly from detected 2D profiles + cross-view correspondence."""
    outers = [p for p in geom.profiles if p.role == "outer" and p.closed]
    holes = [h for h in geom.holes if h.selected_for_cad]
    warnings: List[str] = []

    side_depth: Optional[float] = geom.extrusion.extrusion_depth_mm
    if side_geom is not None:
        side_outers = [p for p in side_geom.profiles if p.role == "outer" and p.closed]
        if side_outers and side_outers[0].bounds_mm:
            sb = side_outers[0].bounds_mm
            side_depth = round(min(sb["width"], sb["height"]), 4)
            # Cross-view consistency check when primary outer has bounds
            if outers and outers[0].bounds_mm:
                pb = outers[0].bounds_mm
                span_match = min(
                    abs(pb["width"] - sb["width"]),
                    abs(pb["height"] - sb["height"]),
                    abs(pb["width"] - sb["height"]),
                    abs(pb["height"] - sb["width"]),
                )
                if span_match > 5.0:
                    warnings.append(
                        f"Cross-view bounding mismatch ({span_match:.1f} mm) between primary view and elevation/side view — confirm thickness."
                    )

    if len(outers) != 1:
        return None, {}, warnings

    main = outers[0]
    b = main.bounds_mm
    # Case 1: Circular Flange (circle outer + central bore + bolt circle holes)
    if main.shape_kind == "circle" and main.radius:
        od = round(2.0 * main.radius, 4)
        circle_holes = [h for h in holes if h.feature_kind == "circle_hole" and h.diameter_mm]
        if circle_holes:
            # Central bore is closest hole to center (0,0) and usually largest
            sorted_h = sorted(circle_holes, key=lambda h: math.hypot(h.center_mm[0], h.center_mm[1]))
            center_h = sorted_h[0]
            dist_center = math.hypot(center_h.center_mm[0], center_h.center_mm[1])
            bolt_holes = [h for h in sorted_h[1:] if math.hypot(h.center_mm[0], h.center_mm[1]) > 1.0]
            if dist_center <= 0.1 * od and len(bolt_holes) >= 2:
                pcd = round(2.0 * sum(math.hypot(h.center_mm[0], h.center_mm[1]) for h in bolt_holes) / len(bolt_holes), 4)
                hd = round(sum(float(h.diameter_mm) for h in bolt_holes) / len(bolt_holes), 4)
                params: Dict[str, Any] = {
                    "outer_diameter": od,
                    "bore_diameter": center_h.diameter_mm,
                    "bolt_circle_diameter": pcd,
                    "hole_diameter": hd,
                    "hole_count": len(bolt_holes),
                }
                if side_depth and side_depth > 0:
                    params["thickness"] = side_depth
                return TemplateType.CIRCULAR_FLANGE, params, warnings

    # Case 2: Mounting Plate / Rectangular Plate
    if main.shape_kind == "rectangle" and b:
        L = max(b["width"], b["height"])
        W = min(b["width"], b["height"])
        circle_holes = [h for h in holes if h.feature_kind == "circle_hole" and h.diameter_mm]
        if len(circle_holes) in (2, 4):
            avg_d = round(sum(float(h.diameter_mm) for h in circle_holes) / len(circle_holes), 4)
            # Estimate edge offsets from hole centers
            hx_offs = [round((b["width"] / 2.0) - abs(h.center_mm[0]), 4) for h in circle_holes]
            hy_offs = [round((b["height"] / 2.0) - abs(h.center_mm[1]), 4) for h in circle_holes]
            ox = max(0.5, round(sum(hx_offs) / len(hx_offs), 3))
            oy = max(0.5, round(sum(hy_offs) / len(hy_offs), 3))
            params = {
                "length": round(L, 4),
                "width": round(W, 4),
                "hole_diameter": avg_d,
                "hole_count": len(circle_holes),
                "hole_edge_offset_x": ox if b["width"] >= b["height"] else oy,
                "hole_edge_offset_y": oy if b["width"] >= b["height"] else ox,
            }
            if side_depth and side_depth > 0:
                params["thickness"] = side_depth
            return TemplateType.MOUNTING_PLATE, params, warnings

        if not circle_holes:
            params = {
                "length": round(L, 4),
                "width": round(W, 4),
                "has_slot": False,
            }
            if side_depth and side_depth > 0:
                params["thickness"] = side_depth
            return TemplateType.RECTANGULAR_PLATE, params, warnings

    return None, {}, warnings


def analyze_multiview_drawing(
    primary_filename: str,
    primary_bytes: bytes,
    side_filename: Optional[str] = None,
    side_bytes: Optional[bytes] = None,
    source_unit: Optional[str] = None,
    mm_per_px: Optional[float] = None,
    reference_target_mm: Optional[float] = None,
    extrusion_depth_mm: Optional[float] = None,
    prefer_gemini: bool = True,
    point1_px: Optional[List[float]] = None,
    point2_px: Optional[List[float]] = None,
) -> StructuredGeometry2D:
    """Analyze a multi-view engineering drawing (plus optional separate elevation view) into 3D spec."""
    geom = analyze_2d_upload(
        primary_filename,
        primary_bytes,
        source_unit=source_unit,
        mm_per_px=mm_per_px,
        reference_target_mm=reference_target_mm,
        extrusion_depth_mm=extrusion_depth_mm,
        mode="multiview",
        point1_px=point1_px,
        point2_px=point2_px,
    )

    side_geom: Optional[StructuredGeometry2D] = None
    if side_filename and side_bytes:
        side_geom = analyze_2d_upload(
            side_filename,
            side_bytes,
            source_unit=source_unit,
            mm_per_px=mm_per_px,
            reference_target_mm=reference_target_mm,
            extrusion_depth_mm=extrusion_depth_mm,
            mode="multiview",
        )

    detected_views = detect_drawing_views_from_preview(geom.source_preview_png)
    if side_geom is not None:
        detected_views.append(
            ViewDetection2D(
                view_name="front",
                detected_features=[f"Separate elevation upload: {side_filename}"],
                confidence=0.9,
            )
        )
    geom.detected_views = detected_views
    ortho_views = [v for v in detected_views if v.view_name in ("front", "top", "side")]
    iso_views = [v for v in detected_views if v.view_name == "isometric"]
    geom.drawing_orientation = "multi_view" if len(ortho_views) >= 2 else ("single_view" if detected_views else "unknown")
    if iso_views:
        geom.reconstruction_warnings.append(
            "Isometric view detected and treated as supplementary visual evidence only; hidden features require explicit orthographic views or user confirmation."
        )

    # Try Gemini Vision structured extraction when enabled & available
    payload, gem_err = _try_gemini_vision_extract(
        geom.source_preview_png, geom.detected_dimensions, prefer_gemini=prefer_gemini
    )
    if payload is not None:
        # Auto-calibrate raw uncalibrated pixel sketches if Gemini read an explicit outer span/length
        vision_ref = payload.length or payload.outer_diameter or payload.leg_a
        if not geom.calibration.calibrated and vision_ref and vision_ref > 0 and geom.input_metadata.file_format in ("png", "jpg", "jpeg"):
            recal = analyze_image_bytes(
                primary_filename,
                primary_bytes,
                known_annotations=[
                    DetectedDimension2D(
                        dim_id="vision_span",
                        label="Gemini Vision Outer Span",
                        value_mm=float(vision_ref),
                        raw_text=f"{vision_ref:g} mm",
                        source="gemini_vision",
                    )
                ],
                extrusion_depth_mm=extrusion_depth_mm or payload.thickness or payload.extrusion_depth,
                mode="multiview",
            )
            recal.detected_views = geom.detected_views
            recal.drawing_orientation = geom.drawing_orientation
            geom = recal

        if payload.matched_template:
            geom.parser_mode = "gemini_vision"
            if payload.part_name:
                geom.part_name = payload.part_name
            geom.reconstruction_warnings.extend(payload.ambiguity_notes)

            try:
                tpl = TemplateType(payload.matched_template)
            except ValueError:
                tpl = TemplateType.SKETCH_2D

            if tpl != TemplateType.SKETCH_2D:
                t_params = _payload_to_template_params(tpl, payload)
                if extrusion_depth_mm and "thickness" not in t_params and "length" not in t_params:
                    if tpl in (TemplateType.RECTANGULAR_PLATE, TemplateType.MOUNTING_PLATE, TemplateType.CIRCULAR_FLANGE, TemplateType.L_BRACKET):
                        t_params["thickness"] = extrusion_depth_mm
                val = validate_parameters(tpl, t_params)
                geom.matched_template = tpl
                geom.template_parameters = t_params
                geom.missing_parameters = val.missing_parameters
                geom.valid_for_cad = val.is_valid
                geom.overall_confidence = "high" if val.is_valid else "partial"
                return geom

    if gem_err and prefer_gemini:
        geom.reconstruction_warnings.append(f"Gemini Vision fallback ({gem_err}); used deterministic reconstruction.")

    # Deterministic cross-view / geometry reconstruction
    matched_tpl, tpl_params, cross_warnings = _infer_deterministic_template_from_geometry(geom, side_geom)
    geom.reconstruction_warnings.extend(cross_warnings)
    if matched_tpl is not None and geom.calibration.calibrated:
        geom.parser_mode = "deterministic_multiview"
        val = validate_parameters(matched_tpl, tpl_params)
        geom.matched_template = matched_tpl
        geom.template_parameters = tpl_params
        geom.missing_parameters = val.missing_parameters
        if val.missing_parameters:
            geom.reconstruction_warnings.append(
                f"Views mapped to '{matched_tpl.value}', but missing required parameter(s): {', '.join(val.missing_parameters)}."
            )
        geom.valid_for_cad = val.is_valid
        geom.overall_confidence = "high" if val.is_valid else "partial"
        return geom

    # Fallback: keep general SKETCH_2D profiles + side-view inferred thickness if available
    if side_geom is not None:
        side_outers = [p for p in side_geom.profiles if p.role == "outer" and p.closed]
        if side_outers and side_outers[0].bounds_mm and not geom.extrusion.extrusion_depth_mm:
            inferred_t = round(min(side_outers[0].bounds_mm["width"], side_outers[0].bounds_mm["height"]), 4)
            if inferred_t > 0:
                geom.extrusion.extrusion_depth_mm = inferred_t
                geom.missing_parameters = [m for m in geom.missing_parameters if m != "extrusion_depth"]

    geom.matched_template = TemplateType.SKETCH_2D
    geom.valid_for_cad = len(geom.missing_parameters) == 0 and any(
        p.role == "outer" and p.closed and p.selected_for_cad for p in geom.profiles
    )
    if not geom.detected_views:
        geom.reconstruction_warnings.append("Single profile view detected without separate orthographic projections.")
    geom.parser_mode = "deterministic_multiview"
    return geom
