# CADGEN AI — Automated Test Report

## 1. Local Pytest Suite (`.\.venv\Scripts\pytest.exe -v -rs`)
- **Total Collected:** 58 test cases across 8 test modules:
  - `tests/test_2d_to_3d.py` (8 passed)
  - `tests/test_accuracy_and_features.py` (3 passed — includes 120-case Text-to-CAD benchmark)
  - `tests/test_auth_and_isolation.py` (4 passed)
  - `tests/test_cadgen.py` (16 passed, 1 skipped)
  - `tests/test_chatbot.py` (7 passed, 1 skipped)
  - `tests/test_edge_cases_and_reliability.py` (5 passed)
  - `tests/test_feature_engine_and_registry.py` (9 passed, 1 skipped)
  - `tests/test_ui_apptest.py` (1 passed)
  - `tests/test_ui_auth_portal.py` (2 passed — updated for 12-page navigation with `CAD Feature Tools`)
- **Result Summary:** **55 passed, 0 failed, 3 skipped** (`66.74s`).
- **Reason for 3 Skips:** External live Gemini API returned transient `503 UNAVAILABLE` ("model is currently experiencing high demand") during the live integration calls. Each of those tests verified safe deterministic offline fallback execution cleanly rather than failing or fabricating API output.

---

## 2. Highlighted End-to-End & Regression Verifications Passed
- **All 22 Registry Primitives & Components (`test_all_registered_primitives_and_mechanical_components_generate_valid_solids`):** `is_valid=True`, `volume_mm3 > 0`, `face_count > 0`, `edge_count > 0`.
- **All 19 Registry Feature Ops (`test_all_registered_hole_edge_and_advanced_features_execute_reliably`):** Through-holes, blind holes, counterbores, countersinks, tapped callouts, circular/rectangular pockets, slots, keyways, internal cavities, linear/circular patterns, mirror, rib, groove, shell, fillet, face fillet, chamfer.
- **Exact 5-Step Conversational Sequence + Undo/Redo (`test_conversational_5_step_cad_sequence_plus_undo_redo_and_list_features`):**
  1. `Create a 30 mm cube.` -> `30×30×30 mm`, `27,000.0 mm³`
  2. `Apply a 3 mm fillet to all edges.` -> `26,340.85 mm³`
  3. `Add a 5 mm central through-hole.` -> `25,751.80 mm³`
  4. `Add a 10 x 5 mm rectangular pocket on the top face.` -> `25,630.34 mm³`
  5. `Change the cube height to 40 mm.` -> `30×30×40 mm`, `34,356.73 mm³` (compatible features preserved)
  6. `list features` -> answered without triggering CAD regeneration
  7. `undo_revision` -> restored `30 mm` height; `redo_revision` -> restored `40 mm` height
- **UI AppTest (`test_ui_feature_tools_and_chatbot_redo_apptest`):** Navigated to `CAD Feature Tools`, generated solid via button click, applied hole feature directly, switched to `CAD Chatbot`, submitted form prompts, clicked `Undo` (`40 -> 30 mm`) and `Redo` (`30 -> 40 mm`) with zero UI exceptions.
- **All 6 Export Formats Verified (`test_compositional_part_all_6_exports_verified`):** `STEP`, `STL`, `DXF`, `PDF`, `PNG`, and `ZIP` verified non-empty and re-import validated.

---

## 3. Linux Production Docker Container Test (`cadgen-ai:prod` under `--memory=512m`)
- **Build:** `docker build -t cadgen-ai:prod .` succeeded in `13s`.
- **In-Container Feature Benchmarks & 6-Format Export:** `106/106` passed, verified ZIP (`383,911 bytes`), `exit=0`.
- **In-Container Streamlit Health under 512 MB Limit:** `HEALTH=200`, `BODY=ok`, `MEM=79.6MiB / 512MiB`, `OOM=false`.
