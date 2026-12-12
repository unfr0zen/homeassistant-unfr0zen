"""Smart status for each thermostat and OpenTherm measurements for Matter boilers."""

from datetime import datetime, timedelta
import logging
from math import floor, isfinite
from statistics import median
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.start import async_at_start
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .boiler import BoilerEntity, setup_boiler
from .link import Link, entity_prefix, per_link
from .merge import source_climate

WINDOW_HOURS = 6


async def _setup_connection(hass: HomeAssistant, entry: Link, async_add_entities):
    async def read():
        climate = source_climate(hass, entry.data)
        coverage, data = None, {}
        if climate and "recorder" in hass.config.components:
            coverage, data = await get_instance(hass).async_add_executor_job(
                _read_status, hass, climate, dt_util.utcnow()
            )
        return coverage, {
            "climate": climate,
            "window_hours": WINDOW_HOURS,
            "temperature_unit": hass.config.units.temperature_unit,
            **data,
        }

    coordinator = DataUpdateCoordinator(
        hass,
        logging.getLogger(__name__),
        config_entry=entry.config_entry,
        name="Smart status",
        update_interval=timedelta(minutes=5),
        update_method=read,
        always_update=False,
    )
    coordinator.data = (None, {})

    async def refresh(_hass: HomeAssistant) -> None:
        await coordinator.async_refresh()

    entry.async_on_unload(async_at_start(hass, refresh))
    unit = hass.config.units.temperature_unit
    rate = f"{unit}/h"
    async_add_entities(
        [
            SmartStatusSensor(coordinator, entry, "smart_status", PERCENTAGE, "mdi:chart-timeline-variant"),
            SmartStatusSensor(coordinator, entry, "heating_rate", rate, "mdi:fire"),
            SmartStatusSensor(coordinator, entry, "cooling_rate", rate, "mdi:snowflake"),
            SmartStatusSensor(coordinator, entry, "idle_drift", rate, "mdi:thermometer"),
            SmartStatusSensor(coordinator, entry, "rise_after_heating", unit, "mdi:heat-wave"),
        ]
    )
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


class SmartStatusSensor(CoordinatorEntity, SensorEntity):
    """Coverage and thermal measurements share a single Recorder query per connection."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, entry: Link, key: str, unit: str, icon: str) -> None:
        super().__init__(coordinator)
        self.device_entry = entry.runtime_data.device
        self._attr_unique_id = f"{entity_prefix(entry)}-{key}"
        self._attr_translation_key = key
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        if key == "rise_after_heating":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE_DELTA

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data[0] is not None

    @property
    def native_value(self) -> int | float | None:
        coverage, data = self.coordinator.data
        return coverage if self.translation_key == "smart_status" else data.get(self.translation_key)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self.coordinator.data[1] if self.translation_key == "smart_status" else None


class BoilerSensor(BoilerEntity, SensorEntity):
    @property
    def native_value(self):
        return self.reading


async_setup_entry = per_link(_setup_connection)
