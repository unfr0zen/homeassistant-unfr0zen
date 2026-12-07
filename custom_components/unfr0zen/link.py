"""One connection of an entry: an entry holds every way Home Assistant reaches its
unit, each a subentry with its own device and entities, and runs them all.

A Link stands in for the entry a connection was before entries held several:
its `data` is the connection, its `entry_id` keys its device and saved theme
job, its `unique_id` prefixes its entities' unique ids, and its `runtime_data`
is what setup made for it. Anything else is the entry's.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from functools import partial
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant

from .const import CONF_BASE, CONF_DEVICE, CONF_IEEE, CONF_TRANSPORT, DOMAIN, MATTER, NESTLOCAL

SUBENTRY_TYPE = "connection"
# The entry a migrated connection was, which keys its device and theme job,
# and that entry's unique id, which prefixes its entities' unique ids.
CONF_KEY = "device_key"
CONF_PREFIX = "entity_prefix"


def connection_key(connection: Mapping[str, Any]) -> str:
    """What tells one connection from another, and the prefix of its entities'
    unique ids: as entries for one connection were keyed."""
    transport = connection[CONF_TRANSPORT]
    if transport == NESTLOCAL:
        return f"{NESTLOCAL}:{connection[CONF_BASE]}"
    if transport == MATTER:
        return f"{MATTER}:{connection[CONF_DEVICE]}"
    return f"{transport}:{connection[CONF_IEEE]}"


class Link:
    """One connection of `config_entry`, as `subentry` holds it."""

    def __init__(self, config_entry: ConfigEntry, subentry: ConfigSubentry) -> None:
        self.config_entry = config_entry
        self.subentry_id = subentry.subentry_id
        self.data: Mapping[str, Any] = subentry.data
        self.entry_id: str = subentry.data.get(CONF_KEY) or subentry.subentry_id
        self.unique_id: str = subentry.data.get(CONF_PREFIX) or connection_key(subentry.data)
        self.runtime_data: Any = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self.config_entry, name)

    def __repr__(self) -> str:
        return f"<Link {self.unique_id} of {self.config_entry.entry_id}>"


def links(entry: ConfigEntry) -> list[Link]:
    """The entry's connections, as setup made them or new."""
    made = getattr(entry, "runtime_data", None)
    if isinstance(made, dict):
        return list(made.values())
    return [Link(entry, sub) for sub in entry.subentries.values() if sub.subentry_type == SUBENTRY_TYPE]


def loaded_links(hass: HomeAssistant) -> list[Link]:
    """Every set-up connection of every loaded entry."""
    return [item for entry in hass.config_entries.async_loaded_entries(DOMAIN) for item in links(entry)]


def link(entry: Any) -> Mapping[str, Any]:
    """A connection's data."""
    return entry.data


def entity_prefix(entry: Any) -> str:
    """The prefix of a connection's entities' unique ids."""
    return entry.unique_id or entry.entry_id


def per_link(
    setup: Callable[[HomeAssistant, Any, Callable[..., None]], Awaitable[None]],
) -> Callable[[HomeAssistant, ConfigEntry, Callable[..., None]], Awaitable[None]]:
    """A platform's setup run for each connection of the entry, its entities
    added to the connection's subentry."""

    async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: Callable[..., None]) -> None:
        for item in links(entry):
            await setup(hass, item, partial(add, config_subentry_id=item.subentry_id))

    return async_setup_entry
