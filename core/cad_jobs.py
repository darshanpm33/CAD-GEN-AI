"""Asynchronous CAD Job Runner, Progressive Feature Executor, and Complexity Guard (Module 4).

Supports:
- Pre-flight geometry complexity bounds (Render Free 512 MB safe)
- Progressive feature-by-feature execution trace & failure isolation
- Real step-weighted progress tracking (never fabricates fake percentages)
- Cooperative cancellation & configurable timeouts
- Thread-safe job state store with automatic completed-job retention bounds
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Tuple

from core.cad_engine import (
    _compute_requested_vs_actual,
    cad_execution_slot,
    extract_mesh_via_stl,
    generate_cad_model,
)
from core.custom_cad_engine import _apply_feature, _build_primitive
from core.custom_cad_schemas import CustomCADSpec
from core.feature_registry import plan_feature_execution_order
from core.schemas import BoundingBox, CADModelResult, TemplateType
from core.validators import validate_parameters

JobState = Literal[
    "queued",
    "validating",
    "building_base",
    "applying_features",
    "validating_brep",
    "meshing",
    "completed",
    "failed",
    "cancelled",
]


@dataclass
class ProgressiveStepRecord:
    step_index: int
    step_name: str
    status: Literal["completed", "failed", "cancelled"]
    elapsed_ms: float
    volume_mm3: Optional[float] = None
    error: Optional[str] = None


@dataclass
class CADJobStatus:
    job_id: str
    part_name: str
    template: str
    state: JobState = "queued"
    completed_steps: int = 0
    total_steps: int = 1
    current_stage_label: str = "Queued"
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    finished_at: Optional[str] = None
    elapsed_ms: float = 0.0
    complexity_score: int = 0
    step_trace: List[ProgressiveStepRecord] = field(default_factory=list)
    result: Optional[CADModelResult] = None
    workplane: Any = None
    error_message: Optional[str] = None
    failed_feature_id: Optional[str] = None

    @property
    def progress_fraction(self) -> float:
        if self.state == "completed":
            return 1.0
        if self.total_steps <= 0:
            return 0.0
        return round(min(0.99, max(0.0, self.completed_steps / float(self.total_steps))), 3)


def check_geometry_complexity(template: TemplateType, params: Dict[str, Any]) -> Tuple[bool, str, int]:
    """Pre-flight complexity guard preventing pathological arrays/gear teeth from freezing OpenCASCADE."""
    max_ops = int(os.getenv("CADGEN_MAX_COMPLEXITY_SCORE", "200"))
    score = 1
    if template == TemplateType.CUSTOM_CAD and isinstance(params.get("custom_spec"), dict):
        spec = CustomCADSpec.model_validate(params["custom_spec"])
        score = len(spec.primitives) * 2
        if len(spec.primitives) > 30:
            return False, f"Primitive count ({len(spec.primitives)}) exceeds 30-body complexity budget.", len(spec.primitives)
        for p in spec.primitives:
            if p.teeth_count and int(p.teeth_count) > 120:
                return False, f"Spur gear teeth count ({p.teeth_count}) exceeds 120-tooth stability cap.", score + int(p.teeth_count)
            if p.points and len(p.points) > 500:
                return False, f"Polygon vertex count ({len(p.points)}) exceeds 500-vertex stability cap.", score + len(p.points)
            if p.teeth_count:
                score += max(5, int(p.teeth_count) // 2)
        for f in spec.features:
            if not f.enabled:
                continue
            if f.kind == "linear_hole_pattern":
                cnt = int(f.count_x * f.count_y) if (f.count_x and f.count_y) else int(f.count or 2)
                if cnt > 144:
                    return False, f"Linear hole pattern count ({cnt}) exceeds 144-hole safety cap.", score + cnt
                score += cnt
            elif f.kind == "circular_hole_pattern":
                cnt = int(f.count or 4)
                if cnt > 64:
                    return False, f"Circular hole pattern count ({cnt}) exceeds 64-hole safety cap.", score + cnt
                score += cnt
            else:
                score += 2
    if score > max_ops:
        return False, f"Total CAD feature complexity score ({score}) exceeds limit ({max_ops}).", score
    return True, "", score


def execute_progressive_custom_cad(
    spec: CustomCADSpec,
    part_name: str,
    *,
    include_mesh: bool = True,
    dim_tolerance_mm: float = 0.05,
    timeout_s: float = 30.0,
    cancel_event: Optional[threading.Event] = None,
    job_status: Optional[CADJobStatus] = None,
) -> Tuple[CADModelResult, Any, List[ProgressiveStepRecord]]:
    """Build CustomCADSpec step-by-step with real step progress, cancellation, and failure localization."""
    if not spec.primitives:
        raise ValueError("CustomCADSpec requires at least one primary solid primitive.")
    first_union_idx = next((i for i, p in enumerate(spec.primitives) if p.operation == "union"), None)
    if first_union_idx is None:
        raise ValueError("At least one 'union' base primitive is required.")

    ordered_feats, dep_notes = plan_feature_execution_order(spec.features)
    spec.feature_dependencies = dep_notes
    enabled_feats = [f for f in ordered_feats if f.enabled]

    total_steps = len(spec.primitives) + len(enabled_feats) + (2 if include_mesh else 1)
    if job_status is not None:
        job_status.total_steps = max(1, total_steps)
        job_status.state = "building_base"

    t_start = time.perf_counter()
    trace: List[ProgressiveStepRecord] = []
    features_summary: List[str] = []
    step_no = 0

    def _check_abort(next_label: str) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError(f"CAD job cancelled before '{next_label}'.")
        if (time.perf_counter() - t_start) > timeout_s:
            raise TimeoutError(f"CAD generation exceeded timeout ({timeout_s:.1f}s) at '{next_label}'.")

    with cad_execution_slot():
        # Step 1: Primary union base solid
        p0 = spec.primitives[first_union_idx]
        _check_abort(p0.primitive_id)
        ts = time.perf_counter()
        solid, lbl0 = _build_primitive(p0)
        features_summary.append(lbl0)
        step_no += 1
        trace.append(ProgressiveStepRecord(step_no, f"Base: {lbl0}", "completed", round((time.perf_counter() - ts) * 1000, 1), round(float(solid.val().Volume()), 3)))
        if job_status is not None:
            job_status.completed_steps = step_no
            job_status.current_stage_label = lbl0

        # Remaining union / cut / intersect primitives
        for idx, prim in enumerate(spec.primitives):
            if idx == first_union_idx:
                continue
            _check_abort(prim.primitive_id)
            ts = time.perf_counter()
            part, lbl = _build_primitive(prim)
            if prim.operation == "cut":
                solid = solid.cut(part)
            elif prim.operation == "intersect":
                solid = solid.intersect(part)
            else:
                solid = solid.union(part)
            features_summary.append(lbl)
            step_no += 1
            trace.append(ProgressiveStepRecord(step_no, f"Body: {lbl}", "completed", round((time.perf_counter() - ts) * 1000, 1), round(float(solid.val().Volume()), 3)))
            if job_status is not None:
                job_status.completed_steps = step_no
                job_status.current_stage_label = lbl

        # Feature-by-feature execution
        if job_status is not None and enabled_feats:
            job_status.state = "applying_features"
        for feat in enabled_feats:
            _check_abort(feat.feature_id)
            ts = time.perf_counter()
            try:
                solid, flbl = _apply_feature(solid, feat)
            except Exception as exc:
                if job_status is not None:
                    job_status.failed_feature_id = feat.feature_id
                trace.append(ProgressiveStepRecord(step_no + 1, f"Feature: {feat.feature_id}", "failed", round((time.perf_counter() - ts) * 1000, 1), error=str(exc)))
                raise
            if flbl:
                features_summary.append(flbl)
            step_no += 1
            trace.append(ProgressiveStepRecord(step_no, f"Feature: {flbl or feat.feature_id}", "completed", round((time.perf_counter() - ts) * 1000, 1), round(float(solid.val().Volume()), 3)))
            if job_status is not None:
                job_status.completed_steps = step_no
                job_status.current_stage_label = flbl or feat.feature_id

        # Kernel validation
        if job_status is not None:
            job_status.state = "validating_brep"
            job_status.current_stage_label = "OpenCASCADE B-Rep validation"
        shape = solid.val()
        solids = solid.solids().vals()
        faces = solid.faces().vals()
        edges = solid.edges().vals()
        is_valid = bool(shape.isValid())
        volume = float(shape.Volume())
        area = float(shape.Area())
        bb = shape.BoundingBox()
        com = shape.Center()
        if not is_valid or volume <= 0.0 or len(solids) == 0:
            raise RuntimeError(f"Generated solid failed B-Rep validity (isValid={is_valid}, volume={volume}, solids={len(solids)}).")

        bbox = BoundingBox(
            xmin=round(float(bb.xmin), 4), xmax=round(float(bb.xmax), 4),
            ymin=round(float(bb.ymin), 4), ymax=round(float(bb.ymax), 4),
            zmin=round(float(bb.zmin), 4), zmax=round(float(bb.zmax), 4),
            dx=round(float(bb.xlen), 4), dy=round(float(bb.ylen), 4), dz=round(float(bb.zlen), 4),
        )
        mesh = None
        if include_mesh:
            if job_status is not None:
                job_status.state = "meshing"
                job_status.current_stage_label = "STL mesh tessellation"
            mesh = extract_mesh_via_stl(solid)

    params_dict = {"custom_spec": spec.model_dump(mode="json"), "primitive_count": len(spec.primitives), "feature_count": len(enabled_feats)}
    rva = _compute_requested_vs_actual(TemplateType.CUSTOM_CAD, params_dict, bbox, dim_tolerance_mm=dim_tolerance_mm)
    result = CADModelResult(
        template=TemplateType.CUSTOM_CAD,
        part_name=part_name,
        parameters=params_dict,
        is_valid=is_valid,
        solid_count=len(solids),
        volume_mm3=round(volume, 4),
        surface_area_mm2=round(area, 4),
        bounding_box=bbox,
        center_of_mass=[round(float(com.x), 4), round(float(com.y), 4), round(float(com.z), 4)],
        mesh=mesh,
        feature_summary=features_summary,
        face_count=len(faces),
        edge_count=len(edges),
        requested_vs_actual=rva,
    )
    return result, solid, trace


class CADJobManager:
    """Thread-safe asynchronous CAD generation queue bounded cleanly for Render Free 512 MB."""

    def __init__(self, max_workers: int = 1, max_retained_jobs: int = 40) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cadgen-job")
        self._lock = threading.Lock()
        self._jobs: Dict[str, CADJobStatus] = {}
        self._cancel_flags: Dict[str, threading.Event] = {}
        self._max_retained = max_retained_jobs

    def submit_job(
        self,
        template: TemplateType,
        part_name: str,
        params: Dict[str, Any],
        *,
        include_mesh: bool = True,
        timeout_s: float = 30.0,
        dim_tolerance_mm: float = 0.05,
    ) -> str:
        job_id = uuid.uuid4().hex[:12]
        status = CADJobStatus(job_id=job_id, part_name=part_name, template=template.value)
        cancel_ev = threading.Event()
        with self._lock:
            if len(self._jobs) >= self._max_retained:
                oldest_key = next(iter(self._jobs))
                self._jobs.pop(oldest_key, None)
                self._cancel_flags.pop(oldest_key, None)
            self._jobs[job_id] = status
            self._cancel_flags[job_id] = cancel_ev

        def _worker() -> None:
            t0 = time.perf_counter()
            try:
                status.state = "validating"
                status.current_stage_label = "Parameter & complexity validation"
                val = validate_parameters(template, params)
                if not val.is_valid:
                    msgs = [q.prompt for q in val.clarification_questions] + [i.message for i in val.issues]
                    raise ValueError("; ".join(msgs))
                ok_cplx, c_msg, c_score = check_geometry_complexity(template, params)
                status.complexity_score = c_score
                if not ok_cplx:
                    raise ValueError(c_msg)

                if template == TemplateType.CUSTOM_CAD and isinstance(params.get("custom_spec"), dict):
                    spec = CustomCADSpec.model_validate(params["custom_spec"])
                    res, wp, trace = execute_progressive_custom_cad(
                        spec,
                        part_name,
                        include_mesh=include_mesh,
                        dim_tolerance_mm=dim_tolerance_mm,
                        timeout_s=timeout_s,
                        cancel_event=cancel_ev,
                        job_status=status,
                    )
                    status.step_trace = trace
                else:
                    status.state = "building_base"
                    status.current_stage_label = f"Generating template '{template.value}'"
                    res, wp = generate_cad_model(
                        template,
                        part_name,
                        params,
                        include_mesh=include_mesh,
                        dim_tolerance_mm=dim_tolerance_mm,
                    )
                status.result = res
                status.workplane = wp
                status.state = "completed"
                status.completed_steps = status.total_steps
                status.current_stage_label = "Completed"
            except InterruptedError as exc:
                status.state = "cancelled"
                status.error_message = str(exc)
                status.current_stage_label = "Cancelled"
            except Exception as exc:
                status.state = "failed"
                status.error_message = str(exc)
                status.current_stage_label = f"Failed ({type(exc).__name__})"
            finally:
                status.elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                status.finished_at = datetime.now().isoformat(timespec="seconds")

        self._executor.submit(_worker)
        return job_id

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_flags.get(job_id)
            st = self._jobs.get(job_id)
        if ev is not None:
            ev.set()
            if st is not None and st.state == "queued":
                st.state = "cancelled"
            return True
        return False

    def get_status(self, job_id: str) -> Optional[CADJobStatus]:
        with self._lock:
            return self._jobs.get(job_id)

    def wait_for_job(self, job_id: str, poll_interval_s: float = 0.05, timeout_s: float = 45.0) -> CADJobStatus:
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            st = self.get_status(job_id)
            if st is None:
                raise KeyError(f"Unknown CAD job id: {job_id}")
            if st.state in ("completed", "failed", "cancelled"):
                return st
            time.sleep(poll_interval_s)
        self.cancel_job(job_id)
        st = self.get_status(job_id)
        if st is None:
            raise TimeoutError(f"CAD job {job_id} disappeared.")
        return st


GLOBAL_CAD_JOB_MANAGER = CADJobManager()
