"""Declarative compositional CAD specification schemas (zero arbitrary code execution).

Supports custom combinations of:
- Basic 3D Geometry: cube, box, cylinder, cone, sphere, hexagonal_prism,
  triangular_prism, extruded_polygon, extruded_profile, revolved_profile, loft, sweep
- Simplified Mechanical Components (explicitly non-certified): nut, bolt, washer,
  bush, spacer, bearing_simplified, pulley, gear_simplified, coupling, housing, enclosure
- Holes & Cutting: through_hole, blind_hole, counterbore_hole, countersink_hole,
  tapped_hole_callout, circular_pocket, rectangular_pocket, pocket, slot, keyway,
  circular_cutout, internal_cavity, linear_hole_pattern, circular_hole_pattern
- Edge/Face & Advanced Ops: fillet, face_fillet, chamfer, shell, mirror, rib, groove
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class SolidPrimitiveSpec(BaseModel):
    primitive_id: str
    kind: Literal[
        "cube",
        "box",
        "cylinder",
        "cone",
        "sphere",
        "hexagonal_prism",
        "triangular_prism",
        "c_channel",
        "extruded_polygon",
        "circular_profile",
        "extruded_profile",
        "revolved_profile",
        "loft",
        "sweep",
        "nut",
        "bolt",
        "washer",
        "bush",
        "spacer",
        "bearing_simplified",
        "pulley",
        "gear_simplified",
        "coupling",
        "housing",
        "enclosure",
    ]
    operation: Literal["union", "cut", "intersect"] = "union"
    # Common placement in mm
    center: List[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    anchor: Literal["z_bottom", "center"] = "z_bottom"
    axis: Literal["Z", "X", "Y"] = "Z"
    # Box / cube / polygon / extrusion dims (mm)
    length: Optional[float] = None
    width: Optional[float] = None
    height: Optional[float] = None
    # Cylinder / sphere / cone / ring dims (mm)
    diameter: Optional[float] = None
    bottom_diameter: Optional[float] = None
    top_diameter: Optional[float] = None
    inner_diameter: Optional[float] = None
    outer_diameter: Optional[float] = None
    bore_diameter: Optional[float] = None
    # Polygon & profile points (XY or XZ mm)
    points: List[List[float]] = Field(default_factory=list)
    profile_points: List[List[float]] = Field(default_factory=list)
    sides: Optional[int] = None
    across_flats: Optional[float] = None
    # Fasteners & mechanical parts (simplified geometry)
    head_diameter: Optional[float] = None
    head_height: Optional[float] = None
    shank_diameter: Optional[float] = None
    shank_length: Optional[float] = None
    wall_thickness: Optional[float] = None
    teeth_count: Optional[int] = None
    module: Optional[float] = None
    groove_width: Optional[float] = None
    groove_depth: Optional[float] = None
    pitch_grooves: bool = False
    # Revolve / Loft / Sweep metadata
    revolve_angle_deg: float = 360.0
    loft_sections: List[Dict[str, Any]] = Field(default_factory=list)
    sweep_path: List[List[float]] = Field(default_factory=list)
    label: str = ""


class CADFeatureSpec(BaseModel):
    feature_id: str
    kind: Literal[
        "through_hole",
        "blind_hole",
        "counterbore_hole",
        "countersink_hole",
        "tapped_hole_callout",
        "circular_pocket",
        "rectangular_pocket",
        "pocket",
        "slot",
        "keyway",
        "circular_cutout",
        "internal_cavity",
        "linear_hole_pattern",
        "circular_hole_pattern",
        "mirror",
        "rib",
        "groove",
        "shell",
        "fillet",
        "face_fillet",
        "chamfer",
    ]
    enabled: bool = True
    center: List[float] = Field(default_factory=lambda: [0.0, 0.0])
    axis: Literal["Z", "X", "Y"] = "Z"
    diameter: Optional[float] = None
    depth: Optional[float] = None
    length: Optional[float] = None
    width: Optional[float] = None
    height: Optional[float] = None
    angle_deg: float = 0.0
    # Counterbore / Countersink / Thread callout parameters
    counterbore_diameter: Optional[float] = None
    counterbore_depth: Optional[float] = None
    countersink_diameter: Optional[float] = None
    countersink_angle_deg: float = 90.0
    thread_nominal_mm: Optional[float] = None
    thread_pitch_mm: Optional[float] = None
    # Shell / Cavity / Mirror parameters
    wall_thickness: Optional[float] = None
    face_scope: Literal["top", "bottom", "all"] = "top"
    mirror_plane: Literal["YZ", "XZ", "XY"] = "YZ"
    # Keyway parameters
    keyway_width: Optional[float] = None
    keyway_depth: Optional[float] = None
    keyway_length: Optional[float] = None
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
    cavity_count: Optional[int] = None
    edge_scope: Literal["all", "all_outer", "vertical", "top", "bottom", "ends"] = "top"
    label: str = ""


class CustomCADSpec(BaseModel):
    """Complete declarative custom parametric CAD assembly/solid specification (in mm)."""

    part_name: str = "Custom Mechanical Part"
    description: str = ""
    unit_origin: str = "mm"
    primitives: List[SolidPrimitiveSpec] = Field(default_factory=list)
    features: List[CADFeatureSpec] = Field(default_factory=list)
    feature_dependencies: List[str] = Field(default_factory=list)
    explicit_requirements: Dict[str, str] = Field(default_factory=dict)
    ai_interpretations: List[str] = Field(default_factory=list)
    suggested_defaults: Dict[str, str] = Field(default_factory=dict)
    is_simplified_component: bool = False
    standards_note: str = ""
