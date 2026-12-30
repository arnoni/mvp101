import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from upstash_redis.asyncio import Redis

from app.core.config import settings
from app.main import app
from app.services.construction_noise import score_siteclock
from app.services.quota_repository import QuotaRepository
from app.services.search_service import SITECLOCK_SCORE_SOURCE, VIETNAM_TIME, _display_score
from app.services.siteclock_repository import (
    ConstructionCandidates,
    DillDrillOwnerDecision,
    SiteClockRepository,
)


def test_january_proximity_search_needs_no_deferred_ids():
    decision = DillDrillOwnerDecision(
        snapshot_id="january-1270", forecast_sha256="a" * 64,
        complete_estimates_score_zero=True,
    )
    engine = MagicMock()
    conn = engine.connect.return_value.__aenter__.return_value
    rows = MagicMock()
    rows.mappings.return_value.all.return_value = [
        {"target_date": date(2027, 1, 1), "poi_id": None}
    ]
    conn.execute.return_value = rows
    repo = SiteClockRepository(
        engine, pinned_snapshot_id=decision.snapshot_id, owner_decision=decision,
    )
    result = asyncio.run(repo.get_construction_candidates(
        lat=0, lon=0, report_date=date(2027, 1, 2), radius_m=110,
    ))
    assert result == ConstructionCandidates(date(2027, 1, 1), [])
    conn.execute.assert_awaited_once()
    statement, params = conn.execute.await_args.args
    assert "ST_DWithin" in str(statement) and params["radius_m"] == 110
    assert "unresolved_ids" not in params
    assert params["snapshot_id"] == decision.snapshot_id
    assert params["forecast_sha256"] == decision.forecast_sha256


class InMemoryQuotaRepository(QuotaRepository):
    def __init__(self):
        super().__init__()
        self.consumed = 0

    async def get_usage(self, key, **kwargs):
        return self.consumed

    async def check_and_consume(self, key, daily_limit, **kwargs):
        self.consumed += 1
        return True, daily_limit - self.consumed


class InFlightRedis(Redis):
    def __init__(self):
        self.locks = set()

    async def get(self, key):
        assert not key.startswith("search:v3:")
        return None

    async def set(self, key, value, *, nx, ex):
        assert nx and key.startswith("search:v3:lock:")
        self.locks.add(key)
        return True

    async def delete(self, key):
        self.locks.remove(key)

    async def close(self):
        assert not self.locks


class SyntheticSiteClock:
    def __init__(self, rows, target_date=None):
        self.rows = rows
        self.target_date = target_date
        self.calls = []

    async def get_construction_candidates(self, **query):
        self.calls.append(query)
        if isinstance(self.rows, Exception):
            raise self.rows
        if self.rows is None:
            return None
        return ConstructionCandidates(self.target_date or query["report_date"], self.rows)


async def noop(*args, **kwargs):
    return None


async def approve_test_turnstile(*args, **kwargs):
    return True


def forbid_legacy_jitter(*args):
    pytest.fail("Do not apply legacy jitter a second time")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("app.services.search_service._anonymous_offset", lambda _: 0)
    monkeypatch.setattr(settings, "RATE_LIMITING_ENABLED", False)
    monkeypatch.setattr(settings, "SITECLOCK_NOISE_DATABASE_URL", None)
    monkeypatch.setattr("app.api.routes.protect_mutation", noop)
    monkeypatch.setattr("app.api.routes._emit_funnel_event", noop)
    monkeypatch.setattr("app.api.routes.apply_anon_free_score_jitter", forbid_legacy_jitter)
    monkeypatch.setattr("app.services.policy_engine.verify_turnstile", approve_test_turnstile)

    async def precomputed(*args):
        pytest.fail("A SiteClock report must not read legacy candidates")

    with TestClient(app) as client:
        app.state.quota_repo = InMemoryQuotaRepository()
        app.state.redis = InFlightRedis()
        monkeypatch.setattr(app.state.precompute_repo, "get_candidates", precomputed)
        monkeypatch.setattr(app.state.query_history_repo, "log_event", noop)
        monkeypatch.setattr(app.state.demand_service, "record_query", approve_test_turnstile)
        yield client


def row(poi_id, distance_m, phase, **fields):
    return {
        "poi_id": poi_id,
        "role": "CONSTRUCTION",
        "target_date": datetime.now(VIETNAM_TIME).date(),
        "status": "ESTIMATED" if phase else None,
        "estimated_phase": phase,
        "snapshot_id": "synthetic-snapshot",
        "distance_m": distance_m,
        **fields,
    }


def search(client, *, lat=16.0199444):
    response = client.post("/api/search", json={
        "lat": lat, "lon": 108.2548611, "target": "construction", "turnstile_token": "test-token",
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("quotas_enabled", [False, True])
def test_report_scores_all_sites_and_preserves_uncertainty_and_distance_limit(
    client, monkeypatch, quotas_enabled
):
    monkeypatch.setattr("app.core.config.settings.DAILY_QUOTAS_ENABLED", quotas_enabled)
    rows = [
        row("private-foundation", 15.004, "FOUND"),
        row("private-fit", 43.155, "FIT"),
        row("private-outer", 59.501, "PREP", noise_context={
            "target_date": datetime.now(VIETNAM_TIME).date(), "prep_work": "demolition",
        }),
        row("private-abstention", 20.78, None),
    ]
    app.state.siteclock_repo = SyntheticSiteClock(rows)

    def compare_report(payload):
        result = payload["construction"]
        expected = score_siteclock(
            rows, report_date=rows[0]["target_date"], distance_uncertainty_m=10, coverage_complete=True,
        ).risk
        assert payload["message"] == result["message"]
        assert result["score_source"] == SITECLOCK_SCORE_SOURCE
        assert result["score"] == round(expected.score)
        assert result["noise_risk"] == {
            "p10": round(expected.p10), "p90": round(expected.p90),
            "lower": round(expected.lower), "upper": round(expected.upper), "unresolved_poi_count": 1,
            "estimate_date": rows[0]["target_date"].isoformat(),
        }
        assert result["message_code"] == "CONSTRUCTION_EVIDENCE_INCOMPLETE"
        assert f"as high as {round(expected.upper)}" in result["message"]
        assert "private-" not in str(payload)
        return result

    initial = compare_report(search(client))
    rows[0]["distance_m"] += 2
    rows[1]["distance_m"] -= 2
    moved = compare_report(search(client, lat=16.0199614))

    assert abs(moved["score"] - initial["score"]) <= 5
    for bound in ("p10", "p90", "lower", "upper"):
        assert abs(moved["noise_risk"][bound] - initial["noise_risk"][bound]) <= 5
    assert [call["lat"] for call in app.state.siteclock_repo.calls] == [16.0199444, 16.0199614]
    assert all(call["radius_m"] == 110 for call in app.state.siteclock_repo.calls)
    assert app.state.quota_repo.consumed == (2 if quotas_enabled else 0)
    assert not app.state.redis.locks


@pytest.mark.parametrize("reason", ["uncovered", "query failed", "adapter rejected", "unknown", "empty"])
def test_report_distinguishes_unavailable_unknown_and_zero(client, reason):
    app.state.siteclock_repo = SyntheticSiteClock({
        "uncovered": None,
        "query failed": RuntimeError("private error"),
        "adapter rejected": [row("private-candidate", -1, "FOUND")],
        "unknown": [row("private-candidate", 15, "COMPLETE")],
        "empty": [],
    }[reason])
    result = search(client)["construction"]

    if reason == "empty":
        assert result["score"] == 0
        assert result["noise_risk"]["upper"] == 0
        assert result["message_code"] == "CONSTRUCTION_READY"
    elif reason == "unknown":
        assert result["score"] is None
        assert result["noise_risk"]["p10"] is None
        assert result["noise_risk"]["upper"] > 0
        assert result["message_code"] == "CONSTRUCTION_EVIDENCE_INCOMPLETE"
        assert "Possible noise risk range" in result["message"]
    else:
        assert result["score"] is None
        assert result["noise_risk"] is None
        assert result["message_code"] == "CONSTRUCTION_UNAVAILABLE"


def test_report_keeps_the_pinned_snapshot_date_when_served_on_another_date(client, monkeypatch):
    monkeypatch.setattr(
        "app.services.search_service.datetime",
        SimpleNamespace(now=lambda tz: datetime(2027, 1, 15, tzinfo=tz)),
    )
    target_date = date(2027, 1, 1)
    rows = [row("frozen-site", 15, "FOUND", target_date=target_date)]
    app.state.siteclock_repo = SyntheticSiteClock(rows, target_date=target_date)
    result = search(client)["construction"]

    assert result["message_code"] == "CONSTRUCTION_READY"
    assert result["noise_risk"]["estimate_date"] == "2027-01-01"
    assert app.state.siteclock_repo.calls[0]["report_date"] == date(2027, 1, 15)
    assert "Construction phase estimates dated 2027-01-01." in result["message"]

def test_display_jitter_preserves_all_outcomes_and_distance_limits():
    for offset in range(-4, 5):
        scores = [_display_score(x, offset) for x in range(101)]
        assert scores[0] == 0
        for raw, shown in enumerate(scores):
            assert abs(shown - raw) <= 4
            assert (shown <= 15, shown >= 86) == (raw <= 15, raw >= 86)
            assert all(0 <= y - shown <= 5 for y in scores[raw:raw + 6])
    assert _display_score(78, -4) < 78 < _display_score(78, 4)


def test_anonymous_display_jitter_matches_both_messages(client, monkeypatch):
    rows = [row("test", 15, "FOUND")]
    app.state.siteclock_repo = SyntheticSiteClock(rows)
    raw = search(client)["construction"]["score"]
    offset = -4 if raw % 5 != 1 else 4
    monkeypatch.setattr("app.services.search_service._anonymous_offset", lambda _: offset)
    payload = search(client)
    result = payload["construction"]
    assert raw != result["score"] == _display_score(raw, offset)
    assert payload["message"] == result["message"]
    assert f"Noise risk {result['score']} " in result["message"]
    assert result["noise_risk"]["p10"] <= result["score"] <= result["noise_risk"]["p90"]
