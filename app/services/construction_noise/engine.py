"""Construction exposure model. The levels are provisional hourly equivalents at 10 m."""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from math import ceil, cos, exp, fsum, hypot, isfinite, log10, pi
from random import Random
from statistics import median


@dataclass(frozen=True)
class Profile:
    low: float
    centre: float
    high: float


PHASES = {
    "DEMO": Profile(82, 85, 89),
    "FOUND": Profile(76, 83, 87),
    "STRUCT": Profile(79, 83, 87),
    "EXT": Profile(74, 79, 84),
    "TOPPED_OUT": Profile(68, 78, 85),
    "PREP": Profile(65, 72, 78),
    "FIT": Profile(63, 70, 76),
    "COMPLETE": None,
}
OPEN_FIT = Profile(75, 80, 85)
IMPACT = Profile(92, 97, 105)
ALIASES = {"GROUND": "FOUND", "FOUNDATION": "FOUND", "DONE": "COMPLETE", "COMPLETED": "COMPLETE"}
SCREENING_DB = {"none": 0, "partial": -5, "solid": -10, "unknown": 0}
RING_ENDS = (10, 20, 30, 40, 50, 100)
SAMPLES = 199
SHIFT_STEP_M = 0.5
POINTS_PER_M = 2.49999999  # Stay below 5 points per 2 m even with float rounding.


def _number(value: float, name: str, minimum: float = float("-inf")) -> None:
    if type(value) not in (int, float) or not isfinite(value) or value < minimum:
        raise ValueError(f"Invalid {name}")


def phase_load(level_db: float) -> float:
    """Relative energy of an hourly equivalent level at 10 m."""
    _number(level_db, "hourly level")
    try:
        return 10 ** ((level_db - 85) / 10)
    except OverflowError as exc:
        raise ValueError("Level exceeds the supported numeric range") from exc


def score_from_load(load: float) -> float:
    _number(load, "load", 0)
    if load == 0:
        return 0.0
    return 100 / (1 + exp(-(85 + 10 * log10(load) - 74) / 5))


def _weight(distance_m: float, heavy: bool) -> float:
    if distance_m < 10:
        return exp((100 - distance_m**2) / 180)
    start, end = (40, 100) if heavy else (30, 50)
    if distance_m >= end:
        return 0.0
    weight = (18 / (distance_m + 8)) ** 2
    if distance_m <= start:
        return weight
    return weight * (1 + cos(pi * (distance_m - start) / (end - start))) / 2


def distance_weight(distance_m: float, *, heavy: bool = False) -> float:
    """Source weight before limiting the combined score's distance sensitivity."""
    _number(distance_m, "distance", 0)
    return _weight(distance_m, heavy)


def _bounded_score(terms: list[tuple[float, float, bool]]) -> float:
    """Lower envelope of outward-shifted scores. Four steps span exactly 2 m."""
    best = 100.0
    for step in range(ceil(100 / (POINTS_PER_M * SHIFT_STEP_M))):
        shift = step * SHIFT_STEP_M
        allowance = shift * POINTS_PER_M
        if allowance >= best:
            break
        load = fsum(energy * _weight(distance + shift, heavy)
                    for energy, distance, heavy in terms)
        best = min(best, score_from_load(load) + allowance)
    return best


@dataclass(frozen=True)
class NoisePOI:
    poi_id: str
    distance_m: float  # horizontal distance to nearest works, or centroid if radius supplied
    phase: str | None
    completion_verified: bool = False
    high_impact_work_confirmed: bool = False
    observed_at: date | None = None
    valid_until: date | None = None
    enclosed: bool | None = True
    screening: str = "none"
    site_radius_m: float = 0
    height_difference_m: float = 0
    source_id: str | None = None
    operating_level_db: float | None = None
    duty_fraction: float | None = None
    simultaneous_units: int = 1


@dataclass(frozen=True)
class NoiseRisk:
    score: float | None
    lower: float
    upper: float
    unresolved_poi_count: int
    ring_loads: tuple[float, ...]  # central inputs, ordered by RING_ENDS, plus outside
    centre_score: float | None
    p10: float | None
    p90: float | None


def _normalize(poi: NoisePOI) -> NoisePOI:
    for key in ("poi_id", "source_id"):
        value = getattr(poi, key)
        if key == "source_id" and value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Invalid {key}")
    for key in ("distance_m", "site_radius_m"):
        _number(getattr(poi, key), key, 0)
    _number(poi.height_difference_m, "height difference")
    if type(poi.simultaneous_units) is not int or poi.simultaneous_units < 1:
        raise ValueError("Expected a positive count of independent units")
    for flag in (poi.completion_verified, poi.high_impact_work_confirmed):
        if type(flag) is not bool:
            raise ValueError("Expected boolean evidence flags")
    if poi.enclosed is not None and type(poi.enclosed) is not bool:
        raise ValueError("Invalid enclosure")
    if poi.screening not in SCREENING_DB:
        raise ValueError("Invalid screening")
    for day in (poi.observed_at, poi.valid_until):
        if day is not None and type(day) is not date:
            raise ValueError("Evidence dates must be calendar dates")
    if poi.observed_at and poi.valid_until and poi.valid_until < poi.observed_at:
        raise ValueError("Reversed evidence dates")
    if poi.operating_level_db is not None or poi.duty_fraction is not None:
        _number(poi.operating_level_db, "operating level")
        _number(poi.duty_fraction, "duty fraction")
        if not 0 < poi.duty_fraction <= 1:
            raise ValueError("Duty fraction must be in (0, 1]")
    phase = poi.phase
    if phase is not None:
        if not isinstance(phase, str):
            raise ValueError("Invalid phase")
        phase = phase.strip().upper()
        phase = ALIASES.get(phase, phase)
        if phase not in PHASES:
            raise ValueError(f"Unknown phase {phase!r}. Use None for missing evidence.")
    return replace(poi, phase=phase, poi_id=poi.poi_id.strip(),
                   source_id=(poi.source_id or poi.poi_id).strip())


def _sources(pois: Iterable[NoisePOI]) -> dict[str, NoisePOI]:
    sources = {}
    identities = {}
    for item in pois:
        poi = _normalize(item)
        key = poi.source_id
        if identities.setdefault(poi.poi_id, key) != key:
            raise ValueError("One POI has conflicting source identities")
        previous = sources.get(key)
        if previous is not None:
            if replace(poi, poi_id=previous.poi_id, distance_m=previous.distance_m) != previous:
                raise ValueError("Conflicting records for one construction source")
            if previous.distance_m <= poi.distance_m:
                continue
        sources[key] = poi
    return sources


def _profile(poi: NoisePOI, report_date: date) -> Profile | None:
    """None marks unresolved evidence. A verified completion is handled separately."""
    if poi.phase == "COMPLETE" or poi.completion_verified:
        return None
    if poi.high_impact_work_confirmed:
        if not poi.observed_at or not poi.observed_at <= report_date <= (poi.valid_until or poi.observed_at):
            return None
    if poi.operating_level_db is not None:
        hourly = poi.operating_level_db + 10 * log10(poi.duty_fraction)
        return Profile(hourly, hourly, hourly)
    if poi.high_impact_work_confirmed:
        return IMPACT
    if poi.phase == "FIT" and poi.enclosed is False:
        return OPEN_FIT
    return PHASES.get(poi.phase)


def _draws(key: str) -> list[float]:
    """A stable stratified sample per source and input, independent of iteration order."""
    values = [(i + 0.5) / SAMPLES for i in range(SAMPLES)]
    Random(key).shuffle(values)
    return values


def score_noise_risk(
    pois: Iterable[NoisePOI], *, distance_uncertainty_m: float, report_date: date
) -> NoiseRisk:
    """Use a complete search covering 100 m plus distance error and site extents.

    Observation dates apply to the high-impact flag. Completion verification is
    supplied for the applicable date and episode. The score covers resolved work.
    """
    _number(distance_uncertainty_m, "distance uncertainty", 0)
    if type(report_date) is not date:
        raise ValueError("A report date is required")
    sources = _sources(pois)
    rings = [0.0] * (len(RING_ENDS) + 1)
    samples = [[] for _ in range(SAMPLES)]
    lower_terms = []
    upper_terms = []
    centre_terms = []
    unresolved = 0
    resolved = 0
    for key, poi in sorted(sources.items()):
        if (poi.phase == "COMPLETE" and poi.completion_verified
                and not poi.high_impact_work_confirmed and poi.operating_level_db is None):
            continue
        horizontal = poi.distance_m - poi.site_radius_m
        error = distance_uncertainty_m + poi.site_radius_m

        def distance(
            offset: float, horizontal: float = horizontal, height: float = poi.height_difference_m,
        ) -> float:
            return hypot(max(0, horizontal + offset), height)

        profile = _profile(poi, report_date)
        heavy = poi.phase == "DEMO" or poi.high_impact_work_confirmed or profile is None
        nearest = distance_weight(distance(-error), heavy=heavy)
        if nearest == 0:
            continue
        screen = SCREENING_DB[poi.screening]
        units = poi.simultaneous_units
        if profile is None:
            unresolved += 1
            upper_terms.append((units * phase_load(IMPACT.high + screen), distance(-error), heavy))
            continue
        resolved += 1
        unknown_shell = poi.phase == "FIT" and poi.enclosed is None and profile == PHASES["FIT"]
        high = OPEN_FIT.high if unknown_shell else profile.high
        low_screen = -10 if poi.screening == "unknown" else screen
        lower_terms.append((units * phase_load(profile.low + low_screen), distance(error), heavy))
        upper_terms.append((units * phase_load(high + screen), distance(-error), heavy))
        reported = distance(0)
        ring = bisect_right(RING_ENDS, reported)
        energy = units * phase_load(profile.centre + screen)
        centre_terms.append((energy, reported, heavy))
        rings[ring] += energy * distance_weight(reported, heavy=heavy)

        levels = _draws(key + "/level")
        distances = _draws(key + "/distance")
        screens = _draws(key + "/screen") if poi.screening == "unknown" else None
        shells = _draws(key + "/shell") if unknown_shell else None
        for i, quantile in enumerate(levels):
            current = OPEN_FIT if shells and shells[i] > 0.5 else profile
            side = current.low if quantile < 0.5 else current.high
            level = current.centre + abs(2 * quantile - 1) * (side - current.centre)
            correction = -10 * screens[i] if screens else screen
            offset = (2 * distances[i] - 1) * error
            samples[i].append((units * phase_load(level + correction), distance(offset), heavy))

    scores = sorted(_bounded_score(terms) for terms in samples)
    available = resolved > 0 or unresolved == 0
    return NoiseRisk(
        median(scores) if available else None, _bounded_score(lower_terms), _bounded_score(upper_terms),
        unresolved, tuple(rings), _bounded_score(centre_terms) if available else None,
        scores[19] if available else None, scores[179] if available else None,
    )
