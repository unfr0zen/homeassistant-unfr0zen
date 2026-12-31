"""Keeping two thermostats in step.

A remote thermostat (nestlocal's -remote) follows any climate entity: it
shows that one's mode, targets, fan, room temperature and what its equipment
does, and what is set on either is set on both; in Eco, the remote takes the
followed one's temperatures alone. Two unfr0zen thermostats can
share one heating schedule, as a remote and the unfr0zen thermostat it follows
always do.

Whichever side changes leads: the other is made the same, and its own changes
are ignored until it has settled, so an echo or the target a mode change
brings never comes back. The followed thermostat runs real equipment: a remote
sends it only what was set on the remote, and it leads at the start, after
either was unavailable, when the remote is reached another way, and when it is
set itself after it took what the remote sent.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
import datetime as dt
import logging
from typing import Any, NamedTuple

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_FAN_MODE,
    ATTR_FAN_MODES,
    ATTR_HVAC_ACTION,
    ATTR_HVAC_MODE,
    ATTR_HVAC_MODES,
    ATTR_PRESET_MODE,
    ATTR_PRESET_MODES,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    DOMAIN as CLIMATE,
    ClimateEntityFeature,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    ATTR_TEMPERATURE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
    async_track_time_interval,
)
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import DOMAIN
from .link import links, stored
from .merge import lost, preferred, rank, reachable, sending, source_climate
from .schedule import Schedule

_LOGGER = logging.getLogger(__name__)

# How long after the last write a side may still be taking it, seconds.
SETTLE = 8.0
# How long a mode or preset is waited for before the targets are sent.
MODE_WAIT = 5.0
# How long a remote's connection has to take something before the next is tried:
# one that is gone can look available until its own, longer, timeouts are over.
CALL_WAIT = 15.0
# Writes tried until both sides agree.
TRIES = 3
# The remote forgets a status after 15 minutes, a temperature after 30.
RESEND = dt.timedelta(minutes=5)
# Targets this close are the same: each side rounds to its own scale's step.
CLOSE = 0.3
# The Eco temperatures to heat and to cool to that a Nest takes, °C: it
# cools to no less than 76 °F.
ECO_LIMITS = {"heat": (4.5, 21.0), "cool": (24.44, 32.0)}

ACTIONS = {
    "heating": "heating",
    "preheating": "heating",
    "defrosting": "heating",
    "cooling": "cooling",
    "drying": "cooling",
    "fan": "fan",
}


def usable(state: State | None) -> bool:
    return state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)


def remote_status(state: State | None) -> str:
    """What a remote is told of the thermostat it follows: what it has, then what that does."""
    if not usable(state):
        return "none"
    modes = set(state.attributes.get(ATTR_HVAC_MODES) or ())
    # "auto" beside heating or cooling alone is no range: a schedule, to most.
    both = {"heat", "cool"} <= modes or "heat_cool" in modes or ("auto" in modes and not modes & {"heat", "cool"})
    has = "heat_cool" if both else "cool" if "cool" in modes else "heat"
    action = ACTIONS.get(state.attributes.get(ATTR_HVAC_ACTION), "idle")
    if action in ("heating", "cooling") and has not in ("heat_cool", action.removesuffix("ing")):
        action = "idle"
    return f"{has} {action}"


class View(NamedTuple):
    """A climate entity's settings, in words both sides share; None for what it does not have."""

    mode: str
    eco: bool | None
    target: float | None
    low: float | None
    high: float | None
    fan: str | None


def view(state: State) -> View:
    get = state.attributes.get
    # Heating and cooling on their own is "auto" to some integrations.
    mode = "heat_cool" if state.state == "auto" else state.state
    if mode not in ("heat", "cool", "heat_cool"):
        mode = "off"
    fan, preset = get(ATTR_FAN_MODE), get(ATTR_PRESET_MODE)
    return View(
        mode,
        preset == "eco" if preset is not None and "eco" in (get(ATTR_PRESET_MODES) or ()) else None,
        get(ATTR_TEMPERATURE) if mode in ("heat", "cool") else None,
        get(ATTR_TARGET_TEMP_LOW) if mode == "heat_cool" else None,
        get(ATTR_TARGET_TEMP_HIGH) if mode == "heat_cool" else None,
        # A thermostat's fan runs with the equipment ("auto", "off" to some) or all the time.
        None if fan is None else "auto" if fan in ("auto", "off") else "on",
    )


def edits(old: View, new: View) -> set[str]:
    """The services that carry what was set between two views of a climate
    entity; none for a setting it only now reports, or no longer does."""
    names = {name for name in View._fields if getattr(old, name) != getattr(new, name)}
    late = {name for name in names if None in (getattr(old, name), getattr(new, name))}
    names -= late & {"eco", "fan"}
    # Another mode or preset has targets of its own.
    if not names & {"mode", "eco"}:
        names -= late
    services = {"mode": "set_hvac_mode", "eco": "set_preset_mode", "fan": "set_fan_mode"}
    out = {services.get(name, "set_temperature") for name in names}
    return out | {"set_temperature"} if "mode" in names else out


class Call(NamedTuple):
    service: str
    data: dict[str, Any]


def calls(source: State, target: State, close: float) -> list[Call]:
    """What makes `target` as `source` is, in order. A mode or preset `target`
    does not have is left out."""
    wanted, now = view(source), view(target)
    out = []
    presets = target.attributes.get(ATTR_PRESET_MODES) or ()
    if now.eco is not None and bool(wanted.eco) != now.eco and (wanted.eco or "none" in presets):
        out.append(Call("set_preset_mode", {ATTR_PRESET_MODE: "eco" if wanted.eco else "none"}))
    # Eco has temperatures of its own on each: eco_limits.
    if not wanted.eco:
        modes = target.attributes.get(ATTR_HVAC_MODES) or ()
        names = ("heat_cool", "auto") if wanted.mode == "heat_cool" else (wanted.mode,)
        mode = next((name for name in names if name in modes), None)
        if mode is not None and wanted.mode != now.mode:
            out.append(Call("set_hvac_mode", {ATTR_HVAC_MODE: mode}))
        single = wanted.mode in ("heat", "cool")
        features = target.attributes.get(ATTR_SUPPORTED_FEATURES)
        needed = ClimateEntityFeature.TARGET_TEMPERATURE if single else ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
        if mode is not None and (features is None or features & needed):
            pairs = (
                {ATTR_TEMPERATURE: (wanted.target, now.target)}
                if single
                else {ATTR_TARGET_TEMP_LOW: (wanted.low, now.low), ATTR_TARGET_TEMP_HIGH: (wanted.high, now.high)}
            )
            if all(value is not None for value, _ in pairs.values()) and any(
                have is None or abs(value - have) > close for value, have in pairs.values()
            ):
                out.append(Call("set_temperature", {key: value for key, (value, _) in pairs.items()}))
    if wanted.fan is not None and now.fan is not None and wanted.fan != now.fan:
        fans = target.attributes.get(ATTR_FAN_MODES) or ()
        fan = next((name for name in (("auto", "off") if wanted.fan == "auto" else ("on",)) if name in fans), None)
        if fan is not None:
            out.append(Call("set_fan_mode", {ATTR_FAN_MODE: fan}))
    return out


def eco_limits(source: State, target: State, unit: str) -> dict[str, float]:
    """The Eco temperatures to heat and to cool to, °C, that a remote shown as
    `target` is to take from `source`: once in the same mode, those it does not
    have. Its own show in Eco alone; one that then does not is turned off."""
    wanted, now = view(source), view(target)
    if not wanted.eco or now.eco is None or wanted.mode != now.mode:
        return {}
    fields = {"heat": "low", "cool": "high"} if wanted.mode == "heat_cool" else {wanted.mode: "target"}
    out = {}
    for side, field in fields.items():
        value, have = getattr(wanted, field, None), getattr(now, field, None)
        if value is None or (now.eco and have is None):
            continue
        low, high = ECO_LIMITS[side]
        value = min(max(TemperatureConverter.convert(value, unit, UnitOfTemperature.CELSIUS), low), high)
        if not now.eco or abs(TemperatureConverter.convert(have, unit, UnitOfTemperature.CELSIUS) - value) > CLOSE:
            out[side] = round(value, 2)
    return out


class Pair:
    """Two sides kept the same by `_apply`, one leading at a time."""

    def __init__(self, hass: HomeAssistant, name: str) -> None:
        self.hass = hass
        self.name = name
        self._leader: str | None = None
        self._again = asyncio.Event()
        self._task: asyncio.Task | None = None
        # Set before the pass starts: it runs before its task is known, and can lead again itself.
        self._running = False
        self._stopped = False
        # When the side that follows has settled, by the loop's clock.
        self._settled = 0.0
        self._stops: list[Callable[[], None]] = []

    async def _apply(self, leader: str) -> bool:
        """Makes the other side as `leader`; whether there was anything to do."""
        raise NotImplementedError

    def _keep(self) -> bool:
        """After the remote's change failed to be written: whether it is kept
        for later, instead of taking the other's."""
        return False

    @callback
    def lead(self, side: str, *, force: bool = False) -> None:
        """`side` changed: the other follows, unless it is `side` that is following now.

        force: `side` leads even so, and until the other has settled: one that comes
        back may first take what was sent while it was away."""
        if self._stopped or (self._leader not in (None, side) and not force):
            return
        self._leader = side
        if force:
            self._settled = self.hass.loop.time() + SETTLE
        self._again.set()
        if not self._running:
            self._running = True
            self._task = self.hass.async_create_background_task(self._follow(), f"unfr0zen {self.name}")

    async def _follow(self) -> None:
        tries = 0
        try:
            while True:
                self._again.clear()
                failed = False
                try:
                    acted = await self._apply(self._leader)
                except Exception as err:
                    _LOGGER.warning("%s: could not be brought in step: %s", self.name, err)
                    acted = failed = True
                now = self.hass.loop.time()
                if acted:
                    self._settled = now + SETTLE
                if self._settled > now:
                    try:
                        async with asyncio.timeout_at(self._settled):
                            await self._again.wait()
                        tries = 0
                        continue
                    except TimeoutError:
                        tries += acted
                    if tries < TRIES:
                        continue
                if self._leader == "other" or (failed and self._keep()):
                    return
                # As it was asked, or as near as the followed one goes: that is what both have.
                self._leader, tries = "other", 0
        finally:
            self._leader = None
            self._running = False

    @callback
    def stop(self) -> None:
        self._stopped = True
        while self._stops:
            self._stops.pop()()
        if self._task is not None:
            self._task.cancel()


class Follow(Pair):
    """A remote ("own") in step with the climate entity it follows ("other")."""

    def __init__(self, hass: HomeAssistant, entry: Any, other: str) -> None:
        super().__init__(hass, f"{entry.title} following {other}")
        self.entry = entry
        self.other = other
        self._own: str | None = None
        # The services that carry what was set on the remote, and the remote as each time sent.
        self._edits: set[str] = set()
        self._sent: list[State] = []
        self._sends: set[asyncio.Task] = set()
        self._turns = {self.async_send_status: asyncio.Lock(), self.async_send_temperature: asyncio.Lock()}
        self._status: str | None = None
        self._temperature: float | None = None
        self._stop_own: Callable[[], None] | None = None

    @callback
    def start(self) -> None:
        self._stops = [
            async_track_state_change_event(self.hass, self.other, self._other_changed),
            async_track_time_interval(self.hass, self._tick, RESEND),
            lambda: self._stop_own() if self._stop_own else None,
        ]
        self._tick()

    @callback
    def stop(self) -> None:
        super().stop()
        for task in self._sends:
            task.cancel()

    @callback
    def _send(self, send: Callable[[], Awaitable[None]]) -> None:
        """Has `send` run after those before it, with what is current by then."""

        async def in_turn() -> None:
            async with self._turns[send]:
                await send()

        task = self.hass.async_create_background_task(in_turn(), f"unfr0zen {self.name} status")
        self._sends.add(task)
        task.add_done_callback(self._sends.discard)

    @callback
    def _tick(self, _: object = None) -> None:
        self._watch_own()
        self._send(self.async_send_status)
        self._send(self.async_send_temperature)

    @callback
    def _watch_own(self) -> None:
        """The remote's climate entity over the best connection that reaches
        it now. Another one may show what the remote had before."""
        found = preferred(self.hass, self.entry.config_entry)
        own = source_climate(self.hass, found.data) if found else None
        if own == self._own:
            return
        if self._stop_own:
            self._stop_own()
        self._own = own
        self._stop_own = None
        if own:
            stops = (
                async_track_state_change_event(self.hass, own, self._own_changed),
                async_track_state_report_event(self.hass, own, self._own_reported),
            )
            self._stop_own = lambda: [stop() for stop in stops]
            self.lead("other", force=True)

    @callback
    def _other_changed(self, event: Event) -> None:
        if remote_status(event.data["new_state"]) != self._status:
            self._send(self.async_send_status)
        if self._other_temperature() != self._temperature:
            self._send(self.async_send_temperature)
        self._changed("other", event)

    @callback
    def _own_changed(self, event: Event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if not usable(new):
            # Another connection may still reach it.
            self._watch_own()
        elif old is not None and lost(self.hass, new.entity_id, old.last_reported):
            self.lead("other", force=True)
        else:
            self._changed("own", event)

    @callback
    def _own_reported(self, event: Event) -> None:
        """The remote reports the same: it is back when its connection had taken nothing."""
        if lost(self.hass, event.data["entity_id"], event.data["old_last_reported"]):
            self.lead("other", force=True)

    @callback
    def _changed(self, side: str, event: Event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if not usable(new):
            return
        if not usable(old):
            self.lead("other", force=True)
        elif view(old) == view(new):
            return
        elif side == "other":
            if self._leader == "own" and any(not self._todo("own", sent, new) for sent in self._sent):
                # Its answer, maybe to what was set before the last.
                self._again.set()
                return
            # Set itself, once it had taken what the remote sent.
            self.lead("other", force=self._leader == "own" and self._took(old) and not self._took(new))
        elif not (set_here := edits(view(old), view(new))):
            self.lead("other")
        elif self._leader != "other":
            self._edits |= set_here
            self.lead("own")

    def _todo(self, leader: str, source: State, target: State) -> list[Call]:
        """What there is to send the one that follows; from the remote, only what was set on it."""
        fahrenheit = self.hass.config.units.temperature_unit == UnitOfTemperature.FAHRENHEIT
        todo = calls(source, target, CLOSE * 1.8 if fahrenheit else CLOSE)
        if leader == "other":
            return todo
        kept = {call.service for call in todo} - self._edits
        # A target belongs to the mode and preset it was set in.
        if kept & {"set_hvac_mode", "set_preset_mode"}:
            kept.add("set_temperature")
        return [call for call in todo if call.service not in kept]

    def _took(self, other: State) -> bool:
        """Whether the followed thermostat, as `other`, has what was set on the remote."""
        own = self.hass.states.get(self._own) if self._own else None
        return usable(own) and not self._todo("own", own, other)

    async def async_send_status(self) -> None:
        status = remote_status(self.hass.states.get(self.other))
        self._status = status
        await async_send_status(self.hass, self.entry, status)
        self._watch_own()

    @callback
    def _other_temperature(self) -> float | None:
        """The followed thermostat's room temperature, °C."""
        state = self.hass.states.get(self.other)
        value = state.attributes.get(ATTR_CURRENT_TEMPERATURE) if usable(state) else None
        if value is None:
            return None
        unit = self.hass.config.units.temperature_unit
        return round(TemperatureConverter.convert(value, unit, UnitOfTemperature.CELSIUS), 2)

    async def async_send_temperature(self) -> None:
        self._temperature = self._other_temperature()
        if self._temperature is not None:
            await async_send_temperature(self.hass, self.entry, self._temperature)
            self._watch_own()

    async def _apply(self, leader: str) -> bool:
        self._watch_own()
        if self._leader != leader:
            return True
        if leader == "other":
            self._edits.clear()
            self._sent.clear()
        names = {"own": self._own, "other": self.other}
        target_id = names["other" if leader == "own" else "own"]
        source = self.hass.states.get(names[leader]) if names[leader] else None
        target = self.hass.states.get(target_id) if target_id else None
        if not usable(source) or not usable(target):
            return False
        todo = self._todo(leader, source, target)
        limits = {}
        if leader == "own":
            if todo:
                self._sent.append(source)
        else:
            limits = eco_limits(source, target, self.hass.config.units.temperature_unit)
        for side, celsius in limits.items():
            await async_send_eco_limit(self.hass, self.entry, side, celsius)
            if self._leader != leader:
                return True
        for call in todo:
            _LOGGER.debug("%s: %s %s", self.name, call, target_id)
            try:
                async with sending(self.hass, target_id, CALL_WAIT) if leader == "other" else nullcontext():
                    await self.hass.services.async_call(
                        CLIMATE, call.service, {ATTR_ENTITY_ID: target_id, **call.data}, blocking=True
                    )
            except Exception:
                if leader == "own":
                    raise
                self._watch_own()
                if self._own == target_id:
                    raise
                return True
            field = {"set_hvac_mode": "mode", "set_preset_mode": "eco"}.get(call.service)
            if field and not await self._taken(target_id, field, getattr(view(source), field)):
                return True
            if self._leader != leader:
                return True
        return bool(todo or limits)

    async def _taken(self, entity_id: str, field: str, value: Any) -> bool:
        """Waits for a mode or preset, whether it came: a target sent before it would be the old one's."""
        taken = asyncio.Event()

        @callback
        def check(_: object = None) -> None:
            state = self.hass.states.get(entity_id)
            if usable(state) and (getattr(view(state), field) or False) == (value or False):
                taken.set()

        stop = async_track_state_change_event(self.hass, entity_id, check)
        check()
        try:
            async with asyncio.timeout(MODE_WAIT):
                await taken.wait()
        except TimeoutError:
            return False
        finally:
            stop()
        return True


async def _tell(hass: HomeAssistant, entry: Any, what: str, send: Callable[[Any], Awaitable[None]]) -> None:
    """Sends a remote something over its best connection that takes it, those
    that reach it first."""
    found = sorted(links(entry.config_entry), key=lambda item: (not reachable(hass, item.data), rank(item.data)))
    for item in found:
        display = item.runtime_data and item.runtime_data.display
        if display is None or "remote_status" not in display.data:
            continue
        try:
            async with sending(hass, source_climate(hass, item.data), CALL_WAIT):
                await send(display)
            return
        except Exception as err:
            _LOGGER.debug("%s: %s over %s: %r", entry.title, what, item.unique_id, err)


async def async_send_status(hass: HomeAssistant, entry: Any, status: str) -> None:
    await _tell(hass, entry, "status", lambda display: display.async_write("remote_status", status, None))


async def async_send_temperature(hass: HomeAssistant, entry: Any, celsius: float) -> None:
    await _tell(hass, entry, "temperature", lambda display: display.async_external_temperature(celsius))


async def async_send_eco_limit(hass: HomeAssistant, entry: Any, side: str, celsius: float) -> None:
    await _tell(hass, entry, "Eco temperature", lambda display: display.async_eco_limit(side, celsius))


@callback
def units(hass: HomeAssistant) -> dict[str | None, Any]:
    """The entries of the unfr0zen units, loaded, disabled or not, by their climate entities."""
    return {
        source_climate(hass, connection): entry
        for entry in hass.config_entries.async_entries(DOMAIN, include_ignore=False)
        for connection in stored(entry)
    }


@callback
def unit_of(hass: HomeAssistant, climate: str) -> Any:
    """The entry of the unfr0zen unit a climate entity is, if it is one."""
    return units(hass).get(climate)


def _set_days(schedule: Schedule) -> list[Any]:
    """The week without the midnights that only carry on the day before's last
    target, which a Nest adds to its days."""
    if not any(p.minute for day in schedule.days for p in day):
        return list(schedule.days)
    out = []
    for d, day in enumerate(schedule.days):
        last = next(before[-1] for n in range(1, 8) if (before := schedule.days[(d - n) % 7]))
        carried = day and day[0].minute == 0 and (day[0].temp, day[0].high) == (last.temp, last.high)
        out.append(day[1:] if carried else day)
    return out


def different_days(source: Schedule, target: Schedule) -> dict[int, Any]:
    """The days of `source` that `target` has otherwise."""
    wanted, now = _set_days(source), _set_days(target)

    def same(p: Any, q: Any) -> bool:
        return (
            p.minute == q.minute
            and abs(p.temp - q.temp) <= CLOSE
            and (p.high is None) == (q.high is None)
            and (p.high is None or abs(p.high - q.high) <= CLOSE)
        )

    return {
        d: day
        for d, day in enumerate(source.days)
        if len(wanted[d]) != len(now[d]) or not all(map(same, wanted[d], now[d], strict=True))
    }


class ShareSchedule(Pair):
    """One heating schedule on two units, "own" and "other". Each unit has a
    week for heating, cooling and the range of both: the one both show is shared.

    clear: with an `other` that is no unfr0zen unit, whose schedule cannot be
    read, the unit's weeks are emptied as each shows: they would set targets
    the other never had."""

    def __init__(self, hass: HomeAssistant, entry: Any, other: str, *, clear: bool = False) -> None:
        super().__init__(hass, f"{entry.title} sharing its schedule with {other}")
        self.entry = entry
        self.other = other
        self.clear = clear
        # An edit of this unit's week the other has yet to take.
        self._owed = False
        self._watched: dict[str, Any] = {}
        self._unwatch: list[Callable[[], None]] = []
        self._last: dict[str, Schedule] = {}

    @callback
    def start(self) -> None:
        self._stops = [
            async_track_time_interval(self.hass, self._tick, RESEND),
            self._drop,
        ]
        self._tick()

    @callback
    def _drop(self) -> None:
        while self._unwatch:
            self._unwatch.pop()()

    @callback
    def _tick(self, _: object = None) -> None:
        if not self._watch() and self._watched and self._leader is None:
            self.lead("own" if self._owed else "other")

    @callback
    def _watch(self) -> bool:
        """Watches each unit's schedule over the best connection that reaches
        it now; either may be set up, or set up again, after this one. Whether
        that is another one."""
        found, climate = {}, None
        for side, entry in (("own", self.entry.config_entry), ("other", unit_of(self.hass, self.other))):
            best = preferred(self.hass, entry) if entry else None
            if best is not None and best.runtime_data is not None and best.runtime_data.schedule is not None:
                found[side] = best.runtime_data.schedule
                if side == "own":
                    climate = source_climate(self.hass, best.data)
        if found == self._watched:
            return False
        self._drop()
        self._watched = found
        self._owed = False
        for side, coordinator in found.items():
            self._unwatch.append(coordinator.async_add_listener(lambda side=side: self._changed(side)))
            if coordinator.data is not None:
                self._last[side] = coordinator.data
        if climate:
            self._unwatch.append(async_track_state_change_event(self.hass, climate, self._own_back))
        self.lead("other", force=True)
        return True

    @callback
    def _own_back(self, event: Event) -> None:
        if not usable(event.data["old_state"]) and usable(event.data["new_state"]):
            self.lead("other", force=True)

    def _keep(self) -> bool:
        self._owed = True
        return True

    @callback
    def _changed(self, side: str) -> None:
        # Over a connection that is the best no more, it may be what was sent earlier.
        if self._watch():
            return
        new = self._watched[side].data
        old = self._last.get(side)
        if new is None or new == old:
            return
        self._last[side] = new
        # Another week showing is no edit of it.
        if old is None or (old.mode, old.handle) != (new.mode, new.handle):
            self._owed = False
            self.lead("other", force=True)
            return
        if side == "other" and self._leader is None:
            self._owed = False
        own = self._watched.get("own")
        # Edited itself, once it had taken this unit's week.
        edited = side == "other" and self._leader == "own" and own is not None and own.data is not None
        edited = edited and not different_days(own.data, old) and bool(different_days(own.data, new))
        self.lead(side, force=edited)

    async def _apply(self, leader: str) -> bool:
        follower = "other" if leader == "own" else "own"
        if self.clear and unit_of(self.hass, self.other) is None:
            own = self._watched.get("own")
            if own is None or own.data is None or not own.data.writable or not any(own.data.days):
                return False
            await own.async_write(dict.fromkeys(range(7), ()))
            return True
        if len(self._watched) < 2:
            return False
        source, target = self._watched[leader], self._watched[follower]
        if source.data is None or target.data is None:
            return False
        if source.data.mode != target.data.mode or not source.data.writable:
            return False
        days = different_days(source.data, target.data)
        if days:
            _LOGGER.debug("%s: %s days %s", self.name, follower, sorted(days))
            await target.async_write(days)
        elif leader == "own":
            self._owed = False
        return bool(days)
