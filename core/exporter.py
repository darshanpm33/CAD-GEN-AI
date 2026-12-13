"""Validated CAD & drawing exporter (STEP, STL, DXF, PDF).

Non-negotiable rule:
- Re-import and validate EVERY exported file before marking it verified / enabling download.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import Dict

import cadquery as cq
import ezdxf
import trimesh

from core.drawing import generate_engineering_drawing
from core.schemas import (
    CADModelResult,
    DrawingResult,
    ExportBundle,
    ExportFileStatus,
)


def verify_step_file(path: Path) -> ExportFileStatus:
    if not path.exists():
        return ExportFileStatus(
            format="STEP",
            path=str(path),
            exists=False,
            file_size_bytes=0,
            verified=False,
            verification_details="File missing",
            error="STEP file does not exist.",
        )
    try:
        imported = cq.importers.importStep(str(path))
        solids = imported.solids().vals()
        if not solids:
            return ExportFileStatus(
                format="STEP",
                path=str(path),
                exists=True,
                file_size_bytes=path.stat().st_size,
                verified=False,
                verification_details="0 solids found on re-import",
                error="Re-imported STEP contains no solids.",
            )
        vol = sum(float(s.Volume()) for s in solids)
        valid = all(bool(s.isValid()) for s in solids) and vol > 0.0
        return ExportFileStatus(
            format="STEP",
            path=str(path),
            exists=True,
            file_size_bytes=path.stat().st_size,
            verified=valid,
            verification_details=f"CadQuery importStep OK: {len(solids)} solid(s), isValid={valid}, volume={vol:.2f} mm³",
            error=None if valid else "STEP solid failed validity or volume check.",
        )
    except Exception as exc:
        return ExportFileStatus(
            format="STEP",
            path=str(path),
            exists=True,
            file_size_bytes=path.stat().st_size,
            verified=False,
            verification_details="CadQuery STEP re-import failed",
            error=str(exc),
        )


def verify_stl_file(path: Path) -> ExportFileStatus:
    if not path.exists():
        return ExportFileStatus(
            format="STL",
            path=str(path),
            exists=False,
            file_size_bytes=0,
            verified=False,
            verification_details="File missing",
            error="STL file does not exist.",
        )
    try:
        mesh = trimesh.load(str(path), force="mesh")
        if isinstance(mesh, trimesh.Scene):
            mesh = mesh.dump(concatenate=True)
        faces = len(mesh.faces)
        verts = len(mesh.vertices)
        vol = float(abs(mesh.volume)) if faces > 0 else 0.0
        ok = faces > 0 and verts > 0 and vol > 0.0
        return ExportFileStatus(
            format="STL",
            path=str(path),
            exists=True,
            file_size_bytes=path.stat().st_size,
            verified=ok,
            verification_details=f"trimesh load OK: {verts} vertices, {faces} faces, watertight={mesh.is_watertight}, volume={vol:.2f} mm³",
            error=None if ok else "STL mesh is empty or zero-volume.",
        )
    except Exception as exc:
        return ExportFileStatus(
            format="STL",
            path=str(path),
            exists=True,
            file_size_bytes=path.stat().st_size,
            verified=False,
            verification_details="trimesh STL re-import failed",
            error=str(exc),
        )


def verify_dxf_file(path: Path) -> ExportFileStatus:
    if not path.exists():
        return ExportFileStatus(
            format="DXF",
            path=str(path),
            exists=False,
            file_size_bytes=0,
            verified=False,
            verification_details="File missing",
            error="DXF file does not exist.",
        )
    try:
        doc = ezdxf.readfile(str(path))
        auditor = doc.audit()
        msp = doc.modelspace()
        entity_count = len(msp)
        dim_count = len([e for e in msp if e.dxftype() == "DIMENSION"])
        ok = len(auditor.errors) == 0 and entity_count > 0
        return ExportFileStatus(
            format="DXF",
            path=str(path),
            exists=True,
            file_size_bytes=path.stat().st_size,
            verified=ok,
            verification_details=f"ezdxf read+audit OK: {len(auditor.errors)} audit errors, {entity_count} entities ({dim_count} DIMENSION)",
            error=None if ok else f"DXF audit reported {len(auditor.errors)} error(s).",
        )
    except Exception as exc:
        return ExportFileStatus(
            format="DXF",
            path=str(path),
            exists=True,
            file_size_bytes=path.stat().st_size,
            verified=False,
            verification_details="ezdxf DXF read/audit failed",
            error=str(exc),
        )


def verify_pdf_file(path: Path) -> ExportFileStatus:
    if not path.exists():
        return ExportFileStatus(
            format="PDF",
            path=str(path),
            exists=False,
            file_size_bytes=0,
            verified=False,
            verification_details="File missing",
            error="PDF file does not exist.",
        )
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            header = f.read(5)
        ok = header == b"%PDF-" and size > 500
        return ExportFileStatus(
            format="PDF",
            path=str(path),
            exists=True,
            file_size_bytes=size,
            verified=ok,
            verification_details=f"PDF header OK ({size} bytes)",
            error=None if ok else "Invalid or empty PDF file.",
        )
    except Exception as exc:
        return ExportFileStatus(
            format="PDF",
            path=str(path),
            exists=True,
            file_size_bytes=path.stat().st_size,
            verified=False,
            verification_details="PDF validation failed",
            error=str(exc),
        )


def verify_png_file(path: Path) -> ExportFileStatus:
    if not path.exists():
        return ExportFileStatus(
            format="PNG",
            path=str(path),
            exists=False,
            file_size_bytes=0,
            verified=False,
            verification_details="File missing",
            error="PNG file does not exist.",
        )
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            sig = f.read(8)
        ok = sig == b"\x89PNG\r\n\x1a\n" and size > 1000
        dims_note = ""
        if ok:
            from PIL import Image

            with Image.open(path) as img:
                w, h = img.size
                img.verify()
                dims_note = f", {w}×{h} px"
        return ExportFileStatus(
            format="PNG",
            path=str(path),
            exists=True,
            file_size_bytes=size,
            verified=ok,
            verification_details=f"PNG signature & image OK ({size:,} bytes{dims_note})",
            error=None if ok else "Invalid or empty PNG file.",
        )
    except Exception as exc:
        return ExportFileStatus(
            format="PNG",
            path=str(path),
            exists=True,
            file_size_bytes=path.stat().st_size,
            verified=False,
            verification_details="PNG validation failed",
            error=str(exc),
        )


def export_all_verified(
    wp: cq.Workplane,
    model: CADModelResult,
    export_dir: Path,
    revision_number: int = 1,
    drawing_result: DrawingResult | None = None,
) -> tuple[ExportBundle, DrawingResult]:
    """Export STEP, STL, DXF, PDF, PNG and re-import/validate every file."""
    export_dir = Path(export_dir)
    export_dir.mkdir(parents=True, exist_ok=True)

    safe_name = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in model.part_name).strip("_") or "part"
    stem = f"{safe_name}_rev{revision_number:02d}"

    step_path = export_dir / f"{stem}.step"
    stl_path = export_dir / f"{stem}.stl"

    cq.exporters.export(wp, str(step_path), exportType="STEP")
    cq.exporters.export(wp, str(stl_path), exportType="STL", tolerance=0.05, angularTolerance=0.1)

    if drawing_result is None:
        drawing_result = generate_engineering_drawing(
            wp=wp,
            model=model,
            output_dir=export_dir,
            revision_number=revision_number,
            file_stem=f"{stem}_drawing",
        )
    else:
        # Ensure drawing files exist in export_dir under expected stem if generated elsewhere
        dxf_target = export_dir / f"{stem}_drawing.dxf"
        pdf_target = export_dir / f"{stem}_drawing.pdf"
        png_target = export_dir / f"{stem}_drawing.png"
        if Path(drawing_result.dxf_path).resolve() != dxf_target.resolve():
            shutil.copy2(drawing_result.dxf_path, dxf_target)
        if Path(drawing_result.pdf_path).resolve() != pdf_target.resolve():
            shutil.copy2(drawing_result.pdf_path, pdf_target)
        if Path(drawing_result.png_path).resolve() != png_target.resolve():
            shutil.copy2(drawing_result.png_path, png_target)

    dxf_path = export_dir / f"{stem}_drawing.dxf"
    pdf_path = export_dir / f"{stem}_drawing.pdf"
    png_path = export_dir / f"{stem}_drawing.png"

    files: Dict[str, ExportFileStatus] = {
        "STEP": verify_step_file(step_path),
        "STL": verify_stl_file(stl_path),
        "DXF": verify_dxf_file(dxf_path),
        "PDF": verify_pdf_file(pdf_path),
        "PNG": verify_png_file(png_path),
    }
    all_verified = all(status.verified for status in files.values())

    zip_path = export_dir / f"{stem}_verified_bundle.zip"
    zip_size = 0
    verified_paths = [Path(st.path) for st in files.values() if st.verified and Path(st.path).exists()]
    if verified_paths:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in verified_paths:
                zf.write(p, arcname=p.name)
        zip_size = zip_path.stat().st_size

    return (
        ExportBundle(
            export_dir=str(export_dir),
            files=files,
            all_verified=all_verified,
            zip_path=str(zip_path) if verified_paths else None,
            zip_size_bytes=zip_size,
        ),
        drawing_result,
    )
