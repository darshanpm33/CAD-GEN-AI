"""Conversational AI CAD Agent powered by Gemini structured JSON + deterministic engine.

Non-negotiable design & safety principles:
- Gemini ONLY extracts structured CAD specifications & conversational replies; zero AI code execution.
- Missing essential dimensions always trigger conversational clarification (never guessed).
- Follow-up messages mutate ONLY targeted parameters/features of the active design.
- Questions / explanations NEVER trigger unnecessary 3D CAD regeneration.
- Failed CAD regenerations preserve `state.last_valid_model` intact.
"""

from __future__ import annotations

import copy
import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, Field

from core.chatbot_schemas import (
    WELCOME_MESSAGE,
    ChatbotConversationState,
    ChatbotSpecSnapshot,
    ChatDesignSnapshot,
    ChatMessage,
    ChatTurnOutcome,
)
from core.custom_cad_schemas import CADFeatureSpec, CustomCADSpec, SolidPrimitiveSpec
from core.llm_parser import (
    _GeminiRevisionPayload,
    _extract_hole_count,
    _extract_value_near_keywords,
    _get_gemini_client,
    _get_gemini_models,
    _sanitize_error_reason,
    _unit_multiplier,
    parse_natural_language,
    parse_revision_instruction,
)
from core.materials import estimate_mass
from core.rate_limiter import GEMINI_RATE_LIMITER
from core.revisions import build_revision_record
from core.schemas import CADModelResult, RuleCheckReport, TemplateType
from core.templates import get_template_display_name, get_template_specs
from core.validators import validate_parameters

logger = logging.getLogger("cadgen.chatbot")

_U = r'(?:mm|millimeters?|cm|centimeters?|meters?|m|inches|inch|in|")'


class _GeminiChatActionPayload(BaseModel):
    intent: str = Field(
        description="One of: new_design, modify_design, question, clarify_answer, regenerate, revert, unsupported"
    )
    assistant_message: str
    requires_clarification: bool = False
    missing_dimensions: List[str] = Field(default_factory=list)
    proposed_changes_summary: List[str] = Field(default_factory=list)
    part_name: Optional[str] = None
    target_mode: str = Field(default="unchanged", description="template, custom_cad, or unchanged")
    template_name: Optional[str] = Field(
        default=None,
        description="If target_mode=template: shaft, stepped_shaft, rectangular_plate, mounting_plate, circular_flange, l_bracket",
    )
    template_updates: Optional[_GeminiRevisionPayload] = None
    custom_primitives: Optional[List[SolidPrimitiveSpec]] = None
    custom_features: Optional[List[CADFeatureSpec]] = None
    explicit_items: List[str] = Field(default_factory=list)
    interpretation_items: List[str] = Field(default_factory=list)
    default_items: List[str] = Field(default_factory=list)


_CHAT_SYSTEM_PROMPT = """You are CADGEN AI, an intelligent conversational mechanical CAD design assistant.
You help engineers create, modify, and analyse actual 3D B-Rep CAD models via validated JSON specifications.

CRITICAL ENGINEERING & SAFETY RULES:
1. NEVER invent essential missing dimensions (lengths, diameters, thicknesses, hole diameters, step dimensions, blind/pocket depths). If required dimensions are missing, set requires_clarification=true, list them in missing_dimensions, and ask concisely.
2. Follow-up messages (e.g. 'apply a 3 mm fillet to all edges', 'add a 5 mm central through-hole', 'add a 10 x 5 mm rectangular pocket on the top face', 'change cube height to 40 mm') MUST modify ONLY the targeted part/feature while preserving all unrelated primitives, holes, and compatible features!
3. If the user asks a question ('explain the current model', 'what is the weight/volume?', 'list features'), set intent='question', target_mode='unchanged', requires_clarification=false so NO unnecessary CAD regeneration occurs.
4. For combinations of shapes, cubes, cylinders, cones, spheres, hex/tri prisms, lofts, sweeps, shells, pockets, counterbores, countersinks, keyways, mirrors, or simplified mechanical components (nut, bolt, washer, bush, spacer, bearing_simplified, pulley, gear_simplified, coupling, housing, enclosure), use target_mode='custom_cad' with explicit custom_primitives (all in mm) and custom_features.
   - Standard XY centering: cubes/boxes/plates at center=[0,0,0] with anchor='z_bottom'. Vertical attachments placed on top have center=[0,0,base_height] with anchor='z_bottom'.
   - Simplified fasteners/gears/bearings are non-certified envelopes; disclose any defaults cleanly in default_items.
5. Convert cm (x10), m (x1000), and inches (x25.4) into millimeters (mm).
6. For unsupported freeform/organic geometry (complex sculpted surfaces, organic NURBS/airfoils), set intent='unsupported' and explain cleanly.
"""


def init_new_conversation(user_id: str = "local_dev", title: str = "New CAD Design") -> ChatbotConversationState:
    """Create a fresh conversation seeded with the CADGEN AI greeting."""
    state = ChatbotConversationState(user_id=user_id, title=title)
    state.append_message(
        ChatMessage(
            role="assistant",
            content=WELCOME_MESSAGE,
            intent="greeting",
            action_taken="initialized",
        )
    )
    return state


def custom_spec_to_model_params(spec: CustomCADSpec) -> Dict[str, Any]:
    return {
        "custom_spec": spec.model_dump(mode="json"),
        "primitive_count": len(spec.primitives),
        "feature_count": sum(1 for f in spec.features if f.enabled),
    }


def convert_template_to_custom_spec(template: TemplateType, params: Dict[str, Any], part_name: str) -> CustomCADSpec:
    """Convert any of the 6 predefined templates cleanly into an equivalent compositional CustomCADSpec."""
    primitives: List[SolidPrimitiveSpec] = []
    features: List[CADFeatureSpec] = []
    notes: List[str] = [f"Converted from template '{template.value}' into custom compositional CAD spec."]

    if template == TemplateType.RECTANGULAR_PLATE:
        L = float(params["length"])
        W = float(params["width"])
        T = float(params["thickness"])
        primitives.append(SolidPrimitiveSpec(primitive_id="base_plate", kind="box", length=L, width=W, height=T, center=[0.0, 0.0, 0.0], anchor="z_bottom", label=f"Plate {L:g}×{W:g}×{T:g} mm"))
        if bool(params.get("has_slot")) and params.get("slot_length") and params.get("slot_width"):
            features.append(CADFeatureSpec(feature_id="center_slot", kind="slot", length=float(params["slot_length"]), width=float(params["slot_width"]), center=[0.0, 0.0]))
        if float(params.get("corner_fillet") or 0.0) > 0:
            features.append(CADFeatureSpec(feature_id="corner_fillet", kind="fillet", radius=float(params["corner_fillet"]), edge_scope="vertical"))
        if float(params.get("chamfer") or 0.0) > 0:
            features.append(CADFeatureSpec(feature_id="top_chamfer", kind="chamfer", size=float(params["chamfer"]), edge_scope="top"))

    elif template == TemplateType.MOUNTING_PLATE:
        L = float(params["length"])
        W = float(params["width"])
        T = float(params["thickness"])
        primitives.append(SolidPrimitiveSpec(primitive_id="base_plate", kind="box", length=L, width=W, height=T, center=[0.0, 0.0, 0.0], anchor="z_bottom", label=f"Mounting Plate {L:g}×{W:g}×{T:g} mm"))
        features.append(
            CADFeatureSpec(
                feature_id="mounting_holes",
                kind="linear_hole_pattern",
                count=int(params.get("hole_count", 4)),
                diameter=float(params["hole_diameter"]),
                edge_offset_x=float(params["hole_edge_offset_x"]),
                edge_offset_y=float(params["hole_edge_offset_y"]),
                depth=float(params["hole_depth"]) if params.get("hole_depth") else None,
            )
        )
        if float(params.get("corner_fillet") or 0.0) > 0:
            features.append(CADFeatureSpec(feature_id="corner_fillet", kind="fillet", radius=float(params["corner_fillet"]), edge_scope="vertical"))

    elif template == TemplateType.CIRCULAR_FLANGE:
        od = float(params["outer_diameter"])
        T = float(params["thickness"])
        primitives.append(SolidPrimitiveSpec(primitive_id="flange_disc", kind="cylinder", diameter=od, height=T, center=[0.0, 0.0, 0.0], anchor="z_bottom", axis="Z", label=f"Flange Disc Ø{od:g}×{T:g} mm"))
        features.append(CADFeatureSpec(feature_id="center_bore", kind="circular_cutout", diameter=float(params["bore_diameter"]), center=[0.0, 0.0]))
        features.append(CADFeatureSpec(feature_id="bolt_circle", kind="circular_hole_pattern", count=int(params.get("hole_count", 4)), pcd=float(params["bolt_circle_diameter"]), diameter=float(params["hole_diameter"]), center=[0.0, 0.0]))
        if float(params.get("chamfer") or 0.0) > 0:
            features.append(CADFeatureSpec(feature_id="top_chamfer", kind="chamfer", size=float(params["chamfer"]), edge_scope="top"))

    elif template == TemplateType.SHAFT:
        L = float(params["length"])
        D = float(params["diameter"])
        primitives.append(SolidPrimitiveSpec(primitive_id="main_shaft", kind="cylinder", diameter=D, height=L, center=[0.0, 0.0, 0.0], anchor="z_bottom", axis="X", label=f"Shaft Ø{D:g}×L{L:g} mm"))
        if float(params.get("chamfer") or 0.0) > 0:
            features.append(CADFeatureSpec(feature_id="end_chamfer", kind="chamfer", size=float(params["chamfer"]), edge_scope="ends"))

    elif template == TemplateType.STEPPED_SHAFT:
        l1, d1 = float(params["length_1"]), float(params["diameter_1"])
        l2, d2 = float(params["length_2"]), float(params["diameter_2"])
        primitives.append(SolidPrimitiveSpec(primitive_id="stage_1", kind="cylinder", diameter=d1, height=l1, center=[0.0, 0.0, 0.0], anchor="z_bottom", axis="X"))
        primitives.append(SolidPrimitiveSpec(primitive_id="stage_2", kind="cylinder", diameter=d2, height=l2, center=[l1, 0.0, 0.0], anchor="z_bottom", axis="X"))
        if float(params.get("chamfer") or 0.0) > 0:
            features.append(CADFeatureSpec(feature_id="end_chamfer", kind="chamfer", size=float(params["chamfer"]), edge_scope="ends"))

    elif template == TemplateType.L_BRACKET:
        la, lb, w, t = float(params["leg_a"]), float(params["leg_b"]), float(params["width"]), float(params["thickness"])
        pts = [[0.0, 0.0], [la, 0.0], [la, t], [t, t], [t, lb], [0.0, lb]]
        primitives.append(SolidPrimitiveSpec(primitive_id="l_body", kind="extruded_polygon", points=pts, height=w, center=[0.0, 0.0, 0.0], anchor="z_bottom"))
    else:
        raise ValueError(f"Cannot convert template '{template.value}' to custom spec.")

    return CustomCADSpec(part_name=part_name, primitives=primitives, features=features, ai_interpretations=notes)


def _format_model_explanation(state: ChatbotConversationState, material: str = "Mild Steel (AISI 1018)") -> str:
    spec = state.current_spec
    model = state.last_valid_model
    if model is None and spec.template is None and spec.custom_spec is None:
        return "No active CAD model exists in this conversation yet. Describe a part or select one of the 6 Quick-Start templates to begin."

    lines: List[str] = [f"### Current Design Summary: **{spec.part_name}**"]
    if spec.template is not None:
        lines.append(f"- **Active Mode:** `{spec.template.value}`")
    if model is not None:
        bb = model.bounding_box
        mass_g, mass_kg = estimate_mass(model.volume_mm3, material)
        lines.append(f"- **Solid Status:** Valid OpenCASCADE B-Rep (`isValid={model.is_valid}`)")
        lines.append(f"- **Volume:** `{model.volume_mm3:,.2f} mm³` | **Surface Area:** `{model.surface_area_mm2:,.2f} mm²`")
        lines.append(f"- **Bounding Box:** `{bb.dx:.2f} × {bb.dy:.2f} × {bb.dz:.2f} mm`")
        lines.append(f"- **Estimated Mass ({material}):** `{mass_g:,.2f} g` (`{mass_kg:.4f} kg`)")
    if state.current_features:
        lines.append("- **Geometry Features:** " + "; ".join(state.current_features))
    if spec.explicit_requirements:
        exp_str = ", ".join(f"{k}: {v}" for k, v in spec.explicit_requirements.items())
        lines.append(f"- **Explicit Requirements:** {exp_str}")
    if spec.suggested_defaults:
        def_str = ", ".join(f"{k}: {v}" for k, v in spec.suggested_defaults.items())
        lines.append(f"- **Suggested Defaults Applied:** {def_str}")
    if spec.missing_information:
        lines.append("- **Pending Missing Info:** " + ", ".join(spec.missing_information))
    return "\n".join(lines)


def _extract_dims_triple(text: str) -> Optional[Tuple[float, float, float]]:
    m = re.search(
        rf"(?P<a>\d+(?:\.\d+)?)\s*(?:{_U})?\s*(?:x|×|by)\s*(?P<b>\d+(?:\.\d+)?)\s*(?:{_U})?\s*(?:x|×|by)\s*(?P<c>\d+(?:\.\d+)?)\s*(?P<u>{_U})?",
        text,
        re.IGNORECASE,
    )
    if not m:
        return None
    mult = _unit_multiplier(m.group("u"))
    return float(m.group("a")) * mult, float(m.group("b")) * mult, float(m.group("c")) * mult


def _snapshot_summary_dict(spec: ChatbotSpecSnapshot) -> Dict[str, Any]:
    if spec.custom_spec is not None:
        d: Dict[str, Any] = {"part_name": spec.part_name}
        for p in spec.custom_spec.primitives:
            if p.kind == "cube":
                d[p.primitive_id] = f"{p.length}×{p.length}×{p.length} mm cube"
            elif p.kind == "box":
                d[p.primitive_id] = f"{p.length}x{p.width}x{p.height} mm"
            elif p.kind == "cylinder":
                d[p.primitive_id] = f"Ø{p.diameter}x{p.height} mm"
            elif p.kind == "cone":
                d[p.primitive_id] = f"Ø{p.bottom_diameter}->Ø{p.top_diameter}x{p.height} mm"
            elif p.kind == "sphere":
                d[p.primitive_id] = f"Ø{p.diameter} mm"
            elif p.kind == "hexagonal_prism":
                d[p.primitive_id] = f"Hex AF{p.across_flats or p.diameter}x{p.height} mm"
            else:
                d[p.primitive_id] = p.label or p.kind
        for f in spec.custom_spec.features:
            if f.enabled:
                d[f.feature_id] = f.label or f.kind
        return d
    return dict(spec.template_parameters)


def undo_revision(state: ChatbotConversationState) -> ChatTurnOutcome:
    """Pop the latest design revision onto the redo_stack and restore the prior snapshot."""
    if len(state.revision_stack) >= 2:
        popped = state.revision_stack.pop()
        state.redo_stack.append(popped)
        prev = state.revision_stack[-1]
        state.current_spec = copy.deepcopy(prev.spec)
        state.last_valid_model = prev.model
        state.current_features = list(prev.model.feature_summary) if prev.model else []
        state.feature_dependencies = (
            list(prev.spec.custom_spec.feature_dependencies) if prev.spec.custom_spec else []
        )
        state.current_dimensions = _snapshot_summary_dict(prev.spec)
        state.pending_clarifications = []
        state.generation_status = "generated"
        msg = f"Undid **Rev {popped.revision_number:02d}** and restored **Rev {prev.revision_number:02d}** (`{prev.spec.part_name}` — {prev.summary})."
        state.append_message(
            ChatMessage(role="assistant", content=msg, intent="revert", action_taken="reverted", revision_number=prev.revision_number)
        )
        return ChatTurnOutcome(state=state, assistant_reply=msg, intent="revert", regenerated=True, parser_mode="deterministic_chat")
    msg = "There is no earlier design revision in this conversation to undo."
    state.append_message(ChatMessage(role="assistant", content=msg, intent="revert", action_taken="no_prior_revision"))
    return ChatTurnOutcome(state=state, assistant_reply=msg, intent="revert", parser_mode="deterministic_chat")


def redo_revision(state: ChatbotConversationState) -> ChatTurnOutcome:
    """Re-apply the most recently undone snapshot from redo_stack."""
    if state.redo_stack:
        restored = state.redo_stack.pop()
        state.revision_stack.append(restored)
        state.current_spec = copy.deepcopy(restored.spec)
        state.last_valid_model = restored.model
        state.current_features = list(restored.model.feature_summary) if restored.model else []
        state.feature_dependencies = (
            list(restored.spec.custom_spec.feature_dependencies) if restored.spec.custom_spec else []
        )
        state.current_dimensions = _snapshot_summary_dict(restored.spec)
        state.pending_clarifications = []
        state.generation_status = "generated"
        msg = f"Redid **Rev {restored.revision_number:02d}** (`{restored.spec.part_name}` — {restored.summary})."
        state.append_message(
            ChatMessage(role="assistant", content=msg, intent="redo", action_taken="redone", revision_number=restored.revision_number)
        )
        return ChatTurnOutcome(state=state, assistant_reply=msg, intent="redo", regenerated=True, parser_mode="deterministic_chat")
    msg = "There is no undone revision available to redo."
    state.append_message(ChatMessage(role="assistant", content=msg, intent="redo", action_taken="no_redo_revision"))
    return ChatTurnOutcome(state=state, assistant_reply=msg, intent="redo", parser_mode="deterministic_chat")


def _explain_geometry_conflict_diagnostic(exc: Exception) -> str:
    """Identify the failed CAD feature, violated geometric constraint, and safe corrective options."""
    raw = str(exc)
    lower = raw.lower()
    if "blind hole" in lower or "pocket/slot depth" in lower:
        return (
            f"**Geometry Conflict Detected (Blind Cut Depth):** {raw}\n"
            "- *Constraint:* A blind cut depth cannot equal or exceed the body thickness.\n"
            "- *Suggested Action (no dimensions altered silently):* Either specify a smaller blind depth (`< part height`) "
            "or explicitly request a **through-hole / through-slot** instead."
        )
    if "fillet" in lower:
        return (
            f"**Geometry Conflict Detected (Edge Fillet Radius):** {raw}\n"
            "- *Constraint:* Adjacent edge faces are too narrow or intersect an internal pocket/hole for this radius.\n"
            "- *Suggested Action:* Specify a smaller fillet radius, or target `vertical` / `top` outer edges separately."
        )
    if "chamfer" in lower:
        return (
            f"**Geometry Conflict Detected (Chamfer Bevel Size):** {raw}\n"
            "- *Constraint:* Chamfer bevel equals or exceeds edge wall span.\n"
            "- *Suggested Action:* Reduce chamfer size or apply to specific edges (`top` or `ends`)."
        )
    if "shell" in lower or "cavity" in lower:
        return (
            f"**Geometry Conflict Detected (Wall / Cavity Thickness):** {raw}\n"
            "- *Constraint:* Wall thickness exceeds half of the enclosing span.\n"
            "- *Suggested Action:* Reduce wall thickness or increase overall housing dimensions."
        )
    return f"CAD generation failed ({type(exc).__name__}: {raw[:180]})."


def _synthesize_and_update(
    state: ChatbotConversationState,
    spec: ChatbotSpecSnapshot,
    user_text: str,
    intent: str,
    reply_prefix: str,
    proposed_changes: List[str],
    parser_mode: str,
) -> ChatTurnOutcome:
    """Validate spec, generate CadQuery CAD solid, preserve last valid model on failure."""
    if spec.template is None:
        return ChatTurnOutcome(
            state=state,
            assistant_reply=reply_prefix,
            intent=intent,
            should_regenerate=False,
            clarification_needed=bool(spec.missing_information),
            parser_mode=parser_mode,
        )

    params = custom_spec_to_model_params(spec.custom_spec) if spec.template == TemplateType.CUSTOM_CAD and spec.custom_spec else dict(spec.template_parameters)
    validation = validate_parameters(spec.template, params)
    if not validation.is_valid:
        missing_msgs = [q.prompt for q in validation.clarification_questions] + [i.message for i in validation.issues]
        # Only replace current_spec with pending partial spec if missing dims on draft/new model; preserve last valid spec if invalid dim error occurs
        if not validation.issues:
            spec.missing_information = list(validation.missing_parameters)
            state.current_spec = spec
            state.generation_status = "awaiting_clarification"
        else:
            state.generation_status = "error" if state.last_valid_model is None else "generated"
        state.pending_clarifications = missing_msgs
        reply = reply_prefix + "\n\n**Validation blocked 3D generation (last valid model preserved):**\n- " + "\n- ".join(missing_msgs)
        state.append_message(
            ChatMessage(role="assistant", content=reply, intent=intent, action_taken="clarification", parser_mode=parser_mode)
        )
        return ChatTurnOutcome(
            state=state,
            assistant_reply=reply,
            intent=intent,
            should_regenerate=False,
            clarification_needed=True,
            proposed_change_summary=proposed_changes,
            parser_mode=parser_mode,
        )

    try:
        next_rev = (state.revision_stack[-1].revision_number + 1) if state.revision_stack else 1
        rev, model, wp, rule_report = build_revision_record(
            revision_number=next_rev,
            instruction=user_text[:200],
            template=spec.template,
            part_name=spec.part_name,
            parameters=params,
            include_mesh=True,
        )
    except Exception as exc:
        diag = _explain_geometry_conflict_diagnostic(exc)
        err_str = f"{diag}\n\nPrevious valid CAD model is preserved intact."
        state.generation_status = "error" if state.last_valid_model is None else "generated"
        state.append_message(
            ChatMessage(role="assistant", content=err_str, intent=intent, action_taken="error", parser_mode=parser_mode)
        )
        return ChatTurnOutcome(
            state=state,
            assistant_reply=err_str,
            intent=intent,
            should_regenerate=True,
            regenerated=False,
            parser_mode=parser_mode,
            error_message=err_str,
        )

    spec.missing_information = []
    spec.template_parameters = dict(params)
    state.current_spec = spec
    state.current_features = list(model.feature_summary)
    if spec.custom_spec is not None:
        state.feature_dependencies = list(spec.custom_spec.feature_dependencies)
    else:
        state.feature_dependencies = [f"[Template] {spec.template.value}"]
    state.feature_history.append(
        f"Rev {next_rev:02d}: {'; '.join(proposed_changes) if proposed_changes else spec.part_name}"
    )
    state.current_dimensions = _snapshot_summary_dict(spec)
    state.pending_clarifications = []
    state.last_valid_model = model
    state.generation_status = "generated"
    state.redo_stack = []
    if state.title == "New CAD Design" and spec.part_name:
        state.title = spec.part_name
    state.revision_stack.append(
        ChatDesignSnapshot(
            revision_number=next_rev,
            summary="; ".join(proposed_changes) if proposed_changes else f"Generated Rev {next_rev:02d}",
            spec=copy.deepcopy(spec),
            model=model,
        )
    )

    bb = model.bounding_box
    full_reply = (
        f"{reply_prefix}\n\n"
        f"**Rev {next_rev:02d} Generated (`isValid={model.is_valid}`):** "
        f"`{bb.dx:.1f} × {bb.dy:.1f} × {bb.dz:.1f} mm` | Volume `{model.volume_mm3:,.2f} mm³` | "
        f"Faces: `{model.face_count}`, Edges: `{model.edge_count}` | "
        f"Rules: `{rule_report.overall_status.value}`"
    )
    if spec.custom_spec is not None and spec.custom_spec.is_simplified_component and spec.custom_spec.standards_note:
        full_reply += f"\n\n*Engineering Note:* {spec.custom_spec.standards_note}"
    if spec.suggested_defaults:
        full_reply += "\n\n*Suggested defaults:* " + ", ".join(f"{k}={v}" for k, v in spec.suggested_defaults.items())
    state.append_message(
        ChatMessage(
            role="assistant",
            content=full_reply,
            intent=intent,
            action_taken="generated",
            revision_number=next_rev,
            parser_mode=parser_mode,
        )
    )
    return ChatTurnOutcome(
        state=state,
        assistant_reply=full_reply,
        intent=intent,
        should_regenerate=True,
        regenerated=True,
        proposed_change_summary=proposed_changes,
        parser_mode=parser_mode,
    )


def load_quick_start_template(
    state: ChatbotConversationState,
    template: TemplateType,
    params: Dict[str, Any],
    part_name: Optional[str] = None,
) -> ChatTurnOutcome:
    """Load one of the 6 predefined CAD templates cleanly into a live conversation."""
    pname = part_name or get_template_display_name(template)
    spec = ChatbotSpecSnapshot(
        part_name=pname,
        template=template,
        template_parameters=dict(params),
        explicit_requirements={k: str(v) for k, v in params.items() if v is not None},
        ai_interpretations=[f"Loaded Quick-Start template '{template.value}'."],
        last_change_summary=f"Loaded {pname}",
    )
    state.title = pname
    state.append_message(
        ChatMessage(role="user", content=f"[Quick-Start Template] Load {pname}", intent="new_design")
    )
    return _synthesize_and_update(
        state,
        spec,
        f"Load quick-start template {template.value}",
        intent="new_design",
        reply_prefix=f"Loaded **{pname}** (`{template.value}`). You can inspect specs or ask me in chat to change any dimensions or add features.",
        proposed_changes=[f"Loaded {template.value}"],
        parser_mode="quick_start_template",
    )


def _apply_deterministic_modification(state: ChatbotConversationState, text: str) -> Optional[ChatTurnOutcome]:
    """Deterministically modify an active CustomCADSpec or TemplateType spec from follow-up instructions."""
    lower = text.lower().strip()
    spec = copy.deepcopy(state.current_spec)

    # 1. Answering pending clarification for custom multi-primitive support (e.g. box base + cylindrical support)
    if state.pending_clarifications and spec.custom_spec is not None and any(p.kind == "box" for p in spec.custom_spec.primitives):
        triple = _extract_dims_triple(text)
        cyl_d = _extract_value_near_keywords(
            text,
            [
                rf"(?:cylinder|cylindrical|post|column|support|rod|vertical)[^0-9\-]{{0,24}}(?:diameter|dia|ø)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:diameter|dia)\s*(?:cylinder|support|post|column)?",
            ],
        )
        cyl_h = _extract_value_near_keywords(
            text,
            [
                rf"(?:cylinder|cylindrical|post|column|support|vertical)[^0-9\-]{{0,32}}(?:height|tall|length|long|high)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:high|tall|height)\b",
            ],
        )
        updated_any = False
        for p in spec.custom_spec.primitives:
            if p.kind == "box" and triple is not None:
                p.length, p.width, p.height = triple
                spec.explicit_requirements[p.primitive_id] = f"{triple[0]:g}×{triple[1]:g}×{triple[2]:g} mm"
                updated_any = True
            elif p.kind == "cylinder":
                if cyl_d is not None:
                    p.diameter = cyl_d
                    updated_any = True
                if cyl_h is not None:
                    p.height = cyl_h
                    updated_any = True
                # Stack vertical cylinder cleanly on top of box base if box exists
                box_p = next((bp for bp in spec.custom_spec.primitives if bp.kind == "box" and bp.height), None)
                if box_p is not None and box_p.height:
                    p.center = [0.0, 0.0, float(box_p.height)]
                    p.anchor = "z_bottom"
                if p.diameter and p.height:
                    spec.explicit_requirements[p.primitive_id] = f"Ø{p.diameter:g}×H{p.height:g} mm"
        if updated_any:
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="clarify_answer",
                reply_prefix="Understood — updated dimensions and building the combined 3D solid.",
                proposed_changes=["Applied supplied dimensions to pending primitives"],
                parser_mode="deterministic_chat",
            )

    # 2. Convert Shaft -> Stepped Shaft ("Change the last 40 mm to 20 mm diameter" / "Make the shaft stepped")
    if spec.template == TemplateType.SHAFT and any(k in lower for k in ("stepped", "last ", "end section", "step ")):
        cur_d = float(spec.template_parameters.get("diameter") or 0.0)
        cur_l = float(spec.template_parameters.get("length") or 0.0)
        m_last = re.search(
            rf"last\s*(?P<l2>\d+(?:\.\d+)?)\s*(?P<u1>{_U})?\s*(?:to|at|=|with)?\s*(?P<d2>\d+(?:\.\d+)?)\s*(?P<u2>{_U})?\s*(?:diameter|dia)?",
            lower,
        )
        if m_last and cur_d > 0 and cur_l > 0:
            l2 = float(m_last.group("l2")) * _unit_multiplier(m_last.group("u1") or m_last.group("u2"))
            d2 = float(m_last.group("d2")) * _unit_multiplier(m_last.group("u2") or m_last.group("u1"))
            l1 = cur_l - l2
            if l1 <= 0:
                return _synthesize_and_update(
                    state,
                    spec,
                    text,
                    intent="modify_design",
                    reply_prefix=f"The requested step length ({l2:g} mm) is >= total shaft length ({cur_l:g} mm). Please specify a smaller step length or longer total shaft.",
                    proposed_changes=[],
                    parser_mode="deterministic_chat",
                )
            new_params = {
                "length_1": round(l1, 4),
                "diameter_1": cur_d,
                "length_2": round(l2, 4),
                "diameter_2": round(d2, 4),
                "has_keyway": bool(spec.template_parameters.get("has_keyway", False)),
                "chamfer": float(spec.template_parameters.get("chamfer") or 0.0),
            }
            for k in ("keyway_width", "keyway_depth", "keyway_length", "keyway_offset"):
                if k in spec.template_parameters:
                    new_params[k] = spec.template_parameters[k]
            spec.template = TemplateType.STEPPED_SHAFT
            spec.part_name = "Stepped Shaft"
            spec.template_parameters = new_params
            spec.explicit_requirements["step"] = f"Stage 1 Ø{cur_d:g}×{l1:g}mm, Stage 2 Ø{d2:g}×{l2:g}mm"
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="modify_design",
                reply_prefix=f"I'll update the shaft to a `{cur_d:g} mm` main section (`{l1:g} mm`) and a `{d2:g} mm` end section (`{l2:g} mm`).",
                proposed_changes=[f"Converted to stepped shaft ({l1:g}mm Ø{cur_d:g} + {l2:g}mm Ø{d2:g})"],
                parser_mode="deterministic_chat",
            )
        elif "stepped" in lower and not m_last:
            spec.missing_information = ["step length (mm)", "second stage diameter (mm)"]
            state.pending_clarifications = ["Please provide the second stage length and diameter in mm (e.g., 'change the last 40 mm to 20 mm diameter')."]
            state.generation_status = "awaiting_clarification"
            msg = "To make this shaft stepped, please specify the step length and second diameter (for example: *'change the last 40 mm to 20 mm diameter'*)."
            state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
            return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")

    # 3. Operations requiring CustomCADSpec (adding cutouts, through-holes, counterbores, pockets, fillets, shells, etc.)
    needs_custom = (
        spec.template == TemplateType.CUSTOM_CAD
        or any(
            k in lower
            for k in (
                "cutout",
                "pocket",
                "through-hole",
                "through hole",
                "blind hole",
                "counterbore",
                "countersink",
                "tapped",
                "shell",
                "mirror",
                "rib",
                "groove",
                "keyway",
                "cavity",
                "circular pattern",
                "all edges",
                "face fillet",
                "cone",
                "sphere",
                "remove ",
                "cylinder support",
            )
        )
    )

    if needs_custom:
        if spec.custom_spec is None and spec.template is not None and spec.template != TemplateType.CUSTOM_CAD:
            spec.custom_spec = convert_template_to_custom_spec(spec.template, spec.template_parameters, spec.part_name)
            spec.template = TemplateType.CUSTOM_CAD
            spec.template_parameters = custom_spec_to_model_params(spec.custom_spec)

        if spec.custom_spec is None:
            return None

        cs = spec.custom_spec
        changes: List[str] = []

        # Unit switch ("change units from mm to inches" -> multiplies current mm? No, clarifies or scales if requested)
        if "unit" in lower and ("inch" in lower or "inches" in lower):
            # Convert millimeter scale basis cleanly when user says "change units from mm to inches"
            cs.unit_origin = "inch"
            cs.ai_interpretations.append("Switched display/input unit interpretation to inches (internal OpenCASCADE geometry remains exact mm).")
            changes.append("Switched unit preference to inches (1 in = 25.4 mm)")
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="modify_design",
                reply_prefix="Noted — unit context updated to inches (existing dimensions retained equivalently in mm; any new values in inches will convert at 25.4 mm/in).",
                proposed_changes=changes,
                parser_mode="deterministic_chat",
            )

        # Remove feature ("remove the central cutout", "remove holes", "remove chamfer")
        if re.search(r"\bremove\b|\bdelete\b|\bwithout\b", lower):
            removed = False
            if "cutout" in lower or "central" in lower:
                before = len(cs.features)
                cs.features = [f for f in cs.features if not ("cutout" in f.kind or "cutout" in f.feature_id or f.kind == "center_bore")]
                if len(cs.features) < before:
                    changes.append("Removed central circular cutout")
                    removed = True
            if "hole" in lower:
                before = len(cs.features)
                cs.features = [f for f in cs.features if "hole" not in f.kind]
                if len(cs.features) < before:
                    changes.append("Removed hole pattern/holes")
                    removed = True
            if "chamfer" in lower:
                before = len(cs.features)
                cs.features = [f for f in cs.features if f.kind != "chamfer"]
                if len(cs.features) < before:
                    changes.append("Removed chamfer")
                    removed = True
            if "fillet" in lower:
                before = len(cs.features)
                cs.features = [f for f in cs.features if f.kind != "fillet"]
                if len(cs.features) < before:
                    changes.append("Removed fillet")
                    removed = True
            if removed:
                return _synthesize_and_update(
                    state,
                    spec,
                    text,
                    intent="modify_design",
                    reply_prefix="I've removed the requested feature and am regenerating the 3D model.",
                    proposed_changes=changes,
                    parser_mode="deterministic_chat",
                )

        # Add central / through-hole / blind-hole / counterbore / countersink / pocket / shell / mirror / rib / groove
        if any(k in lower for k in ("counterbore", "counter bore")):
            hd = _extract_value_near_keywords(text, [rf"(?:hole|through|bolt)?\s*(?:diameter|dia|ø)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?", rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:through\s*)?hole"])
            cbd = _extract_value_near_keywords(text, [rf"counter\s*bore\s*(?:diameter|dia|ø)?\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            cbdep = _extract_value_near_keywords(text, [rf"(?:counter\s*bore\s*)?depth\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            if hd is None or cbd is None or cbdep is None:
                msg = "Please specify hole diameter, counterbore diameter, and counterbore depth (in mm)."
                state.pending_clarifications = ["hole diameter", "counterbore diameter", "counterbore depth"]
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")
            cs.features.append(
                CADFeatureSpec(
                    feature_id=f"cbore_{len(cs.features) + 1}",
                    kind="counterbore_hole",
                    center=[0.0, 0.0],
                    diameter=hd,
                    counterbore_diameter=cbd,
                    counterbore_depth=cbdep,
                    label=f"Counterbore Ø{hd:g} / CB Ø{cbd:g}×{cbdep:g} mm",
                )
            )
            changes.append(f"Added counterbore Ø{hd:g} / Ø{cbd:g}×{cbdep:g} mm")
            return _synthesize_and_update(state, spec, text, intent="modify_design", reply_prefix=f"Adding counterbore hole Ø{hd:g} mm (CB Ø{cbd:g}×{cbdep:g} mm).", proposed_changes=changes, parser_mode="deterministic_chat")

        if any(k in lower for k in ("countersink", "counter sink")):
            hd = _extract_value_near_keywords(text, [rf"(?:hole|through|bolt)?\s*(?:diameter|dia|ø)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?", rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:through\s*)?hole"])
            csd = _extract_value_near_keywords(text, [rf"counter\s*sink\s*(?:diameter|dia|ø)?\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            if hd is None or csd is None:
                msg = "Please specify through-hole diameter and countersink outer diameter (in mm)."
                state.pending_clarifications = ["hole diameter", "countersink diameter"]
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")
            cs.features.append(
                CADFeatureSpec(
                    feature_id=f"csink_{len(cs.features) + 1}",
                    kind="countersink_hole",
                    center=[0.0, 0.0],
                    diameter=hd,
                    countersink_diameter=csd,
                    countersink_angle_deg=90.0,
                    label=f"Countersink Ø{hd:g} / CS Ø{csd:g}×90°",
                )
            )
            changes.append(f"Added countersink Ø{hd:g} / CS Ø{csd:g} mm")
            return _synthesize_and_update(state, spec, text, intent="modify_design", reply_prefix=f"Adding countersink hole Ø{hd:g} mm (CS Ø{csd:g} mm).", proposed_changes=changes, parser_mode="deterministic_chat")

        if "pocket" in lower:
            if "circular" in lower:
                pdia = _extract_value_near_keywords(text, [rf"(?:diameter|dia|ø|of)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?", rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:circular\s*)?pocket"])
                pdep = _extract_value_near_keywords(text, [rf"(?:depth|deep)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
                if pdia is None:
                    msg = "Please specify the circular pocket diameter (and depth in mm)."
                    state.pending_clarifications = ["circular pocket diameter (mm)"]
                    state.generation_status = "awaiting_clarification"
                    state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
                    return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")
                if pdep is None:
                    base_h = min((float(p.height or 20.0) for p in cs.primitives if p.height), default=20.0)
                    pdep = round(min(4.0, base_h * 0.2), 2)
                    spec.suggested_defaults["pocket_depth"] = f"{pdep:g} mm (20% of height capped at 4 mm)"
                cs.features.append(
                    CADFeatureSpec(
                        feature_id=f"circ_pocket_{len(cs.features) + 1}",
                        kind="circular_pocket",
                        center=[0.0, 0.0],
                        diameter=pdia,
                        depth=pdep,
                        label=f"Circular Pocket Ø{pdia:g}×{pdep:g} mm",
                    )
                )
                changes.append(f"Added circular pocket Ø{pdia:g} × depth {pdep:g} mm")
                return _synthesize_and_update(state, spec, text, intent="modify_design", reply_prefix=f"Creating a `{pdia:g} mm` circular pocket (`depth {pdep:g} mm`) on the top face.", proposed_changes=changes, parser_mode="deterministic_chat")

            m_rect = re.search(
                rf"(?P<a>\d+(?:\.\d+)?)\s*(?:{_U})?\s*(?:x|×|by)\s*(?P<b>\d+(?:\.\d+)?)\s*(?P<u>{_U})?",
                text,
                re.IGNORECASE,
            )
            pl = float(m_rect.group("a")) * _unit_multiplier(m_rect.group("u")) if m_rect else _extract_value_near_keywords(text, [rf"length\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            pw = float(m_rect.group("b")) * _unit_multiplier(m_rect.group("u")) if m_rect else _extract_value_near_keywords(text, [rf"width\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            pdep = _extract_value_near_keywords(text, [rf"(?:depth|deep)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            if pl is None or pw is None:
                msg = "Please specify the rectangular pocket length × width (and depth in mm)."
                state.pending_clarifications = ["pocket length × width (mm)"]
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")
            if pdep is None:
                base_h = min((float(p.height or 20.0) for p in cs.primitives if p.height), default=20.0)
                pdep = round(min(4.0, base_h * 0.2), 2)
                spec.suggested_defaults["pocket_depth"] = f"{pdep:g} mm (top-face blind depth)"
            cs.features.append(
                CADFeatureSpec(
                    feature_id=f"rect_pocket_{len(cs.features) + 1}",
                    kind="rectangular_pocket",
                    center=[0.0, 0.0],
                    length=pl,
                    width=pw,
                    depth=pdep,
                    label=f"Rectangular Pocket {pl:g}×{pw:g}×{pdep:g} mm (top face)",
                )
            )
            spec.explicit_requirements[f"pocket_{len(cs.features)}"] = f"{pl:g}×{pw:g} mm"
            changes.append(f"Added {pl:g} × {pw:g} mm rectangular pocket on top face (depth {pdep:g} mm)")
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="modify_design",
                reply_prefix=f"Creating a `{pl:g} × {pw:g} mm` rectangular pocket (`depth {pdep:g} mm`) on the top face.",
                proposed_changes=changes,
                parser_mode="deterministic_chat",
            )

        if "shell" in lower:
            wt = _extract_value_near_keywords(text, [rf"(?:wall|thickness|shell)\s*(?:of|to|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?", rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:mm\s*)?(?:wall|shell)"])
            if wt is None:
                msg = "Please specify the wall thickness (in mm) for the shell operation."
                state.pending_clarifications = ["wall thickness (mm)"]
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")
            cs.features.append(CADFeatureSpec(feature_id=f"shell_{len(cs.features)+1}", kind="shell", wall_thickness=wt, face_scope="bottom" if "bottom" in lower else "top"))
            changes.append(f"Shelled solid with {wt:g} mm wall thickness")
            return _synthesize_and_update(state, spec, text, intent="modify_design", reply_prefix=f"Applying a `{wt:g} mm` shell hollowing operation.", proposed_changes=changes, parser_mode="deterministic_chat")

        if "mirror" in lower:
            plane = "XZ" if "xz" in lower else ("XY" if "xy" in lower else "YZ")
            cs.features.append(CADFeatureSpec(feature_id=f"mirror_{len(cs.features)+1}", kind="mirror", mirror_plane=plane))
            changes.append(f"Mirrored solid across {plane} plane")
            return _synthesize_and_update(state, spec, text, intent="modify_design", reply_prefix=f"Mirroring the geometry across the `{plane}` plane.", proposed_changes=changes, parser_mode="deterministic_chat")

        if ("add" in lower or "with" in lower or "cut" in lower or "drill" in lower) and any(
            k in lower for k in ("cutout", "central hole", "center bore", "through-hole", "through hole", "blind hole", "central through")
        ):
            is_blind = "blind" in lower
            cdia = _extract_value_near_keywords(
                text,
                [
                    rf"(?:diameter|dia|ø|of)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                    rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:diameter|dia)?\s*(?:central\s*)?(?:circular\s*)?(?:through[\-\s]*|blind\s*)?(?:cutout|hole|bore)",
                ],
            )
            hdep = _extract_value_near_keywords(text, [rf"(?:depth|deep)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"]) if is_blind else None
            if cdia is None or (is_blind and hdep is None):
                msg = "What diameter (and depth for blind hole, in mm) would you like for the hole?"
                state.pending_clarifications = ["hole diameter (mm)"] + (["hole depth (mm)"] if is_blind else [])
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")
            fkind = "blind_hole" if is_blind else ("through_hole" if "through" in lower else "circular_cutout")
            fid = f"{fkind}_{len(cs.features) + 1}" if fkind != "circular_cutout" else "central_cutout"
            if fkind == "circular_cutout":
                cs.features = [f for f in cs.features if f.feature_id != "central_cutout"]
            cs.features.append(
                CADFeatureSpec(
                    feature_id=fid,
                    kind=fkind,
                    center=[0.0, 0.0],
                    diameter=cdia,
                    depth=hdep,
                    label=f"{fkind.replace('_', ' ').title()} Ø{cdia:g} mm",
                )
            )
            spec.explicit_requirements[fid] = f"Ø{cdia:g} mm"
            changes.append(f"Added {fkind.replace('_', ' ')} Ø{cdia:g} mm")
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="modify_design",
                reply_prefix=f"I'll add a `{cdia:g} mm` {fkind.replace('_', ' ')} to the current design and regenerate.",
                proposed_changes=changes,
                parser_mode="deterministic_chat",
            )

        # Add circular hole pattern
        if "circular pattern" in lower or "bolt circle" in lower or ("pcd" in lower and "hole" in lower):
            cnt = _extract_hole_count(lower, default=6)
            hd = _extract_value_near_keywords(
                text,
                [
                    rf"(?:hole|bolt)\s*(?:diameter|dia|size)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                    rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:diameter|dia)\b",
                ],
            )
            pcd = _extract_value_near_keywords(
                text,
                [rf"(?:pcd|bolt\s*circle\s*diameter|bolt\s*circle|radius)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"],
            )
            if hd is None or pcd is None:
                missing_parts = []
                if hd is None:
                    missing_parts.append("hole diameter (mm)")
                if pcd is None:
                    missing_parts.append("bolt circle diameter / PCD (mm)")
                msg = f"To add a circular pattern of {cnt} holes, please specify: {', '.join(missing_parts)}."
                state.pending_clarifications = missing_parts
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")
            cs.features.append(
                CADFeatureSpec(
                    feature_id=f"circular_pattern_{len(cs.features) + 1}",
                    kind="circular_hole_pattern",
                    count=cnt,
                    diameter=hd,
                    pcd=pcd,
                    center=[0.0, 0.0],
                    label=f"{cnt}× Ø{hd:g} mm circular hole pattern on PCD Ø{pcd:g} mm",
                )
            )
            changes.append(f"Added {cnt}× Ø{hd:g} mm circular pattern (PCD Ø{pcd:g} mm)")
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="modify_design",
                reply_prefix=f"I'll add a circular pattern of {cnt} holes (`Ø{hd:g} mm` on PCD `Ø{pcd:g} mm`) and regenerate.",
                proposed_changes=changes,
                parser_mode="deterministic_chat",
            )

        # Add linear / corner holes
        if ("add" in lower or "with" in lower) and "hole" in lower and "diameter" not in lower.replace("hole diameter", ""):
            cnt = _extract_hole_count(lower, default=4)
            hd = _extract_value_near_keywords(
                text,
                [
                    rf"(?:diameter|dia|ø|size|of)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                    rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})\s*holes?\b",
                ],
            )
            if hd is None:
                msg = f"Please specify the hole diameter (in mm) for the {cnt} holes."
                state.pending_clarifications = ["hole diameter (mm)"]
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="modify_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="modify_design", clarification_needed=True, parser_mode="deterministic_chat")
            cs.features.append(
                CADFeatureSpec(
                    feature_id=f"holes_{len(cs.features) + 1}",
                    kind="linear_hole_pattern",
                    count=cnt,
                    diameter=hd,
                    label=f"{cnt}× Ø{hd:g} mm holes",
                )
            )
            changes.append(f"Added {cnt}× Ø{hd:g} mm holes")
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="modify_design",
                reply_prefix=f"Added {cnt} holes of `Ø{hd:g} mm` to your design.",
                proposed_changes=changes,
                parser_mode="deterministic_chat",
            )

        # Add chamfer or fillet (respecting exact edge_scope: all / top / bottom / vertical / ends)
        scope_sel = "top"
        if "all edge" in lower or "all outer" in lower or "every edge" in lower:
            scope_sel = "all"
        elif "bottom" in lower:
            scope_sel = "bottom"
        elif "vertical" in lower:
            scope_sel = "vertical"
        elif "end" in lower:
            scope_sel = "ends"
        elif "top" in lower:
            scope_sel = "top"
        elif any(p.kind == "cube" for p in cs.primitives):
            scope_sel = "all"

        if "chamfer" in lower:
            cv = _extract_value_near_keywords(text, [rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*chamfer", rf"chamfer\s*(?:of|to|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            if cv and cv > 0:
                cs.features = [f for f in cs.features if f.kind != "chamfer"]
                cs.features.append(CADFeatureSpec(feature_id="chamfer_1", kind="chamfer", size=cv, edge_scope=scope_sel))
                changes.append(f"Added {cv:g} mm chamfer ({scope_sel} edges)")
                return _synthesize_and_update(state, spec, text, intent="modify_design", reply_prefix=f"I'll add a `{cv:g} mm` chamfer (`{scope_sel}` edges) and regenerate the model.", proposed_changes=changes, parser_mode="deterministic_chat")
        if "fillet" in lower:
            fv = _extract_value_near_keywords(text, [rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*fillet", rf"fillet\s*(?:of|to|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            if fv and fv > 0:
                is_face = "face fillet" in lower
                cs.features = [f for f in cs.features if f.kind not in ("fillet", "face_fillet")]
                if is_face:
                    cs.features.append(CADFeatureSpec(feature_id="face_fillet_1", kind="face_fillet", radius=fv, face_scope="bottom" if "bottom" in lower else "top"))
                    changes.append(f"Added R{fv:g} mm face fillet")
                else:
                    fil_scope = scope_sel if ("all" in lower or "top" in lower or "bottom" in lower or "vertical" in lower or any(p.kind == "cube" for p in cs.primitives)) else "vertical"
                    cs.features.append(CADFeatureSpec(feature_id="fillet_1", kind="fillet", radius=fv, edge_scope=fil_scope))
                    changes.append(f"Added R{fv:g} mm fillet ({fil_scope} edges)")
                return _synthesize_and_update(state, spec, text, intent="modify_design", reply_prefix=f"I'll apply an `R{fv:g} mm` fillet ({changes[-1]}) and regenerate.", proposed_changes=changes, parser_mode="deterministic_chat")

        # Targeted dimension modifications on CustomCADSpec (hole diameter, thickness, length, width, diameter)
        new_hole_d = _extract_value_near_keywords(
            text,
            [rf"(?:hole|bolt)\s*(?:diameter|dia|size)\s*(?:to|of|=|is)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"],
        )
        if new_hole_d is not None:
            updated_holes = False
            for f in cs.features:
                if f.enabled and f.kind in ("linear_hole_pattern", "circular_hole_pattern", "through_hole", "blind_hole") and f.feature_id != "central_cutout":
                    f.diameter = new_hole_d
                    f.label = re.sub(r"Ø[\d.]+", f"Ø{new_hole_d:g}", f.label) if "Ø" in f.label else f"{f.count or 1}× Ø{new_hole_d:g} mm holes"
                    updated_holes = True
            if updated_holes:
                spec.explicit_requirements["hole_diameter"] = f"Ø{new_hole_d:g} mm"
                changes.append(f"Updated existing hole diameter to Ø{new_hole_d:g} mm")
                return _synthesize_and_update(
                    state,
                    spec,
                    text,
                    intent="modify_design",
                    reply_prefix=f"I've updated the existing holes to `Ø{new_hole_d:g} mm` while keeping all other features untouched.",
                    proposed_changes=changes,
                    parser_mode="deterministic_chat",
                )

        # Update thickness / height / length / width on primary box/cylinder primitives
        new_thick = _extract_value_near_keywords(
            text,
            [rf"(?:thickness|thick|height)\s*(?:to|of|=|is)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"],
        )
        new_len = _extract_value_near_keywords(
            text,
            [rf"(?:length|long)\s*(?:to|of|=|is)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"],
        )
        new_wid = _extract_value_near_keywords(
            text,
            [rf"(?:width|wide)\s*(?:to|of|=|is)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"],
        )
        new_dia = _extract_value_near_keywords(
            text,
            [rf"(?<!hole\s)(?<!cutout\s)(?:diameter|dia|od)\s*(?:to|of|=|is)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"],
        )
        for p in cs.primitives:
            if p.kind == "cube":
                side = float(p.length or p.width or p.height or 0.0)
                if new_thick is not None or new_len is not None or new_wid is not None:
                    # Preserve remaining sides at original cube size unless explicitly overwritten
                    p.kind = "box"
                    p.length = float(new_len if new_len is not None else side)
                    p.width = float(new_wid if new_wid is not None else side)
                    p.height = float(new_thick if new_thick is not None else side)
                    if new_thick is not None:
                        spec.explicit_requirements["height"] = f"{new_thick:g} mm"
                        changes.append(f"Updated height -> {new_thick:g} mm (preserving length {p.length:g} × width {p.width:g} mm and compatible features)")
                    if new_len is not None:
                        changes.append(f"Updated length -> {new_len:g} mm")
                    if new_wid is not None:
                        changes.append(f"Updated width -> {new_wid:g} mm")
                    p.label = f"Box {p.length:g} × {p.width:g} × {p.height:g} mm"
            elif p.kind == "box":
                if new_thick is not None:
                    p.height = new_thick
                    spec.explicit_requirements["thickness"] = f"{new_thick:g} mm"
                    changes.append(f"Updated thickness/height -> {new_thick:g} mm")
                if new_len is not None:
                    p.length = new_len
                    spec.explicit_requirements["length"] = f"{new_len:g} mm"
                    changes.append(f"Updated length -> {new_len:g} mm")
                if new_wid is not None:
                    p.width = new_wid
                    spec.explicit_requirements["width"] = f"{new_wid:g} mm"
                    changes.append(f"Updated width -> {new_wid:g} mm")
            elif p.kind == "cylinder":
                if new_dia is not None:
                    p.diameter = new_dia
                    changes.append(f"Updated cylinder diameter -> {new_dia:g} mm")
                if new_len is not None or new_thick is not None:
                    hval = new_len if new_len is not None else new_thick
                    p.height = hval
                    changes.append(f"Updated cylinder height -> {hval:g} mm")
        if changes:
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="modify_design",
                reply_prefix="Updated the active CAD model dimensions and regenerated.",
                proposed_changes=changes,
                parser_mode="deterministic_chat",
            )

    # 4. Standard 6-template modification (including pre-noun chamfer/fillet phrases + parse_revision_instruction)
    if spec.template is not None and spec.template != TemplateType.CUSTOM_CAD:
        valid_names = {s.name for s in get_template_specs(spec.template)}
        if "chamfer" in lower and "chamfer" in valid_names:
            cv = _extract_value_near_keywords(
                text,
                [
                    rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*chamfer",
                    rf"chamfer\s*(?:of|to|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                ],
            )
            if cv is not None:
                spec.template_parameters["chamfer"] = cv
                return _synthesize_and_update(
                    state,
                    spec,
                    text,
                    intent="modify_design",
                    reply_prefix=f"I'll add a `{cv:g} mm` chamfer and regenerate the model.",
                    proposed_changes=[f"Set chamfer -> {cv:g} mm"],
                    parser_mode="deterministic_chat",
                )
        if "fillet" in lower:
            fil_key = "corner_fillet" if "corner_fillet" in valid_names else ("inner_fillet" if "inner_fillet" in valid_names else None)
            if fil_key is not None:
                fv = _extract_value_near_keywords(
                    text,
                    [
                        rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*fillet",
                        rf"fillet\s*(?:of|to|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                    ],
                )
                if fv is not None:
                    spec.template_parameters[fil_key] = fv
                    return _synthesize_and_update(
                        state,
                        spec,
                        text,
                        intent="modify_design",
                        reply_prefix=f"I'll add an `R{fv:g} mm` fillet and regenerate the model.",
                        proposed_changes=[f"Set {fil_key} -> {fv:g} mm"],
                        parser_mode="deterministic_chat",
                    )

        updated_params, mode_used, notes = parse_revision_instruction(
            text, spec.template, spec.template_parameters, prefer_gemini=False
        )
        if updated_params != spec.template_parameters or notes:
            spec.template_parameters = updated_params
            return _synthesize_and_update(
                state,
                spec,
                text,
                intent="modify_design",
                reply_prefix="Understood. Updated the active design parameters and regenerating the CAD solid.",
                proposed_changes=notes or ["Updated template parameters"],
                parser_mode="deterministic_chat",
            )
    return None


def _build_deterministic_new_design(state: ChatbotConversationState, text: str) -> ChatTurnOutcome:
    """Create a fresh CustomCADSpec or Standard Template deterministically from natural language."""
    lower = text.lower().strip()

    # Check explicitly unsupported complex organic/freeform requests
    if any(k in lower for k in ("organic", "turbine blade", "sculpted", "airfoil", "human face", "nurbs surface")):
        msg = (
            "Freeform organic sculpted surfaces and NURBS airfoils are outside CADGEN AI's deterministic parametric engine. "
            "I support boxes, cylinders, cones, spheres, extruded profiles, through/blind holes, slots, pockets, patterns, fillets, and chamfers."
        )
        state.append_message(ChatMessage(role="assistant", content=msg, intent="unsupported", action_taken="unsupported"))
        return ChatTurnOutcome(state=state, assistant_reply=msg, intent="unsupported", clarification_needed=True, parser_mode="deterministic_chat")

    # Case A: Multi-primitive custom mechanical support ("box base" + "cylindrical vertical support")
    has_box_kw = any(k in lower for k in ("box base", "rectangular base", "plate base", "base plate", "box "))
    has_cyl_kw = any(k in lower for k in ("cylindrical", "vertical support", "cylinder", "post", "column"))
    if has_box_kw and has_cyl_kw:
        triple = _extract_dims_triple(text)
        cyl_d = _extract_value_near_keywords(
            text, [rf"(?:cylinder|cylindrical|vertical|support|post)[^0-9\-]{{0,24}}(?:diameter|dia|ø)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"]
        )
        cyl_h = _extract_value_near_keywords(
            text, [rf"(?:cylinder|cylindrical|vertical|support|post)[^0-9\-]{{0,32}}(?:height|tall|length|high)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"]
        )
        prims = [
            SolidPrimitiveSpec(
                primitive_id="box_base",
                kind="box",
                length=triple[0] if triple else None,
                width=triple[1] if triple else None,
                height=triple[2] if triple else None,
                center=[0.0, 0.0, 0.0],
                anchor="z_bottom",
                label="Box Base",
            ),
            SolidPrimitiveSpec(
                primitive_id="vertical_cylinder",
                kind="cylinder",
                diameter=cyl_d,
                height=cyl_h,
                center=[0.0, 0.0, float(triple[2]) if triple else 0.0],
                anchor="z_bottom",
                axis="Z",
                label="Cylindrical Vertical Support",
            ),
        ]
        cs = CustomCADSpec(part_name="Mechanical Support Assembly", primitives=prims)
        spec = ChatbotSpecSnapshot(
            part_name="Mechanical Support Assembly",
            template=TemplateType.CUSTOM_CAD,
            template_parameters=custom_spec_to_model_params(cs),
            custom_spec=cs,
            ai_interpretations=["Interpreted as composite box base + coaxial vertical cylinder union along +Z."],
        )
        missing = []
        if triple is None:
            missing.append("base box dimensions (length × width × height in mm)")
        if cyl_d is None:
            missing.append("cylindrical support diameter (mm)")
        if cyl_h is None:
            missing.append("cylindrical support height (mm)")
        if missing:
            spec.missing_information = missing
            state.current_spec = spec
            state.pending_clarifications = missing
            state.generation_status = "awaiting_clarification"
            msg = (
                "I'll build the custom mechanical support by combining a rectangular box base and a vertical cylindrical support. "
                "Please provide the missing essential dimensions (in mm):\n- " + "\n- ".join(missing)
            )
            state.append_message(ChatMessage(role="assistant", content=msg, intent="new_design", action_taken="clarification"))
            return ChatTurnOutcome(state=state, assistant_reply=msg, intent="new_design", clarification_needed=True, parser_mode="deterministic_chat")
        return _synthesize_and_update(
            state,
            spec,
            text,
            intent="new_design",
            reply_prefix="Building the combined box base and vertical cylindrical support solid.",
            proposed_changes=["Created box base + vertical cylindrical support"],
            parser_mode="deterministic_chat",
        )

    # Case B: Plate L x W x T with N holes (TEST 1 — e.g. "Create a plate 120 x 80 x 10 mm with four holes of 8 mm diameter")
    triple = _extract_dims_triple(text)
    if (
        any(k in lower for k in ("plate", "box", "block", "housing"))
        and triple is not None
        and not any(
            k in lower
            for k in (
                "edge offset",
                "margin",
                "cavity",
                "cavities",
                "hollow",
                "enclosure",
                "c-shaped",
                "c shaped",
                "c-bracket",
                "c-channel",
            )
        )
    ):
        L, W, T = triple
        has_holes = "hole" in lower
        features: List[CADFeatureSpec] = []
        exp: Dict[str, str] = {"plate": f"{L:g} × {W:g} × {T:g} mm"}
        defs: Dict[str, str] = {}
        if has_holes:
            cnt = _extract_hole_count(lower, default=4)
            hd = _extract_value_near_keywords(
                text,
                [
                    rf"(?:hole|bolt)\s*(?:diameter|dia|size)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                    rf"(?:holes?|of)\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:diameter|dia)\b",
                ],
            )
            if hd is None:
                cs_wait = CustomCADSpec(part_name="Custom Plate", primitives=[SolidPrimitiveSpec(primitive_id="base_plate", kind="box", length=L, width=W, height=T)])
                spec_wait = ChatbotSpecSnapshot(part_name="Custom Plate", template=TemplateType.CUSTOM_CAD, template_parameters=custom_spec_to_model_params(cs_wait), custom_spec=cs_wait, missing_information=["hole diameter (mm)"])
                state.current_spec = spec_wait
                state.pending_clarifications = ["hole diameter (mm)"]
                state.generation_status = "awaiting_clarification"
                msg = f"I detected a `{L:g} × {W:g} × {T:g} mm` plate with {cnt} holes. What hole diameter (in mm) should be used?"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="new_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="new_design", clarification_needed=True, parser_mode="deterministic_chat")
            ox = round(min(W / 4.0, max(12.0, 1.8 * hd)), 2)
            oy = ox
            features.append(
                CADFeatureSpec(
                    feature_id="mounting_holes",
                    kind="linear_hole_pattern",
                    count=cnt,
                    diameter=hd,
                    edge_offset_x=ox,
                    edge_offset_y=oy,
                    label=f"{cnt}× Ø{hd:g} mm mounting holes",
                )
            )
            exp["holes"] = f"{cnt}× Ø{hd:g} mm"
            defs["corner_edge_offset"] = f"{ox:g} mm (1.8×Ø default)"
        cs = CustomCADSpec(
            part_name="Mounting Plate" if has_holes else "Rectangular Plate",
            primitives=[SolidPrimitiveSpec(primitive_id="base_plate", kind="box", length=L, width=W, height=T, center=[0.0, 0.0, 0.0], anchor="z_bottom")],
            features=features,
            explicit_requirements=exp,
            suggested_defaults=defs,
        )
        spec = ChatbotSpecSnapshot(
            part_name=cs.part_name,
            template=TemplateType.CUSTOM_CAD,
            template_parameters=custom_spec_to_model_params(cs),
            custom_spec=cs,
            explicit_requirements=exp,
            suggested_defaults=defs,
        )
        return _synthesize_and_update(
            state,
            spec,
            text,
            intent="new_design",
            reply_prefix=f"Understood. Creating a `{L:g} × {W:g} × {T:g} mm` plate" + (f" with {features[0].label}." if has_holes else "."),
            proposed_changes=[f"Created {cs.part_name} ({L:g}×{W:g}×{T:g} mm)"],
            parser_mode="deterministic_chat",
        )

    # Case B2: Standalone Cube ("Create a 30 mm cube", "cube of side 25 mm")
    if "cube" in lower:
        side = _extract_value_near_keywords(
            text,
            [
                rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*cube\b",
                rf"cube\s*(?:of|with|size|side|length|edge|=|:)?\s*(?:length|side|size|of)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
            ],
        )
        if side is None:
            triple_c = _extract_dims_triple(text)
            side = triple_c[0] if triple_c else None
        if side is None:
            msg = "What side length (in mm) would you like for the cube?"
            state.pending_clarifications = ["cube side length (mm)"]
            state.generation_status = "awaiting_clarification"
            state.append_message(ChatMessage(role="assistant", content=msg, intent="new_design", action_taken="clarification"))
            return ChatTurnOutcome(state=state, assistant_reply=msg, intent="new_design", clarification_needed=True, parser_mode="deterministic_chat")
        cs = CustomCADSpec(
            part_name=f"{side:g} mm Cube",
            primitives=[SolidPrimitiveSpec(primitive_id="cube_1", kind="cube", length=side, width=side, height=side, label=f"Cube {side:g} × {side:g} × {side:g} mm")],
            explicit_requirements={"side_length": f"{side:g} mm"},
        )
        spec = ChatbotSpecSnapshot(
            part_name=cs.part_name,
            template=TemplateType.CUSTOM_CAD,
            template_parameters=custom_spec_to_model_params(cs),
            custom_spec=cs,
            explicit_requirements=cs.explicit_requirements,
        )
        return _synthesize_and_update(
            state,
            spec,
            text,
            intent="new_design",
            reply_prefix=f"Understood. Creating a `{side:g} × {side:g} × {side:g} mm` solid cube.",
            proposed_changes=[f"Created {side:g} mm cube"],
            parser_mode="deterministic_chat",
        )

    # Case B2b: C-Shaped Component / C-Bracket / C-Channel
    if any(k in lower for k in ("c-shaped", "c shaped", "c-bracket", "c bracket", "c-channel", "c channel")):
        wt = _extract_value_near_keywords(text, [rf"(?:wall|thickness|thick)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
        if triple is None:
            msg = "To create a C-shaped component without guessing dimensions, please provide overall **length × width × height (mm)** and **wall thickness (mm)**."
            state.pending_clarifications = ["length × width × height (mm)", "wall thickness (mm)"]
            state.generation_status = "awaiting_clarification"
            state.append_message(ChatMessage(role="assistant", content=msg, intent="new_design", action_taken="clarification"))
            return ChatTurnOutcome(state=state, assistant_reply=msg, intent="new_design", clarification_needed=True, parser_mode="deterministic_chat")
        L, W, H = triple
        wall_val = wt if wt is not None else round(min(10.0, min(L, W) * 0.15), 2)
        defs = {"wall_thickness": f"{wall_val:g} mm"} if wt is None else {}
        cs = CustomCADSpec(
            part_name="C-Shaped Channel Component",
            primitives=[SolidPrimitiveSpec(primitive_id="c_body", kind="c_channel", length=L, width=W, height=H, wall_thickness=wall_val)],
            explicit_requirements={"envelope": f"{L:g}×{W:g}×{H:g} mm"},
            suggested_defaults=defs,
        )
        spec = ChatbotSpecSnapshot(part_name=cs.part_name, template=TemplateType.CUSTOM_CAD, template_parameters=custom_spec_to_model_params(cs), custom_spec=cs, explicit_requirements=cs.explicit_requirements, suggested_defaults=defs)
        return _synthesize_and_update(state, spec, text, intent="new_design", reply_prefix=f"Creating C-shaped component `{L:g} × {W:g} × {H:g} mm` (wall `{wall_val:g} mm`).", proposed_changes=[f"Created C-channel {L:g}×{W:g}×{H:g} mm"], parser_mode="deterministic_chat")

    # Case B2c: Multi-stage Stepped Shaft (3+ coaxial diameters)
    if "stepped" in lower and "shaft" in lower:
        stage_matches = list(
            re.finditer(
                rf"(?:[øØ]|diameter|dia)?\s*(?P<d>\d+(?:\.\d+)?)\s*(?P<u1>{_U})?\s*(?:diameter|dia)?\s*(?:x|×|for|by|,)?\s*(?:length|long)?\s*(?P<l>\d+(?:\.\d+)?)\s*(?P<u2>{_U})?",
                lower,
            )
        )
        # Look explicitly for labeled stage pairs like "40 mm for 50 mm, 30 mm for 60 mm, 20 mm for 40 mm"
        pair_matches = list(
            re.finditer(
                rf"(?:ø|diameter\s*)?(?P<d>\d+(?:\.\d+)?)\s*(?P<u1>{_U})?\s*(?:for|by|x|×)\s*(?P<l>\d+(?:\.\d+)?)\s*(?P<u2>{_U})",
                lower,
            )
        )
        if len(pair_matches) >= 3:
            prims_ms: List[SolidPrimitiveSpec] = []
            cum_x = 0.0
            for idx_s, pm in enumerate(pair_matches, 1):
                dv = float(pm.group("d")) * _unit_multiplier(pm.group("u1") or pm.group("u2"))
                lv = float(pm.group("l")) * _unit_multiplier(pm.group("u2") or pm.group("u1"))
                prims_ms.append(
                    SolidPrimitiveSpec(
                        primitive_id=f"stage_{idx_s}",
                        kind="cylinder",
                        diameter=round(dv, 4),
                        height=round(lv, 4),
                        center=[round(cum_x, 4), 0.0, 0.0],
                        anchor="z_bottom",
                        axis="X",
                        label=f"Stage {idx_s} Ø{dv:g} × {lv:g} mm",
                    )
                )
                cum_x += lv
            cs = CustomCADSpec(part_name=f"{len(prims_ms)}-Stage Stepped Shaft", primitives=prims_ms)
            spec = ChatbotSpecSnapshot(part_name=cs.part_name, template=TemplateType.CUSTOM_CAD, template_parameters=custom_spec_to_model_params(cs), custom_spec=cs)
            return _synthesize_and_update(state, spec, text, intent="new_design", reply_prefix=f"Creating a {len(prims_ms)}-stage coaxial stepped shaft (total length `{cum_x:g} mm`).", proposed_changes=[f"Created {len(prims_ms)}-stage stepped shaft"], parser_mode="deterministic_chat")

    # Case B2d: Rectangular Housing with Internal Cavities
    if "housing" in lower and any(k in lower for k in ("cavity", "cavities", "rectangular", "hollow")):
        wt = _extract_value_near_keywords(text, [rf"(?:wall|thickness)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
        m_cav = re.search(r"(\d+)\s*(?:internal\s*)?cavit", lower)
        ncav = int(m_cav.group(1)) if m_cav else (2 if "cavities" in lower else 1)
        if triple is None:
            msg = "To build a rectangular housing with internal cavities, please provide outer **length × width × height (mm)** and **wall thickness (mm)**."
            state.pending_clarifications = ["length × width × height (mm)", "wall thickness (mm)"]
            state.generation_status = "awaiting_clarification"
            state.append_message(ChatMessage(role="assistant", content=msg, intent="new_design", action_taken="clarification"))
            return ChatTurnOutcome(state=state, assistant_reply=msg, intent="new_design", clarification_needed=True, parser_mode="deterministic_chat")
        L, W, H = triple
        wall_val = wt if wt is not None else 4.0
        defs = {"wall_thickness": "4 mm compartment wall"} if wt is None else {}
        cs = CustomCADSpec(
            part_name="Rectangular Housing with Internal Cavities",
            primitives=[SolidPrimitiveSpec(primitive_id="housing_outer", kind="box", length=L, width=W, height=H)],
            features=[CADFeatureSpec(feature_id="cavities_1", kind="internal_cavity", wall_thickness=wall_val, cavity_count=ncav)],
            suggested_defaults=defs,
        )
        spec = ChatbotSpecSnapshot(part_name=cs.part_name, template=TemplateType.CUSTOM_CAD, template_parameters=custom_spec_to_model_params(cs), custom_spec=cs, suggested_defaults=defs)
        return _synthesize_and_update(state, spec, text, intent="new_design", reply_prefix=f"Creating rectangular housing `{L:g}×{W:g}×{H:g} mm` with `{ncav}` internal compartment(s) (wall `{wall_val:g} mm`).", proposed_changes=[f"Created rectangular housing ({ncav} cavities)"], parser_mode="deterministic_chat")

    # Case B2e: Multi-Component Mechanical Assembly (compound bodies)
    if "assembly" in lower and ("multiple" in lower or "component" in lower):
        # Clarify unless explicit component envelope dims are specified
        if triple is None:
            msg = "Please specify dimensions for the assembly components (for example: *'Create an assembly with plate 120 x 80 x 10 mm and cylindrical post diameter 30 mm height 50 mm'*)."
            state.pending_clarifications = ["component dimensions (mm)"]
            state.generation_status = "awaiting_clarification"
            state.append_message(ChatMessage(role="assistant", content=msg, intent="new_design", action_taken="clarification"))
            return ChatTurnOutcome(state=state, assistant_reply=msg, intent="new_design", clarification_needed=True, parser_mode="deterministic_chat")

    # Case B3: Standalone Hexagonal / Triangular Prism or Enclosure / Simplified Mechanical Components
    if "hexagonal prism" in lower or "hex prism" in lower:
        af = _extract_value_near_keywords(
            text,
            [
                rf"(?:across\s*flats|af|width|diameter|dia)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?",
                rf"(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?\s*(?:across\s*flats|af|(?:hexagonal|hex)\s*prism)\b",
            ],
        )
        h = _extract_value_near_keywords(text, [rf"(?:height|length|tall)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
        if af is None or h is None:
            msg = "Please provide across-flats width (mm) and height (mm) for the hexagonal prism."
            state.pending_clarifications = ["across flats (mm)", "height (mm)"]
            state.generation_status = "awaiting_clarification"
            state.append_message(ChatMessage(role="assistant", content=msg, intent="new_design", action_taken="clarification"))
            return ChatTurnOutcome(state=state, assistant_reply=msg, intent="new_design", clarification_needed=True, parser_mode="deterministic_chat")
        cs = CustomCADSpec(part_name="Hexagonal Prism", primitives=[SolidPrimitiveSpec(primitive_id="hex_1", kind="hexagonal_prism", across_flats=af, height=h)])
        spec = ChatbotSpecSnapshot(part_name=cs.part_name, template=TemplateType.CUSTOM_CAD, template_parameters=custom_spec_to_model_params(cs), custom_spec=cs)
        return _synthesize_and_update(state, spec, text, intent="new_design", reply_prefix=f"Creating hexagonal prism (`AF {af:g} mm × H {h:g} mm`).", proposed_changes=[f"Created hexagonal prism AF{af:g}×{h:g}"], parser_mode="deterministic_chat")

    if any(k in lower for k in ("hex nut", "nut ", "washer", "spur gear", "gear ", "pulley", "bearing", "spacer", "bushing", "enclosure box", "enclosure")) or re.search(r"\bnut\b", lower):
        from core.feature_registry import make_custom_spec_with_primitive

        comp_kind = None
        if "hex nut" in lower or re.search(r"\bnut\b", lower):
            comp_kind = "nut"
        elif "washer" in lower:
            comp_kind = "washer"
        elif "gear" in lower:
            comp_kind = "gear_simplified"
        elif "pulley" in lower:
            comp_kind = "pulley"
        elif "bearing" in lower:
            comp_kind = "bearing_simplified"
        elif "spacer" in lower:
            comp_kind = "spacer"
        elif "bush" in lower:
            comp_kind = "bush"
        elif "enclosure" in lower:
            comp_kind = "enclosure"
        if comp_kind is not None:
            vals: Dict[str, Any] = {}
            od = _extract_value_near_keywords(text, [rf"(?:outer\s*diameter|od|diameter|dia|across\s*flats|af)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            bore = _extract_value_near_keywords(text, [rf"(?:bore|inner\s*diameter|id|hole)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            hh = _extract_value_near_keywords(text, [rf"(?:height|thickness|width|length)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            m_teeth = re.search(r"(\d+)\s*teeth", lower)
            m_metric = re.search(r"\bM(\d+(?:\.\d+)?)\b", text, re.IGNORECASE)
            iso_nut_map = {6.0: (10.0, 5.0, 5.2), 8.0: (13.0, 6.75, 6.8), 10.0: (16.0, 8.5, 8.4), 12.0: (18.0, 10.25, 10.8), 16.0: (24.0, 14.0, 14.8), 20.0: (30.0, 17.5, 18.0)}
            wants_thread = any(k in lower for k in ("thread", "tapped", "pitch"))
            if comp_kind == "nut" and m_metric is None and od is None and bore is None and wants_thread:
                msg = "Please specify the metric thread size (e.g., `M8`, `M10`, `M12`) or explicit `across flats` and `bore diameter` in mm for the threaded nut."
                state.pending_clarifications = ["metric thread size (e.g. M10) or bore/AF (mm)"]
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=msg, intent="new_design", action_taken="clarification"))
                return ChatTurnOutcome(state=state, assistant_reply=msg, intent="new_design", clarification_needed=True, parser_mode="deterministic_chat")
            if comp_kind == "nut" and m_metric is not None:
                msz = float(m_metric.group(1))
                af_iso, tap_iso, h_iso = iso_nut_map.get(msz, (round(msz * 1.6, 1), round(msz * 0.85, 2), round(msz * 0.85, 1)))
                vals.setdefault("across_flats", af_iso)
                vals.setdefault("bore_diameter", tap_iso)
                vals.setdefault("height", h_iso)
            if od is not None:
                vals["across_flats" if comp_kind == "nut" else "outer_diameter"] = od
            if bore is not None:
                vals["bore_diameter" if comp_kind == "nut" else "inner_diameter"] = bore
            if hh is not None:
                vals["height"] = hh
            if m_teeth and comp_kind == "gear_simplified":
                vals["teeth_count"] = int(m_teeth.group(1))
            if triple is not None and comp_kind == "enclosure":
                vals["length"], vals["width"], vals["height"] = triple
            cs = make_custom_spec_with_primitive(comp_kind, vals)
            if comp_kind == "nut" and wants_thread:
                cs.primitives[0].pitch_grooves = True
                cs.standards_note = "Simplified concentric internal thread pitch rings (non-helical; NOT ISO thread gauge certified)."
            spec = ChatbotSpecSnapshot(
                part_name=cs.part_name,
                template=TemplateType.CUSTOM_CAD,
                template_parameters=custom_spec_to_model_params(cs),
                custom_spec=cs,
                suggested_defaults={"component_defaults": "Standard simplified envelope defaults applied for unspecified secondary dimensions."} if len(vals) < 2 else {},
            )
            return _synthesize_and_update(state, spec, text, intent="new_design", reply_prefix=f"Creating **{cs.part_name}** ({cs.standards_note}).", proposed_changes=[f"Created {cs.part_name}"], parser_mode="deterministic_chat")

    # Case C: Standalone Cone or Sphere primitives
    if "cone" in lower or "frustum" in lower:
        d1 = _extract_value_near_keywords(text, [rf"(?:bottom|base)?\s*(?:diameter|dia|ø)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
        d2 = _extract_value_near_keywords(text, [rf"top\s*(?:diameter|dia|ø)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"]) or 0.0
        h = _extract_value_near_keywords(text, [rf"(?:height|tall|length)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
        cs = CustomCADSpec(part_name="Cone Component", primitives=[SolidPrimitiveSpec(primitive_id="cone_1", kind="cone", bottom_diameter=d1, top_diameter=d2, height=h)])
        spec = ChatbotSpecSnapshot(part_name="Cone Component", template=TemplateType.CUSTOM_CAD, template_parameters=custom_spec_to_model_params(cs), custom_spec=cs)
        return _synthesize_and_update(state, spec, text, intent="new_design", reply_prefix="Creating parametric cone solid.", proposed_changes=["Created cone"], parser_mode="deterministic_chat")

    if "sphere" in lower or "ball" in lower:
        d = _extract_value_near_keywords(text, [rf"(?:diameter|dia|ø)\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
        if d is None:
            rad = _extract_value_near_keywords(text, [rf"radius\s*(?:of|is|=|:)?\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>{_U})?"])
            d = 2.0 * rad if rad is not None else None
        cs = CustomCADSpec(part_name="Sphere Component", primitives=[SolidPrimitiveSpec(primitive_id="sphere_1", kind="sphere", diameter=d)])
        spec = ChatbotSpecSnapshot(part_name="Sphere Component", template=TemplateType.CUSTOM_CAD, template_parameters=custom_spec_to_model_params(cs), custom_spec=cs)
        return _synthesize_and_update(state, spec, text, intent="new_design", reply_prefix="Creating parametric sphere solid.", proposed_changes=["Created sphere"], parser_mode="deterministic_chat")

    # Case D: Fallback to existing 6-template deterministic NLP parser
    pr = parse_natural_language(text, prefer_gemini=False)
    if pr.template is None:
        msg = (
            "I couldn't clearly identify the mechanical component or dimensions from your description. "
            "Could you describe the shape and key dimensions in mm (or select a Quick-Start template on the right)?"
        )
        state.append_message(ChatMessage(role="assistant", content=msg, intent="clarify", action_taken="clarification"))
        return ChatTurnOutcome(state=state, assistant_reply=msg, intent="clarify", clarification_needed=True, parser_mode="deterministic_chat")

    spec = ChatbotSpecSnapshot(
        part_name=pr.part_name,
        template=pr.template,
        template_parameters=dict(pr.parameters),
        explicit_requirements={k: f"{v} mm" for k, v in pr.parameters.items() if v is not None},
        ai_interpretations=list(pr.notes),
        missing_information=list(pr.missing_parameters),
    )
    return _synthesize_and_update(
        state,
        spec,
        text,
        intent="new_design",
        reply_prefix=f"Understood. Preparing a **{pr.part_name}** (`{pr.template.value}`).",
        proposed_changes=[f"Created {pr.template.value}"],
        parser_mode="deterministic_chat",
    )


def _try_gemini_chat(
    state: ChatbotConversationState, user_text: str, material: str
) -> Tuple[Optional[_GeminiChatActionPayload], Optional[str]]:
    from core.gemini_gateway import invoke_gemini_structured

    client = _get_gemini_client()
    if client is None:
        return None, "GEMINI_API_KEY not configured."

    recent_turns = [{"role": m.role, "content": m.content[:350]} for m in state.messages[-8:]]
    cur_state_ctx = {
        "has_active_design": state.last_valid_model is not None or state.current_spec.template is not None,
        "part_name": state.current_spec.part_name,
        "template": state.current_spec.template.value if state.current_spec.template else None,
        "template_parameters": state.current_spec.template_parameters,
        "custom_spec": state.current_spec.custom_spec.model_dump(mode="json") if state.current_spec.custom_spec else None,
        "current_features": state.current_features,
        "pending_clarifications": state.pending_clarifications,
        "material": material,
        "volume_mm3": state.last_valid_model.volume_mm3 if state.last_valid_model else None,
        "bounding_box": state.last_valid_model.bounding_box.model_dump() if state.last_valid_model else None,
    }
    prompt_body = (
        f"CURRENT DESIGN STATE:\n{json.dumps(cur_state_ctx)}\n\n"
        f"RECENT CONVERSATION:\n{json.dumps(recent_turns)}\n\n"
        f"NEW USER MESSAGE:\n{user_text}"
    )

    payload, err_msg, _ = invoke_gemini_structured(
        operation="chatbot_turn",
        contents=prompt_body,
        system_instruction=_CHAT_SYSTEM_PROMPT,
        response_schema=_GeminiChatActionPayload,
        client=client,
        models=_get_gemini_models(),
        rate_limit_key="gemini:chat",
        max_requests_per_min=35,
    )
    return payload, err_msg


def stream_explanation_with_gemini(state: ChatbotConversationState, user_text: str, material: str) -> Optional[Iterable[str]]:
    """Yield live Gemini response text chunks ONLY when real Gemini streaming is configured and supported."""
    client = _get_gemini_client()
    if client is None:
        return None
    rl = GEMINI_RATE_LIMITER.check_and_record("gemini:stream", max_requests=25, window_seconds=60)
    if not rl.allowed:
        return None

    summary = _format_model_explanation(state, material=material)
    prompt = (
        f"Answer the engineer's question concisely based strictly on this verified CAD state:\n{summary}\n\n"
        f"Question: {user_text}"
    )
    model_name = _get_gemini_models()[0]
    try:
        stream_iter = client.models.generate_content_stream(model=model_name, contents=prompt)

        def _gen():
            for chunk in stream_iter:
                txt = getattr(chunk, "text", None)
                if txt:
                    yield txt

        return _gen()
    except Exception:
        return None


def process_chat_message(
    state: ChatbotConversationState,
    user_text: str,
    prefer_gemini: bool = True,
    material: str = "Mild Steel (AISI 1018)",
) -> ChatTurnOutcome:
    """Process one conversational turn, updating state and regenerating CAD only when appropriate."""
    clean_text = (user_text or "").strip()
    if not clean_text:
        return ChatTurnOutcome(
            state=state,
            assistant_reply="Please enter a mechanical design description, modification, or question.",
            intent="empty",
            parser_mode="deterministic_chat",
        )

    state.append_message(ChatMessage(role="user", content=clean_text))
    lower = clean_text.lower()

    # Fast deterministic handle for Undo / Redo / Feature listing / pure explanation
    if re.search(r"\b(undo|revert|previous\s*(?:revision|version|model)|go\s*back)\b", lower):
        return undo_revision(state)

    if re.search(r"\b(redo|re-apply|next\s*revision|forward)\b", lower):
        return redo_revision(state)

    if any(k in lower for k in ("list features", "show features", "feature dependencies", "what features")):
        feats = state.current_features or ["No active features"]
        deps = state.feature_dependencies or []
        reply = "**Active CAD Features:**\n- " + "\n- ".join(feats)
        if deps:
            reply += "\n\n**Planned Dependency Execution Order:**\n- " + "\n- ".join(deps)
        state.append_message(ChatMessage(role="assistant", content=reply, intent="question", action_taken="listed_features"))
        return ChatTurnOutcome(state=state, assistant_reply=reply, intent="question", should_regenerate=False, parser_mode="deterministic_chat")

    is_question_phrase = any(
        k in lower for k in ("explain", "describe", "summarize", "what are", "what is the", "tell me about", "current model", "how much weight", "mass of")
    ) and not any(k in lower for k in ("create ", "change ", "add ", "remove ", "increase ", "reduce ", "set "))
    if is_question_phrase:
        reply = _format_model_explanation(state, material=material)
        state.append_message(ChatMessage(role="assistant", content=reply, intent="question", action_taken="answered"))
        return ChatTurnOutcome(state=state, assistant_reply=reply, intent="question", should_regenerate=False, parser_mode="deterministic_chat")

    if lower.strip() in ("regenerate", "rebuild", "regenerate model", "rebuild model") and state.current_spec.template is not None:
        return _synthesize_and_update(
            state,
            copy.deepcopy(state.current_spec),
            clean_text,
            intent="regenerate",
            reply_prefix="Regenerating the current CAD specification.",
            proposed_changes=["Regenerated current design"],
            parser_mode="deterministic_chat",
        )

    # Attempt Gemini Structured Chat Extraction when enabled
    fallback_note = ""
    if prefer_gemini:
        payload, gem_err = _try_gemini_chat(state, clean_text, material)
        if payload is not None:
            if payload.intent == "question":
                reply = payload.assistant_message or _format_model_explanation(state, material=material)
                state.append_message(ChatMessage(role="assistant", content=reply, intent="question", action_taken="answered", parser_mode="gemini"))
                return ChatTurnOutcome(state=state, assistant_reply=reply, intent="question", should_regenerate=False, parser_mode="gemini")

            if payload.intent == "unsupported":
                state.append_message(ChatMessage(role="assistant", content=payload.assistant_message, intent="unsupported", action_taken="unsupported", parser_mode="gemini"))
                return ChatTurnOutcome(state=state, assistant_reply=payload.assistant_message, intent="unsupported", clarification_needed=True, parser_mode="gemini")

            if payload.requires_clarification and not payload.custom_primitives and not payload.template_name:
                state.pending_clarifications = list(payload.missing_dimensions)
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=payload.assistant_message, intent=payload.intent, action_taken="clarification", parser_mode="gemini"))
                return ChatTurnOutcome(state=state, assistant_reply=payload.assistant_message, intent=payload.intent, clarification_needed=True, parser_mode="gemini")

            spec = copy.deepcopy(state.current_spec)
            if payload.part_name:
                spec.part_name = payload.part_name
            if payload.target_mode == "custom_cad" and payload.custom_primitives:
                cs = CustomCADSpec(
                    part_name=spec.part_name,
                    primitives=payload.custom_primitives,
                    features=payload.custom_features or [],
                )
                spec.template = TemplateType.CUSTOM_CAD
                spec.custom_spec = cs
                spec.template_parameters = custom_spec_to_model_params(cs)
            elif payload.target_mode == "template" and payload.template_name:
                try:
                    tpl = TemplateType(payload.template_name)
                    if tpl != spec.template:
                        spec.template = tpl
                        spec.custom_spec = None
                        spec.template_parameters = {}
                    if payload.template_updates is not None:
                        for field_spec in get_template_specs(tpl):
                            val = getattr(payload.template_updates, field_spec.name, None)
                            if val is not None:
                                spec.template_parameters[field_spec.name] = val
                            elif field_spec.default_value is not None and field_spec.name not in spec.template_parameters and not field_spec.required and not field_spec.required_if:
                                spec.template_parameters[field_spec.name] = field_spec.default_value
                except ValueError:
                    pass

            if payload.explicit_items:
                spec.explicit_requirements = {f"req_{i+1}": s for i, s in enumerate(payload.explicit_items)}
            if payload.interpretation_items:
                spec.ai_interpretations = list(payload.interpretation_items)
            if payload.default_items:
                spec.suggested_defaults = {f"default_{i+1}": s for i, s in enumerate(payload.default_items)}

            if payload.requires_clarification:
                spec.missing_information = list(payload.missing_dimensions)
                state.current_spec = spec
                state.pending_clarifications = list(payload.missing_dimensions)
                state.generation_status = "awaiting_clarification"
                state.append_message(ChatMessage(role="assistant", content=payload.assistant_message, intent=payload.intent, action_taken="clarification", parser_mode="gemini"))
                return ChatTurnOutcome(state=state, assistant_reply=payload.assistant_message, intent=payload.intent, clarification_needed=True, parser_mode="gemini")

            return _synthesize_and_update(
                state,
                spec,
                clean_text,
                intent=payload.intent,
                reply_prefix=payload.assistant_message,
                proposed_changes=payload.proposed_changes_summary,
                parser_mode="gemini",
            )
        elif gem_err:
            fallback_note = f" *(Gemini unavailable: {gem_err}; using offline deterministic CAD parser.)*"

    # Deterministic offline / fallback path
    has_active = state.current_spec.template is not None or state.current_spec.custom_spec is not None
    explicit_new = any(lower.startswith(p) for p in ("create ", "make a new", "build a new", "design a ")) and not has_active
    looks_like_new = explicit_new or (
        ("create " in lower or "design " in lower)
        and not any(k in lower for k in ("add ", "change ", "modify ", "increase ", "decrease ", "reduce ", "remove ", "convert ", "make the "))
    )

    if has_active and not looks_like_new:
        mod_outcome = _apply_deterministic_modification(state, clean_text)
        if mod_outcome is not None:
            if fallback_note and not mod_outcome.error_message:
                mod_outcome.assistant_reply += fallback_note
            return mod_outcome

    outcome = _build_deterministic_new_design(state, clean_text)
    if fallback_note and not outcome.error_message:
        outcome.assistant_reply += fallback_note
    return outcome
