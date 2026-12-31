"""Display, maintenance band and temperature rounding settings advertised by the thermostat."""

import asyncio
from collections.abc import Callable
import json
import logging
import re
from typing import Any

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, EntityCategory
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from .const import CONF_BASE, CONF_DEVICE, CONF_IEEE, CONF_NAME, CONF_TRANSPORT, MATTER, NESTLOCAL, Z2M, ZHA
from .device import thermostat_device
from .link import entity_prefix, link
from .zha_backend import ZhaBackend

# ZHA identifies these standard Analog Output and Binary Output clusters by endpoint.
ZHA_OUTPUTS = {
    "screen_timeout": (40, 13),
    "screen_always_on": (41, 16),
    "screen_brightness": (42, 13),
    "screen_brightness_auto": (43, 16),
    "heat_band": (60, 13),
    "heat_band_auto": (61, 16),
    "cool_band": (62, 13),
    "cool_band_auto": (63, 16),
    "stock_temperature_rounding": (64, 16),
}
DOMAINS = {
    "theme": "select",
    "remote_status": "select",
    "external_temperature": "select",
    "screen_always_on": "switch",
    "screen_brightness": "number",
    "screen_brightness_auto": "switch",
    "screen_timeout": "number",
    "heat_band": "number",
    "heat_band_auto": "switch",
    "cool_band": "number",
    "cool_band_auto": "switch",
    "stock_temperature_rounding": "switch",
}
# What a remote is told of the thermostat it follows: follow.py's to send, no controls.
TOLD = ("remote_status", "external_temperature")
# The maintenance bands: how far the room may drift from the setpoint, °C.
BANDS = ("heat_band", "cool_band")
# The names ZHA and Matter give these controls; others are their key's words.
LABELS = {
    "theme": "home screen theme",
    "heat_band": "heating band",
    "heat_band_auto": "heating band auto",
    "cool_band": "cooling band",
    "cool_band_auto": "cooling band auto",
}
# Matter has no writable number: nestlocal offers these as presets in a
# Mode Select, labelled "30 s", "2 min", "40%", "0.4 °C" or "1 °F", or "Custom" for
# any other value. A band's select also has Auto, its auto switch on Matter.
MATTER_PRESETS = ("screen_timeout", "screen_brightness", *BANDS)
MATTER_AUTO = {"heat_band_auto": "heat_band", "cool_band_auto": "cool_band"}
PRESET = re.compile(r"(\d+(?:\.\d+)?) ?(s|min|%|°C|°F)")
# The band a side takes off Auto on Matter while none is known: nestlocal's own default.
DEFAULT_BAND = 0.39
# How long until a unit that did not answer over ZHA is asked again, seconds.
ZHA_RETRY = 300


def preset_value(label: str) -> float | None:
    """A preset's seconds, percentage or °C (a band in °F to the hundredth of a °C); None for Auto or Custom."""
    match = PRESET.fullmatch(label.strip())
    if not match:
        return None
    if match[2] == "°F":
        return round(float(match[1]) / 1.8, 2)
    return float(match[1]) * (60 if match[2] == "min" else 1)


class DisplaySettings(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, logging.getLogger(__name__), name="Thermostat display", config_entry=entry)
        self.data = {}
        self.entry = entry
        self.transport = link(entry)[CONF_TRANSPORT]
        self.online = True
        self.sources: dict[str, str] = {}
        self._reported: dict[str, Any] = {}
        self._theme_inventory: dict[str, Any] = {}
        self._theme_error: str | None = None
        # The preset each band's Matter select last showed, for leaving Auto.
        self._last_band: dict[str, float] = {}
        # On ZHA, whose remote status is an attribute no entity has.
        self._zha: ZhaBackend | None = None

    def _source_domain(self, key: str) -> str:
        if self.transport == MATTER and (key in MATTER_PRESETS or key in MATTER_AUTO):
            return "select"
        return DOMAINS[key]

    def _label(self, key: str) -> str:
        """The name of the transport's control for `key`."""
        if self.transport == MATTER:
            key = MATTER_AUTO.get(key, key)
        return LABELS.get(key, key.replace("_", " "))

    async def async_start(self) -> None:
        if self.transport in (NESTLOCAL, Z2M):
            base = link(self.entry)[CONF_BASE]
            direct = self.transport == NESTLOCAL
            self.topic = base if direct else f"{base}/{link(self.entry)[CONF_NAME]}"
            state = f"{base}/state" if direct else self.topic
            self.entry.async_on_unload(await mqtt.async_subscribe(self.hass, state, self._received))
            self.entry.async_on_unload(
                await mqtt.async_subscribe(self.hass, f"{self.topic}/availability", self._availability)
            )
            return
        if self.transport == ZHA:
            self.entry.async_create_background_task(self.hass, self._find_zha_remote(), "ZHA remote status")
        self._watch_entities()

    async def _find_zha_remote(self) -> None:
        """A remote thermostat has the attribute; any other refuses it."""
        backend = ZhaBackend(self.hass, link(self.entry)[CONF_IEEE])
        while True:
            try:
                status = await backend.async_read_remote_status()
                break
            except Exception as err:
                # Asleep, or ZHA not ready.
                self.logger.debug("%s: remote status: %r", self.entry.title, err)
            await asyncio.sleep(ZHA_RETRY)
        if status is not None:
            self._zha = backend
            self._update_display(self._reported | {"remote_status": status})

    @callback
    def _received(self, msg: mqtt.ReceiveMessage) -> None:
        if not msg.payload:
            self._reported = {}
            self._update_display({})
            return
        try:
            payload = json.loads(msg.payload)
        except ValueError, TypeError:
            return
        if not isinstance(payload, dict):
            return
        values = {key: payload[key] for key in DOMAINS if key in payload}
        if "themes" in payload:
            catalog = payload["themes"]
            values["themes"] = (
                [item["label"] for item in catalog if isinstance(item, dict) and isinstance(item.get("label"), str)]
                if isinstance(catalog, list)
                else []
            )
        if self.transport == Z2M:
            values = self._reported | values
        self._reported = values
        self._update_display(values)

    @callback
    def update_theme_inventory(self, inventory: dict, error: str | None = None) -> None:
        """Inventory is authoritative for a capable thermostat, even without state."""
        self._theme_inventory = inventory
        self._theme_error = error
        if not self._update_display(self._reported):
            self.async_update_listeners()

    @callback
    def _update_display(self, values: dict) -> bool:
        if self._theme_inventory:
            themes = self._theme_inventory["themes"]
            active = self._theme_inventory["active"]
            values = values | {
                "theme": next((theme["label"] for theme in themes if theme["id"] == active), active),
                "themes": [theme["label"] for theme in themes],
            }
        elif self._theme_error and "theme" not in values:
            # A discovered deployment capability whose controller cannot
            # write it still needs to expose the actionable error in HA.
            values = values | {"theme": None, "themes": []}
        if values != self.data:
            self.async_set_updated_data(values)
            return True
        return False

    @callback
    def _availability(self, msg: mqtt.ReceiveMessage) -> None:
        state = msg.payload
        if self.transport == Z2M:
            try:
                payload = json.loads(state)
            except TypeError, ValueError:
                payload = None
            if isinstance(payload, dict):
                state = payload.get("state")
        self.online = state == "online"
        self.async_update_listeners()

    def _watch_entities(self) -> None:
        """Follow writable controls on the exact ZHA or Matter device, including renames."""
        unsubscribe: Callable[[], None] | None = None

        @callback
        def read(event: Event | None = None) -> None:
            values = {}
            for key, entity_id in self.sources.items():
                state = self.hass.states.get(entity_id)
                if state is None or state.state == STATE_UNAVAILABLE:
                    continue
                values[key] = state.state
                if self._source_domain(key) != DOMAINS[key]:
                    # A preset's value; a band's auto switch is its select at
                    # Auto, unknown while the select is.
                    if key in MATTER_AUTO:
                        values[key] = None if state.state == STATE_UNKNOWN else state.state == "Auto"
                    else:
                        values[key] = preset_value(state.state)
                    if key in BANDS and values[key] is not None:
                        self._last_band[key] = values[key]
                if key == "theme":
                    values["themes"] = state.attributes.get("options", [])
            if self._zha is not None:
                values["remote_status"] = self.data.get("remote_status")
            self._reported = values
            self._update_display(values)

        @callback
        def bind(event: Event | None = None) -> None:
            nonlocal unsubscribe
            source = thermostat_device(self.hass, link(self.entry))
            entities = er.async_entries_for_device(er.async_get(self.hass), source.id) if source else ()
            sources = {}
            for entity in entities:
                if entity.disabled or entity.platform != self.transport:
                    continue
                for key in DOMAINS:
                    if entity.domain != self._source_domain(key):
                        continue
                    label = self._label(key)
                    name = (entity.original_name or "").casefold()
                    matches = name == label or name.endswith(f"({label})")
                    if self.transport == ZHA and key in ZHA_OUTPUTS:
                        ep, cluster = ZHA_OUTPUTS[key]
                        matches = matches or entity.unique_id == f"{link(self.entry)[CONF_IEEE]}-{ep}-{cluster}"
                    if matches:
                        sources[key] = entity.entity_id
            if sources == self.sources:
                return
            if unsubscribe:
                unsubscribe()
            self.sources = sources
            # A Matter band's select is the source of its auto switch too.
            unsubscribe = async_track_state_change_event(self.hass, set(sources.values()), read) if sources else None
            read()

        self.entry.async_on_unload(lambda: unsubscribe() if unsubscribe else None)
        self.entry.async_on_unload(self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, bind))
        self.entry.async_on_unload(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, bind))
        bind()

    async def async_external_temperature(self, celsius: float) -> None:
        """Gives a remote the room temperature of the thermostat it follows."""
        if not self.online:
            raise HomeAssistantError("The thermostat is offline")
        if self.transport in (NESTLOCAL, Z2M):
            direct = self.transport == NESTLOCAL
            if direct and "external_temperature" not in self.data:
                raise HomeAssistantError("No external temperature on this unit")
            topic = f"{self.topic}/set/external_temperature" if direct else f"{self.topic}/set"
            payload = str(celsius) if direct else json.dumps({"external_temperature": celsius})
            await mqtt.async_publish(self.hass, topic, payload, qos=1 if direct else 0, retain=False)
        elif self._zha is not None:
            await self._zha.async_external_temperature(celsius)
        else:
            entity_id = self.sources["external_temperature"]
            options = self.hass.states.get(entity_id).attributes["options"]
            nearest = min(
                (o for o in options if preset_value(o) is not None), key=lambda o: abs(preset_value(o) - celsius)
            )
            await self.hass.services.async_call(
                "select", "select_option", {"entity_id": entity_id, "option": nearest}, blocking=True
            )

    async def async_eco_limit(self, side: str, celsius: float) -> None:
        """Sets the Eco temperature to "heat" or to "cool" to."""
        if not self.online:
            raise HomeAssistantError("The thermostat is offline")
        if self.transport == NESTLOCAL:
            topic = f"{self.topic}/set/away_temperature_{'low' if side == 'heat' else 'high'}"
            await mqtt.async_publish(self.hass, topic, str(celsius), qos=1, retain=False)
        elif self.transport == Z2M:
            payload = json.dumps({f"unoccupied_{side}ing_setpoint": celsius})
            await mqtt.async_publish(self.hass, f"{self.topic}/set", payload, retain=False)
        elif self.transport == ZHA:
            await ZhaBackend(self.hass, link(self.entry)[CONF_IEEE]).async_eco_limit(side, celsius)
        else:
            from .matter_backend import MatterBackend

            await MatterBackend(self.hass, link(self.entry)[CONF_DEVICE]).async_eco_limit(side, celsius)

    async def async_write(self, key: str, value: str | float | bool, context: Context | None) -> None:
        if not self.online or key not in self.data:
            raise HomeAssistantError("Display setting unavailable")
        if self.transport in (NESTLOCAL, Z2M):
            if isinstance(value, bool):
                value = "ON" if value else "OFF"
            if self.transport == NESTLOCAL:
                await mqtt.async_publish(self.hass, f"{self.topic}/set/{key}", str(value), qos=1, retain=False)
            else:
                await mqtt.async_publish(self.hass, f"{self.topic}/set", json.dumps({key: value}), retain=False)
            return
        if self._zha is not None and key == "remote_status":
            await self._zha.async_remote_status(str(value))
            return
        target = {"entity_id": self.sources[key]}
        domain = self._source_domain(key)
        if key in MATTER_AUTO and domain != DOMAINS[key]:
            if not value and self.data[key] is False:
                # Off Auto already, at a preset or Custom: that band stays.
                return
            # Auto, or off it the preset nearest the band last shown.
            value = "Auto" if value else self._last_band.get(MATTER_AUTO[key], DEFAULT_BAND)
        if domain != DOMAINS[key] and value != "Auto":
            # The preset nearest the value asked for; never Custom.
            state = self.hass.states.get(self.sources[key])
            presets = {
                preset_value(option): option
                for option in (state.attributes.get("options", []) if state else [])
                if preset_value(option) is not None
            }
            if not presets:
                raise HomeAssistantError("Display setting unavailable")
            value = presets[min(presets, key=lambda preset: abs(preset - float(value)))]
        if domain == "switch":
            service = "turn_on" if value else "turn_off"
        elif domain == "number":
            service = "set_value"
            # ZHA keeps an output's limits in single precision, 0.83 a hair
            # over its 0.8299999833: a value at a limit goes as the limit.
            state = self.hass.states.get(self.sources[key])
            for limit in ("min", "max"):
                bound = state.attributes.get(limit) if state else None
                if isinstance(bound, int | float) and abs(value - bound) < 1e-6:
                    value = bound
            target["value"] = value
        else:
            service = "select_option"
            target["option"] = value
        await self.hass.services.async_call(domain, service, target, blocking=True, context=context)


class DisplayEntity(CoordinatorEntity[DisplaySettings]):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        super().__init__(entry.runtime_data.display)
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entity_prefix(entry)}-{key}"
        self.device_entry = entry.runtime_data.device

    @property
    def available(self) -> bool:
        return self.coordinator.online and self.key in self.coordinator.data


def add_display_entities(
    entry: ConfigEntry, add: AddConfigEntryEntitiesCallback, domain: str, entity: type[DisplayEntity]
) -> None:
    """Create each control once its transport reports support."""
    display = entry.runtime_data.display
    added: set[str] = set()

    @callback
    def discover() -> None:
        keys = [k for k in display.data if DOMAINS.get(k) == domain and k not in added and k not in TOLD]
        if keys:
            added.update(keys)
            add([entity(entry, key) for key in keys])

    entry.async_on_unload(display.async_add_listener(discover))
    discover()
