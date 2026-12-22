"""Run with uv run --with playwright python -m pytest tests/browser_location_picker.py

Requires local Chrome. No external maps, verification, or report services are contacted.
"""

from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
from playwright.sync_api import expect, sync_playwright

from app.api.routes import router
from app.services.i18n import LANG_META, get_translations

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("lang", LANG_META)
def test_pick_and_change_location(lang):
    labels = get_translations(lang)
    api = FastAPI()
    api.include_router(router, prefix="/api")
    template = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=True)
    html = template.get_template("index.html").render(
        t=labels, LANG_META=LANG_META, settings={}, initial_turnstile_required=True,
        turnstile_site_key="test", current_lang=lang,
    )
    tiles = []
    parsed_pins = []
    searches = []
    reports = []
    errors = []
    unavailable = True

    def respond(route):
        url = urlsplit(route.request.url)
        if url.hostname == "tile.openstreetmap.org":
            tiles.append(url.path)
            if unavailable:
                route.abort()
                return
            route.fulfill(
                content_type="image/svg+xml", headers={"Access-Control-Allow-Origin": "*"},
                body='<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>',
            )
        elif url.hostname != "picker.test":
            route.abort()
        elif url.path == "/":
            route.fulfill(content_type="text/html", body=html)
        elif url.path.startswith("/static/"):
            route.fulfill(path=ROOT / "public" / url.path.lstrip("/"))
        elif url.path == "/api/parse-location":
            payload = route.request.post_data_json
            response = client.post(url.path, json=payload)
            result = response.json()
            if result.get("ok") and result["normalized"]["input_kind"] == "decimal_pair":
                point = result["normalized"]
                parsed_pins.append((payload["location_input"], point["latitude"], point["longitude"]))
            route.fulfill(status=response.status_code, json=result)
        elif url.path == "/api/search":
            searches.append(route.request.post_data_json)
            route.fulfill(json={"construction": {"score": 40, "message": "Checked"}})
        elif url.path == "/api/user-reports":
            reports.append(route.request.post_data_json)
            route.fulfill(json={"status": "report_created"})
        else:
            route.abort()

    with TestClient(api) as client, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(
            viewport={"width": 375, "height": 740}, is_mobile=True, has_touch=True,
            user_agent=pw.devices["Pixel 5"]["user_agent"],
        )
        page.set_default_timeout(4000)
        page.on("pageerror", errors.append)
        page.route("**/*", respond)
        page.add_init_script("""window.turnstile = {
          render(el, opts) { opts.callback('test-token'); return el.id; },
          reset() {}, remove() {}
        }""")
        page.goto("https://picker.test/")
        expect(page.locator("html")).to_have_attribute("lang", lang)
        hero = page.locator("#locationInput")
        report = page.locator("#reportLocationInput")
        action = page.locator("#mainActionBtn")
        expect(hero).to_have_attribute("placeholder", labels["placeholder"])
        expect(report).to_have_attribute("placeholder", labels["location_placeholder"])
        expect(page.locator(".map-trigger")).to_have_text([labels["map_pick"]] * 2)
        hero.tap()
        options = page.locator("#pickerOptions summary")
        links = page.locator(".map-shortcuts")
        expect(page.locator("#pickerOpenMap")).to_be_focused()
        expect(page.locator("#pickerTitle")).to_have_text(labels["map_pick"])
        expect(page.locator("#pickerClose")).to_have_accessible_name(labels["modal_close"])
        expect(page.locator("#pickerBenefit")).to_have_text(labels["map_benefit"])
        expect(page.locator("#pickerPrivacy")).to_have_text(labels["map_privacy"])
        expect(options).to_have_text(labels["map_options"])
        expect(page.locator("#pickerOpenMap")).to_have_accessible_name(labels["map_drop"])
        coverage = page.locator("#pickerCoverage")
        expect(coverage).to_be_visible()
        expect(coverage).to_have_text(labels["map_coverage"])
        expect(links).to_be_hidden()
        expect(page.locator("#pickerManual")).to_have_count(0)
        options.tap()
        expect(page.locator("#pickerAndroid")).to_be_visible()
        expect(page.locator("#pickerAndroid")).to_contain_text(labels["map_android"])
        expect(page.locator("#pickerOptions p")).to_have_text(
            [labels["map_copy"], labels["map_manual_hint"]]
        )
        expect(links.get_by_text(labels["map_google"])).to_be_visible()
        expect(links.get_by_text(labels["map_apple"])).to_be_visible()
        options.tap()
        expect(links).to_be_hidden()
        assert not tiles
        page.tap("#pickerOpenMap")
        expect(page.locator("#pickerError")).to_be_visible()
        expect(page.locator("#pickerError")).to_have_text(labels["map_error"])
        expect(page.locator("#pickerHint")).to_have_text(labels["map_hint"])
        expect(page.locator("#pickerConfirm")).to_have_text(labels["map_confirm"])
        expect(page.locator("#pickerBack")).to_have_text(labels["map_options"])
        page.tap("#pickerMap")
        expect(page.locator("#pickerConfirm")).to_be_disabled()
        page.tap("#pickerBack")
        unavailable = False
        expect(links).to_be_visible()
        page.tap("#pickerClose")
        expect(hero).to_be_focused()
        hero.fill("invalid")
        expect(page.locator("#coordError")).to_have_text(labels["error_location_input"])
        hero.fill("10.7769, 106.7009")
        expect(page.locator("#coordError")).to_have_text(labels["error_location_not_supported"])
        hero.fill("https://www.google.com/maps?q=16.0544,108.2022")
        expect(action).to_be_enabled()
        hero.clear()
        expect(action).to_be_disabled()
        hero.tap()
        expect(links).to_be_hidden()
        page.tap("#pickerOpenMap")
        page.wait_for_selector("#pickerMap .leaflet-tile-loaded")
        expect(page.locator("#pickerConfirm")).to_be_disabled()
        for direction in ("in", "out"):
            zoom = page.locator(f".leaflet-control-zoom-{direction}")
            expect(zoom).to_have_accessible_name(labels[f"map_zoom_{direction}"])
        expect(page.locator(".leaflet-control-attribution a")).to_have_text(labels["map_contributors"])
        hint = page.locator("#pickerHint")
        expect(hint).to_have_text(labels["map_hint"])
        for level in range(14, 18):
            page.locator(".leaflet-control-zoom-in").click(delay=350)
            page.wait_for_selector(f'#pickerMap img[src*="/{level}/"].leaflet-tile-loaded')
        expect(hint).to_have_text(labels["map_hint_place"])
        page.locator(".leaflet-control-zoom-out").click()
        expect(hint).to_have_text(labels["map_hint"])
        page.tap("#pickerMap")
        expect(hint).to_have_text(labels["map_hint_check"])
        page.tap("#pickerConfirm")
        expect(action).to_be_enabled()
        original = hero.input_value()
        assert parsed_pins == [(original, *map(float, original.split(",")))]
        _, lat, lon = parsed_pins[0]
        assert abs(lat - 16.0544) < 0.0005 and abs(lon - 108.2022) < 0.0005
        expect(page.locator("#parsedPreview")).to_contain_text(labels["parsed_as"])
        expect(page.locator("#parsedPreview")).to_contain_text(original)
        page.evaluate("window.onTurnstileExpired()")
        expect(action).to_be_disabled()
        page.evaluate("window.onTurnstileSuccess('new-test-token')")
        expect(action).to_be_enabled()
        action.tap()
        expect(page.locator("#constructionMessage")).to_have_text("Checked")
        assert searches[0]["target"] == "construction"
        assert (searches[0]["location_input"], searches[0]["lat"], searches[0]["lon"]) == parsed_pins[0]
        expect(page.locator("#reportBtn")).to_have_accessible_name(labels["report"])
        if lang == "en":
            page.locator("#constructionMessage").evaluate("el => el.style.minHeight = '1600px'")
            for width, height in [(320, 568), (568, 320), (375, 740)]:
                page.set_viewport_size({"width": width, "height": height})
                verify_launcher(page)
            assert len(searches) == 1 and not reports
        page.tap("#reportBtn")
        expect(report).to_have_value(original)
        page.fill("#reportNote", "Construction near the entrance")
        page.tap('[data-location-field="reportLocationInput"]')
        page.tap("#pickerOpenMap")
        page.wait_for_selector(".picker-pin")
        expect(hint).to_have_text(labels["map_hint_check"])
        page.keyboard.press("Escape")
        expect(report).to_have_value(original)
        report.clear()
        page.tap("#reportSubmitBtn")
        expect(page.locator("#reportError")).to_be_visible()
        assert not reports
        report.tap()
        expect(coverage).to_be_visible()
        expect(page.locator("#pickerOpenMap")).to_have_accessible_name(labels["map_drop"])
        expect(links).to_be_hidden()
        options.tap()
        expect(links).to_be_visible()
        page.tap("#pickerClose")
        expect(report).to_be_focused()
        report.fill("10.7769, 106.7009")
        expect(page.locator("#reportLocationError")).to_have_text(labels["error_location_not_supported"])
        report.clear()
        page.tap('[data-location-field="reportLocationInput"]')
        expect(links).to_be_hidden()
        page.tap("#pickerOpenMap")
        page.wait_for_selector("#pickerMap .leaflet-tile-loaded")
        expect(hint).to_have_text(labels["map_hint"])
        page.tap("#pickerMap", position={"x": 210, "y": 180})
        page.tap("#pickerConfirm")
        page.wait_for_function("!!window.App.state.report.locationParsed")
        changed = report.input_value()
        assert changed != original
        assert len(parsed_pins) == 2
        assert parsed_pins[1] == (changed, *map(float, changed.split(",")))
        expect(hero).to_have_value(original)
        page.tap("#reportSubmitBtn")
        expect(page.locator("#reportSuccessState")).to_be_visible()
        assert [reports[0]["lat"], reports[0]["lon"]] == list(map(float, changed.split(",")))
        assert reports[0]["note"] == "Construction near the entrance"
        assert not errors
        if lang == "en":
            desktop = browser.new_page(viewport={"width": 1280, "height": 800})
            desktop.route("**/*", respond)
            desktop.goto("https://picker.test/")
            verify_launcher(desktop)
        browser.close()


def verify_launcher(page):
    button = page.locator("#reportBtn")
    expect(button).to_have_count(1)
    for fraction in (0, 0.5, 1, 0.5):
        position = page.evaluate("""async fraction => {
          scrollTo(0, fraction * (document.documentElement.scrollHeight - innerHeight));
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          return scrollY;
        }""", fraction)
        box = button.bounding_box()
        assert abs(box["y"] + box["height"] + 16 - page.viewport_size["height"]) <= 2
        assert abs(box["x"] * 2 + box["width"] - page.viewport_size["width"]) <= 2
        assert box["x"] >= 16 and box["height"] >= 48
        if fraction == 1:
            assert page.locator("#aboutBtn").evaluate("el => el.getBoundingClientRect().bottom") < box["y"]
    button.click()
    page.locator(".report-cancel").click()
    expect(button).to_be_focused()
    assert page.evaluate("scrollY") == position
    button.click()
    page.keyboard.press("Escape")
    expect(button).to_be_focused()
