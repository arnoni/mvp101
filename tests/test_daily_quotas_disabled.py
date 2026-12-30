import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from upstash_redis.asyncio import Redis

from app.api import routes
from app.core.config import Settings, settings
from app.schemas.search import SearchResponse
from app.services import policy_engine
from app.services.entitlement_service import EntitlementService, TierStatus
from app.services.quota_repository import QuotaRepository
from app.services.quota_service import QuotaConsumptionResult
from app.utils.rate_limits import RateLimitBackendError, RateLimitResult

SEARCH = {
    "location_input": "16.042073836414687, 108.2460061712228",
    "target": "construction",
    "turnstile_token": "verified-token",
}
REPORT = {
    "lat": 16.042074,
    "lon": 108.246006,
    "report_type": "active",
    "note": "Construction noise nearby",
    "cf_turnstile_token": "verified-token",
    "location_source": "manual_input",
}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(settings, "DAILY_QUOTAS_ENABLED", False)
    monkeypatch.setattr(settings, "RATE_LIMITING_ENABLED", True)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    identity = SimpleNamespace(tier=TierStatus.FREE, user_id=None)
    quota = QuotaRepository(None)
    quota.get_usage = AsyncMock(return_value=100)
    quota.check_and_consume = AsyncMock(return_value=(False, 0))
    redis = SimpleNamespace(
        get=AsyncMock(return_value=100), incr=AsyncMock(return_value=1), expire=AsyncMock()
    )
    app.state.quota_repo = quota
    app.state.redis = redis
    app.state.precompute_repo = None
    app.state.demand_service = SimpleNamespace(record_query=AsyncMock(return_value=True))
    app.state.query_history_repo = SimpleNamespace(log_event=AsyncMock(return_value=None))
    app.state.db_engine = MagicMock()

    @app.middleware("http")
    async def test_identity(request: Request, call_next):
        request.state.anon_id = "test-anon"
        request.state.user_id = identity.user_id
        request.state.tier = identity.tier
        request.state.daily_limit = 3
        return await call_next(request)

    async def report_result(**kwargs):
        return SearchResponse(
            construction={"score": 40, "score_source": routes.SITECLOCK_SCORE_SOURCE}
            if kwargs["request"].target != routes.SearchTarget.DEMAND else None,
            demand={"score": 20} if kwargs["request"].target == routes.SearchTarget.DEMAND else None,
            quota_remaining=kwargs["quota_remaining"],
            checks_today=kwargs["checks_today"],
            tier=kwargs["tier"],
        )

    search = AsyncMock(side_effect=report_result)
    monkeypatch.setattr(routes, "SearchService", lambda *_: SimpleNamespace(run=search))
    monkeypatch.setattr(routes, "protect_mutation", AsyncMock())
    monkeypatch.setattr(routes, "increment_input_format_stats", AsyncMock())
    monkeypatch.setattr(routes, "_emit_funnel_event", AsyncMock(return_value=True))
    rate_limits = AsyncMock(return_value=[])
    monkeypatch.setattr(routes, "check_rate_limits", rate_limits)
    verify_search = AsyncMock(return_value=True)
    verify_report = AsyncMock(return_value=True)
    monkeypatch.setattr(policy_engine, "verify_turnstile", verify_search)
    monkeypatch.setattr(policy_engine, "is_turnstile_verified", AsyncMock(return_value=False))
    monkeypatch.setattr(routes, "verify_turnstile", verify_report)
    submit = AsyncMock(return_value={"ok": True, "report_id": "test-report"})
    monkeypatch.setattr(routes, "ugc_report_submit", submit)
    consume_credit = AsyncMock(
        return_value=QuotaConsumptionResult(
            consumed=False, remaining_quota=0, reason="insufficient_quota"
        )
    )
    read_credit = AsyncMock(return_value=0)
    monkeypatch.setattr(routes, "consume_construction_credit", consume_credit)
    monkeypatch.setattr(routes, "get_or_initialize_remaining_quota", read_credit)
    db = SimpleNamespace(execute=AsyncMock(return_value=MagicMock()), commit=AsyncMock())
    monkeypatch.setattr(routes, "AsyncSession", lambda _: db_context(db))
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client, identity=identity, quota=quota, redis=redis, db=db,
            search=search, submit=submit, rate_limits=rate_limits, verify_search=verify_search,
            verify_report=verify_report, consume_credit=consume_credit, read_credit=read_credit,
        )


@pytest.fixture
def assert_no_credits():
    def check(api):
        api.quota.get_usage.assert_not_awaited()
        api.quota.check_and_consume.assert_not_awaited()
        api.redis.get.assert_not_awaited()
        api.consume_credit.assert_not_awaited()
        api.read_credit.assert_not_awaited()

    return check


@pytest.fixture
def signed_in(api):
    api.identity.user_id = str(uuid4())
    return api


@asynccontextmanager
async def db_context(db):
    yield db


def test_quota_flag_defaults_off(monkeypatch):
    monkeypatch.delenv("DAILY_QUOTAS_ENABLED", raising=False)
    assert Settings(_env_file=None).DAILY_QUOTAS_ENABLED is False


def test_anonymous_search_and_status_ignore_exhausted_daily_balance(api, assert_no_credits):
    status = api.client.get("/api/status")
    assert status.status_code == 200
    assert status.json()["can_search"] is True
    assert status.json()["turnstile_required"] is True

    response = api.client.post("/api/search", json=SEARCH)
    assert response.status_code == 200
    assert response.json()["construction"]["score"] == 40
    assert response.json()["quota"]["reason"] == "daily_quota_disabled"
    assert response.json()["quota"]["consumed"] is False
    assert response.json()["checks_today"] == 0
    api.verify_search.assert_awaited_once()
    api.rate_limits.assert_awaited_once()
    api.db.execute.assert_not_awaited()
    assert_no_credits(api)


@pytest.mark.parametrize("tier", list(TierStatus))
def test_authenticated_search_records_history_without_debit(signed_in, tier, assert_no_credits):
    api = signed_in
    api.identity.tier = tier
    response = api.client.post("/api/search", json=SEARCH)
    assert response.status_code == 200
    assert response.json()["quota"]["consumed"] is False
    (statement, params), _ = api.db.execute.await_args
    assert "INSERT INTO construction_queries" in statement.text
    assert "ON CONFLICT (user_id, fingerprint) DO NOTHING" in statement.text
    assert str(params["user_id"]) == api.identity.user_id
    api.db.commit.assert_awaited_once()
    assert_no_credits(api)


def test_premium_demand_keeps_same_location_prerequisite(signed_in, assert_no_credits):
    api = signed_in
    api.identity.tier = TierStatus.PASS_1_DAY
    api.db.execute.return_value.first.return_value = None
    demand = {**SEARCH, "target": "demand"}
    assert api.client.post("/api/search", json=demand).status_code == 422

    assert api.client.post("/api/search", json=SEARCH).status_code == 200
    _, inserted = api.db.execute.await_args.args
    api.db.execute.return_value.first.return_value = (1,)
    response = api.client.post("/api/search", json=demand)
    assert response.status_code == 200
    assert response.json()["demand"]["score"] == 20
    assert api.db.execute.await_args.args[1] == inserted
    assert_no_credits(api)


def test_search_turnstile_and_rolling_abuse_rate_limit_still_block(api, assert_no_credits):
    api.verify_search.return_value = False
    invalid = api.client.post("/api/search", json=SEARCH)
    assert invalid.status_code == 403
    assert invalid.json()["error"] == "TURNSTILE_INVALID"

    api.rate_limits.return_value = [
        RateLimitResult("/api/search", "ip", "ip", "test-ip", 20, 60, 21, False, 30)
    ]
    limited = api.client.post("/api/search", json=SEARCH)
    assert limited.status_code == 429
    assert limited.json()["error"] == "RATE_LIMITED"
    api.search.assert_not_awaited()
    assert_no_credits(api)


def test_production_abuse_limiter_outage_still_fails_closed(api, monkeypatch, assert_no_credits):
    monkeypatch.setattr(settings, "ENV", "production")
    api.rate_limits.side_effect = RateLimitBackendError(
        dimension="ip", error=RuntimeError("rate limiter unavailable")
    )
    response = api.client.post("/api/search", json=SEARCH)
    assert response.status_code == 503
    assert response.json()["error"] == "RATE_LIMIT_UNAVAILABLE"
    api.search.assert_not_awaited()
    assert_no_credits(api)


def test_report_ignores_daily_cap_but_keeps_verification_and_attempt_limit(api, assert_no_credits):
    created = api.client.post("/api/user-reports", json=REPORT)
    assert created.status_code == 200
    assert created.json()["status"] == "report_created"

    api.verify_report.return_value = False
    invalid = api.client.post("/api/user-reports", json=REPORT)
    assert invalid.status_code == 403
    assert invalid.json()["code"] == "TURNSTILE_FAILED"

    api.redis.incr.return_value = 11
    limited = api.client.post("/api/user-reports", json=REPORT)
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "USER_REPORT_RATE_LIMITED"
    assert all(call.args[0].startswith("rate_limit:user_reports:attempts:") for call in api.redis.incr.await_args_list)
    api.submit.assert_awaited_once()
    assert_no_credits(api)


def test_flag_restores_daily_search_and_report_caps(api, monkeypatch):
    monkeypatch.setattr(settings, "DAILY_QUOTAS_ENABLED", True)
    search = api.client.post("/api/search", json=SEARCH)
    assert search.status_code == 429
    assert search.json()["error"] == "FREE_DAILY_QUOTA_EXCEEDED"
    api.quota.get_usage.assert_awaited_once()
    api.search.assert_not_awaited()

    report = api.client.post("/api/user-reports", json=REPORT)
    assert report.status_code == 429
    assert report.json()["detail"]["code"] == "DAILY_REPORT_QUOTA_EXCEEDED"
    api.redis.get.assert_awaited_once()
    api.submit.assert_not_awaited()


def test_flag_restores_authenticated_credit_checks(signed_in, monkeypatch):
    api = signed_in
    api.identity.tier = TierStatus.SIMULATED_PAID
    monkeypatch.setattr(settings, "DAILY_QUOTAS_ENABLED", True)
    response = api.client.post("/api/search", json=SEARCH)
    assert response.status_code == 402
    assert response.json()["error"] == "quota_exceeded"
    api.consume_credit.assert_awaited_once()


@pytest.mark.parametrize("quotas_enabled", [False, True])
def test_entitlement_expiry_downgrades_access_and_only_resets_enabled_credits(
    monkeypatch, quotas_enabled
):
    monkeypatch.setattr(settings, "DAILY_QUOTAS_ENABLED", quotas_enabled)
    redis = Redis(url="https://redis.example.invalid", token="unused")
    redis.get = AsyncMock(return_value=json.dumps({"tier": "SIMULATED_PAID", "expires_at": 1}))
    redis.delete = AsyncMock()
    event = AsyncMock()
    reset_quota = AsyncMock()
    monkeypatch.setattr(EntitlementService, "_insert_funnel_event", event)
    monkeypatch.setattr(EntitlementService, "reset_remaining_quota_on_expiry", reset_quota)

    entitlement = asyncio.run(EntitlementService.get_tier(str(uuid4()), redis, None))
    assert entitlement.tier == TierStatus.FREE
    redis.delete.assert_awaited_once()
    expected_events = ["tier_downgraded_simulated_paid_to_free"]
    if quotas_enabled:
        expected_events = ["quota_expired", *expected_events, "quota_reset"]
        reset_quota.assert_awaited_once()
    else:
        reset_quota.assert_not_awaited()
    assert [call.kwargs["event_name"] for call in event.await_args_list] == expected_events
