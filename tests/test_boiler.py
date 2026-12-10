"""Boiler target bounds come from the individual Matter endpoint."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util.unit_system import METRIC_SYSTEM
import pytest

from custom_components.unfr0zen.boiler import PREFIX, TARGETS, cached, mode_path
from custom_components.unfr0zen.number import BoilerTarget


async def test_live_supply_uses_only_advertised_modes(hass):
    metric = next(target for target in TARGETS if target[0] == 79)
    current, supported = mode_path(79), mode_path(79, 2)
    coordinator = Mock(
        hass=hass,
        last_update_success=True,
        async_refresh=AsyncMock(),
        data={current: 55, supported: [{"0": f"{n} °C", "1": n, "2": []} for n in (50, 55, 60)]},
    )
    client = Mock(send_device_command=AsyncMock())
    backend = Mock()
    backend._node.return_value = client, SimpleNamespace(node_id=80)
    entry = SimpleNamespace(
        data={},
        unique_id="preview",
        runtime_data=SimpleNamespace(
            device=SimpleNamespace(id="nest", name_by_user=None, name="Nest", identifiers={("matter", "nest")}),
            schedule=SimpleNamespace(backend=backend),
        ),
    )
    target = BoilerTarget(coordinator, entry, metric)
    assert target.device_info["name"] == "Nest OpenTherm Boiler"
    assert target.device_info["model"] == "Boiler via Heat Link (OpenTherm)"
    assert target.device_info["identifiers"] == {("unfr0zen", "nest_opentherm")}
    assert target.device_info["via_device"] == ("matter", "nest")
    assert target.available and target.native_value == 55
    assert (target.native_min_value, target.native_max_value) == (50, 60)
    with pytest.raises(ServiceValidationError):
        await target.async_set_native_value(51)
    client.send_device_command.assert_not_called()
    await target.async_set_native_value(60)
    node, endpoint, command = client.send_device_command.await_args.args
    assert (node, endpoint, command.newMode) == (80, 79, 60)
    assert target.native_value == 55
    del coordinator.data[supported]
    assert not target.available


async def test_dhw_climate_uses_measured_temperature_and_writes_target(hass, caplog):
    from homeassistant.components.climate import HVACAction, HVACMode

    from custom_components.unfr0zen.boiler import PREFIX
    from custom_components.unfr0zen.climate import DomesticHotWater

    client = Mock(send_device_command=AsyncMock())
    backend = Mock()
    backend._node.return_value = client, SimpleNamespace(node_id=80)
    entry = SimpleNamespace(
        data={},
        unique_id="preview",
        runtime_data=SimpleNamespace(
            device=SimpleNamespace(id="nest", name_by_user=None, name="Nest", identifiers={("matter", "nest")}),
            schedule=SimpleNamespace(backend=backend),
        ),
    )
    data = {
        mode_path(77): 50,
        mode_path(77, 2): [{"1": n} for n in range(35, 73)],
        PREFIX + "17": 43.5,
        PREFIX + "2": False,
    }
    coordinator = Mock(hass=hass, last_update_success=True, data=data, async_refresh=AsyncMock())
    dhw = DomesticHotWater(coordinator, entry, next(t for t in TARGETS if t[0] == 77))
    dhw.hass = hass
    hass.config.units = METRIC_SYSTEM
    assert dhw.name == "Domestic hot water"
    assert dhw.device_info["name"] == "Nest OpenTherm Boiler"
    assert dhw.available and dhw.hvac_modes == [HVACMode.HEAT]
    assert dhw.state_attributes["current_temperature"] == 43.5
    assert dhw.state_attributes["temperature"] == 50
    assert dhw.hvac_action == HVACAction.IDLE
    assert (dhw.min_temp, dhw.max_temp, dhw.target_temperature_step) == (35, 72, 1)
    await dhw.async_set_temperature(temperature=72)
    node, endpoint, command = client.send_device_command.await_args.args
    assert (node, endpoint, command.newMode) == (80, 77, 72)
    data[PREFIX + "17"] = data[PREFIX + "2"] = None
    assert dhw.state_attributes["current_temperature"] is None and dhw.hvac_action is None
    del data[mode_path(77)]
    assert not dhw.available
    assert not any("deprecated" in message and "DomesticHotWater" in message for message in caplog.messages)


def test_the_boiler_is_read_from_the_matter_servers_copy():
    attributes = {
        PREFIX + "17": 43.5,
        mode_path(77): 50,
        mode_path(77, 2): [],
        mode_path(77, 0): "label",
        "1/513/0": 2000,
    }
    node = SimpleNamespace(endpoints={64: None, 77: None}, node_data=SimpleNamespace(attributes=attributes))
    assert cached(node) == {PREFIX + "17": 43.5, mode_path(77): 50, mode_path(77, 2): []}
