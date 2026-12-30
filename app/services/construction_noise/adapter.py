"""Translate the SiteClock serving vocabulary into acoustic model inputs."""
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from .engine import NoisePOI, NoiseRisk, score_noise_risk

PHASES = ("PREP", "FOUND", "STRUCT", "TOPPED_OUT", "EXT", "FIT", "COMPLETE")


@dataclass(frozen=True)
class Report:
    risk: NoiseRisk
    # Internal diagnostics only. Keep identifiers off public responses.
    flags: dict[str, tuple[str, ...]]


def _day(value):
    if isinstance(value, str):
        return date.fromisoformat(value)
    if type(value) is date:
        return value
    raise ValueError("Expected a calendar date")


def _convert(row: Mapping, report_date: date):
    raw_id = row["poi_id"]
    if not isinstance(raw_id, (str, UUID)) or not str(raw_id).strip():
        raise ValueError("Expected a canonical POI identifier")
    key = str(raw_id).strip()
    if row["role"] != "CONSTRUCTION":
        raise ValueError("Supply construction candidates only")
    if _day(row["target_date"]) != report_date:
        raise ValueError("Forecast and report dates differ")
    flags = []
    phase = row.get("estimated_phase")
    if row.get("status") != "ESTIMATED":
        flags.append("NO_ESTIMATE")
        phase = None
    elif phase not in PHASES:
        flags.append("INVALID_OR_MISSING_PHASE")
        phase = None
    elif row.get("activity") in ("PLANNED", "PAUSED", "CANCELLED") or (
        row.get("activity") == "COMPLETED" and phase != "COMPLETE"
    ):
        flags.append("ACTIVITY_CONFLICT")
        phase = None

    # Only independently verified context for this date and source can refine a phase.
    context = row.get("noise_context") or {}
    if context and _day(context["target_date"]) != report_date:
        context = {}
        flags.append("STALE_CONTEXT")
    if phase == "PREP":
        work = context.get("prep_work")
        if work == "demolition":
            phase = "DEMO"
        elif work != "light":
            flags.append("PREP_METHOD_UNKNOWN")
            phase = None
    enclosed = context.get("enclosed")
    if phase == "FIT" and enclosed is None:
        flags.append("FIT_ENCLOSURE_UNKNOWN")

    verified = row.get("completion_evidence") == "VERIFIED_COMPLETE_PHASE"
    if verified and phase != "COMPLETE":
        flags.append("COMPLETION_CONFLICT")
    if phase == "COMPLETE" and not verified:
        flags.append("COMPLETION_UNVERIFIED")
    impact = context.get("high_impact_work_confirmed", False)
    if impact and phase == "COMPLETE":
        flags.append("COMPLETION_CONFLICT")
    observed = context.get("observed_at")
    end = context.get("valid_until")
    poi = NoisePOI(
        poi_id=key, distance_m=row["distance_m"], phase=phase,
        completion_verified=verified, enclosed=enclosed,
        high_impact_work_confirmed=impact,
        observed_at=_day(observed) if observed is not None else None,
        valid_until=_day(end) if end is not None else None,
        screening=context.get("screening", "none"),
        site_radius_m=context.get("site_radius_m", 0),
        height_difference_m=context.get("height_difference_m", 0),
        source_id=context.get("source_id"),
        operating_level_db=context.get("operating_level_db"),
        duty_fraction=context.get("duty_fraction"),
        simultaneous_units=context.get("simultaneous_units", 1),
    )
    return poi, tuple(flags)


def score_siteclock(
    rows: Iterable[Mapping], *, report_date: date, distance_uncertainty_m: float,
    coverage_complete: bool,
) -> Report:
    """Score one successful, complete spatial search, including abstaining candidates."""
    if coverage_complete is not True:
        raise ValueError("Incomplete candidate coverage. Report unavailable.")
    pois = []
    flags = {}
    snapshot_ids = set()
    for row in rows:
        snapshot_ids.add(row.get("snapshot_id"))
        if len(snapshot_ids) > 1:
            raise ValueError("Mixed forecast snapshots")
        poi, reasons = _convert(row, report_date)
        pois.append(poi)
        if reasons:
            flags[poi.poi_id] = reasons
    risk = score_noise_risk(pois, report_date=report_date,
                            distance_uncertainty_m=distance_uncertainty_m)
    return Report(risk, flags)
