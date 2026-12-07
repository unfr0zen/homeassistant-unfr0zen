"""One entry per unit: its connections in its data, every connection's entities
on the unit's one device.

An entry is migrated to keep its connections in its data, the first's
unfr0zen device the unit's. Entries found to be the same unit, by the serial
each reports, become the one with the best connection: the others'
connections join it and their entities move to it, onto its device, keeping
their ids. Only the emptied entries and their unfr0zen devices go.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import CONF_BASE, CONF_TRANSPORT, DOMAIN, MATTER, NESTLOCAL, Z2M, ZHA
from .device import thermostat_device
from .link import CONF_CONNECTIONS, CONF_KEY, CONF_PREFIX, Link, connection_key, links, stored

_LOGGER = logging.getLogger(__name__)

VERSION = 3

# The connections in the order they are preferred: nestlocal's own MQTT
# carries every setting and the fastest theme transfers, then Matter over
# Wi-Fi, then Zigbee.
PREFERENCE = (NESTLOCAL, MATTER, Z2M, ZHA)


def rank(connection: Mapping[str, Any]) -> int:
    return PREFERENCE.index(connection[CONF_TRANSPORT])


def connections(entry: ConfigEntry) -> list[Mapping[str, Any]]:
    """The entry's connections, best first."""
    found = [sub.data for sub in entry.subentries.values()] if entry.version == 2 else stored(entry)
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


def keyed(connection: Mapping[str, Any], key: str, prefix: str) -> dict[str, Any]:
    """A connection with the entry it was, which keys its theme job, and the
    prefix of its entities' unique ids."""
    return {**connection, CONF_KEY: key, CONF_PREFIX: prefix}


def _unit_device(hass: HomeAssistant, entry: ConfigEntry) -> dr.DeviceEntry | None:
    first = stored(entry)[0]
    key = first.get(CONF_KEY) or connection_key(first)
    return dr.async_get(hass).async_get_device_by_identifier((DOMAIN, key), entry.entry_id)


@callback
def _gather(hass: HomeAssistant, source: ConfigEntry, target: ConfigEntry, unit: dr.DeviceEntry | None) -> None:
    """Moves `source`'s entities and devices to `target`, out of any subentry.
    A connection's own unfr0zen device other than `unit` hands its entities to
    `unit` and goes, emptied; other devices, such as a boiler, move as they are.

    Entities first: a device leaving an entry or subentry takes with it the
    entities still there."""
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    keys = {connection.get(CONF_KEY) or connection_key(connection) for connection in connections(source)}
    folded = {
        device.id
        for device in dr.async_entries_for_config_entry(devices, source.entry_id)
        if any(domain == DOMAIN and key in keys for domain, key in device.identifiers)
        and (unit is None or device.id != unit.id)
    }
    for entity in er.async_entries_for_config_entry(entities, source.entry_id):
        changes: dict[str, Any] = {"config_entry_id": target.entry_id, "config_subentry_id": None}
        if unit is not None and entity.device_id in folded:
            changes["device_id"] = unit.id
        entities.async_update_entity(entity.entity_id, **changes)
    for device in dr.async_entries_for_config_entry(devices, source.entry_id):
        if unit is not None and device.id in folded:
            if not er.async_entries_for_device(entities, device.id, include_disabled_entities=True):
                devices.async_remove_device(device.id)
        else:
            devices.async_update_device(device.id, new_config_entry_id=target.entry_id, new_config_subentry_id=None)


@callback
def migrate(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Keeps the entry's connections in its data: one it was made for, or the
    subentries of version 2, their entities onto the best one's device."""
    if entry.version == VERSION:
        return
    if entry.version == 1:
        connection = keyed(entry.data, entry.entry_id, entry.unique_id or entry.entry_id)
        hass.config_entries.async_update_entry(entry, data={CONF_CONNECTIONS: [connection]}, version=VERSION)
        return
    subs = sorted(entry.subentries.values(), key=lambda sub: rank(sub.data))
    found = [
        keyed(
            sub.data, sub.data.get(CONF_KEY) or sub.subentry_id, sub.data.get(CONF_PREFIX) or connection_key(sub.data)
        )
        for sub in subs
    ]
    hass.config_entries.async_update_entry(entry, data={CONF_CONNECTIONS: found}, version=VERSION)
    _gather(hass, entry, entry, _unit_device(hass, entry))
    for sub in subs:
        hass.config_entries.async_remove_subentry(entry, sub.subentry_id)


async def async_merge(hass: HomeAssistant) -> None:
    """Migrates every entry, and makes entries of the same unit one: the one
    with the best connection takes the others' connections and entities."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        migrate(hass, entry)
    groups: dict[str, list[ConfigEntry]] = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        if serial := entry_serial(hass, entry):
            groups.setdefault(serial, []).append(entry)
    for serial, group in groups.items():
        group.sort(key=lambda e: (rank(stored(e)[0]), e.created_at))
        keeper, others = group[0], group[1:]
        unit = _unit_device(hass, keeper)
        for other in others:
            _LOGGER.info("%s: %s is the same unit; moving its connections to %s", serial, other.title, keeper.title)
            if other.state is ConfigEntryState.LOADED:
                await hass.config_entries.async_unload(other.entry_id)
            known = {connection_key(c) for c in stored(keeper)}
            joining = [c for c in stored(other) if connection_key(c) not in known]
            hass.config_entries.async_update_entry(
                keeper, data={CONF_CONNECTIONS: [*stored(keeper), *sorted(joining, key=rank)]}
            )
            _gather(hass, other, keeper, unit)
            # Emptied: nothing of it is left to delete, its theme jobs moved too.
            hass.config_entries.async_update_entry(other, data={CONF_CONNECTIONS: []})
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
