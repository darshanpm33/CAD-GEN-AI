"""Declarative compositional CAD specification schemas (zero arbitrary code execution).

Supports custom combinations of 3D primitives (box, cylinder, cone, sphere,
extruded_polygon, circular_profile) and boolean features (through_hole, blind_hole,
slot, pocket, circular_cutout, linear_hole_pattern, circular_hole_pattern, fillet, chamfer).
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class SolidPrimitiveSpec(BaseModel):
    primitive_id: str
    kind: Literal[
        "box",
        "cylinder",
        "cone",
        "sphere",
        "extruded_polygon",
        "circular_profile",
    ]
    operation: Literal["union", "cut"] = "union"
    # Common placement in mm
    center: List[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    anchor: Literal["z_bottom", "center"] = "z_bottom"
    axis: Literal["Z", "X", "Y"] = "Z"
    # Box / polygon / extrusion dims (mm)
    length: Optional[float] = None
    width: Optional[float] = None
    height: Optional[float] = None
    # Cylinder / sphere / cone dims (mm)
    diameter: Optional[float] = None
    bottom_diameter: Optional[float] = None
    top_diameter: Optional[float] = None
    # Polygon profile points (XY mm)
    points: List[List[float]] = Field(default_factory=list)
    label: str = ""


class CADFeatureSpec(BaseModel):
    feature_id: str
    kind: Literal[
        "through_hole",
        "blind_hole",
        "slot",
        "pocket",
        "circular_cutout",
        "linear_hole_pattern",
        "circular_hole_pattern",
        "fillet",
        "chamfer",
    ]
    enabled: bool = True
    center: List[float] = Field(default_factory=lambda: [0.0, 0.0])
    axis: Literal["Z", "X", "Y"] = "Z"
    diameter: Optional[float] = None
    depth: Optional[float] = None
    length: Optional[float] = None
    width: Optional[float] = None
    angle_deg: float = 0.0
    # Pattern parameters
    count: Optional[int] = None
    count_x: Optional[int] = None
    count_y: Optional[int] = None
    pcd: Optional[float] = None
    spacing_x: Optional[float] = None
    spacing_y: Optional[float] = None
    edge_offset_x: Optional[float] = None
    edge_offset_y: Optional[float] = None
    start_angle_deg: float = 0.0
    # Fillet / chamfer parameters
    radius: Optional[float] = None
    size: Optional[float] = None
    edge_scope: Literal["all", "vertical", "top", "bottom", "ends"] = "top"
    label: str = ""


class CustomCADSpec(BaseModel):
    """Complete declarative custom parametric CAD assembly/solid specification (in mm)."""

    part_name: str = "Custom Mechanical Part"
    description: str = ""
    unit_origin: str = "mm"
    primitives: List[SolidPrimitiveSpec] = Field(default_factory=list)
    features: List[CADFeatureSpec] = Field(default_factory=list)
    explicit_requirements: Dict[str, str] = Field(default_factory=dict)
    ai_interpretations: List[str] = Field(default_factory=list)
    suggested_defaults: Dict[str, str] = Field(default_factory=dict)
