"""Smart status on a thermostat's own unfr0zen device."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.unfr0zen.sensor import _read_status, thermal_stats

from .conftest import only
from .test_panel import matter_device


@pytest.fixture
def mock_recorder_before_hass(recorder_db_url):
    """Prepare the database before the integration fixture creates Home Assistant."""


def reading(seconds, temperature, action):
    return {"lu": seconds, "s": "heat", "a": {"current_temperature": temperature, "hvac_action": action}}


def test_smart_status_matches_the_panel_for_partial_history():
    rows = [
        reading(0, 18, "heating"),
        reading(900, 18.5, "heating"),
        reading(1800, 19, "idle"),
        reading(2700, 19.25, "idle"),
        reading(3600, 19, "idle"),
        {"lu": 3900, "s": "unavailable"},
        reading(4800, 22, "cooling"),
    ]
    coverage, data = thermal_stats(rows, 0, 5400)
    assert coverage == 83
    assert data == {
        "samples": 6,
        "heating_rate": 2,
        "cooling_rate": None,
        "idle_drift": 0,
        "rise_after_heating": 0.25,
        "minutes_to_heat_one_degree": 30,
        "minutes_to_cool_one_degree": None,
    }


def test_median_rates_use_unrounded_values_for_time_estimates():
    rows = [
        reading(0, 20, "heating"),
        reading(3600, 20, "idle"),
        reading(4200, 20, "heating"),
        reading(7800, 20.25, "heating"),
    ]
    coverage, data = thermal_stats(rows, 0, 8400)
    assert coverage == 100
    assert data["heating_rate"] == 0.13
    assert data["minutes_to_heat_one_degree"] == 480


def test_short_runs_gaps_and_the_state_before_the_window_do_not_create_rates():
    rows = [
        reading(-3600, 16, "preheating"),
        reading(600, 19, "heating"),
        reading(900, 20, "idle"),
        reading(4600, 17, "off"),
        {"lu": 4700, "s": "unknown"},
        reading(4800, 21, "cooling"),
        reading(5400, 20.5, "cooling"),
        reading(5800, None, "idle"),
    ]
    coverage, data = thermal_stats(rows, 0, 6000)
    assert coverage == 95
    assert data["samples"] == 5
    assert data["heating_rate"] is None
    assert data["idle_drift"] is None
    assert data["rise_after_heating"] is None
    assert data["cooling_rate"] == -3
    assert data["minutes_to_cool_one_degree"] == 20
    assert thermal_stats([], 0, 6000) == (None, {})


async def test_recorder_carry_in_counts_for_coverage_but_not_as_a_temperature_sample(recorder_mock, hass, freezer):
    climate = "climate.hall"
    now = dt_util.utcnow()
    for minutes, temp, action in [(0, 16, "heating"), (70, 19, "heating"), (75, 20, "idle")]:
        freezer.move_to(now + timedelta(minutes=minutes))
        hass.states.async_set(climate, "heat", {"hvac_action": action, "current_temperature": temp})
    await async_wait_recording_done(hass)
    coverage, data = await hass.async_add_executor_job(_read_status, hass, climate, now + timedelta(hours=7))
    assert coverage == 100
    assert data["samples"] == 2
    assert data["heating_rate"] is None
    assert data["minutes_to_heat_one_degree"] is None


@pytest.mark.parametrize("units", [METRIC_SYSTEM, US_CUSTOMARY_SYSTEM], ids=["celsius", "fahrenheit"])
async def test_sensor_reads_recorder_without_an_open_panel_and_follows_its_climate(recorder_mock, hass, freezer, units):
    hass.config.units = units
    source = matter_device(hass)
    registry = er.async_get(hass)
    climate = registry.async_get_or_create("climate", "matter", "thermostat", device_id=source.id)
    entry = MockConfigEntry(domain="unfr0zen", title="Hall", data={"transport": "matter", "device_id": source.id})
    entry.add_to_hass(hass)
    now = dt_util.utcnow()
    for minutes, temp in [(0, 18), (15, 18.5), (30, 19)]:
        freezer.move_to(now + timedelta(minutes=minutes))
        hass.states.async_set(climate.entity_id, "heat", {"hvac_action": "heating", "current_temperature": temp})
    await async_wait_recording_done(hass)
    freezer.move_to(now + timedelta(minutes=36))
    with patch("custom_components.unfr0zen.calendar.async_start_calendars", side_effect=PlatformNotReady("offline")):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        sensor = registry.async_get_entity_id("sensor", "unfr0zen", f"{only(entry).unique_id}-smart_status")
        assert registry.async_get(sensor).device_id == only(entry).runtime_data.device.id
        state = hass.states.get(sensor)
        assert state.state == "10"
        assert state.attributes["unit_of_measurement"] == "%"
        assert state.attributes["climate"] == climate.entity_id
        assert state.attributes["window_hours"] == 6
        assert state.attributes["temperature_unit"] == hass.config.units.temperature_unit
        assert state.attributes["heating_rate"] == 2
        assert state.attributes["samples"] == 3
        assert state.attributes["minutes_to_heat_one_degree"] == 30

        metrics = {}
        for key in ("heating_rate", "cooling_rate", "idle_drift", "rise_after_heating"):
            entity_id = registry.async_get_entity_id("sensor", "unfr0zen", f"{only(entry).unique_id}-{key}")
            item = registry.async_get(entity_id)
            assert item.device_id == only(entry).runtime_data.device.id
            assert item.entity_category is None
            metric = hass.states.get(entity_id)
            unit = units.temperature_unit
            assert metric.attributes["unit_of_measurement"] == (unit if key == "rise_after_heating" else f"{unit}/h")
            assert metric.attributes["state_class"] == "measurement"
            if key == "heating_rate":
                assert float(metric.state) == 2
            else:
                assert metric.state == "unknown"
            metrics[key] = entity_id

        for minutes, temp, action in [(40, 19.5, "idle"), (55, 20, "idle"), (70, 19, "cooling"), (85, 18, "cooling")]:
            freezer.move_to(now + timedelta(minutes=minutes))
            hass.states.async_set(climate.entity_id, "auto", {"hvac_action": action, "current_temperature": temp})
        await async_wait_recording_done(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        freezer.move_to(now + timedelta(minutes=91))
        with patch("custom_components.unfr0zen.sensor._read_status", wraps=_read_status) as read:
            async_fire_time_changed(hass)
            await hass.async_block_till_done(wait_background_tasks=True)
            read.assert_called_once()
        for key, expected in {
            "heating_rate": 2.25,
            "cooling_rate": -4,
            "idle_drift": -1,
            "rise_after_heating": 0.5,
        }.items():
            assert float(hass.states.get(metrics[key]).state) == expected == hass.states.get(sensor).attributes[key]

        registry.async_remove(climate.entity_id)
        freezer.move_to(now + timedelta(minutes=97))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(sensor).state == "unavailable"
        assert "heating_rate" not in hass.states.get(sensor).attributes
        assert all(hass.states.get(entity_id).state == "unavailable" for entity_id in metrics.values())
        assert await hass.config_entries.async_unload(entry.entry_id)
