# CADGEN AI — Known Limitations (Honest Engineering Scope)

1. **Parametric Template Boundary:**
   - Supports 6 parametric part templates (`shaft`, `stepped_shaft`, `rectangular_plate`, `mounting_plate`, `circular_flange`, `l_bracket`).
   - Multi-part assemblies, helical screw threads, involute gear teeth, sheet-metal K-factor bends, and arbitrary freeform lofts/sweeps are **not** supported.
2. **Advisory Checks vs. Engineering Certification:**
   - Passing Green design-rule checks in `config/design_rules.yaml` **never** means a part is manufacturing-ready or flight/load-certified.
   - CADGEN AI does **not** perform Finite Element Analysis (FEA), fatigue life, thermal expansion, GD&T tolerance stack-up, or material yield verification.
3. **Material Mass Estimates:**
   - Mass is computed deterministically from `B-Rep Volume × Nominal Handbook Density`. Actual fabricated mass depends on alloy batch tolerances, surface coatings, and machining allowances.
4. **2D Engineering Drawing Scope:**
   - Generates Front, Top, Right Side, and Isometric OpenCASCADE HLR projections with primary overall and feature `DIMENSION` entities, centerlines, notes, and title block.
   - Cross-sectional views, detail views, weld symbols, surface-roughness callouts, and GD&T datum feature control frames are out of scope.
5. **Natural-Language Parser Boundaries:**
   - When `GEMINI_API_KEY` is active, extraction uses Gemini (`gemini-3.5-flash-lite`) with strict JSON schema output.
   - When offline or if Gemini fails, the deterministic regex parser handles standard mechanical phrasing and `mm`/`cm`/`m` units; highly colloquial or ambiguous phrasing may require manual edits in the editable parameter table.
6. **Single-User Local Persistence:**
   - Projects and revisions are stored locally in SQLite (`data/cadgen.db`) and `exports/`. Multi-tenant authentication and cloud object storage are not implemented.
