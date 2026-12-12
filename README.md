<div align="center">

<img src="custom_components/unfr0zen/brand/icon@2x.png" alt="unfr0zen" width="128">

# unfr0zen for Home Assistant

**Home Assistant cards for looking after a Nest freed by unfr0zen.**

[![Marketplace](https://img.shields.io/badge/Marketplace-custom-41BDF5?logo=homeassistant&logoColor=white)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=unfr0zen&repository=homeassistant-unfr0zen&category=integration)
[![Release](https://badgen.net/github/release/unfr0zen/homeassistant-unfr0zen?icon=github)](https://github.com/unfr0zen/homeassistant-unfr0zen/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.10%2B-18BCF2?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![Validate](https://github.com/unfr0zen/homeassistant-unfr0zen/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/unfr0zen/homeassistant-unfr0zen/actions/workflows/validate.yml)
[![License](https://img.shields.io/github/license/unfr0zen/homeassistant-unfr0zen)](LICENSE)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/willtm)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=unfr0zen&repository=homeassistant-unfr0zen&category=integration)
[![Open your Home Assistant instance and start setting up unfr0zen.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=unfr0zen)

</div>

A set of Home Assistant dashboard cards, and the integration behind them, for managing a Nest Learning Thermostat freed
by [unfr0zen](https://github.com/unfr0zen/unfr0zen): its weekly heating and hot water schedules, its temperature lock,
and its screen and firmware, over whichever way Home Assistant reaches it.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/heating-card-dark.png">
    <img src="docs/images/heating-card-light.png" alt="The heating card: the Nest's week of setpoints" width="400">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/hot-water-card-dark.png">
    <img src="docs/images/hot-water-card-light.png" alt="The hot water card: the week's on periods, boost and on/off" width="400">
  </picture>
</p>

## Features

- **Heating, cooling or heat-cool schedule as a calendar**, whichever the Nest runs. Each setpoint is a weekly
  event, from its time until the next one.
- **Dashboard cards** for the heating and the hot water: the whole week at a glance, edited a day at a time.
- **Edit from Home Assistant.** Create, move or delete events in the calendar panel, a card or an automation; the
  Nest takes the change and the calendar follows what the unit does.
- **Hot water schedule**, on a unit with hot water control (Heat Link), as its own calendar of on periods.
- **Temperature lock**, as a lock entity and a card: lock the Nest with a PIN, keeping its setpoint in a range or at one
  temperature, and unlock it again.
- **Every transport unfr0zen speaks:** MQTT, Zigbee2MQTT, ZHA and Matter. A Nest reached over several is one entry,
  with a device per transport.
- **A sidebar panel** listing every Nest, with its connections, overview, schedules and themes in one place.
- **Found on its own** when the Nest publishes over MQTT.
- **On the Nest's own device**, beside its climate and sensors; nothing in the cloud.
- **In 13 languages**, following the one you use Home Assistant in.

## Requirements

- Home Assistant 2026.10 or later.
- A Nest thermostat running **unfr0zen firmware v0.5.5 or later**. [unfr0zen firmware](https://github.com/unfr0zen/unfr0zen)

Connect the thermostat using one of the following transports.

| Transport | Home Assistant needs |
|-|-|
| MQTT | the MQTT integration |
| Zigbee2MQTT | the MQTT integration, unfr0zen's converter |
| ZHA | ZHA |
| Matter (Wi-Fi or Thread) | the Matter integration |

Each carries both the heating and the hot water schedule.

## Installation

### Marketplace (recommended)

1. Click **Open in Marketplace** above: Home Assistant opens the repository in its Marketplace (**Settings →
   Marketplace**). Or add `https://github.com/unfr0zen/homeassistant-unfr0zen` to the Marketplace's **Custom
   repositories** yourself, as an **Integration**.
2. Download **unfr0zen**, then restart Home Assistant.

On Home Assistant 2026.10, which has no Marketplace, the same button opens HACS, which installs it the same way.

### Manual

Copy `custom_components/unfr0zen` into your configuration's `custom_components/` folder and restart Home Assistant.

## Setup

Click **Add integration** above, or go to **Settings → Devices & services → Add integration → unfr0zen**, and pick how
Home Assistant reaches the Nest. A Nest on MQTT shows up under **Discovered** by itself when it publishes a heating
schedule or a compatible theme inventory. Both capabilities use the same entry; calendars appear when schedules
are available.

Each Nest is one entry, however many transports reach it, with one device per transport under it, named after the Nest
and the transport, such as **Hallway · Matter**. Every transport keeps working with its own entities. Adding the same
Nest over another transport adds it to the Nest's entry; a Zigbee Nest joins once it reports its serial (unfr0zen
firmware with the Zigbee serial). Entries made by earlier versions, one per transport, become one: their devices and
entities move to the Nest's entry keeping their ids, and only the emptied entries go. Renaming the Nest in the sidebar
panel renames the entry and its devices. The panel shows each Nest over its preferred transport: the first that
reaches it in this order, MQTT, Matter, Zigbee2MQTT, ZHA.

Expand the thermostat’s name and connection to see its area, serial number (when available), and unfr0zen entities. The thermostat’s unfr0zen device links to its transport device. Its device page shows the reported firmware version, a **Wake screen** button, and read-only unfr0zen update status. Display settings appear when the thermostat exposes them. Direct MQTT supports the installed home screen themes, always-on, brightness, automatic brightness, and timeout. Zigbee supports the four screen settings. Compatible firmware also advertises its installed themes over Zigbee and Matter. Device controls work independently of the calendars.

## Sidebar panel

**unfr0zen** in the sidebar lists every Nest, with an icon for its mode, lit while it heats or cools, and its room
temperature. For the Nest picked:

- the icons beside its name are its connections, the preferred one highlighted; each opens that connection's device;
  with an OpenTherm boiler, a boiler icon opens the boiler's device;
- the pencil renames it, as its device in Home Assistant (administrators);
- **Overview** shows its area, serial number, firmware and connections, its paired Nest Temperature Sensors with
  their temperatures (each opens its device), Home Assistant's thermostat card and the lock;
- **Heating** and **Hot water** show the schedule cards; **Themes** shows the installed themes beside the marketplace,
  on firmware with themes;
- **Boiler** shows an OpenTherm boiler's status, model and firmware, and its domestic hot water thermostat card where the
  boiler has one.

## Using the calendars

Suspended schedules remain editable: calendar changes update the saved week without resuming it, including the selected
named week over Matter. Schedule enablement and hold controls belong to the protocol integrations, not this extension.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/calendar-dark.png">
    <img src="docs/images/calendar-light.png" alt="The Nest's heating schedule in Home Assistant's calendar" width="640">
  </picture>
</p>

### Heating, cooling and heat-cool

The Nest keeps a schedule for each of its modes and runs the one for the mode it is in. The heating schedule calendar
and the heating card show and change that one:

| Nest mode | Its schedule | In Home Assistant |
|-|-|-|
| Heat | heating setpoints | events titled `20.5 °C`; the card says **Heating** |
| Cool | cooling setpoints | events titled `24 °C`; the card says **Cooling**, in Home Assistant's cooling colour |
| Heat·Cool | a low and a high at each change, the Nest heating below the low and cooling above the high | events titled `19–24 °C`; the card says **Heat/cool**, in Home Assistant's purple, with a low and a high for each change |

To set cooling setpoints, switch the Nest to Cool (on the unit or its climate entity), then edit the schedule; for
heat-cool ones, Heat·Cool. Switch back and each schedule is as you left it: each mode keeps its own. The Nest takes a
few seconds to bring up another mode's schedule: edit once the card's title has changed, as a change saved before then
goes to the schedule it had.

The Nest itself runs its schedule, changing its target at each change's time: Home Assistant only reads and changes the
schedule, and the Nest keeps to it without Home Assistant. A change to the setpoint already in effect applies from its
next time.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/cooling-card-dark.png">
    <img src="docs/images/cooling-card-light.png" alt="The card while the Nest cools: its cooling schedule, titled Cooling" width="400">
  </picture>
</p>

- Each setpoint is an event repeating every week on its day, from its time until the next setpoint, titled with its
  temperature, such as `20.5 °C`, or in heat-cool its low and high, such as `19–24 °C`.
- **Add a change:** a new event that repeats weekly with no end, at the time it should start, titled with the
  temperature (or the low and high). It may repeat on several days; its end is ignored, as the next setpoint ends it.
- **Edit or delete** one occurrence and the whole series changes: the Nest's schedule is the same every week.
- Schedule edits keep the Nest's Auto-Schedule setting. Switch learning off to keep a manually programmed week fixed.

### Hot water

- Each on period is an event repeating every week and may run past midnight. Over Matter, touching periods appear as one event when their combined duration is under 24 hours.
- Add, move or delete periods as for heating; the title is ignored.
- The calendar only exists on a Nest with hot water control, and comes or goes with it.

### Limits

| | Heating, cooling or heat-cool | Hot water |
|-|-|-|
| Per day | 10 setpoints | 6 periods |
| Temperatures | 4.5–35 °C (9–32 °C over Zigbee and Matter), rounded by the thermostat to half °C or whole °F on its display scale; a heat-cool high 1.5 °C or more above its low | — |
| Refused | one-off events, other repeats, all-day events | one-off events, other repeats, all-day events, overlapping periods |

On firmware with named Matter schedules, the calendar edits the active week and preserves the other schedules. A day held solely by a midnight continuation shows that target at 00:00. New temperatures follow the thermostat’s scale (half °C or whole °F).

Matter supports up to 56 distinct heat-cool transitions per week. The same time, low and high on several days count once.

A refused change is reported with the reason and leaves the Nest's schedule as it was.

<details>
<summary><b>How each transport carries the schedule</b></summary>

| Transport | Heating | Hot water |
|-|-|-|
| MQTT | `<prefix>/<serial>/heating_times`, `set/heating_times` | `<prefix>/<serial>/hot_water_times`, `set/hot_water_times` |
| Zigbee2MQTT | the device's `heating_times` (Set/Get Weekly Schedule) | the device's `hot_water_times` |
| ZHA | Thermostat cluster Set/Get Weekly Schedule, one day per request | manufacturer cluster `0xFC01`, one attribute per day |
| Matter | Thermostat cluster `Schedules` (Matter 1.4), written in an atomic write | the same, on the Nest's Water Heater endpoint |

ZHA offers no action that returns a command's answer, so the ZHA backend reaches the Thermostat cluster through ZHA's
internal gateway; a Home Assistant release that changes those internals shows as an error naming the device. The full
protocol is in unfr0zen's [protocol reference](https://unfr0zen.com/protocols/).

</details>

## Home screen themes

Add the **unfr0zen themes** dashboard card and choose the thermostat's home screen theme select entity:

```yaml
type: custom:unfr0zen-themes-card
entity: select.nest_thermostat_mqtt_home_screen_theme
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/themes-card-dark.png">
    <img src="docs/images/themes-card-light.png" alt="Installed themes with their versions, the active one checked, delete buttons and the marketplace button" width="400">
  </picture>
</p>

With compatible firmware over MQTT, Zigbee2MQTT, ZHA or Matter, the card lists the installed themes with the active one checked; tap a theme
to activate it. The storefront button opens the theme marketplace, which loads the published
[theme catalogue](https://unfr0zen.github.io/themes/) from GitHub Pages. Home Assistant
downloads signed packages anonymously from GitHub Container Registry (GHCR) using their content digests rather than
mutable tags. No GitHub account or token configuration is needed. Installation runs in Home Assistant, not the browser.
Home Assistant and the thermostat verify the Ed25519-signed manifest and check the package's size and SHA-256.
Installation does not activate a theme automatically.

- **MQTT:** deployment uses the direct nestlocal topic for that thermostat.
- **Zigbee2MQTT:** use the current unfr0zen converter. Already paired thermostats may need a re-interview after
  updating firmware so Zigbee2MQTT discovers the theme deployment cluster.
- **ZHA:** uses the thermostat's manufacturer-specific theme cluster. Re-interview the device if that cluster
  is absent after updating firmware.
- **Matter:** when one Home Assistant device holds several Matter nodes of the same thermostat, the
  integration uses the one that is reachable.

Radio transfers use smaller chunks and may take longer than MQTT; keep the thermostat and controller connected.

Every theme but Stock can be deleted, including local ones; pick another theme before deleting the active one.
Catalogue themes show their version and can be updated from the marketplace. Each catalogue theme on the
thermostat also has an update entity, such as `update.nest_thermostat_mqtt_paper_theme`, so new releases appear
under **Settings → Updates** with the other updates and install from there. Home Assistant checks the catalogue
shortly after it starts and every six hours; a release is new when its signed package differs from the revision
on the thermostat. Updates install one at a time and do not change the active theme. Installs never
overwrite Stock or a local theme. Previously bundled dials kept locally after a firmware update, including modified
copies, keep their own labels and show as installed in the marketplace when their IDs match catalogue entries;
the marketplace never offers an install or update over them. Deployment operations require
a Home Assistant administrator. Progress appears in the card; after an interrupted install, Retry resumes the
persisted job from the thermostat's acknowledged offset. An HA restart also attempts to resume the job once
the thermostat advertises its inventory. Cancel stops an installation in progress or an interrupted one; resolve it before starting another. Activation and removal
also keep the same job ID when retrying an interrupted command.
The last successfully fetched catalogue is available when the catalogue server cannot be reached.

With older firmware and other transports that expose installed themes, the card lists them for picking,
without the marketplace or delete.

## Dashboard cards

The schedule cards are in the card picker as **unfr0zen heating** and **unfr0zen hot water**:

```yaml
type: custom:unfr0zen-heating-card
entity: calendar.nest_thermostat_heating_schedule
```

```yaml
type: custom:unfr0zen-hot-water-card
entity: calendar.nest_thermostat_hot_water_schedule
```

- **Heating** shows the week's setpoints and the next change. The pill shows the thermostat's target, lit in Home
  Assistant's heating or cooling colour while the Nest heats or cools. If the target differs from the schedule, the subtitle also
  shows the scheduled temperature. With no live target, the pill shows the scheduled temperature. In Cool, the card shows the
  **Cooling** schedule. In Heat·Cool, it shows the **Heat/cool** schedule with a low and a high for each change.
- **Hot water** shows the week's on periods and the next scheduled run. **Heating now** follows the Nest’s activity
  sensor when available. The calendar-clock button shows **On** or **Off** and toggles the schedule switch or the linked
  water heater. Boost runs for 30 minutes, 1 or 2 hours over MQTT and Matter, and over Zigbee2MQTT when the
  converter offers those lengths; otherwise for the Nest's fixed 30 minutes.
- **The pencil** opens the editor on today. Click a day's row or focus it and press Enter or Space to edit that day.
  Add, change or remove setpoints or periods, then save. The Nest takes the changed days in one write. Closing with
  unsaved changes asks first.
- **Copy to…** lets you select destination days using the day tabs. Press a tab again to deselect it, then **Save**
  to send the changed days to the Nest.
- **Hover over a slot** for its times. Times are on Home Assistant's 12- or 24-hour clock, as your profile has it.
- **Drag on the day's bar** to change times, in steps of 15 minutes. An edge changes one time; where two slots meet,
  both follow it. The middle of a slot moves it whole, keeping its length: a hot water period only as far as the free
  time around it, a heating slot as far as its neighbours, which take up the difference, can keep 15 minutes.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/heating-editor-dark.png">
    <img src="docs/images/heating-editor-light.png" alt="Editing a day of the heating schedule" width="400">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/cooling-editor-dark.png">
    <img src="docs/images/cooling-editor-light.png" alt="Editing a day of the cooling schedule" width="400">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/heat-cool-card-dark.png">
    <img src="docs/images/heat-cool-card-light.png" alt="The card while the Nest is in Heat·Cool: lows and highs" width="400">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/heat-cool-editor-dark.png">
    <img src="docs/images/heat-cool-editor-light.png" alt="Editing a day of the heat-cool schedule: a low and a high for each change" width="400">
  </picture>
</p>

The cards find the Nest's climate entity, hot water switch, boost and hot water sensor on its device. Set them yourself
with `climate`, `switch`, `boost`, `active` or `water_heater` if they are elsewhere.
The hot water card prefers the boost number entity, showing its remaining minutes while keeping the 30/60/120-minute
presets. Autodetected cards follow a replacement number entity automatically; an explicit `boost:` YAML override
pointing to an old select or switch may need updating to the new `number` entity. Legacy boost controls remain supported.

Automations can do what the editor does with the `unfr0zen.set_schedule` and `unfr0zen.set_hot_water_schedule` actions,
which replace the days they name:

```yaml
action: unfr0zen.set_schedule
target:
  entity_id: calendar.nest_thermostat_heating_schedule
data:
  days:
    sat: [{ time: "08:00", temp: 20.5 }, { time: "23:00", temp: 16 }]
```

In heat-cool, each setpoint is a `low` and a `high` instead of a `temp`:
`sat: [{ time: "08:00", low: 20.5, high: 24 }]`.

### Temperature lock

A Nest running unfr0zen firmware v0.6.2 or later locks with no Nest account. The integration adds a
`lock.<nest>_temperature_lock` entity, and the lock card shows and changes it:

```yaml
type: custom:unfr0zen-lock-card
entity: lock.nest_thermostat_mqtt_temperature_lock
```

**Lock** asks for the PIN the Nest will take, then the range its setpoint stays in, or one temperature, the dial
showing the room's temperature; changing the setpoint on the Nest then needs that PIN. **Unlock** asks for nothing: over
its transports the Nest only keeps its PIN's hash, which none of them reports, so Home Assistant is the way back from a
forgotten PIN, the Nest's own *Forgot PIN* needing Nest's service. Over Matter, which can't carry a PIN, the Nest keeps
the PIN set on it or over another transport, and its range is in whole °C. In °F the dial steps whole degrees.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/lock-card-dark.png">
    <img src="docs/images/lock-card-light.png" alt="The lock card: the Nest locked between 19° and 22°" width="260">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/lock-pin-dark.png">
    <img src="docs/images/lock-pin-light.png" alt="Locking: the PIN the Nest will take" width="260">
  </picture>
</p>
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/lock-range-dark.png">
    <img src="docs/images/lock-range-light.png" alt="Locking: the range the setpoint stays in" width="260">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/lock-temperature-dark.png">
    <img src="docs/images/lock-temperature-light.png" alt="Locking: one temperature" width="260">
  </picture>
</p>

Automations lock with `unfr0zen.lock_temperature`, which sets the PIN (`code`, left out to keep the Nest's) and the
range (`low`, and `high`, left out for one temperature), then locks; `lock.unlock` unlocks:

```yaml
action: unfr0zen.lock_temperature
target:
  entity_id: lock.nest_thermostat_mqtt_temperature_lock
data:
  code: "0421"
  low: 19
  high: 22
```

## Languages

The integration and its cards are in English, Čeština, Dansk, Deutsch, Español, Français, Italiano, Nederlands, Norsk
bokmål, Polski, Português (Brasil), Svenska and 简体中文, in the language you use Home Assistant in; anything a
translation lacks is in English.

To add one, copy each `en.json` under a new language code, translate its values (keep the keys and the `{placeholders}`),
and add the code to `LANGUAGES` at the top of the cards' script:

- `custom_components/unfr0zen/translations/`: setup, entity names, actions and errors, as Home Assistant reads them.
- `custom_components/unfr0zen/frontend/locales/`: the cards. Day names and numbers come from the browser.

## Development

```sh
uv venv -p python3.14 .venv
uv pip install -p .venv -r requirements_test.txt
.venv/bin/python -m pytest
.venv/bin/ruff format --check . && .venv/bin/ruff check .
node --check custom_components/unfr0zen/frontend/unfr0zen-cards.js
node --test tests/*.test.mjs
```

With Docker running and Compose installed, regenerate all light and dark README screenshots with one command.

```sh
uv run --script scripts/screenshots.py
```

The script downloads Chromium on first use and starts a temporary Home Assistant instance with the integration from
this checkout. It loads an example thermostat over MQTT, captures a fixed week, and writes the PNGs to `docs/images/`
after all views have been captured.

## License

[GPL-3.0-or-later](LICENSE), as unfr0zen.
