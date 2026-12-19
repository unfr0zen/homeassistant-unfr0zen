"""One entry per unit: entries of the same unit merged without deleting
anything, each connection keeping its device and entities, and the sidebar
panel's list."""

from datetime import timedelta
import json
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import homeassistant.util.dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
    async_fire_time_changed,
)

from custom_components.unfr0zen.const import DOMAIN
from custom_components.unfr0zen.link import entity_prefix, links, per_link
from custom_components.unfr0zen.merge import async_merge, preferred
from custom_components.unfr0zen.panel import thermostats

from .conftest import only, week
from .test_calendar_mqtt import BASE
from .test_hot_water_mqtt import setup as setup_mqtt
from .test_hot_water_z2m import DEVICE, devices, setup as setup_z2m

SERIAL = "09AA01AC25160NMZ"
MQTT = {"transport": "nestlocal", "base": f"nestlocal/{SERIAL}"}
Z2M = {"transport": "zigbee2mqtt", "base": "zigbee2mqtt", "friendly_name": "nest", "ieee": "0x1"}
# The screen settings and maintenance bands, by their key in the panel and the firmware's state.
SETTINGS = {
    "screen_brightness": "number",
    "screen_brightness_auto": "switch",
    "screen_timeout": "number",
    "screen_always_on": "switch",
    "heat_band": "number",
    "heat_band_auto": "switch",
    "cool_band": "number",
    "cool_band_auto": "switch",
    "stock_temperature_rounding": "switch",
}


def old_entry(hass, data, unique_id, serial=None, title="Nest Thermostat"):
    """An entry as version 1 made it: one connection, its unfr0zen device and a theme select."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=unique_id, title=title, data=data, version=1)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)}, name=title, serial_number=serial
    )
    select = er.async_get(hass).async_get_or_create(
        "select", DOMAIN, f"{unique_id}-theme", config_entry=entry, device_id=device.id
    )
    return entry, device, select


def matter_device(hass, serial=SERIAL):
    matter = MockConfigEntry(domain="matter")
    matter.add_to_hass(hass)
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=matter.entry_id, identifiers={("matter", "deviceid_X-1")}, serial_number=serial
    )


async def test_entries_of_one_unit_merge_keeping_every_device_and_entity(hass):
    zigbee, zigbee_device, zigbee_select = old_entry(hass, Z2M, "zigbee2mqtt:0x1", serial=SERIAL.lower())
    matter, matter_dev, matter_select = old_entry(
        hass, {"transport": "matter", "device_id": matter_device(hass).id}, "matter:abc"
    )
    mqtt, mqtt_device, mqtt_select = old_entry(hass, MQTT, f"nestlocal:nestlocal/{SERIAL}")
    other, *_ = old_entry(hass, {"transport": "nestlocal", "base": "nestlocal/OTHER"}, "nestlocal:nestlocal/OTHER")
    unknown, *_ = old_entry(hass, {**Z2M, "ieee": "0x2"}, "zigbee2mqtt:0x2")

    await async_merge(hass)

    entries = {entry.entry_id for entry in hass.config_entries.async_entries(DOMAIN)}
    assert entries == {mqtt.entry_id, other.entry_id, unknown.entry_id}
    assert (mqtt.unique_id, mqtt.version) == (SERIAL, 3)
    found = mqtt.data["connections"]
    assert [c["transport"] for c in found] == ["nestlocal", "matter", "zigbee2mqtt"]
    # Each connection keeps the entry it was, which keys its theme job, and its entities' prefix.
    assert [c["device_key"] for c in found] == [mqtt.entry_id, matter.entry_id, zigbee.entry_id]
    assert [c["entity_prefix"] for c in found] == [f"nestlocal:nestlocal/{SERIAL}", "matter:abc", "zigbee2mqtt:0x1"]
    # Every device and entity stays, with its id, now the unit's entry's.
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    for device, select in ((mqtt_device, mqtt_select), (matter_dev, matter_select), (zigbee_device, zigbee_select)):
        entity = registry.async_get(select.entity_id)
        assert (entity.config_entry_id, entity.device_id, entity.unique_id) == (
            mqtt.entry_id,
            device.id,
            select.unique_id,
        )
        assert devices.async_get(device.id).config_entry_id == mqtt.entry_id
    assert other.unique_id == "OTHER" and len(other.data["connections"]) == 1
    # A Zigbee unit that hasn't reported its serial keeps its key.
    assert (unknown.unique_id, unknown.version) == ("zigbee2mqtt:0x2", 3)


async def test_the_preferred_connection_is_the_best_that_reaches_the_unit(hass):
    entities = er.async_get(hass)
    mqtt_entry = MockConfigEntry(domain="mqtt")
    mqtt_entry.add_to_hass(hass)
    nest = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id, identifiers={("mqtt", f"nestlocal_{SERIAL.lower()}")}
    )
    mqtt_climate = entities.async_get_or_create("climate", "mqtt", "a", config_entry=mqtt_entry, device_id=nest.id)
    matter = matter_device(hass)
    matter_climate = entities.async_get_or_create("climate", "matter", "b", device_id=matter.id)
    entry, *_ = old_entry(hass, MQTT, f"nestlocal:nestlocal/{SERIAL}")
    _matter_entry, *_ = old_entry(hass, {"transport": "matter", "device_id": matter.id}, "matter:abc")
    await async_merge(hass)

    hass.states.async_set(mqtt_climate.entity_id, "unavailable")
    hass.states.async_set(matter_climate.entity_id, "heat")
    assert preferred(hass, entry).data["transport"] == "matter"
    hass.states.async_set(mqtt_climate.entity_id, "heat")
    assert preferred(hass, entry).data["transport"] == "nestlocal"
    hass.states.async_set(matter_climate.entity_id, "unavailable")
    hass.states.async_set(mqtt_climate.entity_id, "unavailable")
    assert preferred(hass, entry).data["transport"] == "nestlocal", "none reaches it: the best"
    assert len(links(entry)) == 2


async def test_the_panel_lists_each_unit_with_each_connections_entities(hass):
    matter = matter_device(hass)
    mqtt, mqtt_device, mqtt_select = old_entry(hass, MQTT, f"nestlocal:nestlocal/{SERIAL}")
    _, _matter_dev, matter_select = old_entry(hass, {"transport": "matter", "device_id": matter.id}, "matter:abc")
    area = ar.async_get(hass).async_create("Hallway")
    dr.async_get(hass).async_update_device(mqtt_device.id, area_id=area.id)
    disabled, *_ = old_entry(hass, {**MQTT, "base": "nestlocal/X"}, "nestlocal:nestlocal/X")
    await async_merge(hass)
    await hass.config_entries.async_set_disabled_by(disabled.entry_id, ConfigEntryDisabler.USER)
    hass.config_entries.async_update_entry(mqtt, title="Hall")

    (unit,) = thermostats(hass)

    assert (unit["key"], unit["name"], unit["area"]) == (SERIAL, "Hall", "Hallway")
    assert [c["protocol"] for c in unit["connections"]] == ["mqtt", "matter"]
    assert [c["entities"]["themes"] for c in unit["connections"]] == [mqtt_select.entity_id, matter_select.entity_id]
    assert unit["connections"][1]["device_id"] == matter.id


async def test_zigbee2mqtt_learns_the_serial_the_unit_reports(hass, mqtt_mock):
    entry, _ = await setup_z2m(hass, mqtt_mock, devices(), {"heating_times": week()})
    device = only(entry).runtime_data.device
    assert dr.async_get(hass).async_get(device.id).serial_number is None
    async_fire_mqtt_message(hass, DEVICE, json.dumps({"serial_number": SERIAL}))
    await hass.async_block_till_done()
    assert dr.async_get(hass).async_get(device.id).serial_number == SERIAL
    # With its serial known, the entry is keyed by it.
    assert entry.unique_id == SERIAL
    async_fire_mqtt_message(hass, DEVICE, json.dumps({"temperature": 20}))
    await hass.async_block_till_done()
    assert dr.async_get(hass).async_get(device.id).serial_number == SERIAL


async def test_ignored_and_disabled_entries_are_left_as_they_are(hass):
    ignored = MockConfigEntry(domain=DOMAIN, source="ignore", unique_id=SERIAL, data={}, version=1)
    ignored.add_to_hass(hass)
    mqtt, *_ = old_entry(hass, MQTT, f"nestlocal:nestlocal/{SERIAL}")
    matter, *_ = old_entry(hass, {"transport": "matter", "device_id": matter_device(hass).id}, "matter:abc")
    await hass.config_entries.async_set_disabled_by(matter.entry_id, ConfigEntryDisabler.USER)

    await async_merge(hass)

    # The ignored discovery keeps suppressing it; the disabled connection stays its own, and off.
    assert (ignored.version, dict(ignored.data), ignored.unique_id) == (1, {}, SERIAL)
    assert hass.config_entries.async_get_entry(matter.entry_id) is matter and matter.disabled_by
    assert [c["transport"] for c in mqtt.data["connections"]] == ["nestlocal"]
    assert mqtt.unique_id == f"nestlocal:nestlocal/{SERIAL}", "its serial is the ignored discovery's"


async def test_an_entry_being_set_up_is_merged_after(hass):
    mqtt, *_ = old_entry(hass, MQTT, f"nestlocal:nestlocal/{SERIAL}")
    matter, *_ = old_entry(hass, {"transport": "matter", "device_id": matter_device(hass).id}, "matter:abc")
    matter.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
    await async_merge(hass)
    assert hass.config_entries.async_get_entry(matter.entry_id) is matter
    matter.mock_state(hass, ConfigEntryState.NOT_LOADED)
    await async_merge(hass)
    assert hass.config_entries.async_get_entry(matter.entry_id) is None
    assert [c["transport"] for c in mqtt.data["connections"]] == ["nestlocal", "matter"]


async def test_other_connections_start_while_mqtt_is_not_ready(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={"connections": [MQTT, {"transport": "matter", "device_id": "x"}]},
    )
    entry.add_to_hass(hass)
    started = []

    async def setup_link(hass, item):
        started.append(item.data["transport"])

    with (
        patch("custom_components.unfr0zen.mqtt.async_wait_for_mqtt_client", return_value=False),
        patch("custom_components.unfr0zen._setup_link", side_effect=setup_link),
        patch("custom_components.unfr0zen.PLATFORMS", []),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
    assert started == ["matter"]
    assert entry.state is ConfigEntryState.LOADED


async def test_a_connection_not_ready_is_retried_on_its_own(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={"connections": [MQTT, {"transport": "matter", "device_id": "x"}]},
    )
    entry.add_to_hass(hass)
    calls = []

    async def setup(hass, item, add):
        calls.append(item.data["transport"])
        if item.data["transport"] == "nestlocal" and calls.count("nestlocal") == 1:
            raise PlatformNotReady("no schedule yet")

    await per_link(setup)(hass, entry, lambda *args, **kwargs: None)
    assert calls == ["nestlocal", "matter"], "the next connection is not held back"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert calls == ["nestlocal", "matter", "nestlocal"], "only the one not ready is tried again"


async def test_renaming_the_entry_renames_its_devices(hass, mqtt_mock):
    entry, _ = await setup_z2m(hass, mqtt_mock, devices(), {"heating_times": week()})
    device = only(entry).runtime_data.device
    assert dr.async_get(hass).async_get(device.id).name == "Hallway · Zigbee"
    hass.config_entries.async_update_entry(entry, title="Landing")
    await hass.async_block_till_done()
    assert dr.async_get(hass).async_get(device.id).name == "Landing · Zigbee"


async def test_each_connection_names_the_boiler_its_integration_lists(hass):
    mqtt_owner = MockConfigEntry(domain="mqtt")
    mqtt_owner.add_to_hass(hass)
    boiler = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_owner.entry_id, identifiers={("mqtt", f"nestlocal_{SERIAL.lower()}_boiler")}
    )
    matter = matter_device(hass)
    old_entry(hass, MQTT, f"nestlocal:nestlocal/{SERIAL}")
    old_entry(hass, {"transport": "matter", "device_id": matter.id}, "matter:abc")
    await async_merge(hass)

    (unit,) = thermostats(hass)

    assert [c["boiler_device_id"] for c in unit["connections"]] == [boiler.id, None]


async def test_each_connection_lists_the_sensors_its_integration_links_to_the_unit(hass):
    mqtt_owner = MockConfigEntry(domain="mqtt")
    mqtt_owner.add_to_hass(hass)
    devices = dr.async_get(hass)
    nest = devices.async_get_or_create(
        config_entry_id=mqtt_owner.entry_id, identifiers={("mqtt", f"nestlocal_{SERIAL.lower()}")}
    )
    for key, name, model in [
        ("b", "Office Temperature Sensor", "Nest Temperature Sensor"),
        ("a", "Hall Temperature Sensor", "Nest Temperature Sensor"),
        ("c", "Boiler", "Boiler"),
    ]:
        devices.async_get_or_create(
            config_entry_id=mqtt_owner.entry_id,
            identifiers={("mqtt", key)},
            name=name,
            model=model,
            via_device_id=nest.id,
        )
    old_entry(hass, MQTT, f"nestlocal:nestlocal/{SERIAL}")
    await async_merge(hass)

    (unit,) = thermostats(hass)

    assert [s["name"] for s in unit["connections"][0]["sensors"]] == [
        "Hall Temperature Sensor",
        "Office Temperature Sensor",
    ]


async def test_the_panel_lists_each_setting_once_the_unit_reports_it(hass, mqtt_mock):
    entry = await setup_mqtt(hass, {"heating_times": week()})
    (unit,) = thermostats(hass)
    assert not set(SETTINGS) & set(unit["connections"][0]["entities"]), "firmware that reports none has none"

    reported = {
        "screen_brightness": 40,
        "screen_brightness_auto": False,
        "screen_timeout": 30,
        "screen_always_on": False,
        "heat_band": 0.39,
        "heat_band_auto": True,
        "cool_band": 0.28,
        "cool_band_auto": False,
        "stock_temperature_rounding": True,
    }
    async_fire_mqtt_message(hass, f"{BASE}/state", json.dumps(reported))
    await hass.async_block_till_done()

    (unit,) = thermostats(hass)
    registry = er.async_get(hass)
    prefix = entity_prefix(only(entry))
    expected = {
        key: registry.async_get_entity_id(domain, DOMAIN, f"{prefix}-{key}") for key, domain in SETTINGS.items()
    }
    assert all(expected.values())
    assert {key: unit["connections"][0]["entities"].get(key) for key in SETTINGS} == expected
