"""Natural-language parameter extraction via Gemini strict JSON schema + deterministic offline fallback.

Non-negotiable rule:
- Only extracts structured JSON parameters from user text.
- NEVER guesses or invents missing dimensions.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from core.rate_limiter import GEMINI_RATE_LIMITER
from core.schemas import (
    ParseResult,
    SpatialRelationshipMetadata,
    TemplateType,
)
from core.templates import get_template_specs
from core.validators import validate_parameters

load_dotenv(override=True)

_UNIT_PATTERN = r'(?:mm|millimeters?|cm|centimeters?|meters?|m|inches|inch|in|")'


class _GeminiParamPayload(BaseModel):
    template: Optional[str] = Field(
        default=None,
        description="One of: shaft, stepped_shaft, rectangular_plate, mounting_plate, circular_flange, l_bracket. Null if unclear.",
    )
    part_name: Optional[str] = Field(default=None, description="Short descriptive part name.")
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
    chamfer: Optional[float] = None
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
    centered: Optional[bool] = None
    equally_spaced: Optional[bool] = None
    symmetric: Optional[bool] = None
    hole_type: Optional[str] = Field(default=None, description="through or blind if mentioned")
    hole_pattern: Optional[str] = Field(default=None, description="corner_4, centerline_2, circular_pcd, or leg_centered")
    detected_units: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class _GeminiRevisionPayload(BaseModel):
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
    chamfer: Optional[float] = None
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
    part_name: Optional[str] = None
    notes: List[str] = Field(default_factory=list)


_GEMINI_SYSTEM_PROMPT = """You are a strict mechanical CAD parameter extractor.
Convert the user's natural-language mechanical part description into structured JSON parameters in millimeters (mm).

CRITICAL RULES:
1. Supported templates ONLY: "shaft", "stepped_shaft", "rectangular_plate", "mounting_plate", "circular_flange", "l_bracket".
   - Use "mounting_plate" (NOT "rectangular_plate") whenever a rectangular plate has mounting holes / bolt holes / corner holes.
   - Use "stepped_shaft" when a shaft has two different diameters or stages.
   - Use "circular_flange" for circular flanges / spacer rings with a center bore and bolt holes.
2. NEVER guess, assume, or invent missing dimensions! If a dimension is not explicitly stated, set it to null.
   Example: "Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway"
   -> template="shaft", length=100, diameter=20, has_keyway=true, keyway_width=5,
   -> keyway_depth=null, keyway_length=null, keyway_offset=null (DO NOT GUESS THEM!).
   If a slot is mentioned on a rectangular_plate without both slot_length and slot_width, set has_slot=true and leave unstated slot dimensions null.
3. Convert units accurately into millimeters (mm):
   - mm -> x1
   - cm -> x10
   - m  -> x1000
   - inches (in, inch, inches, ") -> x25.4
4. If radius is given for a cylindrical shaft or bore (e.g. "radius 15 mm"), convert to diameter = 2 * radius.
5. Set has_keyway=true if a keyway/keyseat is mentioned; set has_holes=true on l_bracket only if holes are mentioned.
6. Populate spatial cues (`centered`, `equally_spaced`, `symmetric`, `hole_type` = "through" or "blind", `hole_pattern`, `detected_units`).
"""


def _get_gemini_models() -> List[str]:
    configured = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    candidates = [configured, "gemini-3.5-flash-lite", "gemini-3.5-flash"]
    seen: List[str] = []
    for c in candidates:
        if c and c not in seen:
            seen.append(c)
    return seen


def _get_gemini_client():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore

        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=10000),
        )
    except Exception:
        return None


_WORD_NUMBERS = {"two": 2, "three": 3, "four": 4, "six": 6, "eight": 8, "twelve": 12}


def _extract_hole_count(lower: str, default: int = 4) -> int:
    m_digit = re.search(
        r"\b(?P<cnt>\d+)\s*(?:[a-z]+\s+){0,3}?(?:corner\s*|mounting\s*|bolt\s*)?holes?\b(?!\s*(?:diameter|dia|mm|cm|m|in))",
        lower,
    )
    if m_digit:
        # Ensure we didn't capture a dimension like "8.5 mm holes" where last digit before unit would fail
        span_text = lower[m_digit.start() : m_digit.end()]
        if not re.search(r"\b(?:mm|cm|m|inch|inches|in)\b", span_text):
            return int(m_digit.group("cnt"))
    m_word = re.search(
        r"\b(two|three|four|six|eight|twelve)\s*(?:[a-z]+\s+){0,2}?(?:corner\s*|mounting\s*|bolt\s*)?holes?\b",
        lower,
    )
    if m_word:
        return _WORD_NUMBERS[m_word.group(1)]
    return default


def _unit_multiplier(unit: Optional[str]) -> float:
    if not unit:
        return 1.0
    u = unit.lower().strip()
    if u in ("cm", "centimeter", "centimeters"):
        return 10.0
    if u in ("m", "meter", "meters"):
        return 1000.0
    if u in ("in", "inch", "inches", '"'):
        return 25.4
    return 1.0


def _detect_units_in_text(text: str) -> List[str]:
    found: List[str] = []
    if re.search(r'\d\s*(?:in\b|inch(?:es)?\b|")', text, flags=re.IGNORECASE):
        found.append("inch->mm")
    if re.search(r"\d\s*(?:cm|centimeters?)\b", text, flags=re.IGNORECASE):
        found.append("cm->mm")
    if re.search(r"\d\s*(?:meters?|m)\b", text, flags=re.IGNORECASE):
        found.append("m->mm")
    if re.search(r"\d\s*(?:mm|millimeters?)\b", text, flags=re.IGNORECASE):
        found.append("mm")
    return found or ["mm (assumed default)"]


def _build_spatial_metadata(
    template: Optional[TemplateType],
    text: str,
    params: Dict[str, Any],
    gemini_payload: Optional[_GeminiParamPayload] = None,
) -> SpatialRelationshipMetadata:
    lower = text.lower()
    centered = bool(re.search(r"\bcenter(?:ed)?\b|\bconcentric\b", lower))
    equally_spaced = bool(re.search(r"equally\s*spaced|even(?:ly)?\s*spaced|pcd|bolt\s*circle", lower))
    symmetric = bool(re.search(r"\bsymmetric\b|\bcorner\b|\bequal\b", lower))
    hole_type: Optional[str] = None
    if params.get("hole_depth") is not None or "blind" in lower:
        hole_type = "blind"
    elif template in (TemplateType.MOUNTING_PLATE, TemplateType.CIRCULAR_FLANGE) or (
        template == TemplateType.L_BRACKET and bool(params.get("has_holes"))
    ):
        hole_type = "through"

    hole_pattern: Optional[str] = None
    if template == TemplateType.MOUNTING_PLATE:
        hc = int(params.get("hole_count") or 4)
        hole_pattern = "corner_4" if hc == 4 else "centerline_2"
        symmetric = True
    elif template == TemplateType.CIRCULAR_FLANGE:
        hole_pattern = "circular_pcd"
        equally_spaced = True
        centered = True
    elif template == TemplateType.L_BRACKET and bool(params.get("has_holes")):
        hole_pattern = "leg_centered"
        centered = True

    if gemini_payload is not None:
        if gemini_payload.centered is not None:
            centered = bool(gemini_payload.centered)
        if gemini_payload.equally_spaced is not None:
            equally_spaced = bool(gemini_payload.equally_spaced)
        if gemini_payload.symmetric is not None:
            symmetric = bool(gemini_payload.symmetric)
        if gemini_payload.hole_type in ("through", "blind"):
            hole_type = gemini_payload.hole_type
        if gemini_payload.hole_pattern:
            hole_pattern = gemini_payload.hole_pattern

    return SpatialRelationshipMetadata(
        centered=centered,
        equally_spaced=equally_spaced,
        symmetric=symmetric,
        hole_type=hole_type,  # type: ignore[arg-type]
        hole_pattern=hole_pattern,
    )


def _compute_parameter_sources(
    template: TemplateType,
    extracted_keys: set[str],
    params: Dict[str, Any],
    missing_params: List[str],
) -> Dict[str, str]:
    sources: Dict[str, str] = {}
    missing_set = set(missing_params)
    for spec in get_template_specs(template):
        if spec.name in missing_set:
            sources[spec.name] = "missing"
        elif spec.name in extracted_keys:
            sources[spec.name] = "extracted"
        elif params.get(spec.name) is not None:
            sources[spec.name] = "default"
    return sources


def _extract_value_near_keywords(text: str, patterns: List[str]) -> Optional[float]:
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            val = float(m.group("val"))
            unit = m.groupdict().get("unit")
            return round(val * _unit_multiplier(unit), 4)
    return None


def _detect_template_deterministic(text: str) -> Optional[TemplateType]:
    lower = text.lower()
    if any(k in lower for k in ["l-bracket", "l bracket", "angle bracket", "90 degree bracket", "l-shaped bracket"]):
        return TemplateType.L_BRACKET
    if any(k in lower for k in ["stepped shaft", "2-stage shaft", "two-stage shaft", "shoulder shaft"]):
        return TemplateType.STEPPED_SHAFT
    if any(k in lower for k in ["circular flange", "bolt flange", "round flange", "pipe flange", "spacer ring"]):
        return TemplateType.CIRCULAR_FLANGE
    if any(k in lower for k in ["shaft", "axle", "spindle", "cylindrical rod", "cylinder"]):
        return TemplateType.SHAFT
    if any(k in lower for k in ["mounting plate", "bolt plate", "flange plate"]) or (
        "plate" in lower and any(h in lower for h in ["hole", "holes", "bore", "bores", "bolt"])
    ):
        return TemplateType.MOUNTING_PLATE
    if any(k in lower for k in ["plate", "rectangular block", "flat bar", "slab", "sheet"]):
        return TemplateType.RECTANGULAR_PLATE
    return None


def _parse_deterministic(prompt: str) -> ParseResult:
    text = prompt.strip()
    lower = text.lower()
    template = _detect_template_deterministic(text)
    params: Dict[str, Any] = {}
    notes: List[str] = []

    if template is None:
        return ParseResult(
            template=None,
            part_name="Unclassified Part",
            parameters={},
            missing_parameters=[],
            clarification_questions=[],
            parser_mode="deterministic_fallback",
            raw_prompt=prompt,
            notes=["Could not determine part template. Choose from: shaft, rectangular_plate, mounting_plate, l_bracket."],
        )

    U = _UNIT_PATTERN
    # Handle shorthand "100x60x8 mm" or '4" x 2" x 0.25"'
    dim_triplet = re.search(
        rf"(?P<a>\d+(?:\.\d+)?)\s*(?P<ua>{U})?\s*[x×]\s*(?P<b>\d+(?:\.\d+)?)\s*(?P<ub>{U})?\s*[x×]\s*(?P<c>\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
        lower,
    )
    chamfer_val = _extract_value_near_keywords(
        text,
        [
            rf"(?:end\s*|top\s*|edge\s*)?chamfer\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
            rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:end\s*|edge\s*)?chamfer\b",
        ],
    )

    if template == TemplateType.SHAFT:
        length = _extract_value_near_keywords(
            text,
            [
                rf"(?:shaft\s*)?(?:length|long|len)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:in\s*)?(?:length|long)\b",
            ],
        )
        diameter = _extract_value_near_keywords(
            text,
            [
                rf"(?:shaft\s*)?(?:diameter|dia|od|ø)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:in\s*)?(?:diameter|dia|od)\b",
                rf"[øØ]\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
            ],
        )
        if diameter is None:
            rad = _extract_value_near_keywords(
                text,
                [rf"(?:shaft\s*)?radius\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
            )
            if rad is not None:
                diameter = round(rad * 2.0, 4)
        if length is not None:
            params["length"] = length
        if diameter is not None:
            params["diameter"] = diameter
        params["chamfer"] = chamfer_val if chamfer_val is not None else 0.0

        has_kw = any(k in lower for k in ["keyway", "key way", "keyseat", "key slot"])
        params["has_keyway"] = has_kw
        if has_kw:
            kw_width = _extract_value_near_keywords(
                text,
                [
                    rf"key\s*way\s*(?:width|wide|w)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:wide\s*)?key\s*way",
                ],
            )
            kw_depth = _extract_value_near_keywords(
                text,
                [
                    rf"key\s*way\s*(?:depth|deep|d)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"(?:key\s*way[^.\n,;]*?)?(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*deep\b",
                    rf"(?:depth)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                ],
            )
            kw_length = _extract_value_near_keywords(
                text,
                [
                    rf"key\s*way\s*(?:length|long|len|l)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"key\s*way[^.\n]*?(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*long\b",
                ],
            )
            kw_offset = _extract_value_near_keywords(
                text,
                [
                    rf"key\s*way\s*(?:offset|position|pos|from\s*end|from\s*shaft\s*end)\s*(?:of|is|=|:|at)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"(?:offset|position|starting|starts)\s*(?:of|at|from\s*(?:shaft\s*)?end)?\s*(?:is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:from\s*(?:the\s*)?(?:shaft\s*)?end)?",
                    rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*from\s*(?:the\s*)?(?:shaft\s*)?end",
                ],
            )
            if kw_width is not None:
                params["keyway_width"] = kw_width
            if kw_depth is not None:
                params["keyway_depth"] = kw_depth
            if kw_length is not None:
                params["keyway_length"] = kw_length
            if kw_offset is not None:
                params["keyway_offset"] = kw_offset

        part_name = "Keyed Cylindrical Shaft" if has_kw else "Cylindrical Shaft"

    elif template == TemplateType.STEPPED_SHAFT:
        s1_guard = r"(?:(?!stage\s*2|second\s*(?:stage|section)|step\s*2)[^,\n;])*?"
        s2_guard = r"(?:(?!stage\s*1|first\s*(?:stage|section)|step\s*1)[^,\n;])*?"
        l1 = _extract_value_near_keywords(
            text,
            [
                rf"(?:stage\s*1|first\s*(?:stage|section)|step\s*1){s1_guard}(?:length|long)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"\b(?:length\s*1|l1)\b\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
            ],
        )
        d1 = _extract_value_near_keywords(
            text,
            [
                rf"(?:stage\s*1|first\s*(?:stage|section)|step\s*1){s1_guard}(?:diameter|dia|od|ø)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"\b(?:diameter\s*1|d1)\b\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
            ],
        )
        l2 = _extract_value_near_keywords(
            text,
            [
                rf"(?:stage\s*2|second\s*(?:stage|section)|step\s*2){s2_guard}(?:length|long)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"\b(?:length\s*2|l2)\b\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
            ],
        )
        d2 = _extract_value_near_keywords(
            text,
            [
                rf"(?:stage\s*2|second\s*(?:stage|section)|step\s*2){s2_guard}(?:diameter|dia|od|ø)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"\b(?:diameter\s*2|d2)\b\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
            ],
        )
        if l1 is not None:
            params["length_1"] = l1
        if d1 is not None:
            params["diameter_1"] = d1
        if l2 is not None:
            params["length_2"] = l2
        if d2 is not None:
            params["diameter_2"] = d2
        params["chamfer"] = chamfer_val if chamfer_val is not None else 0.0
        has_kw = any(k in lower for k in ["keyway", "key way", "keyseat"])
        params["has_keyway"] = has_kw
        if has_kw:
            kw_width = _extract_value_near_keywords(
                text,
                [
                    rf"key\s*way\s*(?:width|wide|w)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:wide\s*)?key\s*way",
                ],
            )
            kw_depth = _extract_value_near_keywords(
                text,
                [rf"key\s*way\s*(?:depth|deep|d)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
            )
            kw_length = _extract_value_near_keywords(
                text,
                [rf"key\s*way\s*(?:length|long|len|l)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
            )
            kw_offset = _extract_value_near_keywords(
                text,
                [rf"key\s*way\s*(?:offset|position|pos)\s*(?:of|is|=|:|at)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
            )
            if kw_width is not None:
                params["keyway_width"] = kw_width
            if kw_depth is not None:
                params["keyway_depth"] = kw_depth
            if kw_length is not None:
                params["keyway_length"] = kw_length
            if kw_offset is not None:
                params["keyway_offset"] = kw_offset
        part_name = "Stepped Shaft"

    elif template == TemplateType.CIRCULAR_FLANGE:
        od = _extract_value_near_keywords(
            text,
            [rf"(?:outer\s*diameter|od)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
        )
        bore = _extract_value_near_keywords(
            text,
            [rf"(?:center\s*bore|bore\s*diameter|bore|id)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
        )
        thickness = _extract_value_near_keywords(
            text,
            [
                rf"(?:flange\s*)?(?:thickness|thick)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:in\s*)?(?:thickness|thick)\b",
            ],
        )
        pcd = _extract_value_near_keywords(
            text,
            [rf"(?:bolt\s*circle\s*diameter|bolt\s*circle|pcd|bcd)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
        )
        hd = _extract_value_near_keywords(
            text,
            [
                rf"(?:bolt\s*hole|hole)\s*(?:diameter|dia|size)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?:bolt\s*holes?|holes?)\s*(?:of|with|at)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})(?:\s*(?:diameter|dia))?\b",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})\s*(?:diameter\s*)?(?:bolt\s*)?(?:holes|hole)\b",
            ],
        )
        if od is not None:
            params["outer_diameter"] = od
        if bore is not None:
            params["bore_diameter"] = bore
        if thickness is not None:
            params["thickness"] = thickness
        if pcd is not None:
            params["bolt_circle_diameter"] = pcd
        if hd is not None:
            params["hole_diameter"] = hd
        params["hole_count"] = _extract_hole_count(lower, default=4)
        params["chamfer"] = chamfer_val if chamfer_val is not None else 0.0
        part_name = "Circular Bolt Flange"

    elif template in (TemplateType.RECTANGULAR_PLATE, TemplateType.MOUNTING_PLATE):
        if dim_triplet:
            default_unit = dim_triplet.group("unit")
            params["length"] = round(float(dim_triplet.group("a")) * _unit_multiplier(dim_triplet.group("ua") or default_unit), 4)
            params["width"] = round(float(dim_triplet.group("b")) * _unit_multiplier(dim_triplet.group("ub") or default_unit), 4)
            params["thickness"] = round(float(dim_triplet.group("c")) * _unit_multiplier(default_unit), 4)
        else:
            dim_pair = re.search(
                rf"(?:plate|bar)\s+(?P<a>\d+(?:\.\d+)?)\s*(?P<ua>{U})?\s*(?:by|x|×)\s*(?P<b>\d+(?:\.\d+)?)\s*(?P<ub>{U})?",
                lower,
            )
            if dim_pair:
                du = dim_pair.group("ub") or dim_pair.group("ua")
                params["length"] = round(float(dim_pair.group("a")) * _unit_multiplier(dim_pair.group("ua") or du), 4)
                params["width"] = round(float(dim_pair.group("b")) * _unit_multiplier(dim_pair.group("ub") or du), 4)

        length = _extract_value_near_keywords(
            text,
            [
                rf"(?:plate\s*)?(?:length|long)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:in\s*)?(?:length|long)\b",
            ],
        )
        width = _extract_value_near_keywords(
            text,
            [
                rf"(?:plate\s*)?(?:width|wide)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:in\s*)?(?:width|wide)\b",
            ],
        )
        thickness = _extract_value_near_keywords(
            text,
            [
                rf"(?:plate\s*)?(?:thickness|thick)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:in\s*)?(?:thickness|thick)\b",
            ],
        )
        if length is not None:
            params["length"] = length
        if width is not None:
            params["width"] = width
        if thickness is not None:
            params["thickness"] = thickness

        fillet = _extract_value_near_keywords(
            text,
            [rf"(?:corner\s*)?fillet\s*(?:radius)?\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
        )

        if template == TemplateType.RECTANGULAR_PLATE:
            params["corner_fillet"] = fillet if fillet is not None else 0.0
            params["chamfer"] = chamfer_val if chamfer_val is not None else 0.0
            has_slot = bool(re.search(r"\bslot\b", lower))
            params["has_slot"] = has_slot
            if has_slot:
                sl = _extract_value_near_keywords(
                    text,
                    [
                        rf"slot\s*(?:length|long)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                        rf"slot\s*(?:of\s*)?(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:by|x|×)",
                    ],
                )
                sw = _extract_value_near_keywords(
                    text,
                    [
                        rf"slot\s*(?:width|wide)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                        rf"slot[^.\n;]*?\b(?:width|wide)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                        rf"slot\s*(?:\d+(?:\.\d+)?\s*(?:{U})?\s*(?:by|x|×)\s*)(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    ],
                )
                if sl is not None:
                    params["slot_length"] = sl
                if sw is not None:
                    params["slot_width"] = sw
            part_name = "Rectangular Plate"
        else:
            params["corner_fillet"] = fillet if fillet is not None else 0.0
            hd = _extract_value_near_keywords(
                text,
                [
                    rf"(?:hole|bolt|mounting\s*hole)\s*(?:diameter|dia|size)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"(?:holes|hole)\s*(?:of|with)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:diameter|dia)\b",
                    rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})\s*(?:diameter\s*)?(?:holes|hole)\b",
                    rf"[øØ]\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:holes|hole)\b",
                ],
            )
            if hd is not None:
                params["hole_diameter"] = hd

            params["hole_count"] = _extract_hole_count(lower, default=4)

            blind_d = _extract_value_near_keywords(
                text,
                [
                    rf"(?:blind\s*)?hole\s*depth\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"blind\s*holes?\s*(?:of\s*)?(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*deep\b",
                ],
            )
            if blind_d is not None:
                params["hole_depth"] = blind_d

            ox = _extract_value_near_keywords(
                text,
                [
                    rf"(?:x\s*(?:edge\s*)?offset|offset\s*x)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"(?:edge\s*(?:offset|margin|distance)|margin|inset)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:edge\s*(?:offset|margin|distance)|margin|inset)\b",
                    rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*from\s*(?:the\s*)?edges?\b",
                ],
            )
            oy = _extract_value_near_keywords(
                text,
                [
                    rf"(?:y\s*(?:edge\s*)?offset|offset\s*y)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                ],
            )
            # Support hole spacing / center-to-center pitch derivation when explicit edge offsets omitted
            if ox is None and "length" in params:
                sp_x = _extract_value_near_keywords(
                    text,
                    [
                        rf"(?:hole\s*spacing|center[- ]to[- ]center(?:\s*spacing)?|pitch)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    ],
                )
                if sp_x is not None and sp_x < float(params["length"]):
                    ox = round((float(params["length"]) - sp_x) / 2.0, 4)
            if oy is None and "width" in params:
                sp_pair = re.search(
                    rf"(?:hole\s*spacing|center[- ]to[- ]center(?:\s*spacing)?|pitch)\s*(?:of|is|=|:)?\s*\d+(?:\.\d+)?\s*(?:{U})?\s*(?:by|x|×)\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    lower,
                )
                if sp_pair:
                    sp_y = round(float(sp_pair.group("val")) * _unit_multiplier(sp_pair.group("unit")), 4)
                    if sp_y < float(params["width"]):
                        oy = round((float(params["width"]) - sp_y) / 2.0, 4)

            if ox is not None:
                params["hole_edge_offset_x"] = ox
                if oy is None and re.search(r"edge\s*(?:offset|margin|distance)|margin|from\s*(?:the\s*)?edges|inset", lower):
                    params["hole_edge_offset_y"] = ox
            if oy is not None:
                params["hole_edge_offset_y"] = oy

            part_name = "Mounting Plate"

    else:  # L_BRACKET
        leg_a = _extract_value_near_keywords(
            text,
            [rf"(?:leg\s*a|base\s*leg|horizontal\s*leg|base\s*length)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
        )
        leg_b = _extract_value_near_keywords(
            text,
            [rf"(?:leg\s*b|vertical\s*leg|leg\s*length|height)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
        )
        both_legs = re.search(
            rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*[x×]\s*(?P<val2>-?\d+(?:\.\d+)?)\s*(?P<unit2>{U})?\s*(?:legs?|l[- ]?bracket)",
            lower,
        )
        if both_legs:
            if leg_a is None:
                leg_a = round(float(both_legs.group("val")) * _unit_multiplier(both_legs.group("unit")), 4)
            if leg_b is None:
                leg_b = round(float(both_legs.group("val2")) * _unit_multiplier(both_legs.group("unit2") or both_legs.group("unit")), 4)

        width = _extract_value_near_keywords(
            text,
            [
                rf"(?:bracket\s*)?(?:width|wide)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*wide\b",
            ],
        )
        thickness = _extract_value_near_keywords(
            text,
            [
                rf"(?:wall\s*)?(?:thickness|thick)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*thick\b",
            ],
        )
        fillet = _extract_value_near_keywords(
            text,
            [rf"(?:inner\s*)?fillet\s*(?:radius)?\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?"],
        )

        if leg_a is not None:
            params["leg_a"] = leg_a
        if leg_b is not None:
            params["leg_b"] = leg_b
        if width is not None:
            params["width"] = width
        if thickness is not None:
            params["thickness"] = thickness
        params["inner_fillet"] = fillet if fillet is not None else 0.0

        has_holes = any(k in lower for k in ["hole", "holes", "bolt"])
        params["has_holes"] = has_holes
        if has_holes:
            hd = _extract_value_near_keywords(
                text,
                [
                    rf"(?:hole|bolt)\s*(?:diameter|dia|size)\s*(?:of|is|=|:)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?",
                    rf"holes?\s*(?:of|with)\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:diameter|dia)?",
                    rf"(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})\s*(?:diameter\s*)?holes?\b",
                    rf"[øØ]\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>{U})?\s*(?:holes|hole)?\b",
                ],
            )
            if hd is not None:
                params["hole_diameter"] = hd
        part_name = "L-Bracket"

    validation = validate_parameters(template, params)
    extracted_keys = {k for k, v in params.items() if v is not None}
    sources = _compute_parameter_sources(template, extracted_keys, params, validation.missing_parameters)
    confidence = "high" if validation.is_valid else ("partial" if extracted_keys else "low")
    return ParseResult(
        template=template,
        part_name=part_name,
        parameters=params,
        missing_parameters=validation.missing_parameters,
        clarification_questions=validation.clarification_questions,
        parser_mode="deterministic_fallback",
        raw_prompt=prompt,
        notes=notes,
        confidence_note="Parsed deterministically using offline regex/rule extractor (no dimensions guessed).",
        detected_units=_detect_units_in_text(text),
        parameter_sources=sources,  # type: ignore[arg-type]
        spatial_relationships=_build_spatial_metadata(template, text, params),
        extraction_confidence=confidence,  # type: ignore[arg-type]
    )


def _sanitize_error_reason(exc: Exception) -> str:
    msg = f"{type(exc).__name__}: {exc}"
    msg = re.sub(r"AIza[0-9A-Za-z\-_]{10,}", "[REDACTED_KEY]", msg)
    return msg[:160]


def _parse_with_gemini(prompt: str) -> Tuple[Optional[ParseResult], Optional[str]]:
    rl = GEMINI_RATE_LIMITER.check_and_record("gemini:global", max_requests=40, window_seconds=60)
    if not rl.allowed:
        return None, f"Gemini rate guard triggered (retry after {rl.retry_after_seconds}s)."

    client = _get_gemini_client()
    if client is None:
        return None, "GEMINI_API_KEY not configured."

    from google.genai import types  # type: ignore

    payload = None
    used_model = ""
    last_err: Optional[str] = None
    for model_name in _get_gemini_models():
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=f"Extract CAD parameters from this request:\n\n{prompt}",
                config=types.GenerateContentConfig(
                    system_instruction=_GEMINI_SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_schema=_GeminiParamPayload,
                    temperature=0.0,
                ),
            )
            raw = response.text or ""
            payload = _GeminiParamPayload.model_validate_json(raw)
            used_model = model_name
            break
        except Exception as exc:
            last_err = _sanitize_error_reason(exc)
            # Retry alternate model only when configured model ID is unavailable (404 NOT_FOUND)
            if "NOT_FOUND" in last_err or "404" in last_err:
                continue
            break

    if payload is None:
        return None, last_err or "Gemini extraction failed."

    if not payload.template:
        return None, "Gemini could not match a supported template."
    try:
        template = TemplateType(payload.template)
    except ValueError:
        return None, f"Gemini returned unsupported template {payload.template!r}."

    params: Dict[str, Any] = {}
    extracted_keys: set[str] = set()
    for spec in get_template_specs(template):
        val = getattr(payload, spec.name, None)
        if val is not None:
            params[spec.name] = val
            extracted_keys.add(spec.name)
        elif spec.default_value is not None and not spec.required and not spec.required_if:
            params[spec.name] = spec.default_value

    if template in (TemplateType.SHAFT, TemplateType.STEPPED_SHAFT) and "has_keyway" not in params:
        params["has_keyway"] = any(
            params.get(k) is not None
            for k in ("keyway_width", "keyway_depth", "keyway_length", "keyway_offset")
        )
    if template == TemplateType.RECTANGULAR_PLATE and "has_slot" not in params:
        params["has_slot"] = any(params.get(k) is not None for k in ("slot_length", "slot_width"))
    if template == TemplateType.L_BRACKET and "has_holes" not in params:
        params["has_holes"] = params.get("hole_diameter") is not None

    validation = validate_parameters(template, params)
    sources = _compute_parameter_sources(template, extracted_keys, params, validation.missing_parameters)
    confidence = "high" if validation.is_valid else ("partial" if extracted_keys else "low")
    return (
        ParseResult(
            template=template,
            part_name=payload.part_name or template.value.replace("_", " ").title(),
            parameters=params,
            missing_parameters=validation.missing_parameters,
            clarification_questions=validation.clarification_questions,
            parser_mode="gemini",
            raw_prompt=prompt,
            notes=payload.notes,
            confidence_note=f"Extracted via Gemini ({used_model}) strict JSON schema (missing dims flagged, never guessed).",
            detected_units=payload.detected_units or _detect_units_in_text(prompt),
            parameter_sources=sources,  # type: ignore[arg-type]
            spatial_relationships=_build_spatial_metadata(template, prompt, params, gemini_payload=payload),
            extraction_confidence=confidence,  # type: ignore[arg-type]
        ),
        None,
    )


def parse_natural_language(prompt: str, prefer_gemini: bool = True) -> ParseResult:
    """Parse natural-language CAD description into structured parameters without guessing missing dims."""
    if not prompt or not prompt.strip():
        return ParseResult(
            template=None,
            part_name="Untitled Part",
            parser_mode="deterministic_fallback",
            raw_prompt=prompt,
            notes=["Empty prompt provided."],
        )
    fallback_reason: Optional[str] = None
    if prefer_gemini:
        gemini_res, fallback_reason = _parse_with_gemini(prompt)
        if gemini_res is not None:
            return gemini_res
    res = _parse_deterministic(prompt)
    if fallback_reason and prefer_gemini:
        res.notes.append(f"Gemini fallback triggered ({fallback_reason}); used deterministic offline extractor.")
        res.confidence_note = "Gemini unavailable — parsed safely via deterministic offline fallback (no dimensions guessed)."
    return res


def parse_revision_instruction(
    instruction: str,
    template: TemplateType,
    current_params: Dict[str, Any],
    prefer_gemini: bool = True,
) -> Tuple[Dict[str, Any], str, List[str]]:
    """Parse a revision change instruction (e.g. 'increase length to 120 mm, keep diameter').

    Returns (updated_parameters, parser_mode, notes).
    Only modifies parameters explicitly addressed in the instruction.
    """
    updated = dict(current_params)
    notes: List[str] = []

    if prefer_gemini:
        client = _get_gemini_client()
        if client is not None:
            from google.genai import types  # type: ignore

            sys_prompt = (
                "You extract ONLY parameter updates for a CAD revision.\n"
                f"Template: {template.value}\n"
                f"Current parameters (mm): {json.dumps(current_params)}\n"
                "Set ONLY the fields explicitly changed or added by the instruction; leave all unchanged fields null. "
                "Never guess missing values."
            )
            for model_name in _get_gemini_models():
                try:
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=instruction,
                        config=types.GenerateContentConfig(
                            system_instruction=sys_prompt,
                            response_mime_type="application/json",
                            response_schema=_GeminiRevisionPayload,
                            temperature=0.0,
                        ),
                    )
                    payload = _GeminiRevisionPayload.model_validate_json(resp.text or "{}")
                    for spec in get_template_specs(template):
                        val = getattr(payload, spec.name, None)
                        if val is not None:
                            updated[spec.name] = val
                    return updated, "gemini", payload.notes
                except Exception as exc:
                    err_txt = _sanitize_error_reason(exc)
                    if "NOT_FOUND" in err_txt or "404" in err_txt:
                        continue
                    notes.append(f"Gemini revision fallback ({err_txt}); used deterministic parser.")
                    break

    # Deterministic fallback revision parser
    text = instruction.strip()
    lower = text.lower()
    valid_specs = {s.name: s for s in get_template_specs(template)}

    # Alias map for natural phrases -> parameter name
    aliases: Dict[str, List[str]] = {
        "length": ["shaft length", "plate length", "length", "len"],
        "diameter": ["shaft diameter", "diameter", "dia", "od"],
        "length_1": ["stage 1 length", "length 1", "l1"],
        "diameter_1": ["stage 1 diameter", "diameter 1", "d1"],
        "length_2": ["stage 2 length", "length 2", "l2"],
        "diameter_2": ["stage 2 diameter", "diameter 2", "d2"],
        "outer_diameter": ["outer diameter", "flange diameter", "od"],
        "bore_diameter": ["bore diameter", "center bore", "bore", "id"],
        "bolt_circle_diameter": ["bolt circle diameter", "bolt circle", "pcd", "bcd"],
        "width": ["plate width", "bracket width", "width"],
        "thickness": ["wall thickness", "plate thickness", "flange thickness", "thickness"],
        "corner_fillet": ["corner fillet", "fillet"],
        "inner_fillet": ["inner fillet", "fillet"],
        "hole_diameter": ["hole diameter", "hole size", "bolt hole", "hole"],
        "hole_edge_offset_x": ["x offset", "edge offset x", "hole edge offset x"],
        "hole_edge_offset_y": ["y offset", "edge offset y", "hole edge offset y"],
        "hole_count": ["hole count", "holes"],
        "leg_a": ["leg a", "base leg"],
        "leg_b": ["leg b", "vertical leg"],
        "keyway_width": ["keyway width", "key way width"],
        "keyway_depth": ["keyway depth", "key way depth"],
        "keyway_length": ["keyway length", "key way length"],
        "keyway_offset": ["keyway offset", "keyway position", "offset from shaft end", "offset"],
    }

    if "remove keyway" in lower or "without keyway" in lower or "no keyway" in lower:
        if "has_keyway" in valid_specs:
            updated["has_keyway"] = False
            notes.append("Removed keyway per instruction.")
    elif "add keyway" in lower or "add a keyway" in lower or "with keyway" in lower:
        if "has_keyway" in valid_specs:
            updated["has_keyway"] = True
            notes.append("Enabled keyway per instruction.")

    for param_name, spec in valid_specs.items():
        if spec.param_type == "bool":
            continue
        kw_list = aliases.get(param_name, [param_name.replace("_", " ")])
        # Sort longest keyword first so 'keyway length' matches before 'length'
        kw_sorted = sorted(kw_list, key=len, reverse=True)
        kw_alt = "|".join(re.escape(k) for k in kw_sorted)

        # Match "increase/set/change <param> to <val> mm" or "<param> = <val> mm"
        m_to = re.search(
            rf"(?:set|change|update|make|increase|decrease|reduce|modify)?\s*(?:the\s*)?(?:{kw_alt})\s*(?:to|=|:|is|of)?\s*(?P<val>-?\d+(?:\.\d+)?)\s*(?P<unit>mm|cm|m)?",
            lower,
        )
        # Match delta "increase <param> by <val> mm" / "decrease <param> by <val> mm"
        m_by = re.search(
            rf"(?P<op>increase|add|extend|decrease|reduce|subtract)\s*(?:the\s*)?(?:{kw_alt})\s*by\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>mm|cm|m)?",
            lower,
        )
        if m_by:
            delta = float(m_by.group("val")) * _unit_multiplier(m_by.group("unit"))
            base_val = float(updated.get(param_name) or 0.0)
            if m_by.group("op") in ("decrease", "reduce", "subtract"):
                delta = -delta
            new_val = round(base_val + delta, 4)
            updated[param_name] = int(new_val) if spec.param_type == "int" else new_val
            notes.append(f"Adjusted {param_name} by {delta:+.2f} mm -> {updated[param_name]}")
        elif m_to:
            # Guard against "length" accidentally capturing "keyway length"
            span_start = m_to.start()
            prefix = lower[max(0, span_start - 10) : span_start]
            if param_name in ("length", "width", "diameter") and ("keyway" in prefix or "hole" in prefix):
                continue
            val = float(m_to.group("val")) * _unit_multiplier(m_to.group("unit"))
            updated[param_name] = int(round(val)) if spec.param_type == "int" else round(val, 4)
            notes.append(f"Set {param_name} -> {updated[param_name]}")

    return updated, "deterministic_fallback", notes
