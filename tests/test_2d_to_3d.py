"""Stage 7 Comprehensive Tests for CADGEN AI 2D-to-3D Converter.

Covers all 18 Stage 7 requirements:
1-5: Rectangle, Circle, L-profile, Profile with holes, Multiple closed profiles -> 3D
6-8: DXF parsing, OpenCV image contour extraction, PyMuPDF PDF vector/raster processing
9-14: Scale calibration, Missing dims, Open contours, Multi-view reconstruction, User correction, Invalid geometry
15-16: STEP + STL (+ DXF/PDF/PNG/ZIP) verified exports
17-18: Streamlit AppTest navigation & SQLite/Supabase persistence round-trip
"""

from __future__ import annotations

import io
import math
from pathlib import Path
from unittest.mock import MagicMock

import ezdxf
import pymupdf as fitz
import numpy as np
import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

import app.main as app_main
import core.storage as core_storage
from core.cad_engine import generate_cad_model
from core.exporter import export_all_verified
from core.multiview_reconstructor import analyze_multiview_drawing
from core.revisions import build_revision_record
from core.schemas import ProjectRecord, TemplateType
from core.sketch_analyzer import analyze_2d_upload, validate_upload_bytes
from core.sketch_cad_builder import structured_geometry_to_params
from core.storage import ProjectStorage
from core.validators import validate_parameters


def _make_dxf(draw_fn, insunits: int = 4) -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = insunits
    draw_fn(doc.modelspace())
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _make_png(draw_fn, size=(320, 240)) -> bytes:
    import cv2

    canvas = np.full((size[1], size[0], 3), 255, dtype=np.uint8)
    draw_fn(canvas, cv2)
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    return bytes(buf)


def _make_vector_pdf(draw_fn) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    draw_fn(page)
    raw = doc.tobytes()
    doc.close()
    return raw


def test_01_02_03_rectangle_circle_l_profile_dxf_to_3d():
    # 1. Rectangle 80 x 50 mm extruded 10 mm -> volume 40,000 mm3
    rect_dxf = _make_dxf(lambda msp: msp.add_lwpolyline([(0, 0), (80, 0), (80, 50), (0, 50)], close=True))
    g_rect = analyze_2d_upload("rect.dxf", rect_dxf, extrusion_depth_mm=10.0)
    assert g_rect.valid_for_cad is True
    assert g_rect.profiles[0].shape_kind == "rectangle"
    m_rect, _ = generate_cad_model(TemplateType.SKETCH_2D, "Rect", structured_geometry_to_params(g_rect))
    assert m_rect.is_valid and abs(m_rect.volume_mm3 - 40000.0) < 5.0

    # 2. Circle R=25 mm extruded 12 mm -> volume pi*25^2*12 = 23561.94 mm3
    circ_dxf = _make_dxf(lambda msp: msp.add_circle((0, 0), radius=25.0))
    g_circ = analyze_2d_upload("circle.dxf", circ_dxf, extrusion_depth_mm=12.0)
    assert g_circ.valid_for_cad is True
    assert g_circ.profiles[0].shape_kind == "circle"
    m_circ, _ = generate_cad_model(TemplateType.SKETCH_2D, "Disc", structured_geometry_to_params(g_circ))
    assert m_circ.is_valid and abs(m_circ.volume_mm3 - math.pi * 625.0 * 12.0) < 25.0

    # 3. L-profile (80x60 outer minus 68x48 notch) -> area = 80*12 + 48*12 = 1536, depth 8 -> vol 12288 mm3
    l_dxf = _make_dxf(
        lambda msp: msp.add_lwpolyline([(0, 0), (80, 0), (80, 12), (12, 12), (12, 60), (0, 60)], close=True)
    )
    g_l = analyze_2d_upload("l_prof.dxf", l_dxf, extrusion_depth_mm=8.0)
    assert g_l.valid_for_cad is True
    assert g_l.profiles[0].shape_kind == "l_profile"
    m_l, _ = generate_cad_model(TemplateType.SKETCH_2D, "LProf", structured_geometry_to_params(g_l))
    assert m_l.is_valid and abs(m_l.volume_mm3 - 12288.0) < 5.0


def test_04_05_profile_with_holes_and_multiple_closed_profiles():
    # 4. Plate 100 x 60 mm with 2 through holes (Dia 10 mm each), depth 10 mm
    plate_holes = _make_dxf(
        lambda msp: (
            msp.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True),
            msp.add_circle((25, 30), radius=5.0),
            msp.add_circle((75, 30), radius=5.0),
        )
    )
    g_ph = analyze_2d_upload("plate_holes.dxf", plate_holes, extrusion_depth_mm=10.0)
    assert len([p for p in g_ph.profiles if p.role == "outer"]) == 1
    assert len(g_ph.holes) == 2
    expected_vol = (6000.0 - 2.0 * math.pi * 25.0) * 10.0
    m_ph, _ = generate_cad_model(TemplateType.SKETCH_2D, "PlateHoles", structured_geometry_to_params(g_ph))
    assert m_ph.is_valid and abs(m_ph.volume_mm3 - expected_vol) < 35.0

    # 5. Multiple separate closed profiles (two 20x20 pads side-by-side) extruded 5 mm -> vol ~ 4000 mm3
    multi_dxf = _make_dxf(
        lambda msp: (
            msp.add_lwpolyline([(0, 0), (20, 0), (20, 20), (0, 20)], close=True),
            msp.add_lwpolyline([(40, 0), (60, 0), (60, 20), (40, 20)], close=True),
        )
    )
    g_multi = analyze_2d_upload("multi.dxf", multi_dxf, extrusion_depth_mm=5.0)
    assert sum(1 for p in g_multi.profiles if p.role == "outer") == 2
    m_multi, _ = generate_cad_model(TemplateType.SKETCH_2D, "Multi", structured_geometry_to_params(g_multi))
    assert m_multi.is_valid and abs(m_multi.volume_mm3 - 4000.0) < 10.0


def test_06_07_08_dxf_image_contour_and_pdf_processing():
    # 6. Chained LINE + ARC DXF entities + DIMENSION entity
    def draw_lines(msp):
        msp.add_line((0, 0), (50, 0))
        msp.add_line((50, 0), (50, 30))
        msp.add_line((50, 30), (0, 30))
        msp.add_line((0, 30), (0, 0))
        msp.add_linear_dim(base=(25, -8), p1=(0, 0), p2=(50, 0)).render()

    chained_dxf = _make_dxf(draw_lines)
    g_chain = analyze_2d_upload("chained.dxf", chained_dxf, extrusion_depth_mm=6.0)
    assert g_chain.valid_for_cad is True
    assert g_chain.profiles[0].bounds_mm["width"] == pytest.approx(50.0, abs=0.2)

    # 7. OpenCV image contour extraction (dark plate with circular hole on white background)
    img_bytes = _make_png(
        lambda c, cv2: (
            cv2.rectangle(c, (40, 40), (280, 180), (0, 0, 0), -1),
            cv2.circle(c, (160, 110), 25, (255, 255, 255), -1),
        )
    )
    # Without calibration must block CAD; with reference_target_mm=120.0 must extract calibrated plate + hole
    g_img_uncal = analyze_2d_upload("plate.png", img_bytes, extrusion_depth_mm=8.0)
    assert g_img_uncal.calibration.calibrated is False
    assert "scale_calibration" in g_img_uncal.missing_parameters

    g_img_cal = analyze_2d_upload("plate.png", img_bytes, reference_target_mm=120.0, extrusion_depth_mm=8.0)
    assert g_img_cal.parser_mode == "opencv_contour"
    assert g_img_cal.calibration.calibrated is True
    assert g_img_cal.valid_for_cad is True
    assert len(g_img_cal.holes) >= 1
    m_img, _ = generate_cad_model(TemplateType.SKETCH_2D, "ImgPlate", structured_geometry_to_params(g_img_cal))
    assert m_img.is_valid and m_img.bounding_box.dx == pytest.approx(120.0, abs=2.5)

    # 8. PyMuPDF vector PDF processing + text annotations
    pdf_bytes = _make_vector_pdf(
        lambda page: (
            page.draw_rect(fitz.Rect(60, 60, 260, 160), color=(0, 0, 0), width=1.5),
            page.insert_text((70, 50), "WIDTH 100 mm THICK 10 mm"),
        )
    )
    g_pdf = analyze_2d_upload("sheet.pdf", pdf_bytes, reference_target_mm=100.0, extrusion_depth_mm=10.0)
    assert g_pdf.parser_mode == "pdf_vector"
    assert len(g_pdf.detected_dimensions) >= 1
    assert g_pdf.valid_for_cad is True
    m_pdf, _ = generate_cad_model(TemplateType.SKETCH_2D, "PdfPlate", structured_geometry_to_params(g_pdf))
    assert m_pdf.is_valid and abs(m_pdf.bounding_box.dx - 100.0) < 1.0


def test_09_10_11_scale_missing_dims_and_open_contours():
    # 9. Scale calibration: 2 inch x 1 inch DXF -> 50.8 x 25.4 mm
    inch_dxf = _make_dxf(lambda msp: msp.add_lwpolyline([(0, 0), (2, 0), (2, 1), (0, 1)], close=True), insunits=1)
    g_in = analyze_2d_upload("inch_rect.dxf", inch_dxf, extrusion_depth_mm=5.0)
    assert g_in.calibration.source_unit == "inch"
    assert g_in.profiles[0].bounds_mm["width"] == pytest.approx(50.8, abs=0.1)

    # 10. Missing extrusion depth must be flagged & rejected before CAD generation
    rect_dxf = _make_dxf(lambda msp: msp.add_lwpolyline([(0, 0), (40, 0), (40, 20), (0, 20)], close=True))
    g_missing = analyze_2d_upload("rect_no_depth.dxf", rect_dxf, extrusion_depth_mm=None)
    assert g_missing.valid_for_cad is False
    assert "extrusion_depth" in g_missing.missing_parameters
    with pytest.raises(ValueError):
        generate_cad_model(TemplateType.SKETCH_2D, "MissingDepth", structured_geometry_to_params(g_missing))

    # 11. Open contours must trigger open_contour warning & block CAD
    open_dxf = _make_dxf(lambda msp: (msp.add_line((0, 0), (50, 0)), msp.add_line((50, 0), (50, 30))))
    g_open = analyze_2d_upload("open.dxf", open_dxf, extrusion_depth_mm=10.0)
    assert g_open.valid_for_cad is False
    assert any("Open contour" in w for w in g_open.reconstruction_warnings)
    val_open = validate_parameters(TemplateType.SKETCH_2D, structured_geometry_to_params(g_open))
    assert val_open.is_valid is False


def test_12_13_14_multiview_corrections_and_invalid_geometry():
    # 12. Multi-view deterministic reconstruction of a Circular Flange (Top DXF + Side DXF for thickness=12mm)
    def draw_flange(msp):
        msp.add_circle((0, 0), radius=55.0)
        msp.add_circle((0, 0), radius=16.0)
        for i in range(6):
            a = 2.0 * math.pi * i / 6.0
            msp.add_circle((40.0 * math.cos(a), 40.0 * math.sin(a)), radius=4.25)

    top_dxf = _make_dxf(draw_flange)
    side_dxf = _make_dxf(lambda msp: msp.add_lwpolyline([(0, 0), (110, 0), (110, 12), (0, 12)], close=True))
    mv = analyze_multiview_drawing(
        primary_filename="flange_top.dxf",
        primary_bytes=top_dxf,
        side_filename="flange_front.dxf",
        side_bytes=side_dxf,
        prefer_gemini=False,
    )
    assert mv.matched_template == TemplateType.CIRCULAR_FLANGE
    assert mv.valid_for_cad is True
    assert mv.template_parameters["thickness"] == pytest.approx(12.0, abs=0.1)
    m_mv, _ = generate_cad_model(TemplateType.CIRCULAR_FLANGE, "FlangeMV", mv.template_parameters)
    assert m_mv.is_valid and abs(m_mv.bounding_box.dx - 110.0) < 0.2

    # 13. User dimension correction (change extrusion depth 10 -> 20 doubles volume)
    rect_dxf = _make_dxf(lambda msp: msp.add_lwpolyline([(0, 0), (50, 0), (50, 20), (0, 20)], close=True))
    g_corr = analyze_2d_upload("corr.dxf", rect_dxf, extrusion_depth_mm=10.0)
    p10 = structured_geometry_to_params(g_corr)
    m10, _ = generate_cad_model(TemplateType.SKETCH_2D, "C10", p10)
    p20 = dict(p10)
    p20["extrusion_depth"] = 20.0
    m20, _ = generate_cad_model(TemplateType.SKETCH_2D, "C20", p20)
    assert abs(m20.volume_mm3 - 2.0 * m10.volume_mm3) < 5.0

    # 14. Invalid geometry & security checks (oversized fillet, fake PNG magic header, bad extension)
    p_bad_fillet = dict(p10)
    p_bad_fillet["fillet_radius"] = 500.0
    with pytest.raises(ValueError):
        generate_cad_model(TemplateType.SKETCH_2D, "BadFillet", p_bad_fillet)

    with pytest.raises(ValueError):
        validate_upload_bytes("malware.exe", b"MZ\x90\x00")
    with pytest.raises(ValueError):
        validate_upload_bytes("fake.png", b"NOT_A_PNG_HEADER")


def test_15_16_step_stl_dxf_pdf_png_zip_exports(tmp_path: Path):
    plate_dxf = _make_dxf(
        lambda msp: (
            msp.add_lwpolyline([(0, 0), (90, 0), (90, 50), (0, 50)], close=True),
            msp.add_circle((45, 25), radius=8.0),
        )
    )
    geom = analyze_2d_upload("export_plate.dxf", plate_dxf, extrusion_depth_mm=10.0)
    params = structured_geometry_to_params(geom)
    model, wp = generate_cad_model(TemplateType.SKETCH_2D, "ExportPlate2D", params)
    bundle, drw = export_all_verified(wp=wp, model=model, export_dir=tmp_path, revision_number=1)

    assert bundle.all_verified is True
    for fmt in ("STEP", "STL", "DXF", "PDF", "PNG"):
        assert bundle.files[fmt].verified is True
        assert bundle.files[fmt].file_size_bytes > 0
    assert bundle.zip_path and Path(bundle.zip_path).exists() and bundle.zip_size_bytes > 0
    assert drw.all_dimensions_match is True


def test_17_18_ui_navigation_and_persistence_regression(tmp_path: Path, monkeypatch):
    # SQLite project save & reload round-trip for SKETCH_2D
    plate_dxf = _make_dxf(lambda msp: msp.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True))
    geom = analyze_2d_upload("saved_part.dxf", plate_dxf, extrusion_depth_mm=8.0)
    rev, model, _, _ = build_revision_record(
        1, "2D-to-3D test", TemplateType.SKETCH_2D, "Saved2DPart", structured_geometry_to_params(geom)
    )

    store = ProjectStorage(tmp_path / "test2d.db")
    proj = store.create_project("Saved2DPart", rev)
    loaded = store.get_project(proj.project_id)
    assert loaded is not None
    assert loaded.revisions[0].template == TemplateType.SKETCH_2D
    rebuilt, _ = generate_cad_model(loaded.revisions[0].template, loaded.name, loaded.revisions[0].parameters)
    assert rebuilt.is_valid and abs(rebuilt.volume_mm3 - 19200.0) < 5.0

    # Mock SupabaseProjectStorage row deserialization check
    from core.cloud_storage import SupabaseProjectStorage
    from core.auth import AuthUser

    dummy_user = AuthUser(user_id="u-1", email="u@cad.ai", full_name="Eng", access_token="tok", refresh_token="ref")
    cloud = SupabaseProjectStorage(dummy_user, client_factory=lambda *_: MagicMock())
    row_proj = cloud._row_to_project(
        {"id": "p-uuid", "project_name": "Saved2DPart", "part_type": "sketch_2d", "current_revision": 1},
        [
            {
                "revision_number": 1,
                "parameters": rev.parameters,
                "volume": rev.volume_mm3,
                "surface_area": rev.surface_area_mm2,
                "bounding_box": rev.bounding_box.model_dump(),
                "feature_summary": rev.feature_summary,
                "change_description": rev.instruction,
                "confirmed": True,
            }
        ],
    )
    assert isinstance(row_proj, ProjectRecord)
    assert row_proj.revisions[0].template == TemplateType.SKETCH_2D

    # Streamlit UI AppTest: open 2D to 3D Converter page, load sample DXF, analyse & generate 3D
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.setenv("CADGEN_ENV", "development")
    monkeypatch.setattr(core_storage, "DEFAULT_DB_PATH", tmp_path / "ui2d.db")
    monkeypatch.setattr(app_main, "EXPORTS_ROOT", tmp_path / "exports")

    app_path = Path(__file__).resolve().parent.parent / "app" / "main.py"
    at = AppTest.from_file(str(app_path), default_timeout=60).run()
    at.sidebar.radio[0].set_value("2D to 3D Converter").run()
    assert not at.exception
    [b for b in at.button if "Mounting Plate DXF" in b.label][0].click().run()
    assert not at.exception
    [b for b in at.button if b.label == "Analyse 2D Geometry"][0].click().run()
    assert not at.exception
    assert at.session_state["conv_geom"] is not None
    [b for b in at.button if "Generate Verified 3D CAD Model" in b.label][0].click().run()
    assert not at.exception
    assert at.session_state["active_model"] is not None


def test_19_spline_warning_blind_holes_and_concurrency_guard():
    import concurrent.futures
    from app.pages.converter_2d_to_3d import _safe_error_text

    # DXF SPLINE entity triggers clear unsupported warning alongside valid rectangle
    spline_dxf = _make_dxf(
        lambda msp: (
            msp.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True),
            msp.add_spline([(5, 5), (20, 25), (40, 10)]),
        )
    )
    g_sp = analyze_2d_upload("with_spline.dxf", spline_dxf, extrusion_depth_mm=10.0)
    assert any("SPLINE" in w for w in g_sp.reconstruction_warnings)
    assert g_sp.valid_for_cad is True

    # Blind hole subtracts partial depth cleanly (volume > through-hole plate)
    plate_h = _make_dxf(
        lambda msp: (
            msp.add_lwpolyline([(0, 0), (80, 0), (80, 50), (0, 50)], close=True),
            msp.add_circle((40, 25), radius=6.0),
        )
    )
    g_bh = analyze_2d_upload("blind_hole.dxf", plate_h, extrusion_depth_mm=10.0)
    g_bh.holes[0].depth_mode = "blind"
    g_bh.holes[0].depth_mm = 4.0
    m_bh, _ = generate_cad_model(TemplateType.SKETCH_2D, "BlindPlate", structured_geometry_to_params(g_bh))
    expected_blind = 40000.0 - math.pi * 36.0 * 4.0
    assert m_bh.is_valid and abs(m_bh.volume_mm3 - expected_blind) < 25.0

    # Safe path sanitization & concurrent CAD serialization
    cleaned = _safe_error_text(RuntimeError(r"Failed reading D:\secret\local\file.dxf or /app/tmp/x.step"))
    assert "D:\\" not in cleaned and "/app/tmp" not in cleaned
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        vols = [
            f.result()[0].volume_mm3
            for f in [
                ex.submit(generate_cad_model, TemplateType.SKETCH_2D, f"T{i}", structured_geometry_to_params(g_sp))
                for i in range(3)
            ]
        ]
    assert all(abs(v - 24000.0) < 5.0 for v in vols)
