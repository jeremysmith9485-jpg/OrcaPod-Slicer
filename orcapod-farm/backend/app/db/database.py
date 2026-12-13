"""SQLAlchemy engine, session factory, and initialization helpers."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Shared SQLAlchemy 2.0 declarative base."""


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLite-friendly SQLAlchemy engine with FK and WAL pragmas."""
    is_sqlite = database_url.startswith("sqlite")
    connect_args: dict[str, Any] = {"check_same_thread": False} if is_sqlite else {}

    engine = create_engine(database_url, connect_args=connect_args, future=True)

    if is_sqlite:
        is_memory = ":memory:" in database_url

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            if not is_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a configured sessionmaker bound to the provided engine."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


_SQLITE_MIGRATIONS: dict[str, dict[str, str]] = {
    "projects": {
        "triangle_count": "INTEGER",
        "file_size_bytes": "INTEGER",
        "origin_source": "VARCHAR(24) NOT NULL DEFAULT 'upload'",
        "category": "VARCHAR(160)",
    },
    "slice_batches": {
        "filament_id": "INTEGER REFERENCES filaments(id) ON DELETE SET NULL",
        "color_count": "INTEGER NOT NULL DEFAULT 1",
        "selected_printer_ids_json": "TEXT",
        "category": "VARCHAR(160)",
        "error_message": "TEXT",
        "completed_at": "DATETIME",
    },
    "sliced_artifacts": {
        "artifact_filename": "VARCHAR(255) NOT NULL DEFAULT ''",
        "file_size_bytes": "INTEGER",
        "status": "VARCHAR(24) NOT NULL DEFAULT 'queued'",
        "error_message": "TEXT",
        "slice_duration_ms": "INTEGER",
    },
}


def _ensure_sqlite_columns(engine: Engine) -> None:
    """Add any Milestone 2+ columns to existing SQLite tables idempotently."""
    if not engine.url.drivername.startswith("sqlite"):
        return

    with engine.begin() as conn:
        for table_name, columns in _SQLITE_MIGRATIONS.items():
            rows = conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            if not rows:
                continue
            existing = {row[1] for row in rows}
            for col_name, col_def in columns.items():
                if col_name not in existing:
                    conn.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")
                    )


def init_db(engine: Engine) -> None:
    """Create all declared tables if they do not already exist."""
    from app.db import models as _models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns(engine)


def get_db() -> Generator[Session, None, None]:
    """Default dependency placeholder; overridden by create_app()."""
    raise RuntimeError("Database dependency is not configured.")
