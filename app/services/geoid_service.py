from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
import threading
from array import array
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from app.config import Settings


SAMPLES_PER_DEGREE = 60
TILE_GRID_SIZE = SAMPLES_PER_DEGREE + 1
TILE_VALUES_PER_FILE = TILE_GRID_SIZE * TILE_GRID_SIZE
TILE_BYTES_PER_FILE = TILE_VALUES_PER_FILE * 2
FLOAT_EPS = 1e-12


class GeoidServiceError(RuntimeError):
    pass


@dataclass(frozen=True)
class TileMeta:
    model: str
    tile_degree: int
    samples_per_degree: int
    tile_width: int
    tile_height: int
    value_type: str
    offset: float
    scale: float


def _normalize_longitude(lon: float) -> float:
    normalized = ((lon + 180.0) % 360.0) - 180.0
    if normalized == 180.0:
        return -180.0
    return normalized


def _tile_latitude(lat: float) -> int:
    if lat >= 90.0:
        return 89
    if lat <= -90.0:
        return -90
    return math.floor(lat)


def _tile_longitude(lon: float) -> int:
    if lon >= 180.0:
        lon = -180.0
    return math.floor(lon)


def _lat_key(lat: int) -> str:
    return f"{'n' if lat >= 0 else 's'}{abs(lat):02d}"


def _lon_key(lon: int) -> str:
    return f"{'e' if lon >= 0 else 'w'}{abs(lon):03d}"


@dataclass(frozen=True)
class TileRef:
    tile_lat: int
    tile_lon: int
    lon_normalized: float

    @property
    def cache_key(self) -> tuple[int, int]:
        return self.tile_lat, self.tile_lon


class TileStore:
    def __init__(self, settings: Settings) -> None:
        self._tiles_dir = settings.geoid_tiles_dir
        self._cache_size = settings.geoid_tile_cache_size
        self._cache: OrderedDict[tuple[int, int], array[int]] = OrderedDict()
        self._cache_lock = threading.Lock()
        self._meta = self._load_meta(settings.tiles_meta_path)

        if self._meta.model != settings.geoid_model:
            raise GeoidServiceError(
                f"Tile metadata model '{self._meta.model}' does not match configured "
                f"model '{settings.geoid_model}'.",
            )

        if self._meta.tile_degree != 1:
            raise GeoidServiceError("Only 1x1 degree tile metadata is supported.")
        if self._meta.samples_per_degree != SAMPLES_PER_DEGREE:
            raise GeoidServiceError(
                f"Unexpected samples_per_degree={self._meta.samples_per_degree}.",
            )
        if self._meta.tile_width != TILE_GRID_SIZE or self._meta.tile_height != TILE_GRID_SIZE:
            raise GeoidServiceError(
                "Unexpected tile grid size. Expected 61x61 samples per tile.",
            )
        if self._meta.value_type.lower() != "uint16_le":
            raise GeoidServiceError(
                f"Unsupported tile value_type='{self._meta.value_type}', expected uint16_le.",
            )

    @property
    def meta(self) -> TileMeta:
        return self._meta

    def resolve_tile(self, latitude: float, longitude: float) -> TileRef:
        lon_normalized = _normalize_longitude(longitude)
        return TileRef(
            tile_lat=_tile_latitude(latitude),
            tile_lon=_tile_longitude(lon_normalized),
            lon_normalized=lon_normalized,
        )

    def evaluate_point(self, latitude: float, longitude: float) -> float:
        tile_ref = self.resolve_tile(latitude, longitude)
        tile_values = self._get_tile(tile_ref.cache_key)
        return self._interpolate(
            tile_values=tile_values,
            tile_lat=tile_ref.tile_lat,
            tile_lon=tile_ref.tile_lon,
            latitude=latitude,
            lon_normalized=tile_ref.lon_normalized,
        )

    def evaluate_points(self, points: Iterable[tuple[float, float]]) -> list[float]:
        point_list = list(points)
        if not point_list:
            return []

        grouped: dict[tuple[int, int], list[tuple[int, float, float]]] = defaultdict(list)
        for index, (latitude, longitude) in enumerate(point_list):
            tile_ref = self.resolve_tile(latitude, longitude)
            grouped[tile_ref.cache_key].append((index, latitude, tile_ref.lon_normalized))

        results = [0.0] * len(point_list)
        for (tile_lat, tile_lon), entries in grouped.items():
            tile_values = self._get_tile((tile_lat, tile_lon))
            for index, latitude, lon_normalized in entries:
                results[index] = self._interpolate(
                    tile_values=tile_values,
                    tile_lat=tile_lat,
                    tile_lon=tile_lon,
                    latitude=latitude,
                    lon_normalized=lon_normalized,
                )
        return results

    def _tile_path(self, tile_lat: int, tile_lon: int) -> Path:
        return self._tiles_dir / _lat_key(tile_lat) / f"{_lon_key(tile_lon)}.bin"

    def _get_tile(self, cache_key: tuple[int, int]) -> array[int]:
        with self._cache_lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                return cached

        tile_lat, tile_lon = cache_key
        tile_values = self._load_tile_from_disk(tile_lat, tile_lon)

        with self._cache_lock:
            self._cache[cache_key] = tile_values
            self._cache.move_to_end(cache_key)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)

        return tile_values

    def _load_tile_from_disk(self, tile_lat: int, tile_lon: int) -> array[int]:
        tile_path = self._tile_path(tile_lat, tile_lon)
        if not tile_path.exists():
            raise GeoidServiceError(f"Tile file not found: {tile_path}")

        raw = tile_path.read_bytes()
        if len(raw) != TILE_BYTES_PER_FILE:
            raise GeoidServiceError(
                f"Tile file has invalid size: {tile_path} "
                f"(expected {TILE_BYTES_PER_FILE}, got {len(raw)}).",
            )

        values = array("H")
        values.frombytes(raw)
        if sys.byteorder == "big":
            values.byteswap()
        return values

    def _interpolate(
        self,
        tile_values: array[int],
        tile_lat: int,
        tile_lon: int,
        latitude: float,
        lon_normalized: float,
    ) -> float:
        x = (lon_normalized - tile_lon) * SAMPLES_PER_DEGREE
        y = (latitude - tile_lat) * SAMPLES_PER_DEGREE

        if x < 0.0 and abs(x) < FLOAT_EPS:
            x = 0.0
        if y < 0.0 and abs(y) < FLOAT_EPS:
            y = 0.0
        x = min(max(x, 0.0), float(SAMPLES_PER_DEGREE))
        y = min(max(y, 0.0), float(SAMPLES_PER_DEGREE))

        col = min(int(math.floor(x)), SAMPLES_PER_DEGREE - 1)
        row = min(int(math.floor(y)), SAMPLES_PER_DEGREE - 1)
        tx = x - col
        ty = y - row

        base = row * TILE_GRID_SIZE + col
        v00 = tile_values[base]
        v10 = tile_values[base + 1]
        v01 = tile_values[base + TILE_GRID_SIZE]
        v11 = tile_values[base + TILE_GRID_SIZE + 1]

        raw_interp = (
            v00 * (1.0 - tx) * (1.0 - ty)
            + v10 * tx * (1.0 - ty)
            + v01 * (1.0 - tx) * ty
            + v11 * tx * ty
        )
        return self._meta.offset + self._meta.scale * raw_interp

    @staticmethod
    def _load_meta(meta_path: Path) -> TileMeta:
        if not meta_path.exists():
            raise GeoidServiceError(f"Tile metadata not found: {meta_path}")

        try:
            meta_obj = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise GeoidServiceError(f"Tile metadata JSON is invalid: {meta_path}") from exc

        required_fields = (
            "model",
            "tile_degree",
            "samples_per_degree",
            "tile_width",
            "tile_height",
            "value_type",
            "offset",
            "scale",
        )
        missing = [field for field in required_fields if field not in meta_obj]
        if missing:
            raise GeoidServiceError(
                f"Tile metadata is missing required fields: {', '.join(missing)}",
            )

        try:
            return TileMeta(
                model=str(meta_obj["model"]),
                tile_degree=int(meta_obj["tile_degree"]),
                samples_per_degree=int(meta_obj["samples_per_degree"]),
                tile_width=int(meta_obj["tile_width"]),
                tile_height=int(meta_obj["tile_height"]),
                value_type=str(meta_obj["value_type"]),
                offset=float(meta_obj["offset"]),
                scale=float(meta_obj["scale"]),
            )
        except (TypeError, ValueError) as exc:
            raise GeoidServiceError(
                f"Tile metadata contains invalid field types: {meta_path}",
            ) from exc


_store_lock = threading.Lock()
_store_cache: dict[tuple[str, str, str, int], TileStore] = {}
_prepare_lock = threading.Lock()


def _store_key(settings: Settings) -> tuple[str, str, str, int]:
    return (
        str(settings.geoid_tiles_dir.resolve(strict=False)),
        str(settings.tiles_meta_path.resolve(strict=False)),
        settings.geoid_model,
        settings.geoid_tile_cache_size,
    )


def _ensure_source_model(settings: Settings) -> None:
    if settings.source_model_path.exists():
        return

    if not settings.geoid_download_enabled:
        raise GeoidServiceError(
            "Source model file is missing and auto download is disabled. "
            f"Expected: {settings.source_model_path}",
        )

    settings.geoid_data_parent_dir.mkdir(parents=True, exist_ok=True)
    command = [
        settings.geoid_download_bin,
        "-p",
        str(settings.geoid_data_parent_dir),
        settings.geoid_model,
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GeoidServiceError(
            f"Cannot find model download command: {settings.geoid_download_bin}",
        ) from exc

    if result.returncode != 0:
        stderr = result.stderr.strip()
        stdout = result.stdout.strip()
        message = stderr or stdout or "Unknown download error."
        raise GeoidServiceError(
            "Model download failed while running "
            f"`{' '.join(command)}`: {message}",
        )

    if not settings.source_model_path.exists():
        raise GeoidServiceError(
            "Model download command completed, but source model is still missing at "
            f"{settings.source_model_path}.",
        )


def _build_tiles(settings: Settings) -> None:
    builder_script = settings.tile_builder_script_path
    if not builder_script.exists():
        raise GeoidServiceError(f"Tile builder script not found: {builder_script}")

    settings.geoid_tiles_dir.mkdir(parents=True, exist_ok=True)

    command = [
        sys.executable,
        str(builder_script),
        "--model",
        settings.geoid_model,
        "--source-pgm",
        str(settings.source_model_path),
        "--output-dir",
        str(settings.geoid_tiles_dir),
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        stderr = result.stderr.strip()
        stdout = result.stdout.strip()
        message = stderr or stdout or "Unknown tile build error."
        raise GeoidServiceError(
            f"Tile build failed while running `{' '.join(command)}`: {message}",
        )

    default_meta_path = settings.geoid_tiles_dir / "meta.json"
    if settings.geoid_tiles_meta is not None and settings.geoid_tiles_meta != default_meta_path:
        if not default_meta_path.exists():
            raise GeoidServiceError(
                f"Tile build finished but generated metadata is missing: {default_meta_path}",
            )
        settings.tiles_meta_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(default_meta_path, settings.tiles_meta_path)


def _ensure_assets_ready(settings: Settings) -> None:
    if settings.tiles_meta_path.exists():
        return

    if not settings.geoid_tile_auto_build_enabled:
        raise GeoidServiceError(
            "Tile metadata is missing and auto build is disabled. "
            f"Expected: {settings.tiles_meta_path}",
        )

    with _prepare_lock:
        if settings.tiles_meta_path.exists():
            return
        _ensure_source_model(settings)
        _build_tiles(settings)

        if not settings.tiles_meta_path.exists():
            raise GeoidServiceError(
                "Tile build completed, but metadata file is still missing at "
                f"{settings.tiles_meta_path}.",
            )


def _get_store(settings: Settings) -> TileStore:
    key = _store_key(settings)
    with _store_lock:
        existing = _store_cache.get(key)
        if existing is not None:
            return existing

    _ensure_assets_ready(settings)

    with _store_lock:
        existing = _store_cache.get(key)
        if existing is not None:
            return existing
        store = TileStore(settings)
        _store_cache[key] = store
        return store


def compute_undulation(settings: Settings, latitude: float, longitude: float) -> float:
    try:
        return _get_store(settings).evaluate_point(latitude, longitude)
    except GeoidServiceError:
        raise
    except Exception as exc:  # pragma: no cover
        raise GeoidServiceError(f"Unexpected geoid tile error: {exc}") from exc


def compute_batch_undulations(
    settings: Settings,
    points: Iterable[tuple[float, float]],
) -> list[float]:
    try:
        return _get_store(settings).evaluate_points(points)
    except GeoidServiceError:
        raise
    except Exception as exc:  # pragma: no cover
        raise GeoidServiceError(f"Unexpected geoid tile error: {exc}") from exc
