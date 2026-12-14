# CADGEN AI — Full System Audit Report (Phase 1)

## 1. Executive Summary
An end-to-end architectural and execution audit of `CADGEN AI` (`D:\HUMANOVA- CAD`, commit `ee4238b0e2909206b7dd825d0d9fa1808d77a048`) shows a solid foundational CAD kernel (`CadQuery 2.8.0` / `OCP 7.9.3.1.1`), verified 6-template parametric engine, 2D-to-3D converter, multi-format exporter (`STEP`, `STL`, `DXF`, `PDF`, `PNG`, `ZIP`), SQLite + Supabase Auth/RLS backend, and Render 512 MB production containerization.

However, tracing the execution pipeline from natural-language input through `core/chatbot_agent.py`, `core/custom_cad_schemas.py`, `core/custom_cad_engine.py`, `core/cad_engine.py`, and `app/main.py` revealed **six concrete architectural gaps** preventing CADGEN AI from functioning as a complete, feature-rich compositional CAD system.

---

## 2. Traced Execution Path & Root Causes

### Root Cause 1: Disconnected Custom CAD Capabilities vs. No Central Feature Registry
- **Observed Code:** `core/templates.py` defines `TEXT_TO_CAD_TEMPLATES` (`Shaft`, `Stepped Shaft`, `Rectangular Plate`, `Mounting Plate`, `Circular Flange`, `L-Bracket`). `core/custom_cad_schemas.py` only defines 6 primitives (`box`, `cylinder`, `cone`, `sphere`, `extruded_polygon`, `circular_profile`) and 9 features (`through_hole`, `blind_hole`, `slot`, `pocket`, `circular_cutout`, `linear_hole_pattern`, `circular_hole_pattern`, `fillet`, `chamfer`).
- **Missing Capabilities:**
  - No hexagonal prism, triangular prism, revolved profile, lofted solid, swept profile, shell operation, face fillet, boolean intersect, pattern mirror, rib/groove, counterbore hole, countersink hole, simplified tapped hole, keyway feature, or internal cavity feature in `CustomCADSpec` / `build_custom_cad_workplane`.
  - No mechanical library generators in the compositional engine for nuts, bolts, washers, bushes, spacers, simplified bearings, pulleys, simplified gears, couplings, housings, or enclosures.
  - There is no central **CAD Feature Registry** unifying parameter metadata, validation constraints, dependency order, UI forms, and Gemini prompt/schema knowledge.

### Root Cause 2: AI-to-CAD Stops Short on Generic Primitives & Multi-Feature Sequences
- **Observed Path (`core/chatbot_agent.py`):**
  1. `"Create a 30 mm cube"` -> `_build_deterministic_new_design` has multi-primitive box+cylinder, slotted block, plate+holes, and flange fallbacks, then calls `core/llm_parser.py:parse_natural_language()`, which only knows the 6 predefined templates. A standalone `cube`, `box`, `cylinder`, `cone`, `sphere`, `hex prism`, `nut`, `bolt`, `enclosure`, etc. fails or returns an unclear prompt error offline.
  2. `"Apply a 3 mm fillet to all edges"` -> `_apply_deterministic_modification` (`core/chatbot_agent.py` line 703–709) hardcodes `edge_scope="vertical"` instead of inspecting `"all edges"`, `"top"`, `"bottom"`, or `"ends"`, and overwrites existing fillets blindly.
  3. `"Add a 5 mm central through-hole"` -> line 576 requires `"cutout"`, `"central hole"`, or `"center bore"`; `"central through-hole"` / `"through hole"` misses `"central hole"` verbatim and drops into linear hole pattern handling!
  4. `"Add a 10 x 5 mm rectangular pocket on the top face"` -> `_apply_deterministic_modification` sets `needs_custom = ... or any(k in lower for k in (..., "pocket", ...))`, yet has NO `if "pocket" in lower:` handler inside the custom modification block! The command falls through unhandled.
  5. `"Change the cube height to 40 mm"` -> while `"box"` height updates exist, there is no feature dependency planning, compatibility check, or undo/redo state history recording structured feature dependencies.

### Root Cause 3: Missing Feature Dependency Planning
- **Observed Code (`core/custom_cad_engine.py` line 260):** `build_custom_cad_workplane` executes `spec.features` strictly in append order. If a user applies an edge fillet/chamfer first and then adds a hole/pocket/slot or modifies base height later without reordering edge finishing operations last (or validating edge feasibility), OpenCASCADE topology changes or fillets fail unexpectedly.
- **Required Fix:** Introduce deterministic **Feature Dependency Planning** ordering:
  1. Base primitives / revolved / extruded / lofted / swept bodies
  2. Additive / subtractive booleans & shells / internal cavities
  3. Cuts (`through_hole`, `blind_hole`, `counterbore`, `countersink`, `tapped_hole_callout`, `pocket`, `slot`, `keyway`, `circular_cutout`)
  4. Pattern & mirror duplications (`linear_hole_pattern`, `circular_hole_pattern`, `mirror`)
  5. Edge & face finishing (`fillet`, `face_fillet`, `chamfer`)

### Root Cause 4: Incomplete UI Feature Accessibility & Chatbot Undo/Redo
- **Observed Code (`app/ui/state.py` & `app/main.py`):** 11 pages exist (`Dashboard`, `AI Text-to-CAD`, `CAD Chatbot`, `2D to 3D Converter`, `3D Model Viewer`, `Engineering Drawing`, `Design Rule Checker`, `Revision Comparison`, `Export Centre`, `My Projects`, `Account Settings`), but there is NO dedicated **CAD Feature Tools** page exposing registry primitives, cuts, holes, edge ops, patterns, revolve/loft/sweep, and mechanical components directly to users.
- **Observed Code (`core/chatbot_schemas.py` & `app/pages/cad_chatbot.py`):** Only `revision_stack` (Undo) exists; there is NO `redo_stack`, structured `feature_history`, or explicit `feature_dependencies` state tracking.

### Root Cause 5: Geometry Accuracy & Topology Metadata Gaps
- **Observed Code (`core/schemas.py` & `core/cad_engine.py`):** `CADModelResult` tracks `is_valid`, `solid_count`, `volume_mm3`, `surface_area_mm2`, and `bounding_box`, but does NOT record `face_count`, `edge_count`, or `requested_vs_actual` dimensional verification against target bounding dimensions.

### Root Cause 6: Missing Compositional Benchmark & Prompt Dataset
- **Observed Code (`benchmarks/`):** `benchmarks/benchmark_dataset.json` + `run_benchmarks.py` evaluate only the 6 predefined Text-to-CAD templates (120 cases). There is no compositional multi-feature benchmark (100+ cases spanning primitives, components, holes, fillets/chamfers, booleans, patterns, multi-turn modifications, invalid fillet/thin-wall detection) and no Gemini prompt evaluation/training-style JSONL dataset.

---

## 3. Existing Working Features Preserved Unchanged
- All 6 predefined parametric templates (`core/templates.py`) and 120-case benchmark runner (`benchmarks/run_benchmarks.py`).
- 2D-to-3D Sketch and Multi-View Converter (`core/sketch_analyzer.py`, `core/multiview_reconstructor.py`, `core/sketch_cad_builder.py`, `app/pages/converter_2d_to_3d.py`).
- 4-view HLR Engineering Drawing & DXF/PDF/PNG generator (`core/drawing.py`) and verified exporter (`core/exporter.py`).
- Supabase Auth/RLS & SQLite local fallback (`core/auth.py`, `core/storage.py`, `core/cloud_storage.py`, `data/cadgen.db` with existing local records untouched).
- Docker + Render 512 MB execution gate (`core/cad_engine.py:cad_execution_slot()`, `requirements-prod.txt`).
