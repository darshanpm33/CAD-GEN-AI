"""Revision management, diff comparison, and confirmation gate.

Non-negotiable rule:
- Never overwrite a revision without user confirmation.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import cadquery as cq

from core.cad_engine import generate_cad_model
from core.llm_parser import parse_revision_instruction
from core.rules import evaluate_design_rules
from core.schemas import (
    CADModelResult,
    ParameterDiffItem,
    RevisionDiff,
    RevisionRecord,
    RuleCheckReport,
    TemplateType,
)
from core.templates import get_template_specs


def build_revision_record(
    revision_number: int,
    instruction: str,
    template: TemplateType,
    part_name: str,
    parameters: Dict[str, Any],
    include_mesh: bool = True,
) -> Tuple[RevisionRecord, CADModelResult, cq.Workplane, RuleCheckReport]:
    """Generate CAD model and rule report for a revision."""
    model, wp = generate_cad_model(template, part_name, parameters, include_mesh=include_mesh)
    report = evaluate_design_rules(template, parameters, model=model)
    record = RevisionRecord(
        revision_number=revision_number,
        instruction=instruction,
        template=template,
        part_name=part_name,
        parameters=dict(parameters),
        is_valid_solid=model.is_valid,
        volume_mm3=model.volume_mm3,
        surface_area_mm2=model.surface_area_mm2,
        bounding_box=model.bounding_box,
        feature_summary=model.feature_summary,
        rule_report=report,
        confirmed=True,
    )
    return record, model, wp, report


def compute_revision_diff(old_rev: RevisionRecord, new_rev: RevisionRecord, instruction: str) -> RevisionDiff:
    """Compute parameter-level, feature-level, and geometric deltas between two revisions."""
    specs = get_template_specs(new_rev.template)
    ordered_keys = [s.name for s in specs]
    for k in set(old_rev.parameters.keys()) | set(new_rev.parameters.keys()):
        if k not in ordered_keys:
            ordered_keys.append(k)

    param_diffs: List[ParameterDiffItem] = []
    for key in ordered_keys:
        ov = old_rev.parameters.get(key)
        nv = new_rev.parameters.get(key)
        if ov is None and nv is not None:
            param_diffs.append(
                ParameterDiffItem(parameter=key, old_value=None, new_value=nv, change_type="added")
            )
        elif ov is not None and nv is None:
            param_diffs.append(
                ParameterDiffItem(parameter=key, old_value=ov, new_value=None, change_type="removed")
            )
        elif ov != nv:
            delta = None
            if isinstance(ov, (int, float)) and isinstance(nv, (int, float)) and not isinstance(ov, bool):
                delta = round(float(nv) - float(ov), 4)
            param_diffs.append(
                ParameterDiffItem(
                    parameter=key, old_value=ov, new_value=nv, delta=delta, change_type="modified"
                )
            )
        else:
            param_diffs.append(
                ParameterDiffItem(parameter=key, old_value=ov, new_value=nv, change_type="unchanged")
            )

    old_feats = set(old_rev.feature_summary)
    new_feats = set(new_rev.feature_summary)
    features_added = sorted(new_feats - old_feats)
    features_removed = sorted(old_feats - new_feats)

    vol_delta = round(new_rev.volume_mm3 - old_rev.volume_mm3, 4)
    bbox_delta = {
        "dx": round(new_rev.bounding_box.dx - old_rev.bounding_box.dx, 4),
        "dy": round(new_rev.bounding_box.dy - old_rev.bounding_box.dy, 4),
        "dz": round(new_rev.bounding_box.dz - old_rev.bounding_box.dz, 4),
    }

    return RevisionDiff(
        from_revision=old_rev.revision_number,
        to_revision=new_rev.revision_number,
        instruction=instruction,
        parameter_diffs=param_diffs,
        features_added=features_added,
        features_removed=features_removed,
        old_volume_mm3=old_rev.volume_mm3,
        new_volume_mm3=new_rev.volume_mm3,
        volume_delta_mm3=vol_delta,
        old_bbox=old_rev.bounding_box,
        new_bbox=new_rev.bounding_box,
        bbox_delta_mm=bbox_delta,
    )


def stage_revision_from_instruction(
    current_rev: RevisionRecord,
    instruction: str,
    prefer_gemini: bool = True,
) -> Tuple[RevisionRecord, RevisionDiff, CADModelResult, cq.Workplane, RuleCheckReport, str, List[str]]:
    """Stage a pending revision from natural language without overwriting current_rev."""
    updated_params, parser_mode, notes = parse_revision_instruction(
        instruction=instruction,
        template=current_rev.template,
        current_params=current_rev.parameters,
        prefer_gemini=prefer_gemini,
    )
    next_num = current_rev.revision_number + 1
    new_rev, model, wp, report = build_revision_record(
        revision_number=next_num,
        instruction=instruction,
        template=current_rev.template,
        part_name=current_rev.part_name,
        parameters=updated_params,
        include_mesh=True,
    )
    new_rev.confirmed = False  # Pending user confirmation!
    diff = compute_revision_diff(current_rev, new_rev, instruction)
    return new_rev, diff, model, wp, report, parser_mode, notes
