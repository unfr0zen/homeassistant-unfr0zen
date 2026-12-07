"""The connection an entry runs on, and the prefix of its entities' unique ids."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry

from .const import CONF_CONNECTIONS, CONF_PREFIX


def link(entry: ConfigEntry) -> Mapping[str, Any]:
    """The connection the entry runs on: the one setup picked, else its first."""
    runtime = getattr(entry, "runtime_data", None)
    if runtime is not None and runtime.link is not None:
        return runtime.link
    # Before setup, its best; an entry not yet migrated is the one connection.
    return (entry.data.get(CONF_CONNECTIONS) or [entry.data])[0]


def entity_prefix(entry: ConfigEntry) -> str:
    """The prefix of the entry's entities' unique ids, kept across merges."""
    return entry.data.get(CONF_PREFIX) or entry.unique_id or entry.entry_id
