# unfr0zen reference

[Get started](../README.md#get-started) · [Dashboard cards](cards.md) · [Controls and schedules](#controls-and-schedules) ·
[Analytics](#analytics) · [Calendars](#using-the-calendars) · [Themes](#home-screen-themes) · [Development](#development)

## Setup

| Transport | Home Assistant needs |
|-|-|
| MQTT | the MQTT integration |
| Zigbee2MQTT | the MQTT integration, unfr0zen's converter |
| ZHA | ZHA |
| Matter (Wi-Fi or Thread) | the Matter integration |

Each carries both the heating and the hot water schedule.

Go to **Settings → Devices & services → Add integration → unfr0zen**, and pick how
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

Open **Status** to see the thermostat’s area, serial number (when available), firmware and connections. The thermostat’s unfr0zen device links to its transport device. Its device page shows the reported firmware version, a **Wake screen** button, and read-only unfr0zen update status. Display settings appear when the thermostat exposes them. Direct MQTT supports the installed home screen themes, always-on, brightness, automatic brightness, and timeout. Zigbee supports the four screen settings. Compatible firmware also advertises its installed themes over Zigbee and Matter. Firmware that supports it adds a **Stock temperature rounding** switch over every transport. Firmware that supports them adds the heating and cooling bands, how far the room may drift from the setpoint before heating or cooling runs again (0.17–0.83 °C), each with a switch for the thermostat’s own band, over every transport; over Matter a band picks its nearest preset. A band is in °C; to see it in °F (0.3–1.5 °F), pick °F as its unit in the entity’s settings. A **Time zone** select sets the thermostat’s time zone, which it no longer gets from Nest’s servers: **Home Assistant’s**, the default, follows Home Assistant’s own; or pick a zone. It is sent over each of the thermostat’s connections when picked, when Home Assistant starts or changes its time zone, and every 6 hours; over MQTT any unfr0zen firmware takes it, over Zigbee and Matter firmware that supports it. The calendars show the thermostat’s schedule in its zone. The panel’s Status tab offers it under Settings, **Automatic** being Home Assistant’s. A thermostat set up as a [remote](https://unfr0zen.com/integrations/#remote) adds a **Follow thermostat** select, also under the panel’s Settings: the two keep the same mode, targets, preset and fan, changed on either, and the remote shows the followed thermostat’s room temperature and whether it is heating or cooling. Its schedule is replaced by the followed thermostat’s if that one is an unfr0zen unit, and cleared otherwise. A **Share schedule with** select keeps one heating schedule on two unfr0zen thermostats, edited on either; picking one replaces this thermostat’s schedule with the other’s. Device controls work independently of the calendars.

## Controls and schedules

In **Thermostats**, tap a target to open Home Assistant's climate dialog or **Controls** to manage the
temperature, schedule and PIN lock. **Status** also shows the thermostat's connections and paired sensors, and its
**Settings**: screen brightness or **Automatic**, timeout and always-on, and each maintenance band, **Automatic** or a
preset in Home Assistant's temperature unit, the 4th generation thermostat's own: 0.2, 0.3, 0.4, 0.5 or 0.8 °C,
or 0.3, 0.5, 0.7, 1 or 1.5 °F, and **Stock temperature rounding**: on, the default, the room and backplate temperatures
are rounded as the thermostat's screen shows them (0.5 °C or 1 °F); off, they are as measured. Each appears once the
thermostat reports it.

In **Schedules**, pick a thermostat to see its active heating, cooling or heat/cool week. Hot water appears
below it when available. Click a day to edit or copy it. Drag a block to move it or drag its edges to
resize it. Select **Save** to send the changes.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/thermostat-dark.png">
    <img src="images/thermostat-light.png" alt="Thermostat controls and settings with today's schedule, connections and paired sensors" width="440">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/week-dark.png">
    <img src="images/week-light.png" alt="Weekly planner with draggable setpoints" width="440">
  </picture>
</p>

## Analytics

Analytics opens on the last seven calendar days including today. **Month** covers 30 days, subject to Recorder
retention. The calendar also offers the last 6 or 24 hours. **Measurements** exports the visible range as CSV,
with timestamps in UTC for History and local hours for Daily rhythm.

Select **Diagnostics → History sources** in Analytics or **Electricity price** in Status. **Automatic** reads the import-price
entity configured in Home Assistant Energy when the grid connections agree. For the outdoor temperature it reads
the boiler's outdoor sensor when there is one OpenTherm source with a reading, else the weather entity when Home
Assistant has only one. Choose a specific sensor, a weather entity for the outdoor temperature, or **Off** for
either plot. Home Assistant saves these choices per user.

**Heating by price** and **Cooling by price** show the share of each mode's runtime at cheap, normal
and expensive prices. The panel uses the hourly forecast recorded at the time, or up to seven days of
preceding prices. Without a forecast it needs at least 12 hourly readings and a price level change must
last 15 minutes. The lowest and highest thirds define cheap and expensive. Recurring peak and off-peak
rates also qualify when a short peak falls outside those thirds.

Only runtime with a known price level counts. A flat forecast counts as normal. A flat rate without
a forecast stays visible in History without a breakdown. Zooming changes the time counted and preserves each interval's price level.
These figures do not estimate costs or change thermostat targets.

**Daily rhythm** shows heating and cooling minutes in each hour. A dot means the measured fan ran during the hour.
The **On target** view uses a tolerance of 0.5 °C (0.9 °F) around the setpoint or range. Select the date range to
filter the history and heatmap together. Dates follow Home Assistant’s time zone. Scrolling inside the heatmap loads previous weeks
until Recorder returns no more climate history.

**Smart status** reports measured temperature changes. Coverage is the percentage of time with both temperature
and a heating, cooling or idle state. Rates are median changes per hour across cycles of at least ten minutes.
An unknown or unavailable state ends a cycle, as does a gap of more than an hour between readings.
Connections that record different outages can report different rates for the same thermostat.
Residual heating is the peak rise in the first 30 minutes of idle time after heating stops.
A dash means there is insufficient data for that metric.

On each unfr0zen device, **Sensors** lists **Heating rate**, **Cooling rate** and **Idle drift** in degrees
per hour, plus **Rise after heating** in degrees. Each sensor has its own history and can trigger automations.
A measurement shows **Unknown** until a qualifying cycle occurs. All four show **Unavailable** without usable history.

Home Assistant reads the last six hours of the linked climate entity's Recorder history at startup and every
five minutes, even with the panel closed. Coverage appears in the panel. Changing the Analytics date range
only affects the panel.

**Boiler** shows live OpenTherm readings alongside the selected period. Drag across the chart to zoom.
ΔT is flow temperature minus return temperature. Duty cycle is the share of recorded time the burner was on.
Only observed off-to-on transitions count as starts. Average burn length uses complete cycles within the
visible range. Average modulation is weighted by time while the burner was on. Gaps in the relevant readings
are excluded.

**Sensors** charts Bluetooth temperature readings and shows each sensor’s battery, signal and last contact.

## Using the calendars

Suspended schedules remain editable: calendar changes update the saved week without resuming it, including the selected
named week over Matter. Schedule enablement and hold controls belong to the protocol integrations, not this extension.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/calendar-dark.png">
    <img src="images/calendar-light.png" alt="The Nest's heating schedule in Home Assistant's calendar" width="640">
  </picture>
</p>

### Heating, cooling and heat-cool

The Nest keeps a schedule for each of its modes and runs the one for the mode it is in. The heating schedule calendar
and the [heating card](cards.md#heating-and-cooling) both edit the active schedule.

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

The [themes card](cards.md#home-screen-themes) controls the thermostat’s home screen.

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

With Docker running and Compose installed, regenerate the light and dark screenshots with one command.

```sh
uv run --script scripts/screenshots.py
```

The script downloads Chromium on first use and starts a temporary Home Assistant instance with this checkout.
It loads a thermostat over MQTT and replays sample readings for five rooms in the panel. It writes the PNGs
to `docs/images/` once every view has been captured.
