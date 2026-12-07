"""One entry per unit: its connections, the one it runs on, and entries of the
same unit merged into one.

An entry holds every way Home Assistant reaches its unit, MQTT, Matter,
Zigbee2MQTT or ZHA, and runs on the best that reaches it now. Entries found to
be the same unit, by the serial each reports, become the one with the best
connection, whose entities keep their ids.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import datetime as dt
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .const import (
    CONF_BASE,
    CONF_CONNECTIONS,
    CONF_DEVICE,
    CONF_IEEE,
    CONF_PREFIX,
    CONF_TRANSPORT,
    DOMAIN,
    MATTER,
    NESTLOCAL,
    Z2M,
    ZHA,
)
from .device import thermostat_device

_LOGGER = logging.getLogger(__name__)

# The connections in the order an entry prefers them: nestlocal's own MQTT
# carries every setting and the fastest theme transfers, then Matter over
# Wi-Fi, then Zigbee.
PREFERENCE = (NESTLOCAL, MATTER, Z2M, ZHA)

# How long a better connection must stay so before the entry moves to it.
SETTLE = dt.timedelta(seconds=30)


def connections(entry: ConfigEntry) -> list[Mapping[str, Any]]:
    """The entry's connections, best first; an entry of one shape or the other."""
    found = entry.data.get(CONF_CONNECTIONS) or [entry.data]
    return sorted(found, key=lambda c: PREFERENCE.index(c[CONF_TRANSPORT]))


def connection_key(connection: Mapping[str, Any]) -> str:
    """What tells one connection from another: its topic, address or device."""
    transport = connection[CONF_TRANSPORT]
    if transport == NESTLOCAL:
        return f"{NESTLOCAL}:{connection[CONF_BASE]}"
    if transport == MATTER:
        return f"{MATTER}:{connection[CONF_DEVICE]}"
    return f"{transport}:{connection[CONF_IEEE]}"


def connection_serial(hass: HomeAssistant, connection: Mapping[str, Any]) -> str | None:
    """The serial a connection names: nestlocal's topic ends in it, a Matter
    device reports it; Zigbee devices carry none."""
    if connection[CONF_TRANSPORT] == NESTLOCAL:
        return connection[CONF_BASE].rsplit("/", 1)[-1].upper() or None
    source = thermostat_device(hass, connection)
    return source.serial_number.upper() if source and source.serial_number else None


def entry_serial(hass: HomeAssistant, entry: ConfigEntry) -> str | None:
    """The unit's serial: from a connection, or the one a Zigbee unit reported
    and its unfr0zen device keeps."""
    for connection in connections(entry):
        if serial := connection_serial(hass, connection):
            return serial
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    return device.serial_number.upper() if device and device.serial_number else None


def entry_data(entry: ConfigEntry, found: list[Mapping[str, Any]]) -> dict[str, Any]:
    """An entry's data with `found` connections, the prefix kept."""
    keys: set[str] = set()
    unique = []
    for connection in sorted(found, key=lambda c: PREFERENCE.index(c[CONF_TRANSPORT])):
        if (key := connection_key(connection)) not in keys:
            keys.add(key)
            unique.append(dict(connection))
    data: dict[str, Any] = {CONF_CONNECTIONS: unique}
    prefix = entry.data.get(CONF_PREFIX) or entry.unique_id
    if prefix:
        data[CONF_PREFIX] = prefix
    return data


async def async_merge(hass: HomeAssistant) -> None:
    """Merges entries of the same unit into the one with the best connection,
    and removes the others with their devices and entities."""
    groups: dict[str, list[ConfigEntry]] = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        if serial := entry_serial(hass, entry):
            groups.setdefault(serial, []).append(entry)
    for serial, group in groups.items():
        group.sort(key=lambda e: (PREFERENCE.index(connections(e)[0][CONF_TRANSPORT]), e.created_at))
        keeper, others = group[0], group[1:]
        data = entry_data(keeper, [c for e in group for c in connections(e)])
        for other in others:
            _LOGGER.info("%s: %s is the same unit; merging it into %s", serial, other.title, keeper.title)
            await hass.config_entries.async_remove(other.entry_id)
        if data != dict(keeper.data) or keeper.unique_id != serial or keeper.version != 2:
            hass.config_entries.async_update_entry(keeper, data=data, unique_id=serial, version=2)
            if others:
                hass.config_entries.async_schedule_reload(keeper.entry_id)


@callback
def best_connection(hass: HomeAssistant, entry: ConfigEntry) -> Mapping[str, Any]:
    """The best connection that reaches the unit now: its source device's
    climate entity is available. The first when none is."""
    found = connections(entry)
    return next((c for c in found if reachable(hass, c)), found[0])


def source_climate(hass: HomeAssistant, connection: Mapping[str, Any]) -> str | None:
    # The calendar platform imports the integration, which imports this.
    from .calendar import _related

    source = thermostat_device(hass, connection)
    return _related(hass, source)["climate"] if source else None


@callback
def reachable(hass: HomeAssistant, connection: Mapping[str, Any]) -> bool:
    climate = source_climate(hass, connection)
    state = hass.states.get(climate) if climate else None
    return state is not None and state.state not in ("unavailable", "unknown")


@callback
def follow_best(hass: HomeAssistant, entry: ConfigEntry, active: Mapping[str, Any]) -> Callable[[], None]:
    """Reloads the entry onto a better connection once one has reached the unit
    for SETTLE, or onto another once its own has stopped."""
    climates = [climate for c in connections(entry) if (climate := source_climate(hass, c))]
    pending: Callable[[], None] | None = None

    @callback
    def check(_now: Any = None) -> None:
        nonlocal pending
        pending = None
        if connection_key(best_connection(hass, entry)) != connection_key(active):
            _LOGGER.info("%s: moving from %s to a better connection", entry.title, active[CONF_TRANSPORT])
            hass.config_entries.async_schedule_reload(entry.entry_id)

    @callback
    def changed(_event: Event[EventStateChangedData]) -> None:
        nonlocal pending
        if pending is None and connection_key(best_connection(hass, entry)) != connection_key(active):
            pending = async_call_later(hass, SETTLE, check)

    stop = async_track_state_change_event(hass, climates, changed)

    @callback
    def unsubscribe() -> None:
        stop()
        if pending is not None:
            pending()

    return unsubscribe
