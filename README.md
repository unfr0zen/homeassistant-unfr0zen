<div align="center">

<img src="custom_components/unfr0zen/brand/icon@2x.png" alt="unfr0zen" width="128">

# unfr0zen for Home Assistant

**Control your Nest thermostats locally, right from Home Assistant.**

[![Marketplace](https://img.shields.io/badge/Marketplace-custom-41BDF5?logo=homeassistant&logoColor=white)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=unfr0zen&repository=homeassistant-unfr0zen&category=integration)
[![Release](https://badgen.net/github/release/unfr0zen/homeassistant-unfr0zen?icon=github)](https://github.com/unfr0zen/homeassistant-unfr0zen/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.10%2B-18BCF2?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![Validate](https://github.com/unfr0zen/homeassistant-unfr0zen/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/unfr0zen/homeassistant-unfr0zen/actions/workflows/validate.yml)
[![License](https://img.shields.io/github/license/unfr0zen/homeassistant-unfr0zen)](LICENSE)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/willtm)

[Analytics](#analytics) · [Get started](#get-started) · [Dashboard cards](docs/cards.md) · [Reference](docs/reference.md)

</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/thermostats-dark.png">
    <img src="docs/images/thermostats-light.png" alt="Thermostats with live temperatures, humidity, targets and six hours of history" width="940">
  </picture>
</p>

## Analytics

See how closely each thermostat follows its target and when heating, cooling and the fan run.
Compare runtime against electricity prices and outdoor temperature. **Daily rhythm** shows patterns
by hour and day. [Explore history, Smart status and CSV exports](docs/reference.md#analytics).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/analytics-dark.png">
    <img src="docs/images/analytics-light.png" alt="Temperature and target history, heating and cooling time, and daily rhythm" width="940">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/boiler-dark.png">
    <img src="docs/images/boiler-light.png" alt="OpenTherm temperatures, modulation and burner cycles" width="940">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/sensors-dark.png">
    <img src="docs/images/sensors-light.png" alt="Bluetooth sensor history, last contact, battery and signal" width="940">
  </picture>
</p>

## Get started

You'll need Home Assistant **2026.10 or later** and a Nest running
[unfr0zen firmware](https://github.com/unfr0zen/unfr0zen) **v0.5.5 or later**.
Connect it over MQTT, Matter, Zigbee2MQTT or ZHA.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=unfr0zen&repository=homeassistant-unfr0zen&category=integration)
[![Open your Home Assistant instance and start setting up unfr0zen.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=unfr0zen)

1. Install **unfr0zen** from the Marketplace (HACS on 2026.10), then restart Home Assistant.
   For manual installation, copy `custom_components/unfr0zen` into your configuration's `custom_components/` folder.
2. Open **Settings → Devices & services**. Accept a discovered Nest or choose **Add integration → unfr0zen**.
3. Open **unfr0zen** in the sidebar. Each thermostat appears once, even with several connections.

## License

[GPL-3.0-or-later](LICENSE), as unfr0zen.
