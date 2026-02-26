from pydantic import BaseModel, Field


class Coordinate(BaseModel):
    latitude: float = Field(
        ...,
        ge=-90.0,
        le=90.0,
        description="Latitude in decimal degrees (WGS84).",
        examples=[39.9042],
    )
    longitude: float = Field(
        ...,
        ge=-180.0,
        le=180.0,
        description="Longitude in decimal degrees (WGS84).",
        examples=[116.4074],
    )


class GeoidUndulationResponse(BaseModel):
    model: str = Field(description="Geoid model name used for evaluation.")
    latitude: float = Field(description="Latitude in decimal degrees.")
    longitude: float = Field(description="Longitude in decimal degrees.")
    undulation_m: float = Field(
        description="Geoid undulation N in meters (N = h - H).",
    )
    unit: str = Field(default="m")
    source: str = Field(default="GeographicLib GeoidEval")


class BatchGeoidUndulationRequest(BaseModel):
    points: list[Coordinate] = Field(
        ...,
        min_length=1,
        description="List of points to evaluate.",
    )


class BatchGeoidUndulationResponse(BaseModel):
    model: str = Field(description="Geoid model name used for evaluation.")
    count: int = Field(description="Number of points processed.")
    results: list[GeoidUndulationResponse]


class HealthResponse(BaseModel):
    status: str
    model: str
    geoideval_bin: str


class ErrorResponse(BaseModel):
    detail: str
