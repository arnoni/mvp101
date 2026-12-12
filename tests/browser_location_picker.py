"""Run with uv run --with playwright python -m pytest tests/browser_location_picker.py

Requires local Chrome. No external maps, verification, or report services are contacted.
"""

from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
from playwright.sync_api import expect, sync_playwright

from app.api.routes import router
from app.services.i18n import LANG_META, get_translations

ROOT = Path(__file__).resolve().parents[1]


def test_pick_and_change_location():
    api = FastAPI()
    api.include_router(router, prefix="/api")
    template = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=True)
    html = template.get_template("index.html").render(
        t=get_translations(), LANG_META=LANG_META, settings={}, initial_turnstile_required=True,
        turnstile_site_key="test", current_lang="en",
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
        hero = page.locator("#locationInput")
        report = page.locator("#reportLocationInput")
        action = page.locator("#mainActionBtn")
        hero.tap()
        options = page.locator("#pickerOptions summary")
        links = page.locator(".map-shortcuts")
        expect(page.locator("#pickerOpenMap")).to_be_focused()
        expect(page.locator("#pickerOpenMap")).to_have_accessible_name("Drop a pin on the map")
        coverage = page.locator("#pickerCoverage")
        expect(coverage).to_be_visible()
        expect(coverage).to_have_text("We currently cover Da Nang only. More cities are planned.")
        expect(links).to_be_hidden()
        expect(page.locator("#pickerManual")).to_have_count(0)
        options.tap()
        expect(page.locator("#pickerAndroid")).to_be_visible()
        expect(links.get_by_text("Google Maps")).to_be_visible()
        expect(links.get_by_text("Apple Maps")).to_be_visible()
        options.tap()
        expect(links).to_be_hidden()
        assert not tiles
        page.tap("#pickerOpenMap")
        expect(page.locator("#pickerError")).to_be_visible()
        page.tap("#pickerMap")
        expect(page.locator("#pickerConfirm")).to_be_disabled()
        page.tap("#pickerBack")
        unavailable = False
        expect(links).to_be_visible()
        page.tap("#pickerClose")
        expect(hero).to_be_focused()
        hero.fill("https://www.google.com/maps?q=16.0544,108.2022")
        expect(action).to_be_enabled()
        hero.clear()
        expect(action).to_be_disabled()
        hero.tap()
        expect(links).to_be_hidden()
        page.tap("#pickerOpenMap")
        page.wait_for_selector("#pickerMap .leaflet-tile-loaded")
        expect(page.locator("#pickerConfirm")).to_be_disabled()
        page.tap("#pickerMap")  # A new selection starts at the center of Da Nang.
        page.tap("#pickerConfirm")
        expect(action).to_be_enabled()
        original = hero.input_value()
        assert parsed_pins == [(original, *map(float, original.split(",")))]
        _, lat, lon = parsed_pins[0]
        assert abs(lat - 16.0544) < 0.0005 and abs(lon - 108.2022) < 0.0005
        expect(page.locator("#parsedPreview")).to_contain_text(original)
        page.evaluate("window.onTurnstileExpired()")
        expect(action).to_be_disabled()
        page.evaluate("window.onTurnstileSuccess('new-test-token')")
        expect(action).to_be_enabled()
        action.tap()
        expect(page.locator("#constructionMessage")).to_have_text("Checked")
        assert searches[0]["target"] == "construction"
        assert (searches[0]["location_input"], searches[0]["lat"], searches[0]["lon"]) == parsed_pins[0]
        page.tap("#reportBtn")
        expect(report).to_have_value(original)
        page.fill("#reportNote", "Construction near the entrance")
        page.tap('[data-location-field="reportLocationInput"]')
        page.tap("#pickerOpenMap")
        page.wait_for_selector(".picker-pin")
        page.keyboard.press("Escape")
        expect(report).to_have_value(original)
        report.clear()
        page.tap("#reportSubmitBtn")
        expect(page.locator("#reportError")).to_be_visible()
        assert not reports
        report.tap()
        expect(coverage).to_be_visible()
        expect(page.locator("#pickerOpenMap")).to_have_accessible_name("Drop a pin on the map")
        expect(links).to_be_hidden()
        options.tap()
        expect(links).to_be_visible()
        page.tap("#pickerClose")
        expect(report).to_be_focused()
        page.tap('[data-location-field="reportLocationInput"]')
        expect(links).to_be_hidden()
        page.tap("#pickerOpenMap")
        page.wait_for_selector("#pickerMap .leaflet-tile-loaded")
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
        browser.close()
