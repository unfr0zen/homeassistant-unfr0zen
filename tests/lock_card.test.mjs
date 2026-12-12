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
await import("../custom_components/unfr0zen/frontend/unfr0zen-cards.js");
const Card = elements.get("unfr0zen-lock-card");

function card(state = "unlocked", attributes = {}) {
  const instance = Object.create(Card.prototype);
  const calls = [];
  instance._config = { entity: "lock.nest" };
  instance._hass = {
    states: {
      "lock.nest": {
        state,
        attributes: {
          temperature_low: 20, temperature_high: 22, min_temp: 4.5, max_temp: 35, temperature_step: 0.5,
          pin_settable: true, friendly_name: "Nest", ...attributes,
        },
      },
    },
    callService: async (...args) => calls.push(args),
  };
  const dialog = { open: false, showModal() { this.open = true; }, close() { this.open = false; } };
  instance.shadowRoot = { querySelector: (s) => (s === "dialog" ? dialog : null) };
  instance._renderFlow = () => {};
  const press = (action, dataset = {}) =>
    instance._click({ target: { closest: () => ({ dataset: { action, ...dataset } }) } });
  return { instance, calls, dialog, press };
}

test("the tile tells the lock's state and range", () => {
  const open = card().instance;
  assert.equal(open._stateText(open._state), "Unlocked");
  const { instance } = card("locked");
  assert.equal(instance._stateText(instance._state), "Locked · 20°–22°");
  const one = card("locked", { temperature_high: 20 }).instance;
  assert.equal(one._stateText(one._state), "Locked · 20°");
  const off = card("unavailable").instance;
  assert.equal(off._stateText(off._state), "Unavailable");
  assert.match(card("locked").instance._tileHtml(card("locked").instance._state), /data-mode="unlock"/);
  for (const [state, icon] of [["locked", "mdi:lock-open"], ["unlocked", "mdi:lock"]]) {
    const { instance: tile } = card(state);
    assert.match(tile._tileHtml(tile._state), new RegExp(`<button class="toggle"[^]*icon="${icon}"`), state);
  }
});

test("the PIN can be typed into its field, digits only and four at most", () => {
  const { instance, press } = card();
  press("start", { mode: "lock" });
  const field = { classList: { contains: (name) => name === "code-text" } };
  instance._typed({ target: { ...field, value: "1a23456" } });
  assert.equal(instance._flow.code, "1234");
  // A key in the field is the field's: it isn't added a second time.
  instance._key({ key: "5", target: field });
  assert.equal(instance._flow.code, "1234");
  instance._typed({ target: { ...field, value: "12" } });
  instance._key({ key: "7", target: { classList: { contains: () => false } } });
  assert.equal(instance._flow.code, "127", "digits typed elsewhere in the dialog go to the PIN");
});

test("locking takes a PIN, then the range it sets with the lock", async () => {
  const { instance, calls, press, dialog } = card();
  press("start", { mode: "lock" });
  assert.ok(dialog.open);
  assert.equal(instance._flow.step, "pin");
  for (const digit of "04213") press("digit", { digit });
  assert.equal(instance._flow.code, "0421", "four digits at most");
  press("confirm");
  assert.equal(instance._flow.step, "range");
  assert.equal(instance._flow.kind, "range");
  press("step", { by: "-1" });
  assert.equal(instance._flow.low, 19.5);
  instance._flow.active = "high";
  for (let i = 0; i < 3; i++) press("step", { by: "1" });
  assert.equal(instance._flow.high, 23.5);
  await instance._submit();
  assert.deepEqual(calls, [["unfr0zen", "lock_temperature", { low: 19.5, high: 23.5, code: "0421" }, { entity_id: "lock.nest" }]]);
  assert.equal(dialog.open, false);
});

test("one temperature keeps the low and high together", async () => {
  const { instance, calls, press } = card();
  press("start", { mode: "lock" });
  for (const digit of "1234") press("digit", { digit });
  press("confirm");
  press("kind", { kind: "temperature" });
  press("step", { by: "1" });
  await instance._submit();
  assert.deepEqual(calls[0][2], { low: 20.5, high: 20.5, code: "1234" });
});

test("back to the range: the one left, or a degree either side of the temperature", () => {
  const { instance, press } = card();
  press("start", { mode: "lock" });
  for (const digit of "1234") press("digit", { digit });
  press("confirm");
  press("kind", { kind: "temperature" });
  press("step", { by: "1" });
  assert.deepEqual([instance._flow.low, instance._flow.high], [20.5, 20.5]);
  press("kind", { kind: "range" });
  assert.deepEqual([instance._flow.low, instance._flow.high], [20, 22], "the range left");

  const one = card("locked", { temperature_low: 21.5, temperature_high: 21.5 });
  one.press("start", { mode: "lock" });
  for (const digit of "1234") one.press("digit", { digit });
  one.press("confirm");
  assert.equal(one.instance._flow.kind, "temperature");
  one.press("kind", { kind: "range" });
  assert.deepEqual([one.instance._flow.low, one.instance._flow.high], [21, 23], "around 21.5, whole");

  const top = card("locked", { temperature_low: 35, temperature_high: 35 });
  top.press("start", { mode: "lock" });
  for (const digit of "1234") top.press("digit", { digit });
  top.press("confirm");
  top.press("kind", { kind: "range" });
  assert.deepEqual([top.instance._flow.low, top.instance._flow.high], [34, 35], "within the limits");
});

test("the range keeps the low at or below the high, on the step and within the limits", () => {
  const { instance, press } = card();
  press("start", { mode: "lock" });
  instance._set("low", 30);
  assert.equal(instance._flow.low, 22, "not past the high");
  instance._set("high", 99);
  assert.equal(instance._flow.high, 35);
  instance._set("high", 20.3);
  assert.equal(instance._flow.high, 22, "not under the low");
  instance._set("low", 3);
  assert.equal(instance._flow.low, 4.5);
});

test("opening a locked thermostat from Status waits for explicit unlock and permits retry", async () => {
  const { instance, calls, dialog, press } = card("locked");
  instance._start();
  assert.ok(dialog.open);
  assert.equal(instance._flow.step, "unlock");
  assert.deepEqual(calls, []);
  const unlock = instance._hass.callService;
  instance._hass.callService = async () => { throw new Error("Unavailable"); };
  await press("start", { mode: "unlock" });
  assert.ok(dialog.open);
  assert.equal(instance._flow.error, "Unavailable");
  instance._hass.callService = unlock;
  await press("start", { mode: "unlock" });
  assert.deepEqual(calls, [["lock", "unlock", {}, { entity_id: "lock.nest" }]]);
  assert.equal(dialog.open, false);
});

test("unlocking asks for no PIN", async () => {
  const { calls, press, dialog } = card("locked");
  press("start", { mode: "unlock" });
  await new Promise((resolve) => setTimeout(resolve));
  assert.equal(dialog.open, false);
  assert.deepEqual(calls, [["lock", "unlock", {}, { entity_id: "lock.nest" }]]);
});

/** Shows Home Assistant's temperatures in °F while `body` runs. */
async function inFahrenheit(instance, body) {
  const units = (temperature) => {
    instance._render = () => {};
    instance.hass = { ...instance._hass, config: { unit_system: { temperature } } };
  };
  units("°F");
  try {
    await body();
  } finally {
    units("°C");
  }
}

const shownF = (c) => Math.round((c * 9) / 5 + 32);

test("in °F the dial steps whole degrees, sent in °C on the Nest's step", async () => {
  const { instance, calls, press } = card("unlocked", { temperature_low: 22.22223, temperature_high: 22.22223 });
  await inFahrenheit(instance, async () => {
    press("start", { mode: "lock" });
    for (const digit of "1234") press("digit", { digit });
    press("confirm");
    assert.equal(instance._flow.low, 22, "a range set on the Nest in °F starts on the step");
    const seen = [shownF(instance._flow.low)];
    for (let i = 0; i < 5; i++) {
      press("step", { by: "1" });
      seen.push(shownF(instance._flow.low));
    }
    assert.deepEqual(seen, [72, 73, 74, 75, 76, 77]);
    await instance._submit();
    const { low, high } = calls[0][2];
    assert.deepEqual([shownF(low), low % 0.5, high], [77, 0, low]);
  });
});

test("in °F over Matter each step is another whole °C and another °F shown", async () => {
  const { instance, press } = card("unlocked", {
    pin_settable: false, min_temp: 5, temperature_step: 1, temperature_low: 22, temperature_high: 22,
  });
  await inFahrenheit(instance, async () => {
    press("start", { mode: "lock" });
    const seen = [shownF(instance._flow.low)];
    for (let i = 0; i < 3; i++) {
      press("step", { by: "1" });
      assert.equal(instance._flow.low % 1, 0);
      seen.push(shownF(instance._flow.low));
    }
    assert.deepEqual(seen, [72, 73, 75, 77]);
  });
});

test("the dial shows the room's temperature", () => {
  const { instance, press } = card("unlocked", { climate: "climate.nest" });
  instance._hass.states["climate.nest"] = { state: "heat", attributes: { current_temperature: 21.5 } };
  press("start", { mode: "lock" });
  for (const digit of "1234") press("digit", { digit });
  press("confirm");
  const html = instance._rangeHtml(instance._flow);
  assert.match(html, /Currently 21\.5°/);
  assert.match(html, /class="now"/);
  // The card's own climate stands in for the lock's.
  instance._config.climate = "climate.other";
  instance._hass.states["climate.other"] = { state: "heat", attributes: { current_temperature: 18 } };
  assert.match(instance._rangeHtml(instance._flow), /Currently 18°/);
});

test("over Matter the Nest's own PIN stands: locking asks for none", async () => {
  const { instance, calls, press } = card("unlocked", { pin_settable: false, min_temp: 5, temperature_step: 1 });
  press("start", { mode: "lock" });
  assert.equal(instance._flow.step, "range");
  press("step", { by: "1" });
  await instance._submit();
  assert.deepEqual(calls[0][2], { low: 21, high: 22 });
});

test("a refusal stays in the dialog", async () => {
  const { instance, press, dialog } = card();
  instance._hass.callService = async () => {
    throw new Error("The Nest refused temperature_lock: 135");
  };
  press("start", { mode: "lock" });
  for (const digit of "1234") press("digit", { digit });
  press("confirm");
  await instance._submit();
  assert.ok(dialog.open);
  assert.equal(instance._flow.error, "The Nest refused temperature_lock: 135");
  assert.equal(instance._flow.busy, false);
});
