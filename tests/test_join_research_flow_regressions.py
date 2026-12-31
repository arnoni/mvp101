from pathlib import Path


def test_main_page_and_user_access_open_waitlist():
    app_js = Path("public/static/app.js").read_text(encoding="utf-8")
    for button in ("explorePremiumBtn", "userUpgradeBtn"):
        assert f'$("{button}")?.addEventListener("click", () => openModal("premiumWaitlistLayer"))' in app_js


def test_locked_demand_opens_waitlist():
    app_js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert 'if (!access.demandAllowed || access.tier === "free") { openModal("premiumWaitlistLayer")' in app_js
    assert "productSearchErrorMessage(code)" in app_js


def test_empty_location_is_not_sent_as_zero_or_simulated_report():
    app_js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert 'location_input: $("locationInput")?.value || ""' in app_js
    assert "lat: parsed.lat" in app_js
    assert "lon: parsed.lng" in app_js
    assert "Demand analyzed (Fallback)" not in app_js
    assert "Simulated Analysis (Network Fallback)" not in app_js
