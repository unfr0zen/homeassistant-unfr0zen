import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const words = JSON.parse(await readFile(new URL("../custom_components/unfr0zen/frontend/locales/en.json", import.meta.url)));
const elements = new Map();
globalThis.HTMLElement = class {};
globalThis.window = { confirm: () => true };
globalThis.document = { documentElement: { lang: "en" } };
globalThis.customElements = { get: name => elements.get(name), define: (name, element) => elements.set(name, element) };
globalThis.fetch = async () => ({ ok: true, json: async () => words });
await import("../custom_components/unfr0zen/frontend/unfr0zen-cards.js");
const Card = elements.get("unfr0zen-themes-card");
const themes = [
  { id: "stock", label: "Stock", source: "bundled" },
  { id: "paper", label: "Paper", source: "managed", version: "1", can_rollback: false },
  { id: "local", label: "Local", source: "local" },
];
const inventory = { protocol: 1, active: "stock", themes };

function card(attr = {}) {
  const c = Object.create(Card.prototype);
  const calls = [];
  c._config = { entity: "select.nest_theme" };
  c._tab = "installed";
  c.shadowRoot = { innerHTML: "" };
  c._state = { state: "Stock", attributes: attr };
  c._hass = {
    user: { is_admin: true },
    callWS: async msg => {
      calls.push(msg);
      return { themes: [{ id: "paper", name: "Paper", version: "2", author: "Author", license: "MIT", description: "Dial", preview: "https://unfr0zen.github.io/themes/previews/paper/heating.png" }] };
    },
    callService: async (...args) => calls.push(args),
  };
  c._render();
  const press = (dataset) => c._click({ target: { closest: () => ({ dataset, textContent: "Remove" }) } });
  return { c, calls, press };
}

test("installed card protects stock and local, separates activation and rollback", () => {
  const { c } = card({ theme_inventory: inventory });
  assert.match(c.shadowRoot.innerHTML, /Stock.*Active/);
  assert.match(c.shadowRoot.innerHTML, /data-op="activate" data-id="paper"/);
  assert.match(c.shadowRoot.innerHTML, /data-op="remove" data-id="paper"/);
  assert.doesNotMatch(c.shadowRoot.innerHTML, /data-op="remove" data-id="(?:stock|local)"/);
  assert.doesNotMatch(c.shadowRoot.innerHTML, /data-op="rollback"/);
});

test("browse loads catalogue via HA, updates an existing managed theme, targets the select", async () => {
  const { c, calls, press } = card({ theme_inventory: inventory });
  await press({ tab: "browse" });
  assert.equal(calls[0].op, "browse");
  assert.match(c.shadowRoot.innerHTML, /data-op="install"[^]*Update/);
  assert.ok(c.shadowRoot.innerHTML.includes('src="https://unfr0zen.github.io/themes/previews/paper/heating.png"'));
  await press({ op: "install", id: "paper" });
  assert.deepEqual(calls[1], { type: "unfr0zen/themes", entity_id: "select.nest_theme", op: "install", theme_id: "paper" });
});

test("pending installation exposes retry and cancel; displays escaped recovery details", () => {
  const { c } = card({
    theme_inventory: { ...inventory, last_failure: { id: "paper", error: "<failed>", action: "Stock restored" } },
    theme_pending: true, theme_can_cancel: true,
    theme_progress: { state: "error", error: "MQTT interrupted" },
  });
  for (const text of ["Retry", "Cancel installation", "MQTT interrupted", "Stock restored", "&#60;failed&#62;"]) {
    assert.ok(c.shadowRoot.innerHTML.includes(text));
  }
});

test("legacy selector remains accessible without deployment support", async () => {
  const { c, calls } = card({ options: ["Stock", "Paper"] });
  assert.match(c.shadowRoot.innerHTML, /<select aria-label="Installed theme"/);
  await c._select({ target: { tagName: "SELECT", value: "Paper" } });
  assert.deepEqual(calls[0], ["select", "select_option", { option: "Paper" }, { entity_id: "select.nest_theme" }]);
});

test("a migrated, locally edited dial keeps its label and is not replaced by its catalogue match", () => {
  const migrated = { ...inventory, active: "paper",
    themes: [
      themes[0],
      { id: "paper", label: "My edited Paper dial", source: "local" },
    ],
  };
  const { c } = card({ theme_inventory: migrated });
  assert.match(c.shadowRoot.innerHTML, /My edited Paper dial.*Active/);
  c._catalog = { themes: [
    { id: "paper", name: "Paper", version: "2", author: "Author", license: "MIT", description: "Dial", preview: "https://example.com/preview.png" },
  ] };
  c._tab = "browse";
  c._render();
  assert.match(c.shadowRoot.innerHTML, /Local copy preserved · My edited Paper dial/);
  assert.doesNotMatch(c.shadowRoot.innerHTML, /data-op="install" data-id="paper"/);
  c._tab = "installed";
  c._state = { state: "unavailable", attributes: {} };
  c._render();
  assert.match(c.shadowRoot.innerHTML, /My edited Paper dial.*Active/);
  assert.match(c.shadowRoot.innerHTML, /data-op="activate" data-id="stock"\s+disabled/);
});


test("digest-suffixed versions are shortened only for display", () => {
  const current = "1.0.0+12345678" + "a".repeat(24);
  const offered = "1.0.0+12345678" + "b".repeat(24);
  const { c } = card({ theme_inventory: { ...inventory, themes: [
    themes[0], { ...themes[1], version: current },
  ] } });
  assert.ok(c.shadowRoot.innerHTML.includes("1.0.0+12345678…"));
  assert.ok(!c.shadowRoot.innerHTML.includes(current));
  c._catalog = { themes: [{ id: "paper", name: "Paper", version: offered, author: "A", license: "MIT",
    description: "Dial", preview: "https://unfr0zen.github.io/themes/previews/paper/heating.png" }] };
  c._tab = "browse";
  c._render();
  assert.ok(c.shadowRoot.innerHTML.includes("1.0.0+12345678…"));
  assert.match(c.shadowRoot.innerHTML, /data-op="install"[^]*Update/);
});
