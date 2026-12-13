# CADGEN AI — Presentation Content (Slide Deck Outline)

## Slide 1 — Title
- **CADGEN AI** — *Transform Natural Language into Intelligent 3D CAD Designs*
- **Category:** Deterministic AI Parametric CAD & Engineering Automation
- **Target Users:** Mechanical engineering students & small fabrication workshops

## Slide 2 — The Problem
- Turning a verbal/text part idea into machinable CAD + 2D drawings takes tedious manual setup in desktop CAD tools.
- Conversely, asking general-purpose LLMs to write raw CAD scripts or guess missing dimensions produces broken solids, hallucinated geometry, and unsafe workshop parts.

## Slide 3 — Our Solution & Non-Negotiable Architecture
- **AI extracts JSON parameters only — never geometry.**
- **Deterministic CadQuery / OpenCASCADE** generates every solid.
- **Missing-dimension gate** stops and asks before generating (e.g., a `"5 mm keyway"` requires depth, length, and offset).
- **3D-derived 2D HLR drawings** + **re-import audited exports**.

## Slide 4 — How Gemini Works Safely
- Uses Gemini (`gemini-3.5-flash-lite`) with strict Pydantic `response_schema` (`temperature=0.0`).
- System prompt enforces `null` for unstated dimensions and converts `cm`/`m` to `mm`.
- Automatic fallback to a deterministic offline regex/rule parser ensures live demos never stall on network or API hiccups.

## Slide 5 — CAD Generation & Engineering Validation
- **6 Workshop Templates:** Shaft, Stepped Shaft, Rectangular Plate, Mounting Plate, Circular Bolt Flange, L-Bracket.
- **Verified Geometric Telemetry:** `isValid()`, B-Rep volume, surface area, bounding box, center of mass, STL mesh face count.
- **Estimated Mass:** Computed from B-Rep volume and handbook material densities.
- **Advisory Checks:** YAML-driven Green/Yellow/Red rules (thin wall, hole-to-edge margin, standard metric drill sizes, keyway proportions) + DIN 6885-1 reference hints + explicit non-certification disclaimer.

## Slide 6 — 2D Drawings, Revisions & Verified Exports
- **2D Drawings:** OpenCASCADE `HLRBRep_Algo` Front/Top/Side/Isometric projections, centerlines, real `ezdxf` `DIMENSION` entities, title block, and automated 3D↔2D dimension parity check.
- **Revisions:** Natural-language change requests (`"increase length to 120 mm, keep diameter"`) stage side-by-side parameter/volume/3D diffs and require explicit user confirmation.
- **Exports:** STEP, STL, DXF, PDF, PNG, and `.ZIP` bundle—each re-imported and audited before download unlocks.

## Slide 7 — Innovation, Practical Impact & Future Scope
- **Innovation:** Bridges conversational AI and deterministic B-Rep engineering rigor without hallucinated geometry.
- **Impact:** Helps students learn engineering standards (DIN 6885, drill tables, edge margins) and helps small shops go from quote/sketch to verified STEP+DXF+PDF in under 60 seconds.
- **Future Scope:** Threaded fasteners, assembly mates, section/detail drawing views, CNC toolpath cost estimation, and cloud team workspaces.
