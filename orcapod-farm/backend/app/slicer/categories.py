"""Category library and active output-category state helpers."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import AppSetting, OutputCategory, Project, SliceBatch
from app.slicer.runner import normalize_category_path

ACTIVE_CATEGORY_KEY = "active_output_category"


def get_active_category(db: Session) -> str | None:
    """Return the active default output category used for automatic OrcaSlicer ingests."""
    row = db.get(AppSetting, ACTIVE_CATEGORY_KEY)
    if row is None:
        return None
    return normalize_category_path(row.value)


def ensure_category_saved(db: Session, category: str | None) -> str | None:
    """Persist a normalized category name in OutputCategory if not already present."""
    norm = normalize_category_path(category)
    if not norm:
        return None
    existing = db.scalar(select(OutputCategory).where(OutputCategory.name == norm))
    if existing is None:
        db.add(OutputCategory(name=norm))
        db.commit()
    return norm


def set_active_category(db: Session, category: str | None) -> str | None:
    """Set (or clear) the active default output category and save non-empty names."""
    norm = normalize_category_path(category)
    if norm:
        ensure_category_saved(db, norm)
    row = db.get(AppSetting, ACTIVE_CATEGORY_KEY)
    if row is None:
        row = AppSetting(key=ACTIVE_CATEGORY_KEY, value=norm)
        db.add(row)
    else:
        row.value = norm
    db.commit()
    return norm


def delete_saved_category(db: Session, category: str) -> None:
    """Remove a saved category from the quick-pick library without deleting files on disk."""
    norm = normalize_category_path(category)
    if not norm:
        return
    row = db.scalar(select(OutputCategory).where(OutputCategory.name == norm))
    if row is not None:
        db.delete(row)
    active_row = db.get(AppSetting, ACTIVE_CATEGORY_KEY)
    if active_row is not None and normalize_category_path(active_row.value) == norm:
        active_row.value = None
    db.commit()


def list_all_categories(db: Session, settings: Settings) -> list[str]:
    """Return a sorted list of unique category names across DB tables and output folders."""
    names: set[str] = set()

    for val in db.scalars(select(OutputCategory.name)).all():
        norm = normalize_category_path(val)
        if norm:
            names.add(norm)

    for val in db.scalars(select(Project.category).where(Project.category.is_not(None))).all():
        norm = normalize_category_path(val)
        if norm:
            names.add(norm)

    for val in db.scalars(select(SliceBatch.category).where(SliceBatch.category.is_not(None))).all():
        norm = normalize_category_path(val)
        if norm:
            names.add(norm)

    active = get_active_category(db)
    if active:
        names.add(active)

    out_root = settings.resolved_sliced_output_dir
    if out_root.is_dir():
        try:
            for model_dir in out_root.iterdir():
                if not model_dir.is_dir():
                    continue
                for cat_dir in model_dir.iterdir():
                    if not cat_dir.is_dir():
                        continue
                    norm_top = normalize_category_path(cat_dir.name)
                    if norm_top:
                        names.add(norm_top)
                    # Also discover 2nd-level nested category folders (e.g. Orders/Brackets)
                    for sub_dir in cat_dir.iterdir():
                        if sub_dir.is_dir():
                            norm_sub = normalize_category_path(f"{cat_dir.name}/{sub_dir.name}")
                            if norm_sub:
                                names.add(norm_sub)
        except OSError:
            pass

    return sorted(names, key=lambda s: s.lower())
