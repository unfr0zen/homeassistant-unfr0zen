"""The temperature lock follows the thermostat's reports and locks, sets the
PIN and the range, and unlocks, over each transport."""

import asyncio
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message

from custom_components.unfr0zen.link import entity_prefix
from custom_components.unfr0zen.templock import TemperatureLock, ordered

from .conftest import only, week
from .test_calendar_mqtt import BASE
from .test_hot_water_mqtt import setup
from .test_hot_water_z2m import DEVICE, devices, setup as setup_z2m

STATE = {
    "temperature_lock": False,
    "temperature_lock_low": 20,
    "temperature_lock_high": 22.22,
    "temperature_lock_pin_set": False,
}


def lock_entity(hass, entry):
    return er.async_get(hass).async_get_entity_id("lock", "unfr0zen", f"{entity_prefix(only(entry))}-temperature_lock")


def published(mqtt_mock):
    return [call.args[:2] for call in mqtt_mock.async_publish.call_args_list if "/set/temperature_lock" in call.args[0]]


def test_a_low_above_the_units_high_goes_after_the_high():
    assert ordered(19, 21, 22) == [("low", 19), ("high", 21)]
    assert ordered(23, 25, 22) == [("high", 25), ("low", 23)]
    assert ordered(23, 25, None) == [("low", 23), ("high", 25)]
    # Matter's high of 22 may be 21.5 on the unit: a low of 22 waits for the high.
    assert ordered(22, 22, 22) == [("high", 22), ("low", 22)]


async def test_mqtt_lock_reports_and_locks_with_a_pin_and_a_range(hass, mqtt_mock):
    entry = await setup(hass, {"heating_times": week(), "state": STATE})
    entity = lock_entity(hass, entry)
    state = hass.states.get(entity)
    assert state.state == "unlocked"
    assert state.attributes["temperature_low"] == 20
    assert state.attributes["temperature_high"] == 22.22
    assert (state.attributes["min_temp"], state.attributes["max_temp"], state.attributes["temperature_step"]) == (
        4.5,
        35.0,
        0.5,
    )
    assert state.attributes["pin_set"] is False
    assert state.attributes.get("code_format") is None, "unlocking asks for no code"
    assert "climate" in state.attributes

    # A PIN, then the high above the unit's before the low, then the lock.
    await hass.services.async_call(
        "unfr0zen", "lock_temperature", {"entity_id": entity, "code": "0421", "low": 23, "high": 25}, blocking=True
    )
    assert published(mqtt_mock) == [
        (f"{BASE}/set/temperature_lock_pin", "0421"),
        (f"{BASE}/set/temperature_lock_high", "25.0"),
        (f"{BASE}/set/temperature_lock_low", "23.0"),
        (f"{BASE}/set/temperature_lock", "ON"),
    ]
    async_fire_mqtt_message(
        hass,
        f"{BASE}/state",
        json.dumps(
            STATE
            | {
                "temperature_lock": True,
                "temperature_lock_low": 23,
                "temperature_lock_high": 25,
                "temperature_lock_pin_set": True,
            }
        ),
    )
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "locked"

    # Unlocking takes no PIN: the unit's isn't known here.
    mqtt_mock.async_publish.reset_mock()
    await hass.services.async_call("lock", "unlock", {"entity_id": entity}, blocking=True)
    assert published(mqtt_mock) == [(f"{BASE}/set/temperature_lock", "OFF")]

    # One temperature: the low alone. Locking keeps the PIN the unit has.
    mqtt_mock.async_publish.reset_mock()
    await hass.services.async_call("unfr0zen", "lock_temperature", {"entity_id": entity, "low": 21}, blocking=True)
    assert published(mqtt_mock) == [
        (f"{BASE}/set/temperature_lock_low", "21.0"),
        (f"{BASE}/set/temperature_lock_high", "21.0"),
        (f"{BASE}/set/temperature_lock", "ON"),
    ]
    mqtt_mock.async_publish.reset_mock()
    await hass.services.async_call("lock", "lock", {"entity_id": entity, "code": "1234"}, blocking=True)
    assert published(mqtt_mock) == [
        (f"{BASE}/set/temperature_lock_pin", "1234"),
        (f"{BASE}/set/temperature_lock", "ON"),
    ]

    # What the unit would refuse is refused here, unsent: a full-width PIN too.
    mqtt_mock.async_publish.reset_mock()
    for fields in (
        {"code": "12a4", "low": 20},
        {"code": "\uff11\uff12\uff13\uff14", "low": 20},
        {"low": 22, "high": 21},
        {"low": 4},
        {"low": 20.25},
    ):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                "unfr0zen", "lock_temperature", {"entity_id": entity, **fields}, blocking=True
            )
    assert published(mqtt_mock) == []

    # Without a PIN on the unit, locking takes one.
    async_fire_mqtt_message(hass, f"{BASE}/state", json.dumps(STATE))
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError, match="takes a PIN"):
        await hass.services.async_call("lock", "lock", {"entity_id": entity}, blocking=True)
    assert published(mqtt_mock) == []

    async_fire_mqtt_message(hass, f"{BASE}/availability", "offline")
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "unavailable"


async def test_firmware_without_the_lock_has_no_lock_entity(hass, mqtt_mock):
    entry = await setup(hass, {"heating_times": week(), "state": {"screen_timeout": 30}})
    assert lock_entity(hass, entry) is None


async def test_z2m_lock_reports_and_writes_through_the_converter(hass, mqtt_mock):
    entry, sent = await setup_z2m(hass, mqtt_mock, devices(), {"heating_times": week()})
    async_fire_mqtt_message(
        hass, DEVICE, '{"temperature_lock":"ON","temperature_lock_low":19,"temperature_lock_high":21}'
    )
    await hass.async_block_till_done()
    entity = lock_entity(hass, entry)
    state = hass.states.get(entity)
    assert (state.state, state.attributes["pin_set"], state.attributes["temperature_high"]) == ("locked", None, 21)
    sent.clear()
    await hass.services.async_call(
        "unfr0zen", "lock_temperature", {"entity_id": entity, "code": "2580", "low": 18, "high": 20}, blocking=True
    )
    assert sent == [
        (f"{DEVICE}/set", {"temperature_lock_pin": "2580"}),
        (f"{DEVICE}/set", {"temperature_lock_low": 18.0}),
        (f"{DEVICE}/set", {"temperature_lock_high": 20.0}),
        (f"{DEVICE}/set", {"temperature_lock": "ON"}),
    ]


def coordinator(hass, transport, data):
    entry = SimpleNamespace(
        data={"transport": transport, "ieee": "00:11", "device_id": "d"},
        title="Hall",
        async_on_unload=lambda *_: None,
    )
    lock = TemperatureLock.__new__(TemperatureLock)
    lock.hass, lock.entry, lock.transport, lock.online = hass, entry, transport, True
    lock.limits = (5.0, 35.0, 1.0) if transport == "matter" else (4.5, 35.0, 0.5)
    lock.pin_settable = transport != "matter"
    lock._writing = asyncio.Lock()
    lock.logger = logging.getLogger(__name__)
    lock.data = data
    return lock


class Cluster:
    """A zigpy cluster stand-in: what was written to it, and what it reads."""

    def __init__(self, values):
        self.values, self.written = values, []

    async def read_attributes(self, names):
        return {n: self.values[n] for n in names if n in self.values}, {}

    async def write_attributes(self, values):
        from zigpy.zcl import foundation

        self.written.append(values)
        self.values.update(values)
        return [[foundation.WriteAttributesStatusRecord(foundation.Status.SUCCESS)]]

    async def write_attributes_raw(self, attributes, manufacturer_code=None):
        from zigpy.zcl import foundation

        self.written.append((attributes[0].attrid, str(attributes[0].value.value), manufacturer_code))
        return [[foundation.WriteAttributesStatusRecord(foundation.Status.SUCCESS)]]


async def test_zha_lock_reads_and_writes_the_clusters(hass):
    clusters = {
        (1, 0x0204): Cluster({"keypad_lockout": 0}),
        (54, 0x000D): Cluster({"present_value": 20.0}),
        (55, 0x000D): Cluster({"present_value": 22.0}),
        (1, 0xFC02): Cluster({}),
    }
    lock = coordinator(hass, "zha", {})
    lock._zha_cluster = lambda endpoint, cluster: clusters[(endpoint, cluster)]
    assert await lock._read_zha() == {"locked": False, "low": 20.0, "high": 22.0, "pin_set": None}
    lock.data = await lock._read_zha()
    lock._refresh = AsyncMock()
    await lock.async_lock("0421", 18, 21)
    assert clusters[(1, 0xFC02)].written == [(0, "0421", 0x10D6)]
    assert clusters[(54, 0x000D)].written == [{"present_value": 18}]
    assert clusters[(55, 0x000D)].written == [{"present_value": 21}]
    assert clusters[(1, 0x0204)].written == [{"keypad_lockout": 1}]
    lock._refresh.assert_awaited()
    await lock.async_unlock()
    assert clusters[(1, 0x0204)].written[-1] == {"keypad_lockout": 0}


async def test_matter_lock_reads_the_cache_and_sends_its_choices_but_no_pin(hass, monkeypatch):
    reported = {"1/516/1": 1, "56/80/3": 15, "57/80/3": 17}
    node = SimpleNamespace(
        node_id=7,
        node_data=SimpleNamespace(attributes={"1/516/1": 0, "56/80/3": 0, "57/80/3": 0}),
        get_attribute_value=lambda e, c, a: reported[f"{e}/{c}/{a}"],
    )
    lock = coordinator(hass, "matter", {})
    assert lock._read_matter(node) == {"locked": True, "low": 20.0, "high": 22.0, "pin_set": None}
    lock.data = lock._read_matter(node)
    client = SimpleNamespace(send_device_command=AsyncMock(), write_attribute=AsyncMock(return_value=[]))
    lock._matter_node = lambda: (client, node)
    with pytest.raises(ServiceValidationError):
        await lock.async_lock("1234", 19, 21)
    with pytest.raises(ServiceValidationError):
        await lock.async_lock(None, 19.5, 21)
    await lock.async_lock(None, 19, 21)
    commands = [(call.args[1], call.args[2].newMode) for call in client.send_device_command.await_args_list]
    assert commands == [(56, 14), (57, 16)]
    assert client.write_attribute.await_args.args == (7, "1/516/1", 1)
    await lock.async_unlock()
    assert client.write_attribute.await_args.args == (7, "1/516/1", 0)
    # A refused write comes back as its status: without a PIN, the unit won't lock.
    client.write_attribute.return_value = [{"Path": {"EndpointId": 1}, "Status": 135}]
    with pytest.raises(HomeAssistantError, match="takes a PIN"):
        await lock.async_lock(None)


async def test_matter_firmware_without_the_range_has_no_lock(hass):
    node = SimpleNamespace(get_attribute_value=lambda e, c, a: {(1, 516, 1): 0}[(e, c, a)])
    assert coordinator(hass, "matter", {})._read_matter(node) is None


async def test_an_unreachable_zha_unit_goes_unavailable(hass):
    from zigpy.exceptions import DeliveryError

    class Unreachable:
        async def read_attributes(self, names):
            raise DeliveryError("no route")

    lock = coordinator(hass, "zha", {"locked": False, "low": 20.0, "high": 22.0, "pin_set": None})
    lock._zha_cluster = lambda endpoint, cluster: Unreachable()
    lock.entry.async_create_background_task = lambda hass, coro, name: hass.async_create_task(coro)
    lock.async_update_listeners = lambda: None
    lock._watch_zha()
    await hass.async_block_till_done()
    assert lock.online is False


async def test_an_offline_unit_refuses_to_lock(hass):
    lock = coordinator(hass, "zha", {"locked": False, "low": 20.0, "high": 22.0, "pin_set": None})
    lock.online = False
    with pytest.raises(HomeAssistantError):
        await lock.async_unlock()
