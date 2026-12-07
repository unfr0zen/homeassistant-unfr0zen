"""One entry per unit: entries of the same unit merged without deleting
anything, each connection a subentry with its device and entities, and the
sidebar panel's list."""

import json

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.unfr0zen.const import DOMAIN
from custom_components.unfr0zen.link import links
from custom_components.unfr0zen.merge import async_merge, preferred
from custom_components.unfr0zen.panel import thermostats

from .conftest import only, week
from .test_hot_water_z2m import DEVICE, devices, setup as setup_z2m

SERIAL = "09AA01AC25160NMZ"
MQTT = {"transport": "nestlocal", "base": f"nestlocal/{SERIAL}"}
Z2M = {"transport": "zigbee2mqtt", "base": "zigbee2mqtt", "friendly_name": "nest", "ieee": "0x1"}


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


async def test_entries_of_one_unit_merge_keeping_every_entity_on_one_device(hass):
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
    # Every entity stays, with its id, on the unit's one device: the best connection's.
    registry = er.async_get(hass)
    for select in (mqtt_select, matter_select, zigbee_select):
        entity = registry.async_get(select.entity_id)
        assert (entity.config_entry_id, entity.device_id, entity.unique_id) == (
            mqtt.entry_id,
            mqtt_device.id,
            select.unique_id,
        )
    devices = dr.async_get(hass)
    assert devices.async_get(mqtt_device.id).config_entry_id == mqtt.entry_id
    # The other connections' unfr0zen devices, emptied, go.
    assert devices.async_get(matter_dev.id) is None and devices.async_get(zigbee_device.id) is None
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
    _mqtt, mqtt_device, mqtt_select = old_entry(hass, MQTT, f"nestlocal:nestlocal/{SERIAL}")
    _, _matter_dev, matter_select = old_entry(hass, {"transport": "matter", "device_id": matter.id}, "matter:abc")
    area = ar.async_get(hass).async_create("Hallway")
    dr.async_get(hass).async_update_device(mqtt_device.id, area_id=area.id, name_by_user="Hall")
    disabled, *_ = old_entry(hass, {**MQTT, "base": "nestlocal/X"}, "nestlocal:nestlocal/X")
    await async_merge(hass)
    await hass.config_entries.async_set_disabled_by(disabled.entry_id, ConfigEntryDisabler.USER)

    (unit,) = thermostats(hass)

    assert (unit["key"], unit["name"], unit["area"]) == (SERIAL, "Hall", "Hallway")
    assert unit["device_ids"] == [mqtt_device.id]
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


async def test_an_entry_of_subentries_keeps_every_entity_on_one_device(hass):
    """Version 2 kept each connection as a subentry with its own device."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=SERIAL,
        version=2,
        data={},
        subentries_data=[
            {
                "data": {**MQTT, "device_key": "old-mqtt", "entity_prefix": f"nestlocal:nestlocal/{SERIAL}"},
                "subentry_type": "connection",
                "title": "MQTT",
                "unique_id": f"nestlocal:nestlocal/{SERIAL}",
            },
            {
                "data": {**Z2M, "device_key": "old-zigbee", "entity_prefix": "zigbee2mqtt:0x1"},
                "subentry_type": "connection",
                "title": "Zigbee",
                "unique_id": "zigbee2mqtt:0x1",
            },
        ],
    )
    entry.add_to_hass(hass)
    subs = {sub.data["transport"]: sub.subentry_id for sub in entry.subentries.values()}
    devices = dr.async_get(hass)
    registry = er.async_get(hass)
    made = {}
    for transport, key, prefix in [
        ("nestlocal", "old-mqtt", f"nestlocal:nestlocal/{SERIAL}"),
        ("zigbee2mqtt", "old-zigbee", "zigbee2mqtt:0x1"),
    ]:
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id, config_subentry_id=subs[transport], identifiers={(DOMAIN, key)}
        )
        select = registry.async_get_or_create(
            "select",
            DOMAIN,
            f"{prefix}-theme",
            config_entry=entry,
            config_subentry_id=subs[transport],
            device_id=device.id,
        )
        made[transport] = (device, select)

    await async_merge(hass)

    assert (entry.version, dict(entry.subentries)) == (3, {})
    assert [c["device_key"] for c in entry.data["connections"]] == ["old-mqtt", "old-zigbee"]
    unit = made["nestlocal"][0]
    assert (devices.async_get(unit.id).config_entry_id, devices.async_get(unit.id).config_subentry_id) == (
        entry.entry_id,
        None,
    )
    for _, select in made.values():
        entity = registry.async_get(select.entity_id)
        assert (entity.device_id, entity.config_subentry_id, entity.unique_id) == (unit.id, None, select.unique_id)
    assert devices.async_get(made["zigbee2mqtt"][0].id) is None
