# Dashboard cards

After [setting up unfr0zen](../README.md#get-started), edit a dashboard, choose **Add card** and search for
**unfr0zen**. Select a card and the matching entity on your thermostat. To use YAML, replace the example
entity ID with yours. All four cards accept an optional `name` for the title.

| Card in Home Assistant | Entity to select |
| --- | --- |
| [unfr0zen heating](#heating-and-cooling) | Heating schedule calendar, including cooling and heat/cool |
| [unfr0zen hot water](#hot-water) | Hot water schedule calendar |
| [unfr0zen temperature lock](#temperature-lock) | Temperature lock |
| [unfr0zen themes](#home-screen-themes) | Home screen theme select |

## Heating and cooling

```yaml
type: custom:unfr0zen-heating-card
entity: calendar.nest_thermostat_heating_schedule
```

The card shows the week and the next change. The top right shows the live target and lights up when the Nest
heats or cools. If the target differs from the schedule, the subtitle shows the scheduled temperature.
If the live target is unavailable, the card uses the scheduled temperature. Set `climate` to override the
automatically detected climate entity.

The same calendar follows the thermostat's mode. Switch the Nest to **Heat**, **Cool** or **Heat·Cool**
and wait for the card to show that mode before editing. Each mode keeps its own week.
In **Heat·Cool**, each change sets both a low and a high temperature.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/heating-card-dark.png">
    <img src="images/heating-card-light.png" alt="Weekly heating schedule with target temperature and next change" width="400">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/cooling-card-dark.png">
    <img src="images/cooling-card-light.png" alt="Weekly cooling schedule with the next cooling target" width="400">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/heat-cool-card-dark.png">
    <img src="images/heat-cool-card-light.png" alt="Weekly heat/cool schedule with low and high temperatures" width="400">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/heat-cool-editor-dark.png">
    <img src="images/heat-cool-editor-light.png" alt="Setting a low and high temperature for each change" width="400">
  </picture>
</p>

## Hot water

```yaml
type: custom:unfr0zen-hot-water-card
entity: calendar.nest_thermostat_hot_water_schedule
```

On thermostats with hot water control, the card shows the week's on periods and the next run.
**Heating now** follows the activity sensor. Tap **On** or **Off** to toggle the schedule switch or linked
water heater. **Boost** offers 30, 60 or 120 minutes over MQTT and Matter. Zigbee2MQTT offers those durations
when the converter supports them. Other setups use the Nest's 30-minute boost.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/hot-water-card-dark.png">
    <img src="images/hot-water-card-light.png" alt="Hot water schedule with boost and on/off controls" width="400">
  </picture>
</p>

The card finds related entities on the calendar's device. You can override them with `switch`, `water_heater`,
`active` (activity sensor) or `boost`. The boost number entity shows the remaining minutes and supports presets.
The card automatically follows a replacement number entity. If you set `boost` yourself, update its entity ID
when you replace a legacy select or switch.

## Edit either schedule

1. Select a day or use the pencil to open today. With a keyboard, focus a day and press Enter or Space.
2. Add, edit or remove a setpoint or hot water period. Hover over a block to see its times in your Home Assistant
   clock format. Drag its middle to move it or an edge to resize it in 15-minute steps. Adjacent setpoints
   share a boundary and keep at least 15 minutes each. Hot water periods cannot overlap.
3. To repeat a day, select **Copy to…** and choose the destination days. Tap a day again to deselect it.
4. Select **Save** to send the changed days together. Closing the editor with unsaved changes asks for confirmation.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/heating-editor-dark.png">
    <img src="images/heating-editor-light.png" alt="Editing a day of the heating schedule" width="400">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/cooling-editor-dark.png">
    <img src="images/cooling-editor-light.png" alt="Editing a day of the cooling schedule" width="400">
  </picture>
</p>

See [calendar limits](reference.md#limits) for temperature ranges and daily limits.

## Temperature lock

```yaml
type: custom:unfr0zen-lock-card
entity: lock.nest_thermostat_mqtt_temperature_lock
```

The temperature lock requires unfr0zen firmware **v0.6.2 or later**. Select **Lock**, choose a PIN, then
set an allowed range or a single temperature. The dial shows the current room temperature. Set `climate`
if the card needs a different source for that reading. In °F the dial moves in whole degrees.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/lock-card-dark.png">
    <img src="images/lock-card-light.png" alt="Thermostat locked between 19° and 22°" width="260">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/lock-pin-dark.png">
    <img src="images/lock-pin-light.png" alt="Choosing a new thermostat PIN" width="260">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/lock-range-dark.png">
    <img src="images/lock-range-light.png" alt="Setting the allowed temperature range" width="260">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/lock-temperature-dark.png">
    <img src="images/lock-temperature-light.png" alt="Locking the thermostat to one temperature" width="260">
  </picture>
</p>

The Nest asks for the PIN to change the locked setpoint. **Unlock** in Home Assistant works without the PIN,
so you can regain access if you forget it. The Nest stores a hash and never reports the PIN.
Matter keeps the PIN set on the Nest or over another connection and uses whole °C for the range.

## Home screen themes

```yaml
type: custom:unfr0zen-themes-card
entity: select.nest_thermostat_mqtt_home_screen_theme
```

Select a theme to activate it on the thermostat. A check marks the active theme. On compatible firmware,
the storefront opens the marketplace. Installing a theme leaves the current one active. Switch to another
theme before deleting the active one.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/themes-card-dark.png">
    <img src="images/themes-card-light.png" alt="Installed themes with their versions, the active one checked, delete buttons and the marketplace button" width="400">
  </picture>
</p>

See [theme installation and updates](reference.md#home-screen-themes) for firmware support, permissions
and interrupted transfers.

## Automations

`unfr0zen.set_schedule` and `unfr0zen.set_hot_water_schedule` replace only the days you specify.
This example replaces Saturday's heating schedule.

```yaml
action: unfr0zen.set_schedule
target:
  entity_id: calendar.nest_thermostat_heating_schedule
data:
  days:
    sat: [{ time: "08:00", temp: 20.5 }, { time: "23:00", temp: 16 }]
```

For heat/cool, supply both `low` and `high`, as in `sat: [{ time: "08:00", low: 20.5, high: 24 }]`.

Use `unfr0zen.lock_temperature` to lock the thermostat. Omit `code` to keep the Nest's PIN or `high` to
lock to a single temperature. Use `lock.unlock` to unlock it.

```yaml
action: unfr0zen.lock_temperature
target:
  entity_id: lock.nest_thermostat_mqtt_temperature_lock
data:
  code: "0421"
  low: 19
  high: 22
```
