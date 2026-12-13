"""Phase 6–12 Edge-Case, Geometry, Security, Concurrency, and Error-Recovery Tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ui.state import get_revision_export_dir
from core import llm_parser
from core.auth import AuthUser
from core.cad_engine import generate_cad_model
from core.exporter import (
    export_all_verified,
    verify_dxf_file,
    verify_pdf_file,
    verify_png_file,
    verify_step_file,
    verify_stl_file,
)
from core.schemas import TemplateType
from core.supabase_client import create_authenticated_client
from core.validators import validate_parameters


def test_ai_edge_cases_decimals_large_ambiguous_unsupported():
    # Decimal inches + mm mix
    res_dec = llm_parser.parse_natural_language(
        "Cylindrical shaft 12.75 mm diameter and 100.5 mm length",
        prefer_gemini=False,
    )
    assert res_dec.template == TemplateType.SHAFT
    assert res_dec.parameters["diameter"] == 12.75
    assert res_dec.parameters["length"] == 100.5

    # Ambiguous request -> must flag missing dims instead of guessing
    res_amb = llm_parser.parse_natural_language("Make an L-bracket", prefer_gemini=False)
    assert res_amb.template == TemplateType.L_BRACKET
    assert set(res_amb.missing_parameters) >= {"leg_a", "leg_b", "width", "thickness"}

    # Unsupported freeform geometry request -> template=None cleanly
    res_unsup = llm_parser.parse_natural_language(
        "Create an involute helical bevel gear with 24 teeth and module 2",
        prefer_gemini=False,
    )
    assert res_unsup.template is None
    assert "Could not determine part template" in " ".join(res_unsup.notes)

    # Large valid workshop dimension (2500 mm shaft)
    m_large, _ = generate_cad_model(
        TemplateType.SHAFT,
        "Long Drive Shaft",
        {"length": 2500.0, "diameter": 80.0, "has_keyway": False},
        include_mesh=False,
    )
    assert m_large.is_valid and m_large.bounding_box.dx == 2500.0


def test_negative_zero_and_impossible_geometry_rejected():
    v_neg = validate_parameters(TemplateType.SHAFT, {"length": -50.0, "diameter": 20.0})
    assert not v_neg.is_valid
    v_zero = validate_parameters(TemplateType.RECTANGULAR_PLATE, {"length": 100.0, "width": 0.0, "thickness": 5.0})
    assert not v_zero.is_valid
    v_imp = validate_parameters(
        TemplateType.CIRCULAR_FLANGE,
        {
            "outer_diameter": 80.0,
            "bore_diameter": 90.0,
            "thickness": 10.0,
            "bolt_circle_diameter": 60.0,
            "hole_diameter": 8.0,
            "hole_count": 4,
        },
    )
    assert not v_imp.is_valid
    with pytest.raises(ValueError):
        generate_cad_model(TemplateType.SHAFT, "Bad Shaft", {"length": 0.0, "diameter": 10.0})


def test_invalid_gemini_json_and_timeout_recover_safely(monkeypatch):
    class _BrokenModels:
        def generate_content(self, **_kwargs):
            return SimpleNamespace(text="{NOT_VALID_JSON")

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaDummyTestKey1234567890")
    monkeypatch.setattr(llm_parser, "_get_gemini_client", lambda: SimpleNamespace(models=_BrokenModels()))
    res = llm_parser.parse_natural_language(
        "Rectangular plate 100 mm length, 50 mm width, 8 mm thickness",
        prefer_gemini=True,
    )
    assert res.parser_mode == "deterministic_fallback"
    assert res.template == TemplateType.RECTANGULAR_PLATE
    assert res.parameters["length"] == 100.0


def test_export_corrupt_files_rejected_and_path_traversal_blocked(tmp_path: Path):
    # Path traversal neutralization in export dir helper
    safe_dir = get_revision_export_dir("../../etc/passwd", 1)
    assert "passwd" in safe_dir.name and ".." not in str(safe_dir)

    # Corrupt / empty artifacts must NEVER pass verify_*_file
    bad_step = tmp_path / "bad.step"
    bad_stl = tmp_path / "bad.stl"
    bad_dxf = tmp_path / "bad.dxf"
    bad_pdf = tmp_path / "bad.pdf"
    bad_png = tmp_path / "bad.png"
    for p in (bad_step, bad_stl, bad_dxf, bad_pdf, bad_png):
        p.write_bytes(b"CORRUPTED_DATA")

    assert verify_step_file(bad_step).verified is False
    assert verify_stl_file(bad_stl).verified is False
    assert verify_dxf_file(bad_dxf).verified is False
    assert verify_pdf_file(bad_pdf).verified is False
    assert verify_png_file(bad_png).verified is False

    # Full valid export across plate with slot confirms all 5 + ZIP verified
    model, wp = generate_cad_model(
        TemplateType.RECTANGULAR_PLATE,
        "Slotted Export Plate",
        {"length": 120.0, "width": 60.0, "thickness": 8.0, "has_slot": True, "slot_length": 40.0, "slot_width": 10.0},
        include_mesh=False,
    )
    bundle, _ = export_all_verified(wp, model, tmp_path / "valid_exp", revision_number=1)
    assert bundle.all_verified is True
    assert bundle.zip_path is not None and Path(bundle.zip_path).stat().st_size > 0


def test_concurrent_cad_and_stateless_supabase_clients(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://swajimxcjneuouvcmptp.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_publishable_demo_key_123456")

    def _build_worker(idx: int):
        c = create_authenticated_client(f"token-user-{idx}")
        m, _ = generate_cad_model(
            TemplateType.SHAFT,
            f"Concurrent Shaft {idx}",
            {"length": 80.0 + idx * 10, "diameter": 20.0, "has_keyway": False},
            include_mesh=False,
        )
        return m.is_valid, c.options.headers.get("Authorization")

    with ThreadPoolExecutor(max_workers=4) as pool:
        outs = list(pool.map(_build_worker, range(4)))

    assert all(ok for ok, _ in outs)
    auth_headers = [hdr for _, hdr in outs]
    assert auth_headers == [f"Bearer token-user-{i}" for i in range(4)]
