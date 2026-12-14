"""Executable benchmark runner for compositional CADGEN AI Feature Engine (100+ cases)."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

import cadquery as cq

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.cad_engine import generate_cad_model
from core.chatbot_agent import init_new_conversation, process_chat_message
from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec
from core.exporter import export_all_verified
from core.feature_registry import (
    build_feature_spec_from_registry,
    make_custom_spec_with_primitive,
)
from core.schemas import TemplateType


def _execute_case(case: Dict[str, Any], tmp_dir: Path) -> Dict[str, Any]:
    mode = case["mode"]
    payload = case["payload"]
    expect_valid = bool(case["expect_valid"])
    t0 = time.perf_counter()

    try:
        if mode == "registry":
            spec = make_custom_spec_with_primitive(payload["primitive"], payload["params"])
            model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, spec.part_name, {"custom_spec": spec.model_dump()}, include_mesh=False)
        elif mode == "base_plus_feature":
            base = payload["base"]
            spec = make_custom_spec_with_primitive(base["kind"], base["params"])
            feat = build_feature_spec_from_registry(payload["feature"], payload["params"], "bench_feat")
            spec.features.append(feat)
            model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, "BenchPart", {"custom_spec": spec.model_dump()}, include_mesh=False)
        elif mode == "boolean_pair":
            p1 = SolidPrimitiveSpec(**payload["first"])
            p2 = SolidPrimitiveSpec(**payload["second"])
            spec = CustomCADSpec(part_name="BooleanPair", primitives=[p1, p2])
            model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, spec.part_name, {"custom_spec": spec.model_dump()}, include_mesh=False)
        elif mode == "mirror_test":
            prim = SolidPrimitiveSpec(
                primitive_id="half",
                kind="box",
                length=payload["length"],
                width=payload["width"],
                height=payload["height"],
                center=[payload["offset_x"], 0.0, 0.0],
                anchor="z_bottom",
            )
            feat = CADFeatureSpec(feature_id="m1", kind="mirror", mirror_plane=payload["plane"])
            spec = CustomCADSpec(part_name="MirrorSolid", primitives=[prim], features=[feat])
            model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, spec.part_name, {"custom_spec": spec.model_dump()}, include_mesh=False)
        elif mode == "composite":
            prims = [SolidPrimitiveSpec(**p) for p in payload["primitives"]]
            feats = [CADFeatureSpec(**f) for f in payload["features"]]
            spec = CustomCADSpec(part_name="CompositePart", primitives=prims, features=feats)
            model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, spec.part_name, {"custom_spec": spec.model_dump()}, include_mesh=False)
        elif mode == "chat_single":
            st = init_new_conversation()
            out = process_chat_message(st, payload["prompt"], prefer_gemini=False)
            if not expect_valid:
                ok = out.clarification_needed and not out.regenerated
                return {"passed": ok, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": "" if ok else f"Expected clarification/rejection, got regen={out.regenerated}"}
            if not out.regenerated or out.state.last_valid_model is None:
                return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": f"Chat failed to regenerate: {out.assistant_reply[:120]}"}
            model = out.state.last_valid_model
            wp = None
        elif mode == "chat_sequence":
            st = init_new_conversation()
            for turn_idx, msg in enumerate(payload["turns"], 1):
                out = process_chat_message(st, msg, prefer_gemini=False)
                st = out.state
                if not out.regenerated or st.last_valid_model is None:
                    return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": f"Turn {turn_idx} failed: {out.assistant_reply[:120]}"}
            model = st.last_valid_model
            wp = None
            exp_bb = payload.get("expected_final_bbox") or {}
            if exp_bb:
                bb = model.bounding_box
                err = max(abs(bb.dx - exp_bb["dx"]), abs(bb.dy - exp_bb["dy"]), abs(bb.dz - exp_bb["dz"]))
                if err > 0.15:
                    return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": f"Final sequence bbox delta={err:.3f} mm"}
        else:
            return {"passed": False, "elapsed_ms": 0.0, "reason": f"Unknown mode {mode}"}

        if not expect_valid:
            return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": "Expected rejection/clarification but succeeded"}

        if not model.is_valid or model.volume_mm3 <= 0:
            return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": "Invalid solid / zero volume"}

        bbox_err = 0.0
        exp_bb = case.get("expected_bbox")
        if exp_bb:
            bb = model.bounding_box
            bbox_err = max(
                abs(bb.dx - exp_bb["dx"]),
                abs(bb.dy - exp_bb["dy"]),
                abs(bb.dz - exp_bb["dz"]),
            )
            if bbox_err > 0.15:
                return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": f"BBox mismatch {bbox_err:.3f} mm"}

        if case.get("verify_export"):
            if wp is None:
                from core.cad_engine import build_cadquery_workplane

                wp, _ = build_cadquery_workplane(model.template, model.parameters)
            case_dir = tmp_dir / case["id"]
            bundle, _ = export_all_verified(wp=wp, model=model, export_dir=case_dir, revision_number=1)
            for fmt in ("STEP", "STL", "DXF", "PDF", "PNG"):
                if not bundle.files[fmt].verified:
                    return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": f"{fmt} export verification failed"}
            if not bundle.all_verified or not bundle.zip_path or bundle.zip_size_bytes <= 0:
                return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": "ZIP verification failed"}

        return {"passed": True, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "bbox_err_mm": round(bbox_err, 5), "reason": ""}

    except Exception as exc:
        if not expect_valid:
            return {"passed": True, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "bbox_err_mm": 0.0, "reason": f"Expected rejection: {exc}"}
        return {"passed": False, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1), "reason": f"{type(exc).__name__}: {exc}"}


def run_feature_benchmarks(dataset_path: Path | None = None) -> Dict[str, Any]:
    path = dataset_path or (ROOT_DIR / "benchmarks" / "feature_benchmark_dataset.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases: List[Dict[str, Any]] = raw["cases"]

    passed = 0
    per_cat: Dict[str, Dict[str, int]] = {}
    bbox_errs: List[float] = []
    timings_ms: List[float] = []
    failures: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp_dir = Path(tmp_str)
        for case in cases:
            cat = case["category"]
            per_cat.setdefault(cat, {"total": 0, "passed": 0})
            per_cat[cat]["total"] += 1

            outcome = _execute_case(case, tmp_dir)
            timings_ms.append(float(outcome.get("elapsed_ms", 0.0)))
            if "bbox_err_mm" in outcome:
                bbox_errs.append(float(outcome["bbox_err_mm"]))
            if outcome["passed"]:
                passed += 1
                per_cat[cat]["passed"] += 1
            else:
                failures.append({"id": case["id"], "category": cat, "kind": case["kind"], "reason": outcome["reason"]})

    total = len(cases)
    summary = {
        "total_cases": total,
        "passed_cases": passed,
        "failed_cases": total - passed,
        "overall_pass_rate_pct": round(100.0 * passed / max(1, total), 2),
        "mean_bbox_error_mm": round(sum(bbox_errs) / max(1, len(bbox_errs)), 5),
        "max_bbox_error_mm": round(max(bbox_errs, default=0.0), 5),
        "mean_elapsed_ms": round(sum(timings_ms) / max(1, len(timings_ms)), 2),
        "per_category": per_cat,
        "failures": failures,
    }
    return summary


if __name__ == "__main__":
    summary = run_feature_benchmarks()
    print(json.dumps(summary, indent=2))
    if summary["failed_cases"] > 0:
        sys.exit(1)
