# CADGEN AI — CAD Feature Engine Implementation Report

## 1. Architecture Overview
CADGEN AI now uses a **Central CAD Feature Registry** (`core/feature_registry.py`) shared across three layers without duplicating geometry logic or trusting AI-generated Python code:

1. **AI Conversational Orchestrator (`core/chatbot_agent.py` & `core/chatbot_schemas.py`):**
   - Extracts validated structured JSON (`_GeminiChatActionPayload`) using Gemini or deterministic offline fallback.
   - Tracks `revision_stack`, `redo_stack`, `feature_history`, and `feature_dependencies`.
   - Enforces missing-dimension clarification (`"Create a cube"` -> asks side length instead of guessing).
   - Preserves compatible features during parametric modifications (e.g., `"Create a 30 mm cube"` -> `"Apply a 3 mm fillet to all edges"` -> `"Add a 5 mm central through-hole"` -> `"Add a 10 x 5 mm rectangular pocket on the top face"` -> `"Change the cube height to 40 mm"` -> preserves fillet, through-hole, and top pocket).
2. **Feature Registry & Parametric Timeline Planner (`core/feature_registry.py`):**
   - Defines 22 primitive/component generators and 19 feature modification operations.
   - Preserves parametric feature timeline order by default (`plan_feature_execution_order`) so early outer-body fillets are applied before later smaller pockets/holes, avoiding degenerate OpenCASCADE interior edge fillet failures.
3. **Deterministic OpenCASCADE B-Rep Engine (`core/custom_cad_engine.py`, `core/custom_cad_schemas.py`, `core/cad_engine.py`):**
   - Executes all operations safely inside `cad_execution_slot()` under bounded memory.
   - Records `is_valid`, `solid_count`, `volume_mm3`, `surface_area_mm2`, `bounding_box`, `face_count`, `edge_count`, and `requested_vs_actual` dimensional delta.
4. **CAD Feature Tools & Chatbot UI (`app/pages/feature_tools.py`, `app/pages/cad_chatbot.py`, `app/ui/state.py`, `app/main.py`):**
   - Exposes all registry primitives, modification tools, and simplified mechanical components directly in a dedicated 12th page (`CAD Feature Tools`), alongside **Undo** and **Redo** controls on `CAD Chatbot`.

---

## 2. Registered Capabilities Inventory

### A. Basic 3D Geometry (9 Primitives)
- `cube`, `box`, `cylinder`, `cone`, `sphere`, `hexagonal_prism`, `triangular_prism`, `extruded_polygon`, `revolved_profile`

### B. Holes & Cutting (10 Operations)
- `through_hole`, `blind_hole`, `counterbore_hole`, `countersink_hole`, `tapped_hole_callout` *(pilot bore cylinder + ISO thread metadata callout — helical threads are not swept)*, `circular_pocket`, `rectangular_pocket`, `slot`, `keyway`, `internal_cavity`

### C. Edge & Face Operations (4 Operations)
- `fillet` (`all`, `top`, `bottom`, `vertical`, `ends`), `face_fillet`, `chamfer`, `shell`

### D. Advanced Operations (7 Operations)
- Boolean `union`, `cut`, `intersect` (`SolidPrimitiveSpec.operation`), `linear_hole_pattern`, `circular_hole_pattern`, `mirror`, `loft`, `sweep`, `rib`, `groove`

### E. Mechanical Components — Explicitly Non-Certified Simplified Geometry (11 Parts)
- `nut`, `bolt`, `washer`, `bush`, `spacer`, `bearing_simplified`, `pulley`, `gear_simplified` *(simplified trapezoidal tooth profile — NOT true DIN/AGMA involute mesh)*, `coupling`, `housing`, `enclosure`
- **Honest Engineering Disclosure:** Simplified components generate accurate envelope solids for packaging, visualization, and 3D printing concepts only; helical screw threads, involute gear profiles, bearing load ratings, and H7/g6 tolerance specs are explicitly excluded and labeled.

---

## 3. Preserved Legacy & Cloud Capabilities
- All 6 predefined Text-to-CAD templates (`Shaft`, `Stepped Shaft`, `Rectangular Plate`, `Mounting Plate`, `Circular Flange`, `L-Bracket`).
- Both 2D-to-3D Converter modes (`DXF`, `PNG`, `JPG`, `PDF`).
- All 6 verified exports (`STEP`, `STL`, `DXF`, `PDF`, `PNG`, `ZIP`).
- Supabase Auth/RLS & local SQLite fallback (no existing database records modified).
