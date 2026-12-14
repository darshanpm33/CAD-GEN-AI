"""Structured intermediate 2D-to-3D geometry schemas (Stage 3).

Keeps image/vector/drawing analysis strictly separated from deterministic CadQuery B-Rep construction.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from core.schemas import TemplateType

UNIT_TO_MM: Dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "inch": 25.4,
    "in": 25.4,
    "px": 1.0,
}


class InputFileMetadata(BaseModel):
    filename: str
    file_format: Literal["dxf", "png", "jpg", "jpeg", "pdf"]
    file_size_bytes: int
    sha256_prefix: str = ""
    page_count: int = 1
    image_width_px: Optional[int] = None
    image_height_px: Optional[int] = None
    vector_entity_count: int = 0


class ScaleCalibration(BaseModel):
    source_unit: Literal["mm", "cm", "m", "inch", "px"] = "mm"
    scale_factor_mm_per_unit: float = 1.0
    calibration_method: Literal[
        "dxf_insunits",
        "reference_dimension",
        "two_point_calibration",
        "auto_annotation_dimension",
        "pixel_scale",
        "user_unit",
        "uncalibrated_px",
    ] = "user_unit"
    calibrated: bool = True
    reference_measured_raw: Optional[float] = None
    reference_target_mm: Optional[float] = None
    raw_outer_width_px: Optional[float] = None
    raw_outer_height_px: Optional[float] = None
    point1_px: Optional[List[float]] = None
    point2_px: Optional[List[float]] = None
    two_point_distance_px: Optional[float] = None


class Entity2D(BaseModel):
    entity_id: str
    entity_type: Literal[
        "line",
        "circle",
        "arc",
        "polyline",
        "rectangle",
        "slot",
        "l_profile",
        "c_profile",
        "polygon",
    ]
    points: List[List[float]] = Field(default_factory=list)
    center: Optional[List[float]] = None
    radius: Optional[float] = None
    width: Optional[float] = None
    height: Optional[float] = None
    start_angle: Optional[float] = None
    end_angle: Optional[float] = None
    layer: str = "0"
    closed: bool = False


class Profile2D(BaseModel):
    profile_id: str
    shape_kind: Literal["rectangle", "circle", "l_profile", "c_profile", "polygon", "slot"] = "polygon"
    role: Literal["outer", "hole", "open_warning"] = "outer"
    outer_points: List[List[float]] = Field(default_factory=list)
    center: Optional[List[float]] = None
    radius: Optional[float] = None
    bounds_mm: Dict[str, float] = Field(default_factory=dict)
    area_mm2: float = 0.0
    closed: bool = True
    confidence: float = 0.9
    selected_for_cad: bool = True
    source_view: str = "sketch"


class HoleFeature2D(BaseModel):
    hole_id: str
    feature_kind: Literal["circle_hole", "slot"] = "circle_hole"
    center_mm: List[float] = Field(default_factory=lambda: [0.0, 0.0])
    diameter_mm: Optional[float] = None
    length_mm: Optional[float] = None
    width_mm: Optional[float] = None
    depth_mode: Literal["through", "blind"] = "through"
    depth_mm: Optional[float] = None
    confidence: float = 0.85
    selected_for_cad: bool = True


class DetectedDimension2D(BaseModel):
    dim_id: str
    label: str
    value_mm: float
    raw_text: str = ""
    unit: str = "mm"
    target_view: str = "general"
    confidence: float = 0.85
    source: Literal[
        "dxf_dim",
        "pdf_text",
        "gemini_vision",
        "geometry_measured",
        "user_confirmed",
    ] = "geometry_measured"


class ExtrusionParameters(BaseModel):
    extrusion_depth_mm: Optional[float] = None
    operation: Literal["extrude", "cut", "union"] = "extrude"
    fillet_radius_mm: float = 0.0
    chamfer_size_mm: float = 0.0


class ViewDetection2D(BaseModel):
    view_name: Literal["front", "top", "side", "isometric", "unknown"] = "unknown"
    bbox_px: List[int] = Field(default_factory=list)
    width_mm: Optional[float] = None
    height_mm: Optional[float] = None
    detected_features: List[str] = Field(default_factory=list)
    confidence: float = 0.5


class StructuredGeometry2D(BaseModel):
    """Validated intermediate representation shared between 2D analysis and 3D CadQuery synthesis."""

    mode: Literal["sketch", "multiview"] = "sketch"
    part_name: str = "Converted 2D Part"
    input_metadata: InputFileMetadata
    calibration: ScaleCalibration = Field(default_factory=ScaleCalibration)
    entities: List[Entity2D] = Field(default_factory=list)
    profiles: List[Profile2D] = Field(default_factory=list)
    holes: List[HoleFeature2D] = Field(default_factory=list)
    detected_dimensions: List[DetectedDimension2D] = Field(default_factory=list)
    detected_views: List[ViewDetection2D] = Field(default_factory=list)
    drawing_orientation: Literal["single_view", "multi_view", "unknown"] = "unknown"
    calibration_guidance: str = ""
    extrusion: ExtrusionParameters = Field(default_factory=ExtrusionParameters)
    matched_template: Optional[TemplateType] = None
    template_parameters: Dict[str, Any] = Field(default_factory=dict)
    missing_parameters: List[str] = Field(default_factory=list)
    user_corrections: Dict[str, Any] = Field(default_factory=dict)
    reconstruction_warnings: List[str] = Field(default_factory=list)
    overall_confidence: Literal["high", "partial", "low"] = "partial"
    parser_mode: Literal[
        "dxf_vector",
        "pdf_vector",
        "opencv_contour",
        "gemini_vision",
        "deterministic_multiview",
    ] = "dxf_vector"
    valid_for_cad: bool = False
    preview_overlay_png: Optional[bytes] = Field(default=None, exclude=True)
    source_preview_png: Optional[bytes] = Field(default=None, exclude=True)
