from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

_CANDIDATES_SQL = text("""
    WITH selected_snapshot AS (
        SELECT s.snapshot_id, s.target_date
        FROM siteclock.estimate_snapshots s
        WHERE s.snapshot_id = :snapshot_id
          AND s.target_date = DATE '2027-01-01'
          AND s.forecast_sha256 = :forecast_sha256
    ), origin AS (
        SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography AS geom
    )
    SELECT s.snapshot_id, s.target_date, nearby.poi_id, 'CONSTRUCTION' AS role,
           nearby.distance_m,
           e.status, e.estimated_phase,
           e.activity,
           CASE WHEN :complete_estimates_score_zero
                     AND e.estimated_phase = 'COMPLETE' AND e.status = 'ESTIMATED'
                THEN 'VERIFIED_COMPLETE_PHASE'
                ELSE e.completion_evidence #>> '{}' END AS completion_evidence
    FROM selected_snapshot s
    CROSS JOIN origin o
    LEFT JOIN LATERAL (
        SELECT l.poi_id, MIN(ST_Distance(l.geom, o.geom)) AS distance_m
        FROM siteclock.poi_locations l
        WHERE l.snapshot_id = s.snapshot_id
          AND l.kind IN ('CURRENT', 'RISK')
          AND ST_DWithin(l.geom, o.geom, :radius_m)
        GROUP BY l.poi_id
    ) nearby ON TRUE
    LEFT JOIN siteclock.poi_estimates e
      ON e.snapshot_id = s.snapshot_id AND e.poi_id = nearby.poi_id
""")


class DillDrillOwnerDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    forecast_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    complete_estimates_score_zero: bool

    @classmethod
    def from_markdown(cls, markdown: str) -> "DillDrillOwnerDecision":
        _, fence, rest = markdown.replace("\r\n", "\n").partition("```json\n")
        if not fence:
            raise ValueError("Missing DillDrill owner decision JSON")
        payload, closing_fence, _ = rest.partition("\n```")
        if not closing_fence:
            raise ValueError("Unclosed DillDrill owner decision JSON")
        decision = cls.model_validate_json(payload)
        if decision.snapshot_id != "january-1270":
            raise ValueError("Unexpected January owner decision coverage")
        return decision


@dataclass(frozen=True)
class ConstructionCandidates:
    target_date: date
    rows: list[Mapping]


class SiteClockRepository:
    def __init__(
        self, engine: AsyncEngine | None, *, pinned_snapshot_id: str | None = None,
        owner_decision: DillDrillOwnerDecision | None = None,
    ) -> None:
        self._engine = engine
        self._pinned_snapshot_id = pinned_snapshot_id
        self._owner_decision = owner_decision

    async def get_construction_candidates(
        self, *, lat: float, lon: float, report_date: date, radius_m: float,
    ) -> ConstructionCandidates | None:
        """Return a covered search with the date of the serving data."""
        decision = self._owner_decision
        if self._engine is None or decision is None or decision.snapshot_id != self._pinned_snapshot_id:
            return None
        async with self._engine.connect() as conn:
            result = await conn.execute(
                _CANDIDATES_SQL,
                {
                    "lat": lat, "lon": lon, "radius_m": radius_m,
                    "snapshot_id": decision.snapshot_id, "forecast_sha256": decision.forecast_sha256,
                    "complete_estimates_score_zero": decision.complete_estimates_score_zero,
                },
            )
            rows = result.mappings().all()
        if not rows:
            return None
        # The lateral left join retains the snapshot when a covered search is empty.
        return ConstructionCandidates(
            target_date=rows[0]["target_date"],
            rows=[row for row in rows if row["poi_id"] is not None],
        )
