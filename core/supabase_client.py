"""Stateless per-request Supabase client factory and environment configuration."""

from __future__ import annotations

import os
from typing import Optional

from dotenv import load_dotenv

load_dotenv(override=True)


def get_cadgen_env() -> str:
    return os.getenv("CADGEN_ENV", "development").strip().lower() or "development"


def is_production_mode() -> bool:
    return get_cadgen_env() == "production"


def get_supabase_url() -> str:
    url = os.getenv("SUPABASE_URL", "").strip().strip('"').strip("'").rstrip("/")
    if url.endswith("/rest/v1"):
        url = url[: -len("/rest/v1")]
    return url


def get_supabase_anon_key() -> str:
    # Supports legacy anon JWTs, sb_publishable_ keys, or custom Supabase client keys
    raw = (
        os.getenv("SUPABASE_ANON_KEY", "").strip()
        or os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    )
    return raw.strip('"').strip("'").strip()


def get_app_redirect_url() -> str:
    return os.getenv("CADGEN_APP_URL", "http://localhost:8501").strip()


def get_storage_bucket_name() -> str:
    return os.getenv("SUPABASE_STORAGE_BUCKET", "cadgen-artifacts").strip() or "cadgen-artifacts"


def is_supabase_configured() -> bool:
    url = get_supabase_url()
    key = get_supabase_anon_key()
    return bool(url and key and url.startswith("http"))


def create_anon_client():
    """Return a stateless anonymous Supabase client (safe for login/signup calls only)."""
    from supabase import ClientOptions, create_client

    if not is_supabase_configured():
        raise RuntimeError("Supabase URL / anon key is not configured.")
    return create_client(
        get_supabase_url(),
        get_supabase_anon_key(),
        options=ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
        ),
    )


def create_authenticated_client(access_token: str, refresh_token: Optional[str] = None):
    """Return a stateless user-scoped Supabase client enforcing JWT RLS policies."""
    from supabase import ClientOptions, create_client

    if not access_token or not access_token.strip():
        raise PermissionError("Missing access token for authenticated Supabase client.")
    if not is_supabase_configured():
        raise RuntimeError("Supabase URL / anon key is not configured.")
    client = create_client(
        get_supabase_url(),
        get_supabase_anon_key(),
        options=ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            headers={"Authorization": f"Bearer {access_token.strip()}"},
        ),
    )
    if refresh_token:
        try:
            client.auth.set_session(access_token.strip(), refresh_token.strip())
        except Exception:
            # Authorization header still scopes PostgREST & Storage calls cleanly
            pass
    return client
