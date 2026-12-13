"""Supabase Auth service, validation, session verification, and profile management."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from core.rate_limiter import AUTH_RATE_LIMITER
from core.supabase_client import (
    create_anon_client,
    create_authenticated_client,
    get_app_redirect_url,
    is_supabase_configured,
)

logger = logging.getLogger("cadgen.auth")

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


class AuthUser(BaseModel):
    user_id: str
    email: str
    full_name: str = ""
    avatar_url: Optional[str] = None
    access_token: str = ""
    refresh_token: str = ""
    email_confirmed: bool = True


class AuthActionResult(BaseModel):
    ok: bool
    message: str
    user: Optional[AuthUser] = None
    requires_email_verification: bool = False


def validate_email(email: str) -> Tuple[bool, str]:
    clean = (email or "").strip().lower()
    if not clean:
        return False, "Email address is required."
    if len(clean) > 254 or not _EMAIL_RE.match(clean):
        return False, "Please enter a valid email address (example: engineer@company.com)."
    return True, ""


def validate_password_strength(password: str) -> Tuple[bool, List[str]]:
    pw = password or ""
    errors: List[str] = []
    if len(pw) < 8:
        errors.append("At least 8 characters long")
    if not re.search(r"[A-Z]", pw):
        errors.append("At least 1 uppercase letter (A-Z)")
    if not re.search(r"[a-z]", pw):
        errors.append("At least 1 lowercase letter (a-z)")
    if not re.search(r"\d", pw):
        errors.append("At least 1 digit (0-9)")
    if not re.search(r"[^A-Za-z0-9\s]", pw):
        errors.append("At least 1 special character (e.g. !@#$%^&*)")
    return len(errors) == 0, errors


def _friendly_auth_error(exc: Exception) -> str:
    raw = str(exc)
    low = raw.lower()
    if "invalid login credentials" in low:
        return "Incorrect email or password."
    if "email not confirmed" in low:
        return "Your email is not verified yet. Check your inbox for the verification link."
    if "already registered" in low or "already exists" in low or "duplicate" in low:
        return "An account with this email already exists. Please log in or reset your password."
    if "rate limit" in low or "too many requests" in low:
        return "Too many authentication requests. Please wait a moment before trying again."
    if "expired" in low or "invalid jwt" in low or "jwt" in low:
        return "Your session has expired. Please log in again."
    if "weak password" in low:
        return "Password does not meet security requirements."
    return f"Authentication error: {raw[:140]}"


def register_user(
    full_name: str,
    email: str,
    password: str,
    confirm_password: str,
    terms_accepted: bool,
    client_factory=create_anon_client,
) -> AuthActionResult:
    clean_name = (full_name or "").strip()
    clean_email = (email or "").strip().lower()

    if len(clean_name) < 2:
        return AuthActionResult(ok=False, message="Full name must be at least 2 characters.")
    ok_email, email_err = validate_email(clean_email)
    if not ok_email:
        return AuthActionResult(ok=False, message=email_err)
    ok_pw, pw_errors = validate_password_strength(password)
    if not ok_pw:
        return AuthActionResult(
            ok=False,
            message="Password is too weak. Required: " + "; ".join(pw_errors) + ".",
        )
    if password != confirm_password:
        return AuthActionResult(ok=False, message="Passwords do not match.")
    if not terms_accepted:
        return AuthActionResult(ok=False, message="You must accept the Terms of Service & Safety Disclaimer.")

    rl = AUTH_RATE_LIMITER.check_and_record(f"register:{clean_email}", max_requests=5, window_seconds=300)
    if not rl.allowed:
        return AuthActionResult(
            ok=False,
            message=f"Too many registration attempts. Please retry in {rl.retry_after_seconds} seconds.",
        )

    if not is_supabase_configured():
        return AuthActionResult(ok=False, message="Supabase authentication is not configured.")

    try:
        client = client_factory()
        res = client.auth.sign_up(
            {
                "email": clean_email,
                "password": password,
                "options": {
                    "data": {"full_name": clean_name},
                    "email_redirect_to": get_app_redirect_url(),
                },
            }
        )
        user = getattr(res, "user", None)
        session = getattr(res, "session", None)
        # Supabase returns identities=[] for duplicate email when email confirmation is enabled
        if user is not None and getattr(user, "identities", None) == []:
            return AuthActionResult(
                ok=False,
                message="An account with this email already exists. Please sign in instead.",
            )
        if user is None:
            return AuthActionResult(ok=False, message="Registration failed. Please verify your details.")

        if session is None:
            return AuthActionResult(
                ok=True,
                requires_email_verification=True,
                message=(
                    f"Account created for {clean_email}. "
                    "Please verify your email address using the link sent to your inbox, then log in."
                ),
            )

        auth_user = AuthUser(
            user_id=str(user.id),
            email=str(user.email or clean_email),
            full_name=clean_name,
            access_token=str(session.access_token),
            refresh_token=str(session.refresh_token or ""),
            email_confirmed=True,
        )
        return AuthActionResult(ok=True, message="Account created and signed in.", user=auth_user)
    except Exception as exc:
        logger.warning("Registration failed for %s: %s", clean_email, _friendly_auth_error(exc))
        return AuthActionResult(ok=False, message=_friendly_auth_error(exc))


def login_user(
    email: str,
    password: str,
    client_factory=create_anon_client,
) -> AuthActionResult:
    clean_email = (email or "").strip().lower()
    ok_email, email_err = validate_email(clean_email)
    if not ok_email:
        return AuthActionResult(ok=False, message=email_err)
    if not password:
        return AuthActionResult(ok=False, message="Password is required.")

    rl = AUTH_RATE_LIMITER.check_and_record(f"login:{clean_email}", max_requests=8, window_seconds=120)
    if not rl.allowed:
        return AuthActionResult(
            ok=False,
            message=f"Too many login attempts. Please wait {rl.retry_after_seconds} seconds.",
        )

    if not is_supabase_configured():
        return AuthActionResult(ok=False, message="Supabase authentication is not configured.")

    try:
        client = client_factory()
        res = client.auth.sign_in_with_password({"email": clean_email, "password": password})
        user = getattr(res, "user", None)
        session = getattr(res, "session", None)
        if user is None or session is None:
            return AuthActionResult(ok=False, message="Invalid login credentials.")

        AUTH_RATE_LIMITER.reset(f"login:{clean_email}")
        meta = getattr(user, "user_metadata", None) or {}
        full_name = str(meta.get("full_name") or clean_email.split("@")[0])
        # Fetch canonical full_name from profiles table if present
        profile = fetch_profile(str(session.access_token), str(user.id))
        if profile and profile.get("full_name"):
            full_name = str(profile["full_name"])

        auth_user = AuthUser(
            user_id=str(user.id),
            email=str(user.email or clean_email),
            full_name=full_name,
            avatar_url=profile.get("avatar_url") if profile else None,
            access_token=str(session.access_token),
            refresh_token=str(session.refresh_token or ""),
            email_confirmed=bool(getattr(user, "email_confirmed_at", True)),
        )
        return AuthActionResult(ok=True, message="Signed in successfully.", user=auth_user)
    except Exception as exc:
        logger.warning("Login failed for %s: %s", clean_email, _friendly_auth_error(exc))
        return AuthActionResult(ok=False, message=_friendly_auth_error(exc))


def verify_server_session(
    access_token: str,
    refresh_token: Optional[str] = None,
    auth_client_factory=create_authenticated_client,
) -> Tuple[Optional[AuthUser], Optional[str]]:
    """Verify JWT strictly against Supabase Auth server-side (never trusting client IDs)."""
    if not access_token or not access_token.strip():
        return None, "Not signed in."
    if not is_supabase_configured():
        return None, "Supabase authentication is not configured."

    try:
        client = auth_client_factory(access_token, refresh_token)
        u_resp = client.auth.get_user(jwt=access_token.strip())
        user = getattr(u_resp, "user", None) if u_resp is not None else None
        cur_access = access_token.strip()
        cur_refresh = (refresh_token or "").strip()

        if user is None and cur_refresh:
            ref = client.auth.refresh_session(cur_refresh)
            user = getattr(ref, "user", None)
            sess = getattr(ref, "session", None)
            if sess is not None:
                cur_access = str(sess.access_token)
                cur_refresh = str(sess.refresh_token or cur_refresh)

        if user is None:
            return None, "Session expired or invalid. Please log in again."

        meta = getattr(user, "user_metadata", None) or {}
        full_name = str(meta.get("full_name") or str(user.email or "").split("@")[0])
        profile = fetch_profile(cur_access, str(user.id), client_factory=auth_client_factory)
        if profile and profile.get("full_name"):
            full_name = str(profile["full_name"])

        return (
            AuthUser(
                user_id=str(user.id),
                email=str(user.email or ""),
                full_name=full_name,
                avatar_url=profile.get("avatar_url") if profile else None,
                access_token=cur_access,
                refresh_token=cur_refresh,
                email_confirmed=True,
            ),
            None,
        )
    except Exception as exc:
        # Attempt single refresh if access JWT expired cleanly
        if refresh_token:
            try:
                client = auth_client_factory(access_token, refresh_token)
                ref = client.auth.refresh_session(refresh_token)
                user = getattr(ref, "user", None)
                sess = getattr(ref, "session", None)
                if user is not None and sess is not None:
                    meta = getattr(user, "user_metadata", None) or {}
                    return (
                        AuthUser(
                            user_id=str(user.id),
                            email=str(user.email or ""),
                            full_name=str(meta.get("full_name") or str(user.email or "").split("@")[0]),
                            access_token=str(sess.access_token),
                            refresh_token=str(sess.refresh_token or refresh_token),
                            email_confirmed=True,
                        ),
                        None,
                    )
            except Exception:
                pass
        return None, _friendly_auth_error(exc)


def request_password_reset(email: str, client_factory=create_anon_client) -> AuthActionResult:
    clean_email = (email or "").strip().lower()
    ok_email, email_err = validate_email(clean_email)
    if not ok_email:
        return AuthActionResult(ok=False, message=email_err)

    rl = AUTH_RATE_LIMITER.check_and_record(f"reset:{clean_email}", max_requests=4, window_seconds=300)
    if not rl.allowed:
        return AuthActionResult(
            ok=False,
            message=f"Please wait {rl.retry_after_seconds} seconds before requesting another reset email.",
        )

    if not is_supabase_configured():
        return AuthActionResult(ok=False, message="Supabase authentication is not configured.")

    try:
        client = client_factory()
        client.auth.reset_password_for_email(
            clean_email,
            options={"redirect_to": get_app_redirect_url()},
        )
        return AuthActionResult(
            ok=True,
            message=f"If an account exists for {clean_email}, a password-reset email has been sent.",
        )
    except Exception as exc:
        return AuthActionResult(ok=False, message=_friendly_auth_error(exc))


def update_authenticated_password(
    access_token: str,
    refresh_token: str,
    new_password: str,
    confirm_password: str,
    auth_client_factory=create_authenticated_client,
) -> AuthActionResult:
    ok_pw, pw_errors = validate_password_strength(new_password)
    if not ok_pw:
        return AuthActionResult(
            ok=False,
            message="New password is too weak. Required: " + "; ".join(pw_errors) + ".",
        )
    if new_password != confirm_password:
        return AuthActionResult(ok=False, message="Passwords do not match.")

    try:
        client = auth_client_factory(access_token, refresh_token)
        client.auth.update_user({"password": new_password})
        return AuthActionResult(ok=True, message="Password updated successfully.")
    except Exception as exc:
        return AuthActionResult(ok=False, message=_friendly_auth_error(exc))


def logout_user(
    access_token: Optional[str],
    refresh_token: Optional[str] = None,
    auth_client_factory=create_authenticated_client,
) -> None:
    if not access_token or not is_supabase_configured():
        return
    try:
        client = auth_client_factory(access_token, refresh_token)
        client.auth.sign_out()
    except Exception as exc:
        logger.debug("Supabase sign_out cleanup notice: %s", _friendly_auth_error(exc))


def fetch_profile(
    access_token: str,
    user_id: str,
    client_factory=create_authenticated_client,
) -> Optional[Dict[str, Any]]:
    try:
        client = client_factory(access_token)
        res = client.table("profiles").select("*").eq("id", user_id).limit(1).execute()
        if res.data:
            return dict(res.data[0])
    except Exception:
        pass
    return None


def update_profile(
    access_token: str,
    refresh_token: str,
    user_id: str,
    full_name: str,
    email: str,
    auth_client_factory=create_authenticated_client,
) -> AuthActionResult:
    clean_name = (full_name or "").strip()
    if len(clean_name) < 2:
        return AuthActionResult(ok=False, message="Full name must be at least 2 characters.")
    try:
        client = auth_client_factory(access_token, refresh_token)
        client.table("profiles").upsert(
            {"id": user_id, "full_name": clean_name, "email": email},
            on_conflict="id",
        ).execute()
        try:
            client.auth.update_user({"data": {"full_name": clean_name}})
        except Exception:
            pass
        return AuthActionResult(ok=True, message="Profile updated successfully.")
    except Exception as exc:
        return AuthActionResult(ok=False, message=_friendly_auth_error(exc))
