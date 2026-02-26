#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from array import array
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


SAMPLES_PER_DEGREE = 60
TILE_DEGREE = 1
TILE_GRID_SIZE = SAMPLES_PER_DEGREE * TILE_DEGREE + 1
LAT_TILE_RANGE = range(-90, 90)
LON_TILE_RANGE = range(-180, 180)
EPSILON = 1e-9


class TileBuildError(RuntimeError):
    pass


@dataclass(frozen=True)
class SourcePgmInfo:
    path: Path
    width: int
    height: int
    max_value: int
    data_offset: int
    offset: float
    scale: float
    origin_lat: float
    origin_lon: float
    lat_step: float
    lon_step: float

    @property
    def bytes_per_row(self) -> int:
        return self.width * 2


def _parse_cardinal_value(token: str, positive: str, negative: str) -> float:
    token = token.strip()
    if not token:
        raise TileBuildError("Invalid empty cardinal token.")

    suffix = token[-1].upper()
    if suffix == positive.upper():
        return float(token[:-1])
    if suffix == negative.upper():
        return -float(token[:-1])
    return float(token)


def _extract_comment_map(comments: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for raw in comments:
        line = raw.strip()
        if not line:
            continue
        parts = line.split(maxsplit=1)
        if len(parts) == 2 and parts[0] not in mapping:
            mapping[parts[0]] = parts[1].strip()
    return mapping


def read_pgm_info(path: Path) -> SourcePgmInfo:
    if not path.exists():
        raise TileBuildError(f"Source PGM does not exist: {path}")

    with path.open("rb") as file_obj:
        magic = file_obj.readline().strip()
        if magic != b"P5":
            raise TileBuildError(f"{path} is not a binary P5 PGM file.")

        comments: list[str] = []
        tokens: list[str] = []
        while len(tokens) < 3:
            line = file_obj.readline()
            if not line:
                raise TileBuildError(f"{path} has an incomplete PGM header.")

            stripped = line.strip()
            if not stripped:
                continue

            if stripped.startswith(b"#"):
                comments.append(stripped[1:].decode("ascii", errors="replace"))
                continue

            line_no_inline_comment = line.split(b"#", maxsplit=1)[0]
            tokens.extend(token.decode("ascii", errors="strict") for token in line_no_inline_comment.split())

        try:
            width = int(tokens[0])
            height = int(tokens[1])
            max_value = int(tokens[2])
        except ValueError as exc:
            raise TileBuildError(f"{path} contains non-numeric PGM dimensions.") from exc

        if width <= 0 or height <= 0:
            raise TileBuildError(f"{path} has invalid dimensions {width}x{height}.")
        if max_value != 65535:
            raise TileBuildError(f"{path} max value {max_value} is unsupported (expected 65535).")

        data_offset = file_obj.tell()
        expected_data_bytes = width * height * 2
        actual_data_bytes = path.stat().st_size - data_offset
        if actual_data_bytes < expected_data_bytes:
            raise TileBuildError(
                f"{path} data section is too short: need {expected_data_bytes}, got {actual_data_bytes}.",
            )

    comment_map = _extract_comment_map(comments)

    try:
        offset = float(comment_map.get("Offset", "0.0"))
        scale = float(comment_map.get("Scale", "1.0"))
    except ValueError as exc:
        raise TileBuildError(f"{path} has invalid Offset/Scale comments.") from exc

    origin_text = comment_map.get("Origin")
    if origin_text:
        parts = origin_text.split()
        if len(parts) != 2:
            raise TileBuildError(f"{path} has invalid Origin comment: {origin_text}")
        origin_lat = _parse_cardinal_value(parts[0], "N", "S")
        origin_lon = _parse_cardinal_value(parts[1], "E", "W")
    else:
        origin_lat = 90.0
        origin_lon = 0.0

    lat_step_text = comment_map.get("LatStep")
    lon_step_text = comment_map.get("LonStep")
    if lat_step_text is not None and lon_step_text is not None:
        try:
            lat_step = float(lat_step_text)
            lon_step = float(lon_step_text)
        except ValueError as exc:
            raise TileBuildError(f"{path} has invalid LatStep/LonStep comments.") from exc
    else:
        lat_step = -180.0 / (height - 1) if height > 1 else -180.0
        lon_step = 360.0 / width

    if abs(lat_step) < EPSILON or abs(lon_step) < EPSILON:
        raise TileBuildError("Source PGM has invalid grid spacing.")

    expected_step = 1.0 / SAMPLES_PER_DEGREE
    if abs(abs(lat_step) - expected_step) > 1e-8 or abs(abs(lon_step) - expected_step) > 1e-8:
        raise TileBuildError(
            "Source model is not 1' grid spacing. "
            f"lat_step={lat_step}, lon_step={lon_step}, expected approximately +/-{expected_step}.",
        )

    return SourcePgmInfo(
        path=path,
        width=width,
        height=height,
        max_value=max_value,
        data_offset=data_offset,
        offset=offset,
        scale=scale,
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        lat_step=lat_step,
        lon_step=lon_step,
    )


def _normalize_lon_for_grid(lon: float, origin_lon: float) -> float:
    normalized = lon
    while normalized < origin_lon:
        normalized += 360.0
    while normalized >= origin_lon + 360.0:
        normalized -= 360.0
    return normalized


def _row_index_for_lat(info: SourcePgmInfo, latitude: float) -> int:
    raw_index = (latitude - info.origin_lat) / info.lat_step
    row_index = int(round(raw_index))
    if row_index < 0 or row_index >= info.height:
        raise TileBuildError(
            f"Latitude {latitude} converted to out-of-range row index {row_index}.",
        )
    return row_index


def _col_index_for_lon(info: SourcePgmInfo, longitude: float) -> int:
    lon_normalized = _normalize_lon_for_grid(longitude, info.origin_lon)
    raw_index = (lon_normalized - info.origin_lon) / info.lon_step
    col_index = int(round(raw_index)) % info.width
    if col_index < 0 or col_index >= info.width:
        raise TileBuildError(
            f"Longitude {longitude} converted to out-of-range column index {col_index}.",
        )
    return col_index


def _lat_key(tile_lat: int) -> str:
    return f"{'n' if tile_lat >= 0 else 's'}{abs(tile_lat):02d}"


def _lon_key(tile_lon: int) -> str:
    return f"{'e' if tile_lon >= 0 else 'w'}{abs(tile_lon):03d}"


def _tile_path(output_dir: Path, tile_lat: int, tile_lon: int) -> Path:
    return output_dir / _lat_key(tile_lat) / f"{_lon_key(tile_lon)}.bin"


def _read_source_row(file_obj, info: SourcePgmInfo, row_index: int) -> array[int]:
    file_obj.seek(info.data_offset + row_index * info.bytes_per_row)
    row_bytes = file_obj.read(info.bytes_per_row)
    if len(row_bytes) != info.bytes_per_row:
        raise TileBuildError(f"Failed to read complete source row {row_index}.")

    values = array("H")
    values.frombytes(row_bytes)
    # PGM stores 16-bit values in big-endian byte order.
    if sys.byteorder == "little":
        values.byteswap()
    return values


def _write_tile_values_le(path: Path, values: array[int]) -> None:
    out = array("H", values)
    if sys.byteorder == "big":
        out.byteswap()
    path.write_bytes(out.tobytes())


def build_tiles(info: SourcePgmInfo, output_dir: Path, overwrite: bool) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)

    lon_spans: dict[int, tuple[int, int, int]] = {}
    for tile_lon in LON_TILE_RANGE:
        start_col = _col_index_for_lon(info, float(tile_lon))
        end_col = start_col + TILE_GRID_SIZE
        if end_col <= info.width:
            lon_spans[tile_lon] = (start_col, end_col, 0)
        else:
            lon_spans[tile_lon] = (start_col, info.width, end_col - info.width)

    tile_count = 0
    with info.path.open("rb") as source_file:
        for tile_lat in LAT_TILE_RANGE:
            sample_rows: list[array[int]] = []
            for sample in range(TILE_GRID_SIZE):
                lat = tile_lat + sample / SAMPLES_PER_DEGREE
                row_index = _row_index_for_lat(info, lat)
                sample_rows.append(_read_source_row(source_file, info, row_index))

            lat_dir = output_dir / _lat_key(tile_lat)
            lat_dir.mkdir(parents=True, exist_ok=True)

            for tile_lon in LON_TILE_RANGE:
                path = _tile_path(output_dir, tile_lat, tile_lon)
                if path.exists() and not overwrite:
                    tile_count += 1
                    continue

                start_col, end_col, wrap_count = lon_spans[tile_lon]
                tile_values = array("H")

                for row_values in sample_rows:
                    tile_values.extend(row_values[start_col:end_col])
                    if wrap_count > 0:
                        tile_values.extend(row_values[0:wrap_count])

                if len(tile_values) != TILE_GRID_SIZE * TILE_GRID_SIZE:
                    raise TileBuildError(
                        f"Tile size mismatch for {path}: got {len(tile_values)} samples.",
                    )

                _write_tile_values_le(path, tile_values)
                tile_count += 1

            print(f"[build] latitude tile {_lat_key(tile_lat)} complete", flush=True)

    return tile_count


def write_meta(info: SourcePgmInfo, output_dir: Path, model: str, tile_count: int) -> Path:
    meta = {
        "model": model,
        "tile_degree": TILE_DEGREE,
        "samples_per_degree": SAMPLES_PER_DEGREE,
        "tile_width": TILE_GRID_SIZE,
        "tile_height": TILE_GRID_SIZE,
        "value_type": "uint16_le",
        "offset": info.offset,
        "scale": info.scale,
        "formula": "undulation_m = offset + scale * raw",
        "tiles_count": tile_count,
        "lat_range_deg": [-90, 89],
        "lon_range_deg": [-180, 179],
        "layout": "{lat_key}/{lon_key}.bin",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_pgm": str(info.path),
    }
    meta_path = output_dir / "meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    return meta_path


def _default_source_path(model: str) -> Path:
    if sys.platform.startswith("win"):
        return Path(f"C:/ProgramData/GeographicLib/geoids/{model}.pgm")
    return Path(f"/usr/local/share/GeographicLib/geoids/{model}.pgm")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert GeographicLib EGM2008 PGM to 1x1 degree binary tiles.",
    )
    parser.add_argument(
        "--model",
        default="egm2008-1",
        help="Model name used in metadata (default: egm2008-1).",
    )
    parser.add_argument(
        "--source-pgm",
        type=Path,
        default=None,
        help="Path to source PGM model. Default uses GeographicLib standard location.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/tiles"),
        help="Directory to write binary tile files and meta.json.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing tile files if present.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    source_pgm = args.source_pgm or _default_source_path(args.model)

    info = read_pgm_info(source_pgm)
    print(f"[info] source model: {info.path}")
    print(f"[info] dimensions: {info.width}x{info.height}")
    print(f"[info] offset/scale: {info.offset} / {info.scale}")
    print(f"[info] output dir: {args.output_dir}")

    tile_count = build_tiles(info=info, output_dir=args.output_dir, overwrite=args.overwrite)
    meta_path = write_meta(info=info, output_dir=args.output_dir, model=args.model, tile_count=tile_count)

    print(f"[done] generated tiles: {tile_count}")
    print(f"[done] metadata: {meta_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except TileBuildError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        raise SystemExit(1)
