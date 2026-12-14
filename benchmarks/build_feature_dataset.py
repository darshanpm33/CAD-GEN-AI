"""Generate deterministic 105-case compositional CAD feature benchmark & Phase 10 prompt dataset."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parent


def build_feature_benchmark_cases() -> List[Dict[str, Any]]:
    cases: List[Dict[str, Any]] = []
    idx = 1

    def add(category: str, kind: str, spec_or_prompt: Dict[str, Any], expect_valid: bool = True, expected_bbox: Dict[str, float] | None = None, verify_export: bool = False) -> None:
        nonlocal idx
        cases.append(
            {
                "id": f"FEAT_{idx:03d}",
                "category": category,
                "kind": kind,
                "mode": spec_or_prompt.get("mode", "registry"),
                "payload": spec_or_prompt,
                "expect_valid": expect_valid,
                "expected_bbox": expected_bbox,
                "verify_export": verify_export,
            }
        )
        idx += 1

    # 1. Cubes & Boxes (12 cases)
    for s in (10.0, 20.0, 30.0, 45.0, 60.0):
        add("basic_primitives", "cube", {"mode": "registry", "primitive": "cube", "params": {"length": s}}, True, {"dx": s, "dy": s, "dz": s}, verify_export=(s == 30.0))
    for l, w, h in ((50, 30, 10), (80, 40, 20), (120, 90, 15), (40, 40, 60), (25, 15, 8)):
        add("basic_primitives", "box", {"mode": "registry", "primitive": "box", "params": {"length": l, "width": w, "height": h}}, True, {"dx": float(l), "dy": float(w), "dz": float(h)})
    add("invalid_gate", "cube_zero", {"mode": "registry", "primitive": "cube", "params": {"length": 0.0}}, False)
    add("invalid_gate", "box_neg", {"mode": "registry", "primitive": "box", "params": {"length": -20.0, "width": 10.0, "height": 5.0}}, False)

    # 2. Cylinders, Cones, Spheres, Prisms, Revolve, Loft, Sweep (18 cases)
    for d, h in ((20, 40), (35, 70), (50, 100)):
        add("basic_primitives", "cylinder", {"mode": "registry", "primitive": "cylinder", "params": {"diameter": d, "height": h}}, True, {"dx": float(d), "dy": float(d), "dz": float(h)}, verify_export=(d == 20))
    for db, dt, h in ((40, 0, 50), (60, 20, 45), (30, 10, 35)):
        add("basic_primitives", "cone", {"mode": "registry", "primitive": "cone", "params": {"bottom_diameter": db, "top_diameter": dt, "height": h}}, True, {"dx": float(db), "dy": float(db), "dz": float(h)})
    for d in (20, 36, 50):
        add("basic_primitives", "sphere", {"mode": "registry", "primitive": "sphere", "params": {"diameter": d}}, True, {"dx": float(d), "dy": float(d), "dz": float(d)})
    for af, h in ((19, 12), (30, 25), (46, 30)):
        add("basic_primitives", "hexagonal_prism", {"mode": "registry", "primitive": "hexagonal_prism", "params": {"across_flats": af, "height": h}}, True)
    add("basic_primitives", "triangular_prism", {"mode": "registry", "primitive": "triangular_prism", "params": {"length": 40, "width": 35, "height": 20}}, True)
    add("basic_primitives", "extruded_polygon", {"mode": "registry", "primitive": "extruded_polygon", "params": {"sides": 8, "diameter": 50, "height": 18}}, True)
    add("advanced_ops", "revolved_profile", {"mode": "registry", "primitive": "revolved_profile", "params": {"outer_diameter": 60, "inner_diameter": 20, "height": 35, "revolve_angle_deg": 360}}, True)
    add("advanced_ops", "loft", {"mode": "registry", "primitive": "loft", "params": {"bottom_diameter": 50, "top_diameter": 25, "height": 45}}, True)
    add("advanced_ops", "sweep", {"mode": "registry", "primitive": "sweep", "params": {"diameter": 10, "length": 40, "height": 30}}, True)
    add("invalid_gate", "sphere_neg", {"mode": "registry", "primitive": "sphere", "params": {"diameter": -10}}, False)

    # 3. Mechanical Components — Simplified (16 cases)
    for af, bore, h in ((17, 10, 8), (19, 12, 10), (24, 16, 13)):
        add("mechanical_components", "nut", {"mode": "registry", "primitive": "nut", "params": {"across_flats": af, "bore_diameter": bore, "height": h}}, True, verify_export=(af == 19))
    add("mechanical_components", "bolt", {"mode": "registry", "primitive": "bolt", "params": {"across_flats": 17, "head_height": 6.4, "shank_diameter": 10, "shank_length": 45}}, True)
    add("mechanical_components", "washer", {"mode": "registry", "primitive": "washer", "params": {"outer_diameter": 24, "inner_diameter": 10.5, "height": 2.5}}, True)
    add("mechanical_components", "bush", {"mode": "registry", "primitive": "bush", "params": {"outer_diameter": 28, "inner_diameter": 16, "height": 30}}, True)
    add("mechanical_components", "spacer", {"mode": "registry", "primitive": "spacer", "params": {"outer_diameter": 16, "inner_diameter": 6.5, "height": 22}}, True)
    add("mechanical_components", "bearing_simplified", {"mode": "registry", "primitive": "bearing_simplified", "params": {"outer_diameter": 52, "inner_diameter": 25, "height": 15}}, True)
    add("mechanical_components", "pulley", {"mode": "registry", "primitive": "pulley", "params": {"outer_diameter": 80, "inner_diameter": 20, "height": 24, "groove_depth": 6}}, True)
    for mod, z in ((2.0, 16), (2.5, 20)):
        add("mechanical_components", "gear_simplified", {"mode": "registry", "primitive": "gear_simplified", "params": {"module": mod, "teeth_count": z, "height": 12, "inner_diameter": 10}}, True, verify_export=(z == 16))
    add("mechanical_components", "coupling", {"mode": "registry", "primitive": "coupling", "params": {"outer_diameter": 54, "inner_diameter": 16, "height": 42}}, True)
    add("mechanical_components", "housing", {"mode": "registry", "primitive": "housing", "params": {"outer_diameter": 72, "inner_diameter": 42, "height": 36}}, True)
    for wt in (2.0, 3.0, 4.0):
        add("mechanical_components", "enclosure", {"mode": "registry", "primitive": "enclosure", "params": {"length": 110, "width": 75, "height": 40, "wall_thickness": wt}}, True)
    add("invalid_gate", "enclosure_thick_wall", {"mode": "registry", "primitive": "enclosure", "params": {"length": 20, "width": 20, "height": 10, "wall_thickness": 10}}, False)

    # 4. Holes, Cutting, Keyways & Pockets on Box / Cylinder (25 cases)
    hole_features = [
        ("through_hole", {"diameter": 6.0}, True),
        ("through_hole", {"diameter": 14.0}, True),
        ("blind_hole", {"diameter": 8.0, "depth": 10.0}, True),
        ("blind_hole", {"diameter": 10.0, "depth": 50.0}, False),
        ("counterbore_hole", {"diameter": 6.6, "counterbore_diameter": 11.0, "counterbore_depth": 6.5}, True),
        ("countersink_hole", {"diameter": 6.6, "countersink_diameter": 12.6, "countersink_angle_deg": 90.0}, True),
        ("tapped_hole_callout", {"thread_nominal_mm": 8.0, "thread_pitch_mm": 1.25}, True),
        ("tapped_hole_callout", {"thread_nominal_mm": 10.0, "thread_pitch_mm": 1.5, "depth": 12.0}, True),
        ("circular_pocket", {"diameter": 24.0, "depth": 5.0}, True),
        ("rectangular_pocket", {"length": 20.0, "width": 12.0, "depth": 5.0}, True),
        ("rectangular_pocket", {"length": 10.0, "width": 5.0, "depth": 4.0}, True),
        ("slot", {"length": 30.0, "width": 8.0, "depth": 0.0}, True),
        ("slot", {"length": 26.0, "width": 7.0, "depth": 6.0}, True),
        ("linear_hole_pattern", {"diameter": 6.0, "count_x": 2, "count_y": 2, "spacing_x": 40.0, "spacing_y": 30.0}, True),
        ("linear_hole_pattern", {"diameter": 5.0, "count_x": 3, "count_y": 2, "spacing_x": 20.0, "spacing_y": 25.0}, True),
        ("circular_hole_pattern", {"diameter": 6.0, "count": 4, "pcd": 38.0}, True),
        ("circular_hole_pattern", {"diameter": 5.0, "count": 6, "pcd": 44.0}, True),
        ("internal_cavity", {"wall_thickness": 4.0}, True),
        ("internal_cavity", {"wall_thickness": 20.0}, False),
    ]
    for fkind, fparams, exp in hole_features:
        add("holes_and_cuts", fkind, {"mode": "base_plus_feature", "base": {"kind": "box", "params": {"length": 80, "width": 60, "height": 25}}, "feature": fkind, "params": fparams}, exp)

    for kw, kd, kl in ((6.0, 3.5, 25.0), (8.0, 4.0, 30.0)):
        add("holes_and_cuts", "keyway", {"mode": "base_plus_feature", "base": {"kind": "cylinder", "params": {"diameter": 32, "height": 60}}, "feature": "keyway", "params": {"keyway_width": kw, "keyway_depth": kd, "keyway_length": kl}}, True)
    for gd, gw, gdep in ((36.0, 3.0, 2.0), (42.0, 4.0, 2.5)):
        add("advanced_ops", "groove", {"mode": "base_plus_feature", "base": {"kind": "cylinder", "params": {"diameter": 60, "height": 20}}, "feature": "groove", "params": {"diameter": gd, "width": gw, "depth": gdep}}, True)
    add("advanced_ops", "rib", {"mode": "base_plus_feature", "base": {"kind": "box", "params": {"length": 80, "width": 60, "height": 12}}, "feature": "rib", "params": {"length": 50, "width": 6, "height": 15}}, True)
    add("advanced_ops", "shell", {"mode": "base_plus_feature", "base": {"kind": "box", "params": {"length": 60, "width": 50, "height": 30}}, "feature": "shell", "params": {"wall_thickness": 3.0, "face_scope": "top"}}, True)

    # 5. Edge & Face Operations + Impossible Geometry Rejections (12 cases)
    for scope, r in (("all", 2.0), ("all", 3.0), ("top", 2.5), ("bottom", 2.0), ("vertical", 4.0), ("ends", 2.0)):
        add("edge_face_ops", f"fillet_{scope}", {"mode": "base_plus_feature", "base": {"kind": "cube", "params": {"length": 30}}, "feature": "fillet", "params": {"radius": r, "edge_scope": scope}}, True)
    add("edge_face_ops", "face_fillet", {"mode": "base_plus_feature", "base": {"kind": "box", "params": {"length": 50, "width": 40, "height": 20}}, "feature": "face_fillet", "params": {"radius": 2.0, "face_scope": "top"}}, True)
    for scope, sz in (("all", 1.5), ("top", 2.0), ("vertical", 3.0)):
        add("edge_face_ops", f"chamfer_{scope}", {"mode": "base_plus_feature", "base": {"kind": "cube", "params": {"length": 30}}, "feature": "chamfer", "params": {"size": sz, "edge_scope": scope}}, True)
    add("invalid_gate", "impossible_fillet", {"mode": "base_plus_feature", "base": {"kind": "cube", "params": {"length": 30}}, "feature": "fillet", "params": {"radius": 18.0, "edge_scope": "all"}}, False)
    add("invalid_gate", "impossible_chamfer", {"mode": "base_plus_feature", "base": {"kind": "cube", "params": {"length": 20}}, "feature": "chamfer", "params": {"size": 12.0, "edge_scope": "all"}}, False)

    # 6. Boolean Union / Cut / Intersect (6 cases)
    for op in ("union", "cut", "intersect"):
        add(
            "boolean_ops",
            f"bool_{op}",
            {
                "mode": "boolean_pair",
                "operation": op,
                "first": {"primitive_id": "b1", "kind": "box", "operation": "union", "length": 40, "width": 40, "height": 30},
                "second": {"primitive_id": "c1", "kind": "cylinder", "operation": op, "diameter": 25, "height": 40, "center": [10, 0, -5]},
            },
            True,
        )
    add(
        "boolean_ops",
        "bool_mirror",
        {"mode": "mirror_test", "length": 30, "width": 20, "height": 15, "offset_x": 20.0, "plane": "YZ"},
        True,
    )
    add(
        "boolean_ops",
        "box_plus_cyl_plus_hole",
        {
            "mode": "composite",
            "primitives": [
                {"primitive_id": "base", "kind": "box", "operation": "union", "length": 80, "width": 60, "height": 12},
                {"primitive_id": "boss", "kind": "cylinder", "operation": "union", "diameter": 36, "height": 20, "center": [0, 0, 12]},
            ],
            "features": [
                {"feature_id": "bore", "kind": "through_hole", "diameter": 14, "center": [0, 0]},
                {"feature_id": "f1", "kind": "fillet", "radius": 2.0, "edge_scope": "vertical"},
            ],
        },
        True,
    )
    add(
        "boolean_ops",
        "bracket_pattern_fillet",
        {
            "mode": "composite",
            "primitives": [{"primitive_id": "plate", "kind": "box", "operation": "union", "length": 100, "width": 70, "height": 10}],
            "features": [
                {"feature_id": "f1", "kind": "fillet", "radius": 5.0, "edge_scope": "vertical"},
                {"feature_id": "h4", "kind": "linear_hole_pattern", "count": 4, "diameter": 6.5, "edge_offset_x": 14.0, "edge_offset_y": 14.0},
            ],
        },
        True,
    )

    # 7. Conversational Natural-Language & Multi-Turn Cases (16 cases -> total 105)
    chat_prompts = [
        ("Create a 30 mm cube.", True, False),
        ("Create a 45 mm cube", True, False),
        ("Create a plate 120 x 80 x 10 mm with four holes of 8 mm diameter", True, False),
        ("Create a cylinder shaft with diameter 30 mm and length 150 mm", True, False),
        ("Create a cone bottom diameter 40 mm top diameter 15 mm height 50 mm", True, False),
        ("Create a sphere diameter 36 mm", True, False),
        ("Create a hexagonal prism 30 mm across flats height 25 mm", True, False),
        ("Create an M12 hex nut across flats 19 mm bore 12 mm height 10 mm", True, False),
        ("Create a spur gear 20 teeth bore 10 mm height 12 mm", True, False),
        ("Create an enclosure box 100 x 70 x 40 mm", True, False),
        ("Create a cube", False, True),  # Must clarify missing dimension
        ("Create an organic turbine blade airfoil NURBS surface", False, True),  # Unsupported rejection
    ]
    for prm, exp_regen, exp_clar in chat_prompts:
        add("nlp_single_turn", "chat_single", {"mode": "chat_single", "prompt": prm, "expect_clarification": exp_clar}, exp_regen)

    # Full 5-step multi-turn conversation sequence recorded as 4 incremental verification steps
    add(
        "conversational_multi_turn",
        "cube_fillet_hole_pocket_resize",
        {
            "mode": "chat_sequence",
            "turns": [
                "Create a 30 mm cube.",
                "Apply a 3 mm fillet to all edges.",
                "Add a 5 mm central through-hole.",
                "Add a 10 x 5 mm rectangular pocket on the top face.",
                "Change the cube height to 40 mm.",
            ],
            "expected_final_bbox": {"dx": 30.0, "dy": 30.0, "dz": 40.0},
        },
        True,
        verify_export=True,
    )
    add(
        "conversational_multi_turn",
        "plate_hole_resize_remove",
        {
            "mode": "chat_sequence",
            "turns": [
                "Create a plate 100 x 80 x 12 mm with 4 holes of 8 mm diameter",
                "Add a 2 mm fillet to vertical edges",
                "Change hole diameter to 10 mm",
                "Change thickness to 16 mm",
            ],
            "expected_final_bbox": {"dx": 100.0, "dy": 80.0, "dz": 16.0},
        },
        True,
    )
    add(
        "conversational_multi_turn",
        "shaft_step_chamfer_undo",
        {
            "mode": "chat_sequence",
            "turns": [
                "Create a cylindrical shaft with 30 mm diameter and 150 mm length.",
                "Change the last 40 mm to 20 mm diameter.",
                "Add a 2 mm chamfer.",
            ],
            "expected_final_bbox": {"dx": 150.0, "dy": 30.0, "dz": 30.0},
        },
        True,
    )
    add(
        "conversational_multi_turn",
        "flange_cutout_pattern",
        {
            "mode": "chat_sequence",
            "turns": [
                "Create a circular flange OD 120 mm, thickness 15 mm, center bore 30 mm, 6 bolt holes of 10 mm on bolt circle diameter 90 mm",
                "Change bolt hole diameter to 12 mm",
            ],
            "expected_final_bbox": {"dx": 120.0, "dy": 120.0, "dz": 15.0},
        },
        True,
    )

    return cases


def build_gemini_prompt_dataset() -> List[Dict[str, Any]]:
    """Curated structured CAD prompt-response examples (Phase 10 dataset)."""
    examples = [
        {
            "id": "TRAIN_01",
            "user_prompt": "Create a 30 mm cube.",
            "target_json": {
                "intent": "new_design",
                "target_mode": "custom_cad",
                "requires_clarification": False,
                "custom_primitives": [{"primitive_id": "cube_1", "kind": "cube", "length": 30.0, "width": 30.0, "height": 30.0}],
                "custom_features": [],
            },
        },
        {
            "id": "TRAIN_02",
            "user_prompt": "Apply a 3 mm fillet to all edges.",
            "active_context": "30 mm cube",
            "target_json": {
                "intent": "modify_design",
                "target_mode": "custom_cad",
                "custom_features_append": [{"feature_id": "fillet_1", "kind": "fillet", "radius": 3.0, "edge_scope": "all"}],
            },
        },
        {
            "id": "TRAIN_03",
            "user_prompt": "Add a 5 mm central through-hole.",
            "active_context": "30 mm filleted cube",
            "target_json": {
                "intent": "modify_design",
                "target_mode": "custom_cad",
                "custom_features_append": [{"feature_id": "through_hole_1", "kind": "through_hole", "diameter": 5.0, "center": [0.0, 0.0]}],
            },
        },
        {
            "id": "TRAIN_04",
            "user_prompt": "Add a 10 x 5 mm rectangular pocket on the top face.",
            "active_context": "30 mm filleted cube with hole",
            "target_json": {
                "intent": "modify_design",
                "target_mode": "custom_cad",
                "custom_features_append": [{"feature_id": "rect_pocket_1", "kind": "rectangular_pocket", "length": 10.0, "width": 5.0, "center": [0.0, 0.0]}],
            },
        },
        {
            "id": "TRAIN_05",
            "user_prompt": "Change the cube height to 40 mm.",
            "active_context": "30 mm cube + fillet + through-hole + pocket",
            "target_json": {
                "intent": "modify_design",
                "target_mode": "custom_cad",
                "primitive_update": {"primitive_id": "cube_1", "kind": "box", "length": 30.0, "width": 30.0, "height": 40.0},
                "preserve_compatible_features": True,
            },
        },
        {
            "id": "TRAIN_06",
            "user_prompt": "Create a cube.",
            "target_json": {
                "intent": "new_design",
                "requires_clarification": True,
                "missing_dimensions": ["cube side length (mm)"],
            },
        },
        {
            "id": "TRAIN_07",
            "user_prompt": "Create an M12 hex nut across flats 19 mm, bore 12 mm, thickness 10 mm.",
            "target_json": {
                "intent": "new_design",
                "target_mode": "custom_cad",
                "is_simplified_component": True,
                "custom_primitives": [{"primitive_id": "nut_1", "kind": "nut", "across_flats": 19.0, "bore_diameter": 12.0, "height": 10.0}],
            },
        },
        {
            "id": "TRAIN_08",
            "user_prompt": "Add a counterbore hole 6.6 mm through, counterbore 11 mm diameter by 6.5 mm deep.",
            "target_json": {
                "intent": "modify_design",
                "target_mode": "custom_cad",
                "custom_features_append": [{"feature_id": "cbore_1", "kind": "counterbore_hole", "diameter": 6.6, "counterbore_diameter": 11.0, "counterbore_depth": 6.5}],
            },
        },
        {
            "id": "TRAIN_09",
            "user_prompt": "Add a 3 mm shell open at the top face.",
            "target_json": {
                "intent": "modify_design",
                "target_mode": "custom_cad",
                "custom_features_append": [{"feature_id": "shell_1", "kind": "shell", "wall_thickness": 3.0, "face_scope": "top"}],
            },
        },
        {
            "id": "TRAIN_10",
            "user_prompt": "Convert dimensions from inches: 2 in x 1.5 in x 0.5 in plate.",
            "target_json": {
                "intent": "new_design",
                "target_mode": "custom_cad",
                "unit_origin": "inch",
                "custom_primitives": [{"primitive_id": "plate_1", "kind": "box", "length": 50.8, "width": 38.1, "height": 12.7}],
            },
        },
    ]
    return examples


if __name__ == "__main__":
    cases = build_feature_benchmark_cases()
    (ROOT / "feature_benchmark_dataset.json").write_text(
        json.dumps({"total_cases": len(cases), "cases": cases}, indent=2),
        encoding="utf-8",
    )
    prompts = build_gemini_prompt_dataset()
    (ROOT / "gemini_prompt_dataset.json").write_text(
        json.dumps({"total_examples": len(prompts), "examples": prompts}, indent=2),
        encoding="utf-8",
    )
    print(f"Wrote {len(cases)} feature benchmark cases and {len(prompts)} prompt dataset examples.")
