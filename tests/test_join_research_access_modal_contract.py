import re
from pathlib import Path

from app.services.i18n import LANG_META, get_translations


def test_waitlist_offers_three_independent_features_and_email_only():
    template = Path("templates/index.html").read_text(encoding="utf-8")
    form = template.split('id="premiumWaitlistForm"', 1)[1].split("</form>", 1)[0]
    for interest in ("quiet_nearby", "newly_built_property", "high_demand_nearby"):
        assert f'type="checkbox" name="interests" value="{interest}"' in form
    assert 'type="email" name="email"' in form
    assert 'type="tel"' not in form


def test_legacy_registration_and_resend_are_unavailable_in_frontend():
    template = Path("templates/index.html").read_text(encoding="utf-8")
    app_js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert 'id="supportModalLayer"' not in template
    assert 'id="resendLinkBtn"' not in template
    assert "/api/billing/unlock-intent" not in app_js
    assert "/api/auth/magic-link" not in app_js
    assert 'apiPost("/api/waitlist"' in app_js


def test_waitlist_copy_exists_in_each_supported_language():
    template = Path("templates/index.html").read_text(encoding="utf-8")
    keys = set(re.findall(r"t\.(waitlist_\w+)", template))
    assert "waitlist_demand" in keys
    for locale in LANG_META:
        translations = get_translations(locale)
        assert all(translations.get(key) for key in keys), locale


def test_waitlist_close_clears_form_and_aborts_pending_request():
    app_js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert 'modals: { active: null }' in app_js
    assert 'el.dispatchEvent(new CustomEvent("modal:close"' in app_js
    assert "onClose: resetWaitlistModal" in app_js
    reset = app_js.split("function resetWaitlistModal()", 1)[1].split("async function", 1)[0]
    assert "waitlistRequest?.abort()" in reset
    assert "form.reset()" in reset


def test_auth_magic_landing_accepts_request_object_for_cookie_and_state_reads():
    auth_py = Path("app/api/auth.py").read_text(encoding="utf-8")
    assert "async def magic_landing(" in auth_py
    assert "request: Request," in auth_py
