"""One entry per unit: entries of the same unit become one, each connection a
subentry that keeps its device and entities.

An entry made for one connection becomes an entry with that connection as its
subentry, its device and entities moved there. Entries found to be the same
unit, by the serial each reports, become the one with the best connection:
the others' connections, devices and entities move to it, and nothing is
deleted. Which connection is preferred is only a choice of which one to show.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import CONF_BASE, CONF_TRANSPORT, DOMAIN, MATTER, NESTLOCAL, Z2M, ZHA
from .device import CONNECTION, thermostat_device
from .link import CONF_KEY, CONF_PREFIX, SUBENTRY_TYPE, Link, connection_key, links

_LOGGER = logging.getLogger(__name__)

# The connections in the order they are preferred: nestlocal's own MQTT
# carries every setting and the fastest theme transfers, then Matter over
# Wi-Fi, then Zigbee.
PREFERENCE = (NESTLOCAL, MATTER, Z2M, ZHA)


def rank(connection: Mapping[str, Any]) -> int:
    return PREFERENCE.index(connection[CONF_TRANSPORT])


def subentry(connection: Mapping[str, Any], key: str | None = None, prefix: str | None = None) -> ConfigSubentry:
    """A connection as a subentry; `key` and `prefix`, the entry it was and its
    unique id, key its device and its entities."""
    data = {name: value for name, value in connection.items() if name not in (CONF_KEY, CONF_PREFIX)}
    if key:
        data[CONF_KEY] = key
    if prefix:
        data[CONF_PREFIX] = prefix
    return ConfigSubentry(
        data=data,  # type: ignore[arg-type]
        subentry_type=SUBENTRY_TYPE,
        title=CONNECTION[connection[CONF_TRANSPORT]],
        unique_id=connection_key(connection),
    )


def connections(entry: ConfigEntry) -> list[Mapping[str, Any]]:
    """The entry's connections, best first: its subentries', or the one it was made for."""
    if entry.version == 1:
        return [entry.data]
    found = [sub.data for sub in entry.subentries.values() if sub.subentry_type == SUBENTRY_TYPE]
    return sorted(found, key=rank)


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
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        if any(domain == DOMAIN for domain, _ in device.identifiers) and device.serial_number:
            return device.serial_number.upper()
    return None


@callback
def _move(hass: HomeAssistant, source: ConfigEntry, target: ConfigEntry, subentry_id: str) -> None:
    """Moves the entities and devices of `source` to `target`'s subentry.

    Entities first: a device leaving an entry or subentry takes with it the
    entities still there."""
    entities = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(entities, source.entry_id):
        entities.async_update_entity(entity.entity_id, config_entry_id=target.entry_id, config_subentry_id=subentry_id)
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, source.entry_id):
        devices.async_update_device(device.id, new_config_entry_id=target.entry_id, new_config_subentry_id=subentry_id)


@callback
def migrate(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """An entry for one connection becomes one with it as its subentry."""
    if entry.version != 1:
        return
    connection = dict(entry.data)
    sub = subentry(connection, entry.entry_id, entry.unique_id or entry.entry_id)
    # Its unique id stays until the merge keys the entry by its serial: two
    # entries of one unit would otherwise share it.
    hass.config_entries.async_update_entry(entry, data={}, version=2)
    hass.config_entries.async_add_subentry(entry, sub)
    _move(hass, entry, entry, sub.subentry_id)


async def async_merge(hass: HomeAssistant) -> None:
    """Makes every entry one with subentries, and entries of the same unit one:
    the one with the best connection takes the others' connections, devices
    and entities, and the emptied entries go."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        migrate(hass, entry)
    groups: dict[str, list[ConfigEntry]] = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        if serial := entry_serial(hass, entry):
            groups.setdefault(serial, []).append(entry)
    for serial, group in groups.items():
        group.sort(key=lambda e: (min((rank(c) for c in connections(e)), default=99), e.created_at))
        keeper, others = group[0], group[1:]
        for other in others:
            _LOGGER.info("%s: %s is the same unit; moving its connections to %s", serial, other.title, keeper.title)
            if other.state is ConfigEntryState.LOADED:
                await hass.config_entries.async_unload(other.entry_id)
            for sub in list(other.subentries.values()):
                if any(s.unique_id == sub.unique_id for s in keeper.subentries.values()):
                    continue
                moved = subentry(
                    sub.data,
                    sub.data.get(CONF_KEY) or sub.subentry_id,
                    sub.data.get(CONF_PREFIX) or connection_key(sub.data),
                )
                hass.config_entries.async_add_subentry(keeper, moved)
                _move(hass, other, keeper, moved.subentry_id)
                hass.config_entries.async_remove_subentry(other, sub.subentry_id)
            # Emptied: nothing of it is left to delete.
            await hass.config_entries.async_remove(other.entry_id)
        if keeper.unique_id != serial:
            hass.config_entries.async_update_entry(keeper, unique_id=serial)
        if others and keeper.state is ConfigEntryState.LOADED:
            hass.config_entries.async_schedule_reload(keeper.entry_id)


def source_climate(hass: HomeAssistant, connection: Mapping[str, Any]) -> str | None:
    """The climate entity of the device a connection reaches the unit through."""
    # The calendar platform imports the integration, which imports this.
    from .calendar import _related

    source = thermostat_device(hass, connection)
    return _related(hass, source)["climate"] if source else None


@callback
def reachable(hass: HomeAssistant, connection: Mapping[str, Any]) -> bool:
    """Whether a connection reaches the unit now: its source climate entity is available."""
    climate = source_climate(hass, connection)
    state = hass.states.get(climate) if climate else None
    return state is not None and state.state not in ("unavailable", "unknown")


@callback
def preferred(hass: HomeAssistant, entry: ConfigEntry) -> Link | None:
    """The best connection that reaches the unit now; the best when none does."""
    found = sorted(links(entry), key=lambda item: rank(item.data))
    return next((item for item in found if reachable(hass, item.data)), found[0] if found else None)
