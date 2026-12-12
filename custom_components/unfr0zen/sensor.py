"""Smart status for each thermostat and OpenTherm measurements for Matter boilers."""

from datetime import datetime, timedelta
from math import floor, isfinite
from statistics import median
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.start import async_at_start
from homeassistant.util import dt as dt_util

from .boiler import BoilerEntity, setup_boiler
from .link import Link, entity_prefix, per_link
from .merge import source_climate

SCAN_INTERVAL = timedelta(minutes=5)
WINDOW_HOURS = 6


async def _setup_connection(hass, entry, async_add_entities):
    async_add_entities([SmartStatus(entry)])
    await setup_boiler(hass, entry, async_add_entities, BoilerSensor, Platform.SENSOR)


def thermal_stats(rows: list[dict[str, Any]], start: float, end: float) -> tuple[int | None, dict[str, Any]]:
    """Match the panel's thermalStats over Recorder's compressed climate states."""
    rates: dict[str, list[float]] = {"heating": [], "cooling": [], "idle": []}
    rises: list[float] = []
    run: list[tuple[float, float]] = []
    mode = ""
    after_heating = False
    measured = 0.0
    samples = 0

    def finish() -> None:
        if not run or (elapsed := run[-1][0] - run[0][0]) < 600:
            return
        first_time, first_temp = run[0]
        rates[mode].append((run[-1][1] - first_temp) * 3600 / elapsed)
        if after_heating and elapsed >= 1800:
            rises.append(max(temp for time, temp in run if time - first_time <= 1800) - first_temp)

    for i, row in enumerate(rows):
        time = row["lu"]
        until = min(rows[i + 1]["lu"], end) if i + 1 < len(rows) else end
        if until <= max(time, start):
            continue
        attrs = {} if row["s"] in ("unknown", "unavailable") else row["a"]
        temp = attrs.get("current_temperature")
        action = attrs.get("hvac_action")
        if action == "preheating":
            action = "heating"
        elif action == "off":
            action = "idle"
        known = type(temp) in (int, float) and isfinite(temp)
        if known and time >= start:
            samples += 1
        valid = known and action in rates
        if valid:
            measured += until - max(time, start)
        if not valid or (run and time - run[-1][0] > 3600):
            finish()
            run.clear()
            mode = ""
        if not valid or time < start:
            continue
        # The temperature at a transition closes one cycle and opens the next.
        run.append((time, temp))
        if action != mode:
            finish()
            after_heating = mode == "heating" and action == "idle"
            mode = action
            run = [(time, temp)]
    finish()
    if not measured and not samples:
        return None, {}

    def display(values: list[float]) -> float | None:
        return floor(median(values) * 100 + 0.5) / 100 if values else None

    def minutes(values: list[float], direction: int) -> int | None:
        speed = direction * median(values) if values else 0
        return floor(60 / speed + 0.5) if speed > 0 else None

    return floor(100 * measured / (end - start) + 0.5), {
        "samples": samples,
        "heating_rate": display(rates["heating"]),
        "cooling_rate": display(rates["cooling"]),
        "idle_drift": display(rates["idle"]),
        "rise_after_heating": display(rises),
        "minutes_to_heat_one_degree": minutes(rates["heating"], 1),
        "minutes_to_cool_one_degree": minutes(rates["cooling"], -1),
    }


def _read_status(hass: HomeAssistant, climate: str, end: datetime) -> tuple[int | None, dict[str, Any]]:
    from homeassistant.components.recorder import history

    start = end - timedelta(hours=WINDOW_HOURS)
    # Recorder stamps a carried state at the query start. Keep it outside the sample window.
    states = history.get_significant_states(
        hass, start - timedelta(seconds=1), end, [climate], significant_changes_only=False, compressed_state_format=True
    )
    return thermal_stats(states.get(climate, []), start.timestamp(), end.timestamp())


class SmartStatus(SensorEntity):
    """Coverage and measured thermal behaviour on this unfr0zen device."""

    _attr_has_entity_name = True
    _attr_translation_key = "smart_status"
    _attr_icon = "mdi:chart-timeline-variant"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_available = False

    def __init__(self, entry: Link) -> None:
        self._attr_unique_id = f"{entity_prefix(entry)}-smart_status"
        self.device_entry = entry.runtime_data.device
        self._connection = entry.data

    async def async_added_to_hass(self) -> None:
        @callback
        def refresh(_hass: HomeAssistant) -> None:
            self.async_schedule_update_ha_state(force_refresh=True)

        self.async_on_remove(async_at_start(self.hass, refresh))

    async def async_update(self) -> None:
        climate = source_climate(self.hass, self._connection)
        coverage, data = None, {}
        if climate and "recorder" in self.hass.config.components:
            coverage, data = await get_instance(self.hass).async_add_executor_job(
                _read_status, self.hass, climate, dt_util.utcnow()
            )
        self._attr_available = coverage is not None
        self._attr_native_value = coverage
        self._attr_extra_state_attributes = {
            "climate": climate,
            "window_hours": WINDOW_HOURS,
            "temperature_unit": self.hass.config.units.temperature_unit,
            **data,
        }


class BoilerSensor(BoilerEntity, SensorEntity):
    @property
    def native_value(self):
        return self.reading


async_setup_entry = per_link(_setup_connection)
