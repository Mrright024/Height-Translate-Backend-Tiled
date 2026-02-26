from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.models import (
    BatchGeoidUndulationRequest,
    BatchGeoidUndulationResponse,
    ErrorResponse,
    GeoidUndulationResponse,
    HealthResponse,
)
from app.services.geoid_service import (
    GeoidServiceError,
    compute_batch_undulations,
    compute_undulation,
)


app = FastAPI(
    title="Height Translate Backend API",
    version="2.0.0",
    description=(
        "API for querying geoid undulation (N) based on pre-built EGM2008 1x1 degree "
        "binary tiles and runtime interpolation. Missing model/tile files can be "
        "auto-prepared on demand."
    ),
)

_settings_for_middleware = get_settings()
cors_origins = [
    origin.strip()
    for origin in _settings_for_middleware.cors_allow_origins.split(",")
    if origin.strip()
]
if not cors_origins:
    cors_origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", summary="API index")
def root() -> dict[str, str]:
    return {
        "service": "Height Translate Backend API",
        "docs": "/docs",
        "openapi": "/openapi.json",
    }


@app.get(
    "/health",
    response_model=HealthResponse,
    summary="Health check",
)
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        model=settings.geoid_model,
        geoideval_bin=settings.geoideval_bin,
    )


@app.get(
    "/api/v1/geoid/undulation",
    response_model=GeoidUndulationResponse,
    summary="Get EGM2008 geoid undulation for one point",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Geoid service unavailable or model not installed.",
        },
    },
)
def get_geoid_undulation(
    lat: float = Query(
        ...,
        ge=-90.0,
        le=90.0,
        description="Latitude in decimal degrees (WGS84).",
    ),
    lon: float = Query(
        ...,
        ge=-180.0,
        le=180.0,
        description="Longitude in decimal degrees (WGS84).",
    ),
    settings: Settings = Depends(get_settings),
) -> GeoidUndulationResponse:
    try:
        undulation = compute_undulation(settings, lat, lon)
    except GeoidServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return GeoidUndulationResponse(
        model=settings.geoid_model,
        latitude=lat,
        longitude=lon,
        undulation_m=undulation,
    )


@app.post(
    "/api/v1/geoid/undulation/batch",
    response_model=BatchGeoidUndulationResponse,
    summary="Batch geoid undulation query",
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "Batch request exceeds max size.",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Geoid service unavailable or model not installed.",
        },
    },
)
def get_geoid_undulation_batch(
    body: BatchGeoidUndulationRequest,
    settings: Settings = Depends(get_settings),
) -> BatchGeoidUndulationResponse:
    if len(body.points) > settings.max_batch_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Batch size {len(body.points)} exceeds configured max_batch_size "
                f"{settings.max_batch_size}."
            ),
        )

    points = [(point.latitude, point.longitude) for point in body.points]
    try:
        undulations = compute_batch_undulations(settings, points)
    except GeoidServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    results = [
        GeoidUndulationResponse(
            model=settings.geoid_model,
            latitude=latitude,
            longitude=longitude,
            undulation_m=undulation,
        )
        for (latitude, longitude), undulation in zip(points, undulations, strict=True)
    ]

    return BatchGeoidUndulationResponse(
        model=settings.geoid_model,
        count=len(results),
        results=results,
    )
