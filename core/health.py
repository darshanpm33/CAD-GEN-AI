"""Runtime health checks for CADGEN AI deployment probes."""

from __future__ import annotations

import json
import os
from typing import Any, Dict

import cadquery as cq

from core.supabase_client import get_cadgen_env, is_production_mode, is_supabase_configured


def run_health_check() -> Dict[str, Any]:
    cad_ok = False
    try:
        box = cq.Workplane("XY").box(10, 10, 10)
        cad_ok = bool(box.val().isValid()) and abs(float(box.val().Volume()) - 1000.0) < 1e-4
    except Exception:
        cad_ok = False

    supabase_ok = is_supabase_configured()
    prod_ok = (not is_production_mode()) or supabase_ok
    overall_ok = cad_ok and prod_ok
    return {
        "status": "ok" if overall_ok else "degraded",
        "environment": get_cadgen_env(),
        "cad_engine_ok": cad_ok,
        "supabase_configured": supabase_ok,
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "production_config_valid": prod_ok,
    }


if __name__ == "__main__":
    res = run_health_check()
    print(json.dumps(res, indent=2))
    raise SystemExit(0 if res["status"] == "ok" else 1)
