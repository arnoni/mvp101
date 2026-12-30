from datetime import date
from enum import Enum
from typing import Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator


class SearchTarget(str, Enum):
    CONSTRUCTION = "construction"
    DEMAND = "demand"
    BOTH = "both"


class SearchRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    lat: Optional[float] = None
    lon: Optional[float] = Field(default=None, validation_alias=AliasChoices("lon", "lng"))
    location_input: Optional[str] = Field(default=None, max_length=2048)
    target: SearchTarget = SearchTarget.BOTH
    turnstile_token: Optional[str] = None

    @model_validator(mode="after")
    def validate_location(self):
        if self.location_input:
            return self
        if self.lat is None or self.lon is None:
            raise ValueError("Either location_input or lat/lon is required")
        return self


class ConstructionRiskRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    p10: int | None = None
    p90: int | None = None
    lower: int
    upper: int
    unresolved_poi_count: int
    estimate_date: date


class GaugeResult(BaseModel):
    score: Optional[int] = None
    score_source: Optional[str] = None
    coord_key: Optional[str] = None
    message_code: Optional[str] = None
    message: Optional[str] = None
    cached: bool = False
    noise_risk: ConstructionRiskRange | None = None


class QuotaMeta(BaseModel):
    consumed: bool
    remaining: int
    effective_tier: str
    reason: str


class SearchResponse(BaseModel):
    construction: Optional[GaugeResult] = None
    demand: Optional[GaugeResult] = None
    message_code: Optional[str] = None
    message: Optional[str] = None
    quota_remaining: int
    checks_today: int
    tier: Optional[str] = None
    quota: Optional[QuotaMeta] = None
