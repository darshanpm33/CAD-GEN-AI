"""Central CAD Feature Registry shared by AI Orchestrator, UI Feature Tools, and CadQuery Engine.

Defines every supported geometric primitive, hole/cut operation, edge/face operation,
advanced operation, and simplified mechanical component along with explicit
parameter definitions, validation constraints, and dependency execution ordering.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional, Tuple

from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec


FeatureCategory = Literal[
    "Basic 3D Geometry",
    "Holes & Cutting",
    "Edge & Face Operations",
    "Advanced Operations",
    "Mechanical Components (Simplified)",
]


@dataclass(frozen=True)
class FeatureParamMeta:
    name: str
    label: str
    param_type: Literal["float", "int", "choice", "text", "points"]
    unit: str = "mm"
    required: bool = True
    default: Any = None
    min_value: Optional[float] = 0.01
    choices: Tuple[str, ...] = ()
    help_text: str = ""


@dataclass(frozen=True)
class FeatureDefinition:
    feature_id: str
    category: FeatureCategory
    display_name: str
    operation_role: Literal["primitive", "feature"]
    dependency_stage: int  # 10=primitive, 20=boolean/shell/rib, 30=cuts/holes, 40=pattern/mirror, 50=fillet/chamfer
    description: str
    params: Tuple[FeatureParamMeta, ...]
    simplified_notice: Optional[str] = None
    honest_capability_note: str = "Full deterministic OpenCASCADE B-Rep geometry"


# Dependency stage labels for explainability
DEPENDENCY_STAGE_NAMES: Dict[int, str] = {
    10: "Base Primitive / Revolved / Lofted / Swept Body",
    20: "Shell / Cavity / Rib / Groove / Additive Structural Modification",
    30: "Holes / Counterbores / Countersinks / Pockets / Slots / Keyways",
    40: "Patterns & Mirror Duplications",
    50: "Edge & Face Finishing (Fillets / Chamfers)",
}


FEATURE_REGISTRY: Dict[str, FeatureDefinition] = {
    # ---------------- A. Basic 3D Geometry ----------------
    "cube": FeatureDefinition(
        feature_id="cube",
        category="Basic 3D Geometry",
        display_name="Cube",
        operation_role="primitive",
        dependency_stage=10,
        description="Equal-sided orthogonal solid cube centered on XY with bottom on Z=0.",
        params=(FeatureParamMeta("length", "Side Length", "float", default=30.0, help_text="Equal length, width, and height in mm"),),
    ),
    "box": FeatureDefinition(
        feature_id="box",
        category="Basic 3D Geometry",
        display_name="Rectangular Box / Plate",
        operation_role="primitive",
        dependency_stage=10,
        description="Parametric rectangular prism (length × width × height in mm).",
        params=(
            FeatureParamMeta("length", "Length (X)", "float", default=100.0),
            FeatureParamMeta("width", "Width (Y)", "float", default=60.0),
            FeatureParamMeta("height", "Height / Thickness (Z)", "float", default=15.0),
        ),
    ),
    "cylinder": FeatureDefinition(
        feature_id="cylinder",
        category="Basic 3D Geometry",
        display_name="Cylinder",
        operation_role="primitive",
        dependency_stage=10,
        description="Solid circular cylinder along Z, X, or Y axis.",
        params=(
            FeatureParamMeta("diameter", "Diameter", "float", default=40.0),
            FeatureParamMeta("height", "Height / Length", "float", default=80.0),
            FeatureParamMeta("axis", "Axis", "choice", unit="", required=False, default="Z", choices=("Z", "X", "Y")),
        ),
    ),
    "cone": FeatureDefinition(
        feature_id="cone",
        category="Basic 3D Geometry",
        display_name="Cone / Frustum",
        operation_role="primitive",
        dependency_stage=10,
        description="Circular cone or truncated frustum.",
        params=(
            FeatureParamMeta("bottom_diameter", "Bottom Diameter", "float", default=50.0),
            FeatureParamMeta("top_diameter", "Top Diameter (0 for pointed)", "float", required=False, default=15.0, min_value=0.0),
            FeatureParamMeta("height", "Height", "float", default=60.0),
        ),
    ),
    "sphere": FeatureDefinition(
        feature_id="sphere",
        category="Basic 3D Geometry",
        display_name="Sphere",
        operation_role="primitive",
        dependency_stage=10,
        description="Solid sphere centered at origin or specified offset.",
        params=(FeatureParamMeta("diameter", "Diameter", "float", default=40.0),),
    ),
    "hexagonal_prism": FeatureDefinition(
        feature_id="hexagonal_prism",
        category="Basic 3D Geometry",
        display_name="Hexagonal Prism",
        operation_role="primitive",
        dependency_stage=10,
        description="Regular 6-sided polygon prism parameterized by across-flats or circumdiameter.",
        params=(
            FeatureParamMeta("across_flats", "Across Flats (or Outer Dia)", "float", default=30.0),
            FeatureParamMeta("height", "Height", "float", default=20.0),
        ),
    ),
    "triangular_prism": FeatureDefinition(
        feature_id="triangular_prism",
        category="Basic 3D Geometry",
        display_name="Triangular Prism",
        operation_role="primitive",
        dependency_stage=10,
        description="Equilateral or right-triangle prism extruded along Z.",
        params=(
            FeatureParamMeta("length", "Base Width", "float", default=40.0),
            FeatureParamMeta("width", "Triangle Altitude", "float", default=35.0),
            FeatureParamMeta("height", "Extrusion Height", "float", default=25.0),
        ),
    ),
    "c_channel": FeatureDefinition(
        feature_id="c_channel",
        category="Basic 3D Geometry",
        display_name="C-Shaped Channel / C-Bracket",
        operation_role="primitive",
        dependency_stage=10,
        description="Structural C-shaped open channel section with uniform wall thickness.",
        params=(
            FeatureParamMeta("length", "Flange Span / Depth (X)", "float", default=60.0),
            FeatureParamMeta("width", "Web Width (Y)", "float", default=80.0),
            FeatureParamMeta("height", "Extrusion Height (Z)", "float", default=50.0),
            FeatureParamMeta("wall_thickness", "Wall Thickness", "float", default=8.0),
        ),
    ),
    "extruded_polygon": FeatureDefinition(
        feature_id="extruded_polygon",
        category="Basic 3D Geometry",
        display_name="Regular / Custom Polygon Extrusion",
        operation_role="primitive",
        dependency_stage=10,
        description="Extrudes either an N-sided regular polygon or explicit XY vertices.",
        params=(
            FeatureParamMeta("sides", "Number of Sides (3–24)", "int", unit="", default=8, min_value=3),
            FeatureParamMeta("diameter", "Circumscribed Diameter", "float", default=50.0),
            FeatureParamMeta("height", "Extrusion Height", "float", default=20.0),
        ),
    ),
    "revolved_profile": FeatureDefinition(
        feature_id="revolved_profile",
        category="Basic 3D Geometry",
        display_name="Revolved Profile",
        operation_role="primitive",
        dependency_stage=10,
        description="Revolves a closed radial profile [(radius, z), ...] around Z up to 360 deg.",
        params=(
            FeatureParamMeta("outer_diameter", "Outer Diameter", "float", default=50.0),
            FeatureParamMeta("inner_diameter", "Bore Diameter (0 for solid)", "float", required=False, default=16.0, min_value=0.0),
            FeatureParamMeta("height", "Height", "float", default=40.0),
            FeatureParamMeta("revolve_angle_deg", "Sweep Angle", "float", unit="deg", required=False, default=360.0, min_value=1.0),
        ),
    ),
    # ---------------- B. Holes & Cutting ----------------
    "through_hole": FeatureDefinition(
        feature_id="through_hole",
        category="Holes & Cutting",
        display_name="Through Hole",
        operation_role="feature",
        dependency_stage=30,
        description="Full-depth cylindrical hole cutting completely through the part.",
        params=(
            FeatureParamMeta("diameter", "Hole Diameter", "float", default=8.0),
            FeatureParamMeta("center_x", "Center X", "float", required=False, default=0.0, min_value=None),
            FeatureParamMeta("center_y", "Center Y", "float", required=False, default=0.0, min_value=None),
        ),
    ),
    "blind_hole": FeatureDefinition(
        feature_id="blind_hole",
        category="Holes & Cutting",
        display_name="Blind Hole",
        operation_role="feature",
        dependency_stage=30,
        description="Controlled-depth hole starting from top face (+Z).",
        params=(
            FeatureParamMeta("diameter", "Hole Diameter", "float", default=8.0),
            FeatureParamMeta("depth", "Hole Depth", "float", default=10.0),
            FeatureParamMeta("center_x", "Center X", "float", required=False, default=0.0, min_value=None),
            FeatureParamMeta("center_y", "Center Y", "float", required=False, default=0.0, min_value=None),
        ),
    ),
    "counterbore_hole": FeatureDefinition(
        feature_id="counterbore_hole",
        category="Holes & Cutting",
        display_name="Counterbore Hole",
        operation_role="feature",
        dependency_stage=30,
        description="Stepped socket-head screw hole with cylindrical counterbore recess.",
        params=(
            FeatureParamMeta("diameter", "Through Hole Diameter", "float", default=6.6),
            FeatureParamMeta("counterbore_diameter", "Counterbore Diameter", "float", default=11.0),
            FeatureParamMeta("counterbore_depth", "Counterbore Depth", "float", default=6.5),
            FeatureParamMeta("center_x", "Center X", "float", required=False, default=0.0, min_value=None),
            FeatureParamMeta("center_y", "Center Y", "float", required=False, default=0.0, min_value=None),
        ),
    ),
    "countersink_hole": FeatureDefinition(
        feature_id="countersink_hole",
        category="Holes & Cutting",
        display_name="Countersink Hole",
        operation_role="feature",
        dependency_stage=30,
        description="Conical-chamfered flat-head fastener hole.",
        params=(
            FeatureParamMeta("diameter", "Through Hole Diameter", "float", default=6.6),
            FeatureParamMeta("countersink_diameter", "Countersink Top Diameter", "float", default=12.6),
            FeatureParamMeta("countersink_angle_deg", "Countersink Included Angle", "float", unit="deg", default=90.0),
            FeatureParamMeta("center_x", "Center X", "float", required=False, default=0.0, min_value=None),
            FeatureParamMeta("center_y", "Center Y", "float", required=False, default=0.0, min_value=None),
        ),
    ),
    "tapped_hole_callout": FeatureDefinition(
        feature_id="tapped_hole_callout",
        category="Holes & Cutting",
        display_name="Tapped Hole (Pilot Bore + Thread Callout)",
        operation_role="feature",
        dependency_stage=30,
        description="Models accurate tap-drill pilot bore cylinder with ISO M-thread metadata callout.",
        honest_capability_note="Models tap-drill pilot cylinder (nominal - pitch) cleanly; full helical cut threads are NOT physically swept for B-Rep speed.",
        params=(
            FeatureParamMeta("thread_nominal_mm", "Nominal Thread Size (M)", "float", default=8.0),
            FeatureParamMeta("thread_pitch_mm", "Pitch", "float", required=False, default=1.25),
            FeatureParamMeta("depth", "Thread Depth (0 for through)", "float", required=False, default=0.0, min_value=0.0),
        ),
    ),
    "circular_pocket": FeatureDefinition(
        feature_id="circular_pocket",
        category="Holes & Cutting",
        display_name="Circular Pocket",
        operation_role="feature",
        dependency_stage=30,
        description="Flat-bottomed circular blind recess cut from top face.",
        params=(
            FeatureParamMeta("diameter", "Pocket Diameter", "float", default=20.0),
            FeatureParamMeta("depth", "Pocket Depth", "float", default=5.0),
            FeatureParamMeta("center_x", "Center X", "float", required=False, default=0.0, min_value=None),
            FeatureParamMeta("center_y", "Center Y", "float", required=False, default=0.0, min_value=None),
        ),
    ),
    "rectangular_pocket": FeatureDefinition(
        feature_id="rectangular_pocket",
        category="Holes & Cutting",
        display_name="Rectangular Pocket",
        operation_role="feature",
        dependency_stage=30,
        description="Flat-bottomed rectangular blind pocket cut into the top face.",
        params=(
            FeatureParamMeta("length", "Pocket Length (X)", "float", default=20.0),
            FeatureParamMeta("width", "Pocket Width (Y)", "float", default=10.0),
            FeatureParamMeta("depth", "Pocket Depth", "float", default=4.0),
            FeatureParamMeta("center_x", "Center X", "float", required=False, default=0.0, min_value=None),
            FeatureParamMeta("center_y", "Center Y", "float", required=False, default=0.0, min_value=None),
        ),
    ),
    "slot": FeatureDefinition(
        feature_id="slot",
        category="Holes & Cutting",
        display_name="Slot (Stadium Cutout)",
        operation_role="feature",
        dependency_stage=30,
        description="Through or blind rounded-end slot.",
        params=(
            FeatureParamMeta("length", "Overall Slot Length", "float", default=30.0),
            FeatureParamMeta("width", "Slot Width", "float", default=8.0),
            FeatureParamMeta("depth", "Depth (0 for through)", "float", required=False, default=0.0, min_value=0.0),
        ),
    ),
    "keyway": FeatureDefinition(
        feature_id="keyway",
        category="Holes & Cutting",
        display_name="Keyway Slot",
        operation_role="feature",
        dependency_stage=30,
        description="Rectangular DIN-style keyway recess cut into shaft/hub boundary.",
        params=(
            FeatureParamMeta("keyway_width", "Keyway Width", "float", default=6.0),
            FeatureParamMeta("keyway_depth", "Keyway Depth", "float", default=3.5),
            FeatureParamMeta("keyway_length", "Keyway Length", "float", default=25.0),
        ),
    ),
    "internal_cavity": FeatureDefinition(
        feature_id="internal_cavity",
        category="Holes & Cutting",
        display_name="Internal Cavity",
        operation_role="feature",
        dependency_stage=25,
        description="Subtracted rectangular inner void preserving specified wall thickness.",
        params=(
            FeatureParamMeta("wall_thickness", "Minimum Wall Thickness", "float", default=4.0),
        ),
    ),
    # ---------------- C. Edge & Face Operations ----------------
    "fillet": FeatureDefinition(
        feature_id="fillet",
        category="Edge & Face Operations",
        display_name="Edge Fillet",
        operation_role="feature",
        dependency_stage=50,
        description="Applies constant-radius tangent blend to all, top, bottom, vertical, or end edges.",
        params=(
            FeatureParamMeta("radius", "Fillet Radius", "float", default=2.0),
            FeatureParamMeta("edge_scope", "Edge Target", "choice", unit="", required=False, default="all", choices=("all", "top", "bottom", "vertical", "ends")),
        ),
    ),
    "face_fillet": FeatureDefinition(
        feature_id="face_fillet",
        category="Edge & Face Operations",
        display_name="Face Perimeter Fillet",
        operation_role="feature",
        dependency_stage=50,
        description="Fillets all boundary edges belonging to the selected top or bottom face.",
        params=(
            FeatureParamMeta("radius", "Fillet Radius", "float", default=2.0),
            FeatureParamMeta("face_scope", "Face Scope", "choice", unit="", required=False, default="top", choices=("top", "bottom")),
        ),
    ),
    "chamfer": FeatureDefinition(
        feature_id="chamfer",
        category="Edge & Face Operations",
        display_name="Chamfer",
        operation_role="feature",
        dependency_stage=50,
        description="Applies 45-degree bevel chamfer to selected edges.",
        params=(
            FeatureParamMeta("size", "Chamfer Size", "float", default=1.5),
            FeatureParamMeta("edge_scope", "Edge Target", "choice", unit="", required=False, default="top", choices=("all", "top", "bottom", "vertical", "ends")),
        ),
    ),
    "shell": FeatureDefinition(
        feature_id="shell",
        category="Edge & Face Operations",
        display_name="Shell (Hollow Thin-Wall)",
        operation_role="feature",
        dependency_stage=20,
        description="Hollows solid inward to specified wall thickness, removing top or bottom face.",
        params=(
            FeatureParamMeta("wall_thickness", "Wall Thickness", "float", default=3.0),
            FeatureParamMeta("face_scope", "Open Face", "choice", unit="", required=False, default="top", choices=("top", "bottom")),
        ),
    ),
    # ---------------- D. Advanced Operations ----------------
    "linear_hole_pattern": FeatureDefinition(
        feature_id="linear_hole_pattern",
        category="Advanced Operations",
        display_name="Linear Hole Pattern",
        operation_role="feature",
        dependency_stage=40,
        description="1D or 2D grid array of cylindrical holes.",
        params=(
            FeatureParamMeta("diameter", "Hole Diameter", "float", default=6.0),
            FeatureParamMeta("count_x", "Count X", "int", unit="", default=2, min_value=1),
            FeatureParamMeta("count_y", "Count Y", "int", unit="", default=2, min_value=1),
            FeatureParamMeta("spacing_x", "Spacing X", "float", required=False, default=40.0),
            FeatureParamMeta("spacing_y", "Spacing Y", "float", required=False, default=30.0),
        ),
    ),
    "circular_hole_pattern": FeatureDefinition(
        feature_id="circular_hole_pattern",
        category="Advanced Operations",
        display_name="Circular Hole Pattern (PCD)",
        operation_role="feature",
        dependency_stage=40,
        description="Polar bolt-circle hole array around a pitch circle diameter.",
        params=(
            FeatureParamMeta("diameter", "Hole Diameter", "float", default=8.0),
            FeatureParamMeta("count", "Hole Count", "int", unit="", default=6, min_value=1),
            FeatureParamMeta("pcd", "Pitch Circle Diameter (PCD)", "float", default=60.0),
        ),
    ),
    "mirror": FeatureDefinition(
        feature_id="mirror",
        category="Advanced Operations",
        display_name="Mirror Solid Symmetry",
        operation_role="feature",
        dependency_stage=40,
        description="Mirrors and unions the current solid across YZ, XZ, or XY symmetry plane.",
        params=(
            FeatureParamMeta("mirror_plane", "Symmetry Plane", "choice", unit="", default="YZ", choices=("YZ", "XZ", "XY")),
        ),
    ),
    "loft": FeatureDefinition(
        feature_id="loft",
        category="Advanced Operations",
        display_name="Multi-Section Loft",
        operation_role="primitive",
        dependency_stage=10,
        description="Lofts a smooth transitional solid between rectangular and/or circular cross-sections.",
        params=(
            FeatureParamMeta("bottom_diameter", "Bottom Diameter / Width", "float", default=40.0),
            FeatureParamMeta("top_diameter", "Top Diameter / Width", "float", default=20.0),
            FeatureParamMeta("height", "Loft Height", "float", default=50.0),
        ),
    ),
    "sweep": FeatureDefinition(
        feature_id="sweep",
        category="Advanced Operations",
        display_name="Swept Pipe / Profile",
        operation_role="primitive",
        dependency_stage=10,
        description="Sweeps a circular cross-section along an L/bend centerline path.",
        params=(
            FeatureParamMeta("diameter", "Cross-Section Diameter", "float", default=12.0),
            FeatureParamMeta("length", "Horizontal Leg Length", "float", default=50.0),
            FeatureParamMeta("height", "Vertical Rise Height", "float", default=40.0),
        ),
    ),
    "rib": FeatureDefinition(
        feature_id="rib",
        category="Advanced Operations",
        display_name="Structural Stiffening Rib",
        operation_role="feature",
        dependency_stage=20,
        description="Unions a vertical stiffening web rib onto the existing solid.",
        params=(
            FeatureParamMeta("length", "Rib Length", "float", default=40.0),
            FeatureParamMeta("width", "Rib Thickness", "float", default=5.0),
            FeatureParamMeta("height", "Rib Height", "float", default=15.0),
        ),
    ),
    "groove": FeatureDefinition(
        feature_id="groove",
        category="Advanced Operations",
        display_name="Annular O-Ring / Retaining Groove",
        operation_role="feature",
        dependency_stage=30,
        description="Cuts a concentric circular face groove into top face or cylindrical OD.",
        params=(
            FeatureParamMeta("diameter", "Groove Mean Diameter", "float", default=35.0),
            FeatureParamMeta("width", "Groove Radial Width", "float", default=3.0),
            FeatureParamMeta("depth", "Groove Depth", "float", default=2.0),
        ),
    ),
    # ---------------- E. Mechanical Components (Simplified) ----------------
    "nut": FeatureDefinition(
        feature_id="nut",
        category="Mechanical Components (Simplified)",
        display_name="Hex Nut (Simplified)",
        operation_role="primitive",
        dependency_stage=10,
        description="Hexagonal prism nut body with central bore chamfer.",
        honest_capability_note="Simplified envelope + smooth bore (threads are cosmetic/non-helical; not ISO certified).",
        params=(
            FeatureParamMeta("across_flats", "Width Across Flats", "float", default=19.0),
            FeatureParamMeta("bore_diameter", "Nominal Bore Diameter", "float", default=12.0),
            FeatureParamMeta("height", "Nut Thickness", "float", default=10.0),
        ),
    ),
    "bolt": FeatureDefinition(
        feature_id="bolt",
        category="Mechanical Components (Simplified)",
        display_name="Hex Bolt (Simplified)",
        operation_role="primitive",
        dependency_stage=10,
        description="Hexagonal head united with cylindrical shank.",
        honest_capability_note="Simplified smooth shank envelope; external helical screw threads omitted.",
        params=(
            FeatureParamMeta("across_flats", "Head Across Flats", "float", default=17.0),
            FeatureParamMeta("head_height", "Head Height", "float", default=6.4),
            FeatureParamMeta("shank_diameter", "Shank Diameter", "float", default=10.0),
            FeatureParamMeta("shank_length", "Shank Length", "float", default=40.0),
        ),
    ),
    "washer": FeatureDefinition(
        feature_id="washer",
        category="Mechanical Components (Simplified)",
        display_name="Flat Washer",
        operation_role="primitive",
        dependency_stage=10,
        description="Annular flat bearing washer.",
        honest_capability_note="Exact annular cylinder geometry; surface hardness/flatness tolerances not represented.",
        params=(
            FeatureParamMeta("outer_diameter", "Outer Diameter", "float", default=24.0),
            FeatureParamMeta("inner_diameter", "Inner Bore Diameter", "float", default=10.5),
            FeatureParamMeta("height", "Thickness", "float", default=2.5),
        ),
    ),
    "bush": FeatureDefinition(
        feature_id="bush",
        category="Mechanical Components (Simplified)",
        display_name="Flanged Bushing / Sleeve",
        operation_role="primitive",
        dependency_stage=10,
        description="Cylindrical sleeve with flanged collar and precision bore.",
        honest_capability_note="Simplified geometric sleeve without H7/g6 tolerance/oil-groove metallurgy specs.",
        params=(
            FeatureParamMeta("outer_diameter", "Sleeve Outer Diameter", "float", default=28.0),
            FeatureParamMeta("inner_diameter", "Bore Diameter", "float", default=16.0),
            FeatureParamMeta("height", "Total Length", "float", default=30.0),
        ),
    ),
    "spacer": FeatureDefinition(
        feature_id="spacer",
        category="Mechanical Components (Simplified)",
        display_name="Standoff Spacer",
        operation_role="primitive",
        dependency_stage=10,
        description="Precision hollow cylindrical standoff spacer.",
        params=(
            FeatureParamMeta("outer_diameter", "Outer Diameter", "float", default=16.0),
            FeatureParamMeta("inner_diameter", "Through Bore Diameter", "float", default=6.5),
            FeatureParamMeta("height", "Spacer Length", "float", default=20.0),
        ),
    ),
    "bearing_simplified": FeatureDefinition(
        feature_id="bearing_simplified",
        category="Mechanical Components (Simplified)",
        display_name="Rolling Bearing (Simplified Envelope)",
        operation_role="primitive",
        dependency_stage=10,
        description="Outer race, inner race, and recessed shield channel envelope for packaging clearance.",
        honest_capability_note="Simplified geometric clearance envelope ONLY (no rolling element load/ABEC rating).",
        params=(
            FeatureParamMeta("outer_diameter", "Outer Diameter (OD)", "float", default=52.0),
            FeatureParamMeta("inner_diameter", "Bore Diameter (ID)", "float", default=25.0),
            FeatureParamMeta("height", "Width (B)", "float", default=15.0),
        ),
    ),
    "pulley": FeatureDefinition(
        feature_id="pulley",
        category="Mechanical Components (Simplified)",
        display_name="V-Belt / Grooved Pulley (Simplified)",
        operation_role="primitive",
        dependency_stage=10,
        description="Flanged rim pulley with perimeter belt groove and central bore.",
        honest_capability_note="Simplified V/flat groove profile; not ANSI/ISO dynamic balance certified.",
        params=(
            FeatureParamMeta("outer_diameter", "Outer Diameter", "float", default=80.0),
            FeatureParamMeta("inner_diameter", "Shaft Bore Diameter", "float", default=20.0),
            FeatureParamMeta("height", "Pulley Width", "float", default=24.0),
            FeatureParamMeta("groove_depth", "Groove Depth", "float", required=False, default=6.0),
        ),
    ),
    "gear_simplified": FeatureDefinition(
        feature_id="gear_simplified",
        category="Mechanical Components (Simplified)",
        display_name="Spur Gear (Simplified Trapezoidal Teeth)",
        operation_role="primitive",
        dependency_stage=10,
        description="Parametric spur gear blank with N radially extruded trapezoidal teeth and shaft bore.",
        honest_capability_note="Simplified trapezoidal tooth geometry for visualization/3D printing only — NOT true involute DIN/AGMA gear mesh.",
        params=(
            FeatureParamMeta("module", "Module (m)", "float", default=2.5),
            FeatureParamMeta("teeth_count", "Number of Teeth (Z)", "int", unit="", default=18, min_value=6),
            FeatureParamMeta("height", "Face Width", "float", default=12.0),
            FeatureParamMeta("inner_diameter", "Bore Diameter", "float", default=10.0),
        ),
    ),
    "coupling": FeatureDefinition(
        feature_id="coupling",
        category="Mechanical Components (Simplified)",
        display_name="Rigid Shaft Coupling (Simplified)",
        operation_role="primitive",
        dependency_stage=10,
        description="Flanged two-hub rigid shaft coupling envelope with bore and collar.",
        honest_capability_note="Simplified solid envelope without split clamp key hardware.",
        params=(
            FeatureParamMeta("outer_diameter", "Flange Outer Diameter", "float", default=50.0),
            FeatureParamMeta("inner_diameter", "Shaft Bore Diameter", "float", default=16.0),
            FeatureParamMeta("height", "Coupling Length", "float", default=44.0),
        ),
    ),
    "housing": FeatureDefinition(
        feature_id="housing",
        category="Mechanical Components (Simplified)",
        display_name="Cylindrical Bearing Housing (Simplified)",
        operation_role="primitive",
        dependency_stage=10,
        description="Flanged cylindrical housing body with stepped central bore.",
        params=(
            FeatureParamMeta("outer_diameter", "Housing Barrel OD", "float", default=70.0),
            FeatureParamMeta("inner_diameter", "Bearing Seat Bore", "float", default=42.0),
            FeatureParamMeta("height", "Housing Height", "float", default=35.0),
        ),
    ),
    "enclosure": FeatureDefinition(
        feature_id="enclosure",
        category="Mechanical Components (Simplified)",
        display_name="Thin-Wall Rectangular Enclosure Box",
        operation_role="primitive",
        dependency_stage=10,
        description="Hollow open-top electronics/mechanical enclosure box with uniform wall thickness.",
        params=(
            FeatureParamMeta("length", "Outer Length (X)", "float", default=100.0),
            FeatureParamMeta("width", "Outer Width (Y)", "float", default=70.0),
            FeatureParamMeta("height", "Outer Height (Z)", "float", default=40.0),
            FeatureParamMeta("wall_thickness", "Wall Thickness", "float", default=3.0),
        ),
    ),
}


def list_feature_definitions(category: Optional[str] = None) -> List[FeatureDefinition]:
    defs = list(FEATURE_REGISTRY.values())
    if category:
        defs = [d for d in defs if d.category == category]
    return defs


def get_feature_definition(feature_id: str) -> Optional[FeatureDefinition]:
    return FEATURE_REGISTRY.get(feature_id)


def list_feature_categories() -> List[str]:
    seen: List[str] = []
    for d in FEATURE_REGISTRY.values():
        if d.category not in seen:
            seen.append(d.category)
    return seen


def get_dependency_stage(kind: str) -> int:
    # Aliases mapped cleanly
    alias = {
        "pocket": "rectangular_pocket",
        "circular_cutout": "through_hole",
    }.get(kind, kind)
    defn = FEATURE_REGISTRY.get(alias)
    if defn is not None:
        return defn.dependency_stage
    if kind in ("fillet", "face_fillet", "chamfer"):
        return 50
    if "pattern" in kind or kind == "mirror":
        return 40
    if kind in ("shell", "rib", "internal_cavity"):
        return 20
    return 30


def plan_feature_execution_order(
    features: List[CADFeatureSpec], reorder_by_stage: bool = False
) -> Tuple[List[CADFeatureSpec], List[str]]:
    """Build parametric feature-tree execution plan and dependency explanation.

    By default preserves exact parametric timeline order (like SolidWorks / Fusion 360
    history replay) so earlier outer-body fillets are NOT accidentally pushed inside
    later narrow pockets/slots. Set `reorder_by_stage=True` when canonicalizing an
    unordered batch of features.
    """
    if reorder_by_stage:
        indexed = list(enumerate(features))
        indexed.sort(key=lambda item: (get_dependency_stage(item[1].kind), item[0]))
        ordered = [item[1] for item in indexed]
    else:
        ordered = list(features)
    notes: List[str] = []
    for idx, f in enumerate(ordered, 1):
        if not f.enabled:
            continue
        stage = get_dependency_stage(f.kind)
        stage_lbl = DEPENDENCY_STAGE_NAMES.get(stage, f"Stage {stage}")
        notes.append(f"#{idx} [{stage_lbl}] {f.label or f.kind} ({f.feature_id})")
    return ordered, notes


def build_primitive_spec_from_registry(kind: str, values: Dict[str, Any], primitive_id: str = "base_body") -> SolidPrimitiveSpec:
    """Validate and construct a SolidPrimitiveSpec from registry metadata & user values."""
    defn = FEATURE_REGISTRY.get(kind)
    if defn is None or defn.operation_role != "primitive":
        raise ValueError(f"'{kind}' is not a registered primitive/component type.")

    kwargs: Dict[str, Any] = {
        "primitive_id": primitive_id,
        "kind": kind,
        "operation": values.get("operation", "union"),
        "anchor": values.get("anchor", "z_bottom"),
        "axis": values.get("axis", "Z"),
    }
    for pm in defn.params:
        val = values.get(pm.name, pm.default)
        if pm.required and val is None:
            raise ValueError(f"Missing required parameter '{pm.label}' for {defn.display_name}.")
        if val is not None and pm.min_value is not None and isinstance(val, (int, float)):
            if float(val) < pm.min_value:
                raise ValueError(f"{pm.label} must be >= {pm.min_value:g} {pm.unit}".strip())
        if pm.name in SolidPrimitiveSpec.model_fields:
            kwargs[pm.name] = val

    # For cube, ensure width/height track length cleanly
    if kind == "cube":
        side = float(kwargs["length"])
        kwargs["width"] = side
        kwargs["height"] = side
        kwargs["label"] = f"Cube {side:g} × {side:g} × {side:g} mm"

    return SolidPrimitiveSpec(**kwargs)


def build_feature_spec_from_registry(kind: str, values: Dict[str, Any], feature_id: str) -> CADFeatureSpec:
    """Validate and construct a CADFeatureSpec from registry metadata & user values."""
    defn = FEATURE_REGISTRY.get(kind)
    if defn is None or defn.operation_role != "feature":
        raise ValueError(f"'{kind}' is not a registered modification feature.")

    kwargs: Dict[str, Any] = {"feature_id": feature_id, "kind": kind}
    cx = float(values.get("center_x", 0.0) or 0.0)
    cy = float(values.get("center_y", 0.0) or 0.0)
    kwargs["center"] = [cx, cy]

    for pm in defn.params:
        if pm.name in ("center_x", "center_y"):
            continue
        val = values.get(pm.name, pm.default)
        if pm.required and val is None:
            raise ValueError(f"Missing required parameter '{pm.label}' for {defn.display_name}.")
        if val is not None and pm.min_value is not None and isinstance(val, (int, float)):
            if float(val) < pm.min_value:
                raise ValueError(f"{pm.label} must be >= {pm.min_value:g} {pm.unit}".strip())
        if pm.name in CADFeatureSpec.model_fields:
            kwargs[pm.name] = val

    return CADFeatureSpec(**kwargs)


def make_custom_spec_with_primitive(kind: str, values: Dict[str, Any], part_name: Optional[str] = None) -> CustomCADSpec:
    """Create a complete CustomCADSpec wrapping a single registry primitive or mechanical component."""
    defn = get_feature_definition(kind)
    if defn is None:
        raise ValueError(f"Unknown registry kind: {kind}")
    prim = build_primitive_spec_from_registry(kind, values, primitive_id="primary_body")
    is_simple = defn.category == "Mechanical Components (Simplified)"
    return CustomCADSpec(
        part_name=part_name or defn.display_name,
        description=defn.description,
        primitives=[prim],
        features=[],
        feature_dependencies=[f"[Base] {defn.display_name}"],
        is_simplified_component=is_simple,
        standards_note=defn.honest_capability_note if is_simple else "",
    )
