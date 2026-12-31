from pathlib import Path

APP_JS = Path("public/static/app.js").read_text(encoding="utf-8")


def test_frontend_search_errors_use_product_copy_and_observability_events():
    assert "Request failed with HTTP" not in APP_JS
    assert "productSearchErrorMessage" in APP_JS
    assert "Search is unavailable right now. Please try again later." in APP_JS
    assert "Too many requests. Please wait a moment and try again." in APP_JS
    assert "Verification failed. Please try again." in APP_JS
    assert "Service temporarily busy. Please try again in a moment." in APP_JS
    assert "search_unstructured_backend_error" in APP_JS
    assert "search_quota_exceeded" in APP_JS
    assert "search_rate_limited" in APP_JS
    assert "search_throttled" in APP_JS


def test_ui_does_not_explain_daily_quotas():
    from app.services.i18n import TRANSLATIONS

    template = Path("templates/index.html").read_text(encoding="utf-8")
    privacy = Path("public/static/privacy.html").read_text(encoding="utf-8")
    assert "uiReportLimit" not in APP_JS
    assert 'if (code === "FREE_DAILY_QUOTA_EXCEEDED") { captureEvent' not in APP_JS
    assert "data-ui-report-limit" not in template
    assert "device quota" not in privacy
    removed_keys = {
        "waitlist_quota", "ui_report_limit", "daily_usage", "remaining_checks",
        "about_support", "support_body", "limit_rate_limited",
    }
    for translations in TRANSLATIONS.values():
        assert not removed_keys & translations.keys()
        assert "tomorrow" not in translations["ui_quota"].lower()


def test_frontend_search_has_single_in_flight_guard_and_token_payload_block():
    assert "let searchRequestInFlight = false;" in APP_JS
    assert "if (searchRequestInFlight || state.hero.searchRequestInFlight)" in APP_JS
    assert "search_payload_missing_token" in APP_JS
    assert "turnstile_verified" in APP_JS
    assert "const payload = searchPayload(\"construction\");" in APP_JS
