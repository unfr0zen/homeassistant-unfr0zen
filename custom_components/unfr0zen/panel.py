"""The sidebar panel: every thermostat, with each connection it is reached over."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import voluptuous as vol

from .const import CONF_TRANSPORT, DOMAIN, FRONTEND_URL, MATTER, NESTLOCAL, Z2M, ZHA
from .device import thermostat_device
from .link import entity_prefix, link
from .merge import connection_key, connections, source_climate

PANEL_PATH = DOMAIN
PANEL_URL = f"{FRONTEND_URL}/unfr0zen-panel.js"
PANEL_ELEMENT = "unfr0zen-panel"
SIDEBAR_ICON = "unfr0zen:snowflake"

PROTOCOL = {NESTLOCAL: "mqtt", MATTER: "matter", Z2M: "zigbee", ZHA: "zigbee"}

# Each entry's own entities, by the suffix of their unique ids.
SUFFIXES = {
    "heating": ("calendar", ""),
    "hot_water": ("calendar", "-hot_water"),
    "themes": ("select", "-theme"),
    "lock": ("lock", "-temperature_lock"),
    "update": ("update", "-firmware_update"),
}


@callback
def async_register_panel(hass: HomeAssistant, version: str) -> None:
    """Adds the panel to the sidebar, for every user."""
    from homeassistant.components import frontend

    frontend.async_register_built_in_panel(
        hass,
        component_name="custom",
        sidebar_title="unfr0zen",
        sidebar_icon=SIDEBAR_ICON,
        frontend_url_path=PANEL_PATH,
        config={
            "_panel_custom": {
                "name": PANEL_ELEMENT,
                "module_url": f"{PANEL_URL}?v={version}",
                "embed_iframe": False,
                "trust_external": False,
            }
        },
        require_admin=False,
        update=True,
    )


@callback
def _unit(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    entities = er.async_get(hass)
    prefix = entity_prefix(entry)
    found = {
        key: entities.async_get_entity_id(domain, DOMAIN, prefix + suffix) for key, (domain, suffix) in SUFFIXES.items()
    }
    active = connection_key(link(entry)) if entry.state is ConfigEntryState.LOADED else None
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    area = ar.async_get(hass).async_get_area(device.area_id) if device and device.area_id else None
    routes = []
    for connection in connections(entry):
        source = thermostat_device(hass, connection)
        routes.append(
            {
                "transport": connection[CONF_TRANSPORT],
                "protocol": PROTOCOL[connection[CONF_TRANSPORT]],
                "active": connection_key(connection) == active,
                # The device page of the integration the unit is reached through.
                "device_id": source.id if source else None,
                # Whether it reaches the unit: its source device's climate entity.
                "climate": source_climate(hass, connection),
            }
        )
    found["climate"] = next((route["climate"] for route in routes if route["active"]), None)
    return {
        "key": entry.unique_id or entry.entry_id,
        "entry_id": entry.entry_id,
        # The unfr0zen device, which the panel renames.
        "device_id": device.id if device else None,
        "name": (device.name_by_user or device.name) if device else entry.title,
        "area": area.name if area else None,
        "serial": device.serial_number if device else None,
        "firmware": device.sw_version if device else None,
        "entities": {key: value for key, value in found.items() if value},
        "connections": routes,
    }


@callback
def thermostats(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every unit: an entry each, with its connections best first."""
    units = [_unit(hass, entry) for entry in hass.config_entries.async_entries(DOMAIN) if not entry.disabled_by]
    return sorted(units, key=lambda unit: (unit["name"].casefold(), unit["key"]))


@callback
def register_panel_api(hass: HomeAssistant) -> None:
    @websocket_api.websocket_command({vol.Required("type"): "unfr0zen/thermostats"})
    @callback
    def handle(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        connection.send_result(msg["id"], {"thermostats": thermostats(hass)})

    websocket_api.async_register_command(hass, handle)
