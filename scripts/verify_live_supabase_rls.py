"""Live Two-User Supabase Auth, PostgreSQL RLS, and Private Storage Security Verifier.

Usage:
  1. Set SUPABASE_URL and SUPABASE_ANON_KEY in .env (already configured).
  2. Confirm two test users in Supabase Auth (or set TEST_USER_A_EMAIL / TEST_USER_A_PASSWORD
     and TEST_USER_B_EMAIL / TEST_USER_B_PASSWORD in local .env — never commit .env!).
  3. Run: .\.venv\Scripts\python.exe scripts\verify_live_supabase_rls.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.auth import login_user, logout_user, verify_server_session
from core.cloud_storage import SupabaseProjectStorage
from core.exporter import export_all_verified
from core.revisions import build_revision_record
from core.schemas import TemplateType
from core.supabase_client import create_authenticated_client, is_supabase_configured

load_dotenv(override=True)


def run_live_verification(email_a: str, pass_a: str, email_b: str, pass_b: str) -> dict:
    if not is_supabase_configured():
        raise RuntimeError("SUPABASE_URL and SUPABASE_ANON_KEY must be set in .env.")

    report: dict = {"auth": {}, "user_a": {}, "user_b": {}, "cross_user_isolation": {}, "storage_isolation": {}}

    # 1. Invalid password check
    bad_login = login_user(email_a, "DefinitelyWrongPass#999")
    assert not bad_login.ok, "Invalid password unexpectedly succeeded!"
    report["auth"]["invalid_password_rejected"] = True

    # 2. Authenticate User A & User B with real Supabase Auth
    res_a = login_user(email_a, pass_a)
    assert res_a.ok and res_a.user is not None, f"User A login failed: {res_a.message}"
    res_b = login_user(email_b, pass_b)
    assert res_b.ok and res_b.user is not None, f"User B login failed: {res_b.message}"
    user_a = res_a.user
    user_b = res_b.user
    assert user_a.user_id != user_b.user_id, "User A and User B must have distinct UUIDs"

    # Server-side JWT verification
    va, err_a = verify_server_session(user_a.access_token, user_a.refresh_token)
    vb, err_b = verify_server_session(user_b.access_token, user_b.refresh_token)
    assert va is not None and err_a is None
    assert vb is not None and err_b is None
    report["auth"]["user_a_login_and_jwt_verified"] = True
    report["auth"]["user_b_login_and_jwt_verified"] = True

    store_a = SupabaseProjectStorage(user_a)
    store_b = SupabaseProjectStorage(user_b)
    raw_a = create_authenticated_client(user_a.access_token, user_a.refresh_token)
    raw_b = create_authenticated_client(user_b.access_token, user_b.refresh_token)

    proj_a_id = None
    proj_b_id = None
    paths_a: list[str] = []
    paths_b: list[str] = []
    bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "cadgen-artifacts").strip() or "cadgen-artifacts"
    try:
        # 3. User A creates real project, Rev 01 + Rev 02, generation history, and private Storage exports
        rev_a1, model_a, wp_a, rep_a = build_revision_record(
            revision_number=1,
            instruction="Create a cylindrical shaft with 100 mm length, 20 mm diameter",
            template=TemplateType.SHAFT,
            part_name="RLS Live Shaft A",
            parameters={"length": 100.0, "diameter": 20.0, "has_keyway": False},
            include_mesh=False,
        )
        proj_a = store_a.create_project("RLS Live Shaft A", rev_a1)
        proj_a_id = proj_a.project_id
        rev_a2, _, _, _ = build_revision_record(
            revision_number=2,
            instruction="increase length to 120 mm",
            template=TemplateType.SHAFT,
            part_name="RLS Live Shaft A",
            parameters={"length": 120.0, "diameter": 20.0, "has_keyway": False},
            include_mesh=False,
        )
        proj_a_rev2 = store_a.add_confirmed_revision(proj_a_id, rev_a2)
        assert len(proj_a_rev2.revisions) == 2
        store_a.record_generation_history("Shaft 100x20", rev_a1.parameters, "deterministic_fallback", "generated", rep_a.overall_status.value, proj_a_id)
        renamed_a = store_a.rename_project(proj_a_id, "RLS Live Shaft A Renamed")
        assert renamed_a.name == "RLS Live Shaft A Renamed"
        assert store_a.get_project(proj_a_id) is not None
        report["user_a"]["create_read_update_revisions"] = "PASS"

        with tempfile.TemporaryDirectory() as tmp_str:
            bundle_a, _ = export_all_verified(wp_a, model_a, Path(tmp_str), revision_number=1)
            exp_rows_a = store_a.upload_and_record_bundle(proj_a_id, 1, bundle_a)
            assert len(exp_rows_a) >= 5
            paths_a = [r["file_path"] for r in exp_rows_a]
            obj_path_a = paths_a[0]
            signed_a = store_a.get_signed_download_url(obj_path_a)
            assert signed_a is not None
            dl_bytes_a = raw_a.storage.from_(bucket).download(obj_path_a)
            assert len(dl_bytes_a) > 0
            report["user_a"]["private_storage_upload_and_download"] = "PASS"

        # 4. User B creates separate project, revision & private Storage artifact
        rev_b1, model_b, wp_b, rep_b = build_revision_record(
            revision_number=1,
            instruction="Rectangular plate 80 mm length, 40 mm width, 6 mm thickness",
            template=TemplateType.RECTANGULAR_PLATE,
            part_name="RLS Live Plate B",
            parameters={"length": 80.0, "width": 40.0, "thickness": 6.0},
            include_mesh=False,
        )
        proj_b = store_b.create_project("RLS Live Plate B", rev_b1)
        proj_b_id = proj_b.project_id
        store_b.record_generation_history("Plate 80x40x6", rev_b1.parameters, "deterministic_fallback", "generated", rep_b.overall_status.value, proj_b_id)
        renamed_b = store_b.rename_project(proj_b_id, "RLS Live Plate B Renamed")
        assert renamed_b.name == "RLS Live Plate B Renamed"
        assert store_b.get_project(proj_b_id) is not None
        report["user_b"]["create_read_update_revisions"] = "PASS"

        with tempfile.TemporaryDirectory() as tmp_str2:
            bundle_b, _ = export_all_verified(wp_b, model_b, Path(tmp_str2), revision_number=1)
            exp_rows_b = store_b.upload_and_record_bundle(proj_b_id, 1, bundle_b)
            assert len(exp_rows_b) >= 5
            paths_b = [r["file_path"] for r in exp_rows_b]
            obj_path_b = paths_b[0]
            signed_b = store_b.get_signed_download_url(obj_path_b)
            assert signed_b is not None
            dl_bytes_b = raw_b.storage.from_(bucket).download(obj_path_b)
            assert len(dl_bytes_b) > 0
            report["user_b"]["private_storage_upload_and_download"] = "PASS"

        # 5. Direct PostgREST Cross-User RLS Attacks (raw queries without app-side user_id filter!)
        # User A -> User B
        assert raw_a.table("projects").select("*").eq("id", proj_b_id).execute().data == []
        assert raw_a.table("project_revisions").select("*").eq("project_id", proj_b_id).execute().data == []
        assert raw_a.table("generation_history").select("*").eq("project_id", proj_b_id).execute().data == []
        assert raw_a.table("export_history").select("*").eq("project_id", proj_b_id).execute().data == []
        assert raw_a.table("projects").update({"project_name": "HACKED"}).eq("id", proj_b_id).execute().data == []
        assert raw_a.table("projects").delete().eq("id", proj_b_id).execute().data == []
        assert raw_a.table("project_revisions").delete().eq("project_id", proj_b_id).execute().data == []
        try:
            raw_a.table("project_revisions").insert(
                {"project_id": proj_b_id, "user_id": user_a.user_id, "revision_number": 99}
            ).execute()
            raise AssertionError("SECURITY FAILURE: User A inserted revision into User B's project!")
        except AssertionError:
            raise
        except Exception:
            pass
        report["cross_user_isolation"]["user_a_blocked_from_user_b"] = "PASS"

        # User B -> User A
        assert raw_b.table("projects").select("*").eq("id", proj_a_id).execute().data == []
        assert raw_b.table("project_revisions").select("*").eq("project_id", proj_a_id).execute().data == []
        assert raw_b.table("generation_history").select("*").eq("project_id", proj_a_id).execute().data == []
        assert raw_b.table("export_history").select("*").eq("project_id", proj_a_id).execute().data == []
        assert raw_b.table("projects").update({"project_name": "HACKED"}).eq("id", proj_a_id).execute().data == []
        assert raw_b.table("projects").delete().eq("id", proj_a_id).execute().data == []
        assert raw_b.table("project_revisions").delete().eq("project_id", proj_a_id).execute().data == []
        try:
            raw_b.table("project_revisions").insert(
                {"project_id": proj_a_id, "user_id": user_b.user_id, "revision_number": 99}
            ).execute()
            raise AssertionError("SECURITY FAILURE: User B inserted revision into User A's project!")
        except AssertionError:
            raise
        except Exception:
            pass
        report["cross_user_isolation"]["user_b_blocked_from_user_a"] = "PASS"

        # 6. Direct Private Storage Cross-User RLS Attacks (without app prefix check!)
        try:
            raw_a.storage.from_(bucket).download(obj_path_b)
            raise AssertionError("SECURITY FAILURE: User A downloaded User B private storage object!")
        except AssertionError:
            raise
        except Exception:
            report["storage_isolation"]["user_a_blocked_downloading_user_b_file"] = "PASS"

        try:
            raw_b.storage.from_(bucket).download(obj_path_a)
            raise AssertionError("SECURITY FAILURE: User B downloaded User A private storage object!")
        except AssertionError:
            raise
        except Exception:
            report["storage_isolation"]["user_b_blocked_downloading_user_a_file"] = "PASS"

    finally:
        # Clean up ONLY test records & storage files created by this verification run
        if paths_a:
            try:
                raw_a.storage.from_(bucket).remove(paths_a)
            except Exception:
                pass
        if paths_b:
            try:
                raw_b.storage.from_(bucket).remove(paths_b)
            except Exception:
                pass
        if proj_a_id:
            try:
                store_a.delete_project(proj_a_id)
            except Exception:
                pass
        if proj_b_id:
            try:
                store_b.delete_project(proj_b_id)
            except Exception:
                pass
        logout_user(user_a.access_token, user_a.refresh_token)
        logout_user(user_b.access_token, user_b.refresh_token)
        report["auth"]["logout_completed"] = True

    return report


def main() -> int:
    ea = os.getenv("TEST_USER_A_EMAIL", "").strip()
    pa = os.getenv("TEST_USER_A_PASSWORD", "").strip()
    eb = os.getenv("TEST_USER_B_EMAIL", "").strip()
    pb = os.getenv("TEST_USER_B_PASSWORD", "").strip()
    if not all([ea, pa, eb, pb]):
        print(
            "TEST_USER_A_EMAIL / TEST_USER_A_PASSWORD and TEST_USER_B_EMAIL / TEST_USER_B_PASSWORD "
            "are not set in local .env."
        )
        return 2
    res = run_live_verification(ea, pa, eb, pb)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
