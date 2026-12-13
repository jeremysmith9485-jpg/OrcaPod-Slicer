"""Watched /data/inbox scanner for importing .stl and .3mf files into Projects."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Project
from app.slicer.geometry import inspect_model_geometry
from app.slicer.runner import normalize_category_path, safe_slug

SUPPORTED_EXTENSIONS = {".stl", ".3mf"}


def create_project_from_file(
    db: Session,
    settings: Settings,
    temp_or_source_path: Path,
    original_filename: str,
    project_name: str | None = None,
    origin_source: str = "upload",
    category: str | None = None,
) -> Project:
    """Inspect geometry, store model in vault sources, and persist a Project record."""
    suffix = Path(original_filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported model format '{suffix}'. Upload .stl or .3mf.")

    geometry = inspect_model_geometry(temp_or_source_path)

    settings.sources_dir.mkdir(parents=True, exist_ok=True)
    stem = safe_slug(Path(original_filename).stem)
    stored_filename = f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
    dest_path = settings.sources_dir / stored_filename
    shutil.copy2(temp_or_source_path, dest_path)

    resolved_name = (project_name or Path(original_filename).stem).strip() or original_filename
    project = Project(
        name=resolved_name[:160],
        source_filename=original_filename[:255],
        source_path=str(dest_path),
        bbox_x=geometry.bbox_x,
        bbox_y=geometry.bbox_y,
        bbox_z=geometry.bbox_z,
        bounding_circle_diameter=geometry.bounding_circle_diameter,
        triangle_count=geometry.triangle_count,
        file_size_bytes=dest_path.stat().st_size,
        origin_source=origin_source,
        category=normalize_category_path(category),
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def scan_inbox_directory(db: Session, settings: Settings) -> tuple[list[Project], list[str]]:
    """Import any .stl or .3mf files dropped into settings.inbox_dir."""
    settings.ensure_directories()
    imported: list[Project] = []
    errors: list[str] = []

    candidates = sorted(
        p
        for p in settings.inbox_dir.iterdir()
        if p.is_file()
        and not p.name.startswith(".")
        and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )

    for candidate in candidates:
        try:
            project = create_project_from_file(
                db=db,
                settings=settings,
                temp_or_source_path=candidate,
                original_filename=candidate.name,
                origin_source="inbox",
            )
            candidate.unlink(missing_ok=True)
            imported.append(project)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{candidate.name}: {exc}")

    return imported, errors
