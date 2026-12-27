"""The thermostat's home screen themes, its time zone, and the thermostat it
follows or shares a schedule with."""

import asyncio
import datetime as dt
import logging
import zoneinfo

from homeassistant.components.climate import DOMAIN as CLIMATE
from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE, EntityCategory, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import (
    async_track_state_added_domain,
    async_track_state_removed_domain,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from . import ScheduleConfigEntry
from .const import CONF_TRANSPORT, DOMAIN, NESTLOCAL
from .display import DisplayEntity, add_display_entities
from .errors import error
from .follow import Follow, ShareSchedule, async_send_status, units
from .link import entity_prefix, link, links, loaded_links, per_link
from .merge import source_climate

_LOGGER = logging.getLogger(__name__)

# The time zone option that follows Home Assistant's own.
FOLLOW = "home_assistant"
# The option for no other thermostat.
NOBODY = "none"
# How often the zone goes out again, for a connection that was away.
RESEND = dt.timedelta(hours=6)


async def _setup_connection(
    hass: HomeAssistant, entry: ScheduleConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    add_display_entities(entry, async_add_entities, "select", ThemeSelect)
    if entry.primary:
        # The tz database's names, read from disk.
        zones = await hass.async_add_executor_job(zoneinfo.available_timezones)
        async_add_entities([TimeZoneSelect(entry, sorted(zones)), ShareScheduleSelect(entry)])
    else:
        # A connection that was a unit's only one, before its entry merged into this one, had them.
        registry = er.async_get(hass)
        for key in ("time_zone", "share_schedule"):
            if old := registry.async_get_entity_id(Platform.SELECT, DOMAIN, f"{entity_prefix(entry)}-{key}"):
                registry.async_remove(old)
    _add_follow(entry, async_add_entities)


def _add_follow(entry: ScheduleConfigEntry, add: AddConfigEntryEntitiesCallback) -> None:
    """One follow select per unit, once a connection finds it is a remote."""
    display = entry.runtime_data.display

    @callback
    def discover() -> None:
        found = links(entry.config_entry)
        if "remote_status" not in display.data or any(getattr(item, "follows", False) for item in found):
            return
        entry.follows = True
        add([FollowSelect(next((item for item in found if item.primary and item.runtime_data), entry))])

    entry.async_on_unload(display.async_add_listener(discover))
    discover()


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


@callback
def _selects(hass: HomeAssistant) -> dict[tuple[str, str], ThermostatSelect]:
    """The selects of another thermostat, by their unit's entry and their key."""
    return hass.data.setdefault(f"{DOMAIN}_thermostat_selects", {})


@callback
def _picked(hass: HomeAssistant, unit: str) -> str | None:
    """The thermostat a unit is kept in step with: the one it follows, else the one whose schedule it shares."""
    found = _selects(hass)
    picks = (found[key].current_option for key in ((unit, "follow"), (unit, "share_schedule")) if key in found)
    return next((pick for pick in picks if pick != NOBODY), None)


class ThermostatSelect(SelectEntity, RestoreEntity):
    """Another thermostat, by its climate entity, kept in step with the unit while picked."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_current_option = NOBODY

    def __init__(self, entry: ScheduleConfigEntry) -> None:
        self.entry = entry
        self._attr_unique_id = f"{entity_prefix(entry)}-{self._attr_translation_key}"
        self.device_entry = entry.runtime_data.device
        self._pair: Follow | ShareSchedule | None = None

    def _offered(self) -> list[str]:
        raise NotImplementedError

    def _make(self, other: str) -> Follow | ShareSchedule:
        raise NotImplementedError

    def _own(self) -> set[str | None]:
        return {source_climate(self.hass, item.data) for item in links(self.entry.config_entry)}

    def _loops(self, other: str) -> bool:
        """Whether `other` is kept in step with this unit, itself or through
        others: neither would ever settle."""
        return self._loop(other, units(self.hass))

    def _loop(self, other: str, known: dict[str | None, ConfigEntry]) -> bool:
        unit, seen = known.get(other), set()
        while unit is not None and unit.entry_id not in seen:
            if unit.entry_id == self.entry.config_entry.entry_id:
                return True
            seen.add(unit.entry_id)
            pick = _picked(self.hass, unit.entry_id)
            unit = known.get(pick) if pick else None
        return False

    @property
    def options(self) -> list[str]:
        # One picked stays while its integration has yet to load.
        known = units(self.hass)
        offered = {e for e in self._offered() if not self._loop(e, known)}
        return [NOBODY, *sorted((offered | {self._attr_current_option}) - {NOBODY})]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state.startswith(f"{CLIMATE}."):
            self._attr_current_option = last.state

        @callback
        def renamed(event: Event) -> None:
            if event.data.get("old_entity_id") == self._attr_current_option:
                self._attr_current_option = event.data["entity_id"]
                self._restart()
                self.async_write_ha_state()

        @callback
        def offer(_: object = None) -> None:
            self.async_write_ha_state()

        key = (self.entry.config_entry.entry_id, self._attr_translation_key)
        _selects(self.hass)[key] = self
        self.async_on_remove(lambda: _selects(self.hass).pop(key, None))
        self.async_on_remove(async_track_state_added_domain(self.hass, CLIMATE, offer))
        self.async_on_remove(async_track_state_removed_domain(self.hass, CLIMATE, offer))
        self.async_on_remove(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, renamed))
        self.async_on_remove(async_at_started(self.hass, self._restart))
        self.async_on_remove(self._stop)

    @callback
    def _stop(self) -> None:
        if self._pair is not None:
            self._pair.stop()
            self._pair = None

    @callback
    def _restart(self, _: object = None) -> None:
        self._stop()
        if self._attr_current_option != NOBODY and self.available and not self._loops(self._attr_current_option):
            self._pair = self._make(self._attr_current_option)
            self._pair.start()

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = option
        self._restart()
        for select in _selects(self.hass).values():
            select.async_write_ha_state()


def _displayed(item: ScheduleConfigEntry) -> list[ScheduleConfigEntry]:
    """The connections of an item's unit with display settings."""
    return [other for other in links(item.config_entry) if other.runtime_data and other.runtime_data.display]


class FollowSelect(ThermostatSelect):
    """The thermostat a remote stands in for: any climate entity. An unfr0zen
    one shares its schedule too."""

    _attr_translation_key = "follow"

    def __init__(self, entry: ScheduleConfigEntry) -> None:
        super().__init__(entry)
        self._schedule: ShareSchedule | None = None

    def _offered(self) -> list[str]:
        # Another remote has no equipment to show, and could follow this one.
        remotes = {
            source_climate(self.hass, item.data)
            for item in loaded_links(self.hass)
            if any("remote_status" in other.runtime_data.display.data for other in _displayed(item))
        }
        return [e for e in self.hass.states.async_entity_ids(CLIMATE) if e not in self._own() | remotes]

    def _make(self, other: str) -> Follow:
        return Follow(self.hass, self.entry, other)

    @callback
    def _stop(self) -> None:
        super()._stop()
        if self._schedule is not None:
            self._schedule.stop()
            self._schedule = None

    @callback
    def _restart(self, _: object = None) -> None:
        super()._restart()
        if self._pair is not None:
            self._schedule = ShareSchedule(self.hass, self.entry, self._attr_current_option, clear=True)
            self._schedule.start()
        # The schedule is the followed one's.
        share = _selects(self.hass).get((self.entry.config_entry.entry_id, "share_schedule"))
        if share is not None:
            if self._attr_current_option != NOBODY:
                share._attr_current_option = NOBODY
            share._restart()
            share.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        await super().async_select_option(option)
        if option == NOBODY:
            await async_send_status(self.hass, self.entry, "none")


class ShareScheduleSelect(ThermostatSelect):
    """Another unfr0zen unit with the same heating schedule, edited on either.
    Not on a remote that follows a thermostat, whose schedule it has."""

    _attr_translation_key = "share_schedule"

    @property
    def available(self) -> bool:
        follow = _selects(self.hass).get((self.entry.config_entry.entry_id, "follow"))
        return follow is None or follow.current_option == NOBODY

    def _offered(self) -> list[str]:
        own = self._own()
        found = {source_climate(self.hass, item.data) for item in loaded_links(self.hass)}
        return [e for e in found if e is not None and e not in own]

    def _make(self, other: str) -> ShareSchedule:
        return ShareSchedule(self.hass, self.entry, other)


async_setup_entry = per_link(_setup_connection)
