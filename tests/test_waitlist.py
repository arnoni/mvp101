from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.api import waitlist
from app.main import app


@pytest.mark.parametrize("interests", [
    ["quiet_nearby", "newly_built_property"],
    ["high_demand_nearby"],
    ["quiet_nearby", "newly_built_property", "high_demand_nearby"],
    [],
    None,
])
def test_waitlist_requires_consent_and_fresh_verification(monkeypatch, interests):
    engine = object()
    verify = AsyncMock(return_value=False)
    save = AsyncMock()

    async def get_engine():
        return engine

    monkeypatch.setitem(app.dependency_overrides, waitlist.get_waitlist_engine, get_engine)
    monkeypatch.setattr(waitlist, "verify_turnstile", verify)
    monkeypatch.setattr(waitlist, "save_waitlist_signup", save)
    client = TestClient(app)
    payload = {
        "email": "Visitor@example.com",
        "consent": True,
        "turnstile_token": "test-token",
    }
    if interests is not None:
        payload["interests"] = interests

    invalid = client.post("/api/waitlist", json={**payload, "consent": False})
    assert invalid.status_code == 422
    assert payload["email"] not in invalid.text
    assert payload["turnstile_token"] not in invalid.text
    assert client.post("/api/waitlist", json={**payload, "phone": "123"}).status_code == 422
    assert client.post("/api/waitlist", json={**payload, "email": ""}).status_code == 422
    assert client.post("/api/waitlist", json={**payload, "interests": ["unknown"]}).status_code == 422
    verify.assert_not_awaited()

    denied = client.post("/api/waitlist", json=payload)
    assert denied.status_code == 403
    assert verify.await_args.kwargs["use_cache"] is False
    save.assert_not_awaited()

    verify.return_value = True
    joined = client.post("/api/waitlist", json=payload)
    assert joined.status_code == 200
    assert joined.json() == {"joined": True}
    save.assert_awaited_once_with(
        engine,
        email="visitor@example.com",
        quiet_nearby="quiet_nearby" in (interests or ()),
        newly_built_property="newly_built_property" in (interests or ()),
        high_demand_nearby="high_demand_nearby" in (interests or ()),
    )
