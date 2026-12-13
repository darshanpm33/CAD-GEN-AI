"""Authentication Portal: Login, Registration, and Password Reset via Supabase Auth."""

from __future__ import annotations

import streamlit as st

from app.ui.components import render_header
from app.ui.state import BRAND_NAME, BRAND_TAGLINE
from core import auth as core_auth
from core.auth import validate_password_strength
from core.supabase_client import is_supabase_configured


def _set_auth_view(view: str) -> None:
    st.session_state["auth_view"] = view


def render_login_page() -> None:
    render_header(
        f"Sign In to {BRAND_NAME}",
        f"{BRAND_TAGLINE} — Access your private parametric CAD workspace and engineering revisions.",
        kicker=f"{BRAND_NAME} • Secure Authentication",
    )

    notice = st.session_state.pop("auth_notice", "")
    if notice:
        st.warning(notice)

    col_spacer_l, col_main, col_spacer_r = st.columns([1, 1.5, 1])
    with col_main:
        with st.container(border=True):
            st.markdown("### Member Login")
            st.caption("Sign in with your verified CADGEN AI account credentials.")
            email = st.text_input("Email Address", placeholder="engineer@company.com", key="login_email")
            password = st.text_input("Password", type="password", placeholder="Enter your password", key="login_password")
            remember = st.checkbox(
                "Keep me signed in for this browser session",
                value=True,
                key="login_remember",
            )
            st.session_state["remember_session"] = remember

            if st.button("Log In", type="primary", width="stretch", key="btn_login_submit"):
                with st.spinner("Verifying credentials..."):
                    res = core_auth.login_user(email=email, password=password)
                if res.ok and res.user is not None:
                    st.session_state["auth_user"] = res.user
                    st.session_state["auth_access_token"] = res.user.access_token
                    st.session_state["auth_refresh_token"] = res.user.refresh_token
                    st.session_state["nav_page"] = "Dashboard"
                    st.success(res.message)
                    st.rerun()
                else:
                    st.error(res.message)

            c_reg, c_rst = st.columns(2)
            c_reg.button(
                "Create New Account",
                width="stretch",
                key="goto_register_btn",
                on_click=_set_auth_view,
                args=("register",),
            )
            c_rst.button(
                "Forgot Password?",
                width="stretch",
                key="goto_reset_btn",
                on_click=_set_auth_view,
                args=("reset",),
            )


def render_register_page() -> None:
    render_header(
        f"Create Your {BRAND_NAME} Account",
        "Register to unlock private cloud PostgreSQL workspaces, revision history, and artifact storage.",
        kicker=f"{BRAND_NAME} • Account Registration",
    )

    col_spacer_l, col_main, col_spacer_r = st.columns([1, 1.6, 1])
    with col_main:
        with st.container(border=True):
            st.markdown("### Register New Engineer Account")
            full_name = st.text_input("Full Name", placeholder="Alex Morgan", key="reg_full_name")
            email = st.text_input("Email Address", placeholder="alex@engineering.org", key="reg_email")
            password = st.text_input("Password", type="password", placeholder="Minimum 8 chars, upper, lower, digit, symbol", key="reg_password")
            confirm_pw = st.text_input("Confirm Password", type="password", placeholder="Re-enter password", key="reg_confirm_password")

            if password:
                ok_pw, unmet = validate_password_strength(password)
                if ok_pw:
                    st.success("Password strength check passed.")
                else:
                    st.caption("Password requirements remaining: " + ", ".join(unmet))

            terms = st.checkbox(
                "I accept the CADGEN AI Terms of Service and acknowledge that generated designs require independent engineering review before manufacturing.",
                key="reg_terms",
            )

            if st.button("Register Account", type="primary", width="stretch", key="btn_register_submit"):
                with st.spinner("Creating account via Supabase Auth..."):
                    res = core_auth.register_user(
                        full_name=full_name,
                        email=email,
                        password=password,
                        confirm_password=confirm_pw,
                        terms_accepted=terms,
                    )
                if res.ok:
                    if res.requires_email_verification:
                        st.success(res.message)
                        st.info("After clicking the verification link in your email, return to **Log In**.")
                    elif res.user is not None:
                        st.session_state["auth_user"] = res.user
                        st.session_state["auth_access_token"] = res.user.access_token
                        st.session_state["auth_refresh_token"] = res.user.refresh_token
                        st.session_state["nav_page"] = "Dashboard"
                        st.success(res.message)
                        st.rerun()
                else:
                    st.error(res.message)

            st.button(
                "Already have an account? Back to Log In",
                width="stretch",
                key="back_to_login_from_reg",
                on_click=_set_auth_view,
                args=("login",),
            )


def render_reset_password_page() -> None:
    render_header(
        "Reset Password",
        "Request a secure password reset email via Supabase Auth.",
        kicker=f"{BRAND_NAME} • Account Recovery",
    )

    col_spacer_l, col_main, col_spacer_r = st.columns([1, 1.5, 1])
    with col_main:
        with st.container(border=True):
            st.markdown("### Password Recovery")
            email = st.text_input("Registered Email Address", placeholder="engineer@company.com", key="reset_email")
            if st.button("Send Password Reset Email", type="primary", width="stretch", key="btn_reset_submit"):
                with st.spinner("Sending recovery email..."):
                    res = core_auth.request_password_reset(email)
                if res.ok:
                    st.success(res.message)
                else:
                    st.error(res.message)

            st.button(
                "Back to Log In",
                width="stretch",
                key="back_to_login_from_reset",
                on_click=_set_auth_view,
                args=("login",),
            )


def render_auth_portal() -> None:
    if not is_supabase_configured():
        render_header(
            f"{BRAND_NAME} — Authentication Configuration Required",
            BRAND_TAGLINE,
            kicker=f"{BRAND_NAME} • Deployment Notice",
        )
        st.error(
            "Supabase authentication credentials (`SUPABASE_URL`, `SUPABASE_ANON_KEY`) are not configured. "
            "Public multi-user access is disabled until Supabase is configured."
        )
        return

    view = st.session_state.get("auth_view", "login")
    if view == "register":
        render_register_page()
    elif view == "reset":
        render_reset_password_page()
    else:
        render_login_page()
