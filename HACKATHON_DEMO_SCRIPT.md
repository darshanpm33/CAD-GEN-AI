# CADGEN AI — 3-Minute Live Product Demo Script

**Product Tagline:** *Transform Natural Language into Intelligent 3D CAD Designs*
**Target Duration:** ~3 minutes
**Launch Command:** `.\.venv\Scripts\streamlit.exe run app/main.py`

---

## 0:00 – 0:30 | Problem Statement & Proposed Solution
- **Problem:** Mechanical engineering students and small workshops spend hours manually translating plain-English part ideas into parametric 3D CAD, 2D workshop drawings, and DFM checks—while generic AI tools often hallucinate invalid geometry or invent missing dimensions.
- **Solution (`CADGEN AI`):** An end-to-end deterministic CAD pipeline:
  **Natural Language → Strict JSON Parameters (Gemini / Offline Fallback) → Deterministic CadQuery B-Rep 3D CAD → OpenCASCADE HLR 2D Engineering Drawings → YAML Design-Rule Checks → Revision Diffing → Re-Import Verified Exports.**
- **Core Rule:** *The LLM never invents geometry or guesses missing dimensions.*

---

## 0:30 – 1:10 | Live Demo Part 1 — Missing-Dimension Clarification Gate
1. Open **AI Text-to-CAD** (`http://localhost:8501`).
2. Expand **Example Prompts (Click to Load)** and click **"Shaft + Keyway (Incomplete)"**:
   > *"Create a cylindrical shaft with 100 mm length, 20 mm diameter and a 5 mm keyway"*
3. Click **Extract Parameters**.
4. **Point out to judges:**
   - Gemini (`gemini-3.5-flash-lite`) extracts `length = 100 mm`, `diameter = 20 mm`, `keyway_width = 5 mm`.
   - It **refuses to guess** `keyway_depth`, `keyway_length`, or `keyway_offset`.
   - Missing fields are highlighted in red, the **Generate 3D CAD Model** button stays **disabled**, and an **Advisory DIN 6885-1 reference** appears (*advisory only, never auto-filled*).

---

## 1:10 – 1:50 | Live Demo Part 2 — Deterministic 3D CAD, Mass & 2D HLR Drawing
1. Fill the missing dimensions: `Keyway Depth = 3`, `Keyway Length = 40`, `Keyway Offset = 15`.
2. Click **Generate 3D CAD Model**.
3. Show the interactive **Plotly Mesh3d** solid (`Isometric / Front / Top / Right Side` camera presets), B-Rep volume (`30,836.96 mm³`), handbook-density **Estimated Mass**, and **Design-Rule badges**.
4. Switch to **Engineering Drawing**:
   - Show the 4-view sheet (**Front, Top, Right Side, Isometric**) generated via OpenCASCADE `HLRBRep_Algo`, with centerlines, `ezdxf` `DIMENSION` entities, title block, and the **3D ↔ 2D Dimension Parity = VERIFIED** table.

---

## 1:50 – 2:30 | Live Demo Part 3 — Advisory Rules & Revision Confirmation Gate
1. Switch to **Design Rule Checker**: show Green/Yellow/Red checks driven by `config/design_rules.yaml` and point out the **Engineering Disclaimer** (*passing checks never certify manufacturing readiness*).
2. Switch to **Revision Comparison**:
   - Type: `"increase length to 120 mm, keep diameter"` → click **Preview Revision Diff (Does NOT overwrite yet)**.
   - Show the parameter diff (`100 -> 120 mm`, `+20 mm`), volume delta (`+6,283.19 mm³`), and side-by-side 3D models.
   - Click **Confirm & Save Rev 02** (demonstrating that Rev 01 is preserved in SQLite).

---

## 2:30 – 3:00 | Live Demo Part 4 — Re-Import Verified Exports & Multi-Template Proof
1. Switch to **Export Centre** → click **Export & Verify All Formats (STEP / STL / DXF / PDF / PNG)**.
2. Show that every file is re-imported and audited (`CadQuery importStep`, `trimesh`, `ezdxf.audit()`, PDF/PNG headers) before download buttons and the `.ZIP` bundle unlock.
3. Briefly mention the other supported workshop templates (**Stepped Shaft**, **Circular Bolt Flange**, **Mounting Plate**, **Rectangular Plate**, **L-Bracket**) and wrap up.
