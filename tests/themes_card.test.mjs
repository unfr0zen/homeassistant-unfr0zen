import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const words = JSON.parse(await readFile(new URL("../custom_components/unfr0zen/frontend/locales/en.json", import.meta.url)));
const elements = new Map();
const confirmed = [];
globalThis.HTMLElement = class {};
globalThis.window = { confirm: question => (confirmed.push(question), true) };
globalThis.document = { documentElement: { lang: "en" } };
globalThis.customElements = { get: name => elements.get(name), define: (name, element) => elements.set(name, element) };
globalThis.fetch = async (url) => {
  const lang = String(url).match(/locales\/([\w-]+)\.json/)?.[1] ?? "en";
  const locale = new URL(`../custom_components/unfr0zen/frontend/locales/${lang}.json`, import.meta.url);
  return { ok: true, json: async () => JSON.parse(await readFile(locale)) };
};
await import("../custom_components/unfr0zen/frontend/unfr0zen-cards.js");
const Card = elements.get("unfr0zen-themes-card");
const themes = [
  { id: "stock", label: "Stock", source: "bundled" },
  { id: "paper", label: "Paper", source: "managed", version: "0.1.0", sha256: "a".repeat(64), can_rollback: false },
  { id: "local", label: "Local", source: "local" },
];
const inventory = { protocol: 1, active: "stock", themes };
const PREVIEW = "https://unfr0zen.github.io/themes/previews/paper/heating.png";
const BLOB = "https://ghcr.io/v2/unfr0zen/themes/blobs/sha256:";
const offered = { id: "paper", name: "Paper", version: "0.2.0", author: "Author", license: "MIT", description: "Dial",
  preview: PREVIEW, url: BLOB + "b".repeat(64) };

function card(attr = {}, admin = true) {
  const c = Object.create(Card.prototype);
  const calls = [];
  c._config = { entity: "select.nest_theme" };
  c.shadowRoot = null;
  c._state = { state: "Stock", attributes: attr };
  c._hass = {
    user: { is_admin: admin },
    callWS: async msg => (calls.push(msg), { themes: [offered] }),
    callService: async (...args) => calls.push(args),
  };
  const press = dataset => c._click({ target: { closest: () => ({ dataset }) } });
  return { c, calls, press, html: () => c._cardHtml(), market: () => c._marketHtml() };
}

test("every theme but stock can be deleted; the active one only after picking another", () => {
  const { html } = card({ theme_inventory: { ...inventory, active: "paper" } });
  assert.doesNotMatch(html(), /data-op="remove" data-id="stock"/);
  assert.match(html(), /data-op="remove" data-id="local"[^>]*title="Delete Local"\s*>/);
  assert.match(html(), /data-op="remove" data-id="paper"[^>]*disabled/);
  assert.match(html(), /data-op="activate" data-id="stock" aria-pressed="false"\s*>/);
  assert.match(html(), /data-op="activate" data-id="paper" aria-pressed="true" disabled/);
  assert.doesNotMatch(html(), /data-op="rollback"/);
});

test("the card drops the source, the tabs and the catalogue metadata", () => {
  const { c, html, market } = card({ theme_inventory: inventory });
  for (const text of ["bundled", "managed", "role=\"tab\"", "Browse"]) assert.ok(!html().includes(text), text);
  c._catalog = { themes: [offered] };
  for (const text of ["Author", "MIT"]) assert.ok(!market().includes(text), text);
});

test("the marketplace opens as a dialog, loads the catalogue via HA, and updates a managed theme", async () => {
  const shown = [];
  const list = { innerHTML: "" };
  const dialog = { open: false, showModal() { this.open = true; shown.push(true); }, close() { this.open = false; },
    innerHTML: "", querySelector: selector => (selector === ".market" ? list : null) };
  const { c, calls, press } = card({ theme_inventory: inventory });
  c.shadowRoot = { querySelector: selector => (selector === "dialog" ? dialog : selector === "ha-card" ? { innerHTML: "", querySelector: () => null } : null) };
  await press({ op: "market" });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(shown.length, 1);
  assert.match(dialog.innerHTML, /Theme marketplace[^]*type="search"/);
  assert.equal(calls[0].op, "browse");
  assert.match(list.innerHTML, /data-op="install" data-id="paper"[^>]*>Update</);
  assert.ok(list.innerHTML.includes(`src="${PREVIEW}"`));
  await press({ op: "install", id: "paper" });
  assert.deepEqual(calls[1], { type: "unfr0zen/themes", entity_id: "select.nest_theme", op: "install", theme_id: "paper" });
});

test("delete asks first and targets the select's thermostat", async () => {
  const { c, calls, press } = card({ theme_inventory: inventory });
  c._render = () => {};
  await press({ op: "remove", id: "local" });
  assert.equal(confirmed.at(-1), "Delete Local from the thermostat?");
  assert.deepEqual(calls[0], { type: "unfr0zen/themes", entity_id: "select.nest_theme", op: "remove", theme_id: "local" });
});

test("an interrupted install offers retry and cancel; a recovery is told without the renderer's own words", () => {
  const { html } = card({
    theme_inventory: { ...inventory, last_failure: { id: "paper", error: "<failed>", action: "stock" } },
    theme_pending: true, theme_can_cancel: true,
    theme_progress: { state: "error", id: "paper", error: "MQTT interrupted" },
  });
  for (const text of ["data-op=\"retry\"", "data-op=\"cancel\"", "MQTT interrupted", "Paper could not be drawn on the thermostat · Stock restored"]) {
    assert.ok(html().includes(text), text);
  }
  assert.ok(!html().includes("failed&#62;"));
});

test("the integration's errors show in the user's language, from their keys", () => {
  const { c, html } = card({ theme_inventory: inventory,
    theme_progress: { state: "error", id: "paper", error: "The thermostat is busy.", error_key: "theme_device_busy", error_placeholders: {} } });
  c._hass.localize = (key, values) => (key === "component.unfr0zen.exceptions.theme_device_busy.message" ? "Le thermostat est occupé." : "");
  assert.match(html(), /Le thermostat est occupé\./);
  assert.doesNotMatch(html(), /The thermostat is busy/);
  c._hass.localize = () => "";
  assert.match(html(), /The thermostat is busy\./);
  c._error = { text: "Could not download (HTTP 403).", key: "theme_download_http", placeholders: { status: 403 } };
  c._hass.localize = (key, values) => (key.endsWith("theme_download_http.message") ? `Téléchargement impossible (HTTP ${values.status}).` : "");
  assert.match(html(), /Téléchargement impossible \(HTTP 403\)\./);
});

test("Stock and catalogue themes are named in the user's language", async () => {
  const { c, html, market } = card({ theme_inventory: { ...inventory, active: "paper" } });
  c._catalog = { themes: [{ ...offered, url: BLOB + "a".repeat(64), translations: { de: { name: "Papier", description: "Zifferblatt" } } }] };
  c.hass = { ...c._hass, states: { "select.nest_theme": c._state }, locale: { language: "de" } };
  await new Promise(resolve => setTimeout(resolve, 10));
  try {
    assert.match(html(), /<span class="label">Original<\/span>/);
    assert.match(html(), /<span class="label">Papier<\/span>/);
    c._query = "zifferblatt";
    assert.match(market(), /Papier[^]*Zifferblatt/);
  } finally {
    c.hass = { ...c._hass, states: { "select.nest_theme": c._state }, locale: { language: "en" } };
    await new Promise(resolve => setTimeout(resolve, 10));
  }
});

test("a transfer shows its theme and progress in the tile", () => {
  const { html } = card({ theme_inventory: inventory, theme_busy: true,
    theme_progress: { state: "receiving", id: "paper", offset: 50, size: 200 } });
  assert.match(html(), /Installing Paper · 25%/);
  assert.match(html(), /width:25%/);
});

test("firmware without deployment lists its themes and picks through the select", async () => {
  const { c, calls, html, press } = card({ options: ["Stock", "Paper"] });
  c._render = () => {};
  assert.match(html(), /data-option="Paper" aria-pressed="false"/);
  assert.doesNotMatch(html(), /data-op="market"|data-op="remove"/);
  await press({ option: "Paper" });
  assert.deepEqual(calls[0], ["select", "select_option", { option: "Paper" }, { entity_id: "select.nest_theme" }]);
});

test("search filters the marketplace by name and description", () => {
  const { c, market } = card({ theme_inventory: inventory });
  c._catalog = { themes: [offered, { ...offered, id: "orbit", name: "Orbit", description: "Rings that fill" }] };
  c._query = "RING";
  assert.match(market(), /data-id="orbit"/);
  assert.doesNotMatch(market(), /data-id="paper"/);
  c._query = "nothing <here>";
  assert.match(market(), /No themes match “nothing &#60;here&#62;”/);
});

test("a local copy keeps its label, shows as installed and is never replaced from the marketplace", () => {
  const migrated = { ...inventory, active: "paper", themes: [themes[0], { id: "paper", label: "My edited Paper dial", source: "local" }] };
  const { c, html, market } = card({ theme_inventory: migrated });
  assert.match(html(), /My edited Paper dial/);
  c._catalog = { themes: [offered] };
  assert.match(market(), /<span class="tag"><ha-icon icon="mdi:check"><\/ha-icon>Installed/);
  assert.doesNotMatch(market(), /data-op="install"/);
  c._state = { state: "unavailable", attributes: {} };
  assert.match(html(), /My edited Paper dial/);
  assert.match(html(), /data-op="activate" data-id="stock" aria-pressed="false" disabled/);
  assert.match(html(), /Unavailable/);
});

test("without admin rights nothing can be changed and the market is hidden", () => {
  const { html } = card({ theme_inventory: inventory }, false);
  assert.doesNotMatch(html(), /data-op="market"/);
  assert.match(html(), /data-op="activate" data-id="paper" aria-pressed="false" disabled/);
  assert.match(html(), /Administrator access/);
});

test("plain versions are shown; digest-named ones and digests are not", () => {
  const legacy = "1.0.0+12345678" + "a".repeat(24);
  const { c, html, market } = card({ theme_inventory: { ...inventory, themes: [themes[0], themes[1], { ...themes[1], id: "old", label: "Old", version: legacy }] } });
  assert.match(html(), /<span class="version">0\.1\.0<\/span>/);
  assert.ok(!html().includes("1.0.0"));
  c._catalog = { themes: [offered] };
  assert.match(market(), /Paper <span class="version">0\.2\.0<\/span>/);
  assert.ok(!market().includes("b".repeat(64)));
});

test("a theme installed under a digest-named version shows its marketplace version", () => {
  const legacy = "1.0.0+" + "a".repeat(32);
  const { c, html } = card({ theme_inventory: { ...inventory, themes: [themes[0], { ...themes[1], version: legacy }] } });
  assert.doesNotMatch(html(), /class="version"/);
  c._catalog = { themes: [{ ...offered, version: "0.1.0", url: BLOB + "a".repeat(64) }] };
  assert.match(html(), /Paper<\/span>\s*<span class="version">0\.1\.0<\/span>/);
  c._catalog = { themes: [{ ...offered, version: "0.2.0", url: BLOB + "c".repeat(64) }] };
  assert.doesNotMatch(html(), /class="version"/);
});

test("rollback is not offered", () => {
  const { html } = card({ theme_inventory: { ...inventory, themes: [themes[0], { ...themes[1], can_rollback: true }] } });
  assert.doesNotMatch(html(), /rollback|Roll back/);
});

test("an update is a different package, whatever the version says", () => {
  const legacy = "1.0.0+" + "a".repeat(32);
  const { c, market } = card({ theme_inventory: { ...inventory, themes: [themes[0], { ...themes[1], version: legacy }] } });
  c._catalog = { themes: [{ ...offered, version: "0.1.0", url: BLOB + "a".repeat(64) }] };
  assert.match(market(), /<span class="tag"><ha-icon icon="mdi:check"><\/ha-icon>Installed/);
  assert.doesNotMatch(market(), /data-op="install"/);
  c._catalog = { themes: [{ ...offered, version: "0.1.1", url: BLOB + "c".repeat(64) }] };
  assert.match(market(), /data-op="install" data-id="paper"[^>]*>Update</);
});

test("a theme's details show its previews, version, people and license, with safe links only", () => {
  const { c } = card({ theme_inventory: inventory });
  c._catalog = { themes: [{ ...offered, license: "MIT",
    previews: { heating: PREVIEW, cooling: PREVIEW, idle: PREVIEW, off: PREVIEW },
    author: { name: "Ada", email: "ada@example.com", url: "https://example.com/ada" },
    contributors: [{ name: "Grace", url: "javascript:alert(1)" }, { name: "<Linus>" }] }] };
  c._details = "paper";
  const html = c._detailsHtml();
  assert.equal((html.match(/<img /g) ?? []).length, 4);
  assert.match(html, /<dt>Version<\/dt><dd>0\.2\.0<\/dd>/);
  assert.match(html, /<a href="https:\/\/example\.com\/ada"[^>]*>Ada<\/a> · <a href="mailto:ada@example\.com">/);
  assert.doesNotMatch(html, /javascript:/);
  assert.match(html, /Grace<br>&#60;Linus&#62;/);
  assert.match(html, /<dt>License<\/dt><dd>MIT<\/dd>/);
  assert.match(html, /data-op="install" data-id="paper"[^>]*>Update</);
});

test("details open from the marketplace and from installed catalogue themes only", () => {
  const { c, html, market } = card({ theme_inventory: inventory });
  assert.doesNotMatch(html(), /data-op="details"/);
  c._catalog = { themes: [offered, { ...offered, id: "local", name: "Local" }] };
  assert.match(html(), /data-op="details" data-id="paper"/);
  assert.doesNotMatch(html(), /data-op="details" data-id="local"/);
  assert.match(market(), /data-op="details" data-id="local"/);
  c._details = "gone";
  assert.match(c._detailsHtml(), /no longer in the marketplace/);
});

test("a catalogue author may still be plain text", () => {
  const { c } = card({ theme_inventory: inventory });
  c._catalog = { themes: [{ ...offered, author: "unfr0zen contributors" }] };
  c._details = "paper";
  assert.match(c._detailsHtml(), /<dt>Author<\/dt><dd>unfr0zen contributors<\/dd>/);
});

test("an incompatible Matter server shows the extension requirement and keeps the old selector", () => {
  const { html } = card({
    options: ["Stock", "Paper"],
    theme_progress: { state: "error", error: "Install the unfr0zen Matter server extension" },
  });
  assert.match(html(), /Matter server extension/);
  assert.match(html(), /data-option="Paper"/);
  assert.doesNotMatch(html(), /data-op="market"|data-op="remove"/);
});

test("a running install can be cancelled from the card, by an admin", () => {
  const attr = { theme_inventory: inventory, theme_busy: true, theme_progress: { state: "receiving", id: "paper", offset: 1, size: 4 } };
  assert.match(card(attr).html(), /data-op="cancel"/);
  assert.doesNotMatch(card(attr, false).html(), /data-op="cancel"/);
  assert.doesNotMatch(card({ ...attr, theme_progress: { state: "activate", id: "paper" } }).html(), /data-op="cancel"/);
});

test("a dismissed failure shows again when a new attempt fails the same way", async () => {
  const { c, html, press } = card({ theme_inventory: inventory, theme_progress: { state: "error", id: "paper", error: "not confirmed" } });
  c._render = () => {};
  await press({ op: "dismiss", id: "not confirmed" });
  assert.doesNotMatch(html(), /not confirmed/);
  await press({ op: "activate", id: "paper" });
  assert.match(html(), /not confirmed/);
});

test("a failed transfer shows in the marketplace and the theme's details", () => {
  const { c, market } = card({ theme_inventory: inventory, theme_progress: { state: "error", id: "paper", error: "No response" } });
  c._catalog = { themes: [offered] };
  assert.match(market(), /Paper: No response/);
  c._details = "paper";
  assert.match(c._detailsHtml(), /Paper: No response/);
});

test("the card speaks the user's language", async () => {
  const { c, html, market } = card({ theme_inventory: inventory, theme_busy: true,
    theme_progress: { state: "receiving", id: "paper", offset: 50, size: 200 } });
  const speak = async (language) => {
    c.hass = { ...c._hass, states: { "select.nest_theme": c._state }, locale: { language } };
    await new Promise(resolve => setTimeout(resolve, 10));
  };
  try {
    await speak("de");
    assert.match(html(), /Startbildschirm-Designs/);
    assert.match(html(), /Paper wird installiert · 25%/);
    assert.match(html(), /title="Local löschen"/);
    c._catalog = { themes: [offered] };
    assert.match(market(), /<span class="tag">Installieren 25%<\/span>/);
    await speak("zh-Hans");
    assert.match(html(), /正在安装 Paper/);
  } finally {
    await speak("en");
  }
  assert.match(html(), /Installing Paper/);
});
