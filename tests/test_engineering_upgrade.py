"""Comprehensive tests for CADGEN AI Complete Engineering Upgrade (Modules 1-6)."""

from __future__ import annotations

import io
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

import app.main as app_main
import core.storage as core_storage
from benchmarks.run_real_world_benchmarks import _make_png_bytes, run_real_world_benchmarks
from core.cad_engine import generate_cad_model
from core.cad_jobs import CADJobManager, check_geometry_complexity, execute_progressive_custom_cad
from core.chatbot_agent import init_new_conversation, process_chat_message
from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec
from core.gemini_gateway import (
    classify_gemini_error,
    clear_gemini_telemetry,
    get_gemini_telemetry_history,
    get_gemini_telemetry_summary,
    invoke_gemini_structured,
    sanitize_gemini_error,
)
from core.llm_parser import _GeminiParamPayload
from core.multiview_reconstructor import analyze_multiview_drawing
from core.schemas import TemplateType
from core.sketch_analyzer import analyze_2d_upload, analyze_image_bytes
from core.sketch_cad_builder import structured_geometry_to_params
from core.sketch_schemas import DetectedDimension2D


def test_module1_two_point_manual_and_annotation_calibration_2d_to_3d():
    """Verify 2-point pixel calibration, mm/px manual scale, annotation auto-scale, and clear uncalibrated guidance."""
    raw_png = _make_png_bytes("png_rect")  # rectangle from x=80..480 (400 px) x y=90..330 (240 px)

    # 1. Uncalibrated must give clear resolution/span guidance instead of cryptic dead-end
    uncal = analyze_2d_upload("sketch.png", raw_png, extrusion_depth_mm=10.0)
    assert uncal.valid_for_cad is False
    assert "scale_calibration" in uncal.missing_parameters
    assert "560×420 px" in uncal.calibration_guidance
    assert uncal.calibration.raw_outer_width_px == pytest.approx(400.0, abs=5.0)

    # 2. Two-point calibration: (80, 210) -> (480, 210) = 400 px = 120 mm => 0.3 mm/px
    cal_2pt = analyze_image_bytes(
        "sketch.png",
        raw_png,
        point1_px=[80.0, 210.0],
        point2_px=[480.0, 210.0],
        reference_target_mm=120.0,
        extrusion_depth_mm=15.0,
    )
    assert cal_2pt.valid_for_cad is True
    assert cal_2pt.calibration.calibration_method == "two_point_calibration"
    assert cal_2pt.calibration.scale_factor_mm_per_unit == pytest.approx(0.3, abs=0.002)
    m, _ = generate_cad_model(TemplateType.SKETCH_2D, "Cal2Pt", structured_geometry_to_params(cal_2pt))
    assert m.is_valid and m.bounding_box.dx == pytest.approx(120.0, abs=2.5)
    assert m.bounding_box.dz == pytest.approx(15.0, abs=0.1)

    # 3. Annotation auto-calibration
    cal_ann = analyze_image_bytes(
        "sketch.png",
        raw_png,
        known_annotations=[DetectedDimension2D(dim_id="d1", label="Length", value_mm=160.0, source="gemini_vision")],
        extrusion_depth_mm=10.0,
    )
    assert cal_ann.valid_for_cad is True
    assert cal_ann.calibration.calibration_method == "auto_annotation_dimension"
    m2, _ = generate_cad_model(TemplateType.SKETCH_2D, "CalAnn", structured_geometry_to_params(cal_ann))
    assert m2.bounding_box.dx == pytest.approx(160.0, abs=2.5)


def test_module1_multiview_sheet_treats_isometric_as_supplementary():
    sheet_png = _make_png_bytes("sheet_4view")
    geom = analyze_multiview_drawing(
        "sheet_4view.png",
        sheet_png,
        reference_target_mm=120.0,
        extrusion_depth_mm=12.0,
        prefer_gemini=False,
    )
    assert geom.drawing_orientation in ("multi_view", "single_view")
    if any(v.view_name == "isometric" for v in geom.detected_views):
        assert any("supplementary visual evidence only" in w for w in geom.reconstruction_warnings)


def test_module2_complex_models_clarifications_and_conflict_diagnostics():
    # 1. C-shaped component (with dims vs without dims)
    vague_c = process_chat_message(init_new_conversation(), "Create a complex C-shaped component.", prefer_gemini=False)
    assert vague_c.clarification_needed and not vague_c.regenerated

    good_c = process_chat_message(init_new_conversation(), "Create a C-shaped bracket 70 x 90 x 50 mm wall 8 mm", prefer_gemini=False)
    assert good_c.regenerated and good_c.state.last_valid_model.is_valid
    assert good_c.state.last_valid_model.bounding_box.dx == pytest.approx(70.0, abs=0.1)

    # 2. M12 nut with concentric internal pitch bands + honest non-helical notice
    vague_nut = process_chat_message(init_new_conversation(), "Create a nut with internal threading.", prefer_gemini=False)
    assert vague_nut.clarification_needed and not vague_nut.regenerated

    good_nut = process_chat_message(init_new_conversation(), "Create an M12 nut with internal threading.", prefer_gemini=False)
    assert good_nut.regenerated and good_nut.state.last_valid_model.is_valid
    assert "non-helical" in (good_nut.state.current_spec.custom_spec.standards_note or "").lower()

    # 3. 3-stage stepped shaft
    stepped3 = process_chat_message(
        init_new_conversation(),
        "Create a stepped shaft diameter 45 mm for 50 mm, diameter 32 mm for 60 mm, and diameter 22 mm for 40 mm",
        prefer_gemini=False,
    )
    assert stepped3.regenerated and stepped3.state.last_valid_model.is_valid
    assert stepped3.state.last_valid_model.bounding_box.dx == pytest.approx(150.0, abs=0.2)

    # 4. Rectangular housing with 2 internal cavities
    housing = process_chat_message(
        init_new_conversation(),
        "Create a rectangular housing 140 x 90 x 50 mm with wall 5 mm and 2 internal cavities",
        prefer_gemini=False,
    )
    assert housing.regenerated and housing.state.last_valid_model.is_valid
    solid_vol = 140.0 * 90.0 * 50.0
    assert housing.state.last_valid_model.volume_mm3 < solid_vol * 0.7

    # 5. Intelligent non-mutating conflict diagnostic on blind hole depth == body height
    s1 = process_chat_message(init_new_conversation(), "Create a 25 mm cube", prefer_gemini=False)
    prev_vol = s1.state.last_valid_model.volume_mm3
    s2 = process_chat_message(s1.state, "Add a blind hole diameter 8 mm depth 25 mm", prefer_gemini=False)
    assert s2.regenerated is False
    assert "Blind Cut Depth" in s2.assistant_reply
    assert s2.state.last_valid_model.volume_mm3 == pytest.approx(prev_vol, abs=0.05)


def test_module3_gemini_gateway_retries_fallbacks_and_telemetry(monkeypatch):
    clear_gemini_telemetry()

    # Verify error classifications & secret redaction
    assert classify_gemini_error(RuntimeError("401 API_KEY_INVALID"))[:2] == ("invalid_api_key", False)
    assert classify_gemini_error(RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded"))[:2] == ("quota_exhausted", False)
    assert classify_gemini_error(RuntimeError("503 UNAVAILABLE retry in 0.1s"))[:2] == ("model_unavailable", True)
    dummy_key = "AIza" + "DUMMYKEY12345"
    assert "DUMMYKEY" not in sanitize_gemini_error(f"Error with {dummy_key}")

    # Mock client: 2 transient 503 failures then valid JSON response on 3rd attempt
    mock_client = MagicMock()
    calls = {"n": 0}

    def _side_effect(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise RuntimeError("503 UNAVAILABLE: overloaded retry in 0.05s")
        return SimpleNamespace(
            text='{"template": "shaft", "length": 100.0, "diameter": 20.0}',
            usage_metadata=SimpleNamespace(prompt_token_count=42, candidates_token_count=18, total_token_count=60),
        )

    mock_client.models.generate_content.side_effect = _side_effect
    payload, err, cat = invoke_gemini_structured(
        operation="unit_retry_test",
        contents="test",
        system_instruction="sys",
        response_schema=_GeminiParamPayload,
        client=mock_client,
        models=["gemini-3.5-flash-lite", "gemini-2.5-flash"],
        max_retries_per_model=2,
        base_delay_s=0.01,
    )
    assert err is None and cat is None
    assert payload is not None and payload.length == 100.0
    assert calls["n"] == 3

    # Non-recoverable invalid key MUST NOT retry repeatedly (1 call total)
    bad_client = MagicMock()
    bad_client.models.generate_content.side_effect = RuntimeError("401 API_KEY_INVALID")
    payload2, err2, cat2 = invoke_gemini_structured(
        operation="unit_auth_fail",
        contents="test",
        system_instruction="sys",
        response_schema=_GeminiParamPayload,
        client=bad_client,
        models=["gemini-2.5-flash", "gemini-2.0-flash"],
        max_retries_per_model=2,
    )
    assert payload2 is None and cat2 == "invalid_api_key"
    assert bad_client.models.generate_content.call_count == 1

    hist = get_gemini_telemetry_history(10)
    summ = get_gemini_telemetry_summary()
    assert len(hist) >= 2
    assert summ["total_calls"] >= 2
    assert hist[1]["retry_count"] == 2 and hist[1]["total_tokens"] == 60


def test_module4_async_cad_job_progressive_trace_cancellation_and_complexity():
    # Complexity cap check
    ok, msg, score = check_geometry_complexity(
        TemplateType.CUSTOM_CAD,
        {
            "custom_spec": {
                "part_name": "HugeGrid",
                "primitives": [{"primitive_id": "b", "kind": "box", "length": 200, "width": 200, "height": 20}],
                "features": [{"feature_id": "g", "kind": "linear_hole_pattern", "diameter": 4, "count_x": 20, "count_y": 20}],
            }
        },
    )
    assert ok is False and "144-hole safety cap" in msg

    # Async progressive job execution
    spec = CustomCADSpec(
        part_name="ProgressiveBlock",
        primitives=[SolidPrimitiveSpec(primitive_id="c", kind="cube", length=30, width=30, height=30)],
        features=[
            CADFeatureSpec(feature_id="fil1", kind="fillet", radius=2.0, edge_scope="all"),
            CADFeatureSpec(feature_id="h1", kind="through_hole", diameter=6.0),
        ],
    )
    mgr = CADJobManager(max_workers=1)
    jid = mgr.submit_job(TemplateType.CUSTOM_CAD, "ProgressiveBlock", {"custom_spec": spec.model_dump()}, include_mesh=False, dim_tolerance_mm=0.05)
    st = mgr.wait_for_job(jid, timeout_s=30.0)
    assert st.state == "completed"
    assert st.result is not None and st.result.is_valid
    assert st.result.requested_vs_actual["within_tolerance"] is True
    assert len(st.step_trace) == 3  # base cube + fillet + hole


def test_module5_configurable_dimensional_tolerance_audit():
    m, _ = generate_cad_model(
        TemplateType.SHAFT,
        "TightShaft",
        {"length": 100.0, "diameter": 25.0, "has_keyway": False, "chamfer": 0.0},
        include_mesh=False,
        dim_tolerance_mm=0.01,
    )
    assert m.requested_vs_actual["within_tolerance"] is True
    assert m.requested_vs_actual["tolerance_mm"] == 0.01


def test_module1_ui_2d_calibration_panel_apptest(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.setenv("CADGEN_ENV", "development")
    monkeypatch.setattr(core_storage, "DEFAULT_DB_PATH", tmp_path / "test_conv_cal.db")
    monkeypatch.setattr(app_main, "EXPORTS_ROOT", tmp_path / "exports")

    app_path = Path(__file__).resolve().parent.parent / "app" / "main.py"
    at = AppTest.from_file(str(app_path), default_timeout=60)
    at.run()
    at.sidebar.radio[0].set_value("2D to 3D Converter").run()
    assert not at.exception
    # Inject uncalibrated PNG directly into session_state, rerun to enable button, and verify calibration UI renders cleanly
    at.session_state["conv_source_name"] = "sample.png"
    at.session_state["conv_source_bytes"] = _make_png_bytes("png_rect")
    at.run()
    assert not at.exception
    [b for b in at.button if b.label == "Analyse 2D Geometry"][0].click().run()
    assert not at.exception
    assert at.session_state["conv_geom"].calibration.calibrated is False
    # Click Apply Reference Span Calibration button in UI
    [b for b in at.button if b.label == "Apply Reference Span Calibration"][0].click().run()
    assert not at.exception
    assert at.session_state["conv_geom"].calibration.calibrated is True


def test_module6_real_world_100_case_benchmark_all_buckets():
    summary = run_real_world_benchmarks()
    assert summary["total_cases"] == 100
    assert summary["failed_cases"] == 0, f"Real-world failures: {summary['failures']}"
    assert summary["invalid_geometry_rate_pct"] == 0.0
    assert summary["export_reimport_checked"] == summary["export_reimport_passed"]


def test_prof_26_self_intersecting_and_noisy_contours_handled_cleanly():
    """Verify hairline/text artifacts in multi-contour PNGs are auto-deselected and self-intersecting profiles report clear guidance."""
    # 1. Noisy annotated PNG with primary rectangle + 30 tiny outer text/tick boxes
    img = np.full((600, 800, 3), 255, dtype=np.uint8)
    cv2.rectangle(img, (120, 120), (620, 460), (20, 20, 20), 4)
    for k in range(30):
        x0 = 30 + (k % 15) * 45
        y0 = 25 if k < 15 else 540
        cv2.rectangle(img, (x0, y0), (x0 + 18, y0 + 18), (20, 20, 20), 2)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    geom = analyze_2d_upload("annotated_drawing.png", bytes(buf), reference_target_mm=120.0, extrusion_depth_mm=12.0)
    assert geom.valid_for_cad is True
    model, _ = generate_cad_model(TemplateType.SKETCH_2D, "CleanFromNoisy", structured_geometry_to_params(geom))
    assert model.is_valid and model.volume_mm3 > 0.0

    # 2. Hairpin / CW reversed polygon is auto-repaired into a valid solid
    from core.sketch_cad_builder import build_sketch_cad_workplane
    from core.sketch_schemas import ExtrusionParameters, InputFileMetadata, Profile2D, ScaleCalibration, StructuredGeometry2D

    hairpin_cw = [[0, 0], [0, 30], [15, 30], [15, 15], [15, 30], [40, 30], [40, 0]]
    g_rep = StructuredGeometry2D(
        input_metadata=InputFileMetadata(filename="h.png", file_format="png", file_size_bytes=50),
        calibration=ScaleCalibration(calibrated=True),
        profiles=[Profile2D(profile_id="prof_repaired", role="outer", outer_points=hairpin_cw, area_mm2=1200.0, closed=True)],
        extrusion=ExtrusionParameters(extrusion_depth_mm=10.0),
    )
    wp_rep, _ = build_sketch_cad_workplane(g_rep)
    assert bool(wp_rep.val().isValid()) and float(wp_rep.val().Volume()) == pytest.approx(12000.0, abs=10.0)

    # 3. Explicitly selected bowtie prof_26 raises actionable self-intersection guidance
    g_bad = StructuredGeometry2D(
        input_metadata=InputFileMetadata(filename="bad.png", file_format="png", file_size_bytes=50),
        calibration=ScaleCalibration(calibrated=True),
        profiles=[Profile2D(profile_id="prof_26", role="outer", outer_points=[[0, 0], [20, 0], [0, 20], [20, 20]], area_mm2=200.0, closed=True)],
        extrusion=ExtrusionParameters(extrusion_depth_mm=10.0),
    )
    with pytest.raises(ValueError, match="self-intersecting"):
        build_sketch_cad_workplane(g_bad)
