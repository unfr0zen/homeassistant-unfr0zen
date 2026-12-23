import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const words = JSON.parse(await readFile(new URL("../custom_components/unfr0zen/frontend/locales/en.json", import.meta.url)));
const elements = new Map();
globalThis.HTMLElement = class {};
globalThis.window = {};
globalThis.document = { documentElement: { lang: "en" } };
globalThis.customElements = { get: (name) => elements.get(name), define: (name, element) => elements.set(name, element) };
globalThis.fetch = async () => ({ ok: true, json: async () => words });
await import("../custom_components/unfr0zen/frontend/unfr0zen-panel.js");
await Promise.all(["cards", "history", "week"].map((name) => import(`../custom_components/unfr0zen/frontend/unfr0zen-${name}.js?v=${name === "cards" ? "" : "&panel=6"}`)));
const Panel = elements.get("unfr0zen-panel");

function panel() {
  const instance = Object.create(Panel.prototype);
  instance._boilerHours = 6;
  instance._asked = new Map();
  instance._hass = {
    config: { components: ["history"], time_zone: "UTC", unit_system: { temperature: "°C" } },
    devices: { boiler: {}, remote: {} },
    states: {
      "climate.nest": {
        state: "heat",
        attributes: { temperature: 20, min_temp: 9, max_temp: 32, target_temp_step: 0.5, supported_features: 411 },
      },
    },
  };
  instance._render = instance._remember = () => {};
  instance._units = [
    { key: "a", connections: [{ entities: { climate: "climate.nest", heating: "calendar.week" } }] },
    { key: "b", connections: [{ entities: { climate: "climate.second" }, boiler_device_id: "boiler",
      sensors: [{ device_id: "remote" }] }] },
  ];
  return instance;
}

test("capability tabs select a compatible unit and keep the selection across views", () => {
  const p = panel();
  p._go("analytics", "a");
  p._go("boiler");
  assert.equal(p._unit.key, "b");
  p._go("sensors");
  assert.equal(p._unit.key, "b");
  p._go("analytics");
  assert.equal(p._unit.key, "b");
  p._go("schedules");
  assert.equal(p._unit.key, "a");
  p._go("thermostats");
  assert.equal(p._unit, undefined);
});

test("one BLE sensor combines live readings across MQTT and Matter by serial", () => {
  const p = panel(), hass = p._hass, unit = p._units[0];
  unit.connections[0].sensors = [{ device_id: "remote", serial: "AB12", name: "Bedside" }];
  unit.connections.push({ entities: {}, sensors: [{ device_id: "matter", serial: "ab12" }] });
  hass.devices.matter = {};
  hass.entities = {};
  function reading(device_id, entity_id, device_class, state) {
    hass.entities[entity_id] = { device_id, entity_id };
    hass.states[entity_id] = { entity_id, state, attributes: { device_class } };
  }
  reading("remote", "sensor.temp", "temperature", "unavailable");
  reading("remote", "sensor.rssi", "signal_strength", "-65");
  reading("remote", "sensor.seen", "timestamp", "2026-11-22T18:00:00Z");
  reading("matter", "sensor.measured", "temperature", "19.1");
  reading("matter", "sensor.battery", "battery", "15");
  const sensors = p._sensorData(unit);
  assert.equal(sensors.length, 1);
  const [sensor] = sensors;
  assert.equal(sensor.name, "Bedside");
  assert.equal(sensor.temperature.entity_id, "sensor.measured");
  assert.equal(sensor.signal.state, "-65");
  assert.equal(sensor.seen.entity_id, "sensor.seen");
  assert.equal(sensor.low, true);
});

test("automatic pricing accepts one distinct grid tariff and respects a saved override", async () => {
  const p = panel(), hass = p._hass;
  hass.config.components.push("energy");
  const grid = { type: "grid", entity_energy_price: "sensor.tariff" };
  const energy_sources = [grid, { ...grid }];
  hass.states["sensor.tariff"] = { state: "0.15" };
  hass.states["sensor.other"] = { state: "0.24" };
  const writes = [];
  hass.callWS = async (msg) => {
    if (msg.type === "energy/get_prefs") return { energy_sources };
    if (msg.type === "frontend/set_user_data") writes.push(msg);
  };
  await p._preferences();
  assert.equal(p._source("price").state, "0.15");
  energy_sources.push({ ...grid, entity_energy_price: "sensor.other" });
  await p._preferences();
  assert.ok(!p._source("price"));
  await p._saveSources({ elements: { price: { value: "sensor.other" }, outdoor: { value: "auto" } } });
  assert.equal(p._source("price").state, "0.24");
  assert.deepEqual(writes, [{ type: "frontend/set_user_data", key: "unfr0zen_history",
    value: { price: "sensor.other", outdoor: "auto" } }]);
});

test("the automatic outdoor source is the boiler's reading, else the only weather entity", () => {
  const p = panel(), states = p._hass.states;
  p._hass.formatEntityState = (state) => `${state.state} °C`;
  const boiler = states["sensor.boiler_outdoor"] = { entity_id: "sensor.boiler_outdoor", state: "6.1", attributes: {} };
  states["weather.home"] = { entity_id: "weather.home", state: "sunny", attributes: { temperature: 7.5, temperature_unit: "°C" } };
  p._outdoor = "sensor.boiler_outdoor";
  assert.equal(p._outdoorText(), "6.1 °C");
  boiler.state = "unavailable";
  assert.equal(p._source("outdoor"), boiler);
  boiler.state = "unknown";
  assert.equal(p._source("outdoor").entity_id, "weather.home");
  assert.equal(p._outdoorText(), "7.5 °C");
  p._outdoor = null;
  assert.equal(p._source("outdoor").entity_id, "weather.home");
  states["weather.work"] = { ...states["weather.home"], entity_id: "weather.work" };
  assert.ok(!p._source("outdoor"));
  p._sources = { outdoor: "weather.work" };
  assert.equal(p._source("outdoor").entity_id, "weather.work");
  p._sources = { outdoor: "" };
  assert.ok(!p._source("outdoor"));
});

test("a weather entity can be picked for the outdoor temperature only", () => {
  const p = panel();
  p._hass.states = { "weather.home": { entity_id: "weather.home", state: "sunny", attributes: { friendly_name: "Home" } } };
  p._outdoor = null;
  let body;
  p._dialog = (title, html) => { body = html; };
  p._sourcePicker();
  const [price, outdoor] = body.split('name="outdoor"');
  assert.doesNotMatch(price, /weather\.home/);
  assert.match(outdoor, /<option value="weather\.home"/);
});

test("weather history is its temperature, with a gap while unavailable", () => {
  const p = panel(), id = "climate.nest", outdoor = "weather.home";
  p._charts = {};
  p._climateData({ [outdoor]: [
    { lu: 0, s: "sunny", a: { temperature: 7 } }, { lu: 100, s: "unavailable", a: {} }, { lu: 200, s: "rainy", a: { temperature: 5.5 } },
  ] }, { id, end: 300, extra: { outdoor } }, 0, 300, false);
  assert.deepEqual(p._charts[id].extra.outdoor, [
    { temp: 7, start: 0, end: 100 }, { temp: null, start: 100, end: 200 }, { temp: 5.5, start: 200, end: 300 },
  ]);
});

test("single-setpoint controls use the entity step and cannot change a range, disabled mode or exceed bounds", async () => {
  const p = panel();
  const id = "climate.nest";
  const state = p._hass.states[id];
  const calls = [];
  p._hass.callService = async (...args) => calls.push(args);
  await p._adjust(id, 1);
  // The cases below step from the entity's own state, not the target last asked for.
  p._asked.clear();
  for (const mode of ["off", "unknown", "unavailable"]) {
    state.state = mode;
    await p._adjust(id, -1);
  }
  state.state = "heat";
  state.attributes.temperature = 32;
  await p._adjust(id, 1);
  state.attributes.temperature = 9;
  await p._adjust(id, -1);
  state.attributes.target_temp_low = 18;
  await p._adjust(id, 1);
  assert.deepEqual(calls, [["climate", "set_temperature", { temperature: 20.5 }, { entity_id: id }]]);
});

test("a step shows at once, and steps made while it is sent go as one when it returns", async () => {
  const p = panel();
  const id = "climate.nest";
  const calls = [];
  let finish;
  p._hass.callService = (...args) => {
    calls.push(args);
    return new Promise((resolve) => { finish = resolve; });
  };
  const first = p._adjust(id, 1);
  assert.equal(p._shown(id).attributes.temperature, 20.5);
  p._adjust(id, 1);
  p._adjust(id, 1);
  assert.equal(p._shown(id).attributes.temperature, 21.5);
  assert.equal(calls.length, 1, "sent one at a time");
  finish();
  await first;
  assert.deepEqual(calls.map(([, , payload]) => payload.temperature), [20.5, 21.5]);
  finish();
});

test("a climate mode or preset shows at once and goes back if the call fails", async () => {
  const p = panel();
  const id = "climate.nest";
  let fail;
  p._hass.callService = () => new Promise((resolve, reject) => { fail = reject; });
  const mode = p._command(id, "set_hvac_mode", { hvac_mode: "off" });
  assert.equal(p._shown(id).state, "off");
  fail(new Error("no reply"));
  await mode;
  assert.equal(p._shown(id).state, "heat");
  p._hass.callService = async () => {};
  await p._command(id, "set_preset_mode", { preset_mode: "eco" });
  assert.equal(p._shown(id).attributes.preset_mode, "eco");
  await p._command(id, "turn_on", {});
  assert.equal(p._shown(id).state, "heat", "turned on, a climate keeps the mode it reports");
});

test("periods include today and start at local midnight even across daylight saving", () => {
  const p = panel();
  p._hass.config.time_zone = "America/New_York";
  const end = Date.parse("2026-11-03T00:15:00Z") / 1000;
  for (const [days, expected] of [
    [1, "2026-11-02T05:00Z"], [2, "2026-11-01T04:00Z"], [7, "2026-10-27T04:00Z"], [30, "2026-10-04T04:00Z"],
  ]) {
    p._days = days;
    assert.equal(p._analyticsRange(end).start, Date.parse(expected) / 1000);
  }
  p._dates = { start: end - 86400, end: end + 3600 };
  assert.deepEqual(p._analyticsRange(end), { start: end - 86400, end });
  p._window = { start: end - 2000, end: end - 500 };
  assert.deepEqual(p._analyticsRange(end), p._window);
});

test("a delayed list response cannot replace the selected thermostat's analytics", async () => {
  const p = panel();
  const requests = [];
  p._hass.callWS = (msg) => new Promise((resolve) => requests.push({ msg, resolve }));
  const list = p._history(p._units, 6);
  await p._history(p._units, 6);
  const details = p._history([p._units[0]], 24);
  assert.equal(requests.length, 2);
  assert.deepEqual(requests[0].msg.entity_ids, ["climate.nest", "climate.second"]);
  assert.equal(requests[1].msg.significant_changes_only, false);
  requests[1].resolve({ "climate.nest": [{ lu: 0, s: "heat", a: { current_temperature: 19, hvac_action: "idle" } }] });
  await details;
  requests[0].resolve({});
  await list;
  assert.equal(p._charts["climate.nest"].stats.average, 19);
  assert.equal(p._charts["climate.second"], undefined);
});

test("a history refresh keeps earlier Daily rhythm days and their measurements after scrolling back", async () => {
  const p = panel(), id = "climate.nest";
  p._tab = "analytics";
  p.shadowRoot = { querySelector: () => null };
  const load = () => p._loadHistory([id], 168, { extra: { fan: "binary_sensor.fan" } });
  let temp = 19;
  p._hass.callWS = async () => ({
    [id]: [{ lu: 0, s: "heat", a: { current_temperature: temp, hvac_action: "idle" } }],
    "binary_sensor.fan": [{ lu: 0, s: "on" }],
  });
  await load();
  const boundary = p._charts[id].start;
  await p._older();
  const start = p._charts[id].start;
  p._period.exhausted = true;
  p._period.requested -= 301;
  temp = 21;
  await load();
  const data = p._charts[id];
  assert.equal(data.start, start);
  assert.equal(p._period.exhausted, true);
  assert.deepEqual(data.series.map((r) => [r.start, r.end, r.temp]), [[start, boundary, 19], [boundary, data.end, 21]]);
  assert.deepEqual(data.extra.fan.map((r) => r.start), [start, boundary]);
});

test("midnight rolls the default rhythm forward, keeping a selected earlier day until zoom resets", async (t) => {
  let now = Date.parse("2026-12-12T23:59:00Z");
  t.mock.method(Date, "now", () => now);
  const p = panel(), id = "climate.nest";
  const load = () => p._loadHistory([id], 168, { extra: {} });
  p._hass.callWS = async () => ({
    [id]: [{ lu: 0, s: "heat", a: { current_temperature: 19, hvac_action: "idle" } }],
  });
  await load();
  const start = p._charts[id].start;
  p._window = { start, end: start + 86400 };
  now += 301000;
  await load();
  assert.equal(p._charts[id].start, start);
  p._window = null;
  now += 301000;
  await load();
  assert.equal(p._charts[id].start, start + 86400);
});

test("a state carried into history counts for coverage but cannot start a new heating cycle", async () => {
  const p = panel(), id = "climate.nest";
  p._hass.callWS = async ({ start_time }) => ({
    [id]: [{ lu: Date.parse(start_time) / 1000, s: "heat", a: { current_temperature: 16, hvac_action: "heating" } }],
  });
  await p._loadHistory([id], 168, { extra: {} });
  const data = p._charts[id];
  assert.equal(data.series[0].start, data.start);
  assert.ok(data.series[0].sample < data.start);
});

test("history is optional and a failed request can be retried", async () => {
  const p = panel();
  p._hass.config.components = [];
  await p._history(p._units, 6);
  assert.match(p._chart("climate.nest", 0, true), /History unavailable/);
  p._hass.config.components = ["history"];
  p._hass.callWS = async () => { throw new Error("offline"); };
  await p._history(p._units, 24);
  assert.equal(p._period.failed, true);
  p._period.requested -= 301;
  p._hass.callWS = async () => ({});
  await p._history(p._units, 24);
  assert.match(p._chart("climate.nest", 0, true), /No recorded history/);
});

test("a thermostat list cut off by a dropped connection names the cause and loads once Home Assistant reconnects", async () => {
  const p = panel(), hass = p._hass;
  p._units = undefined;
  hass.entities = {};
  let online = false;
  hass.callWS = async () => {
    if (!online) throw { type: "result", success: false, error: { code: 3, message: "Connection lost" } };
    return { thermostats: [{ key: "a", connections: [] }] };
  };
  p.hass = { ...hass, connected: false };
  await new Promise(setImmediate);
  assert.equal(p._error, "Connection lost");
  online = true;
  p.hass = { ...hass, connected: true };
  await new Promise(setImmediate);
  assert.equal(p._error, null);
  assert.deepEqual(p._units.map((unit) => unit.key), ["a"]);
});

test("an open draft cannot overwrite an externally edited week or a new active mode", async () => {
  const p = panel();
  const entity = "calendar.week";
  const attrs = { mode: "heat", week: { mon: [{ time: "07:00", temp: 20 }] } };
  p._draft = { attrs, entity, day: 0, rows: [], water: false, copies: [] };
  p._readDay = () => {};
  p._hass.states[entity] = { state: "on", attributes: { ...attrs, mode: "cool" } };
  await assert.rejects(p._saveDay(), /active schedule changed/);
  p._hass.states[entity].attributes = { ...attrs, week: { mon: [] } };
  await assert.rejects(p._saveDay(), /active schedule changed/);
  const calls = [];
  p._hass.callService = (...args) => calls.push(args);
  p._hass.states[entity].attributes = attrs;
  await p._saveDay();
  assert.deepEqual(calls, [["unfr0zen", "set_schedule", { days: { mon: [] } }, { entity_id: entity }]]);
});

test("OpenTherm dashboard maps renamed sensors, requests only the chart data and surfaces active faults", async () => {
  const p = panel(), hass = p._hass;
  const registry = {};
  hass.entities = {};
  hass.formatEntityState = (s) => s.state + " " + s.attributes.unit_of_measurement;
  function add(entity_id, key, state, unit, diagnostic = false) {
    hass.entities[entity_id] = { entity_id, name: key, device_id: "boiler", entity_category: diagnostic ? "diagnostic" : null };
    registry[entity_id] = { entity_id, unique_id: "nestlocal_room_opentherm_" + key };
    hass.states[entity_id] = { state, entity_id, attributes: { unit_of_measurement: unit } };
  }
  add("sensor.renamed", "flow_temperature", "50.23", "°C");
  add("sensor.back", "return_temperature", "44.79", "°C");
  add("sensor.requested", "requested_flow_temperature", "50", "°C");
  add("binary_sensor.burner", "flame", "on");
  add("sensor.mod", "modulation", "0", "%");
  add("sensor.water", "hot_water_temperature", "44.59", "°C");
  add("number.limit", "live_supply_limit", "55", "°C");
  add("sensor.controller", "controller_boiler_temperature", "0", "°C");
  add("sensor.counter", "burner_starts", "12454", null, true);
  add("binary_sensor.service", "service_required", "off", null, true);
  hass.states["binary_sensor.service"].attributes.device_class = "problem";
  const calls = [];
  hass.callWS = async (request) => {
    calls.push(request);
    return request.type === "config/entity_registry/get_entries" ? registry : {};
  };
  await p._boilerEntities("boiler");
  const dashboard = () => p._boilerHtml(p._units[1]);
  const html = dashboard();
  assert.match(html, /Burner on/);
  assert.match(html, /0%/);
  assert.match(html, /5.4 °C/);
  assert.match(html, /44.59 °C/);
  assert.match(html, /data-more="number.limit"/);
  assert.doesNotMatch(html, /controller|12454|service_required|data-step|diagnostic/i);
  assert.ok(!calls[0].entity_ids.includes("sensor.counter"));
  assert.deepEqual(calls[1].entity_ids, ["sensor.renamed", "sensor.back", "sensor.requested", "binary_sensor.burner", "sensor.mod"]);
  hass.states["binary_sensor.service"].state = "on";
  assert.match(dashboard(), /service_required/);
  assert.equal(calls.length, 2);
  for (const id of calls[0].entity_ids) hass.states[id].state = "unavailable";
  assert.doesNotMatch(dashboard(), /Burner off|ΔT|0%|data-more="number.limit"/);
  assert.match(dashboard(), /Unavailable/);
});

test("heating and cooling each get a price card with only the bands that ran", () => {
  const p = panel(), start = 0, end = 7200;
  const stats = { heating: 3600, cooling: 3600, starts: { heating: 1, cooling: 1 } };
  const series = [{ start, end: 3600, action: "heating" }, { start: 3600, end, action: "cooling" }];
  const price = { series: [
    { start, end: 1800, temp: 1, band: "low" }, { start: 1800, end: 3600, temp: null, band: null },
    { start: 3600, end: 4500, temp: 1, band: "low" }, { start: 4500, end, temp: 3, band: "high" },
  ] };
  const html = p._summary({ stats, start, end, series, price });
  assert.match(html, /Heating by price[\s\S]*100% cheap/);
  assert.match(html, /Cooling by price[\s\S]*25% cheap[\s\S]*75% expensive/);
  assert.doesNotMatch(html, /0% normal|class="normal"|class="normal" style/);
  for (const row of price.series) row.band = null;
  assert.doesNotMatch(p._summary({ stats, start, end, series, price }), /price-run/);
});

test("only the tariff request loads the preceding week and a failed price request leaves climate history intact", async () => {
  const p = panel(), id = "climate.nest", price = "sensor.tariff";
  const requests = [];
  p._requestHistory = async (ids, start, end) => {
    requests.push({ ids, start, end });
    if (ids.includes(price)) throw new Error("missing tariff");
    return { [id]: [{ s: "heat" }] };
  };
  const period = { ids: [id, price], extra: { price } };
  const result = await p._periodHistory(period, 1e6, 2e6);
  assert.deepEqual(requests[0], { ids: [id], start: 1e6, end: 2e6 });
  assert.deepEqual(requests[1].ids, [price]);
  assert.ok(requests[1].start <= 1e6 - 7 * 86400);
  assert.deepEqual(result, { [id]: [{ s: "heat" }], [price]: [] });
});

test("the temperature sensor selector is found by its nestlocal id and its Matter label", async () => {
  const p = panel(), hass = p._hass;
  p._units = [{ key: "a", connections: [{ device_id: "mqtt", entities: {} }, { device_id: "matter", entities: {} }] }];
  const entries = {
    "select.hall_paired_sensor": { device_id: "mqtt", unique_id: "nestlocal_09aa01ac_paired_sensor", original_name: "Temperature sensor" },
    "select.hall_temperature_sensor": { device_id: "matter", unique_id: "X-1-MatterNodeDevice-9-MatterModeSelect-80-3", original_name: "Temperature sensor" },
    "select.hall_fan_timer": { device_id: "mqtt", unique_id: "nestlocal_09aa01ac_fan_timer_duration", original_name: "Fan timer" },
  };
  hass.entities = Object.fromEntries(Object.entries(entries).map(([entity_id, e]) => [entity_id, { entity_id, device_id: e.device_id }]));
  hass.callWS = async ({ entity_ids }) => Object.fromEntries(entity_ids.map((id) => [id, { entity_id: id, ...entries[id] }]));
  await p._discover();
  assert.deepEqual(p._units[0].connections.map((c) => c.entities), [
    { paired_sensor: "select.hall_paired_sensor" }, { paired_sensor: "select.hall_temperature_sensor" },
  ]);
});

test("the temperature sensor picker shows only with a choice to make", () => {
  const p = panel(), hass = p._hass, unit = p._units[0];
  unit.connections[0].entities.paired_sensor = "select.hall_paired_sensor";
  assert.equal(p._sensorPicker(unit), "");
  const options = ["Thermostat", "Bedside & desk"];
  hass.states["select.hall_paired_sensor"] = { state: "Thermostat", attributes: { options: options.slice(0, 1) } };
  assert.equal(p._sensorPicker(unit), "");
  hass.states["select.hall_paired_sensor"] = { state: "unavailable", attributes: { options } };
  assert.equal(p._sensorPicker(unit), "");
  hass.states["select.hall_paired_sensor"] = { state: "Bedside & desk", attributes: { options } };
  const html = p._sensorPicker(unit);
  assert.match(html, /<select class="sensor-picker" data-entity="select\.hall_paired_sensor"/);
  assert.match(html, /<option >Thermostat<\/option><option selected>Bedside &#38; desk<\/option>/);
});

const SETTINGS = {
  screen_brightness: "number.hall_screen_brightness", screen_brightness_auto: "switch.hall_screen_brightness_auto",
  screen_timeout: "number.hall_screen_timeout", screen_always_on: "switch.hall_screen_always_on",
  heat_band: "number.hall_heating_band", heat_band_auto: "switch.hall_heating_band_auto",
  cool_band: "number.hall_cooling_band", cool_band_auto: "switch.hall_cooling_band_auto",
  stock_temperature_rounding: "switch.hall_stock_temperature_rounding",
};

test("stock temperature rounding is a switch row that turns its entity off and on", async () => {
  const p = panel();
  const unit = reporting(p, { stock_temperature_rounding: "on" });
  const calls = [];
  p._hass.callService = async (...args) => calls.push(args);
  const html = p._settings(unit);
  assert.match(html, /aria-checked="true" data-toggle="switch\.hall_stock_temperature_rounding"/);
  assert.match(html, /Stock temperature rounding<small>Temperatures as its screen shows them<\/small>/);
  const toggle = { disabled: false, dataset: { toggle: SETTINGS.stock_temperature_rounding }, getAttribute: () => "true" };
  await p._click({ target: { closest: () => toggle } });
  assert.deepEqual(calls, [["switch", "turn_off", {}, { entity_id: SETTINGS.stock_temperature_rounding }]]);
});

/** The first unit, reporting each setting in `reported` (key: state) over its entity. */
function reporting(p, reported) {
  const unit = p._units[0];
  for (const [key, state] of Object.entries(reported)) {
    const entity_id = SETTINGS[key];
    unit.connections[0].entities[key] = entity_id;
    p._hass.states[entity_id] = { entity_id, state: String(state), attributes: key === "screen_brightness" ? { min: 0, max: 100, step: 1 } : {} };
  }
  return unit;
}

/** The options of the select for `entity`: "value=text", a "*" after the selected one. */
function options(html, entity) {
  const select = html.split(`data-entity="${entity}"`)[1].split("</select>")[0];
  return [...select.matchAll(/<option value="([^"]*)" (selected)?>([^<]*)<\/option>/g)]
    .map(([, value, selected, text]) => `${value}=${text}${selected ? "*" : ""}`);
}

test("the settings card is absent for a thermostat that reports none of its settings", () => {
  const p = panel(), unit = p._units[0];
  assert.equal(p._settings(unit), "");
  reporting(p, { screen_timeout: "unavailable", heat_band: "unavailable", heat_band_auto: "unavailable" });
  assert.equal(p._settings(unit), "");
});

test("the settings card has a row for each setting the thermostat reports", () => {
  const p = panel();
  p._language = "en";
  const unit = reporting(p, { screen_brightness: 40, screen_brightness_auto: "on", screen_timeout: 90, heat_band: "unknown", heat_band_auto: "on" });
  const html = p._settings(unit);
  assert.match(html, /<h2>Settings<\/h2>/);
  assert.match(html, /Screen brightness<small>Follows the room&#39;s light<\/small>/);
  assert.match(html, /aria-checked="true"\s+data-toggle="switch\.hall_screen_brightness_auto"/);
  assert.doesNotMatch(html, /type="range"/, "no slider while the brightness is automatic");
  assert.deepEqual(options(html, SETTINGS.screen_timeout), ["10=10 sec", "15=15 sec", "30=30 sec", "45=45 sec",
    "60=1 min", "120=2 min", "300=5 min", "600=10 min", "90=90 sec*"]);
  assert.match(html, /Heating band<small>Drop before heating resumes<\/small><\/span>\s*<span class="state">Automatic<\/span>/);
  assert.doesNotMatch(html, /Cooling band|Screen always on/);
});

test("a band's Automatic turns its switch on and a preset sets the band in °C, whatever the display's scale", async () => {
  const p = panel();
  const unit = reporting(p, { heat_band: 0.3, heat_band_auto: "off", cool_band: 0.39, cool_band_auto: "on" });
  const calls = [];
  p._hass.callService = async (...args) => calls.push(args);
  let html = p._settings(unit);
  assert.match(html, /data-entity="number\.hall_heating_band" data-scale="1" data-auto="switch\.hall_heating_band_auto"/);
  assert.deepEqual(options(html, SETTINGS.heat_band), ["auto=Automatic", "0.20=0.2 °C", "0.30=0.3 °C*", "0.40=0.4 °C",
    "0.50=0.5 °C", "0.80=0.8 °C"]);
  assert.match(html, /<span class="state">Automatic · 0\.39 °C<\/span>/, "the band in force while automatic");
  reporting(p, { cool_band: 0.5 });
  assert.match(p._settings(unit), /<span class="state">Automatic · 0\.50 °C<\/span>/, "to the hundredth");
  reporting(p, { cool_band: 0.39 });
  p._hass.config.unit_system.temperature = "°F";
  reporting(p, { heat_band: 0.28 });
  html = p._settings(unit);
  assert.deepEqual(options(html, SETTINGS.heat_band), ["auto=Automatic", "0.17=0.3 °F", "0.28=0.5 °F*", "0.39=0.7 °F",
    "0.56=1 °F", "0.83=1.5 °F"]);
  assert.match(html, /<span class="state">Automatic · 0\.70 °F<\/span>/);
  const heat = { entity: SETTINGS.heat_band, auto: SETTINGS.heat_band_auto };
  await p._choose({ dataset: heat, value: "auto" });
  await p._choose({ dataset: heat, value: "0.50" });
  assert.deepEqual(calls, [
    ["switch", "turn_on", {}, { entity_id: SETTINGS.heat_band_auto }],
    ["number", "set_value", { value: 0.5 }, { entity_id: SETTINGS.heat_band }],
  ]);
  // A band whose entity shows °F, picked for it: read and set in °F, to the hundredth.
  p._hass.states[SETTINGS.heat_band] = { state: "0.5", attributes: { unit_of_measurement: "°F" } };
  assert.equal(options(p._settings(unit), SETTINGS.heat_band)[2], "0.28=0.5 °F*");
  assert.match(p._settings(unit), /data-entity="number\.hall_heating_band" data-scale="1\.8"/);
  calls.length = 0;
  for (const value of ["0.17", "0.28", "0.83"]) {
    await p._choose({ dataset: { ...heat, scale: "1.8" }, value });
  }
  assert.deepEqual(calls.map(([, , { value }]) => value), [0.31, 0.5, 1.49]);
  // A band no preset has is offered as it is, and a side without its switch has no Automatic.
  reporting(p, { cool_band: 0.45, cool_band_auto: "unavailable" });
  p._hass.config.unit_system.temperature = "°C";
  assert.deepEqual(options(p._settings(unit), SETTINGS.cool_band).slice(-2), ["0.80=0.8 °C", "0.45=0.45 °C*"]);
  assert.ok(!options(p._settings(unit), SETTINGS.cool_band).some((option) => option.startsWith("auto=")));
});

test("the time zone row offers Home Assistant's, named, then every zone, and picks one on the select", async () => {
  const p = panel();
  p._hass.config.time_zone = "America/New_York";
  const unit = p._units[0];
  unit.connections[0].entities.time_zone = "select.hall_time_zone";
  const zones = ["home_assistant", "America/New_York", "Europe/London"];
  p._hass.states["select.hall_time_zone"] = { state: "unavailable", attributes: { options: zones } };
  assert.equal(p._settings(unit), "", "no row while the select is unavailable");
  p._hass.states["select.hall_time_zone"] = { state: "home_assistant", attributes: { options: zones } };
  const html = p._settings(unit);
  assert.match(html, /Time zone<small>Sets its clock and schedule<\/small><\/span>\s*<span class="state">Automatic · America\/New York<\/span>/);
  assert.deepEqual(options(html, "select.hall_time_zone"), [
    "home_assistant=Automatic · America/New York*", "America/New_York=America/New York", "Europe/London=Europe/London",
  ]);
  const calls = [];
  p._hass.callService = async (...args) => calls.push(args);
  await p._choose({ dataset: { entity: "select.hall_time_zone", select: "" }, value: "Europe/London" });
  assert.deepEqual(calls, [["select", "select_option", { option: "Europe/London" }, { entity_id: "select.hall_time_zone" }]]);
  assert.equal(p._shown("select.hall_time_zone").state, "Europe/London", "shown at once");
});

test("a remote's follow row names each thermostat, tells ones named alike apart, and picks one", async () => {
  const p = panel(), [unit, other] = p._units, id = "select.hall_follow";
  assert.doesNotMatch(p._settings(unit), /Follow thermostat/, "no row on a unit that is no remote");
  unit.connections[0].entities.follow = id;
  other.name = "Living <Room>";
  other.connections.push({ entities: { climate: "climate.second_zigbee" } });
  p._hass.states["climate.boiler"] = { state: "heat", attributes: { friendly_name: "Boiler" } };
  const attributes = { options: ["none", "climate.boiler", "climate.gone", "climate.second", "climate.second_zigbee"] };
  p._hass.states[id] = { state: "none", attributes };
  assert.match(p._settings(unit), /Follow thermostat<small>[^<]+<\/small><\/span>\s*<span class="state">Not following<\/span>/);
  assert.deepEqual(options(p._settings(unit), id), [
    "none=Not following*", "climate.boiler=Boiler", "climate.gone=climate.gone",
    "climate.second=Living &#60;Room&#62; · climate.second", "climate.second_zigbee=Living &#60;Room&#62; · climate.second_zigbee",
  ]);
  const calls = [];
  p._hass.callService = async (...args) => calls.push(args);
  await p._choose({ dataset: { entity: id, select: "" }, value: "climate.second" });
  assert.deepEqual(calls, [["select", "select_option", { option: "climate.second" }, { entity_id: id }]]);
  assert.match(p._settings(unit), /<span class="state">Living &#60;Room&#62;<\/span>/);
  p._hass.states[id] = { state: "unavailable", attributes };
  p._asked.clear();
  assert.equal(p._settings(unit), "", "no row while the select is unavailable");
});

test("the brightness switch, slider and timeout set their own entities", async () => {
  const p = panel();
  const unit = reporting(p, { screen_brightness: 40, screen_brightness_auto: "off", screen_timeout: 30, screen_always_on: "on" });
  const calls = [];
  p._hass.callService = async (...args) => calls.push(args);
  const html = p._settings(unit);
  assert.match(html, /Screen brightness<small>40%<\/small>\s*<input type="range" class="setting" data-entity="number\.hall_screen_brightness"[^>]*value="40"/);
  assert.match(html, /aria-checked="false"\s+data-toggle="switch\.hall_screen_brightness_auto"/);
  assert.match(html, /aria-checked="true" data-toggle="switch\.hall_screen_always_on"/);
  const toggle = { disabled: false, dataset: { toggle: SETTINGS.screen_brightness_auto }, getAttribute: () => "false" };
  await p._click({ target: { closest: () => toggle } });
  await p._choose({ dataset: { entity: SETTINGS.screen_brightness }, value: "55" });
  await p._choose({ dataset: { entity: SETTINGS.screen_timeout }, value: "120" });
  assert.deepEqual(calls, [
    ["switch", "turn_on", {}, { entity_id: SETTINGS.screen_brightness_auto }],
    ["number", "set_value", { value: 55 }, { entity_id: SETTINGS.screen_brightness }],
    ["number", "set_value", { value: 120 }, { entity_id: SETTINGS.screen_timeout }],
  ]);
});

test("a setting shows the value asked for until its entity reports it, or for ten seconds", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 0 });
  const p = panel();
  p._language = "en";
  const unit = reporting(p, { screen_brightness: 40, screen_brightness_auto: "off", screen_always_on: "off",
    heat_band: 0.39, heat_band_auto: "on" });
  p._hass.callService = async () => {};
  await p._choose({ dataset: { entity: SETTINGS.screen_brightness }, value: "55" });
  await p._choose({ dataset: { entity: SETTINGS.heat_band, auto: SETTINGS.heat_band_auto }, value: "0.30" });
  const always = { disabled: false, dataset: { toggle: SETTINGS.screen_always_on }, getAttribute: () => "false" };
  await p._click({ target: { closest: () => always } });
  let html = p._settings(unit);
  assert.match(html, /Screen brightness<small>55%<\/small>[^>]*value="55"/s, "the slider stays where it was let go");
  assert.match(html, /aria-checked="true" data-toggle="switch\.hall_screen_always_on"/);
  assert.deepEqual(options(html, SETTINGS.heat_band)[2], "0.30=0.3 °C*", "off Automatic, at the preset picked");
  // Reported as asked: the entity's own state from then on.
  p._hass.states[SETTINGS.screen_brightness] = { ...p._hass.states[SETTINGS.screen_brightness], state: "55.0" };
  assert.equal(p._asked.has(SETTINGS.screen_brightness), true);
  assert.match(p._settings(unit), /Screen brightness<small>55%<\/small>/);
  assert.equal(p._asked.has(SETTINGS.screen_brightness), false);
  // Never reported: the entity's state once ten seconds have passed.
  t.mock.timers.tick(10000);
  html = p._settings(unit);
  assert.match(html, /aria-checked="false" data-toggle="switch\.hall_screen_always_on"/);
  assert.match(html, /<span class="state">Automatic · 0\.39 °C<\/span>/);
});

test("the panel draws again once a value asked for runs out", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  const p = panel();
  reporting(p, { screen_timeout: 30 });
  p._hass.callService = async () => {};
  let renders = 0;
  p._render = () => renders++;
  Object.defineProperty(p, "isConnected", { value: true });
  await p._choose({ dataset: { entity: SETTINGS.screen_timeout }, value: "120" });
  const drawn = renders;
  t.mock.timers.tick(9999);
  assert.equal(renders, drawn);
  t.mock.timers.tick(1);
  assert.equal(renders, drawn + 1);
  p.disconnectedCallback();
});

test("a write that fails shows the entity's own state at once", async () => {
  const p = panel();
  const unit = reporting(p, { screen_timeout: 30 });
  p._hass.callService = async () => { throw new Error("Display setting unavailable"); };
  await p._choose({ dataset: { entity: SETTINGS.screen_timeout }, value: "120" });
  assert.deepEqual(options(p._settings(unit), SETTINGS.screen_timeout).filter((o) => o.endsWith("*")), ["30=30 sec*"]);
});

test("a write in progress disables the settings and its failure shows in the settings card alone", () => {
  const p = panel();
  const unit = reporting(p, { screen_brightness: 40, screen_brightness_auto: "off", screen_timeout: 30, screen_always_on: "on",
    heat_band: 0.39, heat_band_auto: "on" });
  p._pending = SETTINGS.screen_timeout;
  const controls = p._settings(unit).match(/<(select|input|button)\b[^>]*>/g);
  assert.equal(controls.length, 5);
  assert.ok(controls.every((tag) => /\sdisabled\b/.test(tag)), controls);
  p._pending = null;
  p._failure = { id: SETTINGS.screen_always_on, message: "Display setting unavailable" };
  assert.match(p._settings(unit), /<p class="error" role="alert">Display setting unavailable<\/p>/);
  assert.doesNotMatch(p._scheduleOptions(unit), /role="alert"/);
});

test("a control a write disabled takes the focus back once enabled, unless it went elsewhere", () => {
  const p = panel();
  /** A slot of controls drawn from `html`: each tag's disabled attribute, and which has the focus. */
  const slot = { _html: "", contains: (element) => slot.controls.includes(element), controls: [] };
  Object.defineProperty(slot, "innerHTML", { set(html) {
    if (slot.controls.includes(root.activeElement)) root.activeElement = null;
    slot.controls = [...html.matchAll(/<(button|select|input)\b([^>]*)>/g)].map(([, , attrs]) => ({
      disabled: /\bdisabled\b/.test(attrs), focus() { if (!this.disabled) root.activeElement = this; },
    }));
  } });
  slot.querySelectorAll = () => slot.controls;
  const root = { activeElement: null, querySelector: () => slot };
  Object.defineProperty(p, "shadowRoot", { value: root });
  const draw = (disabled) => p._update(".settings", `<button></button><input type="range" ${disabled ? "disabled" : ""}>`);
  draw(false);
  root.activeElement = slot.controls[1];
  draw(true);
  assert.equal(root.activeElement, null, "a disabled slider cannot take it");
  draw(false);
  assert.equal(root.activeElement, slot.controls[1], "the slider, enabled again");
  draw(true);
  root.activeElement = { elsewhere: true };
  draw(false);
  assert.deepEqual(root.activeElement, { elsewhere: true });
});
