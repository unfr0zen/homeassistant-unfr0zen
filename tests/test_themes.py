"""Direct MQTT theme deployment, including replay of interrupted jobs."""

import asyncio
import base64
import hashlib
import json
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message, async_fire_time_changed

from custom_components.unfr0zen import themes
from custom_components.unfr0zen.link import entity_prefix
from custom_components.unfr0zen.themes import CATALOG, CATALOG_DELAY, ThemeCatalog, theme_catalog, validate_catalog

from .conftest import only, week
from .test_hot_water_mqtt import BASE, setup

PACKAGE = b"example theme package"
SHA256 = hashlib.sha256(PACKAGE).hexdigest()
MANIFEST = {
    "schema": 1,
    "api": 1,
    "id": "paper",
    "version": f"1.0.0+{SHA256[:32]}",
    "size": len(PACKAGE),
    "sha256": SHA256,
    "unpacked_size": 100,
}
URL = themes.BLOB_ROOT + SHA256
PREVIEW_ROOT = themes.CATALOG_ROOT + "previews/paper/"
TOKEN = "anonymous-token"
TEST_KEY = Ed25519PrivateKey.generate()
SIGNED = json.dumps(MANIFEST).encode()
ITEM = {
    "id": "paper",
    "name": "Paper",
    "version": MANIFEST["version"],
    "author": "Will",
    "description": "Paper dial",
    "license": "MIT",
    "url": URL,
    "preview": PREVIEW_ROOT + "heating.png",
    "previews": {state: PREVIEW_ROOT + f"{state}.png" for state in themes.PREVIEWS},
    "manifest": base64.b64encode(SIGNED).decode(),
    "signature": base64.b64encode(TEST_KEY.sign(SIGNED)).decode(),
}
CATALOG_BYTES = json.dumps({"schema": 1, "themes": [ITEM]}).encode()
INVENTORY = {
    "protocol": 1,
    "chunk_size": 8,
    "active": "stock",
    "themes": [
        {"id": "stock", "label": "Stock", "source": "bundled"},
        {"id": "local", "label": "Local", "source": "local"},
        {"id": "old", "label": "Old", "source": "managed", "version": "1.0.0", "can_rollback": False},
    ],
}


@pytest.fixture(autouse=True)
def signing_key(monkeypatch):
    monkeypatch.setattr(
        themes, "RELEASE_PUBLIC_KEY", base64.b64encode(TEST_KEY.public_key().public_bytes_raw()).decode()
    )


@pytest.fixture
async def device(hass, mqtt_mock):
    entry = await setup(
        hass,
        {
            "heating_times": week(),
            "state": {"schedules": True, "theme": "Stock", "themes": INVENTORY["themes"]},
            "theme_install/inventory": INVENTORY,
        },
    )
    select_id = er.async_get(hass).async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-theme")
    return entry, only(entry).runtime_data.themes, select_id


async def test_inventory_is_per_device_and_legacy_selector_survives(hass, device):
    _, manager, select_id = device
    assert hass.states.get(select_id).attributes["theme_inventory"] == INVENTORY
    async_fire_mqtt_message(hass, "nestlocal/other/theme_install/inventory", "{}")
    assert manager.inventory == INVENTORY
    async_fire_mqtt_message(hass, f"{BASE}/theme_install/inventory", "")
    await hass.async_block_till_done()
    assert "theme_inventory" not in hass.states.get(select_id).attributes
    assert hass.states.get(select_id).attributes["options"] == ["Stock", "Local", "Old"]


async def test_catalogue_cached_on_failure_and_rejects_untrusted_assets(hass):
    with patch.object(themes, "download", return_value=CATALOG_BYTES):
        assert (await ThemeCatalog(hass).get())["themes"] == [ITEM]
    with patch.object(themes, "download", side_effect=TimeoutError):
        cached = await ThemeCatalog(hass).get()
        assert cached["themes"] == [ITEM]
        assert cached["warning_key"] == "theme_catalogue_stale"
    with pytest.raises(ValueError):
        validate_catalog({"schema": 1, "themes": [ITEM | {"url": "https://example.com/paper.tar.gz"}]})
    with pytest.raises(ValueError):
        validate_catalog({"schema": 1, "themes": [ITEM | {"version": "2.0.0"}]})
    with pytest.raises(ValueError, match="Invalid theme signature"):
        validate_catalog({"schema": 1, "themes": [ITEM | {"signature": base64.b64encode(b"x" * 64).decode()}]})


def firmware(hass, mqtt_mock, *, offset=0, fail=False, finish_error=None):
    messages = []
    bytes_received = bytearray(PACKAGE[:offset])

    async def publish(topic, payload, *args, **kwargs):
        if topic != f"{BASE}/set/theme_install":
            return
        assert args[:2] == (1, False) or (kwargs.get("qos") == 1 and kwargs.get("retain") is False)
        request = json.loads(payload)
        messages.append(request)
        status = {"job": request["job"], "state": "receiving", "offset": len(bytes_received)}
        if request["op"] == "chunk":
            assert request["offset"] == len(bytes_received)
            if fail:
                status = {"job": request["job"], "state": "error", "error": "Storage temporarily unavailable"}
            else:
                # A stale QoS 1 acknowledgement (or a response to another job) does not advance the worker.
                async_fire_mqtt_message(hass, f"{BASE}/theme_install/status", json.dumps(status))
                bytes_received.extend(base64.b64decode(request["data"]))
                status["offset"] = len(bytes_received)
        elif request["op"] == "finish":
            assert bytes_received == PACKAGE
            if finish_error:
                status = {"job": request["job"], "state": "error", "error": finish_error}
            else:
                status |= {"state": "installed", "sha256": SHA256, "id": ITEM["id"]}
        elif request["op"] == "cancel":
            status |= {"state": "cancelled"}
        elif request["op"] in ("activate", "rollback", "remove"):
            status["state"] = {"activate": "active", "rollback": "rolled_back", "remove": "removed"}[request["op"]]
        async_fire_mqtt_message(hass, f"{BASE}/theme_install/status", json.dumps(status))

    mqtt_mock.async_publish.side_effect = publish
    return messages


async def test_install_resumes_same_persisted_job_and_does_not_activate(hass, mqtt_mock, device):
    _, manager, select_id = device
    first = firmware(hass, mqtt_mock, offset=8, fail=True)

    async def download(_hass, url, _limit):
        return CATALOG_BYTES if url == CATALOG else PACKAGE

    with patch.object(themes, "download", side_effect=download):
        await manager.action("install", "paper", ThemeCatalog(hass))
        await manager.task
    assert first[0]["manifest"] == ITEM["manifest"]
    assert first[0]["signature"] == ITEM["signature"]
    assert manager.progress["state"] == "error"
    assert manager.pending == await manager.store.async_load()
    assert hass.states.get(select_id).attributes["theme_pending"]
    replay = firmware(hass, mqtt_mock, offset=8)
    await manager.action("retry", "", ThemeCatalog(hass))
    await manager.task
    assert {r["job"] for r in first + replay} == {first[0]["job"]}
    assert [r["op"] for r in replay] == ["begin", "chunk", "chunk", "finish"]
    assert [r["offset"] for r in replay if r["op"] == "chunk"] == [8, 16]
    assert manager.progress["state"] == "installed"
    assert manager.pending is None
    assert await manager.store.async_load() is None


async def test_refuses_bad_hash_and_stock_removal_and_removes_local(hass, mqtt_mock, device):
    _, manager, _ = device
    messages = firmware(hass, mqtt_mock)

    async def download(_hass, url, _limit):
        return CATALOG_BYTES if url == CATALOG else b"corrupt"

    with patch.object(themes, "download", side_effect=download):
        await manager.action("install", "paper", ThemeCatalog(hass))
        await manager.task
    assert "does not match" in manager.progress["error"]
    assert messages == []
    with pytest.raises(HomeAssistantError, match="Stock theme cannot be deleted"):
        await manager.action("remove", "stock", ThemeCatalog(hass))
    await manager.action("remove", "local", ThemeCatalog(hass))
    await manager.task
    assert (messages[-1]["op"], messages[-1]["id"]) == ("remove", "local")
    await manager.action("activate", "local", ThemeCatalog(hass))
    await manager.task
    assert messages[-1]["op"] == "activate"
    assert messages[-1]["id"] == "local"


async def test_websocket_checks_entity_and_browses(hass, hass_ws_client, device):
    _, _, select_id = device
    client = await hass_ws_client(hass)
    with patch.object(themes, "download", return_value=CATALOG_BYTES):
        await client.send_json_auto_id({"type": "unfr0zen/themes", "entity_id": select_id, "op": "browse"})
        response = await client.receive_json()
    assert response["success"]
    assert response["result"]["themes"] == [ITEM]
    await client.send_json_auto_id({"type": "unfr0zen/themes", "entity_id": "select.nonexistent", "op": "browse"})
    assert not (await client.receive_json())["success"]
    await client.send_json_auto_id(
        {"type": "unfr0zen/themes", "entity_id": select_id, "op": "rollback", "theme_id": "old"}
    )
    assert (await client.receive_json())["error"]["code"] == "invalid_format"


async def test_restart_automatically_resumes_a_persisted_install(hass, mqtt_mock, device):
    entry, manager, _ = device
    job = "d96fb742-ac5f-4bc0-b7bd-0c0c89cfec5b"
    await manager.store.async_save({"job": job, "item": ITEM, "package": base64.b64encode(PACKAGE).decode()})
    messages = firmware(hass, mqtt_mock, offset=len(PACKAGE))
    restored = themes.ThemeManager(hass, only(entry), only(entry).runtime_data.display.async_update_listeners)
    only(entry).runtime_data.themes = restored
    await restored.start()
    async_fire_mqtt_message(hass, f"{BASE}/theme_install/inventory", json.dumps(INVENTORY))
    await hass.async_block_till_done()
    if restored.task:
        await restored.task
    assert [r["op"] for r in messages] == ["begin", "finish"]
    assert {r["job"] for r in messages} == {job}
    assert restored.progress["state"] == "installed"
    assert restored.pending is None


async def test_retry_management_uses_same_job_after_missing_ack(hass, mqtt_mock, device):
    _, manager, _ = device
    requests = []

    async def ignore(topic, payload, *args, **kwargs):
        if topic == f"{BASE}/set/theme_install":
            requests.append(json.loads(payload))

    mqtt_mock.async_publish.side_effect = ignore
    with patch.object(themes, "TIMEOUT", 0.01):
        await manager.action("activate", "local", ThemeCatalog(hass))
        await manager.task
    assert len(requests) == 3
    assert manager.pending["op"] == "activate"
    assert not manager.busy
    assert manager.progress["state"] == "error"
    with pytest.raises(HomeAssistantError, match="Retry the interrupted operation"):
        await manager.action("cancel", "", ThemeCatalog(hass))
    retry = firmware(hass, mqtt_mock)
    await manager.action("retry", "", ThemeCatalog(hass))
    await manager.task
    assert retry == requests[:1]
    assert manager.pending is None


async def test_installed_ack_requires_matching_package_and_cancel_clears_job(hass, mqtt_mock, device):
    _, manager, _ = device
    job = "d96fb742-ac5f-4bc0-b7bd-0c0c89cfec5b"
    manager.pending = {"job": job, "item": ITEM, "package": base64.b64encode(PACKAGE).decode()}

    async def wrong_ack(topic, payload, *args, **kwargs):
        if topic == f"{BASE}/set/theme_install":
            request = json.loads(payload)
            async_fire_mqtt_message(
                hass,
                f"{BASE}/theme_install/status",
                json.dumps(
                    {
                        "job": request["job"],
                        "state": "installed",
                    }
                ),
            )

    mqtt_mock.async_publish.side_effect = wrong_ack
    await manager.action("retry", "", ThemeCatalog(hass))
    await manager.task
    assert manager.progress["state"] == "error"
    assert manager.pending is not None
    cancelled = firmware(hass, mqtt_mock)
    await manager.action("cancel", "", ThemeCatalog(hass))
    await manager.task
    assert cancelled == [{"op": "cancel", "job": job}]
    assert manager.pending is None
    assert manager.progress["state"] == "cancelled"


async def test_theme_only_entry_loads_without_heating_and_adds_calendar_later(hass, mqtt_mock):
    """A present themes inventory must not be held up by a missing schedule."""
    import asyncio

    from homeassistant.config_entries import ConfigEntryState

    retained = {
        "state": {"schedules": True, "theme": "Stock", "themes": INVENTORY["themes"]},
        "theme_install/inventory": INVENTORY,
    }
    entry = await asyncio.wait_for(setup(hass, retained), timeout=3)
    select_id = er.async_get(hass).async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-theme")
    assert hass.states.get(select_id).attributes["theme_inventory"] == INVENTORY
    assert hass.states.get("calendar.nest_thermostat_heating_schedule") is None
    assert entry.state is ConfigEntryState.LOADED

    # Retained reports keep arriving while HA reloads and sets up the calendar.
    retained["heating_times"] = week()
    async with asyncio.timeout(3):
        while hass.states.get("calendar.nest_thermostat_heating_schedule") is None:
            for topic, value in retained.items():
                async_fire_mqtt_message(hass, f"{BASE}/{topic}", json.dumps(value), retain=True)
            await asyncio.sleep(0.01)
    assert hass.states.get(select_id).attributes["theme_inventory"] == INVENTORY


async def test_theme_selector_is_distinct_from_native_mqtt_discovery(hass, mqtt_mock, hass_ws_client):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    native_entry = MockConfigEntry(domain="mqtt")
    native_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    native = registry.async_get_or_create(
        "select",
        "mqtt",
        "nestlocal_02aa01ac_theme",
        config_entry=native_entry,
        suggested_object_id="nest_thermostat_home_screen_theme",
    )
    entry = await setup(
        hass,
        {
            "state": {"schedules": True, "theme": "Stock", "themes": INVENTORY["themes"]},
            "theme_install/inventory": INVENTORY,
        },
    )
    managed = registry.async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-theme")
    assert managed != native.entity_id
    assert registry.async_get(managed).platform == "unfr0zen"
    assert registry.async_get(native.entity_id).unique_id == "nestlocal_02aa01ac_theme"
    assert hass.states.get(managed).attributes["theme_inventory"] == INVENTORY
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "unfr0zen/themes", "entity_id": native.entity_id, "op": "browse"})
    result = await client.receive_json()
    assert not result["success"] and result["error"]["code"] == "not_supported"


async def test_inventory_alone_exposes_theme_selector(hass, mqtt_mock):
    entry = await setup(hass, {"theme_install/inventory": INVENTORY})
    select_id = er.async_get(hass).async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-theme")
    state = hass.states.get(select_id)
    assert state.state == "Stock"
    assert state.attributes["options"] == ["Stock", "Local", "Old"]
    assert state.attributes["theme_inventory"] == INVENTORY


@pytest.mark.parametrize("source", ["local", "bundled"])
async def test_catalogue_cannot_overwrite_a_preserved_theme(hass, mqtt_mock, device, source):
    """A previously bundled dial may retain its ID and an edited label after firmware update."""
    _, manager, select_id = device
    migrated = {
        **INVENTORY,
        "active": ITEM["id"],
        "themes": INVENTORY["themes"] + [{"id": ITEM["id"], "label": "My edited Paper dial", "source": source}],
    }
    async_fire_mqtt_message(hass, f"{BASE}/theme_install/inventory", json.dumps(migrated))
    await hass.async_block_till_done()
    state = hass.states.get(select_id)
    assert state.state == "My edited Paper dial"
    assert "My edited Paper dial" in state.attributes["options"]
    messages = firmware(hass, mqtt_mock)
    with patch.object(themes, "download", return_value=CATALOG_BYTES) as download_mock:
        with pytest.raises(HomeAssistantError, match="theme of your own already uses this name"):
            await manager.action("install", ITEM["id"], ThemeCatalog(hass))
        download_mock.assert_awaited_once_with(hass, CATALOG, themes.MAX_CATALOG)
    assert messages == []
    assert manager.pending is None
    with patch.object(themes, "download", side_effect=TimeoutError):
        assert (await ThemeCatalog(hass).get())["warning_key"] == "theme_catalogue_stale"
        await hass.services.async_call(
            "select", "select_option", {"entity_id": select_id, "option": "My edited Paper dial"}, blocking=True
        )
    assert mqtt_mock.async_publish.call_args.args[:2] == (f"{BASE}/set/theme", "My edited Paper dial")
    assert hass.states.get(select_id).state == "My edited Paper dial"
    async_fire_mqtt_message(hass, f"{BASE}/availability", "offline")
    await hass.async_block_till_done()
    assert hass.states.get(select_id).state == "unavailable"
    assert manager.inventory == migrated


@pytest.mark.parametrize("matching", [True, False])
async def test_cancel_already_committed_job_requires_matching_package(hass, mqtt_mock, device, matching):
    _, manager, _ = device
    job = "d96fb742-ac5f-4bc0-b7bd-0c0c89cfec5b"
    manager.pending = {"job": job, "item": ITEM, "package": base64.b64encode(PACKAGE).decode()}

    async def installed(topic, payload, *args, **kwargs):
        if topic == f"{BASE}/set/theme_install":
            assert json.loads(payload) == {"op": "cancel", "job": job}
            reply = {"job": job, "state": "installed", "id": ITEM["id"], "sha256": SHA256 if matching else "0" * 64}
            async_fire_mqtt_message(hass, f"{BASE}/theme_install/status", json.dumps(reply))

    mqtt_mock.async_publish.side_effect = installed
    await manager.action("cancel", "", ThemeCatalog(hass))
    await manager.task
    if matching:
        assert manager.progress["state"] == "installed"
        assert manager.pending is None
    else:
        assert manager.progress["state"] == "error"
        assert manager.pending is not None


@pytest.mark.parametrize(
    "url",
    [
        PREVIEW_ROOT + "heating.png",
        URL + "?other=1",
        URL + "#fragment",
        themes.BLOB_ROOT + "0" * 64,  # URL must match the signed digest.
        URL.replace("/themes/", "/other/"),
        URL.replace("/blobs/", "/manifests/"),
        URL.replace("sha256:", "sha256%3A"),
        URL.replace("https://", "http://"),
        URL.replace("ghcr.io", "ghcr.io.example.org"),
        URL.replace("ghcr.io", "ghcr.io@other.example"),
        URL.replace("ghcr.io", "ghcr.io:443"),
        "https://github.com/unfr0zen/themes/releases/download/v0.2.0/paper-1.0.0.tar.gz",
        "https://raw.githubusercontent.com/unfr0zen/themes/main/catalog/paper/1.0.0/theme.tar.gz",
    ],
)
def test_live_catalogue_rejects_wrong_package_paths(url):
    with pytest.raises(ValueError, match="Invalid theme manifest"):
        validate_catalog({"schema": 1, "themes": [ITEM | {"url": url}]})


def test_live_catalogue_validates_every_preview():
    assert validate_catalog({"schema": 1, "themes": [ITEM]}) == [ITEM]
    suffix = f"?v={SHA256[:32]}"
    versioned = ITEM | {
        "preview": ITEM["preview"] + suffix,
        "previews": {state: url + suffix for state, url in ITEM["previews"].items()},
    }
    assert validate_catalog({"schema": 1, "themes": [versioned]}) == [versioned]
    with pytest.raises(ValueError, match="Invalid theme preview URL"):
        validate_catalog({"schema": 1, "themes": [ITEM | {"preview": ITEM["preview"] + "?v=" + "0" * 32}]})
    with pytest.raises(ValueError, match="Invalid theme preview URL"):
        validate_catalog({"schema": 1, "themes": [ITEM | {"preview": PREVIEW_ROOT + "theme.tar.gz"}]})
    with pytest.raises(ValueError, match="Invalid theme preview URLs"):
        validate_catalog(
            {
                "schema": 1,
                "themes": [ITEM | {"previews": ITEM["previews"] | {"off": PREVIEW_ROOT + "heating.png"}}],
            }
        )
    with pytest.raises(ValueError, match="Invalid theme preview URLs"):
        validate_catalog(
            {
                "schema": 1,
                "themes": [ITEM | {"previews": ITEM["previews"] | {"idle": "https://example.com/idle.png"}}],
            }
        )


async def test_pages_catalogue_is_anonymous_and_cannot_redirect_to_other_origins(hass, aioclient_mock):
    aioclient_mock.get(CATALOG, status=302, headers={"Location": "https://example.com/index.json"})
    with pytest.raises(HomeAssistantError, match="Could not download the theme package"):
        await themes.download(hass, CATALOG, themes.MAX_CATALOG)
    assert len(aioclient_mock.mock_calls) == 1
    assert not aioclient_mock.mock_calls[0][3]


async def test_ghcr_token_and_blob_download_strip_auth_on_cdn(hass, aioclient_mock):
    cdn = f"https://{themes.CONTAINER_CDN}/ghcr1/blobs/sha256:{SHA256}?sig=temporary"
    final = cdn.replace("/ghcr1/", "/ghcr2/")
    aioclient_mock.get(themes.REGISTRY_TOKEN, json={"token": TOKEN})
    aioclient_mock.get(URL, status=307, headers={"Location": cdn})
    aioclient_mock.get(cdn, status=307, headers={"Location": final})
    aioclient_mock.get(final, content=PACKAGE)
    assert await themes.download(hass, URL, len(PACKAGE)) == PACKAGE
    calls = aioclient_mock.mock_calls
    assert [str(call[1]) for call in calls] == [themes.REGISTRY_TOKEN, URL, cdn, final]
    assert not calls[0][3]
    assert calls[1][3] == {"Authorization": f"Bearer {TOKEN}"}
    assert not calls[2][3] and not calls[3][3]


@pytest.mark.parametrize(
    "location",
    [
        "https://example.com/package",
        "http://pkg-containers.githubusercontent.com/package",
        "https://pkg-containers.githubusercontent.com.example.com/package",
        "https://pkg-containers.githubusercontent.com:443/package",
        "https://pkg-containers.githubusercontent.com@other.example/package",
        themes.BLOB_ROOT + "0" * 64,
        themes.REGISTRY_TOKEN,
    ],
)
async def test_registry_redirect_never_sends_token_to_other_endpoint(hass, aioclient_mock, location):
    aioclient_mock.get(themes.REGISTRY_TOKEN, json={"token": TOKEN})
    aioclient_mock.get(URL, status=307, headers={"Location": location})
    with pytest.raises(HomeAssistantError, match="Could not download the theme package"):
        await themes.download(hass, URL, len(PACKAGE))
    assert len(aioclient_mock.mock_calls) == 2


async def test_token_request_rejects_redirect_without_following(hass, aioclient_mock):
    aioclient_mock.get(themes.REGISTRY_TOKEN, status=302, headers={"Location": "https://example.com/token"})
    with pytest.raises(HomeAssistantError, match="Could not download the theme package"):
        await themes.download(hass, URL, len(PACKAGE))
    assert len(aioclient_mock.mock_calls) == 1


@pytest.mark.parametrize(
    "payload", [{"token": "bad\r\nheader"}, {"token": "x" * themes.MAX_TOKEN}, {"error": "denied"}]
)
async def test_token_response_invalid_or_too_large_never_fetches_blob(hass, aioclient_mock, payload):
    aioclient_mock.get(themes.REGISTRY_TOKEN, json=payload)
    with pytest.raises(HomeAssistantError):
        await themes.download(hass, URL, len(PACKAGE))
    assert len(aioclient_mock.mock_calls) == 1


async def test_download_http_error_does_not_disclose_signed_cdn_url(hass, aioclient_mock):
    cdn = f"https://{themes.CONTAINER_CDN}/ghcr1/blobs/sha256:{SHA256}?sig=temporary"
    aioclient_mock.get(themes.REGISTRY_TOKEN, json={"token": TOKEN})
    aioclient_mock.get(URL, status=307, headers={"Location": cdn})
    aioclient_mock.get(cdn, status=403)
    with pytest.raises(HomeAssistantError, match=r"^Could not download the theme package \(HTTP 403\)\.$") as result:
        await themes.download(hass, URL, len(PACKAGE))
    assert TOKEN not in str(result.value) and "temporary" not in str(result.value)


async def test_pages_catalogue_does_not_request_registry_token(hass, aioclient_mock):
    aioclient_mock.get(CATALOG, content=CATALOG_BYTES)
    assert await themes.download(hass, CATALOG, themes.MAX_CATALOG) == CATALOG_BYTES
    assert len(aioclient_mock.mock_calls) == 1
    assert not aioclient_mock.mock_calls[0][3]


async def test_ghcr_blob_can_be_served_directly(hass, aioclient_mock):
    aioclient_mock.get(themes.REGISTRY_TOKEN, json={"token": TOKEN})
    aioclient_mock.get(URL, content=PACKAGE)
    assert await themes.download(hass, URL, len(PACKAGE)) == PACKAGE
    assert aioclient_mock.mock_calls[1][3] == {"Authorization": f"Bearer {TOKEN}"}


async def test_cdn_cannot_redirect_elsewhere_and_never_receives_bearer(hass, aioclient_mock):
    cdn = f"https://{themes.CONTAINER_CDN}/ghcr1/blobs/sha256:{SHA256}?sig=temporary"
    aioclient_mock.get(themes.REGISTRY_TOKEN, json={"token": TOKEN})
    aioclient_mock.get(URL, status=307, headers={"Location": cdn})
    aioclient_mock.get(cdn, status=307, headers={"Location": "https://example.com/package"})
    with pytest.raises(HomeAssistantError, match="Could not download the theme package"):
        await themes.download(hass, URL, len(PACKAGE))
    assert len(aioclient_mock.mock_calls) == 3
    assert not aioclient_mock.mock_calls[2][3]


async def test_token_timeout_is_actionable_without_blob_request(hass, aioclient_mock):
    aioclient_mock.get(themes.REGISTRY_TOKEN, exc=TimeoutError)
    with pytest.raises(HomeAssistantError, match="Downloading the theme timed out"):
        await themes.download(hass, URL, len(PACKAGE))
    assert len(aioclient_mock.mock_calls) == 1


def signed_item(raw):
    """Re-sign malformed bytes to exercise manifest semantics, not only its signature."""
    return ITEM | {
        "manifest": base64.b64encode(raw).decode(),
        "signature": base64.b64encode(TEST_KEY.sign(raw)).decode(),
    }


@pytest.mark.parametrize(
    "data",
    [None, [], {}, {"schema": True, "themes": []}, {"schema": 2, "themes": []}, {"schema": 1, "themes": {}}],
)
def test_catalogue_requires_schema_and_theme_list(data):
    with pytest.raises(ValueError, match="Unsupported theme catalogue"):
        validate_catalog(data)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (42, "Invalid theme catalogue entry"),
        ({k: v for k, v in ITEM.items() if k != "manifest"}, "Invalid theme manifest"),
        (ITEM | {"manifest": {}}, "Invalid theme manifest"),
        (ITEM | {"manifest": "not base64!"}, "Invalid theme manifest"),
        ({k: v for k, v in ITEM.items() if k != "signature"}, "Invalid theme signature"),
        (ITEM | {"signature": []}, "Invalid theme signature"),
        (ITEM | {"signature": "!" * 88}, "Invalid theme signature"),
        (ITEM | {"id": "other"}, "Invalid theme manifest"),
        ({k: v for k, v in ITEM.items() if k != "preview"}, "Invalid theme preview URL"),
        (ITEM | {"preview": []}, "Invalid theme preview URL"),
        (ITEM | {"preview": PREVIEW_ROOT + "cooling.png"}, "Invalid theme preview URL"),
        ({k: v for k, v in ITEM.items() if k != "previews"}, "Invalid theme preview URLs"),
        (ITEM | {"previews": None}, "Invalid theme preview URLs"),
        (ITEM | {"previews": {}}, "Invalid theme preview URLs"),
        (ITEM | {"previews": ITEM["previews"] | {"extra": PREVIEW_ROOT + "off.png"}}, "Invalid theme preview URLs"),
        (ITEM | {"previews": ITEM["previews"] | {"off": 1}}, "Invalid theme preview URLs"),
        (ITEM | {"preview": ITEM["preview"] + f"?v={SHA256[:32]}"}, "Invalid theme preview URLs"),
        (ITEM | {"name": ""}, "Invalid theme metadata"),
        (ITEM | {"author": None}, "Invalid theme metadata"),
        (ITEM | {"author": {"email": "a@example.com"}}, "Invalid theme metadata"),
        (ITEM | {"author": {"name": "A", "url": "javascript:alert(1)"}}, "Invalid theme metadata"),
        (ITEM | {"author": {"name": "A", "email": "not an email"}}, "Invalid theme metadata"),
        (ITEM | {"author": {"name": "A", "phone": "1"}}, "Invalid theme metadata"),
        (ITEM | {"contributors": {"name": "A"}}, "Invalid theme metadata"),
        (ITEM | {"contributors": [{"name": ""}]}, "Invalid theme metadata"),
        (ITEM | {"translations": {"de": {}}}, "Invalid theme metadata"),
        (ITEM | {"translations": {"de": {"title": "x"}}}, "Invalid theme metadata"),
        (ITEM | {"translations": {"de": {"name": "x" * 65}}}, "Invalid theme metadata"),
        (ITEM | {"translations": ["de"]}, "Invalid theme metadata"),
        (ITEM | {"description": "x" * 513}, "Invalid theme metadata"),
    ],
)
def test_catalogue_rejects_malformed_entries(entry, message):
    with pytest.raises(ValueError, match=message):
        validate_catalog({"schema": 1, "themes": [entry]})


def test_catalogue_accepts_translated_names_and_descriptions():
    translated = ITEM | {
        "translations": {"de": {"name": "Papier", "description": "Ein Zifferblatt"}, "fr": {"description": "Un cadran"}}
    }
    assert validate_catalog({"schema": 1, "themes": [translated]}) == [translated]


def test_catalogue_accepts_people_with_emails_and_pages():
    people = {
        "author": {"name": "Ada", "email": "ada@example.com", "url": "https://example.com/ada"},
        "contributors": [{"name": "Grace"}, {"name": "Linus", "email": "linus@example.org"}],
    }
    assert validate_catalog({"schema": 1, "themes": [ITEM | people]}) == [ITEM | people]


@pytest.mark.parametrize(
    "manifest",
    [
        {"schema": True},
        {"api": 2},
        {"id": 12},
        {"version": {}},
        {"size": 0},
        {"size": True},
        {"size": 1.5},
        {"size": themes.MAX_PACKAGE + 1},
        {"sha256": 1},
        {"sha256": "A" * 64},
        {"sha256": "0" * 63},
        {"unpacked_size": 0},
        {"unpacked_size": False},
        {"unpacked_size": themes.MAX_UNPACKED + 1},
        {"extra": "unknown"},
    ],
)
def test_valid_signature_cannot_make_malformed_manifest_valid(manifest):
    modified = MANIFEST | manifest
    item = signed_item(json.dumps(modified).encode()) | {
        "id": modified["id"],
        "version": modified["version"],
        "url": themes.BLOB_ROOT + str(modified["sha256"]),
    }
    with pytest.raises(ValueError, match="Invalid theme manifest"):
        themes.manifest_for(item)


@pytest.mark.parametrize(
    "raw",
    [
        b"not JSON",
        b"[]",
        b"null",
        json.dumps({k: v for k, v in MANIFEST.items() if k != "size"}).encode(),
        json.dumps(MANIFEST).encode("utf-16"),
        SIGNED[:-1] + b', "size": 1}',
        b" " * themes.MAX_MANIFEST + SIGNED,
    ],
)
def test_signed_bytes_must_be_exact_utf8_manifest_object(raw):
    with pytest.raises(ValueError, match="Invalid theme manifest"):
        themes.manifest_for(signed_item(raw))


def test_catalogue_rejects_duplicate_ids():
    with pytest.raises(ValueError, match="Duplicate theme"):
        validate_catalog({"schema": 1, "themes": [ITEM, ITEM]})


async def test_malformed_catalogue_refresh_keeps_only_last_verified_index(hass):
    catalog = ThemeCatalog(hass)
    with patch.object(themes, "download", return_value=CATALOG_BYTES):
        assert (await catalog.get())["themes"] == [ITEM]
    # A duplicate JSON key must not silently replace the signed catalogue.
    malformed = b'{"schema":1,"themes":[],"themes":[' + json.dumps(ITEM).encode() + b"]}"
    with patch.object(themes, "download", return_value=malformed):
        result = await catalog.get(refresh=True)
    assert result["themes"] == [ITEM]
    assert result["warning_key"] == "theme_catalogue_stale"
    assert await catalog.store.async_load() == [ITEM]


async def test_equal_size_corrupt_download_is_refused_before_mqtt_or_persistence(hass, mqtt_mock, device):
    _, manager, _ = device
    messages = firmware(hass, mqtt_mock)
    corrupt = bytes([PACKAGE[0] ^ 1]) + PACKAGE[1:]
    assert len(corrupt) == len(PACKAGE)

    async def download(_hass, url, _limit):
        return CATALOG_BYTES if url == CATALOG else corrupt

    with patch.object(themes, "download", side_effect=download):
        await manager.action("install", ITEM["id"], ThemeCatalog(hass))
        await manager.task
    assert manager.progress["state"] == "error"
    assert "does not match" in manager.progress["error"]
    assert manager.pending is None and await manager.store.async_load() is None
    assert messages == []


async def test_package_download_is_bounded_by_signed_size(hass, aioclient_mock):
    aioclient_mock.get(themes.REGISTRY_TOKEN, json={"token": TOKEN})
    aioclient_mock.get(URL, content=PACKAGE + b"extra")
    with pytest.raises(HomeAssistantError, match="larger than its catalogue entry allows"):
        await themes.download(hass, URL, len(PACKAGE))


@pytest.mark.parametrize("resume_offset", [0, len(PACKAGE)])
async def test_finish_validation_failure_keeps_pending_job_and_can_retry(hass, mqtt_mock, device, resume_offset):
    _, manager, select_id = device
    first = firmware(hass, mqtt_mock, finish_error="Theme validation failed")

    async def download(_hass, url, _limit):
        return CATALOG_BYTES if url == CATALOG else PACKAGE

    with patch.object(themes, "download", side_effect=download):
        await manager.action("install", ITEM["id"], ThemeCatalog(hass))
        await manager.task
    assert first[-1]["op"] == "finish"
    assert manager.progress["state"] == "error"
    assert manager.progress["error_key"] == "theme_device_error"
    assert manager.pending == await manager.store.async_load()
    assert hass.states.get(select_id).attributes["theme_pending"]
    assert all(request["op"] != "activate" for request in first)
    replay = firmware(hass, mqtt_mock, offset=resume_offset)
    await manager.action("retry", "", ThemeCatalog(hass))
    await manager.task
    assert {r["job"] for r in first + replay} == {first[0]["job"]}
    assert replay[0]["op"] == "begin" and replay[-1]["op"] == "finish"
    assert [r["offset"] for r in replay if r["op"] == "chunk"] == list(range(resume_offset, len(PACKAGE), 8))
    assert manager.progress["state"] == "installed"
    assert manager.pending is None and await manager.store.async_load() is None


async def test_corrupt_persisted_package_cannot_be_sent_on_retry(hass, mqtt_mock, device):
    _, manager, _ = device
    messages = firmware(hass, mqtt_mock)
    corrupted = bytes([PACKAGE[0] ^ 1]) + PACKAGE[1:]
    pending = {
        "job": "d96fb742-ac5f-4bc0-b7bd-0c0c89cfec5b",
        "item": ITEM,
        "package": base64.b64encode(corrupted).decode(),
    }
    await manager.store.async_save(pending)
    manager.pending = pending
    await manager.action("retry", "", ThemeCatalog(hass))
    await manager.task
    assert manager.progress["state"] == "error"
    assert manager.progress["error_key"] == "theme_cached_package_mismatch"
    assert messages == []
    assert manager.pending == await manager.store.async_load()
    await manager.action("cancel", "", ThemeCatalog(hass))
    await manager.task
    assert messages == [{"op": "cancel", "job": pending["job"]}]
    assert manager.pending is None


async def test_lost_finish_ack_replays_same_job_and_accepts_committed_receipt(hass, mqtt_mock, device):
    _, manager, _ = device
    job = "d96fb742-ac5f-4bc0-b7bd-0c0c89cfec5b"
    pending = {"job": job, "item": ITEM, "package": base64.b64encode(PACKAGE).decode()}
    await manager.store.async_save(pending)
    manager.pending = pending
    requests = []

    async def committed_without_ack(topic, payload, *args, **kwargs):
        if topic != f"{BASE}/set/theme_install":
            return
        request = json.loads(payload)
        requests.append(request)
        if request["op"] == "begin":
            async_fire_mqtt_message(
                hass,
                f"{BASE}/theme_install/status",
                json.dumps({"job": job, "state": "receiving", "offset": len(PACKAGE)}),
            )

    mqtt_mock.async_publish.side_effect = committed_without_ack
    with patch.object(themes, "TIMEOUT", 0.01):
        await manager.action("retry", "", ThemeCatalog(hass))
        await manager.task
    assert [r["op"] for r in requests] == ["begin", "finish", "finish", "finish"]
    assert {r["job"] for r in requests} == {job}
    assert manager.pending == await manager.store.async_load()
    assert manager.progress["state"] == "error"
    assert manager.progress["error_key"] == "theme_no_response"

    async def receipt(topic, payload, *args, **kwargs):
        if topic != f"{BASE}/set/theme_install":
            return
        request = json.loads(payload)
        assert request["op"] == "begin" and request["job"] == job
        async_fire_mqtt_message(
            hass,
            f"{BASE}/theme_install/status",
            json.dumps({"job": job, "state": "installed", "id": ITEM["id"], "sha256": SHA256}),
        )

    mqtt_mock.async_publish.side_effect = receipt
    await manager.action("retry", "", ThemeCatalog(hass))
    await manager.task
    assert manager.progress["state"] == "installed"
    assert manager.pending is None and await manager.store.async_load() is None


async def test_unverified_catalogue_never_offers_install_or_sends_mqtt(hass, mqtt_mock, device):
    _, manager, _ = device
    messages = firmware(hass, mqtt_mock)
    malformed = ITEM | {"preview": None}
    catalog = ThemeCatalog(hass)
    with patch.object(themes, "download", return_value=json.dumps({"schema": 1, "themes": [malformed]}).encode()):
        result = await catalog.get()
        assert result["themes"] == []
        assert result["warning_key"] == "theme_catalogue_missing"
        with pytest.raises(HomeAssistantError, match="theme is no longer in the catalogue"):
            await manager.action("install", ITEM["id"], catalog)
    assert messages == []
    assert manager.pending is None and await manager.store.async_load() is None


def scripted(hass, mqtt_mock, replies):
    """A thermostat answering each request with the next reply for its op (None stays silent)."""
    messages = []

    async def publish(topic, payload, *args, **kwargs):
        if topic != f"{BASE}/set/theme_install":
            return
        request = json.loads(payload)
        messages.append(request)
        reply = replies[request["op"]].pop(0) if replies.get(request["op"]) else None
        if reply is not None:
            async_fire_mqtt_message(hass, f"{BASE}/theme_install/status", json.dumps({"job": request["job"]} | reply))

    mqtt_mock.async_publish.side_effect = publish
    return messages


async def test_a_busy_link_is_waited_out_with_the_same_job(hass, mqtt_mock, device):
    _, manager, _ = device
    messages = scripted(
        hass, mqtt_mock, {"activate": [{"state": "error", "error": "theme installer busy"}, {"state": "active"}]}
    )
    with patch.object(themes.asyncio, "sleep", return_value=None):
        await manager.action("activate", "local", ThemeCatalog(hass))
        await manager.task
    assert [m["op"] for m in messages] == ["activate", "activate"]
    assert messages[0]["job"] == messages[1]["job"]
    assert manager.progress["state"] == "active"


async def test_a_running_transfer_can_be_cancelled(hass, mqtt_mock, device):
    _, manager, _ = device
    messages = scripted(
        hass, mqtt_mock, {"begin": [{"state": "receiving", "offset": 0}], "cancel": [{"state": "cancelled"}]}
    )

    async def download(_hass, url, _limit):
        return CATALOG_BYTES if url == CATALOG else PACKAGE

    with patch.object(themes, "download", side_effect=download):
        await manager.action("install", "paper", ThemeCatalog(hass))
        while not any(m["op"] == "chunk" for m in messages):
            await asyncio.sleep(0)
        assert manager.busy
        await manager.action("cancel", "", ThemeCatalog(hass))
        await manager.task
    assert messages[-1]["op"] == "cancel"
    assert messages[-1]["job"] == messages[0]["job"]
    assert manager.progress["state"] == "cancelled"
    assert manager.pending is None
    assert await manager.store.async_load() is None


async def test_a_job_the_thermostat_cancelled_is_cleared_on_resume(hass, mqtt_mock, device):
    _, manager, _ = device
    job = "d96fb742-ac5f-4bc0-b7bd-0c0c89cfec5b"
    manager.pending = {"job": job, "item": ITEM, "package": base64.b64encode(PACKAGE).decode()}
    await manager.store.async_save(manager.pending)
    scripted(hass, mqtt_mock, {"begin": [{"state": "cancelled"}]})
    await manager.action("retry", "", ThemeCatalog(hass))
    await manager.task
    assert manager.progress["state"] == "cancelled"
    assert manager.pending is None
    assert await manager.store.async_load() is None


async def test_removing_the_entry_deletes_its_saved_job(hass, mqtt_mock, device):
    entry, manager, _ = device
    await manager.store.async_save({"job": "d96fb742-ac5f-4bc0-b7bd-0c0c89cfec5b", "item": ITEM, "package": "x"})
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert await themes.ThemeManager._store(hass, entry).async_load() is None


async def serve(_hass, url, _limit):
    """The catalogue and the theme's package, as GitHub serves them."""
    return CATALOG_BYTES if url == CATALOG else PACKAGE


def with_paper(hass, sha256, version="0.9.0"):
    """The thermostat's inventory with an older Paper from the catalogue."""
    paper = {"id": "paper", "label": "Paper", "source": "managed", "version": version, "sha256": sha256}
    async_fire_mqtt_message(
        hass, f"{BASE}/theme_install/inventory", json.dumps(INVENTORY | {"themes": [*INVENTORY["themes"], paper]})
    )


def theme_update(hass, entry, theme_id):
    unique_id = f"{entity_prefix(only(entry))}-theme_update-{theme_id}"
    return er.async_get(hass).async_get_entity_id("update", "unfr0zen", unique_id)


async def test_a_catalogue_theme_on_the_thermostat_is_updated_from_home_assistant(hass, mqtt_mock, device):
    entry, manager, _ = device
    with_paper(hass, "0" * 64)
    await hass.async_block_till_done()
    paper = theme_update(hass, entry, "paper")
    # Until the catalogue loads, the installed revision is the latest known.
    assert hass.states.get(paper).state == "off"
    with patch.object(themes, "download", side_effect=serve):
        async_fire_time_changed(hass, dt_util.utcnow() + CATALOG_DELAY)
        await hass.async_block_till_done()
    state = hass.states.get(paper)
    assert state.state == "on"
    assert state.attributes["installed_version"] == "0.9.0"
    assert state.attributes["latest_version"] == ITEM["version"]
    assert state.attributes["title"] == "Paper"
    assert state.attributes["entity_picture"] == ITEM["preview"]
    assert state.attributes["release_url"] == "https://github.com/unfr0zen/themes/tree/main/themes/paper"

    messages = firmware(hass, mqtt_mock)
    with patch.object(themes, "download", side_effect=serve):
        await hass.services.async_call("update", "install", {"entity_id": paper}, blocking=True)
    assert [m["op"] for m in messages] == ["begin", "chunk", "chunk", "chunk", "finish"]
    assert manager.progress == {"state": "installed", "id": "paper", "offset": len(PACKAGE), "size": len(PACKAGE)}
    with_paper(hass, SHA256, ITEM["version"])
    await hass.async_block_till_done()
    assert hass.states.get(paper).state == "off"
    # The catalogue's package is installed, whatever version the thermostat reports.
    with_paper(hass, SHA256, "0.9.0")
    await hass.async_block_till_done()
    assert hass.states.get(paper).state == "off"


async def test_a_release_the_thermostat_refuses_fails_the_update(hass, mqtt_mock, device):
    entry, _, _ = device
    with_paper(hass, "0" * 64)
    with patch.object(themes, "download", side_effect=serve):
        await theme_catalog(hass).get()
        firmware(hass, mqtt_mock, finish_error="theme failed runtime validation")
        with pytest.raises(HomeAssistantError) as raised:
            await hass.services.async_call(
                "update", "install", {"entity_id": theme_update(hass, entry, "paper")}, blocking=True
            )
    assert raised.value.translation_key == "theme_device_cannot_draw"


async def test_updates_queue_rather_than_find_the_thermostat_busy(hass, mqtt_mock, device):
    _, manager, _ = device
    with_paper(hass, "0" * 64)
    messages = firmware(hass, mqtt_mock)
    catalog = theme_catalog(hass)
    held = asyncio.Event()

    async def slow(hass, url, limit):
        # The first package download is held until the second install has asked.
        if url != CATALOG and not held.is_set():
            await held.wait()
        return await serve(hass, url, limit)

    with patch.object(themes, "download", side_effect=slow):
        first = asyncio.create_task(manager.install("paper", catalog))
        while not manager.busy:
            await asyncio.sleep(0)
        second = asyncio.create_task(manager.install("paper", catalog))
        for _ in range(20):
            await asyncio.sleep(0)
        held.set()
        await asyncio.gather(first, second)
    begins = [m["job"] for m in messages if m["op"] == "begin"]
    assert len(begins) == 2 and begins[0] != begins[1]


async def test_theme_updates_follow_the_thermostats_catalogue_themes(hass, device):
    entry, _, select_id = device
    await hass.async_block_till_done()
    # Stock and local themes have no catalogue release to update to.
    assert theme_update(hass, entry, "stock") is None
    assert theme_update(hass, entry, "local") is None
    old = theme_update(hass, entry, "old")
    assert hass.states.get(old).state == "off", "not in the catalogue: nothing to update to"
    with_paper(hass, "0" * 64)
    await hass.async_block_till_done()
    assert theme_update(hass, entry, "paper")
    registry = er.async_get(hass)
    updates = [e for e in er.async_entries_for_config_entry(registry, entry.entry_id) if e.domain == "update"]
    assert len(updates) == 3
    assert all(e.entity_category == EntityCategory.DIAGNOSTIC for e in updates)
    assert registry.async_get(select_id).entity_category == EntityCategory.CONFIG
    # Removed from the thermostat, its update goes; no inventory removes nothing.
    async_fire_mqtt_message(hass, f"{BASE}/theme_install/inventory", "")
    await hass.async_block_till_done()
    assert theme_update(hass, entry, "paper") and theme_update(hass, entry, "old")
    async_fire_mqtt_message(hass, f"{BASE}/theme_install/inventory", json.dumps(INVENTORY))
    await hass.async_block_till_done()
    assert theme_update(hass, entry, "paper") is None
    assert theme_update(hass, entry, "old")
