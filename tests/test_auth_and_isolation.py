"""Phase 8 Tests: Authentication flows, session protection, secret redaction, and two-user isolation."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from core import auth as core_auth
from core.cloud_storage import SupabaseProjectStorage, resolve_storage_backend
from core.health import run_health_check
from core.logging_config import redact_secrets
from core.revisions import build_revision_record
from core.schemas import TemplateType


class _FakeTableQuery:
    def __init__(self, db: Dict[str, List[Dict[str, Any]]], table: str, auth_uid: str) -> None:
        self._db = db
        self._table = table
        self._uid = auth_uid
        self._op = "select"
        self._payload: Any = None
        self._filters: List[tuple[str, str, Any]] = []
        self._limit: int | None = None

    def select(self, *_args):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, col: str, val: Any):
        self._filters.append(("eq", col, val))
        return self

    def in_(self, col: str, vals: List[Any]):
        self._filters.append(("in", col, set(vals)))
        return self

    def order(self, *_args, **_kwargs):
        return self

    def limit(self, n: int):
        self._limit = n
        return self

    def _rls_match(self, row: Dict[str, Any]) -> bool:
        owner_col = "id" if self._table == "profiles" else "user_id"
        if row.get(owner_col) != self._uid:
            return False
        for op, col, val in self._filters:
            if op == "eq" and row.get(col) != val:
                return False
            if op == "in" and row.get(col) not in val:
                return False
        return True

    def execute(self):
        rows = self._db.setdefault(self._table, [])
        if self._op == "insert":
            item = dict(self._payload)
            item.setdefault("id", f"{self._table}_{len(rows) + 1}")
            item.setdefault("created_at", "2026-12-13T21:00:00Z")
            item.setdefault("updated_at", "2026-12-13T21:00:00Z")
            owner_col = "id" if self._table == "profiles" else "user_id"
            if item.get(owner_col) != self._uid:
                raise PermissionError("RLS violation on insert")
            if self._table in ("project_revisions", "export_history"):
                pid = item.get("project_id")
                owns_proj = any(p["id"] == pid and p["user_id"] == self._uid for p in self._db.get("projects", []))
                if not owns_proj:
                    raise PermissionError("RLS parent project ownership violation")
            rows.append(item)
            return SimpleNamespace(data=[dict(item)])

        if self._op == "select":
            matched = [dict(r) for r in rows if self._rls_match(r)]
            if self._limit is not None:
                matched = matched[: self._limit]
            return SimpleNamespace(data=matched)

        if self._op == "update":
            updated = []
            for r in rows:
                if self._rls_match(r):
                    r.update(self._payload)
                    updated.append(dict(r))
            return SimpleNamespace(data=updated)

        if self._op == "delete":
            kept = []
            deleted = []
            for r in rows:
                if self._rls_match(r):
                    deleted.append(dict(r))
                else:
                    kept.append(r)
            self._db[self._table] = kept
            return SimpleNamespace(data=deleted)

        return SimpleNamespace(data=[])


class _FakeStorageBucket:
    def __init__(self, uid: str) -> None:
        self._uid = uid
        self.uploaded: Dict[str, bytes] = {}

    def upload(self, path: str, file: bytes, file_options=None):
        if not path.startswith(f"{self._uid}/"):
            raise PermissionError("Storage RLS folder violation")
        self.uploaded[path] = file
        return {"path": path}

    def create_signed_url(self, path: str, expires_in: int = 300):
        if not path.startswith(f"{self._uid}/"):
            raise PermissionError("Storage RLS download violation")
        return {"signedURL": f"https://example.supabase.co/storage/v1/object/sign/{path}?exp={expires_in}"}


class _FakeSupabaseClient:
    def __init__(self, db: Dict[str, List[Dict[str, Any]]], uid: str) -> None:
        self._db = db
        self._uid = uid
        self._bucket = _FakeStorageBucket(uid)

    def table(self, name: str):
        return _FakeTableQuery(self._db, name, self._uid)

    @property
    def storage(self):
        bucket = self._bucket
        return SimpleNamespace(from_=lambda _name: bucket)


def test_email_and_password_validation():
    assert core_auth.validate_email("valid.user@example.com")[0] is True
    assert core_auth.validate_email("not-an-email")[0] is False
    assert core_auth.validate_password_strength("weak")[0] is False
    assert core_auth.validate_password_strength("alllowercase1!")[0] is False
    assert core_auth.validate_password_strength("StrongPass#2026")[0] is True


def test_register_login_reset_and_logout_contract(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://demo-project.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_publishable_demo_key_123456")
    core_auth.AUTH_RATE_LIMITER.reset("register:alex@example.com")
    core_auth.AUTH_RATE_LIMITER.reset("login:alex@example.com")
    core_auth.AUTH_RATE_LIMITER.reset("reset:alex@example.com")

    class FakeAuthApi:
        def sign_up(self, creds):
            if creds["email"] == "dup@example.com":
                return SimpleNamespace(user=SimpleNamespace(id="u-dup", email="dup@example.com", identities=[]), session=None)
            return SimpleNamespace(
                user=SimpleNamespace(id="u-1", email=creds["email"], identities=[{"id": "i1"}]),
                session=None,
            )

        def sign_in_with_password(self, creds):
            if creds["password"] != "StrongPass#2026":
                raise RuntimeError("Invalid login credentials")
            return SimpleNamespace(
                user=SimpleNamespace(
                    id="u-1",
                    email=creds["email"],
                    user_metadata={"full_name": "Alex Engineer"},
                    email_confirmed_at="2026-12-13",
                ),
                session=SimpleNamespace(access_token="jwt-token-u1", refresh_token="ref-u1"),
            )

        def reset_password_for_email(self, email, options=None):
            return None

        def get_user(self, jwt=None):
            if jwt == "expired-jwt":
                raise RuntimeError("JWT expired")
            return SimpleNamespace(user=SimpleNamespace(id="u-1", email="alex@example.com", user_metadata={"full_name": "Alex"}))

        def refresh_session(self, token):
            raise RuntimeError("Refresh expired")

        def sign_out(self):
            return None

    fake_client = SimpleNamespace(
        auth=FakeAuthApi(),
        table=lambda _n: SimpleNamespace(select=lambda *_a: SimpleNamespace(eq=lambda *_b: SimpleNamespace(limit=lambda *_c: SimpleNamespace(execute=lambda: SimpleNamespace(data=[]))))),
    )

    # Mismatch & terms gate
    r_bad = core_auth.register_user("Alex", "alex@example.com", "StrongPass#2026", "Mismatch#1", True, client_factory=lambda: fake_client)
    assert not r_bad.ok and "match" in r_bad.message.lower()
    r_terms = core_auth.register_user("Alex", "alex@example.com", "StrongPass#2026", "StrongPass#2026", False, client_factory=lambda: fake_client)
    assert not r_terms.ok and "terms" in r_terms.message.lower()

    # Duplicate email returns identities=[]
    r_dup = core_auth.register_user("Dup", "dup@example.com", "StrongPass#2026", "StrongPass#2026", True, client_factory=lambda: fake_client)
    assert not r_dup.ok and "already exists" in r_dup.message.lower()

    # Valid signup requires email verification
    r_ok = core_auth.register_user("Alex", "alex@example.com", "StrongPass#2026", "StrongPass#2026", True, client_factory=lambda: fake_client)
    assert r_ok.ok and r_ok.requires_email_verification

    # Invalid password vs valid login
    l_bad = core_auth.login_user("alex@example.com", "WrongPass#1", client_factory=lambda: fake_client)
    assert not l_bad.ok
    l_ok = core_auth.login_user("alex@example.com", "StrongPass#2026", client_factory=lambda: fake_client)
    assert l_ok.ok and l_ok.user is not None and l_ok.user.user_id == "u-1"

    # Server-side verification & expired session rejection
    v_ok, err_ok = core_auth.verify_server_session("jwt-token-u1", auth_client_factory=lambda *_: fake_client)
    assert v_ok is not None and err_ok is None
    v_exp, err_exp = core_auth.verify_server_session("expired-jwt", "bad-refresh", auth_client_factory=lambda *_: fake_client)
    assert v_exp is None and err_exp is not None

    # Password reset
    rst = core_auth.request_password_reset("alex@example.com", client_factory=lambda: fake_client)
    assert rst.ok

    # Logout safely executes without raising
    core_auth.logout_user("jwt-token-u1", auth_client_factory=lambda *_: fake_client)


def test_two_user_isolation_and_production_fail_closed(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://demo-project.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_publishable_demo_key_123456")
    monkeypatch.setenv("CADGEN_ENV", "production")

    # Unauthenticated access in cloud/production must never fall back to shared SQLite
    with pytest.raises(PermissionError):
        resolve_storage_backend(None)

    monkeypatch.delenv("SUPABASE_URL", raising=False)
    with pytest.raises(RuntimeError):
        resolve_storage_backend(None)

    # Restore Supabase config for simulated RLS isolation verification between User A and User B
    monkeypatch.setenv("SUPABASE_URL", "https://demo-project.supabase.co")
    shared_db: Dict[str, List[Dict[str, Any]]] = {"projects": [], "project_revisions": [], "generation_history": [], "export_history": []}

    user_a = core_auth.AuthUser(user_id="user-a-uuid", email="a@example.com", full_name="User A", access_token="tok-a")
    user_b = core_auth.AuthUser(user_id="user-b-uuid", email="b@example.com", full_name="User B", access_token="tok-b")

    store_a = SupabaseProjectStorage(user_a, client_factory=lambda *_args: _FakeSupabaseClient(shared_db, user_a.user_id))
    store_b = SupabaseProjectStorage(user_b, client_factory=lambda *_args: _FakeSupabaseClient(shared_db, user_b.user_id))

    rev1, _m, _wp, _rep = build_revision_record(
        revision_number=1,
        instruction="Shaft 100 mm length 20 mm diameter",
        template=TemplateType.SHAFT,
        part_name="User A Shaft",
        parameters={"length": 100.0, "diameter": 20.0, "has_keyway": False},
        include_mesh=False,
    )
    proj_a = store_a.create_project("User A Shaft", rev1)
    store_a.record_generation_history("Shaft 100x20", rev1.parameters, "gemini", "generated", "GREEN", project_id=proj_a.project_id)

    # User B cannot see, rename, delete, revise, or read history/storage belonging to User A
    assert store_b.list_projects() == []
    assert store_b.get_project(proj_a.project_id) is None
    assert store_b.list_generation_history() == []
    with pytest.raises(PermissionError):
        store_b.rename_project(proj_a.project_id, "Hijacked Name")
    with pytest.raises(PermissionError):
        store_b.delete_project(proj_a.project_id)
    with pytest.raises(PermissionError):
        store_b.add_confirmed_revision(proj_a.project_id, rev1)
    with pytest.raises(PermissionError):
        store_b.get_signed_download_url(f"{user_a.user_id}/{proj_a.project_id}/rev01/part.step")

    # Signed URL works strictly for owner A
    url_a = store_a.get_signed_download_url(f"{user_a.user_id}/{proj_a.project_id}/rev01/part.step")
    assert url_a and user_a.user_id in url_a


def test_secret_redaction_and_health_check():
    msg = "Key=AIzaSyDummySecretToken123456 token=eyJhbGciOiJIUzI1NiJ9.payload123.sig456 sb_secret_xyz123"
    cleaned = redact_secrets(msg)
    assert "AIzaSy" not in cleaned
    assert "eyJhbGci" not in cleaned
    assert "sb_secret" not in cleaned

    health = run_health_check()
    assert health["cad_engine_ok"] is True
