# CADGEN AI — 2D Drawing to 3D CAD Converter Implementation Report

**Project:** CADGEN AI  
**Status:** Verified Locally (`39/39` Pytest) & Verified Inside Linux Production Container (`cadgen-ai:prod`)

---

## 1. Architecture Changes

Added a modular 2D-to-3D pipeline cleanly separated across analysis, intermediate schemas, multi-view interpretation, deterministic CadQuery B-Rep synthesis, and Streamlit UI while preserving all existing 6 Text-to-CAD templates and Supabase/SQLite authentication & storage:

1. **Structured Geometry Model (`core/sketch_schemas.py`)**: Defines `InputFileMetadata`, `ScaleCalibration`, `Entity2D`, `Profile2D`, `HoleFeature2D`, `DetectedDimension2D`, `ExtrusionParameters`, `ViewDetection2D`, and `StructuredGeometry2D`.
2. **2D Sketch Analyzer (`core/sketch_analyzer.py`)**: Extracts DXF (`ezdxf`), raster images (`cv2` headless), and PDF vector/raster sheets (`pymupdf`) with 10 MB size limit, magic-byte header validation, open-contour loop chaining & warning/rejection, island/hole containment classification, and unit/reference calibration checks.
3. **Multi-View Drawing Reconstructor (`core/multiview_reconstructor.py`)**: Clusters orthographic drawing view regions, parses PDF/DXF annotations, runs optional Gemini Vision structured JSON extraction (`GEMINI_RATE_LIMITER`, strict zero-guess rule) with deterministic cross-view fallback, and maps recognized mechanical drawings back onto CADGEN AI parametric templates (`circular_flange`, `mounting_plate`, `rectangular_plate`) or `sketch_2d`.
4. **Deterministic 3D B-Rep Builder (`core/sketch_cad_builder.py`)**: Extrudes validated closed profiles (rectangles, circles, L-profiles, polygons), cuts circular holes (through/blind) and cutouts, unions multiple disjoint closed contours, applies optional fillets/chamfers, and verifies B-Rep solid validity + positive volume.
5. **Streamlit UI (`app/pages/converter_2d_to_3d.py`)**: Added `"2D to 3D Converter"` sidebar page supporting Mode A (**Sketch to 3D**) and Mode B (**Engineering Drawing to 3D**) with upload/sample presets, side-by-side contour visualization, user dimension/profile corrections, interactive 3D preview, Supabase/SQLite saving, and verified 6-format exports.

---

## 2. Files Created & Modified

### Created
- [core/sketch_schemas.py](file:///d:/HUMANOVA-%20CAD/core/sketch_schemas.py)
- [core/sketch_analyzer.py](file:///d:/HUMANOVA-%20CAD/core/sketch_analyzer.py)
- [core/multiview_reconstructor.py](file:///d:/HUMANOVA-%20CAD/core/multiview_reconstructor.py)
- [core/sketch_cad_builder.py](file:///d:/HUMANOVA-%20CAD/core/sketch_cad_builder.py)
- [app/pages/converter_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/app/pages/converter_2d_to_3d.py)
- [tests/test_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/tests/test_2d_to_3d.py)
- [CONVERTER_2D_TO_3D_REPORT.md](file:///d:/HUMANOVA-%20CAD/CONVERTER_2D_TO_3D_REPORT.md)

### Modified
- [core/schemas.py](file:///d:/HUMANOVA-%20CAD/core/schemas.py) (`TemplateType.SKETCH_2D`)
- [core/templates.py](file:///d:/HUMANOVA-%20CAD/core/templates.py) (`SKETCH_2D` specs + `TEXT_TO_CAD_TEMPLATES` preserving the 6 Text-to-CAD templates)
- [core/validators.py](file:///d:/HUMANOVA-%20CAD/core/validators.py), [core/cad_engine.py](file:///d:/HUMANOVA-%20CAD/core/cad_engine.py), [core/rules.py](file:///d:/HUMANOVA-%20CAD/core/rules.py), [core/drawing.py](file:///d:/HUMANOVA-%20CAD/core/drawing.py)
- [app/ui/state.py](file:///d:/HUMANOVA-%20CAD/app/ui/state.py), [app/main.py](file:///d:/HUMANOVA-%20CAD/app/main.py), [app/pages/text_to_cad.py](file:///d:/HUMANOVA-%20CAD/app/pages/text_to_cad.py), [app/pages/dashboard.py](file:///d:/HUMANOVA-%20CAD/app/pages/dashboard.py)
- [requirements.txt](file:///d:/HUMANOVA-%20CAD/requirements.txt), [Dockerfile](file:///d:/HUMANOVA-%20CAD/Dockerfile) (`--default-timeout=300 --retries 10`), [tests/test_ui_auth_portal.py](file:///d:/HUMANOVA-%20CAD/tests/test_ui_auth_portal.py)

---

## 3. Dependencies Added

Pinned cleanly without heavy ML/GUI bloat (avoiding `onnxruntime` / X11 packages):
- `opencv-python-headless==5.1.0.95`
- `pymupdf==1.28.2`

---

## 4. Supported Inputs, Functionality & Limitations

### Supported Input Formats
- **Vector CAD:** `.dxf` (`LINE`, `ARC`, `CIRCLE`, `LWPOLYLINE`, `POLYLINE`, `DIMENSION`, `TEXT`, `MTEXT`, `$INSUNITS`)
- **Vector & Scanned PDF:** `.pdf` (`pymupdf` vector paths + text dimension notes + bounded-DPI raster OpenCV fallback)
- **Raster Images:** `.png`, `.jpg`, `.jpeg` (`cv2` threshold polarity handling, `RETR_CCOMP` parent/hole hierarchy, circularity & orthogonal corner classification)

### Supported 2D-to-3D Features
- Rectangular profiles, circular profiles, 6-vertex orthogonal L-profiles, general closed polygons, profiles with circular holes (through/blind) & interior cutouts, multiple closed outer profiles (union), unit scaling (`mm`, `cm`, `m`, `inch`), reference-span calibration, edge fillets, and top chamfers.
- Missing dimensions (`extrusion_depth`, uncalibrated pixel scale) and open contours are flagged and blocked from CAD generation until resolved by the user.

### Honest Reconstruction Limitations
1. **Arbitrary Multi-View Non-Template 3D Shapes:** Stage 2 reconstructs cleanly into CADGEN AI templates (`circular_flange`, `mounting_plate`, `rectangular_plate`, etc.) or `extrude + through/blind hole` solids (`sketch_2d`); complex arbitrary 3D curved lofts/sculpts from freehand perspective sketches remain unsupported.
2. **Raster Pixel Scale:** PNG/JPG/scanned PDF sketches contain no intrinsic physical unit and explicitly require a user Reference Span (mm) or `mm/px` scale before generation.
3. **Spline Fidelity in DXF:** `SPLINE` DXF entities are not currently tessellated into closed boundary wires; DXF inputs should use `LINE`, `ARC`, `CIRCLE`, `LWPOLYLINE`, or `POLYLINE`.

---

## 5. Verification Results

### A. Host Automated Pytest Suite — **39/39 PASS**
Command: `.\.venv\Scripts\pytest.exe -v`
Result: **`39 passed, 2 warnings in 60.82s`** (exit code `0`)
- All 32 existing regression tests (`test_cadgen.py`, `test_accuracy_and_features.py`, `test_auth_and_isolation.py`, `test_edge_cases_and_reliability.py`, `test_ui_apptest.py`, `test_ui_auth_portal.py`) passed.
- All 7 Stage 7 test functions in [tests/test_2d_to_3d.py](file:///d:/HUMANOVA-%20CAD/tests/test_2d_to_3d.py) covering all 18 scenarios (Rectangle, Circle, L-profile, Holes, Multiple Profiles, DXF, OpenCV Image, PyMuPDF PDF, Unit/Reference Scale Calibration, Missing Dims, Open Contours, Multi-View Reconstruction, Dimension Correction, Invalid Geometry/Security, STEP/STL/DXF/PDF/PNG/ZIP Exports, UI AppTest + SQLite/Supabase Persistence) passed.

### B. Linux Production Docker Container (`cadgen-ai:prod`) — **PASS**
- Image built cleanly: `cadgen-ai:prod` (`e24c3ce92d94`, `4.15GB`, `DOCKER_BUILD_EXIT=0`).
- Executed under `--memory=512m --memory-swap=512m`:
  - DXF Plate with 2 holes -> valid solid (`57,738.05 mm³`) + all 6 exports (`STEP=25,031`, `STL=51,484`, `DXF=125,544`, `PDF=96,068`, `PNG=79,310`, `ZIP=192,668` bytes).
  - OpenCV PNG -> calibrated 3D solid (`valid=True`, `63,164.15 mm³`).
  - PyMuPDF PDF -> calibrated 3D solid (`valid=True`, `50,000.00 mm³`).
  - Multi-View Flange DXF -> reconstructed `circular_flange` (`valid=True`, `100,303.20 mm³`).
  - **Performance & Memory:** Total Linux container test elapsed time `1.85 s`; peak `ru_maxrss` across `cv2 + pymupdf + OCP + cadquery + trimesh + matplotlib` reached `672.23 MB` (including shared `mmap` libraries while staying within the 512 MB cgroup limit without OOM kill).
  - Live Streamlit smoke container on `PORT=10000` (`512 MB` cap): `/_stcore/health -> 200 ok`, `/ -> 200`, idle RSS `70.49 MiB / 512 MiB` (`13.77%`), zero errors in `docker logs`.

### C. Remaining Issues / Notes
- **Render Free 512 MB Headroom:** Loading OpenCV + PyMuPDF + OpenCASCADE + Matplotlib simultaneously places peak `ru_maxrss` (`672.23 MB`, shared+heap) near Render Free's 512 MB RAM cap; rapid concurrent requests or very high-resolution images are bounded to `MAX_IMAGE_SIDE_PX = 2000` and `MAX_UPLOAD_BYTES = 10 MB` to protect memory, though sustained multi-user workloads benefit from Render Standard (2 GB RAM).
- **Render Redeploy:** Pushing these commits to `main` triggers Render `autoDeploy` for `https://cadgen-ai.onrender.com`.
