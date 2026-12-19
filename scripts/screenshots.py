# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.0"]
# ///
"""Regenerate the documentation screenshots from a disposable Home Assistant instance."""

import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import APIRequestContext, Browser, Locator, Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs/images"
HEATING = "calendar.nest_thermostat_heating_schedule"
LOCK = {"temperature_lock_low": 19, "temperature_lock_high": 22, "temperature_lock_pin_set": True}
THEMES = [
    {"id": "stock", "label": "Stock", "source": "bundled"},
    {"id": "paper", "label": "Paper dial", "source": "managed", "version": "1.2.0", "can_rollback": True},
    {"id": "minimal", "label": "Minimal", "source": "local"},
]
THEME_STATE = {"theme": "Stock", "themes": THEMES}
# The screen settings, maintenance bands and temperature rounding the example thermostat reports.
SETTINGS = {
    "screen_brightness": 66,
    "screen_brightness_auto": True,
    "screen_timeout": 30,
    "screen_always_on": False,
    "heat_band": 0.39,
    "heat_band_auto": True,
    "cool_band": 0.3,
    "cool_band_auto": False,
    "stock_temperature_rounding": True,
}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def heating_week(mode):
    week = {}
    for day in DAYS:
        weekend = day in ("sat", "sun")
        times = ["08:00", "13:00", "17:30", "23:00"] if weekend else ["06:30", "08:30", "17:00", "22:30"]
        if mode == "range":
            if weekend:
                times = ["08:00", "23:00"] if day == "sat" else ["06:15", "20:45"]
            ranges = [(20.5, 24), (17, 26)] if weekend else [(20, 24), (16, 28), (20.5, 24), (17, 26)]
            week[day] = [dict(time=t, low=low, high=high) for t, (low, high) in zip(times, ranges, strict=True)]
        else:
            temps = [20.5, 19.5, 21, 16] if weekend else [20, 17, 20.5, 16]
            if mode == "cool":
                temps = [24, 23, 23.5, 25] if weekend else [24, 28, 23.5, 25]
            week[day] = [dict(time=t, temp=temp) for t, temp in zip(times, temps, strict=True)]
    return {"mode": mode, "days": week}


def publish(compose, topic, payload):
    message = payload if isinstance(payload, str) else json.dumps(payload)
    subprocess.run(
        [*compose, "exec", "-T", "mqtt", "mosquitto_pub", "-r", "-t", f"nestlocal/preview/{topic}", "-m", message],
        check=True,
    )


def onboard(api: APIRequestContext, url: str):
    client = url + "/"
    user = dict(name="Preview", username="preview", password=secrets.token_urlsafe(), language="en", client_id=client)
    code = api.post("/api/onboarding/users", data=user, fail_on_status_code=True).json()["auth_code"]
    tokens = api.post(
        "/auth/token", form=dict(grant_type="authorization_code", code=code, client_id=client), fail_on_status_code=True
    ).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    for step in ("core_config", "analytics", "integration"):
        body = dict(client_id=client, redirect_uri=client) if step == "integration" else {}
        api.post(f"/api/onboarding/{step}", data=body, headers=headers, fail_on_status_code=True)
    return dict(**tokens, hassUrl=url, clientId=client, expires=(time.time() + tokens["expires_in"]) * 1000)


def wait_for_item(page, command, key, value):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        items = page.evaluate("type => document.querySelector('home-assistant').hass.callWS({type})", command)
        for item in items:
            if item.get(key) == value:
                return item
        time.sleep(0.25)
    raise TimeoutError(f"{command} did not return {value}")


def prepare(api, page, compose):
    flow_url = "/api/config/config_entries/flow"
    flow = api.post(flow_url, data={"handler": "mqtt"}, fail_on_status_code=True).json()
    broker = dict(broker="mqtt", port=1883, other_settings=dict(set_client_cert=False, set_ca_cert="off"))
    result = api.post(f"{flow_url}/{flow['flow_id']}", data=broker, fail_on_status_code=True).json()
    if result["type"] != "create_entry":
        raise RuntimeError(f"MQTT setup failed: {result.get('errors')}")
    publish(compose, "availability", "online")
    publish(compose, "state", {"schedules": True, "temperature_lock": True, **LOCK, **THEME_STATE, **SETTINGS})
    publish(
        compose, "theme_install/inventory", {"protocol": 1, "chunk_size": 16384, "active": "stock", "themes": THEMES}
    )
    weekday = [dict(on="06:00", off="07:30"), dict(on="17:30", off="19:00")]
    weekend = [dict(on="07:30", off="09:00"), dict(on="18:00", off="19:30")]
    publish(compose, "hot_water_times", {"days": {day: weekend if day in ("sat", "sun") else weekday for day in DAYS}})
    publish(compose, "heating_times", heating_week("heat"))
    flow = wait_for_item(page, "config_entries/flow/progress", "handler", "unfr0zen")
    api.post(f"{flow_url}/{flow['flow_id']}", data={}, fail_on_status_code=True)
    for entity, state, attrs in [
        ("switch.preview_water_schedule", "on", {}),
        ("binary_sensor.preview_water_active", "on", {}),
        ("select.preview_boost", "off", {"options": ["off", "30", "60", "120"]}),
    ]:
        api.post(f"/api/states/{entity}", data=dict(state=state, attributes=attrs), fail_on_status_code=True)
    wait_for_item(page, "config/entity_registry/list", "entity_id", HEATING)


def screenshot(target: Locator, path: Path):
    target.scroll_into_view_if_needed()
    target.evaluate("el => el.setAttribute('data-screenshot', '')")
    target.page.evaluate("document.fonts.ready")
    target.page.mouse.move(0, 0)
    target.screenshot(
        path=path,
        animations="disabled",
        omit_background=True,
        style="""body { visibility: hidden; background: transparent !important }
                 html { background: transparent !important }
                 [data-screenshot] { visibility: visible; box-shadow: none !important }
                 dialog::backdrop { background: transparent !important; backdrop-filter: none !important }""",
    )
    target.evaluate("el => el.removeAttribute('data-screenshot')")


def capture(page: Page, api, compose, theme, output):
    def shot(target, name):
        screenshot(target, output / f"{name}-{theme}.png")

    def expect_white(target):
        expect(target).to_have_css("color", "rgb(255, 255, 255)")

    with page.context.new_page() as preview:
        preview.set_viewport_size({"width": 1400, "height": 960})
        preview.clock.set_fixed_time("2026-11-22T18:00:00Z")
        preview.goto("/unfr0zen")
        panel = preview.locator("unfr0zen-panel")
        expect(panel.locator(".room")).to_have_count(1)
        panel.evaluate((ROOT / "scripts/screenshots/panel.js").read_text())
        expect(panel.locator(".spark svg")).to_have_count(5)
        for width in (2000, 1024, 390, 1400):
            preview.set_viewport_size({"width": width, "height": 960})
            # The layout settles after the resize: measured until aligned, for up to 5 s.
            for _ in range(50):
                first_tab = panel.locator("nav button").first.bounding_box()
                first_card = panel.locator(".room").first.bounding_box()
                if abs(first_tab["x"] - first_card["x"]) < 1:
                    break
                preview.wait_for_timeout(100)
            assert abs(first_tab["x"] - first_card["x"]) < 1, (width, first_tab["x"], first_card["x"])
            if width == 390:
                assert panel.locator("nav").evaluate("el => el.scrollWidth > el.clientWidth")
        brand = panel.locator(".brand")
        version = json.loads((ROOT / "custom_components/unfr0zen/manifest.json").read_text())["version"]
        expect(brand.locator(".wordmark")).to_have_text("unfr0zen")
        expect(brand.locator(".wordmark")).to_have_accessible_name("unfr0zen")
        expect(brand.locator("svg.zero path")).to_have_count(1)
        expect(brand.locator("small")).to_have_text(f"v{version} · Climate control")
        expect(brand.locator(".brand-icon")).to_have_css("width", "48px")
        expect(brand.locator(".brand-icon img")).to_have_css("transform", "none")
        brand.locator("img").evaluate("el => el.decode()")
        expect(brand.locator(".zero")).to_have_css(
            "color", "rgb(143, 220, 255)" if theme == "dark" else "rgb(8, 117, 167)"
        )
        shot(panel, "thermostats")
        panel.locator(".room button.what").first.click()
        expect(panel.locator('nav [data-tab="status"]')).to_have_attribute("aria-current", "page")
        panel.locator('nav [data-tab="thermostats"]').click()
        panel.locator('nav [data-tab="status"]').click()
        expect(panel.locator('nav [data-tab="status"]')).to_have_attribute("aria-current", "page")
        expect(panel.locator(".choices .badge")).to_have_count(5)
        expect(panel.locator(".hero .spark svg")).to_be_visible()
        expect(panel.locator(".sensor-picker option")).to_have_count(3)
        expect(panel.locator(".settings .route")).to_have_count(7)
        expect(panel.locator(".settings .route").last).to_contain_text("Automatic · UTC")
        compact = panel.locator(".overview > .stack:first-child .insights .smart")
        expect(compact).to_be_visible()
        assert compact.bounding_box()["width"] < panel.locator(".details").bounding_box()["width"]
        assert len(compact.locator(".thermal").evaluate("el => getComputedStyle(el).gridTemplateColumns").split()) == 2
        preview.set_viewport_size({"width": 1400, "height": 1660})
        shot(panel, "thermostat")
        panel.locator("[data-lock]").click()
        lock = panel.locator("unfr0zen-lock-card")
        expect(lock.locator('dialog [data-mode="unlock"]')).to_be_visible()
        preview.keyboard.press("Escape")
        expect(lock).to_have_count(0)
        preview.set_viewport_size({"width": 1400, "height": 1430})
        panel.locator('[data-plan="heating"]').last.click()
        heating = panel.locator('[data-calendar="heating"]')
        water = panel.locator('[data-calendar="hot_water"]')
        expect(heating.locator(".week-row")).to_have_count(7)
        expect(water.locator(".week-row")).to_have_count(7)
        for schedule in (heating, water):
            peak = schedule.locator('.slot[style*="--strength:100%"]').first
            expect(peak).to_be_visible()
            if theme == "dark":
                expect_white(peak)
        assert water.bounding_box()["y"] > heating.bounding_box()["y"]
        shot(panel, "week")
        track = heating.locator('[data-week="0"] .track')
        expect(track).to_have_css("touch-action", "pan-y")
        slot = track.locator(".slot").nth(1)
        track.evaluate("el => el.style.setProperty('--surface', 'transparent')")
        for handle, delta in ((slot, 30), (slot.locator('[data-edge="end"]'), 15)):
            box = handle.bounding_box()
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            preview.mouse.move(x, y)
            preview.mouse.down()
            preview.mouse.move(x + delta * track.bounding_box()["width"] / 1440, y, steps=6)
            hint = track.locator(".drag-preview")
            expect_white(hint)
            assert hint.evaluate(
                "el => el.getBoundingClientRect().bottom <= el.parentElement.getBoundingClientRect().top"
            )
            preview.mouse.up()
            expect(hint).to_have_count(0)
        expect(slot).to_have_attribute("title", re.compile("^07:00 \N{EN DASH} 09:15"))
        expect(water.locator("[data-revert]")).to_have_count(0)
        heating.locator("[data-revert]").click()
        heating.locator('[data-week="0"]').click()
        expect(panel.locator('dialog input[name="time"]').first).to_have_value("06:30")
        preview.keyboard.press("Escape")
        water.locator('[data-week="0"]').click()
        expect(panel.locator('dialog input[name="on"]').first).to_have_value("06:00")
        preview.keyboard.press("Escape")
        panel.locator('nav [data-tab="analytics"]').click()
        expect(panel.locator(".heat-row[data-day]")).to_have_count(8)
        expect(panel.locator('[data-days="7"]')).to_have_attribute("aria-pressed", "true")
        expect(panel.locator(".price-run")).to_contain_text("Heating by price")
        expect(panel.locator(".price-run")).not_to_contain_text("Priced runtime")
        expect(panel.locator(".price-bar i")).to_have_count(3)
        expect(panel.locator(".smart")).to_be_visible()
        expect(panel.locator(".sub-chart.fan")).to_be_visible()
        expect(panel.locator(".chart.priced")).to_be_visible()
        expect(panel.locator(".rhythm-legend")).to_be_visible()
        history = panel.locator(".history")
        colors = set()
        for name in ("Indoor temperature", "Outdoor temperature", "Humidity"):
            title = history.locator(".chart small").filter(has_text=name)
            expect(title).to_be_visible()
            color = title.evaluate("el => getComputedStyle(el).color")
            marker = history.locator(".legend span").filter(has_text=name)
            assert marker.evaluate("el => getComputedStyle(el, '::before').backgroundColor") == color
            assert title.evaluate("""el => {
                const chart = el.nextElementSibling;
                return [...chart.querySelectorAll('path[d]:not([d=""])')].some(path =>
                    getComputedStyle(path).stroke === getComputedStyle(el).color);
            }""")
            colors.add(color)
        assert len(colors) == 3
        preview.set_viewport_size({"width": 1400, "height": 1940})
        shot(panel, "analytics")
        preview.set_viewport_size({"width": 1400, "height": 900})
        panel.locator("main").evaluate("el => el.scrollTop = el.scrollHeight")
        preview.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        expect(panel.locator(".heat-row[data-day]")).to_have_count(8)
        height = panel.locator("main").evaluate("el => el.scrollHeight")
        panel.locator(".rhythm-days").evaluate("el => el.scrollTop = el.scrollHeight")
        expect(panel.locator(".heat-row[data-day]")).to_have_count(11)
        assert panel.locator("main").evaluate("el => el.scrollHeight") == height
        assert panel.locator(".rhythm-days").evaluate("el => el.scrollTop > 0")
        panel.locator('[data-view="comfort"]').click()
        panel.locator(".heat-row[data-day]").nth(9).click()
        panel.evaluate("el => { el._period.requested -= 301; el._render() }")
        expect(panel.locator(".heat-row[data-day]")).to_have_count(11)
        expect(panel.locator(".heat-row[aria-pressed=true]")).to_have_count(1)
        expect(panel.locator(".chart.priced")).to_be_visible()
        preview.set_viewport_size({"width": 1400, "height": 960})
        panel.locator('nav [data-tab="boiler"]').click()
        ring = panel.locator(".boiler .ring")
        expect(ring).to_contain_text("34%")
        assert "radial-gradient" in ring.evaluate("el => getComputedStyle(el, '::before').maskImage")
        expect(panel.locator(".sub-chart.modulation")).to_be_visible()
        expect(panel.locator(".chart")).to_contain_text("ΔT · Flow \N{MINUS SIGN} Return")
        stats = panel.locator(".burner-stats")
        expect(stats).to_contain_text("Complete cycles · 2")
        expect(stats).to_contain_text("43.7%")
        shot(panel, "boiler")
        panel.locator('[data-hours="168"]').click()
        expect(stats).to_contain_text("Data coverage · 4%")
        preview.set_viewport_size({"width": 1400, "height": 760})
        panel.locator('nav [data-tab="sensors"]').click()
        expect(panel.locator('[data-hours="24"]')).to_have_attribute("aria-pressed", "true")
        expect(panel.locator(".sensor .plot")).to_have_count(2)
        expect(panel.locator(".sensor-head").first).to_contain_text("Last seen 2 minutes ago")
        shot(panel, "sensors")

    for name, mode, instant, target in [
        ("heating", "heat", "2026-11-22T13:18:00Z", {"temperature": 19.5}),
        ("hot-water", "heat", "2026-11-23T06:40:00Z", None),
        ("cooling", "cool", "2026-11-23T22:41:00Z", {"temperature": 25}),
        (
            "heat-cool",
            "range",
            "2026-11-22T16:15:00Z",
            {"target_temp_low": 20.5, "target_temp_high": 24, "hvac_action": "heating"},
        ),
    ]:
        page.clock.set_fixed_time(instant)
        if target:
            publish(compose, "heating_times", heating_week(mode))
            api.post("/api/states/climate.preview", data=dict(state=mode, attributes=target), fail_on_status_code=True)
        # A fresh view reads the fixed clock even when the entity state has not changed.
        page.reload()
        host = page.locator("unfr0zen-hot-water-card" if name == "hot-water" else "unfr0zen-heating-card")
        host.evaluate("(el, width) => el.style.width = width", "392px" if name == "cooling" else "544px")
        expect(host.locator(".week-row")).to_have_count(7)
        expect(host.locator(".title")).to_contain_text(
            {"heating": "Heating", "hot-water": "Hot water", "cooling": "Cooling", "heat-cool": "Heat/cool"}[name]
        )
        if name == "hot-water":
            switch = host.get_by_role("switch")
            expect(switch).to_have_attribute("aria-checked", "true")
            expect(host.locator(".heating-now")).to_be_visible()
            if theme == "dark":
                expect_white(switch)
                expect_white(switch.locator("ha-icon"))
        shot(host.locator("ha-card"), name + "-card")
        if name == "hot-water":
            if theme == "dark":
                for state in ("30", "off"):
                    api.post(
                        "/api/states/select.preview_boost",
                        data=dict(state=state, attributes={"options": ["off", "30", "60", "120"]}),
                        fail_on_status_code=True,
                    )
                    boost = host.locator(".pill.boost.active")
                    if state == "30":
                        expect_white(boost)
                        expect_white(boost.locator("ha-icon"))
                    else:
                        expect(boost).to_have_count(0)
            continue
        if theme == "dark":
            action = "cooling" if mode == "cool" else "heating"
            api.post(
                "/api/states/climate.preview",
                data=dict(state=mode, attributes={**target, "hvac_action": action}),
                fail_on_status_code=True,
            )
            pill = host.locator(f".pill.{action}")
            expect_white(pill)
            expect_white(pill.locator("ha-icon"))
        host.evaluate("el => el.style.width = '544px'")
        host.locator('.week-row[data-day="6"]').click()
        panel = host.locator("dialog[open] .panel")
        expect(panel.locator(".day-name")).to_have_text("Sunday")
        shot(panel, name + "-editor")
        if theme == "dark":
            panel.locator('[data-action="step"][data-by="1"]').first.click()
            save = panel.locator('[data-action="save"]')
            expect(save).to_be_enabled()
            expect_white(save)
            page.keyboard.press("Escape")
            discard = panel.locator('[data-action="discard"]')
            expect_white(discard)
            discard.click()
        else:
            page.keyboard.press("Escape")
        if name == "heating":
            calendar = page.locator("hui-calendar-card")
            calendar.evaluate("el => Object.assign(el.style, {display:'block', width:'700px'})")
            expect(calendar.locator(".fc-list-event").first).to_be_visible()
            shot(calendar.locator("ha-card"), "calendar")


def capture_lock(page: Page, api: APIRequestContext, compose, theme, output):
    def shot(target, name):
        screenshot(target, output / f"{name}-{theme}.png")

    # The room's temperature the dial shows.
    api.post(
        "/api/states/climate.preview",
        data=dict(state="heat", attributes={"temperature": 21, "current_temperature": 20.5}),
        fail_on_status_code=True,
    )

    host = page.locator("unfr0zen-lock-card")
    host.evaluate("el => el.style.width = '260px'")
    expect(host.locator(".state")).to_have_text("Locked · 19°–22°")  # noqa: RUF001
    shot(host.locator("ha-card"), "lock-card")
    # Locking from unlocked: the PIN to set, then the range.
    publish(compose, "state", {"schedules": True, "temperature_lock": False, **LOCK, **THEME_STATE, **SETTINGS})
    expect(host.locator(".state")).to_have_text("Unlocked")
    host.locator('[data-action="start"]').click()
    panel = host.locator("dialog[open] .panel")
    for digit in "042":
        panel.locator(f'[data-digit="{digit}"]').click()
    shot(panel, "lock-pin")
    panel.locator('[data-digit="1"]').click()
    panel.locator('[data-action="confirm"]').click()
    expect(panel.locator(".dial")).to_be_visible()
    shot(panel, "lock-range")
    panel.locator('[data-kind="temperature"]').click()
    shot(panel, "lock-temperature")
    page.keyboard.press("Escape")
    publish(compose, "state", {"schedules": True, "temperature_lock": True, **LOCK, **THEME_STATE, **SETTINGS})


def generate(browser: Browser, playwright, compose, url, output):
    api = playwright.request.new_context(base_url=url)
    tokens = onboard(api, url)
    api.dispose()
    api = playwright.request.new_context(
        base_url=url, extra_http_headers={"Authorization": "Bearer " + tokens["access_token"]}
    )
    for theme in ("light", "dark"):
        with browser.new_context(
            base_url=url,
            viewport={"width": 1300, "height": 900},
            device_scale_factor=2,
            locale="en-GB",
            timezone_id="UTC",
            color_scheme=theme,
        ) as context:
            context.add_init_script("localStorage.setItem('hassTokens', " + json.dumps(json.dumps(tokens)) + ")")
            page = context.new_page()
            page.goto("/lovelace/0")
            page.wait_for_function("document.querySelector('home-assistant')?.hass?.connected")
            if theme == "light":
                prepare(api, page, compose)
            else:
                publish(compose, "heating_times", heating_week("heat"))
                expect(page.locator("unfr0zen-heating-card .title")).to_contain_text("Heating")
            page.evaluate(
                """async entity => {
                const hass = document.querySelector('home-assistant').hass;
                await hass.callWS({type:'config/entity_registry/update', entity_id:entity,
                                   options_domain:'calendar', options:{color:'#ff6f22'}});
                await hass.callWS({type:'frontend/set_user_data', key:'language',
                   value:{language:'en-GB',time_format:'24',first_weekday:'sunday'}});
            }""",
                HEATING,
            )
            capture(page, api, compose, theme, output)
            capture_lock(page, api, compose, theme, output)
            host = page.locator("unfr0zen-themes-card")
            host.evaluate("el => el.style.width = '400px'")
            expect(host.locator(".row")).to_have_count(3)
            expect(host.locator(".row.active .label")).to_have_text("Stock")
            screenshot(host.locator("ha-card"), output / f"themes-card-{theme}.png")
    api.dispose()


def main():
    compose = [
        "docker",
        "compose",
        "-f",
        str(ROOT / "scripts/screenshots/compose.yaml"),
        "-p",
        "unfr0zen-screens-" + secrets.token_hex(4),
    ]
    subprocess.run([sys.executable, "-m", "playwright", "install", "--only-shell", "chromium"], check=True)
    with tempfile.TemporaryDirectory(dir=IMAGES) as tmp:
        output = Path(tmp)
        try:
            subprocess.run([*compose, "up", "-d", "--wait", "--wait-timeout", "180"], check=True)
            address = subprocess.check_output([*compose, "port", "ha", "8123"], text=True).strip()
            with sync_playwright() as playwright, playwright.chromium.launch() as browser:
                generate(browser, playwright, compose, "http://" + address, output)
        finally:
            subprocess.run([*compose, "down", "--volumes"], check=True)
        docs = "".join(path.read_text() for path in (ROOT / "README.md", *(ROOT / "docs").glob("*.md")))
        expected = set(re.findall(r"images/([\w-]+\.png)", docs))
        if {p.name for p in output.glob("*.png")} != expected:
            raise RuntimeError("Captured filenames differ from the screenshots referenced in the docs")
        for file in sorted(output.glob("*.png")):
            file.replace(IMAGES / file.name)
        print(f"Generated {len(expected)} screenshots in docs/images")


if __name__ == "__main__":
    main()
