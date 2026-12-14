# CADGEN AI — Conversational AI CAD Chatbot Implementation Report

**Project:** CADGEN AI — *Transform Natural Language into Intelligent 3D CAD Designs*  
**Feature:** **CADGEN AI Chatbot — Real-Time Conversational CAD Design Assistant**

---

## 1. Root Cause of Previous AI-to-CAD Limitation

Inspecting the pre-existing `core/llm_parser.py`, `core/schemas.py`, and `app/pages/text_to_cad.py` identified four root causes:
1. **Single-Turn Stateless Parsing:** `parse_natural_language()` parsed each prompt in isolation with zero memory of prior messages, active CAD specifications, or pending missing-dimension clarifications.
2. **Rigid 6-Template Schema:** `_GeminiParamPayload` and `TemplateType` rejected anything outside the six fixed parametric parts (`shaft`, `stepped_shaft`, `rectangular_plate`, `mounting_plate`, `circular_flange`, `l_bracket`), blocking custom primitive combinations (e.g., box base + vertical cylinder) or extra features (e.g., adding a central circular cutout onto a 4-hole mounting plate).
3. **No Intent Routing:** Questions such as `"Explain the current model"` could not be distinguished from new CAD generation prompts.
4. **No Conversational State Persistence:** Conversations, undo revision stacks, and partial clarification drafts had no per-user persisted state.

---

## 2. Architecture

Added a layered conversational architecture strictly separated from geometry execution and preserving every existing feature (Text-to-CAD 6 templates, 2D-to-3D Converter, Engineering Drawings, Design Rule Checker, Export Centre, Supabase Auth/RLS, SQLite fallback):

1. **Custom Compositional CAD DSL & Builder** ([core/custom_cad_schemas.py](file:///d:/HUMANOVA-%20CAD/core/custom_cad_schemas.py), [core/custom_cad_engine.py](file:///d:/HUMANOVA-%20CAD/core/custom_cad_engine.py)): Validates and synthesizes multi-primitive solids + features deterministically without ever executing AI-generated Python code.
2. **Conversation State & User-Isolated Repository** ([core/chatbot_schemas.py](file:///d:/HUMANOVA-%20CAD/core/chatbot_schemas.py), [core/chatbot_storage.py](file:///d:/HUMANOVA-%20CAD/core/chatbot_storage.py)): Tracks `conversation_id`, `user_id`, bounded `messages` (`MAX_CONVERSATION_MESSAGES=40`), `current_spec`, `revision_stack`, `pending_clarifications`, `last_valid_model`, and `generation_status`.
3. **Conversational AI Agent** ([core/chatbot_agent.py](file:///d:/HUMANOVA-%20CAD/core/chatbot_agent.py)): Routes intents (`new_design`, `modify_design`, `question`, `clarify_answer`, `regenerate`, `revert`, `unsupported`), executes Gemini strict JSON extraction + streaming explanation (`google-genai`), and provides deterministic multi-turn offline fallback.
4. **Streamlit Conversational Workspace** ([app/pages/cad_chatbot.py](file:///d:/HUMANOVA-%20CAD/app/pages/cad_chatbot.py)): Adds `"CAD Chatbot"` sidebar navigation with conversation history switcher, Quick-Start buttons for all 6 predefined templates, Undo Revision, confirmation-gated Clear Chat, interactive 3D Plotly viewer, live specs/revisions tabs, and 6-format export downloads.

---

## 3. Files Created & Modified

### Created
- [core/custom_cad_schemas.py](file:///d:/HUMANOVA-%20CAD/core/custom_cad_schemas.py)
- [core/custom_cad_engine.py](file:///d:/HUMANOVA-%20CAD/core/custom_cad_engine.py)
- [core/chatbot_schemas.py](file:///d:/HUMANOVA-%20CAD/core/chatbot_schemas.py)
- [core/chatbot_storage.py](file:///d:/HUMANOVA-%20CAD/core/chatbot_storage.py)
- [core/chatbot_agent.py](file:///d:/HUMANOVA-%20CAD/core/chatbot_agent.py)
- [app/pages/cad_chatbot.py](file:///d:/HUMANOVA-%20CAD/app/pages/cad_chatbot.py)
- [supabase/migrations/002_chat_conversations.sql](file:///d:/HUMANOVA-%20CAD/supabase/migrations/002_chat_conversations.sql)
- [tests/test_chatbot.py](file:///d:/HUMANOVA-%20CAD/tests/test_chatbot.py)
- [AI_CAD_CHATBOT_IMPLEMENTATION_REPORT.md](file:///d:/HUMANOVA-%20CAD/AI_CAD_CHATBOT_IMPLEMENTATION_REPORT.md)

### Modified
- [core/schemas.py](file:///d:/HUMANOVA-%20CAD/core/schemas.py) (`TemplateType.CUSTOM_CAD`), [core/templates.py](file:///d:/HUMANOVA-%20CAD/core/templates.py), [core/validators.py](file:///d:/HUMANOVA-%20CAD/core/validators.py), [core/cad_engine.py](file:///d:/HUMANOVA-%20CAD/core/cad_engine.py), [core/rules.py](file:///d:/HUMANOVA-%20CAD/core/rules.py), [core/drawing.py](file:///d:/HUMANOVA-%20CAD/core/drawing.py)
- [app/ui/state.py](file:///d:/HUMANOVA-%20CAD/app/ui/state.py), [app/main.py](file:///d:/HUMANOVA-%20CAD/app/main.py), [tests/test_ui_auth_portal.py](file:///d:/HUMANOVA-%20CAD/tests/test_ui_auth_portal.py)

---

## 4. Gemini Integration & Real-Time Behaviour

- **Structured Extraction:** `_try_gemini_chat()` sends active design state + recent 8 turns and validates responses against `_GeminiChatActionPayload` with `GEMINI_RATE_LIMITER` (`30 req / 60s`), `HttpOptions(timeout=10000)`, zero AI code execution, and automatic deterministic fallback on API outage or invalid JSON.
- **Real-Time UX & Streaming:**
  - User messages append immediately upon Send (never regenerating on keystrokes).
  - Separates requirement extraction and CadQuery geometry stages visually.
  - Exposes `stream_explanation_with_gemini()` using `client.models.generate_content_stream(...)` into `st.write_stream(...)` for pure question/explanation turns when Gemini is configured (falling back deterministically when offline without faking streaming).
  - Pure questions (`"Explain the current model"`) never trigger CAD regeneration (`should_regenerate=False`).
  - Failed regenerations or invalid dimensions preserve `last_valid_model` intact and offer one-click retry.

---

## 5. Conversation State & Persistence

- **Cloud Mode (`SupabaseConversationStorage`):** Enforces `AuthUser` session, targets `public.chat_conversations` (`supabase/migrations/002_chat_conversations.sql`) with strict `(select auth.uid()) = user_id` RLS, and gracefully stores state into existing RLS-protected `public.generation_history` (`parser_used="cadgen_chatbot_state"`) when `chat_conversations` has not yet been manually executed in Supabase SQL Editor.
- **Offline Fallback (`SQLiteConversationStorage`):** Stores user-scoped conversations in `chat_conversations(user_id, conversation_id)` inside SQLite without modifying existing `projects`/`revisions` records.

---

## 6. Supported CAD Operations & Primitives

- **Primitives (`union` / `cut`):** `box`, `cylinder`, `cone`, `sphere`, `extruded_polygon`, `circular_profile`.
- **Features:** `through_hole`, `blind_hole`, `slot`, `pocket`, `circular_cutout`, `linear_hole_pattern` (4-corner / grid / linear), `circular_hole_pattern` (PCD), `fillet`, `chamfer`.
- **Predefined Templates:** All 6 Text-to-CAD templates (`Shaft`, `Stepped Shaft`, `Rectangular Plate`, `Mounting Plate`, `Circular Flange`, `L-Bracket`) remain unchanged and are available as Quick-Start cards in chat, including automatic conversion to `CUSTOM_CAD` when adding unsupported composite features (such as a central cutout on a mounting plate).
- **Exports:** Reuses `export_all_verified` across **STEP, STL, DXF, PDF, PNG, ZIP**.

---

## 7. Actual Test Results — **48/48 PASS (0 Skipped)**

Command: `.\.venv\Scripts\pytest.exe -v -rs`  
Result: **`48 passed, 2 warnings in 67.61s`** (`FINAL_PYTEST_EXIT=0`, exit `0`)

- **Acceptance Tests 1–5 (`test_acceptance_1_to_5_plate_holes_thickness_cutout_explain`):** Plate `120×80×10` w/ 4×`Ø8` holes → thickness `15` → central `Ø30` cutout → hole dia `Ø10` (existing 4 updated, no duplicates) → cutout removed → `"Explain the current model"` (`regenerated=False`, `should_regenerate=False`). **PASS**
- **Acceptance Test 6 (`test_acceptance_6_custom_support_clarification_and_union`):** Missing dims requested → supplied `100×80×15` + `Ø40×70` → valid combined B-Rep (`vol=207,964.6 mm³`). **PASS**
- **Multi-turn Shaft Example (`test_shaft_stepped_chamfer_and_undo_conversation`):** Shaft `30×150` → stepped `110/40` → chamfer `2 mm` → Undo to Rev 02. **PASS**
- **Custom Primitives + All 6 Exports + Preservation (`test_custom_geometry_primitives_patterns_and_failure_preservation`):** Cone, sphere, box, circular pattern, blind hole, slot, pocket, fillet, STEP/STL/DXF/PDF/PNG/ZIP verified, negative dimension preserves `last_valid_model`. **PASS**
- **Mocked Gemini & Failure Fallback + Isolation + UI AppTest:** **PASS**
- **Separate Live Gemini Integration Tests:** `test_live_gemini_chatbot_integration` and `test_live_gemini_strict_no_guess_when_key_present` both **PASSED** against live configured `GEMINI_API_KEY`.
- **Regressions:** All 6 Text-to-CAD templates + all 2D-to-3D tests (`test_2d_to_3d.py`) **PASSED**.

---

## 8. Container & Performance Measurements (`cadgen-ai:prod` under 512 MB RAM)

- Cached Docker rebuild: **`9.5 s`**, `DOCKER_BUILD_EXIT=0`.
- Inside `docker run --rm --memory=512m --memory-swap=512m cadgen-ai:prod`:
  - Full 5-turn plate modification workflow + multi-turn box+cylinder support union + 6-format export ZIP: **`1.46 s`** total (`plate_vol=128,684.7 mm³`, `support_vol=207,964.6 mm³`, `zip=183,995 bytes`, `DOCKER_CHAT_RUN_EXIT=0`).
  - Kernel cgroup memory: **`anon=275.5 MiB`**, `oom=0`, `oom_kill=0`.
  - Live Streamlit container (`PORT=10000`): `/_stcore/health` → **`200 ok`**.

---

## 9. Remaining Limitations

1. **Multi-primitive Complex Assemblies:** Deterministic offline builder merges cylinders/boxes cleanly on common axes/top-faces; complex multi-plane rotated linkages or organic NURBS/gear teeth require explicit template expansion or return an honest `unsupported` explanation.
2. **Dedicated Cloud Table Optional:** Live Supabase works immediately via RLS-scoped `generation_history`; applying [supabase/migrations/002_chat_conversations.sql](file:///d:/HUMANOVA-%20CAD/supabase/migrations/002_chat_conversations.sql) in Supabase SQL Editor enables the dedicated `chat_conversations` table for faster querying.
3. **Render Free 512 MB Ceiling:** Heavy concurrent exports still share `cad_execution_slot()` serialization (`1` CAD job at a time) inside the 512 MB container.
