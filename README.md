# Height-Translate-Backend-Tiled

Refactored backend project based on `Height-Translate-Backend`.

This version replaces runtime `GeoidEval` calls with local 1x1 degree binary tiles built from `EGM2008 1'` (`egm2008-1.pgm`).

The API request and response formats remain the same as the original backend:

- `GET /api/v1/geoid/undulation`
- `POST /api/v1/geoid/undulation/batch`

Batch requests are grouped by tile key internally, so one tile load can serve multiple points in the same tile.

## How It Works

1. On first query, backend checks tile metadata (`meta.json`).
2. If metadata is missing, backend auto-prepares data:
   - checks source model `egm2008-1.pgm`
   - auto downloads model via `geographiclib-get-geoids` when source file is missing
   - auto builds 1x1 tile files and `meta.json`
3. Runtime evaluation:
   - input `(lat, lon)` -> tile key
   - load tile from disk / cache
   - bilinear interpolation

You can also prebuild tiles manually:

- Convert `egm2008-1.pgm` to tile files (`61x61` samples per tile, `uint16_le` binary):
   - one tile per 1x1 degree cell
   - layout: `<tiles_dir>/<lat_key>/<lon_key>.bin`

Metadata is stored in `meta.json`, including:

- `offset`
- `scale`
- formula: `undulation_m = offset + scale * raw`

## Project Layout

```text
app/
  main.py
  config.py
  models.py
  services/
    geoid_service.py
scripts/
  build_egm2008_tiles.py
  install_geographiclib_egm2008_1.sh
docs/
  API.md
```

## Quick Start

1. Install Python dependencies:

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

2. Install GeographicLib + source model (optional helper script):

```bash
chmod +x scripts/install_geographiclib_egm2008_1.sh
./scripts/install_geographiclib_egm2008_1.sh
```

3. Optional: prebuild 1x1 tiles manually:

```bash
python scripts/build_egm2008_tiles.py \
  --model egm2008-1 \
  --source-pgm /usr/local/share/GeographicLib/geoids/egm2008-1.pgm \
  --output-dir data/tiles
```

Windows example:

```powershell
python scripts/build_egm2008_tiles.py `
  --model egm2008-1 `
  --source-pgm C:\ProgramData\GeographicLib\geoids\egm2008-1.pgm `
  --output-dir data/tiles
```

4. Configure environment:

```bash
cp .env.example .env
```

5. Start API service:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Environment Variables

Prefix: `HTB_`

- `HTB_GEOID_MODEL` (default: `egm2008-1`)
- `HTB_GEOID_TILES_DIR` (default: `./data/tiles`)
- `HTB_GEOID_TILES_META` (optional, default: `<tiles_dir>/meta.json`)
- `HTB_GEOID_TILE_CACHE_SIZE` (default: `512`)
- `HTB_GEOID_TILE_AUTO_BUILD_ENABLED` (default: `true`)
- `HTB_GEOID_DOWNLOAD_ENABLED` (default: `true`)
- `HTB_GEOID_DOWNLOAD_BIN` (default: `geographiclib-get-geoids`)
- `HTB_GEOID_DATA_PARENT_DIR` (default: `/usr/local/share/GeographicLib` on Linux, `C:/ProgramData/GeographicLib` on Windows)
- `HTB_GEOID_DATA_SUBDIR` (default: `geoids`)
- `HTB_MAX_BATCH_SIZE` (default: `100`)
- `HTB_CORS_ALLOW_ORIGINS` (default: `*`)

Compatibility field:

- `HTB_GEOIDEVAL_BIN` is still exposed by `/health`, but no external `GeoidEval` call is made.

## Tile Naming

- Latitude tile key:
  - `n00` .. `n89`
  - `s01` .. `s90`
- Longitude tile key:
  - `e000` .. `e179`
  - `w001` .. `w180`

Example:

- tile `n39/e116.bin` covers latitude `[39, 40]`, longitude `[116, 117]`.

## API

See full API details in `docs/API.md`.

Developed with *Codex*