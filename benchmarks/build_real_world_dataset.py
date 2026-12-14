"""Build 100-case real-world Module 6 benchmark dataset covering:
- 20 Simple Mechanical Models
- 20 Intermediate Models
- 20 Complex Models (multi-body assemblies, 3-stage shafts, C-channels, multi-cavity housings)
- 20 2D-to-3D Drawings (DXF, PNG w/ ref/scale/2-pt, PDF)
- 10 Multi-View Engineering Drawings
- 10 Ambiguous / Incomplete / Conflict Cases
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent


def build_dataset() -> Dict[str, Any]:
    cases: List[Dict[str, Any]] = []
    cid = 1

    def add(bucket: str, kind: str, spec: Dict[str, Any], expect_valid: bool = True, verify_export: bool = False) -> None:
        nonlocal cid
        cases.append(
            {
                "id": f"RW_{cid:03d}",
                "bucket": bucket,
                "kind": kind,
                "spec": spec,
                "expect_valid": expect_valid,
                "verify_export": verify_export,
            }
        )
        cid += 1

    # 1. Simple Mechanical Models (20)
    simple_prompts = [
        ("shaft", "Create a cylindrical shaft with length 100 mm and diameter 20 mm"),
        ("shaft", "Create a cylindrical shaft diameter 35 mm and length 140 mm"),
        ("rect_plate", "Create a rectangular plate 100 x 60 x 10 mm"),
        ("rect_plate", "Create a rectangular plate length 150 mm width 90 mm thickness 12 mm"),
        ("cube", "Create a 25 mm cube"),
        ("cube", "Create a 40 mm cube"),
        ("cone", "Create a cone bottom diameter 40 mm top diameter 15 mm height 50 mm"),
        ("sphere", "Create a sphere diameter 30 mm"),
        ("sphere", "Create a sphere diameter 48 mm"),
        ("hex_prism", "Create a hexagonal prism 30 mm across flats height 20 mm"),
        ("washer", "Create a washer OD 24 mm ID 10.5 mm thickness 2.5 mm"),
        ("washer", "Create a washer OD 32 mm ID 14 mm thickness 3 mm"),
        ("spacer", "Create a spacer OD 18 mm ID 8 mm length 25 mm"),
        ("spacer", "Create a spacer OD 22 mm ID 10 mm length 35 mm"),
        ("bush", "Create a bushing OD 28 mm bore 16 mm height 30 mm"),
        ("bush", "Create a bushing OD 34 mm bore 20 mm height 40 mm"),
        ("shaft_in", "Create a cylindrical shaft 4 inches long and 1 inch diameter"),
        ("plate_cm", "Create a rectangular plate 12 cm by 8 cm by 1 cm"),
        ("cube_55", "Create a 55 mm cube"),
        ("shaft_rev", "Create a cylindrical shaft radius 15 mm length 90 mm"),
    ]
    for kind, prompt in simple_prompts:
        add("simple_20", kind, {"runner": "chat", "prompt": prompt}, True, verify_export=(kind == "shaft"))

    # 2. Intermediate Mechanical Models (20)
    inter_prompts = [
        ("mount_plate", "Create a mounting plate 120 x 80 x 10 mm with 4 holes of 8 mm diameter edge offset x 15 mm edge offset y 15 mm"),
        ("mount_plate", "Create a mounting plate 160 x 100 x 12 mm with 4 corner holes of 10 mm diameter edge offset x 20 mm edge offset y 20 mm"),
        ("l_bracket", "Create an L-bracket leg a 70 mm leg b 55 mm width 40 mm thickness 8 mm"),
        ("l_bracket_holes", "Create an L-bracket leg a 80 mm leg b 60 mm width 45 mm thickness 10 mm with holes of diameter 8 mm"),
        ("stepped_shaft_2", "Create a stepped shaft stage 1 length 60 mm diameter 30 mm stage 2 length 40 mm diameter 20 mm"),
        ("flange", "Create a circular flange outer diameter 110 mm bore diameter 30 mm thickness 12 mm bolt circle diameter 80 mm with 6 holes diameter 8 mm"),
        ("c_channel", "Create a C-shaped bracket 60 x 80 x 50 mm wall 8 mm"),
        ("c_channel", "Create a C-channel component 80 x 100 x 60 mm wall thickness 10 mm"),
        ("nut_m10", "Create an M10 nut with internal threading"),
        ("nut_m12", "Create an M12 hex nut with internal threading"),
        ("nut_m16", "Create an M16 nut with internal threading"),
        ("bolt_m10", "Create a hex bolt across flats 17 mm head height 6.4 mm shank diameter 10 mm length 40 mm"),
        ("pulley", "Create a pulley OD 80 mm bore 20 mm width 24 mm"),
        ("gear_18", "Create a spur gear 18 teeth bore 10 mm height 12 mm"),
        ("gear_24", "Create a spur gear 24 teeth bore 14 mm height 15 mm"),
        ("bearing", "Create a bearing OD 52 mm bore 25 mm width 15 mm"),
        ("enclosure", "Create an enclosure box 110 x 75 x 40 mm"),
        ("plate_holes_chat", "Create a plate 120 x 80 x 10 mm with four holes of 8 mm diameter"),
        ("housing_single", "Create a rectangular housing 100 x 70 x 45 mm wall 5 mm with 1 internal cavity"),
        ("coupling", "Create a rigid shaft coupling OD 50 mm bore 16 mm length 44 mm"),
    ]
    for idx_i, (kind, pr) in enumerate(inter_prompts):
        if kind in ("bolt_m10", "coupling"):
            add("intermediate_20", kind, {"runner": "registry", "primitive": "bolt" if "bolt" in kind else "coupling", "params": {}}, True)
        else:
            add("intermediate_20", kind, {"runner": "chat", "prompt": pr}, True, verify_export=(idx_i in (0, 8)))

    # 3. Complex Models (20)
    complex_specs: List[Dict[str, Any]] = [
        {
            "runner": "chat_sequence",
            "turns": [
                "Create a 30 mm cube.",
                "Apply a 3 mm fillet to all edges.",
                "Add a 5 mm central through-hole.",
                "Add a 10 x 5 mm rectangular pocket on the top face.",
                "Change the cube height to 40 mm.",
            ],
        },
        {"runner": "chat", "prompt": "Create a stepped shaft diameter 45 mm for 50 mm, diameter 32 mm for 60 mm, and diameter 22 mm for 40 mm"},
        {"runner": "chat", "prompt": "Create a stepped shaft diameter 50 mm for 45 mm, diameter 40 mm for 55 mm, diameter 30 mm for 40 mm, diameter 20 mm for 30 mm"},
        {"runner": "chat", "prompt": "Create a rectangular housing 140 x 90 x 50 mm with wall 5 mm and 2 internal cavities"},
        {"runner": "chat", "prompt": "Create a rectangular housing 180 x 90 x 55 mm with wall 4 mm and 3 internal cavities"},
        {
            "runner": "composite",
            "name": "FlangedBoxSupportAssembly",
            "primitives": [
                {"primitive_id": "base", "kind": "box", "operation": "union", "length": 120, "width": 80, "height": 12},
                {"primitive_id": "collar", "kind": "cylinder", "operation": "union", "diameter": 45, "height": 28, "center": [0, 0, 12]},
                {"primitive_id": "top_ring", "kind": "cylinder", "operation": "union", "diameter": 58, "height": 8, "center": [0, 0, 40]},
            ],
            "features": [
                {"feature_id": "center_bore", "kind": "through_hole", "diameter": 20},
                {"feature_id": "corner_holes", "kind": "linear_hole_pattern", "count": 4, "diameter": 8, "edge_offset_x": 15, "edge_offset_y": 15},
            ],
        },
        {
            "runner": "composite",
            "name": "CChannelBracketWithHolesAndRib",
            "primitives": [
                {"primitive_id": "c1", "kind": "c_channel", "operation": "union", "length": 70, "width": 90, "height": 50, "wall_thickness": 8}
            ],
            "features": [
                {"feature_id": "slot_top", "kind": "slot", "length": 24, "width": 8, "center": [0, 0]},
                {"feature_id": "fil", "kind": "fillet", "radius": 2.0, "edge_scope": "vertical"},
            ],
        },
        {
            "runner": "composite",
            "name": "NestedPocketPlateCounterbore",
            "primitives": [{"primitive_id": "p", "kind": "box", "operation": "union", "length": 110, "width": 80, "height": 25}],
            "features": [
                {"feature_id": "pocket_outer", "kind": "rectangular_pocket", "length": 50, "width": 35, "depth": 5},
                {"feature_id": "cb1", "kind": "counterbore_hole", "diameter": 6.6, "counterbore_diameter": 11, "counterbore_depth": 6.5, "center": [38, 0]},
                {"feature_id": "cb2", "kind": "counterbore_hole", "diameter": 6.6, "counterbore_diameter": 11, "counterbore_depth": 6.5, "center": [-38, 0]},
            ],
        },
        {
            "runner": "composite",
            "name": "CountersunkManifoldBlock",
            "primitives": [{"primitive_id": "blk", "kind": "box", "operation": "union", "length": 90, "width": 70, "height": 30}],
            "features": [
                {"feature_id": "cs1", "kind": "countersink_hole", "diameter": 6.6, "countersink_diameter": 12.6, "center": [-25, 0]},
                {"feature_id": "cs2", "kind": "countersink_hole", "diameter": 6.6, "countersink_diameter": 12.6, "center": [25, 0]},
                {"feature_id": "blind_center", "kind": "blind_hole", "diameter": 14, "depth": 18, "center": [0, 0]},
            ],
        },
        {
            "runner": "composite",
            "name": "ShaftWithKeywayAndGroove",
            "primitives": [{"primitive_id": "sh", "kind": "cylinder", "operation": "union", "diameter": 45, "height": 70}],
            "features": [
                {"feature_id": "kw", "kind": "keyway", "keyway_width": 8, "keyway_depth": 4, "keyway_length": 30},
                {"feature_id": "gr", "kind": "groove", "diameter": 30, "width": 3, "depth": 2},
            ],
        },
        {
            "runner": "composite",
            "name": "MirroredHalfAssembly",
            "primitives": [{"primitive_id": "half", "kind": "box", "operation": "union", "length": 35, "width": 40, "height": 20, "center": [17.5, 0, 0]}],
            "features": [
                {"feature_id": "m_yz", "kind": "mirror", "mirror_plane": "YZ"},
                {"feature_id": "pcd_h", "kind": "circular_hole_pattern", "count": 6, "diameter": 5, "pcd": 26},
            ],
        },
        {
            "runner": "composite",
            "name": "MultiBodyPlatePipeTower",
            "primitives": [
                {"primitive_id": "p", "kind": "box", "operation": "union", "length": 100, "width": 80, "height": 10},
                {"primitive_id": "sw", "kind": "sweep", "operation": "union", "diameter": 12, "length": 30, "height": 35, "center": [-15, 0, 10]},
            ],
            "features": [
                {"feature_id": "h4", "kind": "linear_hole_pattern", "count": 4, "diameter": 6, "edge_offset_x": 12, "edge_offset_y": 12},
            ],
        },
        {
            "runner": "composite",
            "name": "LoftedAdapterFlange",
            "primitives": [
                {"primitive_id": "base", "kind": "cylinder", "operation": "union", "diameter": 90, "height": 10},
                {"primitive_id": "loft1", "kind": "loft", "operation": "union", "bottom_diameter": 60, "top_diameter": 34, "height": 35, "center": [0, 0, 10]},
            ],
            "features": [
                {"feature_id": "bore", "kind": "through_hole", "diameter": 20},
                {"feature_id": "pcd6", "kind": "circular_hole_pattern", "count": 6, "diameter": 8, "pcd": 74},
            ],
        },
        {
            "runner": "composite",
            "name": "ShelledElectronicsEnclosureWithHoles",
            "primitives": [{"primitive_id": "b", "kind": "box", "operation": "union", "length": 110, "width": 75, "height": 38}],
            "features": [
                {"feature_id": "sh", "kind": "shell", "wall_thickness": 3.0, "face_scope": "top"},
                {"feature_id": "mount_side", "kind": "through_hole", "diameter": 8.0, "center": [0, 0]},
            ],
        },
        {
            "runner": "composite",
            "name": "BooleanIntersectedHub",
            "primitives": [
                {"primitive_id": "b", "kind": "box", "operation": "union", "length": 50, "width": 50, "height": 30},
                {"primitive_id": "c", "kind": "cylinder", "operation": "intersect", "diameter": 56, "height": 30},
            ],
            "features": [{"feature_id": "h", "kind": "through_hole", "diameter": 16}],
        },
        {
            "runner": "composite",
            "name": "RibbedStiffenerBase",
            "primitives": [{"primitive_id": "b", "kind": "box", "operation": "union", "length": 100, "width": 60, "height": 12}],
            "features": [
                {"feature_id": "rib1", "kind": "rib", "length": 70, "width": 6, "height": 18},
                {"feature_id": "h2", "kind": "linear_hole_pattern", "count": 2, "diameter": 8, "edge_offset_x": 15, "edge_offset_y": 30},
            ],
        },
        {
            "runner": "composite",
            "name": "MultiPatternGridPlate",
            "primitives": [{"primitive_id": "b", "kind": "box", "operation": "union", "length": 140, "width": 100, "height": 14}],
            "features": [
                {"feature_id": "grid", "kind": "linear_hole_pattern", "diameter": 6, "count_x": 4, "count_y": 3, "spacing_x": 28, "spacing_y": 24},
                {"feature_id": "f_vert", "kind": "fillet", "radius": 6, "edge_scope": "vertical"},
            ],
        },
        {
            "runner": "composite",
            "name": "CompoundRingCutAssembly",
            "primitives": [
                {"primitive_id": "p", "kind": "box", "operation": "union", "length": 90, "width": 90, "height": 18},
                {"primitive_id": "boss", "kind": "cylinder", "operation": "union", "diameter": 54, "height": 14, "center": [0, 0, 18]},
                {"primitive_id": "cut_core", "kind": "cylinder", "operation": "cut", "diameter": 24, "height": 40, "center": [0, 0, -4]},
            ],
            "features": [
                {"feature_id": "cham", "kind": "chamfer", "size": 1.5, "edge_scope": "top"},
            ],
        },
        {
            "runner": "composite",
            "name": "HexFlangeBushingComposite",
            "primitives": [
                {"primitive_id": "hex", "kind": "hexagonal_prism", "operation": "union", "across_flats": 52, "height": 10},
                {"primitive_id": "sleeve", "kind": "cylinder", "operation": "union", "diameter": 32, "height": 26, "center": [0, 0, 10]},
            ],
            "features": [
                {"feature_id": "bore", "kind": "through_hole", "diameter": 18},
            ],
        },
        {
            "runner": "composite",
            "name": "TappedManifoldPlate",
            "primitives": [{"primitive_id": "blk", "kind": "box", "operation": "union", "length": 85, "width": 65, "height": 22}],
            "features": [
                {"feature_id": "m8_1", "kind": "tapped_hole_callout", "thread_nominal_mm": 8.0, "thread_pitch_mm": 1.25, "center": [-20, 0]},
                {"feature_id": "m8_2", "kind": "tapped_hole_callout", "thread_nominal_mm": 8.0, "thread_pitch_mm": 1.25, "center": [20, 0]},
                {"feature_id": "p_mid", "kind": "circular_pocket", "diameter": 22, "depth": 5, "center": [0, 0]},
            ],
        },
    ]
    for idx_c, cs_spec in enumerate(complex_specs):
        add("complex_20", cs_spec.get("name", cs_spec["runner"]), cs_spec, True, verify_export=(idx_c in (0, 1, 3, 5)))

    # 4. 2D-to-3D Drawings (20: DXF, PNG ref/mm_per_px/2-pt, PDF)
    dxf_kinds = [
        ("dxf_rect", "rect", {"calib": "dxf"}),
        ("dxf_rect_in", "rect_inch", {"calib": "dxf"}),
        ("dxf_circle", "circle", {"calib": "dxf"}),
        ("dxf_l_profile", "l_profile", {"calib": "dxf"}),
        ("dxf_c_profile", "c_profile", {"calib": "dxf"}),
        ("dxf_plate_4holes", "plate_holes", {"calib": "dxf"}),
        ("dxf_flange", "flange", {"calib": "dxf"}),
        ("dxf_multi_island", "multi_outer", {"calib": "dxf"}),
        ("dxf_slot_plate", "slot_plate", {"calib": "dxf"}),
        ("dxf_fillet_chamfer", "plate_holes", {"calib": "dxf", "fillet": 2.0}),
    ]
    for k, shape, opts in dxf_kinds:
        add("drawings_2d_20", k, {"runner": "dxf_2d", "shape": shape, "opts": opts}, True, verify_export=(k == "dxf_plate_4holes"))

    png_pdf_kinds = [
        ("png_ref_span_rect", "png_rect", {"ref_mm": 120.0}),
        ("png_ref_span_circle", "png_circle", {"ref_mm": 80.0}),
        ("png_mm_per_px_rect", "png_rect", {"mm_per_px": 0.25}),
        ("png_mm_per_px_plate_holes", "png_plate_holes", {"mm_per_px": 0.3}),
        ("png_two_point_rect", "png_rect", {"two_pt": True, "target_mm": 120.0}),
        ("png_two_point_l_profile", "png_l_profile", {"two_pt": True, "target_mm": 100.0}),
        ("png_auto_annotation_rect", "png_rect", {"auto_annotation_mm": 140.0}),
        ("pdf_vector_rect", "pdf_rect", {"ref_mm": None}),
        ("pdf_vector_plate_holes", "pdf_plate_holes", {"ref_mm": None}),
        ("pdf_raster_ref", "pdf_raster_rect", {"ref_mm": 100.0}),
    ]
    for k, shape, opts in png_pdf_kinds:
        add("drawings_2d_20", k, {"runner": "img_pdf_2d", "shape": shape, "opts": opts}, True, verify_export=(k == "png_two_point_rect"))

    # 5. Multi-View Engineering Drawings (10)
    mv_kinds = [
        ("mv_front_top_plate", "front_top_plate"),
        ("mv_front_top_mounting", "front_top_mounting"),
        ("mv_front_top_flange", "front_top_flange"),
        ("mv_sheet_4view_with_iso", "sheet_4view_iso"),
        ("mv_front_top_step_depth_inferred", "front_top_inferred_t"),
        ("mv_front_top_inch_scaled", "front_top_inch"),
        ("mv_front_top_c_channel", "front_top_c_channel"),
        ("mv_front_top_l_bracket", "front_top_l_bracket"),
        ("mv_sheet_auto_annotated", "sheet_annotated"),
        ("mv_front_top_2hole_plate", "front_top_2holes"),
    ]
    for k, sub in mv_kinds:
        add("multiview_10", k, {"runner": "multiview", "variant": sub}, True)

    # 6. Ambiguous / Incomplete / Conflict Gate (10)
    amb_cases = [
        ("amb_uncalibrated_png", {"runner": "amb_2d_uncalibrated"}),
        ("amb_open_dxf_contour", {"runner": "amb_dxf_open"}),
        ("amb_vague_cube", {"runner": "amb_chat", "prompt": "Create a cube"}),
        ("amb_vague_c_shape", {"runner": "amb_chat", "prompt": "Create a complex C-shaped component."}),
        ("amb_vague_threaded_nut", {"runner": "amb_chat", "prompt": "Create a nut with internal threading."}),
        ("amb_vague_housing", {"runner": "amb_chat", "prompt": "Create a rectangular housing with internal cavities."}),
        ("amb_keyway_incomplete", {"runner": "amb_chat", "prompt": "Create a cylindrical shaft 100 mm length 20 mm diameter with a 5 mm keyway"}),
        ("amb_organic_unsupported", {"runner": "amb_chat", "prompt": "Create an organic sculpted human face NURBS surface"}),
        ("conflict_blind_hole_eq_height", {"runner": "conflict_chat", "setup": "Create a 25 mm cube", "bad": "Add a blind hole diameter 8 mm depth 25 mm"}),
        ("conflict_impossible_fillet", {"runner": "conflict_chat", "setup": "Create a 30 mm cube", "bad": "Apply a 20 mm fillet to all edges"}),
    ]
    for k, sp in amb_cases:
        add("ambiguous_10", k, sp, expect_valid=False)

    return {"total_cases": len(cases), "cases": cases}


if __name__ == "__main__":
    data = build_dataset()
    out = ROOT / "real_world_benchmark_dataset.json"
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Generated {data['total_cases']} real-world benchmark cases in {out.name}")
