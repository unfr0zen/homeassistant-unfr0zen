"""The unit's time zone: one select per unit, sent over each of its connections."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message
import zigpy.types as t
from zigpy.zcl import Cluster, foundation

from custom_components.unfr0zen.link import entity_prefix, links
from custom_components.unfr0zen.matter_backend import MatterBackend
from custom_components.unfr0zen.merge import async_merge
from custom_components.unfr0zen.zha_backend import ZhaBackend

from .conftest import only, week
from .test_calendar_mqtt import BASE, events
from .test_hot_water_mqtt import setup
from .test_hot_water_z2m import DEVICE, devices, setup as setup_z2m


def time_zone_entity(hass, entry):
    return er.async_get(hass).async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-time_zone")


def published_zones(mqtt_mock):
    return [c.args[1] for c in mqtt_mock.async_publish.call_args_list if c.args[0] == f"{BASE}/set/time_zone"]


async def pick(hass, entity, option):
    await hass.services.async_call("select", "select_option", {"entity_id": entity, "option": option}, blocking=True)
    await hass.async_block_till_done()


async def test_home_assistants_zone_goes_out_and_follows_it_until_another_is_picked(hass, mqtt_mock):
    entry = await setup(hass, {"heating_times": week()})  # Home Assistant in Europe/London
    await hass.async_block_till_done()
    entity = time_zone_entity(hass, entry)
    state = hass.states.get(entity)
    assert state.state == "home_assistant"
    assert {"home_assistant", "America/New_York", "Europe/London"} <= set(state.attributes["options"])
    assert published_zones(mqtt_mock) == ["Europe/London"], "sent once Home Assistant has started"

    await hass.config.async_update(time_zone="America/Chicago")
    await hass.async_block_till_done()
    assert published_zones(mqtt_mock)[-1] == "America/Chicago", "following Home Assistant's"

    await pick(hass, entity, "America/New_York")
    assert hass.states.get(entity).state == "America/New_York"
    assert published_zones(mqtt_mock)[-1] == "America/New_York"
    await hass.config.async_update(time_zone="Asia/Tokyo")
    await hass.async_block_till_done()
    assert published_zones(mqtt_mock)[-1] == "America/New_York", "a picked zone stays"

    await pick(hass, entity, "home_assistant")
    assert published_zones(mqtt_mock)[-1] == "Asia/Tokyo"


async def test_the_calendar_places_the_schedule_in_the_units_zone(hass, mqtt_mock):
    entry = await setup(hass, {"heating_times": week(mon=[("06:00", 20.0)])})  # Home Assistant in Europe/London
    await hass.async_block_till_done()
    monday = ("2026-11-23T00:00:00+00:00", "2026-11-23T23:00:00+00:00")
    assert [e[0] for e in await events(hass, *monday)][-1] == "2026-11-23T06:00:00+00:00"
    entity = time_zone_entity(hass, entry)
    await pick(hass, entity, "America/New_York")
    assert [e[0] for e in await events(hass, *monday)][-1] == "2026-11-23T06:00:00-05:00", "06:00 in New York"
    await pick(hass, entity, "home_assistant")
    assert [e[0] for e in await events(hass, *monday)][-1] == "2026-11-23T06:00:00+00:00"


async def test_other_config_changes_send_nothing(hass, mqtt_mock):
    await setup(hass, {"heating_times": week()})
    await hass.async_block_till_done()
    before = len(published_zones(mqtt_mock))
    await hass.config.async_update(location_name="Home")
    await hass.async_block_till_done()
    assert len(published_zones(mqtt_mock)) == before


async def test_z2m_sends_the_zone_in_the_devices_set_message(hass, mqtt_mock):
    entry, sent = await setup_z2m(hass, mqtt_mock, devices(), {"heating_times": week()})
    await pick(hass, time_zone_entity(hass, entry), "Europe/London")
    assert (f"{DEVICE}/set", {"time_zone": "Europe/London"}) in sent


async def test_a_merged_connection_leaves_the_units_selects_to_the_primary_one(hass, mqtt_mock):
    zigbee, _ = await setup_z2m(hass, mqtt_mock, devices(), {"heating_times": week()})
    prefix = entity_prefix(only(zigbee))
    registry = er.async_get(hass)

    def selects(prefix):
        keys = ("time_zone", "share_schedule")
        return [registry.async_get_entity_id("select", "unfr0zen", f"{prefix}-{key}") for key in keys]

    assert None not in selects(prefix), "a unit's only connection has them"
    device = only(zigbee).runtime_data.device
    dr.async_get(hass).async_update_device(device.id, serial_number=BASE.split("/")[1])
    mqtt = MockConfigEntry(
        domain="unfr0zen", unique_id=f"nestlocal:{BASE}", data={"transport": "nestlocal", "base": BASE}
    )
    mqtt.add_to_hass(hass)
    await async_merge(hass)
    assert [item.primary for item in links(mqtt)] == [True, False]

    task = hass.async_create_task(hass.config_entries.async_setup(mqtt.entry_id))
    while not task.done():
        async_fire_mqtt_message(hass, "zigbee2mqtt/bridge/devices", json.dumps(devices()), retain=True)
        async_fire_mqtt_message(hass, f"{BASE}/heating_times", json.dumps(week()), retain=True)
        await asyncio.sleep(0.01)
    assert await task
    await hass.async_block_till_done()
    assert None not in selects(f"nestlocal:{BASE}")
    assert selects(prefix) == [None, None]


def weather_cluster(status=foundation.Status.SUCCESS):
    """A zigpy cluster 0xFC00 that answers writes with `status`, its frames kept."""
    endpoint = MagicMock(endpoint_id=1)
    endpoint.device.ieee = t.EUI64.convert("00:12:4b:00:12:34:56:78")
    frames = []

    async def request(cluster, sequence, data, **kwargs):
        frames.append(data)
        record = foundation.WriteAttributesStatusRecord(status=status, attrid=7)
        return foundation.GENERAL_COMMANDS[foundation.GeneralCommand.Write_Attributes_rsp].schema(
            status_records=[record]
        )

    endpoint.request = AsyncMock(side_effect=request)
    cluster = Cluster.from_id(endpoint, 0xFC00)
    cluster.frames = frames
    return cluster


async def test_zha_writes_the_weather_clusters_zone_name_with_nests_code(hass):
    cluster = weather_cluster()
    with patch.object(ZhaBackend, "_cluster", return_value=cluster) as found:
        await ZhaBackend(hass, "00:12:4b:00:12:34:56:78").async_time_zone("America/New_York")
    assert found.call_args.args == (0xFC00,)
    hdr, rest = foundation.ZCLHeader.deserialize(cluster.frames[0])
    assert hdr.manufacturer == 0x10D6
    assert hdr.command_id == foundation.GeneralCommand.Write_Attributes
    assert rest == b"\x07\x00\x42\x10America/New_York"

    with (
        patch.object(ZhaBackend, "_cluster", return_value=weather_cluster(foundation.Status.INVALID_VALUE)),
        pytest.raises(HomeAssistantError),
    ):
        await ZhaBackend(hass, "00:12:4b:00:12:34:56:78").async_time_zone("No/Such_Zone")


async def test_matter_sets_the_zone_on_the_root_endpoints_time_synchronization(hass):
    client = MagicMock(send_device_command=AsyncMock(return_value={"dstOffsetRequired": False}))
    node = MagicMock(node_id=84)
    with patch.object(MatterBackend, "_node", return_value=(client, node)):
        await MatterBackend(hass, "device").async_time_zone("America/New_York")
    node_id, endpoint, command = client.send_device_command.call_args.args
    assert (node_id, endpoint) == (84, 0)
    assert type(command).__name__ == "SetTimeZone"
    (entry,) = command.timeZone
    assert (entry.offset, entry.validAt, entry.name) == (-18000, 0, "America/New_York")
