from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from platform import system

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if system() == "Windows":
    DEFAULT_GEOID_PARENT_DIR = Path("C:/ProgramData/GeographicLib")
else:
    DEFAULT_GEOID_PARENT_DIR = Path("/usr/local/share/GeographicLib")


class Settings(BaseSettings):
    app_name: str = Field(default="Height Translate Backend")
    app_version: str = Field(default="2.0.0")
    geoideval_bin: str = Field(
        default="TileInterpolator",
        description="Compatibility field kept for /health response.",
    )
    geoid_model: str = Field(
        default="egm2008-1",
        description="Geoid model name expected by tile metadata.",
    )
    geoid_tiles_dir: Path = Field(
        default=PROJECT_ROOT / "data" / "tiles",
        description="Root directory that stores 1x1 degree tile files.",
    )
    geoid_tiles_meta: Path | None = Field(
        default=None,
        description="Optional explicit path to tile metadata JSON.",
    )
    geoid_tile_cache_size: int = Field(
        default=512,
        ge=1,
        description="Maximum number of tiles held in memory cache.",
    )
    geoid_tile_auto_build_enabled: bool = Field(
        default=True,
        description="Auto build tile dataset when metadata is missing.",
    )
    geoid_download_enabled: bool = Field(
        default=True,
        description="Auto download source geoid model when source PGM is missing.",
    )
    geoid_download_bin: str = Field(
        default="geographiclib-get-geoids",
        description="Executable name or absolute path of geographiclib-get-geoids.",
    )
    geoid_data_parent_dir: Path = Field(
        default=DEFAULT_GEOID_PARENT_DIR,
        description="Parent directory passed to geographiclib-get-geoids -p.",
    )
    geoid_data_subdir: str = Field(
        default="geoids",
        description="Subdirectory under geoid_data_parent_dir storing source model PGM.",
    )
    max_batch_size: int = Field(
        default=100,
        ge=1,
        description="Maximum number of points accepted by the batch endpoint.",
    )
    cors_allow_origins: str = Field(
        default="*",
        description="Comma-separated allowed origins for CORS.",
    )

    model_config = SettingsConfigDict(
        env_prefix="HTB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def tiles_meta_path(self) -> Path:
        if self.geoid_tiles_meta is not None:
            return self.geoid_tiles_meta
        return self.geoid_tiles_dir / "meta.json"

    @property
    def geoid_data_dir(self) -> Path:
        return self.geoid_data_parent_dir / self.geoid_data_subdir

    @property
    def source_model_path(self) -> Path:
        return self.geoid_data_dir / f"{self.geoid_model}.pgm"

    @property
    def tile_builder_script_path(self) -> Path:
        return PROJECT_ROOT / "scripts" / "build_egm2008_tiles.py"


@lru_cache
def get_settings() -> Settings:
    return Settings()
