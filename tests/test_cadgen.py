"""Comprehensive pytest suite for CADGEN AI."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.cad_engine import generate_cad_model
from core.drawing import generate_engineering_drawing
from core.exporter import export_all_verified
from core.llm_parser import parse_natural_language
from core.materials import estimate_mass, get_din6885_advisory
from core.revisions import (
    build_revision_record,
    compute_revision_diff,
    stage_revision_from_instruction,
)
from core.rules import evaluate_design_rules
from core.schemas import RuleSeverity, TemplateType
from core.storage import ProjectStorage
from core.validators import validate_parameters


def test_parameter_extraction_all_templates():
    r1 = parse_natural_language(
        "Create a cylindrical shaft with 100 mm length and 20 mm diameter",
        prefer_gemini=False,
    )
    assert r1.template == TemplateType.SHAFT
    assert r1.parameters["length"] == 100.0
    assert r1.parameters["diameter"] == 20.0
    assert r1.missing_parameters == []

    r2 = parse_natural_language(
        "Rectangular plate 150 mm length, 80 mm width, 10 mm thickness, corner fillet 5 mm",
        prefer_gemini=False,
    )
    assert r2.template == TemplateType.RECTANGULAR_PLATE
    assert r2.parameters["length"] == 150.0
    assert r2.parameters["width"] == 80.0
    assert r2.parameters["thickness"] == 10.0
    assert r2.parameters["corner_fillet"] == 5.0

    r3 = parse_natural_language(
        "Mounting plate 120x80x10 mm with 4 holes of 6.5 mm diameter, 15 mm edge offset",
        prefer_gemini=False,
    )
    assert r3.template == TemplateType.MOUNTING_PLATE
    assert r3.parameters["length"] == 120.0
    assert r3.parameters["hole_diameter"] == 6.5
    assert r3.parameters["hole_count"] == 4
    assert r3.parameters["hole_edge_offset_x"] == 15.0
    assert r3.parameters["hole_edge_offset_y"] == 15.0
    assert r3.missing_parameters == []

    r4 = parse_natural_language(
        "L-bracket with leg A 60 mm, leg B 50 mm, width 40 mm, thickness 6 mm",
        prefer_gemini=False,
    )
    assert r4.template == TemplateType.L_BRACKET
    assert r4.parameters["leg_a"] == 60.0
    assert r4.parameters["leg_b"] == 50.0
    assert r4.parameters["width"] == 40.0
    assert r4.parameters["thickness"] == 6.0

    r5 = parse_natural_language(
        "Stepped shaft with stage 1 length 60 mm diameter 20 mm, stage 2 length 40 mm diameter 30 mm",
        prefer_gemini=False,
    )
    assert r5.template == TemplateType.STEPPED_SHAFT
    assert r5.parameters["length_1"] == 60.0
    assert r5.parameters["diameter_1"] == 20.0
    assert r5.parameters["length_2"] == 40.0
    assert r5.parameters["diameter_2"] == 30.0

    r6 = parse_natural_language(
        "Circular flange outer diameter 110 mm, center bore 32 mm, thickness 12 mm, bolt circle diameter 80 mm, 6 holes of 8.5 mm diameter",
        prefer_gemini=False,
    )
    assert r6.template == TemplateType.CIRCULAR_FLANGE
    assert r6.parameters["outer_diameter"] == 110.0
    assert r6.parameters["bore_diameter"] == 32.0
    assert r6.parameters["bolt_circle_diameter"] == 80.0
    assert r6.parameters["hole_count"] == 6
    assert r6.parameters["hole_diameter"] == 8.5


def test_missing_parameter_handling_never_guesses():
    res = parse_natural_language(
        "Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway",
        prefer_gemini=False,
    )
    assert res.template == TemplateType.SHAFT
    assert res.parameters["length"] == 100.0
    assert res.parameters["diameter"] == 20.0
    assert res.parameters["has_keyway"] is True
    assert res.parameters["keyway_width"] == 5.0
    # Must NOT guess depth, length, or offset!
    assert "keyway_depth" not in res.parameters
    assert "keyway_length" not in res.parameters
    assert "keyway_offset" not in res.parameters
    assert set(res.missing_parameters) == {"keyway_depth", "keyway_length", "keyway_offset"}
    assert len(res.clarification_questions) == 3

    # Attempting to build CAD with incomplete params must raise ValueError
    with pytest.raises(ValueError):
        generate_cad_model(TemplateType.SHAFT, "Incomplete Shaft", res.parameters)


def test_invalid_dimensions_rejected():
    v_neg = validate_parameters(
        TemplateType.RECTANGULAR_PLATE,
        {"length": -10.0, "width": 50.0, "thickness": 0.0},
    )
    assert not v_neg.is_valid
    assert any(i.code == "non_positive" for i in v_neg.issues)

    v_conflict = validate_parameters(
        TemplateType.SHAFT,
        {
            "length": 100.0,
            "diameter": 20.0,
            "has_keyway": True,
            "keyway_width": 5.0,
            "keyway_depth": 12.0,  # exceeds radius (10 mm)!
            "keyway_length": 40.0,
            "keyway_offset": 10.0,
        },
    )
    assert not v_conflict.is_valid
    assert any(i.parameter == "keyway_depth" for i in v_conflict.issues)


@pytest.mark.parametrize(
    "template,params,expected_dx,expected_dy,expected_dz",
    [
        (
            TemplateType.SHAFT,
            {
                "length": 100.0,
                "diameter": 20.0,
                "has_keyway": True,
                "keyway_width": 5.0,
                "keyway_depth": 3.0,
                "keyway_length": 40.0,
                "keyway_offset": 15.0,
            },
            100.0,
            20.0,
            20.0,
        ),
        (
            TemplateType.RECTANGULAR_PLATE,
            {"length": 120.0, "width": 60.0, "thickness": 8.0, "corner_fillet": 4.0},
            120.0,
            60.0,
            8.0,
        ),
        (
            TemplateType.MOUNTING_PLATE,
            {
                "length": 120.0,
                "width": 80.0,
                "thickness": 10.0,
                "hole_diameter": 6.5,
                "hole_edge_offset_x": 15.0,
                "hole_edge_offset_y": 15.0,
                "hole_count": 4,
            },
            120.0,
            80.0,
            10.0,
        ),
        (
            TemplateType.L_BRACKET,
            {
                "leg_a": 60.0,
                "leg_b": 50.0,
                "width": 40.0,
                "thickness": 6.0,
                "inner_fillet": 3.0,
                "has_holes": True,
                "hole_diameter": 6.0,
            },
            60.0,
            40.0,
            50.0,
        ),
        (
            TemplateType.STEPPED_SHAFT,
            {
                "length_1": 60.0,
                "diameter_1": 20.0,
                "length_2": 40.0,
                "diameter_2": 30.0,
                "has_keyway": True,
                "keyway_width": 5.0,
                "keyway_depth": 3.0,
                "keyway_length": 35.0,
                "keyway_offset": 10.0,
            },
            100.0,
            30.0,
            30.0,
        ),
        (
            TemplateType.CIRCULAR_FLANGE,
            {
                "outer_diameter": 110.0,
                "bore_diameter": 32.0,
                "thickness": 12.0,
                "bolt_circle_diameter": 80.0,
                "hole_diameter": 8.5,
                "hole_count": 6,
            },
            110.0,
            110.0,
            12.0,
        ),
    ],
)
def test_geometry_validity_all_templates(template, params, expected_dx, expected_dy, expected_dz):
    model, _ = generate_cad_model(template, "Test Part", params, include_mesh=True)
    assert model.is_valid is True
    assert model.solid_count == 1
    assert model.volume_mm3 > 0.0
    assert model.mesh is not None and model.mesh.face_count > 0
    assert model.bounding_box.dx == pytest.approx(expected_dx, abs=0.05)
    assert model.bounding_box.dy == pytest.approx(expected_dy, abs=0.05)
    assert model.bounding_box.dz == pytest.approx(expected_dz, abs=0.05)


def test_design_rules_green_yellow_red():
    # Thin wall RED + non-standard drill YELLOW + hole-to-edge RED
    params_bad = {
        "length": 100.0,
        "width": 60.0,
        "thickness": 0.8,
        "hole_diameter": 6.37,
        "hole_edge_offset_x": 5.0,
        "hole_edge_offset_y": 5.0,
        "hole_count": 4,
    }
    model_bad, _ = generate_cad_model(TemplateType.MOUNTING_PLATE, "Bad Plate", params_bad, include_mesh=False)
    rep = evaluate_design_rules(TemplateType.MOUNTING_PLATE, params_bad, model=model_bad)
    by_id = {c.rule_id: c for c in rep.checks}
    assert by_id["THIN_WALL"].severity == RuleSeverity.RED
    assert by_id["HOLE_TO_EDGE_DISTANCE"].severity == RuleSeverity.RED
    assert by_id["STANDARD_DRILL_SIZE"].severity == RuleSeverity.YELLOW
    assert rep.overall_status == RuleSeverity.RED
    assert "manufacturing-ready" in rep.disclaimer.lower()

    # Keyway proportion RED
    params_kw_bad = {
        "length": 80.0,
        "diameter": 20.0,
        "has_keyway": True,
        "keyway_width": 10.0,  # 0.50 * D -> RED
        "keyway_depth": 7.0,   # 0.35 * D -> RED
        "keyway_length": 40.0,
        "keyway_offset": 10.0,
    }
    model_kw, _ = generate_cad_model(TemplateType.SHAFT, "Overcut Shaft", params_kw_bad, include_mesh=False)
    rep_kw = evaluate_design_rules(TemplateType.SHAFT, params_kw_bad, model=model_kw)
    by_id_kw = {c.rule_id: c for c in rep_kw.checks}
    assert by_id_kw["KEYWAY_WIDTH_PROPORTION"].severity == RuleSeverity.RED
    assert by_id_kw["KEYWAY_DEPTH_PROPORTION"].severity == RuleSeverity.RED


def test_drawing_dimensions_and_exports_verified(tmp_path: Path):
    params = {
        "length": 100.0,
        "diameter": 20.0,
        "has_keyway": True,
        "keyway_width": 5.0,
        "keyway_depth": 3.0,
        "keyway_length": 40.0,
        "keyway_offset": 15.0,
    }
    model, wp = generate_cad_model(TemplateType.SHAFT, "Shaft Demo", params, include_mesh=True)
    drawing = generate_engineering_drawing(wp, model, tmp_path, revision_number=1, file_stem="shaft_r1")
    assert drawing.hlr_used is True
    assert drawing.dimension_entities_count >= 4
    assert drawing.all_dimensions_match is True
    for check in drawing.dimension_checks:
        assert check.matches, f"Dimension mismatch on {check.label}: {check.drawing_value_mm} vs {check.model_value_mm}"

    bundle, _ = export_all_verified(wp, model, tmp_path, revision_number=1, drawing_result=drawing)
    assert bundle.all_verified is True
    for fmt in ("STEP", "STL", "DXF", "PDF", "PNG"):
        assert bundle.files[fmt].verified is True
        assert bundle.files[fmt].file_size_bytes > 0
    assert bundle.zip_path is not None and Path(bundle.zip_path).exists()
    assert bundle.zip_size_bytes > 0
    import zipfile

    with zipfile.ZipFile(bundle.zip_path, "r") as zf:
        names = zf.namelist()
        assert any(n.endswith(".step") for n in names)
        assert any(n.endswith(".stl") for n in names)
        assert any(n.endswith(".dxf") for n in names)
        assert any(n.endswith(".pdf") for n in names)
        assert any(n.endswith(".png") for n in names)


def test_materials_and_din6885_advisory():
    mass_g, mass_kg = estimate_mass(10000.0, "Mild Steel (AISI 1018)")
    assert mass_g == pytest.approx(78.7, abs=0.1)
    assert mass_kg == pytest.approx(0.0787, abs=0.001)
    hint = get_din6885_advisory(20.0)
    assert hint is not None and "6×6" in hint
    below = get_din6885_advisory(4.0)
    assert below is not None and "outside" in below.lower()


def test_phase2_natural_language_and_units():
    # Unit conversion cm -> mm
    r_cm = parse_natural_language(
        "Create a cylindrical shaft with 3 cm diameter and 15 cm length",
        prefer_gemini=False,
    )
    assert r_cm.template == TemplateType.SHAFT
    assert r_cm.parameters["diameter"] == 30.0
    assert r_cm.parameters["length"] == 150.0

    # Incomplete stepped shaft -> must ask for missing lengths/diameters
    r_step = parse_natural_language("Create a stepped shaft with two different diameters.", prefer_gemini=False)
    assert r_step.template == TemplateType.STEPPED_SHAFT
    assert set(r_step.missing_parameters) == {"length_1", "diameter_1", "length_2", "diameter_2"}

    # Rectangular plate with four mounting holes -> mounting_plate + missing dims
    r_mp = parse_natural_language("Create a rectangular plate with four mounting holes.", prefer_gemini=False)
    assert r_mp.template == TemplateType.MOUNTING_PLATE
    assert r_mp.parameters["hole_count"] == 4
    assert "hole_diameter" in r_mp.missing_parameters

    # Circular flange with central hole & bolt holes -> circular_flange + missing dims
    r_cf = parse_natural_language("Create a circular flange with a central hole and bolt holes.", prefer_gemini=False)
    assert r_cf.template == TemplateType.CIRCULAR_FLANGE
    assert "outer_diameter" in r_cf.missing_parameters
    assert "bore_diameter" in r_cf.missing_parameters


def test_mocked_gemini_failure_safe_fallback(monkeypatch):
    import core.llm_parser as lp

    class _BoomClient:
        class models:
            @staticmethod
            def generate_content(**kwargs):
                raise RuntimeError("Simulated outage with secret AIzaFakeSecretKey123456789")

    monkeypatch.setattr(lp, "_get_gemini_client", lambda: _BoomClient())
    res = parse_natural_language(
        "Create a cylindrical shaft with 150 mm length and 30 mm diameter",
        prefer_gemini=True,
    )
    assert res.parser_mode == "deterministic_fallback"
    assert res.template == TemplateType.SHAFT
    assert res.parameters["length"] == 150.0
    assert res.parameters["diameter"] == 30.0
    # Ensure secret-like tokens are sanitized out of notes/confidence
    joined = " ".join(res.notes) + " " + res.confidence_note
    assert "AIzaFakeSecretKey123456789" not in joined


def test_stepped_shaft_and_flange_drawing_parity(tmp_path: Path):
    m_ss, wp_ss = generate_cad_model(
        TemplateType.STEPPED_SHAFT,
        "Stepped Shaft",
        {
            "length_1": 60.0,
            "diameter_1": 20.0,
            "length_2": 40.0,
            "diameter_2": 30.0,
            "has_keyway": True,
            "keyway_width": 5.0,
            "keyway_depth": 3.0,
            "keyway_length": 35.0,
            "keyway_offset": 10.0,
        },
        include_mesh=False,
    )
    d_ss = generate_engineering_drawing(wp_ss, m_ss, tmp_path / "ss", revision_number=1)
    assert d_ss.all_dimensions_match is True

    m_cf, wp_cf = generate_cad_model(
        TemplateType.CIRCULAR_FLANGE,
        "Bolt Flange",
        {
            "outer_diameter": 110.0,
            "bore_diameter": 32.0,
            "thickness": 12.0,
            "bolt_circle_diameter": 80.0,
            "hole_diameter": 8.5,
            "hole_count": 6,
        },
        include_mesh=False,
    )
    d_cf = generate_engineering_drawing(wp_cf, m_cf, tmp_path / "cf", revision_number=1)
    assert d_cf.all_dimensions_match is True


def test_live_gemini_strict_no_guess_when_key_present():
    import os

    if not os.getenv("GEMINI_API_KEY", "").strip():
        pytest.skip("GEMINI_API_KEY not set")
    res = parse_natural_language(
        "Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway",
        prefer_gemini=True,
    )
    if res.parser_mode != "gemini":
        pytest.skip(f"Live Gemini API unreachable/timed out ({res.notes}); fallback verified.")
    assert res.template == TemplateType.SHAFT
    assert res.parameters["length"] == 100.0
    assert res.parameters["diameter"] == 20.0
    assert res.parameters["has_keyway"] is True
    assert res.parameters["keyway_width"] == 5.0
    assert set(res.missing_parameters) == {"keyway_depth", "keyway_length", "keyway_offset"}

    res_mp = parse_natural_language(
        "Create a rectangular plate with four mounting holes.",
        prefer_gemini=True,
    )
    if res_mp.parser_mode != "gemini":
        # Safe fallback verified on second call if upstream timed out
        assert res_mp.template == TemplateType.MOUNTING_PLATE
        assert "hole_diameter" in res_mp.missing_parameters
        pytest.skip(f"Live Gemini API transient timeout on 2nd call ({res_mp.notes}); fallback verified.")
    assert res_mp.template == TemplateType.MOUNTING_PLATE
    assert "hole_diameter" in res_mp.missing_parameters


def test_end_to_end_demo_flow(tmp_path: Path):
    """Full hackathon demo test:
    'Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway'
    -> ask for keyway depth/length/position
    -> supply missing params
    -> generate 3D -> drawing -> checks -> export STEP + DXF + STL + PDF
    -> revise to 120 mm length -> compare -> confirm without overwriting Rev 1.
    """
    # Step 1: Incomplete prompt
    parsed = parse_natural_language(
        "Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway",
        prefer_gemini=False,
    )
    assert parsed.template == TemplateType.SHAFT
    assert set(parsed.missing_parameters) == {"keyway_depth", "keyway_length", "keyway_offset"}

    # Step 2: User supplies missing keyway dimensions
    completed_params = dict(parsed.parameters)
    completed_params["keyway_depth"] = 3.0
    completed_params["keyway_length"] = 40.0
    completed_params["keyway_offset"] = 15.0

    # Step 3: Build Rev 1
    rev1, model1, wp1, report1 = build_revision_record(
        revision_number=1,
        instruction=parsed.raw_prompt,
        template=TemplateType.SHAFT,
        part_name="Drive Shaft",
        parameters=completed_params,
    )
    assert rev1.is_valid_solid is True
    assert report1.red_count == 0

    storage = ProjectStorage(db_path=tmp_path / "test_cadgen.db")
    proj = storage.create_project("Drive Shaft", rev1)
    assert proj.current_revision == 1

    # Step 4: Drawing + Verified Export
    drawing1 = generate_engineering_drawing(wp1, model1, tmp_path / "rev1", revision_number=1)
    assert drawing1.all_dimensions_match is True
    bundle1, _ = export_all_verified(wp1, model1, tmp_path / "rev1", revision_number=1, drawing_result=drawing1)
    assert bundle1.files["STEP"].verified is True
    assert bundle1.files["DXF"].verified is True
    assert bundle1.files["STL"].verified is True
    assert bundle1.files["PDF"].verified is True

    # Step 5: Revise to 120 mm length, keep diameter (staged, NOT confirmed yet)
    rev2, diff, model2, wp2, report2, _, _ = stage_revision_from_instruction(
        rev1,
        "increase length to 120 mm, keep diameter",
        prefer_gemini=False,
    )
    assert rev2.confirmed is False
    assert rev2.parameters["length"] == 120.0
    assert rev2.parameters["diameter"] == 20.0
    assert rev2.parameters["keyway_width"] == 5.0
    assert diff.volume_delta_mm3 > 0.0
    assert diff.bbox_delta_mm["dx"] == pytest.approx(20.0, abs=0.05)

    # Verify DB still has Rev 1 as current before confirmation
    proj_before_confirm = storage.get_project(proj.project_id)
    assert proj_before_confirm is not None
    assert proj_before_confirm.current_revision == 1
    assert len(proj_before_confirm.revisions) == 1

    # Step 6: User confirms Rev 2
    rev2.confirmed = True
    proj_after = storage.add_confirmed_revision(proj.project_id, rev2)
    assert proj_after.current_revision == 2
    assert len(proj_after.revisions) == 2
    assert proj_after.revisions[0].parameters["length"] == 100.0
    assert proj_after.revisions[1].parameters["length"] == 120.0
