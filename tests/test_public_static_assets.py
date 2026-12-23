import asyncio
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from jinja2 import Template
from starlette.requests import Request

from app.services.i18n import LANG_META, TRANSLATIONS

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_STATIC = ROOT / "public" / "static"
MAIN_PY = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
INDEX_HTML = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
LEGAL_BASE_HTML = (ROOT / "templates" / "legal" / "base.html").read_text(encoding="utf-8")
APP_JS = (PUBLIC_STATIC / "app.js").read_text(encoding="utf-8")
SW_JS = (PUBLIC_STATIC / "sw.js").read_text(encoding="utf-8")
VERCEL_JSON = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))


def test_required_static_assets_live_under_public_static():
    for relative in [
        "app.css",
        "app.js",
        "legal.css",
        "sw.js",
        "offline.html",
        "privacy.html",
        "graphics/DillDrill_banner_selected.svg",
        "images/site_01.jpg",
    ]:
        assert (PUBLIC_STATIC / relative).is_file()


def test_static_service_worker_and_root_offline_page_are_public_files():
    assert (ROOT / "public" / "offline.html").is_file()
    assert (PUBLIC_STATIC / "sw.js").is_file()
    assert (ROOT / "public" / "offline.html").read_bytes() == (
        PUBLIC_STATIC / "offline.html"
    ).read_bytes()


def test_browser_asset_urls_remain_unchanged():
    assert "/static/app.css" in INDEX_HTML
    assert "/static/app.js" in INDEX_HTML
    assert "/static/app.css" in LEGAL_BASE_HTML
    assert "/static/legal.css" in LEGAL_BASE_HTML
    assert "/static/graphics/DillDrill_banner_selected.svg" in SW_JS
    assert '"public", "static"' in MAIN_PY


def test_static_dir_resolution_falls_back_when_public_static_missing(tmp_path):
    from app.main import _resolve_static_dir

    legacy_static = tmp_path / "static"
    legacy_static.mkdir()

    assert _resolve_static_dir(str(tmp_path)) == str(legacy_static)


def test_static_dir_resolution_prefers_public_static(tmp_path):
    from app.main import _resolve_static_dir

    public_static = tmp_path / "public" / "static"
    legacy_static = tmp_path / "static"
    public_static.mkdir(parents=True)
    legacy_static.mkdir()

    assert _resolve_static_dir(str(tmp_path)) == str(public_static)


def test_browser_icon_asset_is_present_under_public_root():
    public_icon = ROOT / "public" / "dilldrill_new_logo_2026.png"

    assert public_icon.is_file()
    assert public_icon.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_templates_reference_public_png_logo_without_missing_favicons():
    active_templates = [INDEX_HTML, LEGAL_BASE_HTML]

    for template in active_templates:
        assert (
            '<link rel="icon" type="image/png" href="/dilldrill_new_logo_2026.png">'
            in template
        )
        assert '<link rel="apple-touch-icon" href="/dilldrill_new_logo_2026.png">' in template
        assert "/favicon.ico" not in template


def test_homepage_open_graph_metadata_is_present():
    homepage = Template(INDEX_HTML, autoescape=True).render(
        t=TRANSLATIONS["en"], current_lang="en", LANG_META=LANG_META, settings={}
    )
    assert '<meta property="og:title" content="DillDrill">' in INDEX_HTML
    assert (
        '<meta property="og:description" content="Check construction now, sleep better later.">'
        in homepage
    )
    assert (
        '<meta property="og:image" '
        'content="https://dilldrill.com/dilldrill_new_logo_2026.png">' in INDEX_HTML
    )


def test_favicon_redirect_does_not_clobber_fastapi_request_paths():
    redirects = VERCEL_JSON.get("redirects", [])

    assert redirects[0] == {
        "source": "/favicon.ico",
        "destination": "/dilldrill_new_logo_2026.png",
        "permanent": True,
    }
    assert VERCEL_JSON.get("rewrites", []) == []
    assert '@app.get("/", response_class=HTMLResponse)' in MAIN_PY


def test_fastapi_no_longer_has_204_favicon_route():
    assert '@app.get("/favicon.ico"' not in MAIN_PY
    assert "async def favicon" not in MAIN_PY
    assert "Response(status_code=204)" not in MAIN_PY


def test_service_worker_and_offline_urls_stay_stable():
    assert '@app.get("/sw.js"' in MAIN_PY
    assert '@app.get("/offline.html"' in MAIN_PY
    assert 'os.path.join(static_dir, "sw.js")' in MAIN_PY
    assert 'os.path.join(static_dir, "offline.html")' in MAIN_PY
    assert "navigator.serviceWorker.register" not in APP_JS
    assert "'/offline.html'" in SW_JS


@pytest.mark.parametrize(
    ("handler_name", "path", "detail"),
    [
        ("service_worker", "/sw.js", "service worker unavailable"),
        ("offline", "/offline.html", "offline page unavailable"),
    ],
)
def test_root_static_handlers_guard_missing_static_dir(
    monkeypatch, handler_name, path, detail
):
    from app import main

    monkeypatch.setattr(main, "static_dir", None)
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
            "scheme": "http",
            "root_path": "",
        }
    )

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(getattr(main, handler_name)(request))

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == detail
