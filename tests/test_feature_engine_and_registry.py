"""Comprehensive test suite for CADGEN AI Feature Registry, Compositional B-Rep Engine,
Conversational Sequence + Undo/Redo, 106-Case Benchmarks, Exports, and UI Feature Tools.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import app.main as app_main
import core.storage as core_storage
from benchmarks.run_feature_benchmarks import run_feature_benchmarks
from core.cad_engine import generate_cad_model
from core.chatbot_agent import (
    init_new_conversation,
    process_chat_message,
    redo_revision,
    undo_revision,
)
from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec
from core.exporter import export_all_verified
from core.feature_registry import (
    FEATURE_REGISTRY,
    build_feature_spec_from_registry,
    make_custom_spec_with_primitive,
)
from core.schemas import TemplateType


def test_all_registered_primitives_and_mechanical_components_generate_valid_solids():
    """Verify every primitive and simplified component in core/feature_registry builds valid B-Rep."""
    prim_ids = [k for k, d in FEATURE_REGISTRY.items() if d.operation_role == "primitive"]
    assert len(prim_ids) >= 20
    for pid in prim_ids:
        defn = FEATURE_REGISTRY[pid]
        spec = make_custom_spec_with_primitive(pid, {})
        model, _ = generate_cad_model(
            TemplateType.CUSTOM_CAD,
            defn.display_name,
            {"custom_spec": spec.model_dump()},
            include_mesh=False,
        )
        assert model.is_valid is True, pid
        assert model.volume_mm3 > 0.0, pid
        assert model.face_count > 0 and model.edge_count > 0, pid
        if defn.category == "Mechanical Components (Simplified)":
            assert spec.is_simplified_component is True
            assert spec.standards_note != ""


def test_all_registered_hole_edge_and_advanced_features_execute_reliably():
    """Verify every modification feature (holes, pockets, counterbore, countersink, keyway, fillet, shell, patterns)."""
    feat_ids = [k for k, d in FEATURE_REGISTRY.items() if d.operation_role == "feature"]
    assert len(feat_ids) >= 18
    for fid in feat_ids:
        if fid == "keyway":
            spec = make_custom_spec_with_primitive("cylinder", {"diameter": 32.0, "height": 60.0})
        elif fid == "groove":
            spec = make_custom_spec_with_primitive("cylinder", {"diameter": 60.0, "height": 20.0})
        elif fid == "mirror":
            spec = make_custom_spec_with_primitive("box", {"length": 30.0, "width": 20.0, "height": 15.0})
            spec.primitives[0].center = [20.0, 0.0, 0.0]
        else:
            spec = make_custom_spec_with_primitive("box", {"length": 80.0, "width": 60.0, "height": 25.0})

        feat = build_feature_spec_from_registry(fid, {}, f"test_{fid}")
        spec.features.append(feat)
        model, _ = generate_cad_model(
            TemplateType.CUSTOM_CAD,
            f"Test_{fid}",
            {"custom_spec": spec.model_dump()},
            include_mesh=False,
        )
        assert model.is_valid is True, fid
        assert model.volume_mm3 > 0.0, fid


def test_boolean_union_cut_and_intersect():
    for op in ("union", "cut", "intersect"):
        spec = CustomCADSpec(
            part_name=f"Bool_{op}",
            primitives=[
                SolidPrimitiveSpec(primitive_id="b1", kind="box", operation="union", length=40, width=40, height=30),
                SolidPrimitiveSpec(primitive_id="c1", kind="cylinder", operation=op, diameter=24, height=40, center=[8, 0, -5]),
            ],
        )
        model, _ = generate_cad_model(TemplateType.CUSTOM_CAD, spec.part_name, {"custom_spec": spec.model_dump()}, include_mesh=False)
        assert model.is_valid and model.volume_mm3 > 0.0


def test_requested_vs_actual_geometry_accuracy():
    spec = make_custom_spec_with_primitive("cube", {"length": 30.0})
    model, _ = generate_cad_model(TemplateType.CUSTOM_CAD, "30mm Cube", {"custom_spec": spec.model_dump()}, include_mesh=False)
    rva = model.requested_vs_actual
    assert rva["requested_mm"] == {"dx": 30.0, "dy": 30.0, "dz": 30.0}
    assert rva["abs_delta_mm"]["dx"] == pytest.approx(0.0, abs=0.01)
    assert model.volume_mm3 == pytest.approx(27000.0, abs=0.1)


def test_conversational_5_step_cad_sequence_plus_undo_redo_and_list_features():
    """Exact Phase 3 sequence:
    30 mm cube -> R3 fillet all edges -> Ø5 central through-hole -> 10x5 top pocket -> height 40 mm
    followed by Undo -> Redo -> List Features (without regeneration).
    """
    state = init_new_conversation()
    turns = [
        ("Create a 30 mm cube.", (30.0, 30.0, 30.0)),
        ("Apply a 3 mm fillet to all edges.", (30.0, 30.0, 30.0)),
        ("Add a 5 mm central through-hole.", (30.0, 30.0, 30.0)),
        ("Add a 10 x 5 mm rectangular pocket on the top face.", (30.0, 30.0, 30.0)),
        ("Change the cube height to 40 mm.", (30.0, 30.0, 40.0)),
    ]
    prev_vol = None
    for idx, (prompt, exp_bbox) in enumerate(turns, 1):
        outcome = process_chat_message(state, prompt, prefer_gemini=False)
        state = outcome.state
        assert outcome.regenerated is True, f"Turn {idx} did not regenerate: {outcome.assistant_reply}"
        assert outcome.error_message is None
        m = state.last_valid_model
        assert m is not None and m.is_valid
        assert (round(m.bounding_box.dx, 2), round(m.bounding_box.dy, 2), round(m.bounding_box.dz, 2)) == exp_bbox
        if idx in (2, 3, 4):
            assert m.volume_mm3 < prev_vol, f"Cut/fillet on turn {idx} should reduce solid volume."
        elif idx == 5:
            assert m.volume_mm3 > prev_vol, "Increasing cube height to 40 mm should increase volume."
        prev_vol = m.volume_mm3

    # Verify list features does NOT trigger regeneration
    list_out = process_chat_message(state, "list features", prefer_gemini=False)
    assert list_out.should_regenerate is False
    assert "Fillet R3 mm" in list_out.assistant_reply

    # Undo restores height=30 mm; Redo restores height=40 mm
    undo_out = undo_revision(list_out.state)
    assert undo_out.regenerated is True
    assert undo_out.state.last_valid_model.bounding_box.dz == pytest.approx(30.0, abs=0.05)

    redo_out = redo_revision(undo_out.state)
    assert redo_out.regenerated is True
    assert redo_out.state.last_valid_model.bounding_box.dz == pytest.approx(40.0, abs=0.05)


def test_missing_dimension_clarification_and_impossible_fillet_rejection():
    # Missing cube dimension must trigger clarification without inventing geometry
    st1 = init_new_conversation()
    out_missing = process_chat_message(st1, "Create a cube", prefer_gemini=False)
    assert out_missing.clarification_needed is True
    assert out_missing.regenerated is False
    assert out_missing.state.last_valid_model is None

    # Impossible fillet R20 mm on 30 mm cube must fail safely & preserve Rev 01
    out_cube = process_chat_message(init_new_conversation(), "Create a 30 mm cube", prefer_gemini=False)
    assert out_cube.regenerated is True
    out_bad = process_chat_message(out_cube.state, "Apply a 20 mm fillet to all edges", prefer_gemini=False)
    assert out_bad.regenerated is False
    assert out_bad.error_message is not None
    assert out_bad.state.last_valid_model.volume_mm3 == pytest.approx(27000.0, abs=0.1)


def test_compositional_part_all_6_exports_verified(tmp_path: Path):
    spec = make_custom_spec_with_primitive("cube", {"length": 30.0})
    spec.features.append(CADFeatureSpec(feature_id="fillet_1", kind="fillet", radius=2.0, edge_scope="all"))
    spec.features.append(CADFeatureSpec(feature_id="hole_1", kind="through_hole", diameter=6.0, center=[0.0, 0.0]))
    model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, "ExportTestBlock", {"custom_spec": spec.model_dump()})
    bundle, _ = export_all_verified(wp=wp, model=model, export_dir=tmp_path, revision_number=1)
    for fmt in ("STEP", "STL", "DXF", "PDF", "PNG"):
        assert bundle.files[fmt].verified is True, fmt
        assert bundle.files[fmt].file_size_bytes > 0, fmt
    assert bundle.all_verified is True and bundle.zip_path and bundle.zip_size_bytes > 0


def test_feature_benchmark_106_cases_all_pass():
    summary = run_feature_benchmarks()
    assert summary["total_cases"] >= 100
    assert summary["failed_cases"] == 0, f"Benchmark failures: {summary['failures']}"
    assert summary["overall_pass_rate_pct"] == 100.0


def test_ui_feature_tools_and_chatbot_redo_apptest(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.setenv("CADGEN_ENV", "development")
    monkeypatch.setattr(core_storage, "DEFAULT_DB_PATH", tmp_path / "test_ft_ui.db")
    monkeypatch.setattr(app_main, "EXPORTS_ROOT", tmp_path / "exports")

    app_path = Path(__file__).resolve().parent.parent / "app" / "main.py"
    at = AppTest.from_file(str(app_path), default_timeout=60)
    at.run()
    assert not at.exception

    # Navigate to CAD Feature Tools
    at.sidebar.radio[0].set_value("CAD Feature Tools").run()
    assert not at.exception
    create_btn = [b for b in at.button if b.label == "Generate Solid from Registry"][0]
    create_btn.click().run()
    assert not at.exception
    assert at.session_state["active_model"].is_valid is True

    # Apply Through Hole feature directly on the generated cube
    apply_btn = [b for b in at.button if "Apply " in b.label][0]
    apply_btn.click().run()
    assert not at.exception
    assert at.session_state["active_model"].volume_mm3 < 27000.0

    # Switch to CAD Chatbot and test multi-turn + Undo / Redo buttons (force offline deterministic chat via checkbox)
    at.sidebar.radio[0].set_value("CAD Chatbot").run()
    assert not at.exception
    try:
        at.checkbox(key="chat_prefer_gemini").set_value(False).run()
    except Exception:
        pass
    at.text_input(key="chat_user_input").set_value("Create a 30 mm cube.")
    [b for b in at.button if b.label == "Send"][0].click().run()
    assert not at.exception
    at.text_input(key="chat_user_input").set_value("Change the cube height to 40 mm.")
    [b for b in at.button if b.label == "Send"][0].click().run()
    assert not at.exception
    assert at.session_state["chat_state"].last_valid_model.bounding_box.dz == pytest.approx(40.0, abs=0.1)

    undo_btn = [b for b in at.button if b.label == "Undo"][0]
    undo_btn.click().run()
    assert not at.exception
    assert at.session_state["chat_state"].last_valid_model.bounding_box.dz == pytest.approx(30.0, abs=0.1)

    redo_btn = [b for b in at.button if b.label == "Redo"][0]
    redo_btn.click().run()
    assert not at.exception
    assert at.session_state["chat_state"].last_valid_model.bounding_box.dz == pytest.approx(40.0, abs=0.1)


def test_live_gemini_chat_feature_extraction_integration():
    """Live Gemini API integration check (runs only when GEMINI_API_KEY is present and reachable)."""
    from core.llm_parser import _get_gemini_client

    if _get_gemini_client() is None:
        pytest.skip("Live Gemini test requires GEMINI_API_KEY")

    st = init_new_conversation()
    out = process_chat_message(st, "Create a 25 mm cube", prefer_gemini=True)
    if out.parser_mode != "gemini":
        pytest.skip(f"Live Gemini endpoint transiently unavailable ({out.assistant_reply[:80]})")
    assert not out.error_message
    assert out.state.last_valid_model is not None and out.state.last_valid_model.is_valid is True
    bb = out.state.last_valid_model.bounding_box
    assert bb.dx == pytest.approx(25.0, abs=0.2)
    assert bb.dy == pytest.approx(25.0, abs=0.2)
    assert bb.dz == pytest.approx(25.0, abs=0.2)
