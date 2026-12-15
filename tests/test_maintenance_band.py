"""The maintenance band controls follow each transport's reports, and only a
unit that reports its bands has them."""

import json
import logging
import struct
from unittest.mock import patch

from homeassistant.core import ServiceCall
from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.unfr0zen.link import entity_prefix

from .conftest import only, week
from .test_calendar_mqtt import BASE
from .test_hot_water_mqtt import setup
from .test_hot_water_z2m import DEVICE, IEEE, devices, setup as setup_z2m


def single(value):
    """`value` in single precision, as a Zigbee cluster keeps it."""
    return struct.unpack("f", struct.pack("f", value))[0]


KEYS = {"heat_band": "number", "heat_band_auto": "switch", "cool_band": "number", "cool_band_auto": "switch"}
OPTIONS = ["Auto", "0.2 °C", "0.3 °C", "0.4 °C", "0.5 °C", "0.8 °C", "Custom"]
# The same unit showing °F.
OPTIONS_F = ["Auto", "0.3 °F", "0.5 °F", "0.7 °F", "1 °F", "1.5 °F", "Custom"]


def bands(hass, entry):
    """The entry's band controls, by key."""
    registry = er.async_get(hass)
    found = {}
    for key, domain in KEYS.items():
        if entity := registry.async_get_entity_id(domain, "unfr0zen", f"{entity_prefix(only(entry))}-{key}"):
            found[key] = entity
    return found


def problems(caplog):
    """What the integration logged as a warning or an error since `caplog` was cleared."""
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING and "unfr0zen" in r.name]


def assert_no_bands(hass, entry, caplog, shown):
    """A unit whose firmware has no bands: its `shown` setting, no band control, nothing logged."""
    reported = set(only(entry).runtime_data.display.data)
    assert shown in reported
    assert not set(KEYS) & reported
    assert bands(hass, entry) == {}
    assert problems(caplog) == []


async def native(hass, transport):
    """An entry for the unit over ZHA or Matter, its calendars offline, with
    the integration that owns the unit's device."""
    owner = MockConfigEntry(domain=transport)
    owner.add_to_hass(hass)
    source = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={(transport, IEEE)}, name="Hall"
    )
    data = {"ieee": IEEE} if transport == "zha" else {"device_id": source.id}
    entry = MockConfigEntry(domain="unfr0zen", data={"transport": transport, **data})
    entry.add_to_hass(hass)
    with patch("custom_components.unfr0zen.calendar.async_start_calendars", side_effect=PlatformNotReady("offline")):
        assert await hass.config_entries.async_setup(entry.entry_id)
    return entry, owner, source


def record(hass, domain, *services):
    """The calls of `domain`'s `services`, which no longer reach an entity."""
    received = []

    async def call(call: ServiceCall):
        received.append((call.service, dict(call.data)))

    for service in services:
        hass.services.async_register(domain, service, call)
    return received


async def test_mqtt_bands_appear_once_reported_and_write_their_topics(hass, mqtt_mock, caplog):
    hass.config.units = US_CUSTOMARY_SYSTEM
    older = {"screen_timeout": 30, "screen_brightness_auto": True}
    entry = await setup(hass, {"heating_times": week(), "state": older})
    caplog.clear()
    async_fire_mqtt_message(hass, f"{BASE}/state", json.dumps(older))
    await hass.async_block_till_done()
    assert_no_bands(hass, entry, caplog, "screen_timeout")

    reported = {"heat_band": 0.28, "heat_band_auto": False, "cool_band": None, "cool_band_auto": True}
    async_fire_mqtt_message(hass, f"{BASE}/state", json.dumps(older | reported))
    await hass.async_block_till_done()
    found = bands(hass, entry)
    assert set(found) == set(KEYS)
    heat = hass.states.get(found["heat_band"])
    # A band in °C even where Home Assistant shows temperatures in °F.
    assert (heat.state, heat.attributes["unit_of_measurement"]) == ("0.28", "°C")
    assert heat.attributes["device_class"] == "temperature_delta"
    assert (heat.attributes["min"], heat.attributes["max"], heat.attributes["step"]) == (0.17, 0.83, 0.01)
    assert hass.states.get(found["cool_band"]).state == "unknown"
    assert hass.states.get(found["heat_band_auto"]).state == "off"
    assert hass.states.get(found["cool_band_auto"]).state == "on"
    for domain, key, service, fields, payload in [
        ("number", "heat_band", "set_value", {"value": 0.333}, "0.33"),
        ("number", "cool_band", "set_value", {"value": 0.61}, "0.61"),
        ("switch", "heat_band_auto", "turn_on", {}, "ON"),
        ("switch", "cool_band_auto", "turn_off", {}, "OFF"),
    ]:
        await hass.services.async_call(domain, service, {"entity_id": found[key], **fields}, blocking=True)
        assert mqtt_mock.async_publish.call_args.args[:2] == (f"{BASE}/set/{key}", payload)

    # In °F, once picked for the entity: 1.8 times, no offset, the limits 0.3 to 1.5.
    er.async_get(hass).async_update_entity_options(found["heat_band"], "number", {"unit_of_measurement": "°F"})
    await hass.async_block_till_done()
    heat = hass.states.get(found["heat_band"])
    assert (heat.state, heat.attributes["unit_of_measurement"]) == ("0.5", "°F")
    assert (heat.attributes["min"], heat.attributes["max"]) == (0.3, 1.5)
    for fahrenheit, payload in [(0.31, "0.17"), (0.5, "0.28"), (1.49, "0.83")]:
        await hass.services.async_call(
            "number", "set_value", {"entity_id": found["heat_band"], "value": fahrenheit}, blocking=True
        )
        assert mqtt_mock.async_publish.call_args.args[:2] == (f"{BASE}/set/heat_band", payload)
    assert problems(caplog) == []


async def test_z2m_bands_appear_once_reported_and_write_json(hass, mqtt_mock, caplog):
    entry, sent = await setup_z2m(hass, mqtt_mock, devices(), {"heating_times": week()})
    caplog.clear()
    async_fire_mqtt_message(hass, DEVICE, '{"screen_always_on":"OFF","screen_timeout":60}')
    await hass.async_block_till_done()
    assert_no_bands(hass, entry, caplog, "screen_timeout")

    async_fire_mqtt_message(hass, DEVICE, '{"heat_band":0.39,"heat_band_auto":"ON"}')
    async_fire_mqtt_message(hass, DEVICE, '{"cool_band":0.56,"cool_band_auto":"OFF"}')
    await hass.async_block_till_done()
    found = bands(hass, entry)
    assert set(found) == set(KEYS)
    assert float(hass.states.get(found["heat_band"]).state) == 0.39
    assert float(hass.states.get(found["cool_band"]).state) == 0.56
    assert hass.states.get(found["heat_band_auto"]).state == "on"
    assert hass.states.get(found["cool_band_auto"]).state == "off"
    for domain, key, service, fields, message in [
        ("number", "heat_band", "set_value", {"value": 0.28}, {"heat_band": 0.28}),
        ("number", "cool_band", "set_value", {"value": 0.83}, {"cool_band": 0.83}),
        ("switch", "heat_band_auto", "turn_off", {}, {"heat_band_auto": "OFF"}),
        ("switch", "cool_band_auto", "turn_on", {}, {"cool_band_auto": "ON"}),
    ]:
        await hass.services.async_call(domain, service, {"entity_id": found[key], **fields}, blocking=True)
        assert sent[-1] == (f"{DEVICE}/set", message)
    assert problems(caplog) == []


async def test_zha_bands_follow_their_outputs(hass, caplog):
    entry, owner, source = await native(hass, "zha")
    caplog.clear()
    registry = er.async_get(hass)
    # Firmware without bands: the screen's outputs alone.
    dimmer = registry.async_get_or_create(
        "number", "zha", f"{IEEE}-42-13", config_entry=owner, device_id=source.id, original_name="Screen brightness"
    )
    hass.states.async_set(dimmer.entity_id, "60")
    await hass.async_block_till_done()
    assert_no_bands(hass, entry, caplog, "screen_brightness")

    # Each output by its description, or unnamed by its endpoint and cluster.
    outputs = {}
    for key, endpoint, cluster, name, value in [
        ("heat_band", 60, 13, "Heating band", "0.28"),
        ("heat_band_auto", 61, 16, "Heating band auto", "off"),
        ("cool_band", 62, 13, None, "0.39"),
        ("cool_band_auto", 63, 16, None, "on"),
    ]:
        outputs[key] = registry.async_get_or_create(
            KEYS[key],
            "zha",
            f"{IEEE}-{endpoint}-{cluster}",
            config_entry=owner,
            device_id=source.id,
            original_name=name,
        ).entity_id
        limits = {"min": single(0.17), "max": single(0.83)} if KEYS[key] == "number" else {}
        hass.states.async_set(outputs[key], value, limits)
    await hass.async_block_till_done()
    found = bands(hass, entry)
    assert set(found) == set(KEYS)
    assert float(hass.states.get(found["heat_band"]).state) == 0.28
    assert float(hass.states.get(found["cool_band"]).state) == 0.39
    assert hass.states.get(found["heat_band_auto"]).state == "off"
    assert hass.states.get(found["cool_band_auto"]).state == "on"

    numbers = record(hass, "number", "set_value")
    switches = record(hass, "switch", "turn_on", "turn_off")
    # The proxies share the outputs' services: write through the coordinator.
    display = only(entry).runtime_data.display
    await display.async_write("heat_band", 0.33, None)
    await display.async_write("cool_band", 0.17, None)
    await display.async_write("heat_band", 0.83, None)
    await display.async_write("heat_band_auto", True, None)
    await display.async_write("cool_band_auto", False, None)
    # Either end goes as the output's limit, which ZHA's own check takes.
    assert numbers == [
        ("set_value", {"entity_id": outputs["heat_band"], "value": 0.33}),
        ("set_value", {"entity_id": outputs["cool_band"], "value": single(0.17)}),
        ("set_value", {"entity_id": outputs["heat_band"], "value": single(0.83)}),
    ]
    assert switches == [
        ("turn_on", {"entity_id": outputs["heat_band_auto"]}),
        ("turn_off", {"entity_id": outputs["cool_band_auto"]}),
    ]
    assert problems(caplog) == []
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_matter_band_presets_stand_for_the_band_and_its_auto(hass, caplog):
    entry, owner, source = await native(hass, "matter")
    caplog.clear()
    registry = er.async_get(hass)
    # Firmware without bands: the screen timeout's presets alone.
    timeout = registry.async_get_or_create(
        "select",
        "matter",
        "node-40-MatterModeSelect-80-3",
        config_entry=owner,
        device_id=source.id,
        original_name="Mode (Screen timeout)",
    )
    hass.states.async_set(timeout.entity_id, "30 s", {"options": ["10 s", "30 s", "Custom"]})
    await hass.async_block_till_done()
    assert_no_bands(hass, entry, caplog, "screen_timeout")

    # Home Assistant names a Mode Select by its description or its label.
    heat, cool = (
        registry.async_get_or_create(
            "select",
            "matter",
            f"node-{endpoint}-MatterModeSelect-80-3",
            config_entry=owner,
            device_id=source.id,
            original_name=name,
        ).entity_id
        for endpoint, name in [(61, "Heating band"), (62, "Mode (Cooling band)")]
    )
    hass.states.async_set(heat, "0.3 °C", {"options": OPTIONS})
    hass.states.async_set(cool, "Auto", {"options": OPTIONS})
    await hass.async_block_till_done()
    found = bands(hass, entry)
    assert set(found) == set(KEYS)

    def state(key):
        return hass.states.get(found[key]).state

    assert (float(state("heat_band")), state("heat_band_auto")) == (0.3, "off")
    assert (state("cool_band"), state("cool_band_auto")) == ("unknown", "on")
    assert hass.states.get(found["heat_band"]).attributes["unit_of_measurement"] == "°C"
    # Custom: a band set elsewhere, no preset's.
    hass.states.async_set(heat, "Custom", {"options": OPTIONS})
    await hass.async_block_till_done()
    assert (state("heat_band"), state("heat_band_auto")) == ("unknown", "off")

    received = record(hass, "select", "select_option")

    async def call(domain, service, key, **fields):
        await hass.services.async_call(domain, service, {"entity_id": found[key], **fields}, blocking=True)

    # A band picks the preset nearest it, never Custom.
    await call("number", "set_value", "heat_band", value=0.33)
    await call("number", "set_value", "cool_band", value=0.75)
    # Off Auto already: the custom band stays.
    await call("switch", "turn_off", "heat_band_auto")
    await call("switch", "turn_on", "heat_band_auto")
    # Off Auto, the preset nearest the band last shown, else the default.
    await call("switch", "turn_off", "cool_band_auto")
    hass.states.async_set(heat, "Auto", {"options": OPTIONS})
    await hass.async_block_till_done()
    await call("switch", "turn_off", "heat_band_auto")
    assert received == [
        ("select_option", {"entity_id": heat, "option": "0.3 °C"}),
        ("select_option", {"entity_id": cool, "option": "0.8 °C"}),
        ("select_option", {"entity_id": heat, "option": "Auto"}),
        ("select_option", {"entity_id": cool, "option": "0.4 °C"}),
        ("select_option", {"entity_id": heat, "option": "0.3 °C"}),
    ]
    # Unknown: its auto switch too, which turned off still leaves Auto.
    hass.states.async_set(cool, "unknown", {"options": OPTIONS})
    await hass.async_block_till_done()
    assert (state("cool_band"), state("cool_band_auto")) == ("unknown", "unknown")
    await call("switch", "turn_off", "cool_band_auto")
    assert received[-1] == ("select_option", {"entity_id": cool, "option": "0.4 °C"})
    # A unit showing °F labels its presets in °F: read and picked in °C.
    hass.states.async_set(heat, "1 °F", {"options": OPTIONS_F})
    await hass.async_block_till_done()
    assert float(state("heat_band")) == 0.56
    await call("number", "set_value", "heat_band", value=0.3)
    assert received[-1] == ("select_option", {"entity_id": heat, "option": "0.5 °F"})
    assert problems(caplog) == []
    assert await hass.config_entries.async_unload(entry.entry_id)
