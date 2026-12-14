// Replay a week of readings for the panel without waiting for Recorder to fill.
async (host) => {
  const hass = document.querySelector("home-assistant").hass;
  const [example] = (await hass.callWS({ type: "unfr0zen/thermostats" })).thermostats;
  const states = { ...hass.states };
  const history = {};
  const entities = { ...hass.entities };
  function reading(device_id, key, name, device_class, value, unit, domain = unit ? "sensor" : "binary_sensor") {
    const entity_id = domain + "." + key;
    entities[entity_id] = { entity_id, name, device_id, unique_id: "preview_opentherm_" + key };
    states[entity_id] = { entity_id, state: String(value), attributes: { device_class, unit_of_measurement: unit } };
  }
  reading("sensor", "bedside", "Temperature", "temperature", 19.3, "°C");
  reading("sensor", "charge", "Battery", "battery", 85, "%");
  reading("sensor", "rssi", "Signal", "signal_strength", -54, "dBm");
  reading("sensor", "last", "Last seen", "timestamp", new Date(Date.now() - 125000).toISOString(), null, "sensor");
  reading("window", "desk", "Temperature", "temperature", 20.7, "°C");
  reading("window", "cell", "Battery", "battery", 64, "%");
  reading("window", "signal", "Signal", "signal_strength", -72, "dBm");
  reading("window", "seen", "Last seen", "timestamp", new Date(Date.now() - 242000).toISOString(), null, "sensor");
  reading("grid", "electricity", "Import price", null, 0.18, "USD/kWh");
  reading("boiler", "outdoor_temperature", "Outdoor temperature", "temperature", 6.1, "°C");
  reading("climate.room_0", "schedule_enabled", "Schedule", null, "on", null, "switch");
  reading("climate.room_0", "preconditioning_enabled", "Early-On", null, "on", null, "switch");
  reading("climate.room_0", "hold", "Timed hold", null, "off", null, "switch");
  reading("climate.room_0", "paired_sensor", "Temperature sensor", null, "Backplate", null, "select");
  states["select.paired_sensor"].attributes.options = ["Bedside [18B4300000000001]", "Desk [18B4300000000002]", "Backplate"];
  reading("climate.room_0", "fan_running", "Fan", "running", "off");
  reading("climate.room_0", "away_temperature_low", "Eco heat temperature", "temperature", 17, "°C", "number");
  for (let i = -1440; i <= 0; i++) {
    const lu = Date.now() / 1000 + i * 600;
    const h = (i / 6 + 258) % 24;
    for (const [id, value] of [
      ["sensor.bedside", 19.3 + Math.sin(i / 19) + 0.2 * Math.sin(i / 3)],
      ["sensor.desk", 20.7 + 1.5 * Math.sin(i / 22) + 0.25 * Math.sin(i / 5)],
      ["sensor.electricity", h < 6 ? 0.11 : h >= 14 && h < 17 ? 0.26 : 0.18],
      ["sensor.outdoor_temperature", 6.1 + 2.8 * Math.sin(i / 23)],
      ["binary_sensor.fan_running", h >= 6 && h < 9 || h >= 15 && h < 17 ? "on" : "off"],
    ]) {
      (history[id] ??= []).push({ lu, s: typeof value === "number" ? value.toFixed(2) : value });
    }
  }
  reading("boiler", "flow_temperature", "Flow temperature", "temperature", 51.4, "°C");
  reading("boiler", "return_temperature", "Return temperature", "temperature", 39.1, "°C");
  reading("boiler", "requested_flow_temperature", "Requested flow temperature", "temperature", 52, "°C");
  reading("boiler", "hot_water_temperature", "Hot water temperature", "temperature", 44.5, "°C");
  reading("boiler", "live_supply_limit", "Maximum supply temperature", "temperature", 55, "°C", "number");
  reading("boiler", "modulation", "Relative modulation", null, 34, "%");
  reading("boiler", "pressure", "Water pressure", "pressure", 1.4, "bar");
  reading("boiler", "flame", "Burner active", "running", "on");
  reading("boiler", "heating", "Central heating active", "running", "on");
  reading("boiler", "hot_water", "Hot water active", "running", "off");
  let flow = 29, back = 25;
  for (let i = 0; i <= 180; i++) {
    const lu = Date.now() / 1000 - (180 - i) * 120;
    const flame = i % 70 >= 19 && i % 70 < 56;
    const request = i < 70 ? 47 : i < 140 ? 43 : 52;
    flow += ((flame ? request : 26) - flow) * (flame ? 0.22 : 0.08) + 0.23 * Math.sin(i);
    back += (flow - (flame ? 12 : 3) - back) * 0.15;
    for (const [id, value] of [
      ["sensor.flow_temperature", flow], ["sensor.return_temperature", back],
      ["sensor.modulation", flame ? Math.round(34 + 56 * Math.exp(-(i % 70 - 19) / 5)) : 0],
      ["sensor.requested_flow_temperature", request], ["binary_sensor.flame", flame ? "on" : "off"],
    ]) {
      (history[id] ??= []).push({ lu, s: String(value) });
    }
  }
  const rooms = [
    ["Bedroom", "Upstairs", 19, 46, "heat"],
    ["Hallway", "Ground floor", 20, 43, "heat"],
    ["Kitchen", "Ground floor", 22, 52, "cool"],
    ["Living room", "Ground floor", 21.5, 48, "heat"],
    ["Office", "Upstairs", 20.5, 39, "heat"],
  ];
  const thermostats = rooms.map(([name, area, goal, humidity, mode], i) => {
    const climate = "climate.room_" + i;
    const rows = [];
    let temp = goal - 0.3;
    for (let n = -1296; n <= 144; n++) {
      const hour = (n / 6 + 186) % 24;
      const away = (hour >= 9 && hour < 15 + i / 2) || hour < 6 || hour >= 22;
      const target = goal + (away ? (mode === "cool" ? 2 : -2) : 0);
      const desired = target + 0.35 * Math.sin(n * 0.32 + i * 3) + 0.15 * Math.cos(n * 0.9);
      temp += (desired - temp) * (i === 4 ? 0.08 : 0.18);
      const active = mode === "heat" ? temp < target - 0.2 : temp > target + 0.2;
      rows.push({
        lu: Date.now() / 1000 - (144 - n) * 600, s: mode,
        a: {
          current_temperature: Math.round(temp * 10) / 10, temperature: target, current_humidity: Math.round(humidity + 3 * Math.sin(n / 19) + Math.cos(n / 3)),
          hvac_action: active ? (mode === "heat" ? "heating" : "cooling") : "idle",
          hvac_modes: ["heat", "cool", "off"], min_temp: 9, max_temp: 32, supported_features: 401, preset_modes: ["none", "eco"], preset_mode: "none",
        },
      });
    }
    history[climate] = rows;
    states[climate] = { entity_id: climate, state: mode, attributes: rows.at(-1).a };
    const connection = example.connections[0];
    return { ...example, key: climate, name, area, firmware: "0.5.5", connections: [{
      ...connection, device_id: climate, entities: { ...connection.entities, climate },
      boiler_device_id: i === 1 ? "boiler" : null,
      sensors: i === 0 ? [{ device_id: "sensor", name: "Bedside" }, { device_id: "window", name: "Desk" }] : [],
    }] };
  });
  const preview = document.createElement("unfr0zen-panel");
  preview.hass = {
    ...hass, states, entities, config: { ...hass.config, components: [...hass.config.components, "history"] },
    devices: { ...hass.devices, boiler: { model: "OpenTherm" }, sensor: {}, window: {} },
    callWS: async (msg) => {
      if (msg.type === "frontend/get_user_data") return { value: { price: "sensor.electricity" } };
      if (msg.type === "frontend/set_user_data") return;
      if (msg.type === "unfr0zen/thermostats") return { thermostats };
      if (msg.type === "config/entity_registry/get_entries") return Object.fromEntries(msg.entity_ids.map((id) => [id, entities[id]]));
      if (msg.type === "history/history_during_period") return history;
      return hass.callWS(msg);
    },
  };
  host.replaceWith(preview);
}
