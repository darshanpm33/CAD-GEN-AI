"""Generate the 120-case deterministic engineering benchmark dataset (benchmarks/benchmark_dataset.json)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List


def _add(
    cases: List[Dict[str, Any]],
    cid: str,
    category: str,
    prompt: str,
    template: str,
    expected_params: Dict[str, Any],
    expected_valid: bool = True,
    expected_missing: List[str] | None = None,
    expected_bbox_mm: List[float] | None = None,
    expected_volume_mm3: float | None = None,
    unit_case: bool = False,
    tol_vol_rel: float = 0.005,
) -> None:
    cases.append(
        {
            "id": cid,
            "category": category,
            "unit_conversion_case": unit_case,
            "prompt": prompt,
            "expected_template": template,
            "expected_parameters": expected_params,
            "expected_valid": expected_valid,
            "expected_missing": expected_missing or [],
            "expected_bbox_mm": expected_bbox_mm,
            "expected_volume_mm3": round(expected_volume_mm3, 4) if expected_volume_mm3 is not None else None,
            "tolerances": {"dim_mm": 0.05, "bbox_mm": 0.1, "volume_rel": tol_vol_rel},
        }
    )


def build_dataset() -> List[Dict[str, Any]]:
    cases: List[Dict[str, Any]] = []
    n = 1

    # 1. Cylindrical Shaft (20 cases: mm, cm, m, inches, radius, keyway, chamfer, missing keyway)
    shaft_specs = [
        (100, 20), (150, 30), (80, 16), (200, 40), (120, 25),
        (60, 12), (250, 50), (95, 18), (180, 35), (140, 28),
    ]
    for L, D in shaft_specs:
        vol = math.pi * ((D / 2.0) ** 2) * L
        _add(
            cases, f"CAD-{n:03d}", "complete_mm",
            f"Create a cylindrical shaft with {L} mm length and {D} mm diameter",
            "shaft", {"length": float(L), "diameter": float(D), "has_keyway": False, "chamfer": 0.0},
            True, [], [float(L), float(D), float(D)], vol,
        )
        n += 1

    # Shaft keyway complete (3)
    for L, D, kw, kd, kl, ko in [(100, 20, 5, 3, 40, 15), (140, 28, 8, 4, 50, 20), (160, 32, 10, 5, 60, 25)]:
        _add(
            cases, f"CAD-{n:03d}", "spatial_feature",
            f"Cylindrical shaft with {L} mm length, {D} mm diameter, {kw} mm wide keyway, {kd} mm deep, {kl} mm long, {ko} mm from shaft end",
            "shaft",
            {"length": float(L), "diameter": float(D), "has_keyway": True, "keyway_width": float(kw), "keyway_depth": float(kd), "keyway_length": float(kl), "keyway_offset": float(ko), "chamfer": 0.0},
            True, [], [float(L), float(D), float(D)], None, tol_vol_rel=0.02,
        )
        n += 1

    # Shaft inches / cm / m / radius (4)
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Cylindrical shaft 15 cm long and 3 cm diameter",
        "shaft", {"length": 150.0, "diameter": 30.0, "has_keyway": False, "chamfer": 0.0},
        True, [], [150.0, 30.0, 30.0], math.pi * 15**2 * 150, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Cylindrical shaft 4 inches length and 1 inch diameter",
        "shaft", {"length": 101.6, "diameter": 25.4, "has_keyway": False, "chamfer": 0.0},
        True, [], [101.6, 25.4, 25.4], math.pi * 12.7**2 * 101.6, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Cylindrical shaft 0.2 m long and 40 mm diameter",
        "shaft", {"length": 200.0, "diameter": 40.0, "has_keyway": False, "chamfer": 0.0},
        True, [], [200.0, 40.0, 40.0], math.pi * 20**2 * 200, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "spatial_feature",
        "Cylindrical shaft 110 mm length with radius 15 mm",
        "shaft", {"length": 110.0, "diameter": 30.0, "has_keyway": False, "chamfer": 0.0},
        True, [], [110.0, 30.0, 30.0], math.pi * 15**2 * 110,
    ); n += 1

    # Shaft missing dims (3)
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway",
        "shaft", {"length": 100.0, "diameter": 20.0, "has_keyway": True, "keyway_width": 5.0},
        False, ["keyway_depth", "keyway_length", "keyway_offset"],
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Create a cylindrical shaft 120 mm long with a 6 mm wide keyway, 3.5 mm deep",
        "shaft", {"length": 120.0, "has_keyway": True, "keyway_width": 6.0, "keyway_depth": 3.5},
        False, ["diameter", "keyway_length", "keyway_offset"],
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Cylindrical shaft diameter 25 mm",
        "shaft", {"diameter": 25.0, "has_keyway": False},
        False, ["length"],
    ); n += 1

    # 2. Stepped Shaft (20 cases)
    stepped_specs = [
        (60, 20, 40, 30), (50, 18, 70, 28), (80, 25, 60, 40), (45, 15, 55, 22),
        (100, 30, 80, 45), (70, 20, 50, 32), (90, 24, 60, 36), (40, 14, 60, 20),
        (120, 35, 80, 50), (55, 16, 45, 24), (75, 22, 65, 34), (85, 28, 55, 38),
        (60, 22, 90, 32), (50, 20, 50, 30), (65, 19, 45, 29),
    ]
    for l1, d1, l2, d2 in stepped_specs:
        vol = math.pi * ((d1 / 2.0) ** 2) * l1 + math.pi * ((d2 / 2.0) ** 2) * l2
        _add(
            cases, f"CAD-{n:03d}", "complete_mm",
            f"Stepped shaft with stage 1 length {l1} mm diameter {d1} mm, stage 2 length {l2} mm diameter {d2} mm",
            "stepped_shaft", {"length_1": float(l1), "diameter_1": float(d1), "length_2": float(l2), "diameter_2": float(d2), "has_keyway": False, "chamfer": 0.0},
            True, [], [float(l1 + l2), float(max(d1, d2)), float(max(d1, d2))], vol,
        ); n += 1

    # Stepped shaft unit conversion & missing dims (5)
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Stepped shaft stage 1 length 6 cm diameter 2 cm, stage 2 length 4 cm diameter 3 cm",
        "stepped_shaft", {"length_1": 60.0, "diameter_1": 20.0, "length_2": 40.0, "diameter_2": 30.0, "has_keyway": False},
        True, [], [100.0, 30.0, 30.0], math.pi * 10**2 * 60 + math.pi * 15**2 * 40, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Stepped shaft stage 1 length 2 inches diameter 1 inch, stage 2 length 2 inches diameter 1.5 inches",
        "stepped_shaft", {"length_1": 50.8, "diameter_1": 25.4, "length_2": 50.8, "diameter_2": 38.1, "has_keyway": False},
        True, [], [101.6, 38.1, 38.1], math.pi * 12.7**2 * 50.8 + math.pi * 19.05**2 * 50.8, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Stepped shaft with stage 1 length 60 mm diameter 20 mm and stage 2 length 40 mm",
        "stepped_shaft", {"length_1": 60.0, "diameter_1": 20.0, "length_2": 40.0},
        False, ["diameter_2"],
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Stepped shaft with stage 1 length 50 mm and stage 2 diameter 30 mm",
        "stepped_shaft", {"length_1": 50.0, "diameter_2": 30.0},
        False, ["diameter_1", "length_2"],
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Two-stage shaft stage 1 length 60 mm diameter 20 mm stage 2 length 40 mm diameter 30 mm with 5 mm keyway",
        "stepped_shaft", {"length_1": 60.0, "diameter_1": 20.0, "length_2": 40.0, "diameter_2": 30.0, "has_keyway": True, "keyway_width": 5.0},
        False, ["keyway_depth", "keyway_length", "keyway_offset"],
    ); n += 1

    # 3. Rectangular Plate (20 cases: plain, fillet, chamfer, slot, inches, missing slot)
    plate_specs = [
        (120, 60, 8), (100, 50, 6), (150, 100, 10), (200, 120, 12),
        (80, 40, 5), (140, 90, 8), (180, 100, 15), (90, 70, 6),
        (160, 80, 10), (110, 55, 8),
    ]
    for L, W, T in plate_specs:
        _add(
            cases, f"CAD-{n:03d}", "complete_mm",
            f"Rectangular plate length {L} mm, width {W} mm, thickness {T} mm",
            "rectangular_plate", {"length": float(L), "width": float(W), "thickness": float(T), "corner_fillet": 0.0, "chamfer": 0.0, "has_slot": False},
            True, [], [float(L), float(W), float(T)], float(L * W * T),
        ); n += 1

    for L, W, T, fil in [(120, 60, 8, 5), (140, 80, 10, 8), (100, 60, 6, 4)]:
        _add(
            cases, f"CAD-{n:03d}", "spatial_feature",
            f"Rectangular plate {L}x{W}x{T} mm with corner fillet radius {fil} mm",
            "rectangular_plate", {"length": float(L), "width": float(W), "thickness": float(T), "corner_fillet": float(fil), "has_slot": False},
            True, [], [float(L), float(W), float(T)], None, tol_vol_rel=0.02,
        ); n += 1

    for L, W, T, sl, sw in [(120, 60, 8, 40, 10), (150, 80, 10, 50, 12)]:
        _add(
            cases, f"CAD-{n:03d}", "spatial_feature",
            f"Rectangular plate length {L} mm width {W} mm thickness {T} mm with centered slot length {sl} mm width {sw} mm",
            "rectangular_plate", {"length": float(L), "width": float(W), "thickness": float(T), "has_slot": True, "slot_length": float(sl), "slot_width": float(sw)},
            True, [], [float(L), float(W), float(T)], None, tol_vol_rel=0.02,
        ); n += 1

    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Rectangular plate 12 cm length, 6 cm width, 0.8 cm thickness",
        "rectangular_plate", {"length": 120.0, "width": 60.0, "thickness": 8.0, "corner_fillet": 0.0},
        True, [], [120.0, 60.0, 8.0], 57600.0, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        'Rectangular plate 4" x 2" x 0.25"',
        "rectangular_plate", {"length": 101.6, "width": 50.8, "thickness": 6.35, "corner_fillet": 0.0},
        True, [], [101.6, 50.8, 6.35], 101.6 * 50.8 * 6.35, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Rectangular plate length 120 mm, width 60 mm",
        "rectangular_plate", {"length": 120.0, "width": 60.0},
        False, ["thickness"],
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Rectangular plate 120x60x8 mm with a centered slot",
        "rectangular_plate", {"length": 120.0, "width": 60.0, "thickness": 8.0, "has_slot": True},
        False, ["slot_length", "slot_width"],
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Flat bar length 150 mm",
        "rectangular_plate", {"length": 150.0},
        False, ["width", "thickness"],
    ); n += 1

    # 4. Mounting Plate with Holes (20 cases: 4 holes, 2 holes, spacing, blind depth, missing offsets)
    mp_specs = [
        (140, 90, 10, 8.5, 15, 15, 4),
        (120, 80, 10, 6.6, 12, 12, 4),
        (160, 100, 12, 10.5, 20, 18, 4),
        (100, 60, 8, 6.0, 15, 15, 2),
        (180, 120, 12, 11.0, 20, 20, 4),
        (150, 80, 10, 9.0, 15, 15, 4),
        (130, 70, 8, 6.5, 15, 12, 4),
        (200, 100, 14, 12.0, 25, 25, 2),
        (110, 90, 10, 8.0, 16, 16, 4),
        (170, 110, 12, 10.0, 20, 15, 4),
    ]
    for L, W, T, hd, ox, oy, hc in mp_specs:
        vol = L * W * T - hc * math.pi * ((hd / 2.0) ** 2) * T
        _add(
            cases, f"CAD-{n:03d}", "complete_mm",
            f"Mounting plate {L} mm length, {W} mm width, {T} mm thickness, {hc} holes of {hd} mm diameter, X offset {ox} mm, Y offset {oy} mm",
            "mounting_plate",
            {"length": float(L), "width": float(W), "thickness": float(T), "hole_diameter": float(hd), "hole_edge_offset_x": float(ox), "hole_edge_offset_y": float(oy), "hole_count": hc},
            True, [], [float(L), float(W), float(T)], vol,
        ); n += 1

    # Edge offset symmetric shorthand + spacing + blind holes + inches (7)
    _add(
        cases, f"CAD-{n:03d}", "spatial_feature",
        "Mounting plate 140 mm by 90 mm, thickness 10 mm, 4 mounting holes of 8.5 mm diameter, edge margin 15 mm",
        "mounting_plate",
        {"length": 140.0, "width": 90.0, "thickness": 10.0, "hole_diameter": 8.5, "hole_edge_offset_x": 15.0, "hole_edge_offset_y": 15.0, "hole_count": 4},
        True, [], [140.0, 90.0, 10.0], 140 * 90 * 10 - 4 * math.pi * 4.25**2 * 10,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "spatial_feature",
        "Mounting plate 160x100x10 mm with 4 holes of 8 mm diameter, hole spacing 120 by 60 mm",
        "mounting_plate",
        {"length": 160.0, "width": 100.0, "thickness": 10.0, "hole_diameter": 8.0, "hole_edge_offset_x": 20.0, "hole_edge_offset_y": 20.0, "hole_count": 4},
        True, [], [160.0, 100.0, 10.0], 160 * 100 * 10 - 4 * math.pi * 4.0**2 * 10,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "spatial_feature",
        "Mounting plate 120x80x12 mm, 4 blind holes of 8 mm diameter, hole depth 6 mm, edge offset 15 mm",
        "mounting_plate",
        {"length": 120.0, "width": 80.0, "thickness": 12.0, "hole_diameter": 8.0, "hole_depth": 6.0, "hole_edge_offset_x": 15.0, "hole_edge_offset_y": 15.0, "hole_count": 4},
        True, [], [120.0, 80.0, 12.0], 120 * 80 * 12 - 4 * math.pi * 4.0**2 * 6.0,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "spatial_feature",
        "Mounting plate 140x90x10 mm with 4 symmetric 8.5 mm holes 15 mm from edges and corner fillet 5 mm",
        "mounting_plate",
        {"length": 140.0, "width": 90.0, "thickness": 10.0, "hole_diameter": 8.5, "hole_edge_offset_x": 15.0, "hole_edge_offset_y": 15.0, "hole_count": 4, "corner_fillet": 5.0},
        True, [], [140.0, 90.0, 10.0], None, tol_vol_rel=0.02,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Mounting plate 14 cm length, 9 cm width, 1 cm thickness, 4 holes 1 cm diameter, edge offset 2 cm",
        "mounting_plate",
        {"length": 140.0, "width": 90.0, "thickness": 10.0, "hole_diameter": 10.0, "hole_edge_offset_x": 20.0, "hole_edge_offset_y": 20.0, "hole_count": 4},
        True, [], [140.0, 90.0, 10.0], 140 * 90 * 10 - 4 * math.pi * 5.0**2 * 10, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Mounting plate 5 inches length, 3 inches width, 0.5 inch thickness, 4 holes of 0.25 inch diameter, edge offset 0.5 inch",
        "mounting_plate",
        {"length": 127.0, "width": 76.2, "thickness": 12.7, "hole_diameter": 6.35, "hole_edge_offset_x": 12.7, "hole_edge_offset_y": 12.7, "hole_count": 4},
        True, [], [127.0, 76.2, 12.7], 127.0 * 76.2 * 12.7 - 4 * math.pi * (6.35 / 2)**2 * 12.7, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "spatial_feature",
        "Mounting plate 140x90x10 mm with 2 centered mounting holes of 10 mm diameter, edge offset 20 mm, Y offset 45 mm",
        "mounting_plate",
        {"length": 140.0, "width": 90.0, "thickness": 10.0, "hole_diameter": 10.0, "hole_edge_offset_x": 20.0, "hole_edge_offset_y": 45.0, "hole_count": 2},
        True, [], [140.0, 90.0, 10.0], 140 * 90 * 10 - 2 * math.pi * 5.0**2 * 10,
    ); n += 1

    # Mounting plate missing dims (3)
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Mounting plate 140 mm length, 90 mm width, 10 mm thickness, 4 holes",
        "mounting_plate", {"length": 140.0, "width": 90.0, "thickness": 10.0, "hole_count": 4},
        False, ["hole_diameter", "hole_edge_offset_x", "hole_edge_offset_y"],
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Mounting plate 120x80x10 mm with four 8 mm holes",
        "mounting_plate", {"length": 120.0, "width": 80.0, "thickness": 10.0, "hole_diameter": 8.0, "hole_count": 4},
        False, ["hole_edge_offset_x", "hole_edge_offset_y"],
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "missing_dimension_gate",
        "Bolt plate length 100 mm, width 80 mm",
        "mounting_plate", {"length": 100.0, "width": 80.0},
        False, ["thickness", "hole_diameter", "hole_edge_offset_x", "hole_edge_offset_y"],
    ); n += 1

    # 5. Circular Flange (20 cases)
    flange_specs = [
        (110, 32, 12, 80, 8.5, 6),
        (100, 30, 10, 70, 8.0, 4),
        (140, 40, 14, 100, 10.5, 8),
        (160, 50, 16, 120, 11.0, 6),
        (90, 25, 8, 64, 6.5, 4),
        (120, 35, 12, 85, 9.0, 6),
        (180, 60, 18, 130, 13.0, 8),
        (130, 38, 12, 92, 8.5, 4),
        (150, 45, 15, 108, 10.0, 6),
        (200, 80, 20, 150, 14.0, 8),
        (85, 20, 8, 60, 6.0, 4),
        (125, 34, 12, 88, 8.5, 6),
    ]
    for od, bore, thk, pcd, hd, hc in flange_specs:
        vol = (math.pi * ((od / 2.0) ** 2 - (bore / 2.0) ** 2) - hc * math.pi * ((hd / 2.0) ** 2)) * thk
        _add(
            cases, f"CAD-{n:03d}", "complete_mm",
            f"Circular flange outer diameter {od} mm, center bore {bore} mm, thickness {thk} mm, bolt circle diameter {pcd} mm, {hc} holes of {hd} mm diameter",
            "circular_flange",
            {"outer_diameter": float(od), "bore_diameter": float(bore), "thickness": float(thk), "bolt_circle_diameter": float(pcd), "hole_diameter": float(hd), "hole_count": hc},
            True, [], [float(od), float(od), float(thk)], vol,
        ); n += 1

    # Flange PCD alias, chamfer, units, missing (8)
    _add(
        cases, f"CAD-{n:03d}", "spatial_feature",
        "Circular bolt flange OD 110 mm, bore 32 mm, thickness 12 mm, PCD 80 mm, 6 equally spaced holes of 8.5 mm diameter, chamfer 1 mm",
        "circular_flange",
        {"outer_diameter": 110.0, "bore_diameter": 32.0, "thickness": 12.0, "bolt_circle_diameter": 80.0, "hole_diameter": 8.5, "hole_count": 6, "chamfer": 1.0},
        True, [], [110.0, 110.0, 12.0], None, tol_vol_rel=0.03,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Circular flange OD 12 cm, center bore 4 cm, thickness 1.2 cm, PCD 9 cm, 4 holes 1 cm diameter",
        "circular_flange",
        {"outer_diameter": 120.0, "bore_diameter": 40.0, "thickness": 12.0, "bolt_circle_diameter": 90.0, "hole_diameter": 10.0, "hole_count": 4},
        True, [], [120.0, 120.0, 12.0], (math.pi * (60**2 - 20**2) - 4 * math.pi * 5**2) * 12, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "Circular flange outer diameter 4 inches, center bore 1 inch, thickness 0.5 inch, bolt circle diameter 3 inches, 4 holes 0.25 inch diameter",
        "circular_flange",
        {"outer_diameter": 101.6, "bore_diameter": 25.4, "thickness": 12.7, "bolt_circle_diameter": 76.2, "hole_diameter": 6.35, "hole_count": 4},
        True, [], [101.6, 101.6, 12.7], (math.pi * (50.8**2 - 12.7**2) - 4 * math.pi * 3.175**2) * 12.7, unit_case=True,
    ); n += 1
    for desc, p_dict, miss in [
        ("Circular flange OD 110 mm, center bore 32 mm, thickness 12 mm", {"outer_diameter": 110.0, "bore_diameter": 32.0, "thickness": 12.0}, ["bolt_circle_diameter", "hole_diameter"]),
        ("Pipe flange OD 150 mm, bore 50 mm, 6 holes 10 mm diameter", {"outer_diameter": 150.0, "bore_diameter": 50.0, "hole_diameter": 10.0, "hole_count": 6}, ["thickness", "bolt_circle_diameter"]),
        ("Spacer ring outer diameter 90 mm, thickness 10 mm, PCD 65 mm", {"outer_diameter": 90.0, "thickness": 10.0, "bolt_circle_diameter": 65.0}, ["bore_diameter", "hole_diameter"]),
        ("Circular flange OD 120 mm, center bore 40 mm, thickness 12 mm, PCD 90 mm", {"outer_diameter": 120.0, "bore_diameter": 40.0, "thickness": 12.0, "bolt_circle_diameter": 90.0}, ["hole_diameter"]),
        ("Bolt flange thickness 15 mm", {"thickness": 15.0}, ["outer_diameter", "bore_diameter", "bolt_circle_diameter", "hole_diameter"]),
    ]:
        _add(cases, f"CAD-{n:03d}", "missing_dimension_gate", desc, "circular_flange", p_dict, False, miss)
        n += 1

    # 6. Simple L-Bracket (20 cases)
    lb_specs = [
        (60, 50, 40, 6), (80, 80, 50, 8), (50, 50, 35, 5), (100, 75, 60, 10),
        (70, 60, 45, 6), (90, 90, 50, 8), (120, 80, 60, 10), (55, 45, 30, 5),
        (75, 65, 40, 6), (85, 70, 55, 8),
    ]
    for a, b, w, t in lb_specs:
        area = (a * t) + ((b - t) * t)
        vol = area * w
        _add(
            cases, f"CAD-{n:03d}", "complete_mm",
            f"L-bracket with leg A {a} mm, leg B {b} mm, width {w} mm, thickness {t} mm",
            "l_bracket",
            {"leg_a": float(a), "leg_b": float(b), "width": float(w), "thickness": float(t), "inner_fillet": 0.0, "has_holes": False},
            True, [], [float(a), float(w), float(b)], vol,
        ); n += 1

    # L-bracket with holes, inner fillet, units, missing dims (10)
    for a, b, w, t, hd in [(60, 80, 50, 8, 8.5), (80, 80, 60, 8, 10.0), (100, 90, 55, 10, 8.0)]:
        _add(
            cases, f"CAD-{n:03d}", "spatial_feature",
            f"L-bracket base leg {a} mm, vertical leg {b} mm, width {w} mm, thickness {t} mm, 2 holes of {hd} mm diameter",
            "l_bracket",
            {"leg_a": float(a), "leg_b": float(b), "width": float(w), "thickness": float(t), "inner_fillet": 0.0, "has_holes": True, "hole_diameter": float(hd)},
            True, [], [float(a), float(w), float(b)], None, tol_vol_rel=0.02,
        ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "spatial_feature",
        "L-bracket leg A 70 mm, leg B 70 mm, width 50 mm, thickness 8 mm, inner fillet 4 mm",
        "l_bracket",
        {"leg_a": 70.0, "leg_b": 70.0, "width": 50.0, "thickness": 8.0, "inner_fillet": 4.0, "has_holes": False},
        True, [], [70.0, 50.0, 70.0], None, tol_vol_rel=0.02,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "L-bracket leg A 6 cm, leg B 5 cm, width 4 cm, thickness 0.6 cm",
        "l_bracket",
        {"leg_a": 60.0, "leg_b": 50.0, "width": 40.0, "thickness": 6.0, "inner_fillet": 0.0, "has_holes": False},
        True, [], [60.0, 40.0, 50.0], (60 * 6 + 44 * 6) * 40, unit_case=True,
    ); n += 1
    _add(
        cases, f"CAD-{n:03d}", "unit_conversion_cm_m_inch",
        "L-bracket leg A 3 inches, leg B 2 inches, width 2 inches, thickness 0.25 inch",
        "l_bracket",
        {"leg_a": 76.2, "width": 50.8, "leg_b": 50.8, "thickness": 6.35, "inner_fillet": 0.0, "has_holes": False},
        True, [], [76.2, 50.8, 50.8], (76.2 * 6.35 + (50.8 - 6.35) * 6.35) * 50.8, unit_case=True,
    ); n += 1
    for desc, p_dict, miss in [
        ("L-bracket leg A 60 mm, leg B 50 mm, width 40 mm", {"leg_a": 60.0, "leg_b": 50.0, "width": 40.0}, ["thickness"]),
        ("Angle bracket leg A 80 mm, leg B 70 mm, thickness 8 mm", {"leg_a": 80.0, "leg_b": 70.0, "thickness": 8.0}, ["width"]),
        ("L-bracket leg A 60 mm, leg B 50 mm, width 40 mm, thickness 6 mm with mounting holes", {"leg_a": 60.0, "leg_b": 50.0, "width": 40.0, "thickness": 6.0, "has_holes": True}, ["hole_diameter"]),
        ("L-bracket thickness 8 mm, width 50 mm", {"thickness": 8.0, "width": 50.0}, ["leg_a", "leg_b"]),
    ]:
        _add(cases, f"CAD-{n:03d}", "missing_dimension_gate", desc, "l_bracket", p_dict, False, miss)
        n += 1

    assert len(cases) == 120, f"Expected 120 cases, built {len(cases)}"
    return cases


if __name__ == "__main__":
    out_path = Path(__file__).resolve().parent / "benchmark_dataset.json"
    dataset = build_dataset()
    out_path.write_text(json.dumps({"version": "1.0", "count": len(dataset), "cases": dataset}, indent=2), encoding="utf-8")
    print(f"Wrote {len(dataset)} benchmark cases to {out_path}")
