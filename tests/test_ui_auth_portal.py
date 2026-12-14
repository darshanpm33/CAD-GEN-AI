"""Phase 8 Streamlit AppTest verification for protected routes, auth UI, and workspace isolation."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from core import auth as core_auth
from core.auth import AuthActionResult, AuthUser


def test_protected_routes_block_unauthenticated_users(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://demo-project.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_publishable_demo_key_123456")
    monkeypatch.setenv("CADGEN_ENV", "production")

    app_path = Path(__file__).resolve().parent.parent / "app" / "main.py"
    at = AppTest.from_file(str(app_path), default_timeout=30).run()
    assert not at.exception
    # Unauthenticated user must see Login view and ZERO sidebar workspace radio nav
    assert len(at.sidebar.radio) == 0
    assert any("Log In" in b.label for b in at.button)

    # Navigate to Registration and Password Reset screens cleanly
    [b for b in at.button if b.label == "Create New Account"][0].click().run()
    assert not at.exception
    assert any("Register Account" in b.label for b in at.button)

    [b for b in at.button if "Back to Log In" in b.label][0].click().run()
    [b for b in at.button if b.label == "Forgot Password?"][0].click().run()
    assert not at.exception
    assert any("Send Password Reset Email" in b.label for b in at.button)


def test_authenticated_user_session_and_logout(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://demo-project.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_publishable_demo_key_123456")
    monkeypatch.setenv("CADGEN_ENV", "production")

    verified = AuthUser(
        user_id="user-1234",
        email="engineer@cadgen.ai",
        full_name="Test Engineer",
        access_token="valid-jwt-1234",
        refresh_token="refresh-1234",
    )
    monkeypatch.setattr(
        core_auth,
        "login_user",
        lambda email, password: AuthActionResult(ok=True, message="Signed in.", user=verified),
    )
    monkeypatch.setattr(core_auth, "verify_server_session", lambda *_args: (verified, None))
    monkeypatch.setattr(core_auth, "logout_user", lambda *_args: None)

    class _MockCloudStorage:
        def list_projects(self, **_kwargs):
            return []

    monkeypatch.setattr("app.pages.dashboard.get_storage", lambda: _MockCloudStorage())
    monkeypatch.setattr("app.pages.my_projects.get_storage", lambda: _MockCloudStorage())

    app_path = Path(__file__).resolve().parent.parent / "app" / "main.py"
    at = AppTest.from_file(str(app_path), default_timeout=30).run()
    assert not at.exception
    assert len(at.sidebar.radio) == 0

    # Sign in through real Login UI controls
    at.text_input(key="login_email").set_value("engineer@cadgen.ai").run()
    at.text_input(key="login_password").set_value("StrongPass#2026").run()
    [b for b in at.button if b.label == "Log In"][0].click().run()
    assert not at.exception

    # Protected sidebar navigation is now rendered with all 12 pages (including CAD Feature Tools, CAD Chatbot & 2D to 3D Converter)
    assert len(at.sidebar.radio) == 1
    assert len(at.sidebar.radio[0].options) == 12
    assert "CAD Chatbot" in at.sidebar.radio[0].options
    assert "CAD Feature Tools" in at.sidebar.radio[0].options
    assert "2D to 3D Converter" in at.sidebar.radio[0].options

    # Navigate to Account Settings and My Projects cleanly
    at.sidebar.radio[0].set_value("My Projects").run()
    assert not at.exception
    at.sidebar.radio[0].set_value("Account Settings").run()
    assert not at.exception

    # Logging out invalidates session and drops back to Login gate
    logout_btn = [b for b in at.button if b.label == "Log Out"][0]
    logout_btn.click().run()
    assert not at.exception
    assert len(at.sidebar.radio) == 0
    assert any("Log In" in b.label for b in at.button)
