"""Phase 4–6 Tests: Unit conversions, spatial cues, enhanced CAD accuracy, and 120-case benchmark suite."""

from __future__ import annotations

import json
import math
from pathlib import Path

from benchmarks.run_benchmarks import run_benchmark_suite
from core.cad_engine import generate_cad_model
from core.llm_parser import parse_natural_language
from core.schemas import TemplateType


def test_inches_radius_and_spatial_extraction():
    # Inches -> mm
    res_in = parse_natural_language('Rectangular plate 4" x 2" x 0.25"', prefer_gemini=False)
    assert res_in.template == TemplateType.RECTANGULAR_PLATE
    assert abs(res_in.parameters["length"] - 101.6) < 0.01
    assert abs(res_in.parameters["width"] - 50.8) < 0.01
    assert abs(res_in.parameters["thickness"] - 6.35) < 0.01
    assert "inch->mm" in res_in.detected_units

    # Shaft radius -> diameter
    res_rad = parse_natural_language("Cylindrical shaft 100 mm long with radius 12.5 mm", prefer_gemini=False)
    assert res_rad.template == TemplateType.SHAFT
    assert res_rad.parameters["diameter"] == 25.0
    assert res_rad.parameter_sources["diameter"] == "extracted"

    # Hole spacing -> edge offsets + blind hole depth
    res_mp = parse_natural_language(
        "Mounting plate 160x100x12 mm with 4 blind holes of 8 mm diameter, hole depth 6 mm, hole spacing 120 by 60 mm",
        prefer_gemini=False,
    )
    assert res_mp.template == TemplateType.MOUNTING_PLATE
    assert res_mp.parameters["hole_edge_offset_x"] == 20.0
    assert res_mp.parameters["hole_edge_offset_y"] == 20.0
    assert res_mp.parameters["hole_depth"] == 6.0
    assert res_mp.spatial_relationships.hole_type == "blind"
    assert res_mp.spatial_relationships.hole_pattern == "corner_4"

    # Slot without dimensions must halt and request missing dims (never guess)
    res_slot_missing = parse_natural_language("Rectangular plate 120x60x8 mm with a centered slot", prefer_gemini=False)
    assert res_slot_missing.parameters["has_slot"] is True
    assert set(res_slot_missing.missing_parameters) >= {"slot_length", "slot_width"}


def test_cad_geometry_chamfers_blind_holes_and_slots():
    # Blind hole analytical volume exactness
    params_blind = {
        "length": 120.0,
        "width": 80.0,
        "thickness": 12.0,
        "hole_diameter": 8.0,
        "hole_edge_offset_x": 15.0,
        "hole_edge_offset_y": 15.0,
        "hole_count": 4,
        "hole_depth": 6.0,
    }
    m_blind, _ = generate_cad_model(TemplateType.MOUNTING_PLATE, "Blind Plate", params_blind, include_mesh=False)
    expected_blind_vol = 120.0 * 80.0 * 12.0 - 4.0 * math.pi * (4.0 ** 2) * 6.0
    assert abs(m_blind.volume_mm3 - expected_blind_vol) < 0.1

    # Slotted rectangular plate analytical volume exactness
    params_slot = {
        "length": 120.0,
        "width": 60.0,
        "thickness": 8.0,
        "has_slot": True,
        "slot_length": 40.0,
        "slot_width": 10.0,
    }
    m_slot, _ = generate_cad_model(TemplateType.RECTANGULAR_PLATE, "Slotted Plate", params_slot, include_mesh=False)
    slot_area = (40.0 - 10.0) * 10.0 + math.pi * (5.0 ** 2)
    expected_slot_vol = (120.0 * 60.0 - slot_area) * 8.0
    assert abs(m_slot.volume_mm3 - expected_slot_vol) < 0.5

    # Shaft end chamfer validity
    m_chamfer, _ = generate_cad_model(
        TemplateType.SHAFT,
        "Chamfered Shaft",
        {"length": 100.0, "diameter": 20.0, "has_keyway": False, "chamfer": 1.0},
        include_mesh=False,
    )
    assert m_chamfer.is_valid and m_chamfer.volume_mm3 < math.pi * 10.0**2 * 100.0


def test_benchmark_120_cases_reproducible_accuracy():
    dataset_path = Path(__file__).resolve().parent.parent / "benchmarks" / "benchmark_dataset.json"
    raw = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert len(raw["cases"]) >= 100
    summary = run_benchmark_suite(dataset_path, use_gemini=False)
    assert summary.extraction.template_accuracy == 100.0
    assert summary.extraction.parameter_accuracy == 100.0
    assert summary.extraction.unit_conversion_accuracy == 100.0
    assert summary.extraction.missing_detection_accuracy == 100.0
    assert summary.geometry.brep_validity_rate == 100.0
    assert summary.geometry.end_to_end_success_rate == 100.0
    assert summary.failures == []
