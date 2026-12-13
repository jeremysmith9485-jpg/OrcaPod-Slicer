"""Application configuration and directory management."""

from __future__ import annotations

import shutil
import sys
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


def detect_orcaslicer_bin(configured: str | None = None) -> str | None:
    """Locate the OrcaSlicer binary across Linux, macOS, and Windows hosts."""
    if configured:
        candidate = Path(configured)
        if candidate.exists():
            return str(candidate)
        found = shutil.which(configured)
        if found:
            return found

    which_hit = shutil.which("orca-slicer")
    if which_hit:
        return which_hit

    common_paths = [
        Path("/usr/local/bin/orca-slicer"),
        Path("/usr/bin/orca-slicer"),
        Path("/opt/orcaslicer/orca-slicer"),
        Path("/opt/orcaslicer/OrcaSlicer.AppImage"),
        Path("C:/Program Files/OrcaSlicer/orca-slicer.exe"),
    ]
    for path in common_paths:
        if path.exists():
            return str(path)
    return None


class Settings(BaseSettings):
    """Runtime settings populated from environment variables with ORCAPOD_ prefix."""

    model_config = SettingsConfigDict(
        env_prefix="ORCAPOD_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "OrcaPod"
    data_dir: Path = Field(default_factory=lambda: REPO_ROOT / "data")
    database_url: str | None = None
    frontend_dist_dir: Path | None = None
    orcaslicer_bin: str | None = None
    orcaslicer_profiles_dir: Path | None = None
    sliced_output_dir: Path | None = None
    slicer_max_workers: int = Field(default=1, ge=1, le=16)
    slicer_timeout_seconds: int = Field(default=300, ge=10, le=1800)
    enable_telemetry_poller: bool = True
    telemetry_poll_seconds: float = Field(default=5.0, ge=1.0, le=120.0)
    adapter_connect_timeout: float = Field(default=3.0, ge=0.5, le=30.0)
    adapter_upload_timeout: float = Field(default=60.0, ge=5.0, le=600.0)
    auto_upload_on_slice: bool = True
    go2rtc_api_url: str = "http://127.0.0.1:1984"
    go2rtc_public_url: str | None = None
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "http://localhost:8080",
            "http://127.0.0.1:8080",
        ]
    )

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        db_path = self.data_dir.resolve() / "orcapod.db"
        return f"sqlite:///{db_path.as_posix()}"

    @property
    def vault_dir(self) -> Path:
        return self.data_dir / "vault"

    @property
    def sources_dir(self) -> Path:
        return self.vault_dir / "sources"

    @property
    def sd_export_dir(self) -> Path:
        return self.data_dir / "sd_export"

    @property
    def resolved_sliced_output_dir(self) -> Path:
        """Directory where human-readable sliced files are organized into per-printer-model subfolders."""
        return self.sliced_output_dir if self.sliced_output_dir is not None else self.data_dir / "sliced_files"

    @property
    def inbox_dir(self) -> Path:
        return self.data_dir / "inbox"

    @property
    def profiles_dir(self) -> Path:
        return self.data_dir / "profiles"

    @property
    def resolved_orcaslicer_bin(self) -> str | None:
        return detect_orcaslicer_bin(self.orcaslicer_bin)

    @property
    def resolved_orcaslicer_profiles_dir(self) -> Path | None:
        """Locate bundled OrcaSlicer vendor profiles directory if available."""
        candidates: list[Path] = []
        if self.orcaslicer_profiles_dir is not None:
            candidates.append(self.orcaslicer_profiles_dir)

        orcaslicer_bin = self.resolved_orcaslicer_bin
        if orcaslicer_bin:
            bin_path = Path(orcaslicer_bin)
            candidates.extend(
                [
                    bin_path.parent / "resources" / "profiles",
                    bin_path.parent.parent / "resources" / "profiles",
                    bin_path.parent / "profiles",
                ]
            )

        candidates.extend(
            [
                REPO_ROOT / "orcapod-slicer-fork" / "resources" / "profiles",
                Path("C:/Program Files/OrcaSlicer/resources/profiles"),
                Path("/usr/share/OrcaSlicer/resources/profiles"),
                Path("/opt/orcaslicer/resources/profiles"),
            ]
        )

        for candidate in candidates:
            if candidate.is_dir() and any(
                (candidate / vendor / "machine").is_dir()
                for vendor in ("BBL", "Qidi", "Elegoo")
            ):
                return candidate
        return None

    @property
    def resolved_frontend_dist_dir(self) -> Path | None:
        """Locate compiled frontend SPA assets if present on disk or inside a frozen bundle."""
        candidates: list[Path] = []
        if self.frontend_dist_dir is not None:
            candidates.append(self.frontend_dist_dir)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "frontend_dist")
        candidates.extend([REPO_ROOT / "frontend_dist", REPO_ROOT / "frontend" / "dist"])
        for candidate in candidates:
            if (candidate / "index.html").is_file():
                return candidate
        return None

    def ensure_directories(self) -> None:
        """Create required runtime directories if they do not exist."""
        for directory in (
            self.data_dir,
            self.vault_dir,
            self.sources_dir,
            self.sd_export_dir,
            self.resolved_sliced_output_dir,
            self.inbox_dir,
            self.profiles_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
