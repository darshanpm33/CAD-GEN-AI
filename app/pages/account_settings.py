"""Page 9: Account Settings, Profile Management, Security & Logout."""

from __future__ import annotations

import streamlit as st

from app.ui.components import render_header, render_section_header
from app.ui.state import get_auth_user, sign_out_session
from core.auth import (
    logout_user,
    update_authenticated_password,
    update_profile,
)
from core.supabase_client import is_supabase_configured


def render_page() -> None:
    render_header(
        "Account Settings",
        "Manage your engineer profile, update account credentials, and inspect authentication status.",
    )

    auth_user = get_auth_user()
    if auth_user is None and is_supabase_configured():
        st.error("Authentication required.")
        return

    if auth_user is None:
        with st.container(border=True):
            st.info(
                "**Local Offline Development Mode:** Running against local SQLite (`data/cadgen.db`) without Supabase Auth. "
                "Configure `SUPABASE_URL` and `SUPABASE_ANON_KEY` in `.env` to enable cloud multi-user accounts."
            )
            st.markdown("**Active Environment:** Development (Offline Fallback)")
        return

    col_prof, col_sec = st.columns(2)
    with col_prof:
        render_section_header("PROFILE", "Profile Information")
        with st.container(border=True):
            st.markdown(f"**Account Email:** `{auth_user.email}`")
            st.caption(f"User ID: `{auth_user.user_id}` • Email Verified: `{'Yes' if auth_user.email_confirmed else 'Pending'}`")
            new_name = st.text_input("Full Name", value=auth_user.full_name, key="acct_full_name")
            if st.button("Save Profile Name", type="primary", width="stretch", key="btn_save_profile"):
                with st.spinner("Updating profile..."):
                    res = update_profile(
                        access_token=auth_user.access_token,
                        refresh_token=auth_user.refresh_token,
                        user_id=auth_user.user_id,
                        full_name=new_name,
                        email=auth_user.email,
                    )
                if res.ok:
                    auth_user.full_name = new_name.strip()
                    st.session_state["auth_user"] = auth_user
                    st.success(res.message)
                else:
                    st.error(res.message)

    with col_sec:
        render_section_header("SECURITY", "Update Password & Session")
        with st.container(border=True):
            new_pw = st.text_input("New Password", type="password", placeholder="Min 8 chars, upper/lower/digit/symbol", key="acct_new_pw")
            conf_pw = st.text_input("Confirm New Password", type="password", key="acct_conf_pw")
            if st.button("Update Password", width="stretch", key="btn_update_pw"):
                with st.spinner("Updating password via Supabase Auth..."):
                    res = update_authenticated_password(
                        access_token=auth_user.access_token,
                        refresh_token=auth_user.refresh_token,
                        new_password=new_pw,
                        confirm_password=conf_pw,
                    )
                if res.ok:
                    st.success(res.message)
                else:
                    st.error(res.message)

            st.markdown("---")
            if st.button("Log Out", type="primary", width="stretch", key="btn_logout_account"):
                logout_user(auth_user.access_token, auth_user.refresh_token)
                sign_out_session()
                st.rerun()
