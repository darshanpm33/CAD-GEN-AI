"""Executable Module 6 Real-World Benchmark Runner (100 cases across 6 buckets)."""

from __future__ import annotations

import io
import json
import math
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

import cv2
import ezdxf
import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.cad_engine import build_cadquery_workplane, generate_cad_model
from core.chatbot_agent import init_new_conversation, process_chat_message
from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec
from core.exporter import export_all_verified
from core.feature_registry import make_custom_spec_with_primitive
from core.multiview_reconstructor import analyze_multiview_drawing
from core.schemas import TemplateType
from core.sketch_analyzer import analyze_2d_upload, analyze_image_bytes
from core.sketch_cad_builder import structured_geometry_to_params
from core.sketch_schemas import DetectedDimension2D


def _make_dxf_bytes(shape: str, insunits: int = 4) -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = insunits
    msp = doc.modelspace()
    if shape == "rect":
        msp.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True)
    elif shape == "rect_inch":
        doc.header["$INSUNITS"] = 1
        msp.add_lwpolyline([(0, 0), (4, 0), (4, 3), (0, 3)], close=True)
    elif shape == "circle":
        msp.add_circle((0, 0), radius=40.0)
    elif shape == "l_profile":
        msp.add_lwpolyline([(0, 0), (80, 0), (80, 12), (12, 12), (12, 65), (0, 65)], close=True)
    elif shape == "c_profile":
        msp.add_lwpolyline([(0, 0), (60, 0), (60, 10), (10, 10), (10, 70), (60, 70), (60, 80), (0, 80)], close=True)
    elif shape == "plate_holes":
        msp.add_lwpolyline([(0, 0), (120, 0), (120, 80), (0, 80)], close=True)
        for cx, cy in ((15, 15), (105, 15), (105, 65), (15, 65)):
            msp.add_circle((cx, cy), radius=4.0)
    elif shape == "flange":
        msp.add_circle((0, 0), radius=55.0)
        msp.add_circle((0, 0), radius=15.0)
        for i in range(6):
            a = 2 * math.pi * i / 6
            msp.add_circle((38 * math.cos(a), 38 * math.sin(a)), radius=4.0)
    elif shape == "multi_outer":
        msp.add_lwpolyline([(0, 0), (45, 0), (45, 45), (0, 45)], close=True)
        msp.add_lwpolyline([(70, 0), (115, 0), (115, 45), (70, 45)], close=True)
    elif shape == "slot_plate":
        msp.add_lwpolyline([(0, 0), (110, 0), (110, 70), (0, 70)], close=True)
        msp.add_lwpolyline([(30, 30), (80, 30), (80, 40), (30, 40)], close=True)
    elif shape == "open_only":
        msp.add_line((0, 0), (80, 0))
        msp.add_line((80, 0), (80, 50))
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _make_png_bytes(shape: str) -> bytes:
    img = np.full((420, 560, 3), 255, dtype=np.uint8)
    if shape in ("png_rect", "png_plate_holes"):
        cv2.rectangle(img, (80, 90), (480, 330), (20, 20, 20), 4)
        if shape == "png_plate_holes":
            for cx, cy in ((130, 140), (430, 140), (430, 280), (130, 280)):
                cv2.circle(img, (cx, cy), 14, (20, 20, 20), 3)
    elif shape == "png_circle":
        cv2.circle(img, (280, 210), 130, (20, 20, 20), 4)
        cv2.circle(img, (280, 210), 40, (20, 20, 20), 3)
    elif shape == "png_l_profile":
        pts = np.array([[100, 330], [420, 330], [420, 270], [170, 270], [170, 90], [100, 90]], dtype=np.int32)
        cv2.polylines(img, [pts], isClosed=True, color=(20, 20, 20), thickness=4)
    elif shape == "sheet_4view":
        cv2.rectangle(img, (50, 40), (240, 170), (20, 20, 20), 3)
        cv2.rectangle(img, (50, 230), (240, 310), (20, 20, 20), 3)
        cv2.rectangle(img, (310, 230), (420, 310), (20, 20, 20), 3)
        cv2.polylines(img, [np.array([[340, 60], [460, 60], [490, 120], [370, 120]])], True, (20, 20, 20), 3)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return bytes(buf)


def _make_pdf_bytes(raster_only: bool = False, with_holes: bool = False) -> bytes:
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=500, height=400)
    if raster_only:
        page.insert_image(fitz.Rect(20, 20, 460, 340), stream=_make_png_bytes("png_rect"))
    else:
        page.draw_rect(fitz.Rect(80, 80, 380, 260), width=2)
        if with_holes:
            page.draw_circle(fitz.Point(120, 120), 14, width=1.5)
            page.draw_circle(fitz.Point(340, 220), 14, width=1.5)
        page.insert_text(fitz.Point(180, 65), "120 mm")
    raw = doc.tobytes()
    doc.close()
    return raw


def _run_one(case: Dict[str, Any], tmp_dir: Path) -> Dict[str, Any]:
    spec = case["spec"]
    runner = spec["runner"]
    expect_valid = bool(case["expect_valid"])
    t0 = time.perf_counter()
    model = None
    wp = None

    try:
        if runner == "chat":
            out = process_chat_message(init_new_conversation(), spec["prompt"], prefer_gemini=False)
            if not out.regenerated or out.state.last_valid_model is None:
                return {"passed": False, "elapsed_ms": (time.perf_counter() - t0) * 1000, "reason": out.assistant_reply[:120]}
            model = out.state.last_valid_model
        elif runner == "chat_sequence":
            st = init_new_conversation()
            for t in spec["turns"]:
                out = process_chat_message(st, t, prefer_gemini=False)
                st = out.state
                if not out.regenerated or st.last_valid_model is None:
                    return {"passed": False, "elapsed_ms": (time.perf_counter() - t0) * 1000, "reason": f"Turn '{t}' failed"}
            model = st.last_valid_model
        elif runner == "registry":
            cs = make_custom_spec_with_primitive(spec["primitive"], spec.get("params") or {})
            model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, cs.part_name, {"custom_spec": cs.model_dump()})
        elif runner == "composite":
            prims = [SolidPrimitiveSpec(**p) for p in spec["primitives"]]
            feats = [CADFeatureSpec(**f) for f in spec["features"]]
            cs = CustomCADSpec(part_name=spec.get("name", "Composite"), primitives=prims, features=feats)
            model, wp = generate_cad_model(TemplateType.CUSTOM_CAD, cs.part_name, {"custom_spec": cs.model_dump()})
        elif runner == "dxf_2d":
            opts = spec.get("opts") or {}
            dxf = _make_dxf_bytes(spec["shape"])
            geom = analyze_2d_upload("sketch.dxf", dxf, extrusion_depth_mm=12.0)
            geom.extrusion.fillet_radius_mm = float(opts.get("fillet") or 0.0)
            params = structured_geometry_to_params(geom)
            model, wp = generate_cad_model(TemplateType.SKETCH_2D, case["kind"], params)
        elif runner == "img_pdf_2d":
            opts = spec.get("opts") or {}
            sh = spec["shape"]
            if sh.startswith("png_"):
                raw = _make_png_bytes(sh)
                if opts.get("two_pt"):
                    geom = analyze_image_bytes(
                        f"{sh}.png", raw, point1_px=[80.0, 210.0], point2_px=[480.0, 210.0], reference_target_mm=float(opts["target_mm"]), extrusion_depth_mm=10.0
                    )
                elif opts.get("auto_annotation_mm"):
                    ann = [DetectedDimension2D(dim_id="a1", label="Length", value_mm=float(opts["auto_annotation_mm"]), source="gemini_vision")]
                    geom = analyze_image_bytes(f"{sh}.png", raw, known_annotations=ann, extrusion_depth_mm=10.0)
                else:
                    geom = analyze_2d_upload(f"{sh}.png", raw, mm_per_px=opts.get("mm_per_px"), reference_target_mm=opts.get("ref_mm"), extrusion_depth_mm=10.0)
            elif sh == "pdf_rect":
                geom = analyze_2d_upload("part.pdf", _make_pdf_bytes(False, False), extrusion_depth_mm=10.0)
            elif sh == "pdf_plate_holes":
                geom = analyze_2d_upload("part_holes.pdf", _make_pdf_bytes(False, True), extrusion_depth_mm=10.0)
            else:
                geom = analyze_2d_upload("scan.pdf", _make_pdf_bytes(True, False), reference_target_mm=opts.get("ref_mm"), extrusion_depth_mm=10.0)
            params = structured_geometry_to_params(geom)
            model, wp = generate_cad_model(TemplateType.SKETCH_2D, case["kind"], params)
        elif runner == "multiview":
            var = spec["variant"]
            if var in ("front_top_plate", "front_top_mounting", "front_top_flange", "front_top_inferred_t", "front_top_c_channel", "front_top_l_bracket", "front_top_2holes"):
                sh = {"front_top_plate": "rect", "front_top_mounting": "plate_holes", "front_top_flange": "flange", "front_top_c_channel": "c_profile", "front_top_l_bracket": "l_profile"}.get(var, "plate_holes")
                p_bytes = _make_dxf_bytes(sh)
                s_bytes = _make_dxf_bytes("rect")
                ext_d = None if var == "front_top_inferred_t" else 12.0
                geom = analyze_multiview_drawing("top.dxf", p_bytes, side_filename="front.dxf", side_bytes=s_bytes, extrusion_depth_mm=ext_d, prefer_gemini=False)
                tpl = geom.matched_template or TemplateType.SKETCH_2D
                params = geom.template_parameters if tpl != TemplateType.SKETCH_2D else structured_geometry_to_params(geom)
                model, wp = generate_cad_model(tpl, var, params)
            elif var == "front_top_inch":
                p_bytes = _make_dxf_bytes("rect_inch")
                geom = analyze_multiview_drawing("top_in.dxf", p_bytes, extrusion_depth_mm=25.4, prefer_gemini=False)
                params = geom.template_parameters if geom.matched_template != TemplateType.SKETCH_2D else structured_geometry_to_params(geom)
                model, wp = generate_cad_model(geom.matched_template or TemplateType.SKETCH_2D, var, params)
            else:
                geom = analyze_multiview_drawing("sheet.png", _make_png_bytes("sheet_4view"), reference_target_mm=120.0, extrusion_depth_mm=10.0, prefer_gemini=False)
                assert geom.drawing_orientation in ("multi_view", "single_view")
                model, wp = generate_cad_model(TemplateType.SKETCH_2D, var, structured_geometry_to_params(geom))
        elif runner == "amb_2d_uncalibrated":
            geom = analyze_2d_upload("raw.png", _make_png_bytes("png_rect"), extrusion_depth_mm=10.0)
            ok = (not geom.valid_for_cad) and ("scale_calibration" in geom.missing_parameters) and bool(geom.calibration_guidance)
            return {"passed": ok, "elapsed_ms": (time.perf_counter() - t0) * 1000, "dim_err_mm": 0.0, "is_invalid_solid": False}
        elif runner == "amb_dxf_open":
            geom = analyze_2d_upload("open.dxf", _make_dxf_bytes("open_only"), extrusion_depth_mm=10.0)
            ok = not geom.valid_for_cad
            return {"passed": ok, "elapsed_ms": (time.perf_counter() - t0) * 1000, "dim_err_mm": 0.0, "is_invalid_solid": False}
        elif runner == "amb_chat":
            out = process_chat_message(init_new_conversation(), spec["prompt"], prefer_gemini=False)
            ok = out.clarification_needed and not out.regenerated and out.state.last_valid_model is None
            return {"passed": ok, "elapsed_ms": (time.perf_counter() - t0) * 1000, "dim_err_mm": 0.0, "is_invalid_solid": False}
        elif runner == "conflict_chat":
            o1 = process_chat_message(init_new_conversation(), spec["setup"], prefer_gemini=False)
            prev_vol = o1.state.last_valid_model.volume_mm3
            o2 = process_chat_message(o1.state, spec["bad"], prefer_gemini=False)
            ok = (not o2.regenerated) and (o2.error_message is not None) and (o2.state.last_valid_model.volume_mm3 == prev_vol)
            return {"passed": ok, "elapsed_ms": (time.perf_counter() - t0) * 1000, "dim_err_mm": 0.0, "is_invalid_solid": False}

        if not expect_valid or model is None or not model.is_valid or model.volume_mm3 <= 0:
            return {"passed": False, "elapsed_ms": (time.perf_counter() - t0) * 1000, "is_invalid_solid": True, "reason": "Invalid or null CAD model"}

        rva = model.requested_vs_actual or {}
        deltas = list((rva.get("abs_delta_mm") or {}).values())
        max_delta = max(deltas, default=0.0)
        export_ok = True
        if case.get("verify_export"):
            if wp is None:
                wp, _ = build_cadquery_workplane(model.template, model.parameters)
            bun, _ = export_all_verified(wp=wp, model=model, export_dir=tmp_dir / case["id"], revision_number=1)
            export_ok = bool(bun.all_verified and bun.zip_path and bun.zip_size_bytes > 0)

        return {
            "passed": bool(model.is_valid and export_ok and rva.get("within_tolerance", True)),
            "elapsed_ms": (time.perf_counter() - t0) * 1000,
            "dim_err_mm": max_delta,
            "is_invalid_solid": not model.is_valid,
            "export_checked": bool(case.get("verify_export")),
            "export_ok": export_ok,
        }
    except Exception as exc:
        return {"passed": False, "elapsed_ms": (time.perf_counter() - t0) * 1000, "is_invalid_solid": True, "reason": f"{type(exc).__name__}: {exc}"}


def run_real_world_benchmarks(dataset_path: Path | None = None) -> Dict[str, Any]:
    p = dataset_path or (ROOT_DIR / "benchmarks" / "real_world_benchmark_dataset.json")
    raw = json.loads(p.read_text(encoding="utf-8"))
    cases = raw["cases"]

    per_bucket: Dict[str, Dict[str, int]] = {}
    timings: List[float] = []
    dim_errs: List[float] = []
    invalid_solids = 0
    exports_checked = 0
    exports_passed = 0
    failures: List[Dict[str, Any]] = []
    total_passed = 0

    with tempfile.TemporaryDirectory() as td:
        tmp_dir = Path(td)
        for case in cases:
            bkt = case["bucket"]
            per_bucket.setdefault(bkt, {"total": 0, "passed": 0})
            per_bucket[bkt]["total"] += 1

            res = _run_one(case, tmp_dir)
            timings.append(float(res.get("elapsed_ms", 0.0)))
            if "dim_err_mm" in res:
                dim_errs.append(float(res["dim_err_mm"]))
            if res.get("is_invalid_solid"):
                invalid_solids += 1
            if res.get("export_checked"):
                exports_checked += 1
                if res.get("export_ok"):
                    exports_passed += 1

            if res["passed"]:
                total_passed += 1
                per_bucket[bkt]["passed"] += 1
            else:
                failures.append({"id": case["id"], "bucket": bkt, "kind": case["kind"], "reason": res.get("reason", "Failed")})

    total = len(cases)
    cplx_tot = per_bucket.get("complex_20", {}).get("total", 0)
    cplx_pass = per_bucket.get("complex_20", {}).get("passed", 0)
    return {
        "total_cases": total,
        "passed_cases": total_passed,
        "failed_cases": total - total_passed,
        "successful_generation_rate_pct": round(100.0 * total_passed / max(1, total), 2),
        "large_complex_failure_rate_pct": round(100.0 * (cplx_tot - cplx_pass) / max(1, cplx_tot), 2),
        "invalid_geometry_rate_pct": round(100.0 * invalid_solids / max(1, total), 2),
        "mean_dimensional_error_mm": round(sum(dim_errs) / max(1, len(dim_errs)), 5),
        "max_dimensional_error_mm": round(max(dim_errs, default=0.0), 5),
        "avg_generation_time_ms": round(sum(timings) / max(1, len(timings)), 2),
        "export_reimport_checked": exports_checked,
        "export_reimport_passed": exports_passed,
        "per_bucket": per_bucket,
        "failures": failures,
    }


if __name__ == "__main__":
    summary = run_real_world_benchmarks()
    print(json.dumps(summary, indent=2))
    if summary["failed_cases"] > 0:
        sys.exit(1)
