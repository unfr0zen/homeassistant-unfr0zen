"""The thermostat's installed home screen themes, and its time zone."""

import asyncio
import datetime as dt
import logging
import zoneinfo

from homeassistant.components.select import SelectEntity
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE, EntityCategory
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from . import ScheduleConfigEntry
from .const import CONF_TRANSPORT, NESTLOCAL
from .display import DisplayEntity, add_display_entities
from .errors import error
from .link import entity_prefix, link, links, per_link

_LOGGER = logging.getLogger(__name__)

# The time zone option that follows Home Assistant's own.
FOLLOW = "home_assistant"
# How often the zone goes out again, for a connection that was away.
RESEND = dt.timedelta(hours=6)


async def _setup_connection(
    hass: HomeAssistant, entry: ScheduleConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    add_display_entities(entry, async_add_entities, "select", ThemeSelect)
    if entry.primary:
        # The tz database's names, read from disk.
        zones = await hass.async_add_executor_job(zoneinfo.available_timezones)
        async_add_entities([TimeZoneSelect(entry, sorted(zones))])


class ThemeSelect(DisplayEntity, SelectEntity):
    # Progress changes with every chunk; history needs none of it.
    _unrecorded_attributes = frozenset(
        {"theme_inventory", "theme_progress", "theme_busy", "theme_pending", "theme_can_cancel"}
    )

    @property
    def extra_state_attributes(self):
        manager = self.coordinator.entry.runtime_data.themes
        if manager is None or not manager.inventory:
            result = {"theme_selector": True}
            if manager is not None and manager.error:
                result["theme_progress"] = {
                    "state": "error",
                    "error": str(error(manager.error)),
                    "error_key": manager.error,
                    "error_placeholders": {},
                }
            return result
        return {
            "theme_selector": True,
            "theme_inventory": manager.inventory,
            "theme_progress": manager.progress,
            "theme_busy": manager.busy,
            "theme_pending": manager.pending is not None,
            "theme_can_cancel": manager.pending is not None and not manager.pending.get("op"),
        }

    @property
    def available(self) -> bool:
        manager = self.coordinator.entry.runtime_data.themes
        return super().available and (manager is None or not manager.inventory or manager.online)

    @property
    def options(self) -> list[str]:
        return self.coordinator.data.get("themes", [])

    @property
    def current_option(self) -> str | None:
        return self.coordinator.data.get(self.key)

    async def async_select_option(self, option: str) -> None:
        entry = self.coordinator.entry
        manager = entry.runtime_data.themes
        if manager is not None and manager.inventory and link(entry)[CONF_TRANSPORT] != NESTLOCAL:
            theme = next((item for item in manager.inventory["themes"] if item["label"] == option), None)
            if theme is None:
                raise error("theme_not_installed")
            await manager.action("activate", theme["id"])
            return
        await self.coordinator.async_write(self.key, option, self._context)


class TimeZoneSelect(SelectEntity, RestoreEntity):
    """The unit's time zone, one per unit: Home Assistant's, which it
    follows, or one picked. It goes over each of the unit's connections,
    when picked, when Home Assistant starts or changes its own, and every
    RESEND; the unit keeps it. The unit's calendars place its schedule in
    it."""

    _attr_has_entity_name = True
    _attr_translation_key = "time_zone"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_current_option = FOLLOW

    def __init__(self, entry: ScheduleConfigEntry, zones: list[str]) -> None:
        self.entry = entry
        self._attr_unique_id = f"{entity_prefix(entry)}-time_zone"
        self.device_entry = entry.runtime_data.device
        self._attr_options = [FOLLOW, *zones]
        # One send at a time, each with the zone current when it starts.
        self._sending = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in self.options:
            self._attr_current_option = last.state
        await self._share()

        @callback
        def send(_: object = None) -> None:
            self.hass.async_create_task(self._send_quietly())

        @callback
        def config_updated(event: Event) -> None:
            if self._attr_current_option == FOLLOW and "time_zone" in event.data:
                send()

        self.async_on_remove(async_at_started(self.hass, send))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, config_updated))
        self.async_on_remove(async_track_time_interval(self.hass, send, RESEND))

    def zone(self) -> str:
        """The zone to send."""
        if self._attr_current_option == FOLLOW:
            return self.hass.config.time_zone
        return self._attr_current_option

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = option
        self.async_write_ha_state()
        await self._share()
        await self._send()

    async def _share(self) -> None:
        """Has the unit's calendars place its schedule in its zone: none
        while it follows Home Assistant's, which they use then."""
        zone = None
        if self._attr_current_option != FOLLOW:
            zone = await dt_util.async_get_time_zone(self._attr_current_option)
        for item in links(self.entry.config_entry):
            runtime = item.runtime_data
            for coordinator in (getattr(runtime, "schedule", None), getattr(runtime, "hot_water", None)):
                if coordinator is not None and coordinator.time_zone != zone:
                    coordinator.time_zone = zone
                    coordinator.async_update_listeners()

    async def _send(self) -> None:
        """Sends the zone over every connection set up; fails when none takes it."""
        async with self._sending:
            zone = self.zone()
            failures: list[Exception] = []
            sent = False
            for item in links(self.entry.config_entry):
                runtime = item.runtime_data
                if runtime is None or runtime.schedule is None:
                    continue
                try:
                    await runtime.schedule.backend.async_time_zone(zone)
                    sent = True
                except Exception as err:
                    _LOGGER.debug("%s: time zone %s over %s: %r", self.entry.title, zone, item.unique_id, err)
                    failures.append(err)
        if failures and not sent:
            if isinstance(failures[0], HomeAssistantError):
                raise failures[0]
            raise error("time_zone_failed", zone=zone, error=failures[0])

    async def _send_quietly(self) -> None:
        try:
            await self._send()
        except HomeAssistantError as err:
            _LOGGER.debug("%s: time zone: %s", self.entry.title, err)


async_setup_entry = per_link(_setup_connection)
