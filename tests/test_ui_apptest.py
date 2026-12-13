"""Streamlit AppTest verification across all 8 UI pages and demo workflow (isolated to tmp_path)."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

import app.main as app_main
import core.storage as core_storage


def test_streamlit_ui_end_to_end_pages(tmp_path: Path, monkeypatch):
    # Isolate SQLite DB and exports to tmp_path and force local offline dev mode for isolated UI E2E test
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.setenv("CADGEN_ENV", "development")
    monkeypatch.setattr(core_storage, "DEFAULT_DB_PATH", tmp_path / "test_ui.db")
    monkeypatch.setattr(app_main, "EXPORTS_ROOT", tmp_path / "exports")

    app_path = Path(__file__).resolve().parent.parent / "app" / "main.py"
    at = AppTest.from_file(str(app_path), default_timeout=60)
    at.run()
    assert not at.exception

    # 1. Incomplete prompt on AI Text-to-CAD page must flag missing keyway dims
    at.text_area[0].set_value(
        "Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway"
    ).run()
    extract_btn = [b for b in at.button if b.label == "Extract Parameters"][0]
    extract_btn.click().run()
    assert not at.exception

    # Generate button must remain disabled while keyway_depth/length/offset are missing
    gen_btn = [b for b in at.button if b.label == "Generate 3D CAD Model"][0]
    assert gen_btn.disabled is True

    # 2. Supply missing keyway dimensions directly via UI text inputs
    at.text_input(key="param_text_shaft_keyway_depth").set_value("3").run()
    at.text_input(key="param_text_shaft_keyway_length").set_value("40").run()
    at.text_input(key="param_text_shaft_keyway_offset").set_value("15").run()
    gen_btn = [b for b in at.button if b.label == "Generate 3D CAD Model"][0]
    assert gen_btn.disabled is False
    gen_btn.click().run()
    assert not at.exception
    assert at.session_state["active_model"] is not None
    assert at.session_state["active_revision"].revision_number == 1

    # 3. Navigate through Dashboard, 3D Model Viewer, Engineering Drawing, Design Rule Checker
    for page_name in ["Dashboard", "3D Model Viewer", "Engineering Drawing", "Design Rule Checker"]:
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Exception on page {page_name}: {at.exception}"

    # 4. Revision Comparison: preview + confirm Rev 02
    at.sidebar.radio[0].set_value("Revision Comparison").run()
    assert not at.exception
    at.text_input[0].set_value("increase length to 120 mm, keep diameter").run()
    preview_btn = [b for b in at.button if "Preview Revision Diff" in b.label][0]
    preview_btn.click().run()
    assert not at.exception
    assert at.session_state["pending_revision"] is not None
    assert at.session_state["pending_revision"].parameters["length"] == 120.0

    confirm_btn = [b for b in at.button if "Confirm & Save Rev 02" in b.label][0]
    confirm_btn.click().run()
    assert not at.exception
    assert at.session_state["active_revision"].revision_number == 2

    # 5. Export Centre (STEP, STL, DXF, PDF, PNG, ZIP)
    at.sidebar.radio[0].set_value("Export Centre").run()
    assert not at.exception
    exp_btn = [b for b in at.button if "Export & Verify All Formats" in b.label][0]
    exp_btn.click().run()
    assert not at.exception
    bundle = at.session_state["active_export_bundle"]
    assert bundle is not None
    assert bundle.all_verified is True
    for fmt in ("STEP", "STL", "DXF", "PDF", "PNG"):
        assert bundle.files[fmt].verified is True
    assert bundle.zip_path is not None and Path(bundle.zip_path).exists()

    # 6. My Projects & Account Settings
    at.sidebar.radio[0].set_value("My Projects").run()
    assert not at.exception
    at.sidebar.radio[0].set_value("Account Settings").run()
    assert not at.exception

    # 7. Regression check: manually switching Parametric Template dropdown must not raise StreamlitWidgetAlreadyInstantiatedError
    at.sidebar.radio[0].set_value("AI Text-to-CAD").run()
    at.selectbox(key="template_selector").set_value(app_main.TemplateType.CIRCULAR_FLANGE).run()
    assert not at.exception
    assert at.session_state["selected_template"] == app_main.TemplateType.CIRCULAR_FLANGE
