"""Comprehensive tests for CADGEN AI Conversational CAD Chatbot (Sections 13 & 15)."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from streamlit.testing.v1 import AppTest

import app.main as app_main
import core.chatbot_agent as chatbot_agent
import core.storage as core_storage
from core.auth import AuthUser
from core.cad_engine import generate_cad_model
from core.chatbot_agent import (
    init_new_conversation,
    load_quick_start_template,
    process_chat_message,
)
from core.chatbot_schemas import WELCOME_MESSAGE
from core.chatbot_storage import SQLiteConversationStorage, SupabaseConversationStorage
from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec
from core.exporter import export_all_verified
from core.schemas import TemplateType
from core.validators import validate_parameters


def test_acceptance_1_to_5_plate_holes_thickness_cutout_explain(tmp_path: Path):
    """Sections 15 TESTS 1..5: Create plate w/ 4 holes -> change thickness -> add central cutout -> update hole dia -> explain."""
    state = init_new_conversation(user_id="eng_1")
    assert state.messages[0].content == WELCOME_MESSAGE

    # TEST 1: Create plate 120 x 80 x 10 mm with four holes of 8 mm diameter
    o1 = process_chat_message(
        state,
        "Create a plate 120 x 80 x 10 mm with four holes of 8 mm diameter",
        prefer_gemini=False,
    )
    assert o1.regenerated is True
    m1 = o1.state.last_valid_model
    assert m1 is not None and m1.is_valid
    assert m1.bounding_box.dx == pytest.approx(120.0, abs=0.2)
    assert m1.bounding_box.dy == pytest.approx(80.0, abs=0.2)
    assert m1.bounding_box.dz == pytest.approx(10.0, abs=0.2)
    expected_v1 = (120.0 * 80.0 - 4.0 * math.pi * 16.0) * 10.0
    assert abs(m1.volume_mm3 - expected_v1) < 30.0

    # TEST 2: Change the thickness to 15 mm (same model updated)
    o2 = process_chat_message(o1.state, "Change the thickness to 15 mm", prefer_gemini=False)
    assert o2.regenerated is True
    m2 = o2.state.last_valid_model
    assert m2 is not None and m2.bounding_box.dz == pytest.approx(15.0, abs=0.2)
    expected_v2 = (120.0 * 80.0 - 4.0 * math.pi * 16.0) * 15.0
    assert abs(m2.volume_mm3 - expected_v2) < 40.0

    # TEST 3: Add a central circular cutout of 30 mm diameter
    o3 = process_chat_message(o2.state, "Add a central circular cutout of 30 mm diameter", prefer_gemini=False)
    assert o3.regenerated is True
    m3 = o3.state.last_valid_model
    assert m3 is not None
    expected_v3 = expected_v2 - math.pi * (15.0 ** 2) * 15.0
    assert abs(m3.volume_mm3 - expected_v3) < 60.0

    # TEST 4: Change the hole diameter to 10 mm (updates existing 4 holes, preserves 30 mm cutout, zero extra holes)
    o4 = process_chat_message(o3.state, "Change the hole diameter to 10 mm", prefer_gemini=False)
    assert o4.regenerated is True
    m4 = o4.state.last_valid_model
    assert m4 is not None
    expected_v4 = (120.0 * 80.0 - 4.0 * math.pi * 25.0 - math.pi * 225.0) * 15.0
    assert abs(m4.volume_mm3 - expected_v4) < 65.0

    # Verify template_parameters stayed synchronized with updated custom_spec for Export / Drawing / Workspace sync
    from core.cad_engine import build_cadquery_workplane
    wp_sync, _ = build_cadquery_workplane(o4.state.current_spec.template, o4.state.current_spec.template_parameters)
    assert abs(float(wp_sync.val().Volume()) - expected_v4) < 65.0

    # Feature removal test: remove the central cutout -> returns to v2 adjusted for Ø10 holes
    o_rem = process_chat_message(o4.state, "Remove the central cutout", prefer_gemini=False)
    assert o_rem.regenerated is True
    expected_rem = (120.0 * 80.0 - 4.0 * math.pi * 25.0) * 15.0
    assert abs(o_rem.state.last_valid_model.volume_mm3 - expected_rem) < 50.0

    # TEST 5: Explain the current model WITHOUT regenerating CAD
    rev_count_before = len(o_rem.state.revision_stack)
    o5 = process_chat_message(o_rem.state, "Explain the current model", prefer_gemini=False)
    assert o5.intent == "question"
    assert o5.should_regenerate is False
    assert o5.regenerated is False
    assert len(o5.state.revision_stack) == rev_count_before
    assert "Volume" in o5.assistant_reply


def test_acceptance_6_custom_support_clarification_and_union():
    """Section 15 TEST 6 + Section 6 missing dims: Custom box base + cylindrical vertical support."""
    state = init_new_conversation()
    o1 = process_chat_message(
        state,
        "Create a custom mechanical support with a box base and cylindrical vertical support",
        prefer_gemini=False,
    )
    assert o1.clarification_needed is True
    assert o1.regenerated is False
    assert o1.state.last_valid_model is None
    assert len(o1.state.pending_clarifications) >= 2

    # User answers clarification with explicit dimensions
    o2 = process_chat_message(
        o1.state,
        "Base 100 x 80 x 15 mm, vertical cylinder 40 mm diameter and 70 mm height",
        prefer_gemini=False,
    )
    assert o2.regenerated is True
    m = o2.state.last_valid_model
    assert m is not None and m.is_valid
    assert m.bounding_box.dx == pytest.approx(100.0, abs=0.2)
    assert m.bounding_box.dy == pytest.approx(80.0, abs=0.2)
    assert m.bounding_box.dz == pytest.approx(85.0, abs=0.3)
    expected_vol = 100.0 * 80.0 * 15.0 + math.pi * (20.0 ** 2) * 70.0
    assert abs(m.volume_mm3 - expected_vol) < 120.0


def test_shaft_stepped_chamfer_and_undo_conversation():
    """Section 4 example: Shaft 30x150 -> last 40 mm to 20 mm -> chamfer -> undo revision."""
    state = init_new_conversation()
    o1 = process_chat_message(state, "Create a cylindrical shaft with 30 mm diameter and 150 mm length", prefer_gemini=False)
    assert o1.regenerated is True
    assert o1.state.current_spec.template == TemplateType.SHAFT

    o2 = process_chat_message(o1.state, "Change the last 40 mm to 20 mm diameter", prefer_gemini=False)
    assert o2.regenerated is True
    assert o2.state.current_spec.template == TemplateType.STEPPED_SHAFT
    assert o2.state.current_spec.template_parameters["length_1"] == pytest.approx(110.0)
    assert o2.state.current_spec.template_parameters["diameter_2"] == pytest.approx(20.0)

    o3 = process_chat_message(o2.state, "Add a 2 mm chamfer", prefer_gemini=False)
    assert o3.regenerated is True
    assert o3.state.current_spec.template_parameters["chamfer"] == pytest.approx(2.0)

    # Undo restores Rev 02
    o_undo = process_chat_message(o3.state, "undo", prefer_gemini=False)
    assert o_undo.intent == "revert"
    assert o_undo.state.current_spec.template_parameters["chamfer"] == pytest.approx(0.0)


def test_custom_geometry_primitives_patterns_and_failure_preservation(tmp_path: Path):
    """Tests Section 7 primitives (cone, sphere, extruded polygon, blind hole, slot, pocket, circular pattern, fillet) + preservation on CAD fail."""
    cs = CustomCADSpec(
        part_name="MultiFeatureHub",
        primitives=[
            SolidPrimitiveSpec(primitive_id="base", kind="box", length=140.0, width=100.0, height=16.0),
            SolidPrimitiveSpec(primitive_id="boss", kind="cone", bottom_diameter=60.0, top_diameter=40.0, height=20.0, center=[0.0, 0.0, 16.0]),
            SolidPrimitiveSpec(primitive_id="dome", kind="sphere", diameter=24.0, center=[45.0, 0.0, 16.0]),
        ],
        features=[
            CADFeatureSpec(feature_id="c_pat", kind="circular_hole_pattern", count=6, pcd=80.0, diameter=6.0),
            CADFeatureSpec(feature_id="blind_1", kind="blind_hole", center=[-45.0, 0.0], diameter=10.0, depth=8.0),
            CADFeatureSpec(feature_id="slot_1", kind="slot", center=[-45.0, 25.0], length=22.0, width=8.0),
            CADFeatureSpec(feature_id="pocket_1", kind="pocket", center=[45.0, 28.0], length=18.0, width=14.0, depth=6.0),
            CADFeatureSpec(feature_id="fillet_1", kind="fillet", radius=3.0, edge_scope="vertical"),
        ],
    )
    params = chatbot_agent.custom_spec_to_model_params(cs)
    assert validate_parameters(TemplateType.CUSTOM_CAD, params).is_valid
    model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, "MultiFeatureHub", params)
    assert model.is_valid and model.volume_mm3 > 0

    # All 6 verified exports for CUSTOM_CAD
    bundle, drw = export_all_verified(wp=wp, model=model, export_dir=tmp_path, revision_number=1)
    assert bundle.all_verified is True
    for fmt in ("STEP", "STL", "DXF", "PDF", "PNG"):
        assert bundle.files[fmt].verified is True and bundle.files[fmt].file_size_bytes > 0
    assert bundle.zip_path and Path(bundle.zip_path).exists()
    assert drw.all_dimensions_match is True

    # Invalid modification must preserve last_valid_model
    state = init_new_conversation()
    o1 = process_chat_message(state, "Create a plate 100 x 60 x 10 mm with four holes of 6 mm diameter", prefer_gemini=False)
    valid_model_before = o1.state.last_valid_model
    assert valid_model_before is not None

    o_bad = process_chat_message(o1.state, "Change the thickness to -5 mm", prefer_gemini=False)
    assert o_bad.regenerated is False
    assert o_bad.state.last_valid_model is not None
    assert o_bad.state.last_valid_model.volume_mm3 == valid_model_before.volume_mm3


def test_mocked_gemini_and_failure_fallback(monkeypatch):
    """Tests mocked Gemini structured JSON extraction + invalid JSON / outage fallback."""
    class _GoodModels:
        def generate_content(self, **_kwargs):
            payload = {
                "intent": "new_design",
                "assistant_message": "Creating a precision mounting base via Gemini.",
                "requires_clarification": False,
                "missing_dimensions": [],
                "proposed_changes_summary": ["Box 90x70x12 mm with Ø20 mm central bore"],
                "part_name": "Gemini Mount",
                "target_mode": "custom_cad",
                "custom_primitives": [
                    {"primitive_id": "base", "kind": "box", "length": 90.0, "width": 70.0, "height": 12.0, "center": [0.0, 0.0, 0.0], "anchor": "z_bottom"}
                ],
                "custom_features": [
                    {"feature_id": "center_bore", "kind": "circular_cutout", "center": [0.0, 0.0], "diameter": 20.0}
                ],
                "explicit_items": ["90 x 70 x 12 mm box", "Ø20 mm bore"],
                "interpretation_items": ["Centered XY origin"],
                "default_items": [],
            }
            return SimpleNamespace(text=json.dumps(payload))

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaDummyChatTestKey123456")
    monkeypatch.setattr(chatbot_agent, "_get_gemini_client", lambda: SimpleNamespace(models=_GoodModels()))

    st1 = init_new_conversation()
    out_ok = process_chat_message(st1, "Create a 90x70x12 mount with 20mm center hole", prefer_gemini=True)
    assert out_ok.parser_mode == "gemini"
    assert out_ok.regenerated is True
    assert out_ok.state.last_valid_model.bounding_box.dx == pytest.approx(90.0, abs=0.2)

    # Broken JSON response must gracefully fall back to deterministic engine without raising
    class _BadModels:
        def generate_content(self, **_kwargs):
            return SimpleNamespace(text="{INVALID_JSON_RESPONSE")

    monkeypatch.setattr(chatbot_agent, "_get_gemini_client", lambda: SimpleNamespace(models=_BadModels()))
    out_fb = process_chat_message(out_ok.state, "Change the thickness to 20 mm", prefer_gemini=True)
    assert out_fb.regenerated is True
    assert out_fb.state.last_valid_model.bounding_box.dz == pytest.approx(20.0, abs=0.2)


def test_conversation_persistence_and_user_isolation(tmp_path: Path):
    """Two users must never see or load each other's saved conversations."""
    db_path = tmp_path / "chat_iso.db"
    repo_a = SQLiteConversationStorage(user_id="user_a", db_path=db_path)
    repo_b = SQLiteConversationStorage(user_id="user_b", db_path=db_path)

    st_a = init_new_conversation(user_id="user_a", title="User A Shaft")
    out_a = process_chat_message(st_a, "Create a cylindrical shaft with 20 mm diameter and 100 mm length", prefer_gemini=False)
    repo_a.save_conversation(out_a.state)

    assert len(repo_a.list_conversations()) == 1
    assert repo_b.list_conversations() == []
    assert repo_b.load_conversation(out_a.state.conversation_id) is None
    loaded_a = repo_a.load_conversation(out_a.state.conversation_id)
    assert loaded_a is not None and loaded_a.last_valid_model is not None

    # SupabaseConversationStorage requires authenticated user session
    with pytest.raises(PermissionError):
        SupabaseConversationStorage(AuthUser(user_id="", email="", access_token=""))
    mock_client = MagicMock()
    cloud_repo = SupabaseConversationStorage(
        AuthUser(user_id="uuid-user-a", email="a@cad.ai", access_token="tok", refresh_token="ref"),
        client_factory=lambda *_: mock_client,
    )
    cloud_repo.save_conversation(out_a.state)
    assert mock_client.table.called


def test_acceptance_7_8_quickstart_and_streamlit_chatbot_ui(tmp_path: Path, monkeypatch):
    """Section 15 TESTS 7 & 8: Quick-Start predefined templates + Chatbot AppTest UI + existing pages regression."""
    st_qs = init_new_conversation()
    out_qs = load_quick_start_template(st_qs, TemplateType.SHAFT, {"length": 150.0, "diameter": 30.0, "has_keyway": False, "chamfer": 0.0}, "Quick Shaft")
    assert out_qs.regenerated is True
    assert out_qs.state.last_valid_model.bounding_box.dx == pytest.approx(150.0, abs=0.2)

    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.setenv("CADGEN_ENV", "development")
    monkeypatch.setattr(core_storage, "DEFAULT_DB_PATH", tmp_path / "ui_chat.db")
    monkeypatch.setattr(app_main, "EXPORTS_ROOT", tmp_path / "exports")

    app_path = Path(__file__).resolve().parent.parent / "app" / "main.py"
    at = AppTest.from_file(str(app_path), default_timeout=60).run()
    at.sidebar.radio[0].set_value("CAD Chatbot").run()
    assert not at.exception
    # Load Shaft quick-start in UI
    [b for b in at.button if "Shaft (Ø30" in b.label][0].click().run()
    assert not at.exception
    assert at.session_state["chat_state"].last_valid_model is not None
    # Navigate to 2D-to-3D Converter & AI Text-to-CAD cleanly
    at.sidebar.radio[0].set_value("2D to 3D Converter").run()
    assert not at.exception
    at.sidebar.radio[0].set_value("AI Text-to-CAD").run()
    assert not at.exception


def test_live_gemini_chatbot_integration():
    """Real Gemini API integration test (runs only when GEMINI_API_KEY is configured and reachable)."""
    if not os.getenv("GEMINI_API_KEY", "").strip():
        pytest.skip("GEMINI_API_KEY not configured for live integration test.")

    state = init_new_conversation(user_id="live_test")
    outcome = process_chat_message(
        state,
        "Create a rectangular plate 100 mm length, 50 mm width, 12 mm thickness",
        prefer_gemini=True,
    )
    if outcome.parser_mode != "gemini":
        pytest.skip(f"Live Gemini endpoint unavailable in this environment ({outcome.assistant_reply[:80]}).")
    assert outcome.regenerated is True
    assert outcome.state.last_valid_model is not None
    assert outcome.state.last_valid_model.is_valid
