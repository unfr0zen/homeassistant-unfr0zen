"""A remote thermostat in step with the climate entity it follows, and one
heating schedule on two units."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.components import mqtt
from homeassistant.core import State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message, async_mock_service
from zigpy.zcl import foundation

from custom_components.unfr0zen import display, follow, merge, select
from custom_components.unfr0zen.const import MATTER, NESTLOCAL, Z2M, ZHA
from custom_components.unfr0zen.display import DisplaySettings
from custom_components.unfr0zen.follow import (
    Follow,
    ShareSchedule,
    calls,
    different_days,
    eco_limits,
    edits,
    remote_status,
    view,
)
from custom_components.unfr0zen.link import entity_prefix
from custom_components.unfr0zen.matter_backend import MatterBackend
from custom_components.unfr0zen.panel import thermostats
from custom_components.unfr0zen.schedule import Schedule, from_json
from custom_components.unfr0zen.select import ThermostatSelect
from custom_components.unfr0zen.zha_backend import ZhaBackend

from .conftest import only, week
from .test_hot_water_mqtt import BASE, setup
from .test_time_zone import pick, weather_cluster

MAIN = "climate.main"
OWN = "climate.remote"
MODES = ["off", "heat", "cool", "heat_cool"]
NEST = {
    "hvac_modes": MODES,
    "preset_modes": ["none", "eco"],
    "preset_mode": "none",
    "fan_modes": ["auto", "on"],
    "fan_mode": "auto",
    "hvac_action": "idle",
}


@pytest.fixture(autouse=True)
def quick():
    with patch.object(follow, "SETTLE", 0.05), patch.object(follow, "MODE_WAIT", 0.05):
        yield


def test_a_status_is_what_the_followed_one_has_and_does():
    def status(state, **attributes):
        return remote_status(State(MAIN, state, attributes))

    assert status("heat", hvac_modes=MODES, hvac_action="heating") == "heat_cool heating"
    assert status("heat", hvac_modes=["off", "heat"], hvac_action="preheating") == "heat heating"
    assert status("cool", hvac_modes=["off", "cool"], hvac_action="drying") == "cool cooling"
    assert status("off", hvac_modes=["off", "cool"], hvac_action="fan") == "cool fan"
    assert status("auto", hvac_modes=["off", "auto", "heat_cool"], hvac_action="off") == "heat_cool idle"
    assert status("heat", hvac_modes=["heat"]) == "heat idle", "no action reported"
    assert status("heat", hvac_modes=["heat"], hvac_action="cooling") == "heat idle", "nothing it has"
    assert status("auto", hvac_modes=["off", "auto"], hvac_action="cooling") == "heat_cool cooling"
    assert status("auto", hvac_modes=["off", "heat", "auto"], hvac_action="heating") == "heat heating", (
        "a valve's schedule"
    )
    assert status("unavailable") == "none"
    assert remote_status(None) == "none"


def state(mode="heat", **attributes):
    return State(OWN, mode, NEST | attributes)


def test_only_what_differs_is_sent_the_mode_before_its_targets():
    assert calls(state(temperature=21), state(temperature=21.2), 0.3) == []
    assert calls(state(temperature=21), state(temperature=20), 0.3) == [("set_temperature", {"temperature": 21})]
    assert calls(state("heat_cool", target_temp_low=19, target_temp_high=24), state(temperature=20), 0.3) == [
        ("set_hvac_mode", {"hvac_mode": "heat_cool"}),
        ("set_temperature", {"target_temp_low": 19, "target_temp_high": 24}),
    ]
    assert calls(state("off", temperature=None), state(temperature=20), 0.3) == [
        ("set_hvac_mode", {"hvac_mode": "off"})
    ]
    # In eco each has its own temperatures.
    assert calls(state(preset_mode="eco", temperature=5), state(temperature=20), 0.3) == [
        ("set_preset_mode", {"preset_mode": "eco"})
    ]


def test_a_remote_in_the_same_mode_takes_the_eco_temperatures_it_does_not_have():
    def limits(source, target, unit="°C"):
        return eco_limits(source, target, unit)

    eco = {"preset_mode": "eco"}
    assert limits(state(temperature=18.7, **eco), state(temperature=18.1, **eco)) == {"heat": 18.7}
    assert limits(state(temperature=18.7, **eco), state(temperature=18.5, **eco)) == {}, "its own step"
    assert limits(state(temperature=18.7, **eco), state(temperature=18.7)) == {"heat": 18.7}, "not shown yet"
    assert limits(state("cool", temperature=27, **eco), state("cool", temperature=25, **eco)) == {"cool": 27}
    both = state("heat_cool", target_temp_low=17, target_temp_high=26, **eco)
    assert limits(both, state("heat_cool", target_temp_low=17, target_temp_high=28, **eco)) == {"cool": 26}
    assert limits(state(temperature=64, **eco), state(temperature=60, **eco), "°F") == {"heat": 17.78}
    # No more than a Nest takes, and then it is left at that.
    assert limits(state(temperature=23, **eco), state(temperature=18, **eco)) == {"heat": 21}
    assert limits(state(temperature=23, **eco), state(temperature=21, **eco)) == {}
    assert limits(state("cool", temperature=22, **eco), state("cool", temperature=26, **eco)) == {"cool": 24.44}
    assert limits(state("cool", temperature=22, **eco), state("cool", temperature=24.44, **eco)) == {}
    # Out of Eco, in another mode, or without the temperature on either side.
    assert limits(state(temperature=20), state(temperature=18)) == {}
    assert limits(state(temperature=18, **eco), state("cool", temperature=25, **eco)) == {}
    assert limits(state("off", temperature=18, **eco), state("off", temperature=20, **eco)) == {}
    assert limits(state(temperature=None, **eco), state(temperature=18, **eco)) == {}
    assert limits(state(temperature=18, **eco), state(temperature=None, **eco)) == {}
    assert limits(state(temperature=18, **eco), State(OWN, "heat", {"temperature": 20})) == {}


def test_each_sides_own_words_for_the_same_settings():
    # "auto" for heat_cool, and "off" for a fan that is not always on.
    other = {"hvac_modes": ["off", "heat", "auto"], "fan_modes": ["on", "off"], "fan_mode": "off"}
    main = State(MAIN, "auto", other)
    assert view(main).mode == "heat_cool"
    assert calls(state("heat_cool"), main, 0.3) == []
    assert calls(state("heat_cool", fan_mode="on"), main, 0.3) == [("set_fan_mode", {"fan_mode": "on"})]
    assert calls(main, state("heat_cool", fan_mode="on"), 0.3) == [("set_fan_mode", {"fan_mode": "auto"})]
    # A mode or preset it does not have is left out.
    assert calls(state("cool", temperature=24), main, 0.3) == []
    assert calls(state("auto", preset_mode="eco"), main, 0.3) == []


def test_a_target_only_goes_to_one_that_takes_its_kind():
    main = State(MAIN, "auto", {"hvac_modes": ["off", "auto"], "temperature": 21, "supported_features": 1})
    assert calls(state("heat_cool", target_temp_low=19, target_temp_high=24), main, 0.3) == []


def test_eco_ends_where_the_followed_one_has_none():
    main = State(MAIN, "heat", {"hvac_modes": MODES, "temperature": 21})
    assert calls(main, state(preset_mode="eco", temperature=21), 0.3) == [("set_preset_mode", {"preset_mode": "none"})]


def test_an_edit_is_what_was_set_and_not_what_is_only_now_reported():
    now = view(state(temperature=20))
    assert edits(now, view(state(temperature=21))) == {"set_temperature"}
    assert edits(now, view(state(temperature=20, fan_mode="on"))) == {"set_fan_mode"}
    assert edits(now, view(state("cool", temperature=26))) == {"set_hvac_mode", "set_temperature"}
    assert edits(now, view(state(temperature=None, preset_mode="eco"))) == {"set_preset_mode", "set_temperature"}
    assert edits(view(state(temperature=None)), now) == set()
    assert edits(view(state(temperature=20, preset_mode=None)), view(state(temperature=20, preset_mode="eco"))) == set()
    eco = view(state(temperature=20, preset_mode="eco"))
    assert edits(eco, view(state(temperature=20, preset_mode=None))) == set(), "no longer reported"


class Climates:
    """Two climate entities that take what the services send them."""

    def __init__(self, hass):
        self.hass = hass
        self.sent = []
        # Settings an entity does not take, by its entity id.
        self.ignores = {}
        # The remote's Eco temperature, and those it was sent.
        self.eco, self.limits = 18, []
        for service in ("set_temperature", "set_hvac_mode", "set_preset_mode", "set_fan_mode"):
            hass.services.async_register("climate", service, self._take)

    def set(self, entity, mode="heat", **attributes):
        self.hass.states.async_set(entity, mode, NEST | attributes)

    async def _take(self, call):
        data = dict(call.data)
        entity = data.pop("entity_id")
        self.sent.append((entity, dict(data)))
        if self.ignores.get(entity, set()) & data.keys():
            return
        now = self.hass.states.get(entity)
        mode = data.pop("hvac_mode", now.state)
        # As a Nest does, a mode has a target of its own.
        own = {"temperature": 24} if mode == "cool" and now.state != "cool" else {}
        if entity == OWN and data.get("preset_mode") == "eco":
            own = {"temperature": self.eco}
        self.hass.states.async_set(entity, mode, {**now.attributes, **own, **data})

    async def take_eco_limit(self, _hass, _entry, side, celsius):
        self.limits.append((side, celsius))
        self.eco = celsius
        now = self.hass.states.get(OWN)
        if now.attributes["preset_mode"] == "eco":
            self.hass.states.async_set(OWN, now.state, {**now.attributes, "temperature": celsius})


async def settled(hass):
    for _ in range(12):
        await asyncio.sleep(0.05)
        await hass.async_block_till_done()


def data(transport, climate):
    return {"transport": transport, "climate": climate}


def climate_of(_hass, connection):
    return connection["climate"]


@pytest.fixture
async def pair(hass):
    climates = Climates(hass)
    climates.set(MAIN, temperature=21)
    climates.set(OWN, temperature=18)
    entry = MagicMock(title="Remote")
    statuses, temperatures = AsyncMock(), AsyncMock()
    with (
        patch.object(follow, "preferred", return_value=MagicMock()),
        patch.object(follow, "source_climate", return_value=OWN),
        patch.object(follow, "async_send_status", statuses),
        patch.object(follow, "async_send_temperature", temperatures),
        patch.object(follow, "async_send_eco_limit", climates.take_eco_limit),
    ):
        climates.follow = Follow(hass, entry, MAIN)
        climates.statuses, climates.temperatures = statuses, temperatures
        climates.follow.start()
        await settled(hass)
        yield climates
        climates.follow.stop()


def target(hass, entity):
    return hass.states.get(entity).attributes["temperature"]


async def test_the_followed_one_leads_first_and_then_whichever_is_set(hass, pair):
    assert pair.sent == [(OWN, {"temperature": 21})]
    pair.set(OWN, temperature=23)
    await settled(hass)
    assert target(hass, MAIN) == 23
    pair.set(MAIN, temperature=19)
    await settled(hass)
    assert target(hass, OWN) == 19
    assert len(pair.sent) == 3, "no echo came back"


async def test_a_remote_shows_the_eco_temperature_of_the_followed_one_and_never_sets_it(hass, pair):
    pair.sent.clear()
    pair.set(MAIN, temperature=18.7, preset_mode="eco")
    await settled(hass)
    assert pair.limits == [("heat", 18.7)]
    assert pair.sent == [(OWN, {"preset_mode": "eco"})]
    assert target(hass, OWN) == 18.7
    pair.set(MAIN, temperature=16, preset_mode="eco")
    await settled(hass)
    assert target(hass, OWN) == 16
    # Its own Eco temperature, set on the remote, goes back.
    pair.set(OWN, temperature=20, preset_mode="eco")
    await settled(hass)
    assert (target(hass, OWN), target(hass, MAIN)) == (16, 16)
    # Eco turned on by the remote.
    pair.set(MAIN, temperature=21)
    await settled(hass)
    assert (hass.states.get(OWN).attributes["preset_mode"], target(hass, OWN)) == ("none", 21)
    pair.sent.clear()
    pair.set(OWN, temperature=16, preset_mode="eco")
    await settled(hass)
    assert [data for entity, data in pair.sent if entity == MAIN] == [{"preset_mode": "eco"}]


async def test_the_target_a_mode_change_brings_does_not_come_back(hass, pair):
    pair.sent.clear()
    pair.set(MAIN, "cool", temperature=26)
    await settled(hass)
    assert (hass.states.get(OWN).state, target(hass, OWN), target(hass, MAIN)) == ("cool", 26, 26)
    assert {entity for entity, _ in pair.sent} == {OWN}


async def test_turning_the_dial_quickly_ends_at_the_last_target(hass, pair):
    for value in (21.5, 22, 22.5, 25):
        pair.set(OWN, temperature=value)
        await asyncio.sleep(0.01)
    await settled(hass)
    assert target(hass, MAIN) == target(hass, OWN) == 25


async def test_a_mode_the_followed_one_lacks_goes_back(hass, pair):
    pair.set(MAIN, temperature=21, hvac_modes=["off", "heat"])
    await settled(hass)
    pair.set(OWN, "cool", temperature=24)
    await settled(hass)
    assert hass.states.get(MAIN).state == "heat"
    assert (hass.states.get(OWN).state, target(hass, OWN)) == ("heat", 21)


async def test_after_an_outage_the_followed_one_leads(hass, pair):
    hass.states.async_set(OWN, "unavailable")
    pair.set(MAIN, temperature=17)
    await settled(hass)
    pair.set(OWN, temperature=25)
    await settled(hass)
    assert target(hass, OWN) == target(hass, MAIN) == 17


async def test_an_old_target_a_remote_takes_as_it_comes_back_is_no_edit(hass, pair):
    hass.states.async_set(OWN, "unavailable")
    pair.set(MAIN, temperature=17)
    await settled(hass)
    pair.sent.clear()
    pair.set(OWN, temperature=17)
    await asyncio.sleep(0.01)
    # The broker delivers what was sent while it was away.
    pair.set(OWN, temperature=25)
    await settled(hass)
    assert target(hass, OWN) == target(hass, MAIN) == 17
    assert {entity for entity, _ in pair.sent} == {OWN}


async def test_an_old_target_is_no_edit_after_the_followed_one_reports_more(hass, pair):
    with patch.object(follow, "SETTLE", 0.3):
        hass.states.async_set(OWN, "unavailable")
        pair.set(MAIN, temperature=None)
        pair.set(OWN, temperature=17)
        await asyncio.sleep(0.02)
        pair.set(MAIN, temperature=17)
        await asyncio.sleep(0.02)
        pair.set(OWN, temperature=25)
        await asyncio.sleep(1)
    assert target(hass, OWN) == target(hass, MAIN) == 17


async def test_a_target_does_not_go_to_another_mode_than_it_was_set_in(hass, pair):
    # The remote keeps cooling.
    pair.ignores[OWN] = {"hvac_mode"}
    pair.set(OWN, "cool", temperature=26)
    pair.set(MAIN, "heat", temperature=20)
    await settled(hass)
    pair.set(MAIN, "heat", temperature=21)
    pair.set(OWN, "cool", temperature=26)
    await settled(hass)
    pair.sent.clear()
    pair.set(OWN, "cool", temperature=27)
    await settled(hass)
    assert [data for entity, data in pair.sent if entity == MAIN] == []


async def test_a_dial_turned_back_before_the_followed_one_answers_stays_back(hass, pair):
    with patch.object(follow, "SETTLE", 0.3):
        pair.ignores[MAIN] = {"temperature"}
        pair.set(OWN, temperature=23)
        await asyncio.sleep(0.02)
        pair.set(OWN, temperature=21)
        await asyncio.sleep(0.02)
        pair.ignores.clear()
        # The answer to the first.
        pair.set(MAIN, temperature=23)
        await asyncio.sleep(1)
    assert target(hass, OWN) == target(hass, MAIN) == 21


@pytest.mark.parametrize("target_then", [18, 25])
async def test_the_followed_one_leads_once_a_connection_that_took_nothing_reports(hass, pair, target_then):
    hass.services.async_register("climate", "set_temperature", AsyncMock(side_effect=HomeAssistantError("away")))
    pair.set(OWN, temperature=18)
    await settled(hass)
    pair.set(MAIN, temperature=17)
    await settled(hass)
    hass.services.async_register("climate", "set_temperature", pair._take)
    pair.set(OWN, temperature=target_then)
    await settled(hass)
    assert target(hass, OWN) == target(hass, MAIN) == 17


async def test_a_refused_value_does_not_make_a_connection_one_that_took_nothing(hass, pair):
    with pytest.raises(ServiceValidationError):
        async with merge.sending(hass, OWN, 1):
            raise ServiceValidationError("out of range")
    assert not merge.lost(hass, OWN, hass.states.get(OWN).last_reported)


async def test_another_connection_found_by_the_status_is_listened_to(hass, pair):
    zigbee = "climate.remote_zigbee"
    pair.set(zigbee, temperature=21)
    with patch.object(follow, "source_climate", return_value=zigbee):
        pair.set(MAIN, temperature=21, hvac_action="heating")
        await settled(hass)
        pair.set(zigbee, temperature=23)
        await settled(hass)
    assert target(hass, MAIN) == 23


async def test_no_target_goes_to_a_mode_that_did_not_come(hass, pair):
    pair.sent.clear()
    pair.ignores[MAIN] = {"hvac_mode"}
    pair.set(OWN, "cool", temperature=27)
    await settled(hass)
    assert all(data == {"hvac_mode": "cool"} for entity, data in pair.sent if entity == MAIN), "27 would heat"
    assert (hass.states.get(MAIN).state, target(hass, MAIN)) == ("heat", 21)
    assert (hass.states.get(OWN).state, target(hass, OWN)) == ("heat", 21), "back to what the followed one has"


async def test_the_followed_one_set_itself_right_after_wins(hass, pair):
    with patch.object(follow, "SETTLE", 0.3):
        pair.set(OWN, temperature=23)
        await asyncio.sleep(0.05)
        assert target(hass, MAIN) == 23
        pair.set(MAIN, temperature=17)
        await asyncio.sleep(1)
    assert target(hass, MAIN) == target(hass, OWN) == 17


async def test_only_what_was_set_on_the_remote_goes_to_the_followed_one(hass, pair):
    # Never in step: the followed one takes no target.
    pair.ignores[OWN] = {"temperature"}
    pair.set(MAIN, temperature=None)
    pair.set(OWN, temperature=26)
    await settled(hass)
    pair.sent.clear()
    pair.set(OWN, temperature=26, fan_mode="on")
    await settled(hass)
    assert [data for entity, data in pair.sent if entity == MAIN] == [{"fan_mode": "on"}]


async def test_a_remote_that_goes_away_midway_leads_no_more(hass, pair):
    with patch.object(follow, "MODE_WAIT", 0.3):
        pair.ignores[MAIN] = {"hvac_mode"}
        pair.set(OWN, "cool", temperature=27)
        await asyncio.sleep(0.05)
        hass.states.async_set(OWN, "unavailable")
        await asyncio.sleep(0.05)
        pair.ignores.clear()
        pair.sent.clear()
        pair.set(OWN, "cool", temperature=27)
        await asyncio.sleep(1)
    assert not [data for entity, data in pair.sent if entity == MAIN]
    assert (hass.states.get(OWN).state, target(hass, OWN)) == ("heat", 21)


async def test_a_preset_reported_late_and_another_connection_are_no_edit(hass, pair):
    pair.set(OWN, temperature=21, preset_mode=None)
    await settled(hass)
    pair.sent.clear()
    pair.set(OWN, temperature=21, preset_mode="eco")
    await settled(hass)
    assert not [data for entity, data in pair.sent if entity == MAIN]
    assert hass.states.get(OWN).attributes["preset_mode"] == "none"

    # Its entity over another connection, still with an old target.
    pair.set("climate.remote_mqtt", temperature=25)
    pair.sent.clear()
    with patch.object(follow, "source_climate", return_value="climate.remote_mqtt"):
        pair.set(OWN, temperature=21, fan_mode="on")
        await settled(hass)
    assert not [data for entity, data in pair.sent if entity == MAIN]
    assert target(hass, "climate.remote_mqtt") == 21


async def test_a_connection_that_takes_nothing_is_passed_over_until_it_reports(hass, pair):
    zigbee = "climate.remote_zigbee"
    pair.set(zigbee, temperature=21)
    take, hung = pair._take, []

    async def hangs(call):
        if hung and call.data["entity_id"] == OWN:
            await asyncio.sleep(60)
        await take(call)

    hass.services.async_register("climate", "set_temperature", hangs)
    connections = [MagicMock(data=data(name, climate)) for name, climate in (("matter", OWN), ("zha", zigbee))]
    with (
        patch.object(follow, "preferred", merge.preferred),
        patch.object(merge, "links", return_value=connections),
        patch.object(merge, "source_climate", side_effect=climate_of),
        patch.object(follow, "source_climate", side_effect=climate_of),
        patch.object(follow, "CALL_WAIT", 0.05),
    ):
        hung.append(True)
        pair.set(MAIN, temperature=23)
        await settled(hass)
        assert (target(hass, OWN), target(hass, zigbee)) == (21, 23), "sent over the next one"
        pair.set(zigbee, temperature=19)
        await settled(hass)
        assert target(hass, MAIN) == 19, "which is listened to as well"
        # It reports again, with what it had.
        hung.clear()
        pair.set(OWN, temperature=21.5)
        pair.follow._tick()
        await settled(hass)
        assert (target(hass, OWN), target(hass, MAIN)) == (19, 19)


async def test_the_status_waits_once_for_a_connection_that_takes_nothing(hass):
    states = {name: f"climate.{name}" for name in ("matter", "zha")}
    for entity in states.values():
        hass.states.async_set(entity, "heat", {"temperature": 20})
    told = []

    def shown(name):
        async def write(_key, value, _):
            told.append((name, value))
            if name in hung:
                await asyncio.sleep(60)

        return MagicMock(data={"remote_status": "none"}, async_write=write)

    hung = {"matter"}
    connections = [
        MagicMock(data=data(name, climate), runtime_data=MagicMock(display=shown(name)))
        for name, climate in states.items()
    ]
    with (
        patch.object(follow, "links", return_value=connections),
        patch.object(merge, "source_climate", side_effect=climate_of),
        patch.object(follow, "source_climate", side_effect=climate_of),
        patch.object(follow, "CALL_WAIT", 0.05),
    ):
        for status in ("heat heating", "heat idle"):
            await follow.async_send_status(hass, MagicMock(), status)
        assert told == [("matter", "heat heating"), ("zha", "heat heating"), ("zha", "heat idle")]
        # It reports again, even with what it had.
        told.clear()
        hung.clear()
        await asyncio.sleep(0.01)
        hass.states.async_set(states["matter"], "heat", {"temperature": 20})
        await follow.async_send_status(hass, MagicMock(), "heat heating")
        assert told == [("matter", "heat heating")]


async def test_one_pass_runs_when_it_finds_another_connection_itself(hass, pair):
    mqtt = "climate.remote_mqtt"
    pair.set(mqtt, temperature=21)
    with patch.object(follow, "source_climate", return_value=mqtt):
        # The change starts the pass, which finds the connection.
        pair.set(MAIN, temperature=17.5)
        await asyncio.sleep(0.01)
        pair.follow.stop()
        pair.sent.clear()
        # Another thermostat is followed from here on.
        pair.set(mqtt, temperature=20)
        await asyncio.sleep(follow.SETTLE * (follow.TRIES + 2))
    assert pair.sent == []


async def test_nothing_goes_out_once_it_follows_no_more(hass, pair):
    told, ready = [], asyncio.Event()

    async def slow(_hass, _entry, status):
        await ready.wait()
        told.append(status)

    with patch.object(follow, "async_send_status", slow):
        pair.set(MAIN, temperature=21, hvac_action="heating")
        await asyncio.sleep(0.02)
        pair.set(MAIN, temperature=21, hvac_action="idle")
        await asyncio.sleep(0.02)
        assert len(pair.follow._sends) == 2, "one at a time"
        pair.follow.stop()
        ready.set()
        await settled(hass)
    assert told == []


async def test_the_status_and_the_room_temperature_go_out_when_they_change(hass, pair):
    pair.statuses.reset_mock()
    pair.sent.clear()
    pair.set(MAIN, temperature=21, hvac_action="heating")
    await settled(hass)
    assert [call.args[2] for call in pair.statuses.await_args_list] == ["heat_cool heating"]
    pair.temperatures.assert_not_awaited()
    for celsius in (20, 20, 20.3):
        pair.set(MAIN, temperature=21, hvac_action="heating", current_temperature=celsius)
        await settled(hass)
    assert [call.args[2] for call in pair.temperatures.await_args_list] == [20, 20.3]
    pair.set(OWN, temperature=21, current_temperature=25)
    await settled(hass)
    assert pair.temperatures.await_count == 2, "the remote's own goes nowhere"
    hass.states.async_set(MAIN, "unavailable")
    await settled(hass)
    assert pair.temperatures.await_count == 2, "none to send"
    assert pair.statuses.await_count == 2
    assert pair.sent == []


class Unit:
    """A unit's schedule coordinator."""

    def __init__(self, **days):
        self.data = from_json(week(**days))
        self.listeners = []
        self.writes = []

    def async_add_listener(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    def update(self, **days):
        self.data = from_json(week(**days))
        for listener in list(self.listeners):
            listener()

    async def async_write(self, days):
        self.writes.append(days)
        self.data = self.data.__class__(self.data.mode, tuple(days.get(d, day) for d, day in enumerate(self.data.days)))
        for listener in list(self.listeners):
            listener()


class Units:
    """Two units' schedules, shared."""

    def __init__(self, hass, own, other, **kwargs):
        self.units = {"own": own, "other": other}
        self.patches = [
            patch.object(follow, "preferred", side_effect=self._best),
            patch.object(follow, "unit_of", return_value="other" if other else None),
            patch.object(follow, "source_climate", return_value=OWN),
        ]
        for each in self.patches:
            each.start()
        self.pair = ShareSchedule(hass, MagicMock(title="Remote", config_entry="own"), MAIN, **kwargs)
        self.pair.start()

    def _best(self, _hass, entry):
        return MagicMock(runtime_data=MagicMock(schedule=self.units[entry]))

    def __enter__(self):
        return self.pair

    def __exit__(self, *_):
        self.pair.stop()
        for each in self.patches:
            each.stop()


def test_a_midnight_that_carries_on_the_day_before_is_no_difference():
    own = from_json(week(mon=[("06:00", 20), ("22:00", 17)]))
    nest = from_json(week(mon=[("06:00", 20), ("22:00", 17)], tue=[("00:00", 17)], wed=[("00:00", 17)]))
    assert different_days(own, nest) == different_days(nest, own) == {}
    other = from_json(week(mon=[("06:00", 20), ("22:00", 17)], tue=[("00:00", 19)]))
    assert list(different_days(own, other)) == [1]
    assert list(different_days(from_json(week(tue=[("00:00", 19)])), from_json(week()))) == [1]


async def test_another_named_week_showing_is_no_edit_of_the_followed_ones(hass):
    own, other = Unit(mon=[("06:00", 20)]), Unit(mon=[("06:00", 20)])
    with Units(hass, own, other):
        await settled(hass)
        own.data = Schedule("heat", from_json(week(mon=[("10:00", 15)])).days, b"weekend")
        for listener in list(own.listeners):
            listener()
        await settled(hass)
        assert other.writes == []


async def test_a_week_showing_while_an_edit_settles_is_not_the_edited_one(hass):
    own, other = Unit(mon=[("06:00", 20)]), Unit(mon=[("06:00", 20)])
    with patch.object(follow, "SETTLE", 0.2), Units(hass, own, other):
        await settled(hass)
        own.update(mon=[("07:00", 21)])
        await asyncio.sleep(0.05)
        assert len(other.writes) == 1
        own.update(mode="cool", mon=[("05:00", 27)])
        other.update(mode="cool", mon=[("08:00", 26)])
        await asyncio.sleep(1)
        assert len(other.writes) == 1
        assert not different_days(other.data, own.data)


async def test_an_edit_the_other_cannot_take_yet_is_kept_for_later(hass):
    own, other = Unit(mon=[("06:00", 20)]), Unit(mon=[("06:00", 20)])
    with Units(hass, own, other) as pair:
        await settled(hass)
        with patch.object(other, "async_write", AsyncMock(side_effect=HomeAssistantError("away"))):
            own.update(mon=[("07:00", 21)])
            await settled(hass)
        assert own.writes == [], "the edit is not taken back"
        pair._tick()
        await settled(hass)
        assert not different_days(own.data, other.data) and len(other.writes) == 1


async def test_an_old_week_a_remote_takes_over_the_same_connection_is_no_edit(hass):
    days = {"mon": [("07:00", 21)]}
    own, other = Unit(**days), Unit(**days)
    hass.states.async_set(OWN, "heat")
    with Units(hass, own, other):
        await settled(hass)
        hass.states.async_set(OWN, "unavailable")
        await hass.async_block_till_done()
        hass.states.async_set(OWN, "heat")
        await asyncio.sleep(0.01)
        own.update(mon=[("05:00", 25)])
        await settled(hass)
        assert other.writes == [] and not different_days(own.data, other.data)


async def test_a_week_edited_on_the_followed_one_right_after_wins(hass):
    own, other = Unit(mon=[("06:00", 20)]), Unit(mon=[("06:00", 20)])
    with patch.object(follow, "SETTLE", 0.3), Units(hass, own, other):
        await asyncio.sleep(0.7)
        own.update(mon=[("06:00", 23)])
        await asyncio.sleep(0.05)
        assert not different_days(own.data, other.data)
        other.update(mon=[("06:00", 17)])
        await asyncio.sleep(1.2)
        assert own.data.days == other.data.days == from_json(week(mon=[("06:00", 17)])).days


async def test_every_week_a_remote_shows_is_emptied_under_a_thermostat_without_one(hass):
    own = Unit(mon=[("06:00", 20)])
    with Units(hass, own, None, clear=True):
        await settled(hass)
        assert not any(own.data.days)
        own.update(mode="cool", mon=[("06:00", 26)])
        await settled(hass)
        assert not any(own.data.days)
    kept = Unit(mon=[("06:00", 20)])
    with Units(hass, kept, None):
        await settled(hass)
        assert kept.writes == [], "sharing with a unit that is gone empties nothing"


async def test_a_schedule_edited_on_either_is_on_both(hass):
    own, other = Unit(mon=[("06:00", 20)]), Unit(mon=[("07:00", 21)], sun=[("09:00", 19)])
    units = {"own": own, "other": other}

    def best(_hass, entry):
        return MagicMock(runtime_data=MagicMock(schedule=units[entry]))

    with (
        patch.object(follow, "preferred", side_effect=best),
        patch.object(follow, "unit_of", return_value="other"),
        patch.object(follow, "source_climate", return_value=OWN),
    ):
        pair = ShareSchedule(hass, MagicMock(title="Remote", config_entry="own"), MAIN)
        pair.start()
        await settled(hass)
        assert own.data.days == other.data.days == from_json(week(mon=[("07:00", 21)], sun=[("09:00", 19)])).days
        assert other.writes == [], "the other's is the one both take"

        own.update(mon=[("08:00", 22)], sun=[("09:00", 19)])
        await settled(hass)
        assert not different_days(own.data, other.data)
        assert list(other.writes[0]) == [0], "only the day edited"

        other.update(mode="cool", mon=[("08:00", 26)])
        await settled(hass)
        assert own.data.mode == "heat" and len(own.writes) == 1, "each kind has its own week"
        own.update(mode="cool", mon=[("05:00", 27)])
        await settled(hass)
        assert own.data.days == from_json(week(mode="cool", mon=[("08:00", 26)])).days, "showing its cooling is no edit"
        pair.stop()


@pytest.mark.parametrize("noticed", [False, True])
async def test_an_old_week_a_remote_takes_as_it_comes_back_is_no_edit(hass, noticed):
    days, old = {"mon": [("07:00", 21)]}, {"mon": [("05:00", 25)]}
    zigbee, mqtt, other = Unit(**days), Unit(**days), Unit(**days)
    units = {"own": zigbee, "other": other}

    def best(_hass, entry):
        return MagicMock(runtime_data=MagicMock(schedule=units[entry]))

    with (
        patch.object(follow, "preferred", side_effect=best),
        patch.object(follow, "unit_of", return_value="other"),
        patch.object(follow, "source_climate", return_value=OWN),
    ):
        pair = ShareSchedule(hass, MagicMock(title="Remote", config_entry="own"), MAIN)
        pair.start()
        await settled(hass)
        units["own"] = mqtt
        if noticed:
            pair._tick()
            await asyncio.sleep(0.01)
        # The broker delivers what was sent while it was away; each connection shows it.
        mqtt.update(**old)
        zigbee.update(**old)
        await settled(hass)
        pair.stop()
    assert other.writes == []
    assert not different_days(other.data, mqtt.data)


def follow_entity(hass, entry, key="follow"):
    return er.async_get(hass).async_get_entity_id("select", "unfr0zen", f"{entity_prefix(only(entry))}-{key}")


async def test_only_a_remote_can_follow_and_it_is_told_the_others_status(hass, mqtt_mock):
    entry = await setup(hass, {"heating_times": week(mon=[("06:00", 20)])})
    assert follow_entity(hass, entry) is None
    assert follow_entity(hass, entry, "share_schedule") is not None
    assert "follow" not in thermostats(hass)[0]["connections"][0]["entities"]

    hass.states.async_set(
        MAIN, "heat", NEST | {"temperature": 20, "hvac_action": "heating", "current_temperature": 21.4}
    )
    async_fire_mqtt_message(
        hass, f"{BASE}/state", json.dumps({"schedules": True, "remote_status": "none", "external_temperature": None})
    )
    await hass.async_block_till_done()
    entity = follow_entity(hass, entry)
    assert thermostats(hass)[0]["connections"][0]["entities"]["follow"] == entity, "the panel offers it"
    assert hass.states.get(entity).state == "none"
    assert hass.states.get(entity).attributes["options"] == ["none", MAIN]

    def sent(topic):
        return [c.args[1] for c in mqtt_mock.async_publish.call_args_list if c.args[0] == f"{BASE}/set/{topic}"]

    async def publish(topic, payload, *args, **kwargs):
        if topic == f"{BASE}/set/heating_times":
            days = {**week(mon=[("06:00", 20)])["days"], **json.loads(payload)}
            hass.loop.call_soon(
                async_fire_mqtt_message, hass, f"{BASE}/heating_times", json.dumps({"mode": "heat", "days": days})
            )

    mqtt_mock.async_publish.side_effect = publish
    await pick(hass, entity, MAIN)
    await settled(hass)
    assert sent("remote_status") == ["heat_cool heating"]
    assert sent("external_temperature") == ["21.4"]
    assert json.loads(sent("heating_times")[0]) == {"mon": []}, "no schedule to share, so its own goes"
    share = follow_entity(hass, entry, "share_schedule")
    assert hass.states.get(share).state == "unavailable", "one schedule at a time"
    hass.states.async_set("climate.new", "heat", NEST)
    await hass.async_block_till_done()
    assert "climate.new" in hass.states.get(entity).attributes["options"]

    await pick(hass, entity, "none")
    await settled(hass)
    assert sent("remote_status")[-1] == "none"
    assert hass.states.get(share).state == "none"


async def test_zha_writes_the_status_by_number_and_reads_it_only_from_a_remote(hass):
    cluster = weather_cluster()
    backend = ZhaBackend(hass, "00:12:4b:00:12:34:56:78")
    with patch.object(ZhaBackend, "_cluster", return_value=cluster):
        await backend.async_remote_status("heat_cool heating")
        assert cluster.frames[0].endswith(b"\x08\x00\x30\x09")
        await backend.async_external_temperature(-1.5)
        assert cluster.frames[1].endswith(b"\x05\x00\x29\x6a\xff")
        for record, wanted in (
            (MagicMock(status=foundation.Status.SUCCESS, value=MagicMock(value=6)), "cool cooling"),
            (MagicMock(status=foundation.Status.UNSUPPORTED_ATTRIBUTE), None),
        ):
            cluster.read_attributes_raw = AsyncMock(return_value=MagicMock(status_records=[record]))
            assert await backend.async_read_remote_status() == wanted
        cluster.read_attributes_raw = AsyncMock(return_value=foundation.Status.UNSUP_CLUSTER_COMMAND)
        assert await backend.async_read_remote_status() is None, "answered, so not asked again"
        cluster.read_attributes_raw = AsyncMock(side_effect=TimeoutError)
        with pytest.raises(TimeoutError):
            await backend.async_read_remote_status()


async def test_a_zha_write_without_a_status_is_no_success(hass):
    cluster = MagicMock(write_attributes_raw=AsyncMock(return_value=None))
    with patch.object(ZhaBackend, "_cluster", return_value=cluster), pytest.raises(HomeAssistantError):
        await ZhaBackend(hass, "00:12:4b:00:12:34:56:78").async_time_zone("Europe/London")


async def test_each_transport_gives_a_remote_the_temperature_its_own_way(hass):
    async def write(transport, **attributes):
        display = MagicMock(hass=hass, transport=transport, topic="base/hall", _zha=None, **attributes)
        with patch.object(mqtt, "async_publish", AsyncMock()) as publish:
            await DisplaySettings.async_external_temperature(display, 21.4)
        return [call.args[1:] for call in publish.await_args_list]

    assert await write(NESTLOCAL, data={"external_temperature": None}) == [
        ("base/hall/set/external_temperature", "21.4")
    ]
    with pytest.raises(HomeAssistantError):
        await write(NESTLOCAL, data={"remote_status": "none"})
    with pytest.raises(HomeAssistantError):
        await write(NESTLOCAL, data={"external_temperature": None}, online=False)
    assert await write(Z2M) == [("base/hall/set", '{"external_temperature": 21.4}')]
    picked = async_mock_service(hass, "select", "select_option")
    hass.states.async_set("select.hall", "unknown", {"options": ["21.0 °C", "21.5 °C", "22.0 °C"]})
    await write(MATTER, sources={"external_temperature": "select.hall"})
    assert picked[0].data == {"entity_id": "select.hall", "option": "21.5 °C"}


async def test_each_transport_sets_an_eco_temperature_its_own_way(hass):
    connection = {"ieee": "00:12:4b:00:12:34:56:78", "device_id": "matter-device"}

    async def write(transport, side, **attributes):
        settings = MagicMock(hass=hass, transport=transport, topic="base/hall", **attributes)
        with (
            patch.object(mqtt, "async_publish", AsyncMock()) as publish,
            patch.object(display, "link", return_value=connection),
        ):
            await DisplaySettings.async_eco_limit(settings, side, 18.7)
        return [call.args[1:] for call in publish.await_args_list]

    assert await write(NESTLOCAL, "heat") == [("base/hall/set/away_temperature_low", "18.7")]
    assert await write(NESTLOCAL, "cool") == [("base/hall/set/away_temperature_high", "18.7")]
    assert await write(Z2M, "heat") == [("base/hall/set", '{"unoccupied_heating_setpoint": 18.7}')]
    with pytest.raises(HomeAssistantError):
        await write(NESTLOCAL, "heat", online=False)

    ok = MagicMock(status_records=[MagicMock(status=foundation.Status.SUCCESS)])
    cluster = MagicMock(write_attributes_raw=AsyncMock(return_value=ok))
    with patch.object(ZhaBackend, "_cluster", return_value=cluster):
        await write(ZHA, "heat")
        written = cluster.write_attributes_raw.await_args.args[0][0]
        assert (written.attrid, written.value.value) == (0x0014, 1870)
        ok.status_records[0].status = foundation.Status.INVALID_VALUE
        with pytest.raises(HomeAssistantError):
            await write(ZHA, "cool")

    client = MagicMock(write_attribute=AsyncMock(return_value=[{"Status": 0}]))
    with patch.object(MatterBackend, "_node", return_value=(client, MagicMock(node_id=7))):
        await write(MATTER, "cool")
        client.write_attribute.assert_awaited_once_with(7, "1/513/19", 1870)
        client.write_attribute.return_value = [{"Status": 135}]
        with pytest.raises(HomeAssistantError):
            await write(MATTER, "heat")


def test_a_unit_is_known_by_a_connection_that_is_not_set_up(hass):
    entry = MagicMock(data={"connections": [data(NESTLOCAL, MAIN), data(MATTER, "climate.main_matter")]})
    entry.runtime_data = [MagicMock(data=data(MATTER, "climate.main_matter"))]
    with (
        patch.object(hass.config_entries, "async_entries", return_value=[entry]),
        patch.object(follow, "source_climate", climate_of),
    ):
        assert follow.unit_of(hass, MAIN) is entry


async def test_two_units_cannot_be_kept_in_step_with_each_other(hass):
    units = {name: MagicMock(entry_id=name) for name in ("a", "b", "c")}
    picks = {("a", "follow"): "climate.b", ("b", "follow"): "none", ("b", "share_schedule"): "climate.c"}
    selects = {key: MagicMock(current_option=pick) for key, pick in picks.items()}
    with (
        patch.object(select, "units", return_value={f"climate.{name}": unit for name, unit in units.items()}),
        patch.object(select, "_selects", return_value=selects),
    ):

        def loops(unit, other):
            asked = MagicMock(hass=hass, entry=MagicMock(config_entry=units[unit]))
            return ThermostatSelect._loop(asked, other, select.units(hass))

        assert loops("c", "climate.a"), "through b"
        assert loops("b", "climate.a")
        assert not loops("a", "climate.b") and not loops("b", "climate.c") and not loops("c", "climate.boiler")


async def test_zha_is_asked_again_until_the_unit_answers(hass):
    asked = MagicMock(_reported={}, entry=MagicMock(data={"ieee": "00:12:4b:00:12:34:56:78"}), hass=hass)
    answers = AsyncMock(side_effect=[TimeoutError, "heat idle"])
    with patch.object(display, "ZHA_RETRY", 0), patch.object(ZhaBackend, "async_read_remote_status", answers):
        await DisplaySettings._find_zha_remote(asked)
    asked._update_display.assert_called_once_with({"remote_status": "heat idle"})
