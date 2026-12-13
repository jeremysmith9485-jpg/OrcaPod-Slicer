"""SQLAlchemy ORM models for OrcaPod fleet, filament matrix, slicing, and staging."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class PrinterProfile(Base):
    """Hardware capability template for a printer model (e.g., Bambu H2S, FLSUN V400 Max)."""

    __tablename__ = "printer_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    manufacturer: Mapped[str] = mapped_column(String(80), nullable=False)
    default_adapter_type: Mapped[str] = mapped_column(String(40), nullable=False)
    bed_shape: Mapped[str] = mapped_column(String(20), nullable=False, default="rectangular")
    bed_x: Mapped[float] = mapped_column(Float, nullable=False)
    bed_y: Mapped[float] = mapped_column(Float, nullable=False)
    bed_z: Mapped[float] = mapped_column(Float, nullable=False)
    bed_diameter: Mapped[float | None] = mapped_column(Float, nullable=True)
    enclosed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    heated_chamber: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_nozzle_temp: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    max_bed_temp: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    max_chamber_temp: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    default_nozzle_diameter: Mapped[float] = mapped_column(Float, nullable=False, default=0.4)
    default_slot_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    default_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_format: Mapped[str] = mapped_column(String(20), nullable=False, default=".gcode")
    orca_machine_json_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    printers: Mapped[list[Printer]] = relationship("Printer", back_populates="profile")


class Printer(Base):
    """Physical printer in the shop farm."""

    __tablename__ = "printers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    profile_id: Mapped[int] = mapped_column(ForeignKey("printer_profiles.id"), nullable=False, index=True)
    nozzle_diameter: Mapped[float] = mapped_column(Float, nullable=False, default=0.4)
    hardened_nozzle: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    adapter_type: Mapped[str] = mapped_column(String(40), nullable=False)
    host_ip: Mapped[str | None] = mapped_column(String(120), nullable=True)
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    credentials_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    camera_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    slot_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    bed_clear: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="idle")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_state_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    profile: Mapped[PrinterProfile] = relationship("PrinterProfile", back_populates="printers")
    slots: Mapped[list[PrinterSlot]] = relationship(
        "PrinterSlot",
        back_populates="printer",
        order_by="PrinterSlot.slot_index",
        cascade="all, delete-orphan",
    )
    files: Mapped[list[PrinterFile]] = relationship(
        "PrinterFile",
        back_populates="printer",
        cascade="all, delete-orphan",
    )


class Filament(Base):
    """Catalog entry describing a filament material, brand, color, and print requirements."""

    __tablename__ = "filaments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    material: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    brand: Mapped[str] = mapped_column(String(80), nullable=False)
    color_name: Mapped[str] = mapped_column(String(80), nullable=False)
    color_hex: Mapped[str] = mapped_column(String(16), nullable=False, default="#38BDF8")
    diameter_mm: Mapped[float] = mapped_column(Float, nullable=False, default=1.75)
    requires_enclosure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_heated_chamber: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_hardened_nozzle: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    min_nozzle_temp: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    min_bed_temp: Mapped[int] = mapped_column(Integer, nullable=False, default=55)
    density_g_cm3: Mapped[float] = mapped_column(Float, nullable=False, default=1.24)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    spools: Mapped[list[Spool]] = relationship("Spool", back_populates="filament")


class FilamentProfileMap(Base):
    """Maps a filament to a printer-profile-specific calibrated OrcaSlicer filament JSON."""

    __tablename__ = "filament_profile_map"
    __table_args__ = (
        UniqueConstraint("filament_id", "printer_profile_id", name="uq_filament_printer_profile"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filament_id: Mapped[int] = mapped_column(ForeignKey("filaments.id", ondelete="CASCADE"), nullable=False)
    printer_profile_id: Mapped[int] = mapped_column(
        ForeignKey("printer_profiles.id", ondelete="CASCADE"), nullable=False
    )
    orca_filament_json_path: Mapped[str] = mapped_column(String(255), nullable=False)


class Spool(Base):
    """Physical spool tracked in inventory (either on the shelf or loaded into one printer slot)."""

    __tablename__ = "spools"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filament_id: Mapped[int] = mapped_column(ForeignKey("filaments.id"), nullable=False, index=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    initial_grams: Mapped[float] = mapped_column(Float, nullable=False, default=1000.0)
    remaining_grams: Mapped[float] = mapped_column(Float, nullable=False, default=1000.0)
    rfid_uid: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="shelf", index=True)
    location_note: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    filament: Mapped[Filament] = relationship("Filament", back_populates="spools")
    slot: Mapped[PrinterSlot | None] = relationship("PrinterSlot", back_populates="spool", uselist=False)


class PrinterSlot(Base):
    """One filament feed slot on a printer (single spool, AMS tray, CANVAS slot, or dual extruder)."""

    __tablename__ = "printer_slots"
    __table_args__ = (
        UniqueConstraint("printer_id", "slot_index", name="uq_printer_slot_index"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    printer_id: Mapped[int] = mapped_column(
        ForeignKey("printers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    slot_label: Mapped[str] = mapped_column(String(60), nullable=False)
    spool_id: Mapped[int | None] = mapped_column(
        ForeignKey("spools.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    sync_source: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    printer: Mapped[Printer] = relationship("Printer", back_populates="slots")
    spool: Mapped[Spool | None] = relationship("Spool", back_populates="slot")


# --- Future-ready Milestone 2 & 3 tables ---


class Project(Base):
    """Uploaded source .3mf or .stl project awaiting or processed through farm slicing."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_path: Mapped[str] = mapped_column(String(512), nullable=False)
    bbox_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_y: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_z: Mapped[float | None] = mapped_column(Float, nullable=True)
    bounding_circle_diameter: Mapped[float | None] = mapped_column(Float, nullable=True)
    triangle_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    origin_source: Mapped[str] = mapped_column(String(24), nullable=False, default="upload")
    category: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    batches: Mapped[list[SliceBatch]] = relationship(
        "SliceBatch", back_populates="project", cascade="all, delete-orphan"
    )


class SliceBatch(Base):
    """One multi-printer slice-and-stage job submitted for a project."""

    __tablename__ = "slice_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    filament_id: Mapped[int | None] = mapped_column(
        ForeignKey("filaments.id", ondelete="SET NULL"), nullable=True
    )
    target_material: Mapped[str] = mapped_column(String(40), nullable=False)
    nozzle_diameter: Mapped[float] = mapped_column(Float, nullable=False, default=0.4)
    color_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    process_overrides_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    selected_printer_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[Project] = relationship("Project", back_populates="batches")
    filament: Mapped[Filament | None] = relationship("Filament")
    artifacts: Mapped[list[SlicedArtifact]] = relationship(
        "SlicedArtifact", back_populates="batch", cascade="all, delete-orphan"
    )


class SlicedArtifact(Base):
    """Deduplicated sliced output generated for a unique hardware/filament profile combination."""

    __tablename__ = "sliced_artifacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("slice_batches.id", ondelete="CASCADE"), nullable=False)
    printer_profile_id: Mapped[int] = mapped_column(ForeignKey("printer_profiles.id"), nullable=False)
    nozzle_diameter: Mapped[float] = mapped_column(Float, nullable=False)
    output_format: Mapped[str] = mapped_column(String(20), nullable=False)
    artifact_filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    vault_path: Mapped[str] = mapped_column(String(512), nullable=False)
    thumbnail_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    estimated_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    filament_grams: Mapped[float | None] = mapped_column(Float, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    slice_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    batch: Mapped[SliceBatch] = relationship("SliceBatch", back_populates="artifacts")
    printer_profile: Mapped[PrinterProfile] = relationship("PrinterProfile")
    printer_files: Mapped[list[PrinterFile]] = relationship(
        "PrinterFile", back_populates="artifact"
    )


class PrinterFile(Base):
    """Staged file stored locally on a printer (or SD export folder)."""

    __tablename__ = "printer_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    printer_id: Mapped[int] = mapped_column(
        ForeignKey("printers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    artifact_id: Mapped[int | None] = mapped_column(
        ForeignKey("sliced_artifacts.id", ondelete="SET NULL"), nullable=True
    )
    remote_path: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    upload_status: Mapped[str] = mapped_column(String(32), nullable=False, default="staged")
    verified_on_printer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    printer: Mapped[Printer] = relationship("Printer", back_populates="files")
    artifact: Mapped[SlicedArtifact | None] = relationship("SlicedArtifact", back_populates="printer_files")


class PrintJob(Base):
    """Print execution record used for remote launch tracking and spool deduction."""

    __tablename__ = "print_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), nullable=False)
    printer_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("printer_files.id", ondelete="SET NULL"), nullable=True
    )
    spool_id: Mapped[int | None] = mapped_column(
        ForeignKey("spools.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estimated_grams: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class OutputCategory(Base):
    """Saved category folder name for organizing sliced outputs under each printer model."""

    __tablename__ = "output_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AppSetting(Base):
    """Lightweight key-value persistent application setting."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
