# Geoid Undulation API Documentation

## 1. Overview

This API returns geoid undulation (`N`) for WGS84 latitude/longitude.

Engine details in this refactored version:

- Source model: `EGM2008 1'` (`egm2008-1.pgm`)
- Runtime data: local 1x1 degree binary tiles
- Runtime method: tile lookup + bilinear interpolation
- Auto preparation: if tiles are missing, backend can auto download source model and auto build tiles

Client request and response formats are kept compatible with the previous backend version.
The `source` response field is also kept unchanged for compatibility.

## 2. Base URL

- Development: `http://127.0.0.1:8000`
- Production: `https://<your-domain>`

## 3. Endpoints

### 3.1 Health Check

- Method: `GET`
- Path: `/health`

Response `200`:

```json
{
  "status": "ok",
  "model": "egm2008-1",
  "geoideval_bin": "TileInterpolator"
}
```

### 3.2 Single Point Undulation

- Method: `GET`
- Path: `/api/v1/geoid/undulation`
- Query:
  - `lat` (required, float, `[-90, 90]`)
  - `lon` (required, float, `[-180, 180]`)

Example:

```bash
curl "http://127.0.0.1:8000/api/v1/geoid/undulation?lat=39.9042&lon=116.4074"
```

Response `200`:

```json
{
  "model": "egm2008-1",
  "latitude": 39.9042,
  "longitude": 116.4074,
  "undulation_m": -9.123456,
  "unit": "m",
  "source": "GeographicLib GeoidEval"
}
```

### 3.3 Batch Undulation

- Method: `POST`
- Path: `/api/v1/geoid/undulation/batch`
- Body:

```json
{
  "points": [
    { "latitude": 39.9042, "longitude": 116.4074 },
    { "latitude": 31.2304, "longitude": 121.4737 }
  ]
}
```

Response `200`:

```json
{
  "model": "egm2008-1",
  "count": 2,
  "results": [
    {
      "model": "egm2008-1",
      "latitude": 39.9042,
      "longitude": 116.4074,
      "undulation_m": -9.123456,
      "unit": "m",
      "source": "GeographicLib GeoidEval"
    },
    {
      "model": "egm2008-1",
      "latitude": 31.2304,
      "longitude": 121.4737,
      "undulation_m": -12.345678,
      "unit": "m",
      "source": "GeographicLib GeoidEval"
    }
  ]
}
```

Batch execution detail:

- The backend groups points by tile key first.
- Each tile is loaded once per group, then all points in that group are interpolated.

## 4. Errors

- `400 Bad Request`
  - batch size exceeds `HTB_MAX_BATCH_SIZE`
- `422 Unprocessable Entity`
  - invalid/missing/overflow parameters
- `503 Service Unavailable`
  - source model download failed
  - tile auto-build failed
  - tile metadata missing/invalid
  - tile file missing/invalid

Error body:

```json
{
  "detail": "error details"
}
```

## 5. OpenAPI

- Swagger UI: `/docs`
- OpenAPI JSON: `/openapi.json`

Developed with *Codex*