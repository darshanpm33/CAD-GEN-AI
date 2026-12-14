"""Pydantic schemas for CADGEN AI parametric CAD pipeline."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class TemplateType(str, Enum):
    SHAFT = "shaft"
    STEPPED_SHAFT = "stepped_shaft"
    RECTANGULAR_PLATE = "rectangular_plate"
    MOUNTING_PLATE = "mounting_plate"
    CIRCULAR_FLANGE = "circular_flange"
    L_BRACKET = "l_bracket"
    SKETCH_2D = "sketch_2d"
    CUSTOM_CAD = "custom_cad"


class RuleSeverity(str, Enum):
    GREEN = "GREEN"
    YELLOW = "YELLOW"
    RED = "RED"


class ClarificationQuestion(BaseModel):
    parameter: str
    prompt: str
    unit: str = "mm"
    reason: str = ""
    example_value: Optional[float] = None


class ParameterSpec(BaseModel):
    name: str
    label: str
    param_type: Literal["float", "int", "bool"] = "float"
    unit: str = "mm"
    required: bool = True
    required_if: Optional[str] = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    description: str = ""
    default_value: Optional[Any] = None


class SpatialRelationshipMetadata(BaseModel):
    centered: Optional[bool] = None
    equally_spaced: Optional[bool] = None
    symmetric: Optional[bool] = None
    hole_type: Optional[Literal["through", "blind"]] = None
    hole_pattern: Optional[str] = None
    hole_coordinates: List[List[float]] = Field(default_factory=list)
    relative_position_notes: List[str] = Field(default_factory=list)


class ParseResult(BaseModel):
    template: Optional[TemplateType] = None
    part_name: str = "Untitled Part"
    parameters: Dict[str, Any] = Field(default_factory=dict)
    missing_parameters: List[str] = Field(default_factory=list)
    clarification_questions: List[ClarificationQuestion] = Field(default_factory=list)
    parser_mode: Literal["gemini", "deterministic_fallback"] = "deterministic_fallback"
    raw_prompt: str = ""
    notes: List[str] = Field(default_factory=list)
    confidence_note: str = ""
    detected_units: List[str] = Field(default_factory=list)
    parameter_sources: Dict[str, Literal["extracted", "user_confirmed", "default", "missing"]] = Field(
        default_factory=dict
    )
    spatial_relationships: SpatialRelationshipMetadata = Field(default_factory=SpatialRelationshipMetadata)
    extraction_confidence: Literal["high", "partial", "low"] = "high"


class ValidationIssue(BaseModel):
    parameter: str
    code: str
    message: str
    severity: Literal["error", "warning"] = "error"


class ValidationResult(BaseModel):
    is_valid: bool
    missing_parameters: List[str] = Field(default_factory=list)
    clarification_questions: List[ClarificationQuestion] = Field(default_factory=list)
    issues: List[ValidationIssue] = Field(default_factory=list)


class BoundingBox(BaseModel):
    xmin: float
    xmax: float
    ymin: float
    ymax: float
    zmin: float
    zmax: float
    dx: float
    dy: float
    dz: float


class MeshData(BaseModel):
    vertices: List[List[float]]
    faces: List[List[int]]
    vertex_count: int
    face_count: int


class CADModelResult(BaseModel):
    template: TemplateType
    part_name: str
    parameters: Dict[str, Any]
    is_valid: bool
    solid_count: int
    volume_mm3: float
    surface_area_mm2: float
    bounding_box: BoundingBox
    center_of_mass: List[float]
    mesh: Optional[MeshData] = None
    feature_summary: List[str] = Field(default_factory=list)
    face_count: int = 0
    edge_count: int = 0
    requested_vs_actual: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None


class RuleCheckItem(BaseModel):
    rule_id: str
    title: str
    severity: RuleSeverity
    measured: str
    threshold: str
    reason: str
    suggested_fix: str


class RuleCheckReport(BaseModel):
    overall_status: RuleSeverity
    green_count: int
    yellow_count: int
    red_count: int
    checks: List[RuleCheckItem]
    disclaimer: str


class DrawingDimensionCheck(BaseModel):
    label: str
    drawing_value_mm: float
    model_value_mm: float
    matches: bool


class DrawingResult(BaseModel):
    dxf_path: str
    pdf_path: str
    png_path: str
    views_included: List[str]
    hlr_used: bool
    dimension_entities_count: int
    dimension_checks: List[DrawingDimensionCheck]
    all_dimensions_match: bool
    scale_label: str
    title_block: Dict[str, str]


class ExportFileStatus(BaseModel):
    format: Literal["STEP", "STL", "DXF", "PDF", "PNG"]
    path: str
    exists: bool
    file_size_bytes: int
    verified: bool
    verification_details: str
    error: Optional[str] = None


class ExportBundle(BaseModel):
    export_dir: str
    files: Dict[str, ExportFileStatus]
    all_verified: bool
    zip_path: Optional[str] = None
    zip_size_bytes: int = 0


class ParameterDiffItem(BaseModel):
    parameter: str
    old_value: Any
    new_value: Any
    delta: Optional[float] = None
    change_type: Literal["modified", "added", "removed", "unchanged"]


class RevisionDiff(BaseModel):
    from_revision: int
    to_revision: int
    instruction: str
    parameter_diffs: List[ParameterDiffItem]
    features_added: List[str]
    features_removed: List[str]
    old_volume_mm3: float
    new_volume_mm3: float
    volume_delta_mm3: float
    old_bbox: BoundingBox
    new_bbox: BoundingBox
    bbox_delta_mm: Dict[str, float]


class RevisionRecord(BaseModel):
    revision_number: int
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    instruction: str
    template: TemplateType
    part_name: str
    parameters: Dict[str, Any]
    is_valid_solid: bool
    volume_mm3: float
    surface_area_mm2: float
    bounding_box: BoundingBox
    feature_summary: List[str]
    rule_report: Optional[RuleCheckReport] = None
    confirmed: bool = True


class ProjectRecord(BaseModel):
    project_id: str
    name: str
    created_at: str
    updated_at: str
    current_revision: int
    revisions: List[RevisionRecord] = Field(default_factory=list)
