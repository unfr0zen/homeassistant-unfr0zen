// Share the locale and icon registry with Lovelace. Define the panel immediately
// because Home Assistant can instantiate it before dynamic imports settle.
const VERSION = new URL(import.meta.url).searchParams.get("v") ?? "";
const RELEASE = VERSION.replace(/-[a-f0-9]{10}$/i, "");
const LOGO = new URL("brand/logo.png", import.meta.url);
document.fonts?.add(new FontFace("Unfr0zen Jost", `url("${new URL("brand/Jost.woff2", import.meta.url)}")`,
  { weight: "100 900", display: "swap" }));
let cards = null;
let cardsFailed = null;
let historyData, planner;
const modulesLoaded = Promise.all(["cards", "history", "week"].map((name) =>
  import(new URL(`unfr0zen-${name}.js?v=${VERSION}${name === "cards" ? "" : "&panel=6"}`, import.meta.url).href),
)).then(
  ([module, data, week]) => {
    cards = module;
    historyData = data;
    planner = week;
  },
  (err) => {
    cardsFailed = err;
    console.error("unfr0zen: panel modules did not load", err);
  },
);
const errorText = (err) => cards.errorText(err);
const escapeHtml = (text) => cards.escapeHtml(text);
const t = (key, values) => cards.t(key, values);
const unavailable = (state) => cards.unavailable(state);

const PROTOCOLS = {
  mqtt: { name: "MQTT", icon: "unfr0zen:mqtt" },
  zigbee: { name: "Zigbee", icon: "mdi:zigbee" },
  matter: { name: "Matter", icon: "unfr0zen:matter" },
};

// Home Assistant's icons for the climate modes.
const MODE_ICONS = {
  heat: "mdi:fire",
  cool: "mdi:snowflake",
  heat_cool: "mdi:sun-snowflake-variant",
  auto: "mdi:thermostat-auto",
  dry: "mdi:water-percent",
  fan_only: "mdi:fan",
  off: "mdi:power",
};

// The screen timeouts offered, seconds, and the maintenance bands, °C, by the
// scale shown: the 4th generation's own choices the thermostat takes, 0.2 to
// 0.8 °C and 0.3 to 1.5 °F.
const TIMEOUTS = [10, 15, 30, 45, 60, 120, 300, 600];
const BANDS = { "°C": [0.2, 0.3, 0.4, 0.5, 0.8], "°F": [0.17, 0.28, 0.39, 0.56, 0.83] };
// How long a setting shows the value asked for while its entity has yet to report it.
const ASKED_FOR = 10000;
const sameState = (a, b) => a === b || (a != null && a !== "" && Number(a) === Number(b));

const TABS = [
  ["thermostats", "mdi:thermostat"],
  ["analytics", "mdi:chart-line"],
  ["schedules", "mdi:calendar-clock-outline"],
  ["boiler", "mdi:water-boiler"],
  ["themes", "mdi:palette-outline"],
  ["sensors", "mdi:access-point"],
  ["status", "mdi:information-outline"],
];

const icon = (name) => `<ha-icon icon="${name}"></ha-icon>`;
const label = (key) => escapeHtml(t(key));
/** A label that reads `busyKey` while `busy`, sized to the wider of the two so its button keeps one width. */
const swap = (key, busyKey, busy) =>
  `<span class="swap"><span${busy ? ` class="sizer"` : ""}>${label(key)}</span><span${busy ? "" : ` class="sizer"`}>${label(busyKey)}</span></span>`;

const STYLES = `
  :host {
    container-type: inline-size;
    --panel-width: 1380px;
    --accent: var(--primary-color, #03a9f4);
    --text: var(--primary-text-color);
    --muted: var(--secondary-text-color);
    --surface: var(--ha-card-background, var(--card-background-color));
    --line: color-mix(in srgb, var(--text) 13%, transparent);
    --soft: color-mix(in srgb, var(--text) 5%, transparent);
    --ink: color-mix(in srgb, var(--accent) 72%, var(--text));
    --heat: #f17b35; --cool: #3899ee; --good: #20af87; --delta: #a17ad5;
    --humidity: color-mix(in srgb, #008aff 70%, var(--text));
    --outdoor: color-mix(in srgb, #ffa600 50%, var(--text));
    display: flex; flex-direction: column; height: 100dvh; min-height: 0; color: var(--text);
    background: var(--primary-background-color); font: 14px/1.4 var(--ha-font-family-body, Roboto, sans-serif);
    font-variant-numeric: tabular-nums; --mdc-icon-size: 20px;
  }
  * { box-sizing: border-box; min-width: 0; }
  button, input, select { font: inherit; color: inherit; }
  button, select { cursor: pointer; background: transparent; border: 0; padding: 0; text-align: start; }
  button:hover, .range button:hover { background-color: var(--soft); }
  button:focus-visible, select:focus-visible, input:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
  ha-icon { flex: none; }
  h2, p { margin: 0; }
  p, small, dt { color: var(--muted); }
  small { font-size: 13px; }
  .clip { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .row, .toolbar, nav, .route, .actions, .range, .badge {
    display: flex; align-items: center; gap: 10px;
  }
  .between { justify-content: space-between; }
  .toolbar { min-height: var(--header-height, 56px); background: var(--surface); padding: 0 22px;
    font-size: 20px; font-weight: 550; letter-spacing: -0.5px; }
  .brand { display: flex; align-items: center; gap: 12px; letter-spacing: normal; }
  .brand-icon { width: calc(var(--header-height, 56px) - 8px); aspect-ratio: 1; flex: none; overflow: hidden; border-radius: 22%; }
  .brand-icon img { display: block; width: 100%; }
  .wordmark { display: block; font: 500 21px/1 "Unfr0zen Jost", sans-serif; }
  .brand small { display: block; margin-top: 4px; font-size: 11px; font-weight: 400; line-height: 1.2; }
  .brand .zero { width: .625em; height: .724em; vertical-align: -.012em; fill: currentColor; color: #0875a7; }
  .brand.dark .zero { color: #8fdcff; }
  .orb { background: color-mix(in srgb, var(--tone, var(--accent)) 12%, transparent);
    color: color-mix(in srgb, var(--tone, var(--accent)) 80%, var(--text)); --mdc-icon-size: 22px; }
  nav, .wrap { --gutter: 24px; }
  nav { flex: none; overflow-x: auto; scrollbar-width: none; gap: 2px; scroll-padding-inline: var(--gutter);
    padding-inline: calc(var(--gutter) + max(0px, (100% - var(--panel-width)) / 2));
    background: var(--surface); border-bottom: 1px solid var(--line); }
  nav button { padding: 0 15px; height: 48px; white-space: nowrap; flex: none; font-weight: 500;
    border-bottom: 3px solid transparent; color: var(--muted); }
  nav button.active { color: var(--ink); border-color: var(--accent); }
  main { flex: 1; overflow: auto; container-type: inline-size; }
  .wrap { max-width: var(--panel-width); margin: 0 auto; padding: var(--gutter); }
  .summary { flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
  .badge { gap: 7px; padding: 7px 12px; font-size: 13px; border-radius: 22px;
    border: 1px solid var(--line); background: var(--surface); --mdc-icon-size: 17px; }
  .badge ha-icon, .stat ha-icon { color: var(--tone, var(--ink)); }
  .grid, .stack, .overview { display: grid; gap: 16px; align-items: start; }
  .grid { grid-template-columns: repeat(auto-fill, minmax(min(100%, 315px), 1fr)); }
  .box { border-radius: 16px; border: 1px solid var(--line); background: var(--surface); padding: 20px; }
  .room { --tone: var(--accent); padding: 16px; overflow: hidden; container-type: inline-size; }
  .heating { --tone: var(--heat); }
  .cooling { --tone: var(--cool); }
  .offline { --tone: var(--muted); }
  .room .title { font-size: 17px; font-weight: 550; display: block; }
  .room button { border-radius: 10px; }
  .activity { flex: none; border-radius: 20px; padding: 4px 9px; font-size: 12px; font-weight: 550;
    background: color-mix(in srgb, var(--tone) 12%, transparent);
    color: color-mix(in srgb, var(--tone) 66%, var(--text)); gap: 6px; max-width: 48%; }
  .activity::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--tone); flex: none; }
  .reading { margin: 18px 0 10px; }
  .big { font-size: 48px; line-height: 1.1; font-weight: 350; letter-spacing: -1.5px; }
  .big sup { font-size: 20px; vertical-align: top; line-height: 1.75; letter-spacing: 0; margin-left: 2px; color: var(--muted); }
  .indoor { color: var(--text); }
  .outdoor { color: var(--outdoor); }
  .humidity { color: var(--humidity); }
  .row.humidity { gap: 3px; font-size: 13px; --mdc-icon-size: 16px; }
  .target { text-align: end; font-size: 19px; font-weight: 500; padding: 2px 6px; margin-right: -6px; }
  .target small { display: block; font-weight: 400; }
  .spark { display: block; margin: 0 -16px; width: calc(100% + 32px); height: 86px; position: relative; color: var(--tone); }
  .spark small { position: absolute; bottom: 3px; left: 16px; font-size: 12px; background: var(--surface);
    padding: 1px 6px; border-radius: 12px; border: 1px solid var(--line); }
  .spark svg, .plot svg { width: 100%; height: 100%; display: block; }
  .spark .empty { padding: 0 16px; text-align: center; font-size: 13px; }
  .actions { border-radius: 12px; background: var(--soft); padding: 4px; gap: 2px; }
  .actions { margin-top: 10px; }
  .actions button { flex: 1; padding: 9px 4px; border-radius: 9px; justify-content: center;
    font-weight: 500; font-size: 13px; gap: 5px; --mdc-icon-size: 17px; }
  .actions button:first-child { background: var(--surface); color: var(--ink); box-shadow: 0 1px 3px #0001; }
  .actions button:hover { color: var(--ink); box-shadow: inset 0 0 0 1px var(--line); }
  .tick { position: absolute; width: 100%; border-top: 1px dashed var(--line); pointer-events: none; }
  .tick span, .axis span { position: absolute; color: var(--muted); font-size: 12px; }
  .tick span { right: calc(100% + 10px); transform: translateY(-50%); }
  .axis { position: relative; margin-top: 8px; }
  .axis span { transform: translateX(-50%); white-space: nowrap; }
  .axis span:last-child { transform: translateX(-80%); }
  .cursor { position: absolute; top: 0; bottom: 0; border-left: 1px solid var(--muted); pointer-events: none; }
  .tooltip { position: absolute; width: max-content; left: 8px; top: 8px; padding: 10px; background: var(--surface);
    border: 1px solid var(--line); color: var(--text); border-radius: 10px; box-shadow: 0 3px 15px #0002; font-size: 13px; }
  .tooltip { background: linear-gradient(var(--surface),var(--surface)), light-dark(#fff, #1c1c1c); }
  .flip .tooltip { left: auto; right: 8px; }
  .empty { color: var(--muted); text-align: center; padding: 48px 12px; }
  .error { color: var(--error-color); }
  .range button { white-space: nowrap; }
  .week-row:disabled { cursor: default; }
  .planner { --gutter: 58px; --end: 30px; scroll-margin-top: 14px;
    --track: color-mix(in srgb, var(--text) 7%, var(--surface));
    --weak: color-mix(in srgb, var(--tone) 22%, var(--surface)); }
  .planner[data-calendar=hot_water] { --weak: var(--track); }
  .week-row.today .track { outline: 1px solid var(--line); outline-offset: 2px; }
  .planner p { margin-top: 12px; font-size: 13px; }
  .ruler { position: relative; margin: 22px var(--end) 9px var(--gutter); color: var(--muted); font-size: 12px; height: 24px; }
  .ruler span, .ruler b { position: absolute; transform: translateX(-50%); }
  .ruler b { color: var(--text); font-weight: 500; background: var(--surface); padding: 0 6px; }
  .ruler b::after { content: ""; display: block; margin: 3px auto; width: 2px; height: 6px; background: currentColor; }
  .week-row { display: grid; grid-template-columns: var(--gutter) 1fr var(--end); align-items: center;
    width: 100%; margin-top: 8px; border-radius: 8px; color: var(--muted); }
  .week-row.today { color: var(--ink); font-weight: 500; }
  .week-row small { display: block; font-size: 11px; color: inherit; }
  .week-row ha-icon { justify-self: end; color: var(--muted); }
  .track { position: relative; height: 44px; border-radius: 8px; background: var(--track);
    background-image: repeating-linear-gradient(to right, transparent 0 calc(12.5% - 1px), var(--line) calc(12.5% - 1px) 12.5%); }
  .week-row:not(:disabled) .track { touch-action: pan-y; cursor: crosshair; user-select: none; -webkit-user-select: none; }
  .slot { position: absolute; top: 3px; bottom: 3px; display: grid; place-items: center; overflow: hidden;
    --fill: color-mix(in srgb, var(--tone) var(--strength), var(--weak));
    color: var(--text); font-size: 13px; font-weight: 600;
    background: var(--fill); border-radius: 5px; container-type: inline-size; }
  .slot.strong, [data-water-toggle][aria-checked=true] { color: #fff; }
  @supports (color: contrast-color(red)) {
    .slot, .slot.strong, [data-water-toggle][aria-checked=true] { color: light-dark(contrast-color(var(--fill)), #fff); }
  }
  .week-row:not(:disabled) .slot { cursor: grab; }
  .week-row:not(:disabled) .slot:active { cursor: grabbing; }
  .week-row:not(:disabled) .slot:hover { box-shadow: inset 0 0 0 2px currentColor; }
  .slot [data-edge] { position: absolute; top: 0; bottom: 0; width: min(25%,14px); cursor: ew-resize; display: grid; place-items: center; }
  .slot [data-edge]::after { content: ""; height: 14px; width: 3px; border-radius: 3px; background: currentColor; opacity: .55; }
  .slot [data-edge]:hover::after { opacity: 1; }
  .slot [data-edge=start] { left: 0; }
  .slot [data-edge=end] { right: 0; }
  .slot span { white-space: nowrap; pointer-events: none; }
  @container (max-width: 66px) { .slot span { display: none; } }
  .track > i { position: absolute; top: 0; bottom: 0; width: 3px; background: #fff; box-shadow: 0 0 0 1px #0008; border-radius: 2px; pointer-events: none; }
  .drag-preview { position: absolute; z-index: 1; bottom: calc(100% + 3px); transform: translateX(-50%); padding: 4px 8px;
    border: 1px solid var(--tone); border-radius: 7px; background: #20252b; color: #fff; box-shadow: 0 2px 6px #0003;
    font-size: 13px; font-weight: 500; white-space: nowrap; pointer-events: none; }
  .week-review { position: sticky; bottom: 6px; z-index: 2; background: var(--surface); padding: 10px;
    border: 1px solid var(--accent); border-radius: 10px; justify-content: end; margin-top: 14px; flex-wrap: wrap; }
  .keys { display: flex; align-items: center; gap: 8px; color: var(--muted); margin-top: 16px; font-size: 12px; }
  .keys i { width: 28px; height: 14px; background: var(--weak); border-radius: 4px; }
  .keys i:last-of-type { margin-left: 8px; background: var(--tone); }
  .water { flex-wrap: wrap; }
  [data-water-toggle] { background: var(--soft); padding: 8px 16px; border-radius: 20px; }
  [data-water-toggle][aria-checked=true] { --fill: var(--tone); background: var(--fill); font-weight: 600; }
  dialog { width: min(540px, calc(100vw - 20px)); border-radius: 14px; color: var(--text); border: 1px solid var(--line);
    padding: 0; background: var(--card-background-color); box-shadow: 0 10px 40px #0005; }
  dialog::backdrop { background: #0008; }
  form { display: grid; gap: 12px; padding: 16px; }
  .edit-row, form footer, .copies { display: flex; align-items: end; gap: 8px; }
  .edit-row label, form > label { font-size: 12px; color: var(--muted); flex: 1; }
  input:not([type=checkbox]) { padding: 10px; width: 100%; background: var(--soft); border: 1px solid var(--line); border-radius: 8px;
    margin-top: 4px; font-size: 15px; color: var(--text); }
  .copies { flex-wrap: wrap; gap: 10px; }
  input[type=checkbox] { accent-color: var(--accent); }
  .copies label, .plain { display: flex; align-items: center; gap: 4px; }
  form footer { justify-content: end; }
  form .error:empty { display: none; }
  .plain, .primary { padding: 9px 14px; border-radius: 8px; font-weight: 500; text-align: center; justify-content: center; }
  .plain { color: var(--ink); }
  .primary, .release .plain, form .plain[data-op] { color: var(--ink); background: color-mix(in srgb, var(--accent) 14%, transparent); }
  .primary:hover, .release .plain:hover { background: color-mix(in srgb, var(--accent) 22%, transparent); }
  .installed > .row { margin-top: 8px; }
  .installed .route { margin: 0; padding: 9px; }
  .installed .route[aria-pressed=true] { box-shadow: inset 0 0 0 1px var(--accent); background: color-mix(in srgb, var(--accent) 9%, transparent); }
  .installed .route[aria-pressed=true] ha-icon { color: var(--ink); }
  .installed img { width: 44px; border-radius: 50%; }
  .gallery { margin-top: 16px; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 166px), 1fr)); gap: 12px; }
  .release { display: flex; flex-direction: column; justify-content: space-between; text-align: center;
    border-radius: 10px; border: 1px solid var(--line); padding: 10px; gap: 12px; }
  .release > button:first-child { text-align: center; padding: 6px; border-radius: 8px; }
  .release b { display: block; margin: 10px 0 6px; font-weight: 500; font-size: 15px; overflow-wrap: anywhere; }
  .release small { font-size: 12px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .release img, .previews img { width: min(108px, 90%); aspect-ratio: 1; border-radius: 50%; background: var(--soft); }
  .previews { display: flex; }
  .previews figure { flex: 1; text-align: center; margin: 0; font-size: 12px; color: var(--muted); }
  @container (max-width: 560px) {
    .planner { --gutter: 42px; --end: 20px; }
    .week-row { font-size: 12px; }
    .ruler span:nth-child(even) { display: none; }
    .gallery { grid-template-columns: repeat(2, 1fr); }
    .release { padding: 6px; }
  }
  @media (max-width: 520px) {
    .edit-row { gap: 4px; }
    .edit-row label:first-child { flex: 1.5; }
    .edit-row input:not([type=checkbox]) { padding: 8px 3px; font-size: 13px; }
    .edit-row .icon-button { width: 30px; }
  }

  nav:empty { display: none; }
  .toolbar { border-bottom: 1px solid var(--line); }
  .wrap { --green: var(--success-color, #43a047); --danger: var(--error-color);
    --idle: color-mix(in srgb, var(--text) 9%, var(--surface)); }
  .box:not(.room) { padding: 16px; border-radius: 12px; }
  h2 { font-size: 16px; font-weight: 500; }
  .icon-button, .orb { display: inline-grid; place-items: center; flex: none; border-radius: 50%; width: 40px; height: 40px; }
  .icon-button { color: var(--muted); }
  .edit-name { width: 28px; height: 28px; --mdc-icon-size: 17px; }
  .rename { font: inherit; width: 100%; border: 0; padding: 5px; background: var(--soft); }
  .what { flex: 1; }
  .choices { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
  .choices .badge { white-space: nowrap; max-width: 100%; overflow: hidden; }
  .choices b { font-weight: 400; color: var(--muted); }
  .choices [aria-pressed=true] b { color: inherit; }
  .range { display: flex; gap: 2px; padding: 4px; background: var(--soft); border-radius: 10px; }
  .range button { font-size: 13px; font-weight: 500; display: flex; flex: 1; gap: 6px; justify-content: center;
    align-items: center; border-radius: 7px; color: var(--muted); padding: 8px 14px; --mdc-icon-size: 17px; }
  .range [aria-pressed=true], .choices [aria-pressed=true] { color: var(--ink);
    background: color-mix(in srgb, var(--accent) 10%, transparent);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 54%, transparent); }
  .range button:disabled { opacity: .38; cursor: default; }
  .stack > div:empty { display: none; }
  .sensor-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 400px), 1fr)); gap: 16px; align-items: start; }
  .sensor { container-type: inline-size; }
  .sensor-head, .sensor .reading { flex-wrap: wrap; }
  .sensor-head .what { flex: 1 1 172px; overflow-wrap: anywhere; }
  .sensor button, .health button { border-radius: 8px; }
  .telemetry { flex-wrap: wrap; gap: 8px; font-size: 13px; }
  .telemetry button { gap: 3px; padding: 5px 2px; --mdc-icon-size: 18px; }
  .telemetry ha-icon, .extrema ha-icon { color: var(--tone); }
  .extrema { gap: 16px; color: var(--muted); font-size: 12px; --mdc-icon-size: 15px; }
  .extrema b { display: block; color: var(--text); text-align: end; font-size: 17px; font-weight: 400; }
  .sensor .temp-chart { height: 158px; }
  .sensor .chart { margin: 24px 12px 28px 36px; }
  .sensor .axis span, .sensor .tick span { font-size: 11px; }
  .sensor .reading { min-height: 54px; }
  .sensor:only-child .temp-chart { height: 234px; }
  @container (max-width: 364px) {
    .sensor .big { font-size: 38px; }
    .sensor .axis span:nth-child(even) { display: none; }
    .extrema { gap: 8px; }
  }
  .overview { grid-template-columns: minmax(340px, 3fr) 5fr; }
  .hero { overflow: hidden; }
  .hero.idle { --tone: var(--muted); }
  .hero .big { font-size: 64px; margin: 16px 0; }
  .hero .big sup { font-size: 24px; }
  .hero .spark { border-radius: 0; height: 100px; }
  .hero .spark small { left: auto; right: 14px; bottom: auto; top: 0; border: 0; }
  .meta { margin: 12px 0; flex-wrap: wrap; --mdc-icon-size: 16px; }
  .goal { border-top: 1px solid var(--line); padding: 14px 0; }
  .goal > div { font-size: 24px; white-space: nowrap; }
  .goal small, .route small { display: block; font-size: 12px; }
  .next { text-align: end; font-size: 13px; --mdc-icon-size: 15px; }
  .goal > div { flex: none; }
  .adjust button[data-more] { flex: 2; color: var(--ink); }
  .modes { flex-wrap: wrap; margin-top: 8px; }
  .modes button { padding: 9px 6px; }
  .route { gap: 14px; width: calc(100% + 12px); margin: 0 -6px; padding: 10px 6px; border-radius: 9px; text-align: start; }
  .route .state { color: var(--muted); max-width: 45%; font-size: 13px; overflow-wrap: anywhere; }
  .route .what { overflow-wrap: anywhere; }
  .route > ha-icon:last-child { color: var(--muted); --mdc-icon-size: 17px; }
  .picker { position: relative; cursor: pointer; }
  .picker:hover { background: var(--soft); }
  .picker:focus-within { outline: 2px solid var(--accent); }
  .picker select { position: absolute; inset: 0; width: 100%; opacity: 0; cursor: pointer; }
  .route input[type=range] { appearance: none; display: block; height: 6px; margin: 12px 0 6px; padding: 0; border: 0;
    border-radius: 3px; background: var(--idle); cursor: pointer; }
  .route input[type=range]::-webkit-slider-thumb { appearance: none; width: 18px; height: 18px; border-radius: 50%; background: var(--accent); }
  .route input[type=range]::-moz-range-thumb { width: 18px; height: 18px; border: 0; border-radius: 50%; background: var(--accent); }
  .route input[type=range]:disabled { cursor: default; opacity: .38; }
  .auto-switch { flex: none; gap: 8px; padding: 4px 6px; margin-inline-end: -6px; border-radius: 8px; }
  .divider { border-top: 1px solid var(--line); margin: 6px 0; }
  .list h2 { margin-bottom: 6px; }
  .timeline { position: relative; margin: 10px 0 2px; height: 9px; border-radius: 6px; background: var(--idle); }
  .timeline i { height: 100%; position: absolute; border-radius: 5px; border: 1px solid var(--tone);
    background: color-mix(in srgb, var(--tone) 32%, transparent); }
  .timeline b { position: absolute; height: 19px; width: 2px; top: -5px; background: var(--text); }
  .times { display: flex; justify-content: space-between; color: var(--muted); font-size: 11px; }
  .plan-head { gap: 14px; flex-wrap: wrap; }
  .plan-head .what { min-width: 160px; overflow-wrap: anywhere; }
  .tools { margin: 0 0 16px; flex-wrap: wrap; gap: 16px; }
  .tools .range button { min-width: 60px; }
  .tools small { --mdc-icon-size: 16px; }
  .analytics-tools { margin-bottom: 20px; }
  .analytics-tools .range { width: min(365px,100%); }
  .analytics-tools .range button { padding: 7px 8px; }
  .calendar { font-size: 13px; color: var(--muted); padding: 6px; gap: 18px; border-radius: 8px; }
  .menus { margin-left: auto; gap: 8px; }
  .menus label { position: relative; background: none; font-weight: 500; }
  .menus label:focus-within { outline: 2px solid var(--accent); }
  .menus label:hover { background: var(--soft); }
  .menus select { position: absolute; inset: 0; width: 100%; opacity: 0; }
  .info { width: 23px; height: 23px; --mdc-icon-size: 16px; }
  .summary-grid { display: grid; grid-template-columns: minmax(280px,1.36fr) repeat(var(--tiles),minmax(0,1fr)); gap: 10px; margin-top: 14px; }
  .summary-grid.mixed { grid-template-columns: repeat(auto-fit,minmax(175px,1fr)); }
  .summary-grid.mixed .comfort { grid-column: span 2; }
  .summary-grid .run { min-height: 152px; padding: 14px; gap: 4px; }
  .summary-grid .run small { font-size: 12px; overflow-wrap: anywhere; }
  .summary-grid .run strong { font-size: 22px; }
  .summary-grid .run svg, .price-bar { height: 10px; margin-top: auto; border-radius: 5px; }
  .fan-run { --tone: #9b78d4; }
  .price-run { --tone: var(--muted); }
  .price-bar { display: flex; gap: 2px; overflow: hidden; }
  .price-bar i { background: var(--tone); }
  .cheap { --tone: var(--green); }
  .normal { --tone: var(--muted); }
  .expensive { --tone: var(--danger); }
  .price-run .legend { justify-content: start; font-size: 10px; margin-top: 0; gap: 8px; color: var(--muted); }
  .price-run .legend span { gap: 4px; }
  .price-run .legend span::before, .summary-grid .comfort i { border-radius: 2px; }
  .summary-grid .comfort { gap: 18px; padding-right: 8px; }
  .summary-grid .comfort small { text-wrap: balance; }
  .summary-grid .ring { width: 130px; height: 130px; }
  .ring::before { content: ""; position: absolute; inset: 0; background: var(--fill); border-radius: 50%;
    mask: radial-gradient(closest-side, transparent calc(100% - 13px), #000 calc(100% - 12px)); }
  .history .tick { border-top-style: solid; }
  .history .chart { margin: 10px 12px 34px 56px; }
  .history .chart small { margin: 3px 0; font-size: 11px; }
  .history .plot > div:not(.cursor,.selection) { box-shadow: inset -1px 0 var(--line); }
  .history .temp-chart { height: 256px; }
  .history .sub-chart:not(.fan) { height: 70px; }
  .history .tick span { white-space: nowrap; right: calc(100% + 7px); }
  .history .tick span, .history .axis span { color: var(--text); }
  .history .chart.priced { margin-left: 62px; }
  .comfort { gap: 20px; }
  .comfort .row { margin: 4px 0; font-size: 13px; }
  .comfort i, .legend span::before { width: 9px; height: 9px; border-radius: 50%; background: var(--tone, var(--text)); }
  .green { --tone: var(--green); }
  .comfort small { font-size: 12px; }
  .ring { position: relative; flex: none; width: 122px; height: 122px; padding: 11px; border-radius: 50%; }
  .ring div { height: 100%; display: grid; align-content: center;
    justify-items: center; font-size: 29px; font-weight: 300; }
  .ring small { font-size: 11px; text-align: center; font-weight: 400; }
  .run { display: flex; flex-direction: column; gap: 5px; border: 1px solid var(--line); padding: 12px; border-radius: 9px; }
  .run strong { font-size: 24px; font-weight: 400; }
  .run ha-icon { color: var(--tone); --mdc-icon-size: 17px; }
  .run svg { height: 14px; width: 100%; background: var(--soft); margin-top: auto; }
  .boiler > button.row { width: 100%; border-radius: 6px; }
  .boiler .comfort { margin: 18px 0; }
  .boiler .comfort strong { font-size: 18px; font-weight: 500; }
  .boiler .comfort p { font-size: 14px; margin-top: 4px; }
  .boiler .comfort ha-icon { color: var(--tone); }
  .boiler .ring { text-align: center; }
  .boiler .ring:hover { background: transparent; }
  .burner-stats .thermal { grid-template-columns: repeat(2, minmax(0, 1fr)); margin-top: 14px; }
  .burner-stats small { overflow-wrap: anywhere; }
  .boiler-tiles { display: flex; gap: 12px; flex-wrap: wrap; }
  .boiler-tiles .run { flex: 1 1 120px; }
  .boiler-tiles:not(:empty) + .route { margin-top: 12px; }
  .legend.circuit { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 116px), 1fr)); gap: 8px; }
  .circuit .delta { --tone: var(--delta); }
  .circuit > * { padding: 8px; font-size: 21px; border-radius: 8px; }
  .circuit span, .circuit small { display: flex; color: var(--muted); font-size: 13px; }
  .chart { margin: 14px 12px 40px 50px; }
  .chart small { font-size: 12px; display: block; margin: 9px 0; }
  .plot { position: relative; touch-action: pan-y; cursor: crosshair; user-select: none; }
  .temp-chart, .sub-chart { height: 260px; position: relative; background-image: var(--grid); }
  .sub-chart { height: 76px; }
  .sub-chart.fan { height: 15px; }
  .chart small ha-icon { --mdc-icon-size: 14px; }
  .zoom-hint { margin: 10px 0 0; font-size: 12px; text-align: center; }
  .dates[hidden] { display: none; }
  .dates { display: flex; gap: 8px; align-items: end; flex-wrap: wrap; margin: 12px 0; }
  .dates label { font-size: 12px; color: var(--muted); flex: 0 1 160px; }
  .dates input[type=date], form select { padding: 7px; color: var(--text); font-size: 14px; color-scheme: inherit; }
  form select { width: 100%; display: block; border: 1px solid var(--line); background: var(--surface); margin-top: 6px; }
  .older { display: flex; margin: 10px auto 0; }
  .smart .reading { gap: 32px; flex-wrap: wrap; margin: 14px 0; }
  .smart .what { flex: 1 1 250px; max-width: 560px; }
  .smart p { font-size: 13px; margin-bottom: 8px; }
  .smart b { font-weight: 500; }
  .thermal { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 185px),1fr)); gap: 10px; }
  .thermal strong { font-size: 21px; }
  option { background: var(--surface); color: var(--text); }
  .switch { width: 44px; height: 24px; flex: none; border-radius: 20px; border: 1px solid var(--muted); padding: 2px; }
  .switch::before { content: ""; display: block; width: 18px; height: 18px; background: var(--muted); border-radius: 50%; }
  [aria-checked=true] .switch { background: color-mix(in srgb, var(--accent) 16%, transparent); border-color: var(--accent); }
  [aria-checked=true] .switch::before { background: var(--accent); margin-left: auto; }
  .setpoint { justify-content: start; gap: 5px; }
  .setpoint .icon-button { width: 28px; height: 28px; --mdc-icon-size: 17px; }
  .setpoint button:disabled { opacity: .38; cursor: default; }
  .swap { display: inline-grid; justify-items: center; }
  .swap > * { grid-area: 1 / 1; }
  .swap > .sizer { visibility: hidden; }
  .goal .next { overflow-wrap: anywhere; }
  .insights .reading { gap: 8px; margin: 12px 0; font-size: 13px; }
  .insights .reading > div:first-child { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; width: 100%; }
  .insights .big { font-size: 28px; letter-spacing: -.5px; }
  .insights p { margin: 0 0 0 auto; }
  .insights .thermal { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 8px; }
  .insights .run { padding: 9px; }
  .insights .run small { font-size: 12px; }
  .insights .run strong { font-size: 17px; }
  .hero .adjust { margin-top: 8px; flex-wrap: wrap; }
  .hero .adjust button { flex: 1 1 auto; padding: 8px 6px; }
  @container (max-width: 560px) {
    .dates label { flex: 1 1 115px; }
    .dates input[type=date] { font-size: 12px; padding: 6px 3px; }
    .thermal { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 6px; }
    .thermal .run { padding: 8px; }
    .thermal strong { font-size: 16px; }
    .smart .reading { gap: 10px; }
    .sub-chart { height: 62px; }
    .zoom-hint { display: none; }
    .hero .goal { flex-wrap: wrap; }
    .goal .next { text-align: start; }
  }

  .plot svg { position: absolute; inset: 0; width: 100%; height: 100%; }
  .legend { justify-content: center; gap: 14px; display: flex; flex-wrap: wrap; margin-top: 14px; font-size: 12px; }
  .legend span { display: flex; align-items: center; gap: 6px; }
  .legend span::before { content: ""; }
  .selection { position: absolute; inset-block: 0; pointer-events: none; background: color-mix(in srgb, var(--accent) 16%, transparent); }
  .rhythm-bar { margin: 6px 0 14px; flex-wrap: wrap; }
  .rhythm-bar button { padding: 6px 10px; }
  main:has(.rhythm-days) { overflow-anchor: none; }
  .rhythm-days { overflow-y: auto; overflow-anchor: none; max-height: 161px; scrollbar-width: thin; }
  .heat-row { display: grid; width: 100%; grid-template-columns: 68px repeat(24, minmax(0, 1fr)) 56px; align-items: center; gap: 3px; margin-top: 3px; }
  .heat-row span { display: block; height: 20px; border-radius: 3px; }
  .heat-row small { white-space: nowrap; font-size: 12px; text-align: end; }
  .heat-row small:first-child { text-align: start; }
  .heat-row[aria-pressed=true] small:first-child { color: var(--ink); border-inline-start: 2px solid var(--accent); padding-left: 6px; border-radius: 4px; background: color-mix(in srgb, var(--accent) 12%, transparent); }
  .heat-row .has-fan { display: grid; place-items: center; }
  .heat-row .has-fan::after, .legend .fan-key::before { content: ""; width: 4px; height: 4px; background: var(--text);
    border-radius: 50%; box-shadow: 0 0 0 1px var(--surface); }
  .heat-row span.gap, .rhythm-legend .gap::before { background: repeating-linear-gradient(135deg, var(--line) 0 1px, transparent 1px 4px); }
  .legend.rhythm-legend { justify-content: start; }
  .rhythm-legend span::before { border-radius: 2px; width: 11px; height: 11px; }
  .legend.rhythm-legend .fan-key::before { width: 5px; height: 5px; border-radius: 50%; }
  .legend .idle::before { background: var(--idle); border: 1px solid var(--line); }
  .rhythm-help { margin-top: 8px; font-size: 12px; }
  .heat-row span:hover { outline: 1px solid var(--text); }
  .heat-row.hours small:not(:first-child) { grid-column: span 6; text-align: start; }
  @container (max-width: 930px) {
    .summary-grid { grid-template-columns: repeat(var(--tiles),minmax(0,1fr)); }
    .comfort { grid-column: 1 / -1; }
  }
  @container (max-width: 800px) {
    .overview { grid-template-columns: 1fr; }
    nav, .wrap { --gutter: 14px; }
    .choices { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
    .choices button { flex: none; }
    .temp-chart { height: 190px; }
    .plan-head .range { flex: auto; }
  }
  @container (max-width: 560px) {
    .stack, .grid, .overview, .summary-grid { gap: 12px; }
    nav, .wrap { --gutter: 12px; }
    .badge { font-size: 12px; padding: 6px 9px; }
    .axis span:nth-child(even) { display: none; }
    .legend { gap: 8px; font-size: 11px; }
    .tools { gap: 8px; }
    .tools .range { width: 100%; }
    .analytics-tools .range button { min-width: 0; padding-inline: 2px; }
    .menus { margin-left: 0; flex-wrap: wrap; }
    .menus .badge { gap: 4px; padding-inline: 8px; }
    .summary-grid, .summary-grid.mixed { grid-template-columns: 1fr 1fr; }
    .summary-grid .run { padding: 10px; min-height: 126px; }
    .summary-grid .run:last-child:nth-child(even) { grid-column: 1 / -1; }
    .summary-grid .ring { width: 100px; height: 100px; }
    .summary-grid .comfort { gap: 10px; padding: 0; }
    .history .temp-chart { height: 190px; }
    .history .chart, .history .chart.priced { margin-inline: 44px 6px; }
    .history .axis span { font-size: 10px; }
    .chart { margin-left: 33px; }
    .chart .tick span { font-size: 10px; right: calc(100% + 5px); }
    .heat-row { grid-template-columns: 46px repeat(24, minmax(0, 1fr)) 34px; gap: 2px; }
    .heat-row small { font-size: 10px; white-space: normal; }
    .comfort { gap: 12px; }
    .ring { width: 96px; height: 96px; padding: 8px; }
    .comfort .row { gap: 5px; }
    .ring div { font-size: 22px; }
    .route { gap: 10px; }
    .range button { padding-inline: 6px; }
  }

  @container (max-width: 315px) {
    .actions button { flex-direction: column; font-size: 12px; }
    .big { font-size: 39px; }
    .row.humidity { font-size: 12px; }
    .reading { gap: 4px; }
  }
  @media (max-width: 800px) {
    .toolbar { padding: 0 10px; }
    nav button { padding: 0 10px; font-size: 13px; }
    nav ha-icon { display: none; }
  }
`;

/** Whether a connection reaches the unit now: its source device's climate
 * entity is available. */
function up(hass, connection) {
  const climate = connection.entities.climate;
  return !!climate && !unavailable(hass.states[climate]) && hass.states[climate].state !== "unknown";
}

/** The preferred connection for a feature: the first, in the integration's
 * order of preference, that reaches the unit with that feature available;
 * else the first that reaches it; else the first that has it. Every
 * connection keeps running: this only picks what to show. */
function best(hass, unit, key) {
  const having = unit.connections.filter((connection) => !key || connection.entities[key]);
  const working = (connection) => !key || !unavailable(hass.states[connection.entities[key]]);
  return having.find((connection) => up(hass, connection) && working(connection))
    ?? having.find((connection) => up(hass, connection))
    ?? having[0] ?? null;
}

/** A unit's OpenTherm boiler device, as its preferred connection's integration lists it. */
function boilerOf(hass, unit) {
  const used = best(hass, unit);
  const id = used?.boiler_device_id ?? unit.connections.find((connection) => connection.boiler_device_id)?.boiler_device_id;
  return id && hass.devices?.[id] ? id : null;
}

/** A unit's paired Nest Temperature Sensors, each once by its serial number: the
 * preferred connection's device for it, else another connection's. */
function sensorsOf(hass, unit) {
  const used = best(hass, unit);
  const connections = [used, ...unit.connections.filter((c) => c !== used)].filter(Boolean);
  const groups = new Map();
  for (const sensor of connections.flatMap((c) => c.sensors ?? [])) {
    if (!hass.devices?.[sensor.device_id]) continue;
    const key = sensor.serial?.toLowerCase() || sensor.device_id;
    if (!groups.has(key)) groups.set(key, { ...sensor, ids: [] });
    groups.get(key).ids.push(sensor.device_id);
  }
  return [...groups.values()].sort((a, b) => (a.name ?? "").localeCompare(b.name ?? ""));
}

function known(state) {
  return !unavailable(state) && state.state !== "unknown";
}

const isWeather = (id) => id.startsWith("weather.");

/** A unit's entity for a feature, over its preferred connection for it. */
function entityOf(hass, unit, key) {
  return best(hass, unit, key)?.entities[key];
}

function navigate(path) {
  history.pushState(null, "", path);
  window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
}

class Unfr0zenPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._units = null;
    const query = new URLSearchParams(location.search);
    this._picked = query.get("thermostat");
    const tab = query.get("tab");
    this._tab = ["heating", "hot_water"].includes(tab) ? "schedules" : tab === "overview" ? "status"
      : tab ?? (this._picked ? "status" : "thermostats");
    this._hours = 24;
    this._boilerHours = 6;
    this._days = 7;
    this._pendingWeeks = new Map();
    this._asked = new Map();
    this._plan = query.get("plan") ?? tab;
    // Set on the element before it was defined, these hide the setters below.
    for (const name of ["hass", "narrow"]) {
      if (Object.prototype.hasOwnProperty.call(this, name)) {
        const value = this[name];
        delete this[name];
        this[name] = value;
      }
    }
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    modulesLoaded.then(() => cards?.useLanguage(hass.locale?.language ?? hass.language)).then(() => {
      if (!cards) return this._render();
      if (this._language !== cards.language) {
        this._language = cards.language;
        this._render();
      }
    });
    // A registry change can add, remove, rename or move a unit and its entities. A reconnect keeps
    // unchanged registries, so a list the dropped connection cut off loads again once it is back.
    if (first) this._preferences();
    if (first || this._offline && hass.connected || hass.entities !== this._entities || hass.devices !== this._devices) {
      this._entities = hass.entities;
      this._devices = hass.devices;
      this._load();
    }
    this._render();
  }

  set narrow(narrow) {
    this._narrow = narrow;
    this._render();
  }

  connectedCallback() {
    this._timer = setInterval(() => this._render(), 60000);
    this._render();
    if (this._listening) return;
    this._listening = true;
    const root = this.shadowRoot;
    root.addEventListener("change", (event) => {
      if (event.target.matches(".analytics-menu")) {
        const action = event.target.value;
        event.target.value = "";
        if (action === "sources") this._sourcePicker();
        else if (action === "smart") root.querySelector(".smart")?.scrollIntoView({ block: "start" });
        else if (action) this._download(action);
      }
      if (event.target.matches(".sensor-picker")) this._command(event.target.dataset.entity, "select_option", { option: event.target.value });
      if (event.target.matches(".setting")) this._choose(event.target);
      if (event.target.name === "from") event.target.form.elements.to.min = event.target.value;
    });
    root.addEventListener("wheel", (event) => this._wheel(event), { passive: false });
    root.addEventListener("submit", (event) => this._submit(event));
    root.addEventListener("input", (event) => {
      if (event.target.matches(".search")) {
        this._shop.query = event.target.value;
        this._themePage(this._unit);
      }
      // The brightness shown follows the slider while it moves; the change sets it.
      if (event.target.matches("input[type=range].setting")) {
        event.target.previousElementSibling.textContent = this._number(+event.target.value) + "%";
      }
    });
    root.addEventListener("pointerdown", (event) => this._startBlock(event));
    root.addEventListener("pointermove", (event) => this._moveBlock(event));
    root.addEventListener("pointerup", (event) => this._endBlock(false, event));
    root.addEventListener("pointercancel", (event) => this._endBlock(true, event));
    root.addEventListener("click", (event) => this._click(event));
    for (const type of ["pointermove", "pointerdown", "pointerup"]) {
      root.addEventListener(type, (event) => this._inspect(event));
    }
    root.addEventListener("pointercancel", () => {
      this._anchor = null;
      const selection = root.querySelector(".selection");
      if (selection) selection.hidden = true;
    });
    root.addEventListener("pointerout", (event) => {
      if (event.target.closest(".plot") && !event.relatedTarget?.closest?.(".plot")) {
        const cursor = root.querySelector(".cursor");
        if (cursor) cursor.hidden = true;
      }
    });
    root.addEventListener("focusout", (event) => {
      if (event.target.matches?.(".rename")) this._saveName(this._unit, event.target.value);
    });
    root.addEventListener("keydown", (event) => {
      if (!event.target.matches?.(".rename")) return;
      if (event.key === "Enter") this._saveName(this._unit, event.target.value);
      else if (event.key === "Escape") {
        this._renaming = null;
        this._render();
      }
    });
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    clearTimeout(this._askedTimer);
  }

  // Pairing is a per-user display preference. The grid import price is usable
  // automatically only when the Energy dashboard identifies a single source.
  async _preferences() {
    const hass = this._hass;
    const [stored, energy] = await Promise.all([
      hass.callWS({ type: "frontend/get_user_data", key: "unfr0zen_history" }).catch(() => null),
      hass.config.components.includes("energy") ? hass.callWS({ type: "energy/get_prefs" }).catch(() => null) : null,
    ]);
    const prices = new Set((energy?.energy_sources ?? []).filter((item) => item.type === "grid")
      .map((item) => item.entity_energy_price).filter(Boolean));
    this._energyPrice = prices.size === 1 ? [...prices][0] : null;
    this._sources ??= stored?.value ?? {};
    this._render();
  }

  async _discover() {
    const hass = this._hass;
    const links = this._units.flatMap((unit) => unit.connections);
    const devices = new Set(links.map((c) => c.device_id).filter(Boolean));
    const boilers = new Set(links.map((c) => c.boiler_device_id).filter(Boolean));
    const ids = Object.values(hass.entities ?? {}).filter((e) =>
      devices.has(e.device_id) && (/^(switch|number|binary_sensor|select)\./.test(e.entity_id) ||
        ["timestamp", "temperature", "humidity"].includes(hass.states[e.entity_id]?.attributes.device_class))
      || boilers.has(e.device_id) && e.entity_id.startsWith("sensor.") && !e.entity_category);
    const entries = ids.length ? await hass.callWS({
      type: "config/entity_registry/get_entries", entity_ids: ids.map((e) => e.entity_id),
    }).catch(() => ({})) : {};
    const controls = {
      fan_running: "Fan", preconditioning_active: "Early-On active",
      time_to_target: "Time to temperature", current_temperature: "Temperature", current_humidity: "Humidity",
      schedule_enabled: "Schedule", preconditioning_enabled: "Early-On", radiant_control_enabled: "True Radiant",
      hold: "Timed hold", away_temperature_low: "Eco heat temperature", away_temperature_high: "Eco cool temperature",
      paired_sensor: "Temperature sensor",
    };
    const outdoors = [];
    for (const entry of Object.values(entries)) {
      if (!entry) continue;
      if (boilers.has(entry.device_id) && entry.unique_id?.endsWith("_opentherm_outdoor_temperature")) {
        outdoors.push(entry.entity_id);
        continue;
      }
      if (!devices.has(entry.device_id)) continue;
      for (const [key, name] of Object.entries(controls)) {
        const unique = entry.unique_id?.replace(/_zigbee2mqtt$/, "");
        if (!unique?.endsWith("_" + key) && entry.original_name !== name && !entry.original_name?.endsWith("(" + name + ")")) continue;
        const domain = ["fan_running", "preconditioning_active"].includes(key) ? "binary_sensor." : key.startsWith("away_") ? "number." : key === "time_to_target" || key.startsWith("current_") ? "sensor." : key === "paired_sensor" ? "select." : "switch.";
        if (!entry.entity_id.startsWith(domain)) continue;
        for (const link of links) if (link.device_id === entry.device_id) link.entities[key] = entry.entity_id;
      }
    }
    this._outdoor = outdoors.length === 1 ? outdoors[0] : null;
  }

  // A boiler without an outdoor sensor leaves its reading unknown; the only weather entity stands in.
  // An unavailable reading is only offline and keeps its history.
  _autoSource(key) {
    if (key === "price") return this._energyPrice;
    const boiler = this._hass.states[this._outdoor];
    if (boiler && boiler.state !== "unknown") return this._outdoor;
    const weather = Object.keys(this._hass.states).filter(isWeather);
    return weather.length === 1 ? weather[0] : null;
  }

  _source(key) {
    const selected = this._sources?.[key] ?? "auto";
    const id = selected === "auto" ? this._autoSource(key) : selected;
    return id && this._hass.states[id];
  }

  _sourceUnit(key) {
    const { unit_of_measurement: unit, temperature_unit: degrees } = this._source(key)?.attributes ?? {};
    return unit ?? degrees ?? "";
  }

  _outdoorText() {
    const state = this._source("outdoor");
    if (!known(state)) return "";
    if (!isWeather(state.entity_id)) return this._hass.formatEntityState(state);
    const { temperature } = state.attributes;
    return Number.isFinite(temperature) ? `${this._number(temperature)} ${this._sourceUnit("outdoor")}` : "";
  }

  _sourcePicker() {
    const field = (key, word) => {
      const selected = this._sources?.[key] ?? "auto";
      const auto = this._hass.states[this._autoSource(key)];
      const option = (id, name) => `<option value="${escapeHtml(id)}" ${selected === id ? "selected" : ""}>${escapeHtml(name)}</option>`;
      const options = Object.values(this._hass.states).filter((s) => {
        const { device_class, unit_of_measurement: unit } = s.attributes;
        if (key === "outdoor" && isWeather(s.entity_id)) return true;
        if (!/^(sensor|number|input_number)\./.test(s.entity_id)) return false;
        if (key === "outdoor") return device_class === "temperature" && s.entity_id.startsWith("sensor.");
        return s.entity_id === this._energyPrice || (/\/\s*(?:[mk]?wh)$/i.test(unit) && !/co2|co₂|^g\//i.test(unit));
      }).sort((a, b) => a.entity_id.localeCompare(b.entity_id));
      return `<label>${label(word)}
        <select name="${key}">${option("auto", [t("panel_auto"), auto?.attributes.friendly_name || auto?.entity_id].filter(Boolean).join(" · "))}
          ${option("", t("off"))}
          ${selected && selected !== "auto" && !options.some((s) => s.entity_id === selected) ? option(selected, selected + " · " + t("unavailable")) : ""}
          ${options.map((s) => option(s.entity_id, [s.attributes.friendly_name, s.entity_id, s.attributes.unit_of_measurement].filter(Boolean).join(" · "))).join("")}
        </select></label>`;
    };
    this._dialog(t("panel_sources"), field("price", "panel_price") + field("outdoor", "panel_outdoor")
      + `<p>${label("panel_read_only")}</p>`, "sources", "save");
  }

  async _saveSources(form) {
    const value = { price: form.elements.price.value, outdoor: form.elements.outdoor.value };
    await this._hass.callWS({ type: "frontend/set_user_data", key: "unfr0zen_history", value });
    this._sources = value;
    this._render();
  }

  async _load() {
    if (this._fetching) {
      this._again = true;
      return;
    }
    this._fetching = true;
    try {
      this._units = (await this._hass.callWS({ type: "unfr0zen/thermostats" })).thermostats;
      await this._discover();
      this._error = null;
      this._offline = false;
    } catch (err) {
      this._error = errorText(err);
      // home-assistant-js-websocket's ERR_CONNECTION_LOST: the socket closed, as when a hidden tab is suspended.
      this._offline = err?.error?.code === 3;
    } finally {
      this._fetching = false;
    }
    if (this._again) {
      this._again = false;
      return this._load();
    }
    this._render();
  }

  get _unit() {
    return this._units?.find((unit) => unit.key === this._picked);
  }

  _supports(unit, tab) {
    const has = (key) => entityOf(this._hass, unit, key);
    switch (tab) {
      case "analytics": return !!has("climate");
      case "schedules": return !!(has("heating") || has("hot_water"));
      case "themes": return has("themes") && this._themed(unit);
      case "boiler": return !!boilerOf(this._hass, unit);
      case "sensors": return sensorsOf(this._hass, unit).length > 0;
      default: return true;
    }
  }

  _go(tab, key) {
    this._tab = tab;
    this._picked = key ?? this._picked;
    if (tab === "thermostats") this._picked = null;
    else if (!this._unit || !this._supports(this._unit, tab)) {
      this._picked = this._units.find((unit) => this._supports(unit, tab))?.key;
    }
    this._remember();
    this._render();
  }

  /** Whether the unit's firmware has themes: its select lists some, or the
   * installer reports them. Kept once seen, while the unit is unavailable. */
  _themed(unit) {
    const attributes = this._hass.states[entityOf(this._hass, unit, "themes")]?.attributes ?? {};
    if (attributes.theme_inventory || attributes.options?.length) (this._themes ??= new Set()).add(unit.key);
    return !!this._themes?.has(unit.key);
  }

  _remember() {
    const query = new URLSearchParams(location.search);
    if (this._picked) query.set("thermostat", this._picked);
    else query.delete("thermostat");
    query.set("tab", this._tab);
    if (this._tab === "schedules" && ["heating", "hot_water"].includes(this._plan)) query.set("plan", this._plan);
    else query.delete("plan");
    history.replaceState(history.state, "", `${location.pathname}?${query}`);
  }

  _headHtml(unit) {
    const choices = this._units.filter((other) => this._supports(other, this._tab));
    const chips = choices.map((other) => {
      const state = this._hass.states[entityOf(this._hass, other, "climate")];
      const temp = unavailable(state) ? null : state.attributes.current_temperature;
      const title = [other.name, other.area ?? other.serial].filter(Boolean).join(" · ");
      return `<button class="badge" data-unit="${escapeHtml(other.key)}" data-tab="${this._tab}"
        title="${escapeHtml(title)}" aria-pressed="${unit === other}">
        ${icon("mdi:thermostat")}${escapeHtml(other.name)} <b>${temp != null ? this._number(temp) + "°" : "—"}</b></button>`;
    }).join("");
    const tools = this._tab === "analytics" ? this._analyticsTools()
      : this._tab === "sensors" ? this._rangeTools(this._hours) : "";
    return `<div class="choices">${chips}</div>${tools}`;
  }

  _rangeTools(selected) {
    const period = this._period;
    const start = this._window?.start ?? this._dates?.start ?? period.end - selected * 3600;
    const end = this._window?.end ?? period.end;
    const from = this._date(start), to = this._date(end);
    const dates = from === to ? `${from} · ${this._time(start)} – ${this._time(end)}` : `${from} – ${to} · ${this._time(end)}`;
    const range = [6, 24, 48, 168].map((hours) => {
      const value = hours === 168 ? t("panel_week") : hours === 48 ? t("panel_days", { n: 2 }) : t("duration_hours", { h: hours });
      return `<button data-hours="${hours}" aria-pressed="${!this._dates && !this._window && hours === selected}">${escapeHtml(value)}</button>`;
    }).join("");
    return `<div class="row tools"><div class="range">${range}</div>
      <small class="row">${icon("mdi:calendar-range")}${dates}</small>
      ${this._window ? `<button class="icon-button" data-hours="${selected}" aria-label="${label("back")}">${icon("mdi:restore")}</button>` : ""}</div>`;
  }

  _analyticsRange(end) {
    if (this._window) return this._window;
    if (this._dates) return { start: this._dates.start, end };
    const tz = this._hass.config.time_zone;
    const cached = this._range;
    if (cached?.end === end && cached.days === this._days && cached.tz === tz) return cached;
    const start = historyData.midnight(historyData.dateKey(end, tz), tz, 1 - this._days);
    this._range = { start: Math.min(start, end - 1), end, days: this._days, tz };
    return this._range;
  }

  _analyticsTools() {
    const { start, end } = this._analyticsRange(this._period.end);
    const twoDays = new Intl.NumberFormat(this._language, { style: "unit", unit: "day", unitDisplay: "long" }).format(2);
    const presets = [[1, t("panel_today")], [2, twoDays], [7, t("panel_week")], [30, t("panel_month")]];
    const buttons = presets.map(([days, name]) => `<button data-days="${days}"
      aria-pressed="${!this._dates && !this._window && this._days === days}">${escapeHtml(name)}</button>`).join("");
    const menu = (name, glyph, options) => `<label class="badge">${icon(glyph)}${label(name)}${icon("mdi:chevron-down")}
      <select class="analytics-menu" aria-label="${label(name)}"><option value="" hidden>${label(name)}</option>${options}</select></label>`;
    const available = this._visible?.series.length;
    const last = Math.max(start, end - 1);
    const date = this._date(start) + (this._date(start) === this._date(last) ? "" : " – " + this._date(last));
    const time = this._date(last) === this._date(end) ? ", " + this._time(end) : "";
    return `<div class="row tools analytics-tools">
      <div class="range">${buttons}</div>
      <button class="row calendar" data-calendar>${icon("mdi:calendar-range")}
        ${date}${time}</button>
      ${this._window ? `<button class="icon-button" data-unzoom aria-label="${label("back")}">${icon("mdi:restore")}</button>` : ""}
      <div class="row menus">
        ${menu("panel_measurements", "mdi:download", `<option value="history" ${available ? "" : "disabled"}>${label("panel_history")} · CSV</option>
          <option value="rhythm" ${available ? "" : "disabled"}>${label("panel_rhythm")} · CSV</option>`)}
        ${menu("panel_diagnostics", "mdi:stethoscope", `<option value="sources">${label("panel_sources")}</option>
          <option value="smart" ${this._visible?.smart ? "" : "disabled"}>${label("panel_smart")}</option>`)}
      </div></div>`;
  }

  _download(kind) {
    const data = this._visible;
    const date = (time) => historyData.dateKey(time, this._hass.config.time_zone);
    const iso = (time) => new Date(time * 1000).toISOString();
    const rows = [];
    if (kind === "rhythm") {
      rows.push(["date", "hour", "recorded_s", "heating_s", "cooling_s", "fan_s", "on_target_fraction"]);
      for (const day of data.stats.days.slice().reverse()) day.hours.forEach((hour, i) => {
        if (hour.recorded || hour.targeted || hour.fan != null) {
          rows.push([date(day.start), i, hour.recorded, hour.heating, hour.cooling, hour.fan, historyData.coverage(hour)]);
        }
      });
    } else {
      rows.push(["from_utc", "until_utc", "temperature", "target_low", "target_high", "humidity_pct", "action", "eco", "fan", "outdoor", "price"]);
      const sources = ["fan", "outdoor", "price"].map((key) => data[key]?.series ?? []);
      const indices = [0, 0, 0];
      for (const row of data.series) {
        for (let from = row.start; from < row.end;) {
          let until = row.end;
          const values = sources.map((series, i) => {
            while (series[indices[i]]?.end <= from) indices[i]++;
            const reading = series[indices[i]];
            if (!reading) return;
            until = Math.min(until, reading.start > from ? reading.start : reading.end);
            if (reading.start <= from) return reading.fan ?? reading.temp;
          });
          const action = /^[a-z_]+$/.test(row.action ?? "") ? row.action : "";
          rows.push([iso(from), iso(until), row.temp, row.low, row.high, row.humidity, action, row.eco, ...values]);
          from = until;
        }
      }
    }
    const csv = rows.map((row) => row.join(",")).join("\r\n");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    link.download = `unfr0zen-${kind}-${date(data.start)}.csv`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  _date(time, weekday = false) {
    return new Date(time * 1000).toLocaleDateString(this._language, {
      timeZone: this._hass.config.time_zone, day: "numeric", ...(weekday ? { weekday: "short" } : { month: "short" }),
    });
  }

  _name(unit) {
    return this._renaming === unit.key
      ? `<input class="rename" value="${escapeHtml(unit.name)}" aria-label="${label("panel_name")}" maxlength="100">`
      : `<div class="row"><h2 class="clip">${escapeHtml(unit.name)}</h2>
        ${this._hass.user?.is_admin ? `<button class="edit-name icon-button" data-rename aria-label="${label("panel_rename")}">${icon("mdi:pencil")}</button>` : ""}</div>`;
  }


  get _degrees() {
    return this._hass.config.unit_system.temperature;
  }

  _number(value) {
    return Number.isFinite(value) ? value.toLocaleString(this._language, { maximumFractionDigits: 1 }) : "—";
  }

  _target(low, high) {
    if (low == null) return "—";
    return `${this._number(low)}${high == null ? "" : "–" + this._number(high)} ${escapeHtml(this._degrees)}`;
  }

  _room(unit, index) {
    const climate = entityOf(this._hass, unit, "climate");
    const state = this._hass.states[climate];
    const online = !!climate && up(this._hass, best(this._hass, unit, "climate"));
    const a = online ? state.attributes : {};
    const action = a.hvac_action;
    const kind = !online ? "offline" : action === "cooling" ? "cooling"
      : ["heating", "preheating"].includes(action) ? "heating" : "";
    const status = !online ? t("unavailable") : action
      ? this._hass.formatEntityAttributeValue(state, "hvac_action") : this._hass.formatEntityState(state);
    const target = online && state.state !== "off" ? this._target(a.temperature ?? a.target_temp_low, a.target_temp_high) : "—";
    const key = escapeHtml(unit.key);
    const open = (tab) => `data-unit="${key}" data-tab="${tab}"`;
    const button = (tab, glyph, text) => `<button class="row" ${open(tab)}>${icon(glyph)}${label(text)}</button>`;
    const chart = this._chart(climate, index, true);
    return `<article class="box room ${kind}">
      <div class="row">
        <button class="row what" ${open("status")}>
          <span class="orb">${icon(online ? MODE_ICONS[state.state] ?? "mdi:thermostat" : "mdi:cloud-off-outline")}</span>
          <span class="clip"><span class="title clip">${escapeHtml(unit.name)}</span><small>${escapeHtml(unit.area ?? unit.serial)}</small></span>
        </button>
        <button class="activity row" ${open("status")}><span class="clip">${escapeHtml(status)}</span></button>
      </div>
      <div class="row reading">
        <span class="big">${this._number(a.current_temperature)}<sup>${escapeHtml(this._degrees)}</sup></span>
        <span class="what">${a.current_humidity != null ? `<span class="row humidity">${icon("mdi:water-percent")}${this._number(a.current_humidity)}%</span>` : ""}</span>
        <button class="target" ${online ? `data-more="${escapeHtml(climate)}"` : open("status")}>
          <small>${label("panel_target")}</small>${target}</button>
      </div>
      <button class="spark" ${open(climate ? "analytics" : "status")} aria-label="${label("panel_history")}">${chart}</button>
      <div class="actions">
        ${button("status", "mdi:tune-variant", "panel_controls")}
        ${this._supports(unit, "schedules") ? button("schedules", "mdi:calendar-clock-outline", "schedule") : ""}
        ${climate ? button("analytics", "mdi:chart-line", "panel_analytics") : ""}
      </div></article>`;
  }

  _listHtml() {
    const actions = this._units.map((unit) => {
      const connection = best(this._hass, unit);
      if (!connection || !up(this._hass, connection)) return "offline";
      const action = this._hass.states[connection.entities.climate].attributes.hvac_action;
      return action === "preheating" ? "heating" : action;
    });
    const count = (kind) => actions.filter((action) => action === kind).length;
    const badge = (glyph, key, value, tone = "accent") =>
      `<span class="badge" style="--tone:var(--${tone})">${icon(glyph)}${label(key)} <b>${value}</b></span>`;
    return `<div class="row summary">
      ${badge("mdi:thermostat", "panel_thermostats", this._units.length)}
      ${badge("mdi:fire", "heating", count("heating"), "heat")}
      ${badge("mdi:snowflake", "cooling", count("cooling"), "cool")}
      ${count("offline") ? badge("mdi:cloud-off-outline", "unavailable", count("offline"), "muted") : ""}
      </div><div class="grid">${this._units.map((unit, index) => this._room(unit, index)).join("")}</div>`;
  }

  _history(units, hours) {
    const ids = units.map((u) => entityOf(this._hass, u, "climate")).filter(Boolean);
    if (this._tab !== "analytics") return this._loadHistory(ids, hours);
    const extra = { price: this._source("price")?.entity_id, outdoor: this._source("outdoor")?.entity_id,
      fan: entityOf(this._hass, units[0], "fan_running") };
    return this._loadHistory(ids, hours, { extra, dates: this._dates });
  }

  _requestHistory(ids, start, end) {
    // Recorder stamps the carried state at query start. Keep it outside the sample window.
    if (ids.some((id) => id.startsWith("climate."))) start -= 1;
    return this._hass.callWS({
      type: "history/history_during_period", entity_ids: ids, significant_changes_only: false,
      start_time: new Date(start * 1000).toISOString(), end_time: new Date(end * 1000).toISOString(),
    });
  }

  async _periodHistory(period, start, end) {
    const price = period.extra?.price;
    if (!price) return this._requestHistory(period.ids, start, end);
    const [states, prices] = await Promise.all([
      this._requestHistory(period.ids.filter((id) => id !== price), start, end),
      this._requestHistory([price], start - historyData.PRICE_LOOKBACK, end).catch(() => ({})),
    ]);
    return { ...states, [price]: prices[price] ?? [] };
  }

  _climateData(result, period, start, end, older) {
    const { id, extra } = period;
    const series = historyData.intervals(result[id] ?? [], start, end);
    const previous = this._charts[id];
    if (older && !series.length) {
      period.exhausted = true;
      return;
    }
    // Let the default range roll at midnight unless the user scrolled back or selected an earlier day.
    const keep = previous?.start < start && (previous.paged || this._window?.start < start);
    const merge = (rows, cached) => older ? rows.concat(cached)
      : keep ? historyData.crop(cached, previous.start, start).concat(rows) : rows;
    const data = { start: keep ? previous.start : start, end: period.end, series: merge(series, previous?.series), extra: {} };
    data.paged = older || previous?.paged;
    for (const [name, source] of Object.entries(extra ?? {})) {
      if (!source) continue;
      let states = result[source] ?? [];
      if (isWeather(source)) states = states.map(({ lu, a }) => ({ lu, s: a?.temperature }));
      const rows = name === "price"
        ? historyData.priceIntervals(states, start, end, this._hass.config.time_zone)
        : historyData.measurementIntervals({ [name === "fan" ? "fan" : "temp"]: states }, start, end);
      data.extra[name] = merge(rows, previous?.extra[name]);
    }
    data.stats = historyData.analyse(data.series, this._hass.config.time_zone, this._degrees, data.extra.fan);
    this._charts[id] = data;
  }

  async _older() {
    const period = this._period;
    if (this.shadowRoot?.querySelector(".dates:not([hidden])") && !this._dates) return;
    if (this._tab !== "analytics" || !period?.extra || this._dates || period.loading || period.exhausted) return;
    const data = this._charts[period.id];
    if (!data) return;
    const tz = this._hass.config.time_zone;
    const end = data.start;
    const start = historyData.midnight(historyData.dateKey(end, tz), tz, -7);
    period.loading = true;
    const button = this.shadowRoot.querySelector("[data-older]");
    if (button) button.disabled = true;
    try {
      const result = await this._periodHistory(period, start, end);
      if (this._period !== period) return;
      this._climateData(result, period, start, end, true);
      period.retry = false;
    } catch {
      period.retry = true;
    } finally {
      period.loading = false;
      if (this._period === period) this._render();
    }
  }

  async _loadHistory(ids, hours, options = {}) {
    const { boiler, sensors, extra, dates } = options;
    const tz = this._hass.config.time_zone;
    const key = JSON.stringify([ids, options, hours, tz, this._degrees]);
    const now = Date.now() / 1000;
    const same = this._period?.key === key;
    if (same && (this._period.loading || now - this._period.requested < 300)) return;
    const end = dates ? Math.min(dates.end, now) : now;
    const start = dates ? dates.start : extra ? historyData.midnight(historyData.dateKey(end, tz), tz, -hours / 24) : end - 3600 * hours;
    if (!same) this._charts = {};
    const requested = [...new Set([...ids, ...Object.values(extra ?? {}).filter(Boolean)])];
    const period = { key, end, requested: now, id: ids[0], ids: requested, extra };
    if (same && extra) {
      period.exhausted = this._period.exhausted;
      period.retry = this._period.retry;
    }
    this._period = period;
    if (!ids.length) return;
    if (!this._hass.config.components.includes("history")) {
      period.failed = true;
      return;
    }
    period.loading = true;
    try {
      const result = await this._periodHistory(period, start, end);
      if (this._period !== period) return;
      if (boiler) {
        const streams = Object.fromEntries(Object.entries(boiler).map(([key, id]) => [key, result[id] ?? []]));
        period.series = historyData.measurementIntervals(streams, start, end);
      } else if (extra) {
        this._climateData(result, period, start, end, false);
      } else {
        for (const id of ids) {
          const series = sensors ? historyData.measurementIntervals({ temp: result[id] ?? [] }, start, end)
            : historyData.intervals(result[id] ?? [], start, end);
          const graph = sensors ? null : historyData.plot(series, start, end);
          const stats = !sensors && ids.length === 1 ? historyData.analyse(series, tz, this._degrees) : null;
          this._charts[id] = { graph, stats, series, start, end };
        }
      }
    } catch {
      if (this._period !== period) return;
      this._charts = {};
      period.failed = true;
    }
    period.loading = false;
    this._render();
  }

  _time(seconds, date = false) {
    return new Intl.DateTimeFormat(this._language, {
      timeZone: this._hass.config.time_zone,
      ...(date ? { weekday: "short" } : { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }),
    }).format(seconds * 1000);
  }

  _chart(id, index, mini) {
    const data = this._charts[id];
    const graph = data?.graph;
    if (!graph) {
      const key = this._period.failed ? "panel_history_error" : !id || data ? "panel_no_history" : "themes_loading";
      return `<div class="empty">${label(key)}</div>`;
    }
    return this._trace(data, mini, index);
  }

  _trace(data, mini = false, index = 0) {
    const g = data.graph;
    const path = (d, color, width, extra = "") =>
      `<path d="${d}" stroke="${color}" stroke-width="${width}" vector-effect="non-scaling-stroke" ${extra}/>`;
    const svg = (body) => `<svg viewBox="0 0 1000 100" preserveAspectRatio="none" fill="none" aria-hidden="true">${body}</svg>`;
    const line = path(g.line, mini ? "currentColor" : data.sensor ? "var(--accent)" : data.boiler ? "var(--heat)" : "var(--text)", mini ? 1.8 : 1.6, 'stroke-linejoin="round"');
    const target = path(g.target, mini ? "var(--muted)" : "var(--green)", 1.6, 'stroke-dasharray="5 4" opacity=".85"');
    if (mini) {
      return svg(`<defs><linearGradient id="fade${index}" x2="0" y2="1">
        <stop stop-color="currentColor" stop-opacity=".26"/><stop offset="1" stop-color="currentColor" stop-opacity=".015"/>
      </linearGradient></defs><path d="${g.fill}" fill="url(#fade${index})"/>${target}${line}`)
        + `<small>${escapeHtml(t("duration_hours", { h: 6 }))}</small>`;
    }
    const ticks = (min, max, count, unit, format = (n) => this._number(n)) => Array.from({ length: count + 1 }, (_, i) =>
      `<div class="tick" style="top:${100 * i / count}%"><span>${format(max - i * (max - min) / count)}${unit}</span></div>`).join("");
    const span = data.end - data.start;
    const week = data.stats && span > 3 * 86400 && span <= 7 * 86400 + 3600;
    const marks = week ? data.stats.days.map((day) => day.start).reverse()
      : Array.from({ length: 7 }, (_, i) => data.start + i * span / 6);
    const position = (time) => (time - data.start) * 100 / span + "%";
    const axis = marks.map((time) => {
      const text = span > 7 * 86400 + 3600 ? this._date(time) : this._time(time, span > 3 * 86400);
      return `<span style="left:${position(time)}">${text}</span>`;
    }).join("");
    const grid = marks.map((time) => `linear-gradient(to right, transparent ${position(time)}, var(--soft) ${position(time)} calc(${position(time)} + 1px), transparent 0)`).join(",");
    const attr = data.sensor ? `data-sensor="${escapeHtml(data.sensor)}"` : "";
    const back = data.boiler ? path(g.returnLine, "var(--cool)", 1.6) : "";
    const active = path(g.heating, "var(--heat)", 12) + path(g.cooling, "var(--cool)", 12) + path(g.eco, "var(--good)", 4);
    const humidity = g.humidity ? `<small class="humidity">${label("panel_humidity")} (%)</small><div class="sub-chart">
      ${ticks(g.dry, g.damp, 2, "%")}${svg(path(g.humidity, "var(--humidity)", 1.6))}</div>` : "";
    const modulation = data.boiler && g.modulation ? `<small>${label("panel_modulation")} (%)</small>
      <div class="sub-chart modulation">${ticks(0, 100, 2, "%")}${svg(path(g.modulation, "var(--heat)", 1.6))}</div>` : "";
    const fan = data.fan ? `<small>${icon("mdi:fan")} ${label("panel_fan")} · ${this._duration(data.fan.seconds)}</small>
      <div class="sub-chart fan">${svg(path(data.fan.off, "var(--idle)", 100) + path(data.fan.on, "#9b78d4", 100))}</div>` : "";
    const strip = (key) => {
      const plot = data[key];
      if (!plot) return "";
      const { min, max, paths, unit } = plot;
      const word = key === "delta" ? `ΔT · ${label("panel_flow")} − ${label("panel_return")}`
        : label(key === "price" ? "panel_price" : "panel_outdoor");
      const fmt = key === "price" ? (n) => this._rate(n) : undefined;
      const color = key === "price" ? "muted" : key;
      return `<small class="${key}">${word} (${escapeHtml(unit)})${key === "price" ? " · " + label("panel_mean") + " " + this._rate(plot.average) : ""}</small>
        <div class="sub-chart">${ticks(min, max, 2, "", fmt)}
        ${svg(path(paths.unranked, "var(--muted)", 1.6) + path(paths.normal, `var(--${color})`, 1.6)
          + path(paths.high, "var(--danger)", 2) + path(paths.low, "var(--green)", 2))}</div>`;
    };
    const legend = (word, color) => `<span style="--tone:var(--${color})">${label(word)}</span>`;
    const keys = data.boiler ? (g.heating ? legend("panel_burner_on", "heat") : "") : data.sensor ? "" : [
      legend("panel_indoor", "text"), g.target && legend("panel_target", "green"), g.eco && legend("panel_eco", "good"),
      data.outdoor && legend("panel_outdoor", "outdoor"), g.heating && legend("heating", "heat"),
      g.cooling && legend("cooling", "cool"), g.humidity && legend("panel_humidity", "humidity"),
      data.price?.paths.low && legend("panel_cheap", "green"), data.price?.paths.normal && legend("panel_normal", "muted"),
      data.price?.paths.high && legend("panel_expensive", "danger"),
    ].filter(Boolean).join("");
    return `<div class="chart ${data.price ? "priced" : ""}">
      ${data.sensor ? "" : `<small class="${data.boiler ? "" : "indoor"}">${label(data.boiler ? "temperature" : "panel_indoor")} (${escapeHtml(this._degrees)})</small>`}
      <div class="plot" ${attr} style="--grid:${grid}">
        <div class="temp-chart">
          ${svg(`<rect width="1000" height="100" fill="var(--cool)" opacity=".07"/>
            <path d="${g.fill}" fill="${data.sensor ? "var(--accent)" : "var(--good)"}" opacity="${data.sensor ? ".13" : data.boiler ? ".06" : "0"}"/>
            <path d="${g.range}" fill="var(--green)" opacity=".14"/>`)}
          ${ticks(g.min, g.max, Math.min(data.sensor ? 3 : 6, g.max - g.min), data.stats && !data.sensor && !data.boiler ? " " + escapeHtml(this._degrees) : "°")}${svg(target + line + back + active)}
        </div>${strip("delta")}${modulation}${strip("outdoor")}${humidity}${strip("price")}${fan}
        <div class="cursor" hidden></div><div class="selection" hidden></div>
      </div>
      <div class="axis">${axis}</div>
      </div>${keys ? `<div class="legend">${keys}</div>` : ""}`;
  }

  _rate(n) {
    return n.toLocaleString(this._language, { maximumSignificantDigits: 5 });
  }

  _wheel(event) {
    if (!event.ctrlKey && !event.shiftKey || this._tab !== "analytics") return;
    const plot = event.target.closest(".plot");
    const data = this._visible;
    if (!plot || !data) return;
    event.preventDefault();
    const full = this._charts[entityOf(this._hass, this._unit, "climate")];
    const span = data.end - data.start;
    const direction = Math.sign(event.deltaY || event.deltaX);
    const box = plot.getBoundingClientRect();
    const ratio = (event.clientX - box.left) / box.width;
    const size = Math.min(full.end - full.start, Math.max(300, span * (event.ctrlKey ? 1.3 ** direction : 1)));
    const offset = event.ctrlKey ? (span - size) * ratio : direction * span / 8;
    const start = Math.max(full.start, Math.min(full.end - size, data.start + offset));
    this._window = { start, end: start + size };
    this._render();
  }

  _inspect(event) {
    const plot = event.target.closest(".plot");
    if (!plot) return;
    const data = plot.dataset.sensor ? this._charts[plot.dataset.sensor]?.visible : this._visible;
    if (!data) return;
    const rect = plot.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const time = data.start + ratio * (data.end - data.start);
    if (event.type === "pointerdown" && event.button === 0) {
      plot.setPointerCapture(event.pointerId);
      this._anchor = ratio;
    }
    const selection = plot.querySelector(".selection");
    if (this._anchor != null) {
      const low = Math.min(this._anchor, ratio), width = Math.abs(this._anchor - ratio);
      if (event.type === "pointerup") {
        this._anchor = null;
        selection.hidden = true;
        if (width * rect.width > 12 && width * (data.end - data.start) > 60) {
          this._window = { start: data.start + low * (data.end - data.start), end: data.start + (low + width) * (data.end - data.start) };
          return this._render();
        }
      } else {
        selection.hidden = false;
        selection.style.left = low * 100 + "%";
        selection.style.width = width * 100 + "%";
      }
    }
    const row = data.series.find((r) => r.start <= time && time < r.end);
    const cursor = plot.querySelector(".cursor");
    cursor.hidden = false;
    cursor.classList.toggle("flip", ratio > 0.5);
    cursor.style.left = ratio * 100 + "%";
    if (data.sensor) {
      cursor.innerHTML = `<div class="tooltip">${this._date(time)} · ${this._time(time)}
        <div>${this._number(row?.temp)} ${escapeHtml(data.degrees)}</div></div>`;
      return;
    }
    if (data.boiler) {
      cursor.innerHTML = `<div class="tooltip"><b>${this._date(time)} · ${this._time(time)}</b>
        <div>${label("panel_flow")} · ${this._target(row?.temp)}</div>
        <div>${label("panel_return")} · ${this._target(row?.returnTemp)}</div>
        <div>${label("panel_requested")} · ${this._target(row?.low)}</div>
        ${data.delta && row?.temp != null && row.returnTemp != null ? `<div>ΔT · ${this._target(row.temp - row.returnTemp)}</div>` : ""}
        ${row?.modulation != null ? `<div>${label("panel_modulation")} · ${this._number(row.modulation)}%</div>` : ""}
        ${row?.action ? label(row.action === "heating" ? "panel_burner_on" : "panel_burner_off") : ""}</div>`;
      return;
    }
    const fan = data.fan?.series.find((s) => s.start <= time && time < s.end);
    const extra = (name, word) => {
      const plot = data[name];
      if (!plot) return "";
      const value = plot.series.find((s) => s.start <= time && time < s.end)?.temp;
      return `<div class="${name}">${label(word)} · ${value == null ? "—" : this._rate(value) + " " + escapeHtml(plot.unit)}</div>`;
    };
    cursor.innerHTML = `<div class="tooltip"><b>${this._date(time)} · ${this._time(time)}</b>
      <div>${label("panel_indoor")} · ${this._target(row?.temp)}</div>
      <div>${label("panel_target")} · ${this._target(row?.low, row?.high)}</div>
      ${row?.humidity != null ? `<div class="humidity">${label("panel_humidity")} · ${this._number(row.humidity)}%</div>` : ""}
      ${data.fan ? `<div>${label("panel_fan")} · ${fan?.fan == null ? "—" : label(fan.fan ? "on" : "off")}</div>` : ""}
      ${extra("outdoor", "panel_outdoor")}${extra("price", "panel_price")}
      ${row?.eco ? label("panel_eco") : ""}
      ${["heating", "cooling"].includes(row?.action) ? label(row.action) : ""}</div>`;
  }

  _duration(seconds) {
    if (seconds == null) return "—";
    const minutes = Math.round(seconds / 60);
    const h = Math.floor(minutes / 60), m = minutes % 60;
    return escapeHtml(h && m ? t("duration_hours_minutes", { h, mm: String(m).padStart(2, "0") })
      : h ? t("duration_hours", { h }) : t("duration_minutes", { m }));
  }

  _summary(data) {
    const { stats, graph, start, end, fan, price } = data;
    const pct = (n) => n == null ? "—" : Math.round(100 * n) + "%";
    const row = (cls, key, share) => share === 0 && cls !== "green" ? "" : `<div class="row ${cls}"><i></i><span class="what">${label(key)}</span><b>${pct(share)}</b></div>`;
    const runtime = (seconds) => {
      if (seconds == null) return "—";
      const unit = seconds >= 3600 ? "hour" : "minute";
      const value = unit === "hour" ? seconds / 3600 : seconds / 60;
      return value.toLocaleString(this._language, { style: "unit", unit, maximumFractionDigits: unit === "hour" ? 1 : 0 });
    };
    const tile = (key, cls, glyph, seconds, starts, path) => `<div class="run ${cls}">
      <small>${icon(glyph)} ${label(key)}</small><strong>${runtime(seconds)}</strong>
      <small>${seconds == null ? "—" : label("panel_starts") + " · " + starts}</small>
      <svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">
        <path d="${path ?? ""}" stroke="var(--tone)" stroke-width="200"/></svg>
      <div class="times"><span>${this._date(start)}</span><span>${this._date(end - 1)}</span></div></div>`;
    const ring = stats.onTarget == null ? "var(--idle)"
      : `conic-gradient(var(--cool) 0 ${stats.below * 100}%, var(--green) 0 ${(1 - stats.above) * 100}%, var(--heat) 0)`;
    const action = stats.cooling > stats.heating ? "cooling" : "heating";
    const tiles = [];
    for (const key of ["heating", "cooling"]) {
      if (!stats[key] && key !== action) continue;
      tiles.push(tile(key, key, key === "heating" ? "mdi:fire" : "mdi:snowflake", stats[key], stats.starts[key], graph?.[key]));
    }
    if (fan?.seconds != null) tiles.push(tile("panel_fan", "fan-run", "mdi:fan", fan.seconds, fan.starts, fan.on));
    for (const mode of ["heating", "cooling"]) {
      const bands = price && historyData.runPrices(data.series, price, mode);
      if (!bands) continue;
      const parts = [["low", "cheap"], ["normal", "normal"], ["high", "expensive"]].filter(([key]) => bands[key] > 0);
      const share = (key, name) => `${pct(bands[key] / bands.total)} ${label("panel_" + name)}`;
      const others = parts.filter(([key]) => key !== "low").map(([key, name]) => share(key, name));
      tiles.push(`<div class="run price-run" title="${label("panel_priced")} · ${runtime(bands.total)}">
        <small>${icon("mdi:cash-clock")} ${label(mode === "heating" ? "panel_heating_price" : "panel_cooling_price")}</small>
        <strong>${share("low", "cheap")}</strong>
        ${others.length ? `<small>${others.join(" · ")}</small>` : ""}
        <div class="price-bar">${parts.map(([key, name]) => `<i class="${name}" style="flex:${bands[key]}" title="${label("panel_" + name)} · ${this._duration(bands[key])}"></i>`).join("")}</div>
        <div class="legend">${parts.map(([, name]) => `<span class="${name}">${label("panel_" + name)}</span>`).join("")}</div>
      </div>`);
    }
    const note = stats.deviation != null ? label("panel_off_target") + " · " + this._target(stats.deviation)
      : label("panel_average") + " · " + this._target(stats.average);
    return `<section class="box period"><div class="row"><h2>${label("panel_period")}</h2>
      <button class="icon-button info" data-explain aria-label="${label("panel_about")}">${icon("mdi:information-outline")}</button></div>
      <div class="summary-grid${tiles.length >= 4 ? " mixed" : ""}" style="--tiles:${tiles.length}">
        <div class="row comfort">
          <div class="ring" style="--fill:${ring}"><div>${pct(stats.onTarget)}<small>${label("panel_on_target")}</small></div></div>
          <div class="what">
            ${row("green", "panel_on_target", stats.onTarget)}
            ${row("cooling", "panel_below", stats.below)}
            ${row("heating", "panel_above", stats.above)}
            <small>${note.replace(" °", "&nbsp;°")}</small>
          </div>
        </div>
        ${tiles.join("")}
      </div></section>`;
  }

  _rhythm(days, start, end) {
    const period = this._period;
    const tz = this._hass.config.time_zone;
    const date = (value) => historyData.dateKey(value, tz);
    const from = date(this._dates?.start ?? days.at(-1)?.start ?? start);
    const to = date(this._dates ? this._dates.end - 1 : period.end);
    const more = this._dates || !days.length ? "" : `<button class="plain older" data-older ${period.loading || period.exhausted ? "disabled" : ""}>
      ${icon("mdi:chevron-down")}${label(period.loading ? "themes_loading" : period.retry ? "themes_retry" : "panel_older")}</button>`;
    const comfort = !!this._comfort;
    const key = (tone, word) => `<span class="${tone}">${label(word)}</span>`;
    const hasFan = days.some((d) => d.hours.some((h) => h.fan > 0));
    const legend = comfort ? key("cooling", "panel_below") + key("green", "panel_on_target") + key("heating", "panel_above")
      : key("heating", "heating") + key("cooling", "cooling");
    const cell = (b, hour) => {
      const total = comfort ? b.targeted : b.recorded;
      const cold = comfort ? b.below : b.cooling;
      const warm = comfort ? b.above : b.heating;
      const tone = warm > cold ? "heat" : cold ? "cool" : comfort ? "green" : "muted";
      const share = Math.min(1, Math.max(cold, warm) / (comfort ? total : 3600));
      const color = share ? `color-mix(in srgb,var(--${tone}) ${30 + 70 * Math.sqrt(share)}%,var(--idle))`
        : !total ? "var(--soft)" : comfort ? "var(--green)" : "var(--idle)";
      const info = !total ? label("panel_missing") : comfort ? `${label("panel_on_target")} ${Math.round(100 * historyData.coverage(b))}%`
        : `${label("heating")} ${this._duration(b.heating)} · ${label("cooling")} ${this._duration(b.cooling)}`;
      const fan = b.fan != null ? " · " + label("panel_fan") + " " + this._duration(b.fan) : "";
      const cls = (!total ? "gap " : "") + (b.fan ? "has-fan" : "");
      return `<span class="${cls}" ${total ? `style="background:${color}"` : ""} title="${hour}:00 · ${info}${fan}"></span>`;
    };
    const rows = days.map((day, i) => {
      const b = day.total;
      const run = b.recorded ? this._duration(b.heating + b.cooling) : "—";
      const pct = b.targeted ? Math.round(100 * historyData.coverage(b)) + "%" : "—";
      return `<button class="heat-row" data-day="${i}" aria-pressed="${day.start < end && day.end > start}">
        <small>${this._date(day.start, true)}</small>${day.hours.map(cell).join("")}<small>${comfort ? pct : run}</small></button>`;
    }).join("");
    return `<section class="box"><h2>${label("panel_rhythm")}</h2>
      <div class="row between rhythm-bar">
        <button class="plain" data-pick-dates>${icon("mdi:calendar-range")}${this._date(this._dates?.start ?? days.at(-1)?.start ?? start)} – ${this._date((this._dates?.end ?? period.end) - 1)}</button>
        <div class="range"><button data-view="run" aria-pressed="${!comfort}">${label("panel_running")}</button>
        <button data-view="comfort" aria-pressed="${comfort}">${label("panel_on_target")}</button></div>
      </div>
      <form class="dates" data-kind="dates" ${this._dates ? "" : "hidden"}>
          ${this._dateFields(from, to)}
          <button class="primary" type="submit">${label("panel_apply")}</button>
          ${this._dates ? `<button type="button" class="icon-button" data-reset-dates aria-label="${label("back")}">${icon("mdi:restore")}</button>` : ""}
      </form>
      <div class="heat-row hours"><small></small>${[0, 6, 12, 18].map((h) => `<small>${h}:00</small>`).join("")}</div>
      <div class="rhythm-days">${rows || `<p>${label("panel_no_history")}</p>`}</div>
      <div class="legend rhythm-legend">${legend}
        ${comfort ? "" : key("idle", "panel_idle")}${hasFan ? key("fan-key", "panel_fan_hour") : ""}${key("gap", "panel_missing")}</div>
      <p class="rhythm-help">${comfort ? "" : label("panel_intensity")} ${label("panel_rhythm_hint")}</p>${more}</section>`;
  }

  _dateFields(from, to) {
    const today = historyData.dateKey(Date.now() / 1000, this._hass.config.time_zone);
    return `<label>${label("panel_from")}<input type="date" name="from" value="${from}" max="${today}" required></label>
      <label>${label("panel_to")}<input type="date" name="to" value="${to}" min="${from}" max="${today}" required></label>`;
  }

  _dateRange(form) {
    const tz = this._hass.config.time_zone;
    const { from, to } = form.elements;
    to.min = from.value;
    if (!form.reportValidity()) return;
    const start = historyData.midnight(from.value, tz);
    const end = historyData.midnight(to.value, tz, 1);
    if (start >= end) return;
    this._dates = { start, end };
    form.closest("dialog")?.close();
    this._window = null;
    this._render();
  }

  _analytics(unit) {
    const id = entityOf(this._hass, unit, "climate");
    const data = this._charts[id];
    const header = `<div class="row"><h2>${label("panel_trace")}</h2>
      <button class="icon-button info" data-sources title="${label("panel_sources")}" aria-label="${label("panel_sources")}">${icon("mdi:tune-variant")}</button></div>`;
    if (!data) {
      this._visible = null;
      return `<section class="box">${header}${this._chart(id)}</section>`;
    }
    const { start, end } = this._analyticsRange(data.end);
    const key = [this._language, start, end, this._comfort, this._period.loading, this._period.retry, this._period.exhausted].join("|");
    if (data.view === key) return data.html;
    const series = historyData.crop(data.series, start, end);
    const fan = historyData.crop(data.extra.fan ?? [], start, end);
    const stats = historyData.analyse(series, this._hass.config.time_zone, this._degrees, fan);
    const graph = historyData.plot(series, start, end);
    this._visible = { start, end, series, graph, stats, smart: this._smart(unit, series, start, end) };
    const missing = [];
    for (const [name, values] of Object.entries(data.extra)) {
      if (name === "fan") {
        this._visible.fan = historyData.fanRuns(fan, start, end);
        continue;
      }
      const plot = historyData.steps(historyData.crop(values, start, end), start, end, name === "price");
      if (plot) this._visible[name] = { ...plot, unit: this._sourceUnit(name) };
      else missing.push(label(name === "price" ? "panel_price" : "panel_outdoor"));
    }
    const chart = graph ? this._trace(this._visible) + `<p class="zoom-hint">${label("panel_zoom")}</p>`
      : `<div class="empty">${label("panel_no_history")}</div>`;
    const empty = missing.length && graph ? `<p class="zoom-hint">${missing.join(" · ")} — ${label("panel_no_history")}</p>` : "";
    data.html = `<div class="stack">${graph || stats.heating != null ? this._summary(this._visible) : ""}
      <section class="box history">${header}${chart}${empty}</section>
      ${this._rhythm(data.stats.days, start, end)}
      ${this._visible.smart}</div>`;
    data.view = key;
    return data.html;
  }

  _smart(unit, series, start, end) {
    const stats = historyData.thermalStats(series);
    if (!stats.samples && !stats.measured) return "";
    const pct = Math.round(100 * stats.measured / (end - start));
    const degrees = escapeHtml(this._degrees);
    const tile = (word, glyph, value, tone, perHour = true) => {
      const text = value == null ? "—" : this._rate(Math.round(value * 100) / 100) + " " + degrees + (perHour ? "/h" : "");
      return `<div class="run ${tone}"><small>${icon(glyph)} ${label(word)}</small><strong>${text}</strong></div>`;
    };
    const pace = (word, rate, glyph) => rate > 0 ? `<div class="row between"><span>${icon(glyph)}
      ${label(word)} 1 ${degrees}</span><b>≈ ${this._duration(3600 / rate)}</b></div>` : "";
    const compact = this._tab === "status";
    return `<section class="box smart">
      <div class="row"><h2>${label("panel_smart")}</h2><small>${this._duration(end - start)}</small>
        ${compact ? `<button class="icon-button info" data-tab="analytics" aria-label="${label("panel_analytics")}">${icon("mdi:chart-line")}</button>` : ""}</div>
      <div class="row reading">
        <div><span class="big">${pct}%</span> <small>${label("panel_coverage")}</small>
          <p>${escapeHtml(t("panel_samples", { n: stats.samples.toLocaleString(this._language) }))}</p></div>
        <div class="what">${compact ? "" : `<p>${label("panel_observed")}</p>`}
          ${pace("heating", stats.heating, "mdi:fire")}${pace("cooling", -stats.cooling, "mdi:snowflake")}</div>
      </div>
      <div class="thermal">${tile("panel_warming", "mdi:fire", stats.heating, "heating")}
        ${tile("panel_cooling_rate", "mdi:snowflake", stats.cooling, "cooling")}
        ${tile("panel_drift", "mdi:thermometer", stats.idle, "green")}
        ${tile("panel_after", "mdi:heat-wave", stats.after, "heating", false)}</div>
    </section>`;
  }

  /** Names the unit, and with it each connection's device; an empty name brings back its transport's. */
  async _saveName(unit, value) {
    // Enter, then the focus leaving the field: saved once.
    if (!unit || this._renaming !== unit.key) return;
    this._renaming = null;
    const name = value.trim();
    if (name !== unit.name) {
      try {
        await this._hass.callWS({ type: "unfr0zen/rename", entry_id: unit.entry_id, name });
      } catch (err) {
        this._error = errorText(err);
      }
      await this._load();
    }
    this._render();
  }

  _section(key, rows, count = "") {
    return rows ? `<section class="box list"><div class="row between"><h2>${label(key)}</h2><small>${count}</small></div>${rows}</section>` : "";
  }

  _row(glyph, name, detail, value, action, id, tone = "muted") {
    const button = action && id;
    const tag = button ? "button" : "div";
    return `<${tag} class="route" ${button ? `data-${action}="${escapeHtml(id)}"` : ""}>
      <span class="orb" style="--tone:var(--${tone})">${icon(glyph)}</span>
      <span class="what">${escapeHtml(name)}${detail ? `<small>${escapeHtml(detail)}</small>` : ""}</span>
      <span class="state">${escapeHtml(value)}</span>${button ? icon("mdi:chevron-right") : ""}</${tag}>`;
  }

  _deviceRows(unit) {
    const used = unit.connections.find((c) => up(this._hass, c));
    const routes = unit.connections.map((connection) => {
      const protocol = PROTOCOLS[connection.protocol];
      const live = up(this._hass, connection);
      const status = connection === used ? t("panel_in_use") : live ? t("panel_available") : t("unavailable");
      const device = this._hass.devices?.[connection.device_id];
      const name = device?.name_by_user || device?.name || unit.name;
      const current = this._hass.states[connection.entities.climate];
      const reading = live && current.attributes.current_temperature != null
        ? this._target(current.attributes.current_temperature) + " · " + this._hass.formatEntityState(current) : status;
      return this._row(protocol.icon, name, [t("config_climate"), protocol.name, live && status].filter(Boolean).join(" · "), reading,
        "device", connection.device_id, connection === used ? "accent" : "muted");
    });
    const boiler = boilerOf(this._hass, unit);
    if (boiler) routes.push(this._row("mdi:water-boiler", t("panel_opentherm_boiler"),
      this._hass.devices[boiler].model, "", "tab", "boiler"));
    if (this._supports(unit, "themes")) {
      const state = this._hass.states[entityOf(this._hass, unit, "themes")];
      routes.push(this._row("mdi:palette-outline", t("panel_themes"), t("themes_title"),
        state ? this._hass.formatEntityState(state) : "", "tab", "themes"));
    }
    const update = entityOf(this._hass, unit, "update");
    const fw = this._hass.states[update];
    const version = fw?.attributes.installed_version || unit.firmware;
    if (version || unit.serial) routes.push(this._row("mdi:chip", t("panel_firmware"),
      [unit.serial, fw?.state === "on" && t("panel_update_available")].filter(Boolean).join(" · "), version || "", "more", update));
    return this._section("panel_devices", routes.join(""), unit.connections.length);
  }

  _deviceReadings(ids) {
    const states = ids.filter(Boolean).flatMap((id) => this._states(id));
    const reading = (kind) => {
      const found = states.filter((s) => s.entity_id.startsWith("sensor.") && s.attributes.device_class === kind);
      return found.find(known) ?? found[0];
    };
    const battery = reading("battery");
    return {
      temperature: reading("temperature"), seen: reading("timestamp"), battery, signal: reading("signal_strength"),
      low: (known(battery) && +battery.state <= 20) || states.some((s) => s.entity_id.startsWith("binary_sensor.")
        && s.attributes.device_class === "battery" && s.state === "on"),
    };
  }

  _sensorData(unit) {
    return sensorsOf(this._hass, unit).map((sensor) => ({ ...sensor, ...this._deviceReadings(sensor.ids) }));
  }

  _sensorTime({ seen, temperature }) {
    const stamp = known(seen) ? seen.state : known(temperature) ? temperature.last_updated : null;
    const seconds = (Date.now() - Date.parse(stamp)) / 1000;
    if (!Number.isFinite(seconds)) return known(temperature) ? "Nest Temperature Sensor" : t("unavailable");
    const [unit, scale] = seconds >= 86400 ? ["day", 86400] : seconds >= 3600 ? ["hour", 3600]
      : seconds >= 60 ? ["minute", 60] : ["second", 1];
    const when = new Intl.RelativeTimeFormat(this._language, { numeric: "auto" }).format(-Math.floor(Math.max(0, seconds) / scale), unit);
    return t(known(seen) ? "panel_last_seen" : "panel_updated", { when });
  }

  _telemetry({ battery, signal, low }) {
    const metric = (state, glyph, name, color) => {
      if (!known(state)) return "";
      const text = this._hass.formatEntityState(state);
      const title = escapeHtml(t(name) + " · " + text);
      return `<button class="row" data-more="${escapeHtml(state.entity_id)}" title="${title}" aria-label="${title}"
        style="--tone:var(--${color})">${icon(glyph)}${escapeHtml(text)}</button>`;
    };
    const level = Math.round(Number(battery?.state) / 10) * 10;
    const power = level >= 100 ? "mdi:battery" : level > 0 ? "mdi:battery-" + level : "mdi:battery-alert";
    const bars = signal?.state >= -65 ? 3 : signal?.state >= -80 ? 2 : 1;
    return `<div class="row telemetry">${metric(signal, "mdi:signal-cellular-" + bars, "panel_signal", "ink")}
      ${metric(battery, power, "panel_battery", low ? "danger" : "good")}</div>`;
  }

  /** The sensor the unit regulates from, its own or a paired one: only with a choice to make. */
  _sensorPicker(unit) {
    const id = entityOf(this._hass, unit, "paired_sensor");
    const state = this._hass.states[id];
    const options = state?.attributes.options ?? [];
    if (!known(state) || options.length < 2) return "";
    return `<label class="route picker">
      <span class="orb" style="--tone:var(--accent)">${icon("mdi:thermometer-check")}</span>
      <span class="what">${label("panel_temperature_sensor")}<small>${label("panel_temperature_sensor_hint")}</small></span>
      <span class="state">${escapeHtml(state.state)}</span>
      <select class="sensor-picker" data-entity="${escapeHtml(id)}" aria-label="${label("panel_temperature_sensor")}" ${this._pending ? "disabled" : ""}>${
        options.map((option) => `<option ${option === state.state ? "selected" : ""}>${escapeHtml(option)}</option>`).join("")}</select>
      ${icon("mdi:unfold-more-horizontal")}</label>
      ${this._failure?.id === id ? `<p class="error" role="alert">${escapeHtml(this._failure.message)}</p>` : ""}`;
  }

  _sensorRows(unit) {
    const state = this._hass.states[entityOf(this._hass, unit, "climate")];
    const attrs = known(state) ? state.attributes : {};
    const room = [["current_temperature", "mdi:thermometer", "panel_indoor", this._target(attrs.current_temperature)],
      ["current_humidity", "mdi:water-percent", "panel_humidity", this._number(attrs.current_humidity) + "%", "humidity"]]
      .filter(([key]) => attrs[key] != null)
      .map(([key, glyph, title, value, tone]) => this._row(glyph, t(title), unit.name, value, "more",
        entityOf(this._hass, unit, key) ?? state.entity_id, tone)).join("");
    return room + this._sensorData(unit).map((sensor) => this._row("mdi:bluetooth", sensor.name, this._sensorTime(sensor),
      known(sensor.temperature) ? this._hass.formatEntityState(sensor.temperature) : t("unavailable"), "tab", "sensors", "accent")).join("");
  }

  _sensorCard(sensor) {
    const state = sensor.temperature;
    const id = state?.entity_id;
    const data = this._charts[id];
    const degrees = state?.attributes.unit_of_measurement || this._degrees;
    const key = [this._language, degrees, this._window?.start, this._window?.end].join("|");
    if (data && data.view !== key) {
      const { start, end } = this._window ?? data;
      const series = historyData.crop(data.series, start, end);
      const graph = historyData.plot(series, start, end);
      const values = series.map((row) => row.temp).filter(Number.isFinite);
      data.visible = { start, end, series, graph, sensor: id, degrees };
      data.html = graph ? this._trace(data.visible) : "";
      data.range = values.length ? `<div class="row extrema">
        <span class="cooling">${icon("mdi:arrow-down")}${label("low")}<b>${this._number(Math.min(...values))}°</b></span>
        <span class="heating">${icon("mdi:arrow-up")}${label("high")}<b>${this._number(Math.max(...values))}°</b></span></div>` : "";
      data.view = key;
    }
    const empty = this._period.failed ? "panel_history_error" : data || !id ? "panel_no_history" : "themes_loading";
    return `<section class="box sensor">
      <div class="row between sensor-head">
        <button class="row what" data-device="${escapeHtml(sensor.device_id)}">
          <span class="orb">${icon("mdi:bluetooth")}</span>
          <div><h2>${escapeHtml(sensor.name)}</h2><small>${escapeHtml(this._sensorTime(sensor))}</small></div>
        </button>${this._telemetry(sensor)}
      </div>
      <div class="row reading between">
        ${known(state) ? `<button class="big" data-more="${escapeHtml(id)}">${this._number(+state.state)}<sup>${escapeHtml(degrees)}</sup></button>`
          : `<span class="row offline activity">${label("unavailable")}</span>`}
        ${data?.range ?? ""}
      </div>
      ${data?.html || `<div class="empty">${label(empty)}</div>`}
    </section>`;
  }

  _states(deviceId) {
    return Object.values(this._hass.entities ?? {}).filter((entity) => entity.device_id === deviceId)
      .map((entity) => this._hass.states[entity.entity_id]).filter(Boolean);
  }

  // Both MQTT and Matter publish the same OpenTherm unique ID suffixes.
  // Look up just this device, so renaming a sensor in HA keeps its role.
  async _boilerEntities(id) {
    const registry = this._hass.entities;
    const boiler = { id, registry, ids: {} };
    this._boiler = boiler;
    const entity_ids = Object.values(registry ?? {}).filter((e) => e.device_id === id && e.entity_category !== "diagnostic")
      .map((e) => e.entity_id);
    try {
      const entries = entity_ids.length ? await this._hass.callWS({ type: "config/entity_registry/get_entries", entity_ids }) : {};
      for (const entry of Object.values(entries)) {
        if (!entry) continue;
        const key = entry.entity_id.startsWith("climate.") ? "dhw" : entry.unique_id?.split("_opentherm_")[1];
        if (key) boiler.ids[key] = entry.entity_id;
      }
    } catch (err) {
      boiler.error = errorText(err);
    }
    boiler.ready = true;
    this._render();
  }

  _boilerHtml(unit) {
    const id = boilerOf(this._hass, unit);
    const hass = this._hass;
    if (this._boiler?.id !== id || this._boiler.registry !== hass.entities) this._boilerEntities(id);
    const { ready, ids, error } = this._boiler;
    const value = (key) => {
      const state = hass.states[ids[key]];
      return !unavailable(state) && state.state !== "unknown" ? state : null;
    };
    const active = (key) => value(key)?.state === "on";
    const flame = value("flame");
    const firing = active("flame");
    const modulation = value("modulation");
    const pressure = value("pressure");
    const dhw = value("dhw");
    const hot = value("hot_water_temperature");
    const flow = value("flow_temperature"), back = value("return_temperature");
    const live = flame || modulation || pressure || hot || flow || back || dhw || value("heating") || value("hot_water");
    const status = !ready ? t("themes_loading") : !live ? t("unavailable") : !flame ? t("panel_available")
      : t(firing ? "panel_burner_on" : "panel_burner_off");
    const loads = [active("heating") && t("heating"), active("hot_water") && t("hot_water")].filter(Boolean);
    const faults = this._states(id).filter((s) => s.attributes.device_class === "problem" && s.state === "on");
    const warning = faults.length ? `<div class="error" role="alert">${this._row("mdi:alert-circle-outline",
      faults.map((s) => hass.entities[s.entity_id].name || s.attributes.friendly_name).join(" · "),
      "", "", "device", id, "danger")}</div>` : "";
    const level = Number(modulation?.state);
    const ring = modulation && level >= 0 && level <= 100 ? `<button class="ring" data-more="${escapeHtml(modulation.entity_id)}"
      style="--fill:conic-gradient(var(--heat) ${level}%,var(--idle) 0)">
      <div>${this._number(level)}%<small>${label("panel_modulation")}</small></div></button>` : "";
    const tile = (state, title, glyph, cls) => state ? `<button class="run ${cls}" data-more="${escapeHtml(state.entity_id)}">
      <small>${icon(glyph)} ${label(title)}</small><strong>${escapeHtml(hass.formatEntityState(state))}</strong></button>` : "";
    const limit = value("live_supply_limit");
    const summary = `<section class="box boiler">
      <button class="row between" data-device="${escapeHtml(id)}"><h2>${label("panel_opentherm_boiler")}</h2>${icon("mdi:chevron-right")}</button>
      ${warning}${error ? `<p class="error">${escapeHtml(error)}</p>` : ""}
      <div class="row comfort">${ring}<div class="what">
        <div class="row ${firing ? "heating" : "offline"}">${icon(firing ? "mdi:fire" : "mdi:water-boiler")}<strong>${escapeHtml(status)}</strong></div>
        <p>${escapeHtml(loads.join(" · "))}</p>
      </div></div>
      <div class="boiler-tiles">${tile(pressure, "panel_pressure", "mdi:gauge", "cooling")}
        ${dhw ? "" : tile(hot, "hot_water", "mdi:water", "heating")}</div>
      ${limit ? this._row("mdi:thermometer-high", t("panel_supply_limit"), "", hass.formatEntityState(limit), "more", limit.entity_id, "heat") : ""}
    </section>`;
    const water = dhw ? this._hero(unit, dhw.entity_id, true) : "";
    const { chart, stats } = this._boilerChart(ids, flow, back, value("requested_flow_temperature"));
    return `${chart || stats ? this._rangeTools(this._boilerHours) : ""}
      <div class="overview"><div class="stack">${summary}${stats}${water}</div>${chart}</div>`;
  }

  _burnerStats(series, span) {
    const stats = historyData.boilerStats(series);
    if (!stats) return "";
    const tile = (key, glyph, value, hint) => `<div class="run heating">
      <small>${icon(glyph)} ${label(key)}</small><strong>${value}</strong><small>${hint}</small></div>`;
    const duration = (seconds) => seconds > 0 && seconds < 60
      ? seconds.toLocaleString(this._language, { style: "unit", unit: "second", maximumFractionDigits: 0 }) : this._duration(seconds);
    const coverage = Math.round(stats.recorded / span * 100);
    const duty = Math.round(stats.runtime / stats.recorded * 100);
    const level = stats.modulation == null ? "—" : this._number(stats.modulation) + "%";
    return `<section class="box burner-stats">
      <div class="row between"><h2>${label("panel_period")}</h2><small>${this._duration(span)}</small></div>
      <div class="thermal">
        ${tile("panel_burn_time", "mdi:fire", duration(stats.runtime), `${label("panel_duty")} · ${duty}%`)}
        ${tile("panel_burn_starts", "mdi:fire-circle", this._number(stats.starts), `${label("panel_coverage")} · ${coverage}%`)}
        ${tile("panel_burn_avg", "mdi:timer-outline", duration(stats.average), `${label("panel_cycles")} · ${stats.cycles}`)}
        ${tile("panel_mod_avg", "mdi:gauge", level, label("panel_firing"))}
      </div></section>`;
  }

  _boilerChart(ids, flow, back, requested) {
    const sources = { temp: ids.flow_temperature, returnTemp: ids.return_temperature, low: ids.requested_flow_temperature,
      action: ids.flame, modulation: ids.modulation };
    if (!sources.temp && !sources.returnTemp && !sources.action) return { chart: "", stats: "" };
    const hours = this._boilerHours;
    this._loadHistory(Object.values(sources).filter(Boolean), hours, { boiler: sources });
    const period = this._period;
    const start = this._window?.start ?? period.end - hours * 3600, end = this._window?.end ?? period.end;
    const unit = this._hass.states[sources.temp]?.attributes.unit_of_measurement;
    const comparable = unit && unit === this._hass.states[sources.returnTemp]?.attributes.unit_of_measurement;
    const key = [this._language, start, end, comparable && unit].join("|");
    if (period.series && (period.view !== key || !this._visible)) {
      const series = historyData.crop(period.series, start, end);
      const graph = historyData.plot(series, start, end);
      this._visible = { start, end, series, graph, boiler: true };
      if (comparable) {
        const difference = series.map(({ start, end, temp, returnTemp }) =>
          ({ start, end, temp: temp != null && returnTemp != null ? temp - returnTemp : null }));
        const delta = historyData.steps(difference, start, end, false);
        if (delta) this._visible.delta = { ...delta, unit };
      }
      period.graph = graph;
      period.stats = this._burnerStats(series, end - start);
      period.html = graph ? this._trace(this._visible) : "";
      period.view = key;
    }
    const reading = (state, name, cls, path) => {
      const title = `<span>${label(name)}</span>`;
      if (!state) return period.graph?.[path] ? `<div class="${cls}">${title}—</div>` : "";
      return `<button class="${cls}" data-more="${escapeHtml(state.entity_id)}">
        ${title}${escapeHtml(this._hass.formatEntityState(state))}</button>`;
    };
    const difference = flow && back && comparable
      ? `<div class="delta"><span>ΔT</span>${this._number(+flow.state - +back.state)} ${escapeHtml(unit)}</div>` : "";
    const empty = period.failed ? "panel_history_error" : period.series ? "panel_no_history" : "themes_loading";
    const chart = `<section class="box history"><h2>${label("panel_history")}</h2>
      <div class="legend circuit">${reading(flow, "panel_flow", "heating", "line")}${reading(back, "panel_return", "cooling", "returnLine")}
        ${reading(requested, "panel_requested", "green", "target")}${difference}</div>
      ${period.html || `<div class="empty">${label(empty)}</div>`}</section>`;
    return { chart, stats: period.stats ?? "" };
  }

  _hero(unit, entity, boiler = false) {
    const state = this._shown(entity);
    const online = !unavailable(state) && state.state !== "unknown";
    const a = online ? state.attributes : {};
    const action = a.hvac_action && this._hass.formatEntityAttributeValue(state, "hvac_action");
    const mode = online ? this._hass.formatEntityState(state) : t("unavailable");
    const tone = { heating: "heating", preheating: "heating", cooling: "cooling" }[a.hvac_action] ?? "idle";
    const step = (by, key, glyph) => {
      const enabled = this._stepTarget(state, by) != null && (!this._pending || this._pending === entity);
      return `<button class="icon-button" data-step="${by}" data-climate="${escapeHtml(entity)}" aria-label="${label(key)}"
        ${enabled ? "" : "disabled"}>${icon(glyph)}</button>`;
    };
    const schedule = entityOf(this._hass, unit, "heating");
    const plan = !boiler && schedule && this._planData(this._hass.states[schedule], false);
    const target = this._target(a.temperature ?? a.target_temp_low, a.target_temp_high);
    // Holds the target at its widest, a half degree under its maximum, so − and + stay put whatever it reads.
    const widest = Number.isFinite(a.temperature) && Number.isFinite(a.max_temp)
      ? `<span class="sizer">${this._target(Math.trunc(a.max_temp) + 0.5)}</span>` : "";
    const graph = !boiler && entity ? `<button class="spark" data-tab="analytics" aria-label="${label("panel_analytics")}">${this._chart(entity, 0, true)}</button>` : "";
    const outdoor = boiler ? "" : this._outdoorText();
    const eta = this._hass.states[entityOf(this._hass, unit, "time_to_target")];
    const preheat = this._hass.states[entityOf(this._hass, unit, "preconditioning_active")]?.state === "on";
    const remaining = (Date.parse(eta?.state) - Date.now()) / 1000;
    const eco = a.preset_modes?.includes("eco") && a.preset_modes?.includes("none");
    const custom = `<button data-more="${escapeHtml(entity)}">${icon("mdi:tune-variant")} ${label("panel_custom")}</button>`;
    const controls = boiler ? `<div class="range adjust">${step(-1, "cooler", "mdi:minus")}${custom}${step(1, "warmer", "mdi:plus")}</div>`
      : `<small>${label("panel_adjust")}</small><div class="range adjust">
        ${schedule ? `<button data-plan="heating">${icon("mdi:calendar-month")}${label("schedule")}</button>` : ""}
        ${eco ? `<button data-preset="${a.preset_mode === "eco" ? "none" : "eco"}" aria-pressed="${a.preset_mode === "eco"}"
          ${this._pending ? "disabled" : ""}>${icon("mdi:leaf")}${label("panel_eco")}</button>` : ""}
        ${custom}</div>`;
    return `<section class="box hero ${tone}">
      <div class="row">
        <span class="orb">${icon(boiler ? "mdi:water-boiler" : MODE_ICONS[state?.state] ?? "mdi:thermostat")}</span>
        <div class="what">${boiler ? `<h2>${label("hot_water")}</h2>` : this._name(unit)}
          <small>${escapeHtml([action, mode !== action && mode].filter(Boolean).join(" · "))}</small>
        </div>
      </div>
      <div class="big">${this._number(a.current_temperature)}<sup>${escapeHtml(this._degrees)}</sup></div>
      ${graph}
      <div class="row meta">
        ${a.current_humidity != null ? `<small class="humidity">${icon("mdi:water-percent")} ${this._number(a.current_humidity)}% ${label("panel_humidity")}</small>` : ""}
        ${outdoor ? `<small class="outdoor">${icon("mdi:thermometer-low")} ${escapeHtml(outdoor)} ${label("panel_outdoor")}</small>` : ""}
        ${!boiler && preheat ? `<small>${icon("mdi:clock-fast")} Early-On</small>` : ""}
        ${!boiler && remaining > 0 ? `<small>${icon("mdi:clock-outline")} ${label("panel_eta")} · ${this._duration(remaining)}</small>` : ""}
        ${!boiler && unit.area ? `<small>${icon("mdi:map-marker-outline")} ${escapeHtml(unit.area)}</small>` : ""}
        ${a.preset_mode && a.preset_mode !== "none" ? `<small>${icon("mdi:leaf")} ${escapeHtml(a.preset_mode)}</small>` : ""}
      </div>
      ${entity ? `<div class="row between goal">
        <div><small>${label("panel_target")}</small><div class="row setpoint">
          ${boiler ? "" : step(-1, "cooler", "mdi:minus")}<button data-more="${escapeHtml(entity)}"><span class="swap"><span>${target}</span>${widest}</span></button>
          ${boiler ? "" : step(1, "warmer", "mdi:plus")}</div></div>
        ${plan ? `<button class="next" data-plan="heating">${icon("mdi:calendar-clock-outline")} ${escapeHtml(plan.title)}
          <small>${escapeHtml(plan.detail)}</small></button>` : ""}
      </div>
      ${controls}` : ""}
      ${this._failure?.id === entity ? `<p class="error" role="alert">${escapeHtml(this._failure.message)}</p>` : ""}
    </section>`;
  }

  _toggle(id, glyph, name, detail, checked, enabled) {
    return `<button class="route" role="switch" aria-checked="${checked}" data-toggle="${escapeHtml(id)}"
      ${enabled && !this._pending ? "" : "disabled"}>
      <span class="orb" style="--tone:var(--${checked ? "accent" : "muted"})">${icon(glyph)}</span>
      <span class="what">${escapeHtml(name)}<small>${escapeHtml(detail)}</small></span><span class="switch"></span>
    </button>`;
  }

  _modes(unit) {
    const id = entityOf(this._hass, unit, "climate");
    const state = this._shown(id);
    if (!known(state)) return "";
    const on = state.state !== "off";
    const canToggle = state.attributes.supported_features & (on ? 128 : 256);
    const modes = (state.attributes.hvac_modes ?? []).filter((mode) => mode !== "off" || !canToggle);
    const buttons = modes.map((mode) => {
      const text = this._hass.formatEntityState({ ...state, state: mode });
      return `<button data-mode="${escapeHtml(mode)}" aria-pressed="${mode === state.state}" ${this._pending ? "disabled" : ""}>
        ${icon(MODE_ICONS[mode] ?? "mdi:thermostat")} ${escapeHtml(text)}</button>`;
    }).join("");
    const protocol = best(this._hass, unit, "climate")?.protocol;
    const detail = [PROTOCOLS[protocol]?.name, this._hass.formatEntityState(state)].filter(Boolean).join(" · ");
    const title = canToggle ? this._toggle(id, "mdi:power", t("panel_climate"), detail, on, true)
      : this._row("mdi:power", t("panel_climate"), detail, "", "more", id, "accent");
    return `<section class="box">${title}
      ${buttons ? `<small>${label("panel_mode")}</small><div class="range modes">${buttons}</div>` : ""}
    </section>`;
  }

  _scheduleOptions(unit) {
    const option = (key, glyph, title, detail) => {
      const id = entityOf(this._hass, unit, key);
      const state = this._shown(id);
      if (!known(state)) return "";
      return id.startsWith("number.")
        ? this._row(glyph, title, "", this._hass.formatEntityState(state), "more", id)
        : this._toggle(id, glyph, title, detail, state.state === "on", true);
    };
    const price = this._source("price");
    const source = known(price) ? this._rate(+price.state) + " " + (price.attributes.unit_of_measurement ?? "") : "";
    const own = ["schedule_enabled", "preconditioning_enabled", "radiant_control_enabled", "hold"].map((key) => entityOf(this._hass, unit, key));
    const error = this._failure && own.includes(this._failure.id) ? `<p class="error" role="alert">${escapeHtml(this._failure.message)}</p>` : "";
    return option("away_temperature_low", "mdi:leaf", t("panel_eco_heat"))
      + option("away_temperature_high", "mdi:leaf", t("panel_eco_cool"))
      + option("schedule_enabled", "mdi:calendar-clock", t("schedule"), t("panel_follow"))
      + option("preconditioning_enabled", "mdi:clock-fast", "Early-On", t("panel_preheat"))
      + option("radiant_control_enabled", "mdi:heating-coil", "True Radiant", t("panel_preheat"))
      + option("hold", "mdi:timer-pause", t("panel_hold"), t("panel_hold_hint"))
      + this._row("mdi:transmission-tower", t("panel_price"), t("panel_sources"), source, "sources", "price")
      + error;
  }

  _plans(unit) {
    const rows = ["heating", "hot_water"].map((key) => {
      const entity = entityOf(this._hass, unit, key);
      if (!entity) return "";
      const water = key === "hot_water";
      const calendar = this._hass.states[entity];
      const plan = this._planData(calendar, water);
      const tone = water ? "good" : calendar?.attributes.mode === "cool" ? "cool" : "heat";
      const spans = plan.spans.map(({ start, end, level = 1 }) => level > 0
        ? `<i style="left:${start / 14.4}%;width:${(end - start) / 14.4}%;opacity:${0.42 + 0.58 * level}"></i>` : "").join("");
      const timeline = plan.now == null ? "" : `<div class="timeline" style="--tone:var(--${tone})">${spans}
        <b style="left:${plan.now / 14.4}%"></b></div><div class="times"><span>0</span><span>6</span><span>12</span><span>18</span><span>24</span></div>`;
      return `<button class="route" data-plan="${key}">
        <span class="orb">${icon(water ? "mdi:water" : "mdi:calendar-clock")}</span>
        <div class="what">${escapeHtml([plan.title, plan.current].filter(Boolean).join(" · "))}
          <small>${escapeHtml(plan.detail)}</small>${timeline}</div>${icon("mdi:chevron-right")}</button>`;
    }).join("");
    return this._section("panel_plan", rows + this._scheduleOptions(unit));
  }

  /** The thermostat's screen settings, maintenance bands, temperature rounding, time zone and followed thermostat: a row for each it has. */
  _settings(unit) {
    const hass = this._hass;
    const keys = ["screen_brightness", "screen_brightness_auto", "screen_timeout", "screen_always_on",
      "heat_band", "heat_band_auto", "cool_band", "cool_band_auto", "stock_temperature_rounding", "time_zone", "follow"];
    const ids = Object.fromEntries(keys.map((key) => [key, entityOf(hass, unit, key)]));
    const state = (key) => unavailable(hass.states[ids[key]]) ? null : this._shown(ids[key]);
    const disabled = this._pending ? "disabled" : "";
    const picker = (glyph, tone, name, hint, attrs, choices, current, shown) => {
      if (!choices.some(([value]) => value === current)) choices.push([current, shown]);
      return `<label class="route picker">
        <span class="orb" style="--tone:var(--${tone})">${icon(glyph)}</span>
        <span class="what">${label(name)}<small>${label(hint)}</small></span>
        <span class="state">${escapeHtml(shown)}</span>
        <select class="setting" ${attrs} aria-label="${label(name)}" ${disabled}>${choices.map(([value, text]) =>
          `<option value="${escapeHtml(value)}" ${value === current ? "selected" : ""}>${escapeHtml(text)}</option>`).join("")}</select>
        ${icon("mdi:unfold-more-horizontal")}</label>`;
    };

    const level = state("screen_brightness"), automatic = state("screen_brightness_auto");
    const auto = automatic?.state === "on";
    const range = level?.attributes ?? {};
    const brightness = !level && !automatic ? "" : `<div class="route">
      <span class="orb" style="--tone:var(--accent)">${icon("mdi:brightness-6")}</span>
      <span class="what">${label("panel_screen_brightness")}<small>${auto ? label("panel_brightness_hint")
        : known(level) ? this._number(+level.state) + "%" : "—"}</small>
        ${level && !auto ? `<input type="range" class="setting" data-entity="${escapeHtml(ids.screen_brightness)}"
          min="${Number(range.min ?? 0)}" max="${Number(range.max ?? 100)}" step="${Number(range.step ?? 1)}"
          value="${known(level) ? +level.state : ""}" aria-label="${label("panel_screen_brightness")}" ${disabled}>` : ""}</span>
      ${automatic ? `<button class="row auto-switch" role="switch" aria-checked="${auto}"
        data-toggle="${escapeHtml(ids.screen_brightness_auto)}" ${known(automatic) && !this._pending ? "" : "disabled"}>
        <small>${label("panel_auto")}</small><span class="switch"></span></button>` : ""}</div>`;

    const timeout = state("screen_timeout");
    const duration = (s) => {
      const minutes = s >= 60 && s % 60 === 0;
      return new Intl.NumberFormat(this._language, { style: "unit", unit: minutes ? "minute" : "second", unitDisplay: "short" })
        .format(minutes ? s / 60 : s);
    };
    const seconds = known(timeout) ? String(+timeout.state) : "";
    const always = state("screen_always_on");
    const rounding = state("stock_temperature_rounding");

    // A band is a difference of temperatures: °F is 1.8 times °C, with no offset.
    const fahrenheit = this._degrees === "°F";
    const degrees = (c) => fahrenheit ? this._number(c * 1.8) + " °F"
      : c.toLocaleString(this._language, { minimumFractionDigits: 1, maximumFractionDigits: 2 }) + " °C";
    const exact = (c) => (fahrenheit ? c * 1.8 : c)
      .toLocaleString(this._language, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + (fahrenheit ? " °F" : " °C");
    const band = (key, glyph, tone, name, hint) => {
      const number = state(key), own = state(key + "_auto");
      if (!number) return "";
      // The entity's own unit, °C unless one was picked for it: °F is 1.8 times °C.
      const scale = number.attributes.unit_of_measurement === "°F" ? 1.8 : 1;
      const value = known(number) ? (+number.state / scale).toFixed(2) : "";
      const shown = value ? degrees(+value) : "—";
      const choices = BANDS[fahrenheit ? "°F" : "°C"].map((c) => [c.toFixed(2), degrees(c)]);
      if (own) choices.unshift(["auto", t("panel_auto")]);
      const owned = own?.state === "on";
      const attrs = `data-entity="${escapeHtml(ids[key])}" data-scale="${scale}" ${own ? `data-auto="${escapeHtml(ids[key + "_auto"])}"` : ""}`;
      return picker(glyph, tone, name, hint, attrs, choices, owned ? "auto" : value,
        // The band the thermostat picked, to the hundredth.
        owned ? [t("panel_auto"), value && exact(+value)].filter(Boolean).join(" · ") : shown);
    };

    // Home Assistant's, which it follows, or a tz database name, spaced as people write it.
    const zone = state("time_zone");
    const zoneName = (option) => option === "home_assistant"
      ? t("panel_time_zone_follow", { zone: (hass.config.time_zone ?? "").replaceAll("_", " ") })
      : option.replaceAll("_", " ");
    const timeZone = known(zone) ? picker("mdi:map-clock", "accent", "panel_time_zone", "panel_time_zone_hint",
      `data-entity="${escapeHtml(ids.time_zone)}" data-select`,
      (zone.attributes.options ?? []).map((option) => [option, zoneName(option)]), zone.state, zoneName(zone.state)) : "";

    // A remote's other thermostat, by its unit's name or its own; ones named alike add their entity.
    const follow = state("follow");
    const followed = (id) => id === "none" ? t("panel_follow_none")
      : this._units.find((other) => other.connections.some(({ entities }) => entities.climate === id))?.name
        ?? hass.states[id]?.attributes.friendly_name ?? id;
    const names = (follow?.attributes.options ?? []).map((id) => [id, followed(id)]);
    const following = follow ? picker("mdi:link-variant", "accent", "panel_follow_thermostat", "panel_follow_hint",
      `data-entity="${escapeHtml(ids.follow)}" data-select`,
      names.map(([id, name]) => [id, name !== id && names.filter(([, other]) => other === name).length > 1
        ? `${name} · ${id}` : name]), follow.state, followed(follow.state)) : "";

    const rows = brightness
      + (timeout ? picker("mdi:timer-outline", "accent", "panel_screen_timeout", "panel_screen_timeout_hint",
        `data-entity="${escapeHtml(ids.screen_timeout)}"`, TIMEOUTS.map((s) => [String(s), duration(s)]),
        seconds, seconds ? duration(+seconds) : "—") : "")
      + (always ? this._toggle(ids.screen_always_on, "mdi:monitor-shimmer", t("panel_screen_always_on"),
        t("panel_screen_always_on_hint"), always.state === "on", known(always)) : "")
      + band("heat_band", "mdi:fire", "heat", "panel_heat_band", "panel_heat_band_hint")
      + band("cool_band", "mdi:snowflake", "cool", "panel_cool_band", "panel_cool_band_hint")
      + (rounding ? this._toggle(ids.stock_temperature_rounding, "mdi:decimal-decrease",
        t("panel_stock_temperature_rounding"), t("panel_stock_temperature_rounding_hint"), rounding.state === "on",
        known(rounding)) : "")
      + timeZone + following;
    const error = this._failure && Object.values(ids).includes(this._failure.id)
      ? `<p class="error" role="alert">${escapeHtml(this._failure.message)}</p>` : "";
    return this._section("panel_settings", rows && rows + error);
  }

  /** A setting's select or slider: Automatic turns its auto switch on; a value goes to its number, °C for a band, or its select's option. */
  _choose({ dataset, value }) {
    if (dataset.select != null) return this._command(dataset.entity, "select_option", { option: value });
    if (value === "auto") return this._command(dataset.auto, "turn_on", {});
    // A band in its entity's unit, to the hundredth as Home Assistant shows it.
    const sent = dataset.scale ? Number((Number(value) * Number(dataset.scale)).toFixed(2)) : Number(value);
    if (value) return this._command(dataset.entity, "set_value", { value: sent }, dataset.auto ? { [dataset.auto]: "off" } : {});
  }

  /** An entity's state, showing the value last asked of it until it reports that or ASKED_FOR passes. */
  _shown(id) {
    const state = this._hass.states[id], asked = this._asked.get(id);
    if (!asked || !state) return state;
    const attributes = Object.entries(asked.attributes ?? {});
    if (Date.now() < asked.until && (asked.state != null && !sameState(state.state, asked.state)
      || attributes.some(([key, value]) => !sameState(state.attributes[key], value)))) {
      return { ...state, state: asked.state ?? state.state, attributes: { ...state.attributes, ...asked.attributes } };
    }
    this._asked.delete(id);
    return state;
  }


  _stepTarget(state, by) {
    if (!state || ["unavailable", "unknown", "off"].includes(state.state)) return null;
    const a = state.attributes;
    if (!(a.supported_features & 1) || !Number.isFinite(a.temperature) || a.target_temp_low != null) return null;
    const value = Number((a.temperature + by * (a.target_temp_step ?? 1)).toFixed(3));
    return value >= a.min_temp && value <= a.max_temp ? value : null;
  }

  _adjust(id, by) {
    const temperature = this._stepTarget(this._shown(id), by);
    if (temperature == null) return;
    if (this._pending !== id) return this._command(id, "set_temperature", { temperature });
    this._asked.set(id, { attributes: { temperature }, until: Date.now() + ASKED_FOR });
    this._next = { id, temperature };
    this._render();
  }

  /** Calls `action` on `id`; a value it sets, and those in `also`, show at once (_shown). */
  async _command(id, action, payload, also = {}) {
    if (this._pending) return;
    this._pending = id;
    this._failure = null;
    // A climate turned on goes to a mode of its own choosing, so only its off is asked for.
    const value = action === "set_value" ? String(payload.value)
      : action === "select_option" ? payload.option : action === "set_hvac_mode" ? payload.hvac_mode
        : { turn_on: id.startsWith("climate.") ? null : "on", turn_off: "off" }[action];
    const attributes = action === "set_temperature" ? { temperature: payload.temperature }
      : action === "set_preset_mode" ? { preset_mode: payload.preset_mode } : null;
    const asked = Object.fromEntries(Object.entries(also).map(([entity, state]) => [entity, { state }]));
    if (value != null || attributes) asked[id] = { state: value, attributes };
    const until = Date.now() + ASKED_FOR;
    for (const [entity, ask] of Object.entries(asked)) this._asked.set(entity, { ...ask, until });
    if (Object.keys(asked).length && this.isConnected) {
      // Every value asked for until then has run out by this render.
      clearTimeout(this._askedTimer);
      this._askedTimer = setTimeout(() => this._render(), ASKED_FOR);
    }
    this._render();
    try {
      await this._hass.callService(id.split(".")[0], action, payload, { entity_id: id });
    } catch (err) {
      this._failure = { id, message: errorText(err) };
      for (const entity of Object.keys(asked)) this._asked.delete(entity);
      this._next = null;
    } finally {
      this._pending = null;
      const next = this._next;
      this._next = null;
      if (next) this._command(next.id, "set_temperature", { temperature: next.temperature });
      else this._render();
    }
  }

  _dayName(day, weekday = "short") {
    return new Date(2024, 0, 1 + day).toLocaleDateString(this._language, { weekday });
  }

  _temp(c) {
    return this._number(this._degrees === "°F" ? Math.round(c * 1.8 + 32) : c) + "°";
  }

  _setting(row) {
    return row.high != null ? this._temp(row.low) + "–" + this._temp(row.high) : this._temp(row.temp);
  }

  _planData(state, water) {
    const { mode, week } = state?.attributes ?? {};
    const now = planner.localTime(this._hass.config.time_zone);
    const { days, changes } = planner.timeline(week, water, mode);
    const spans = days[now.day];
    const current = spans.find((s) => s.start <= now.minute && now.minute < s.end);
    const next = planner.nextChange(changes, now, water ? null : current?.row);
    const title = t(water ? "hot_water" : mode === "range" ? "heat_cool" : mode === "cool" ? "cooling" : "heating");
    let detail = "";
    if (unavailable(state)) detail = t("unavailable");
    else if (!changes.length) detail = t("no_schedule");
    else if (water && current) detail = t("on_until", { time: current.row.off });
    else if (next) {
      const time = next.row.time ?? next.row.on;
      const when = next.day === now.day && planner.minutes(time) > now.minute
        ? t("when_at", { time }) : t("when_day", { time, day: this._dayName(next.day) });
      detail = water ? t("next_period", { when }) : t("next_change", { when, temps: this._setting(next.row) });
    }
    return { title, detail, days, spans, now: now.minute, day: now.day,
      current: !water && current ? this._setting(current.row) : null };
  }

  _schedule(unit, changed) {
    if (this._drag) return;
    this._calendars = {};
    const weeks = ["heating", "hot_water"].map((key) => {
      const entity = entityOf(this._hass, unit, key);
      return entity ? this._week(entity, key) : "";
    }).join("");
    this._update(".details", `<div class="stack">${weeks}</div>`);
    if (changed && this._plan === "hot_water") {
      this.shadowRoot.querySelector('[data-calendar="hot_water"]')?.scrollIntoView({ block: "start" });
    }
  }

  _week(entity, selected) {
    const state = this._hass.states[entity];
    const water = selected === "hot_water";
    const draft = this._pendingWeeks.get(entity);
    const original = draft?.attrs ?? state?.attributes ?? {};
    const a = draft ? { ...original, week: draft.week } : original;
    const plan = this._planData({ ...state, attributes: a }, water);
    const editable = !this._saving && !unavailable(state) && !!a.week && a.writable !== false;
    const ticks = Array.from({ length: 9 }, (_, i) => `<span style="left:${i * 12.5}%">${i * 3}</span>`).join("");
    this._calendars[selected] = { entity, water, editable, attrs: a, original, plan };
    const rows = plan.days.map((blocks, i) => {
      const slots = this._slots(blocks, water, editable);
      const today = plan.day === i;
      return `<button class="week-row ${today ? "today" : ""}" data-week="${i}" ${editable ? "" : "disabled"}
        aria-label="${label("edit")} · ${this._dayName(i, "long")}">
        <span>${this._dayName(i)}${today ? `<small>${label("panel_today")}</small>` : ""}</span>
        <span class="track">${slots}${today ? `<i style="left:${plan.now / 14.4}%"></i>` : ""}</span>
        ${editable ? icon("mdi:dots-vertical") : ""}</button>`;
    }).join("");
    const tone = water ? "var(--state-water_heater-eco-color, #4caf50)" : a.mode === "cool" ? "var(--state-climate-cool-color, #2196f3)"
      : a.mode === "range" ? "var(--purple-color, #926bc7)" : "var(--state-climate-heat-color, #ff6f22)";
    const controls = water ? this._waterTools(a.related ?? {}) : "";
    return `<section class="box planner" data-calendar="${selected}" style="--tone:${tone}">
        <div class="row plan-head">
          <span class="orb">${icon(water ? "mdi:water" : "mdi:calendar-week")}</span>
          <div class="what"><h2>${escapeHtml(plan.title)}</h2>
            <small>${escapeHtml([plan.current, plan.detail].filter(Boolean).join(" · "))}</small></div>
          ${controls}
        </div>
        ${editable ? `<p>${label("edit_hint")} · ${label("drag_edge_hint")}</p>` : ""}
        <div class="ruler">${ticks}<b style="left:clamp(16px,${plan.now / 14.4}%,calc(100% - 16px))">${planner.hhmm(plan.now)}</b></div>
        ${rows}
        ${draft ? `<div class="row week-review">
          ${draft.error ? `<span class="what error">${escapeHtml(draft.error)}</span>` : ""}
          <button class="plain" data-revert ${this._saving ? "disabled" : ""}>${label("themes_cancel")}</button>
          <button class="primary" data-save-week ${editable ? "" : "disabled"}>${swap("save", "saving", this._saving)}</button></div>` : ""}
        <div class="keys"><i></i>${label(water ? "off" : a.mode === "cool" ? "high" : "low")}<i></i>${label(water ? "on" : a.mode === "cool" ? "low" : "high")}</div>
      </section>`;
  }

  _calendarFor(element) {
    return this._calendars[element.closest("[data-calendar]").dataset.calendar];
  }

  _slots(blocks, water, editable) {
    return blocks.map((b, index) => {
      const text = water ? this._duration(b.duration * 60) : this._setting(b.row);
      const hint = planner.hhmm(b.start) + " – " + planner.hhmm(b.end) + " · " + text;
      const strength = b.row.high != null ? 70 : Math.round(b.level ** 1.6 * 100);
      const style = `left:${b.start / 14.4}%;width:${(b.end - b.start) / 14.4}%;--strength:${strength}%`;
      const start = editable && !b.carry ? '<i data-edge="start"></i>' : "";
      const end = editable && (b.end < 1440 || water && b.row.off === "00:00") ? '<i data-edge="end"></i>' : "";
      return `<span class="slot${strength > 45 ? " strong" : ""}" data-block="${index}" style="${style}" title="${hint}">${start}<span>${text}</span>${end}</span>`;
    }).join("");
  }

  _startBlock(event) {
    const track = event.target.closest(".track");
    if (!track || event.button !== 0 || this._drag) return;
    const calendar = this._calendarFor(track);
    if (!calendar.editable) return;
    const day = Number(track.closest("[data-week]").dataset.week);
    const box = track.getBoundingClientRect();
    const slot = event.target.closest(".slot");
    const { plan, water } = calendar;
    const block = slot && plan.days[day][Number(slot.dataset.block)];
    const edge = event.target.dataset.edge || "move";
    track.setPointerCapture(event.pointerId);
    this._drag = { track, day, edge, block, water, x: event.clientX, y: event.clientY, box, calendar, pointer: event.pointerId };
  }

  _moveBlock(event) {
    const drag = this._drag;
    if (!drag || drag.pointer !== event.pointerId) return;
    const { track, day, block, edge, water, box, x, calendar } = drag;
    if (!drag.week) {
      const dx = Math.abs(event.clientX - x);
      if (dx < 4 || (event.pointerType === "touch" && dx <= Math.abs(event.clientY - drag.y))) return;
    }
    const { week, mode } = calendar.attrs;
    let from, to;
    if (block) {
      const delta = (event.clientX - x) * 1440 / box.width;
      ({ week: drag.week, from, to } = planner.drag(week, water, block, edge, delta));
    } else {
      const snap = (point) => Math.min(1440, Math.max(0, Math.round((point - box.left) * 96 / box.width) * 15));
      from = Math.min(1425, snap(x), snap(event.clientX));
      to = Math.max(from + 15, snap(x), snap(event.clientX));
      const name = planner.DAYS[day];
      const rows = [...(week[name] ?? []), this._defaultRow(calendar, from, to)];
      drag.week = { ...week, [name]: rows.sort((a, b) => (a.time ?? a.on).localeCompare(b.time ?? b.on)) };
    }
    const label = planner.hhmm(from) + " – " + planner.hhmm(to);
    if (drag.label === label) return;
    drag.label = label;
    const days = planner.timeline(drag.week, water, mode).days;
    track.closest("[data-calendar]").querySelectorAll(".track").forEach((row, i) => {
      row.innerHTML = this._slots(days[i], water, true);
    });
    const hint = document.createElement("b");
    hint.className = "drag-preview";
    hint.textContent = label;
    hint.style.left = `clamp(54px, ${event.clientX - box.left}px, calc(100% - 54px))`;
    track.append(hint);
  }

  _endBlock(cancel, event) {
    const drag = this._drag;
    if (!drag || event.pointerId !== drag.pointer) return;
    this._drag = null;
    if (!drag.week) return;
    this._skipWeekClick = true;
    setTimeout(() => { this._skipWeekClick = false; }, 0);
    if (!cancel) {
      const { entity, original, water } = drag.calendar;
      this._pendingWeeks.set(entity, { entity, attrs: original, week: drag.week, water });
    }
    this.shadowRoot.querySelector(".details")._html = null;
    this._render();
  }

  async _saveWeek(entity) {
    const draft = this._pendingWeeks.get(entity);
    if (!draft || this._saving) return;
    this._saving = true;
    this._render();
    try {
      await this._writeWeek(draft.entity, draft.attrs, draft.week, draft.water);
    } catch (error) {
      draft.error = errorText(error);
    } finally {
      this._saving = false;
      this._render();
    }
  }

  _defaultRow({ water, attrs }, start, end = start + 60) {
    const time = planner.hhmm(start);
    if (water) return { on: time, off: planner.hhmm(end) };
    if (attrs.mode === "range") return { time, low: 19, high: 24 };
    return { time, temp: attrs.mode === "cool" ? 24 : 20 };
  }

  _editDay(cal, day) {
    if (!cal.editable) return;
    const rows = structuredClone(cal.attrs.week?.[planner.DAYS[day]] ?? []);
    this._draft = { ...cal, rows, day, copies: [] };
    this._dayForm();
  }

  _dayForm() {
    const { water, attrs, rows, day, copies } = this._draft;
    const input = (key, value, title) => `<label>${label(title)}
      <input required name="${key}" type="time" value="${escapeHtml(value)}"></label>`;
    const fields = rows.map((row, i) => `<div class="edit-row">
      ${water ? input("on", row.on, "on") + input("off", row.off, "off") :
        input("time", row.time, "time") + (attrs.mode === "range"
          ? this._degreeField("low", row.low, attrs) + this._degreeField("high", row.high, attrs)
          : this._degreeField("temp", row.temp, attrs))}
      <button type="button" class="icon-button" data-remove="${i}" aria-label="${label("remove")}">${icon("mdi:trash-can-outline")}</button>
      </div>`).join("");
    const days = planner.DAYS.map((name, i) => i === day ? "" :
      `<label><input type="checkbox" name="copy" value="${i}" ${copies.includes(i) ? "checked" : ""}>${this._dayName(i)}</label>`).join("");
    const add = rows.length < (attrs.max_per_day ?? (water ? 6 : 10))
      ? `<button type="button" class="plain" data-add>${icon("mdi:plus")} ${label(water ? "add_period" : "add_change")}</button>` : "";
    this._dialog(this._dayName(day, "long") + " · " + this._draft.plan.title,
      `${fields}${add}<div class="divider"></div><p>${label("copy")}</p><div class="copies">${days}</div>`, "schedule", "save");
  }

  _readDay() {
    const form = this.shadowRoot.querySelector("dialog form");
    const draft = this._draft;
    draft.copies = new FormData(form).getAll("copy").map(Number);
    draft.rows = [...form.querySelectorAll(".edit-row")].map((row) => Object.fromEntries(
      [...row.querySelectorAll("input")].map((field) => [field.name, field.type === "time" ? field.value : this._celsius(field)])));
  }

  async _saveDay() {
    this._readDay();
    const { attrs, day, rows, copies, entity, water } = this._draft;
    const changes = planner.edits(attrs.week, day, rows, copies);
    await this._writeWeek(entity, this._draft.original ?? attrs, { ...attrs.week, ...changes }, water);
  }

  async _writeWeek(entity, attrs, week, water) {
    const live = this._hass.states[entity];
    if (unavailable(live) || live.attributes.writable === false || live.attributes.mode !== attrs.mode ||
        live.attributes.schedule_handle !== attrs.schedule_handle) throw new Error(t("mode_changed"));
    const days = Object.fromEntries(Object.entries(week).filter(([key, rows]) =>
      JSON.stringify(rows) !== JSON.stringify(attrs.week[key] ?? [])));
    if (Object.keys(days).some((key) => JSON.stringify(attrs.week[key]) !== JSON.stringify(live.attributes.week[key]))) {
      throw new Error(t("mode_changed"));
    }
    if (Object.keys(days).length) {
      await this._hass.callService("unfr0zen", water ? "set_hot_water_schedule" : "set_schedule", { days }, { entity_id: entity });
    }
    this._pendingWeeks?.delete(entity);
  }

  _lock(unit) {
    const id = entityOf(this._hass, unit, "lock");
    const state = this._hass.states[id];
    if (!state) return "";
    const locked = state.state === "locked";
    const { temperature_low: low, temperature_high: high } = state.attributes;
    const range = low != null && locked ? this._temp(low) + (high != null && high !== low ? "–" + this._temp(high) : "") : "";
    const action = locked ? "unlock" : "lock";
    return `<section class="box">${this._row(locked ? "mdi:lock" : "mdi:lock-open-outline",
      t(action), [this._hass.formatEntityState(state), range].filter(Boolean).join(" · "), "",
      unavailable(state) ? "" : "lock", id, locked ? "good" : "muted")}</section>`;
  }

  _degreeField(key, value, attrs) {
    const min = attrs.min_temp ?? 4.5, max = attrs.max_temp ?? 35;
    const step = attrs.temp_step ?? attrs.temperature_step ?? 0.5;
    const convert = (c) => c == null ? "" : this._degrees === "°F" ? Math.round(c * 1.8 + 32) : Number(c);
    return `<label>${label(key === "temp" ? "temperature" : key)} (${escapeHtml(this._degrees)})
      <input required type="number" name="${key}" min="${convert(min)}" max="${convert(max)}"
        step="${this._degrees === "°F" ? 1 : step}" data-step-size="${step}" data-original="${Number(value)}" value="${convert(value)}"></label>`;
  }

  _celsius(field) {
    if (!field.value) return null;
    if (this._degrees !== "°F") return Number(field.value);
    if (field.value === field.defaultValue) return Number(field.dataset.original);
    const step = Number(field.dataset.stepSize);
    return Math.round((Number(field.value) - 32) / 1.8 / step) * step;
  }

  _openLock(entity) {
    if (!known(this._hass.states[entity])) return;
    cards.openLockDialog(this.shadowRoot.querySelector(".lock"), this._hass, {
      entity, name: this._unit.name, climate: entityOf(this._hass, this._unit, "climate"),
    });
  }

  _dialog(title, body, kind, action) {
    const dialog = this.shadowRoot.querySelector("dialog");
    dialog.innerHTML = `<form data-kind="${kind}">
      <div class="row between"><h2>${escapeHtml(title)}</h2>
        <button type="button" class="icon-button" data-close aria-label="${label("close")}">${icon("mdi:close")}</button></div>
      ${body}<p role="alert" class="error"></p>
      ${action ? `<footer><button type="button" class="plain" data-close>${label("themes_cancel")}</button>
        <button class="primary" type="submit">${label(action)}</button></footer>` : ""}</form>`;
    if (!dialog.open) dialog.showModal();
  }

  async _submit(event) {
    event.preventDefault();
    const form = event.target;
    const kind = form.dataset.kind;
    if (kind === "dates") return this._dateRange(form);
    if (this._saving || kind === "theme") return;
    this._saving = true;
    form.querySelectorAll("button").forEach((b) => b.disabled = true);
    try {
      if (kind === "sources") await this._saveSources(form);
      else if (kind === "schedule") await this._saveDay();
      form.closest("dialog").close();
    } catch (error) {
      form.querySelector(".error").textContent = errorText(error);
    } finally {
      this._saving = false;
      if (kind === "schedule") this._render();
      form.querySelectorAll("button").forEach((b) => b.disabled = false);
    }
  }

  _waterTools(related) {
    const states = this._hass.states;
    const sw = states[related.hot_water_switch];
    const heater = states[related.water_heater];
    const boost = states[related.hot_water_boost];
    const control = sw ?? heater;
    const active = states[related.hot_water_active]?.state === "on";
    const on = control && !unavailable(control) && control.state !== "off";
    const toggle = control ? `<button data-water-toggle role="switch" aria-checked="${on}"
      ${unavailable(control) ? "disabled" : ""}>${label(on ? "on" : "off")}</button>` : "";
    this._boost = new Map();
    const option = (title, domain, service, state, payload = {}) => {
      const i = this._boost.size;
      this._boost.set(String(i), { domain, service, state, payload });
      return `<button data-boost="${i}" ${unavailable(state) ? "disabled" : ""}>${escapeHtml(title)}</button>`;
    };
    let buttons = "";
    const matter = heater && this._hass.entities[heater.entity_id]?.platform === "matter";
    if (boost?.entity_id.startsWith("select.")) {
      for (const name of boost.attributes.options ?? []) {
        if (parseInt(name)) buttons += option(this._duration(parseInt(name) * 60), "select", "select_option", boost, { option: name });
        else if (name.toLowerCase() === "off") buttons += option(t("off"), "select", "select_option", boost, { option: name });
      }
    } else if (boost?.entity_id.startsWith("number.")) {
      for (const value of [30, 60, 120, 0]) buttons += option(value ? this._duration(value * 60) : t("off"), "number", "set_value", boost, { value });
    } else if (matter) {
      for (const duration of [1800, 3600, 7200]) buttons += option(this._duration(duration), "matter", "water_heater_boost", heater, { duration });
      if (heater.state === "high_demand") buttons += boost ? option(t("off"), "switch", "turn_off", boost)
        : option(t("off"), "water_heater", "set_operation_mode", heater, { operation_mode: "eco" });
    } else if (boost) buttons = option(t(boost.state === "on" ? "off" : "boost_now"), "switch", "toggle", boost);
    else if (heater) {
      const running = heater.state === "high_demand";
      buttons = option(t(running ? "off" : "boost_now"), "water_heater", "set_operation_mode", heater,
        { operation_mode: running ? "eco" : "high_demand" });
    }
    const remaining = boost && parseInt(boost.state);
    const status = remaining ? t("boosting_for", { duration: this._duration(remaining * 60) })
      : boost?.state === "on" || heater?.state === "high_demand" ? t("boosting") : t("boost");
    return toggle || buttons || active ? `<div class="row water">
      ${active ? `<small>${label("heating_now")}</small>` : ""}${toggle}
      ${buttons ? `<span>${escapeHtml(status)}</span><div class="range">${buttons}</div>` : ""}</div>` : "";
  }

  async _waterAction(button) {
    const related = this._calendarFor(button).attrs.related;
    const command = this._boost.get(button.dataset.boost);
    try {
      button.disabled = true;
      if (command) {
        await this._hass.callService(command.domain, command.service, command.payload, { entity_id: command.state.entity_id });
      } else if (this._hass.states[related.hot_water_switch]) {
        await this._hass.callService("switch", "toggle", {}, { entity_id: related.hot_water_switch });
      } else {
        const heater = related.water_heater;
        const operation_mode = this._hass.states[heater].state === "off" ? "eco" : "off";
        await this._hass.callService("water_heater", "set_operation_mode", { operation_mode }, { entity_id: heater });
      }
      this._error = null;
    } catch (error) {
      this._error = errorText(error);
    } finally {
      button.disabled = false;
      this._render();
    }
  }


  _themeText(theme, key) {
    return theme?.translations?.[this._language]?.[key] ?? theme?.[key] ?? "";
  }

  _themeButton(op, id, name, disabled = false) {
    return `<button class="plain" data-op="${op}" data-id="${escapeHtml(id)}" ${disabled ? "disabled" : ""}>${escapeHtml(name)}</button>`;
  }

  _themeAction(release, inventory, disabled) {
    const installed = inventory.themes.find((item) => item.id === release.id);
    const update = installed?.source === "managed" && installed.sha256 !== release.url?.slice(-64);
    if (installed && !update) return `<small>${icon("mdi:check")} ${label("themes_installed")}</small>`;
    return this._themeButton("install", release.id, t(update ? "themes_update" : "themes_install"), disabled);
  }

  _themePage(unit) {
    const entity = entityOf(this._hass, unit, "themes");
    const state = this._hass.states[entity];
    const offline = unavailable(state);
    if (this._shop?.entity !== entity) this._shop = { entity, query: "" };
    const shop = this._shop;
    if (!offline) shop.state = state;
    const a = shop.state?.attributes ?? {};
    const inventory = a.theme_inventory;
    const admin = this._hass.user?.is_admin;
    const market = !!(inventory && admin);
    if (market && !shop.requested) {
      shop.requested = true;
      this._themeRequest("browse");
    }
    const releases = shop.catalog?.themes ?? [];
    const progress = a.theme_progress ?? {};
    const locked = offline || a.theme_busy || a.theme_pending || shop.sending || (inventory && !admin);
    const themes = inventory?.themes ?? (a.options ?? []).map((option) => ({ id: option, label: option }));
    const current = inventory?.active ?? shop.state?.state;
    const image = (theme) => theme?.preview
      ? `<img src="${escapeHtml(theme.preview)}" alt="" loading="lazy" referrerpolicy="no-referrer">`
      : `<span class="orb">${icon("mdi:thermostat")}</span>`;
    const installed = themes.map((theme) => {
      const release = theme.source === "managed" && releases.find((item) => item.id === theme.id);
      const active = theme.id === current;
      const name = this._themeText(release, "name") || theme.label;
      const version = theme.version?.length < 32 ? theme.version : "";
      const remove = inventory && admin && theme.source !== "bundled" && !active;
      return `<div class="row">
        <button class="route what" data-op="${inventory ? "activate" : "select"}" data-id="${escapeHtml(theme.id)}"
          aria-pressed="${active}" ${active || locked ? "disabled" : ""}>${image(release)}
          <span class="what">${escapeHtml(name)}<small>${escapeHtml(version)}</small></span>
          ${icon(active ? "mdi:check-circle" : "mdi:circle-outline")}</button>
        ${remove ? `<button class="icon-button" data-op="remove" data-id="${escapeHtml(theme.id)}"
          aria-label="${escapeHtml(t("themes_delete", { name }))}" ${locked ? "disabled" : ""}>${icon("mdi:delete-outline")}</button>` : ""}
        </div>`;
    }).join("");
    const message = offline ? t("unavailable") : inventory && !admin ? t("themes_admin")
      : a.theme_pending ? t("themes_interrupted") : a.theme_busy || shop.sending ? t("themes_working") : "";
    const failure = inventory?.last_failure;
    const error = shop.error || progress.error || (failure && t("themes_failed", { name: failure.id }));
    const notice = `<div role="status">${escapeHtml(message)}
      ${progress.state === "receiving" && progress.size ? `<progress max="${Number(progress.size)}" value="${Number(progress.offset)}"></progress>` : ""}
      ${error ? `<p class="error">${escapeHtml(error)}</p>` : ""}
      ${market && a.theme_pending && !a.theme_busy ? this._themeButton("retry", "", t("themes_retry"), offline || shop.sending) : ""}
      ${market && (a.theme_can_cancel || (a.theme_busy && ["downloading", "receiving"].includes(progress.state)))
        ? this._themeButton("cancel", "", t("themes_cancel_install"), offline || shop.sending) : ""}</div>`;
    const slot = this.shadowRoot.querySelector(".details");
    if (!slot.querySelector(".installed") || !!slot.querySelector(".catalog") !== market) {
      slot.innerHTML = `<div class="overview"><section class="box installed"></section>
        ${market ? `<section class="box">
        <div class="row between"><h2>${label("themes_marketplace")}</h2>
        <button class="icon-button" data-op="refresh" aria-label="${label("themes_refresh")}">${icon("mdi:refresh")}</button></div>
        <input class="search" type="search" placeholder="${label("themes_search")}" aria-label="${label("themes_search")}">
        <div class="catalog"></div></section>` : ""}</div>`;
    }
    this._update(".installed", `<h2>${label("themes_installed")}</h2>${notice}${installed}`);
    if (!market) return;
    const items = releases.filter((theme) => [theme.id, this._themeText(theme, "name"), this._themeText(theme, "description")]
      .some((name) => name.toLowerCase().includes(shop.query.toLowerCase()))).map((theme) =>
      `<article class="release"><button data-op="details" data-id="${escapeHtml(theme.id)}">
        ${image(theme)}<b>${escapeHtml(this._themeText(theme, "name"))}</b>
        <small>${escapeHtml(this._themeText(theme, "description"))}</small></button>
        ${this._themeAction(theme, inventory, locked)}</article>`).join("");
    const empty = shop.loading ? t("themes_loading") : shop.query ? t("themes_no_match", { query: shop.query }) : t("themes_empty");
    this._update(".catalog", `${shop.catalog?.warning ? `<p>${escapeHtml(shop.catalog.warning)}</p>` : ""}
      <div class="gallery">${items || escapeHtml(empty)}</div>`);
  }

  async _themeRequest(op, id = "") {
    const shop = this._shop;
    const a = this._hass.states[shop.entity]?.attributes ?? {};
    const inv = a.theme_inventory;
    const browsing = op === "browse" || op === "refresh";
    if (op === "details") {
      const theme = shop.catalog?.themes.find((item) => item.id === id);
      if (!theme || !inv) return;
      const previews = ["heating", "cooling", "idle", "off"].filter((key) => theme.previews?.[key]).map((key) =>
        `<figure><img src="${escapeHtml(theme.previews[key])}" alt="" referrerpolicy="no-referrer">
          <figcaption>${label(key === "idle" ? "themes_idle" : key)}</figcaption></figure>`).join("");
      const author = (person) => typeof person === "string" ? person : person?.name;
      const people = [theme.version, author(theme.author), ...(theme.contributors ?? []).map(author), theme.license].filter(Boolean);
      return this._dialog(this._themeText(theme, "name"), `<div class="previews">${previews}</div>
        <p>${escapeHtml(this._themeText(theme, "description"))}</p><small>${escapeHtml(people.join(" · "))}</small>
        ${this._themeAction(theme, inv, a.theme_busy || a.theme_pending || shop.sending)}`, "theme");
    }
    if (browsing ? shop.loading : shop.sending) return;
    const name = inv?.themes.find((item) => item.id === id)?.label ?? id;
    if (op === "remove" && !window.confirm(t("themes_delete_question", { name }))) return;
    if (op === "cancel" && !window.confirm(t("themes_cancel_question"))) return;
    const flag = browsing ? "loading" : "sending";
    shop[flag] = true;
    shop.error = null;
    if (!browsing) this.shadowRoot.querySelector("dialog").close();
    try {
      if (!browsing) this._render();
      if (op === "select") await this._hass.callService("select", "select_option", { option: id }, { entity_id: shop.entity });
      else {
        const result = await this._hass.callWS({ type: "unfr0zen/themes", entity_id: shop.entity, op, theme_id: id });
        if (browsing) shop.catalog = result;
      }
    } catch (err) {
      shop.error = errorText(err);
    } finally {
      shop[flag] = false;
      this._render();
    }
  }


  _update(selector, html) {
    const slot = this.shadowRoot.querySelector(selector);
    if (!slot || slot._html === html) return;
    const controls = () => [...slot.querySelectorAll("button,select,input[type=range]")];
    const focused = this.shadowRoot.activeElement;
    // A control disabled while it writes takes the focus back once it can, unless it went elsewhere.
    const focus = focused ? (slot.contains(focused) ? controls().indexOf(focused) : -1) : slot._focus ?? -1;
    slot.innerHTML = html;
    slot._html = html;
    const control = controls()[focus];
    control?.focus({ preventScroll: true });
    slot._focus = control?.disabled ? focus : undefined;
  }

  _render() {
    const root = this.shadowRoot;
    if (cardsFailed) {
      root.textContent = `unfr0zen: ${cardsFailed.message ?? cardsFailed}`;
      return;
    }
    if (!this._hass || !cards || !this.isConnected) return;
    if (!root.querySelector("main")) {
      root.innerHTML = `<style>${STYLES}</style><header class="toolbar"></header><nav></nav><main></main><dialog></dialog>`;
      root.addEventListener("scroll", ({ target }) => {
        if (target.matches?.(".rhythm-days") && !this._period.retry && target.scrollTop > 0
          && target.scrollHeight - target.scrollTop - target.clientHeight <= 2) this._older();
      }, true);
      const dialog = root.querySelector("dialog");
      dialog.addEventListener("cancel", (event) => {
        if (this._saving) event.preventDefault();
      });
      dialog.addEventListener("close", () => {
        if (dialog.open) return;
        this._draft = null;
        dialog.replaceChildren();
      });
    }
    const units = this._units ?? [];
    const tabs = TABS.filter(([tab]) => units.some((u) => this._supports(u, tab)));
    if (units.length && !tabs.some(([tab]) => tab === this._tab)) this._tab = "thermostats";
    if (units.length && this._tab !== "thermostats" && (!this._unit || !this._supports(this._unit, this._tab))) {
      this._picked = units.find((u) => this._supports(u, this._tab))?.key;
    }
    const unit = this._tab === "thermostats" ? null : this._unit;
    const tab = this._tab;
    const menu = this._narrow ? `<button class="icon-button" data-menu aria-label="${label("panel_menu")}">${icon("mdi:menu")}</button>` : "";
    this._update(".toolbar", `${menu}<span class="brand${this._hass.themes?.darkMode ? " dark" : ""}">
          <span class="brand-icon"><img src="${LOGO}" alt=""></span>
          <span><span class="wordmark" role="img" aria-label="unfr0zen">unfr<svg class="zero" viewBox="0 -12 625 724" aria-hidden="true"><desc>0</desc><path
            fill-rule="evenodd" d="M40 350C40 131 151 -11 313 -11S585 131 585 350 474 711 313 711 40 569 40 350Z
              M156 350C156 200 218 95 313 95Q358 95 391 121L190 523Q156 456 156 350Z
              M469 350C469 500 407 605 312 605Q267 605 234 579L435 177Q469 244 469 350Z"/></svg>zen</span>
            <small>${RELEASE ? "v" + escapeHtml(RELEASE) + " · " : ""}${label("panel_climate")}</small></span></span>`);
    this._update("nav", tabs.map(([key, glyph]) =>
      `<button class="row ${key === tab ? "active" : ""}" data-tab="${key}" aria-current="${key === tab ? "page" : "false"}">
        ${icon(glyph)}${label("panel_" + key)}</button>`).join(""));
    if (!units.length) {
      this._layout = null;
      const message = this._error ? escapeHtml(t("panel_load_failed", { error: this._error }))
        : label(this._units ? "panel_empty" : "themes_loading");
      this._update("main", `<div class="empty">${message}</div>`);
      return;
    }
    const layout = JSON.stringify([tab, unit?.key]);
    const main = root.querySelector("main");
    const changed = layout !== this._layout;
    if (changed) {
      if (!this._saving) root.querySelector("dialog").close();
      this._drag = null;
      this._layout = layout;
      this._visible = null;
      this._dates = this._window = this._anchor = this._renaming = null;
      main._html = null;
      const body = tab === "status"
        ? `<div class="overview"><div class="stack"><div class="climate"></div><div class="controls"></div><div class="lock"></div><div class="settings"></div><div class="insights"></div></div>
            <div class="details stack"></div></div>`
        : `<div class="details"></div>`;
      main.innerHTML = `<div class="wrap"><div class="heading"></div><div class="notice" role="alert"></div>${body}</div>`;
      main.scrollTop = 0;
      root.querySelector("nav .active")?.scrollIntoView({ inline: "nearest", block: "nearest" });
    }
    this._update(".notice", this._error ? `<p class="error">${escapeHtml(this._error)}</p>` : "");
    if (!unit) {
      this._history(units, 6);
      this._update(".details", this._listHtml());
      return;
    }
    let analytics;
    if (tab === "analytics") {
      this._history([unit], this._days === 30 ? 720 : 168);
      analytics = this._analytics(unit);
    }
    const sensors = tab === "sensors" ? this._sensorData(unit) : [];
    if (tab === "sensors") this._loadHistory(sensors.map((s) => s.temperature?.entity_id).filter(Boolean), this._hours, { sensors: true });
    this._update(".heading", this._headHtml(unit));
    if (changed) root.querySelector(".choices [aria-pressed=true]")?.scrollIntoView({ inline: "nearest", block: "nearest" });
    if (this._renaming && root.querySelector(".rename")) return;
    switch (tab) {
      case "analytics": {
        const scroll = root.querySelector(".rhythm-days")?.scrollTop;
        this._update(".details", analytics);
        const days = root.querySelector(".rhythm-days");
        if (days && scroll && days.scrollTop !== scroll) days.scrollTop = scroll;
        return;
      }
      case "sensors": return this._update(".details", `<div class="sensor-grid">${sensors.map((s) => this._sensorCard(s)).join("")}</div>`);
      case "boiler": return this._update(".details", this._boilerHtml(unit));
      case "schedules": return this._schedule(unit, changed);
      case "themes": return this._themePage(unit);
      case "status": {
        this._history([unit], 6);
        this._update(".climate", this._hero(unit, entityOf(this._hass, unit, "climate")));
        this._update(".controls", this._modes(unit));
        this._update(".lock", this._lock(unit));
        this._update(".settings", this._settings(unit));
        const data = this._charts[entityOf(this._hass, unit, "climate")];
        if (data && !data.smart) data.smart = this._smart(unit, data.series, data.start, data.end);
        this._update(".insights", data?.smart ?? "");
        this._update(".details", this._plans(unit) + this._deviceRows(unit) + this._section("panel_sensors", this._sensorPicker(unit) + this._sensorRows(unit)));
      }
    }
  }


  _click(event) {
    const button = event.target.closest("button");
    if (!button || button.disabled) return;
    const ds = button.dataset;
    if (ds.toggle) {
      const state = this._hass.states[ds.toggle];
      if (!known(state)) return;
      const on = button.getAttribute("aria-checked") === "true";
      return this._command(ds.toggle, on ? "turn_off" : "turn_on", {});
    }
    if (ds.preset) {
      const id = entityOf(this._hass, this._unit, "climate");
      if (this._hass.states[id]?.attributes.preset_modes?.includes(ds.preset)) {
        return this._command(id, "set_preset_mode", { preset_mode: ds.preset });
      }
      return;
    }
    if (ds.sources != null) return this._sourcePicker();
    if (ds.explain != null) {
      const tolerance = this._degrees === "°F" ? 0.9 : 0.5;
      return this._dialog(t("panel_period"), `<p>${label("panel_on_target")} · ±${this._target(tolerance)}</p>
        <p>${label("panel_price_rule")}</p>`, "info");
    }
    if (ds.calendar != null) {
      const tz = this._hass.config.time_zone;
      const { start, end } = this._analyticsRange(this._period.end);
      const quick = [6, 24].map((hours) => `<button class="plain" type="button" data-recent="${hours}">
        ${escapeHtml(t("duration_hours", { h: hours }))}</button>`).join("");
      return this._dialog(t("panel_history"), `<div class="dates">${this._dateFields(historyData.dateKey(start, tz),
        historyData.dateKey(Math.max(start, end - 1), tz))}</div><div class="row">${quick}</div>`, "dates", "panel_apply");
    }
    if (ds.recent) {
      const end = Date.now() / 1000;
      this._dates = { start: end - Number(ds.recent) * 3600, end };
      this._window = null;
      button.closest("dialog").close();
      return this._render();
    }
    if (ds.days || ds.unzoom != null) {
      this._window = null;
      if (ds.days) {
        this._days = Number(ds.days);
        this._dates = null;
      }
      return this._render();
    }
    if (ds.pickDates != null) {
      const form = this.shadowRoot.querySelector(".dates");
      form.hidden = !form.hidden;
      return;
    }
    if (ds.older != null) {
      const days = this.shadowRoot.querySelector(".rhythm-days");
      if (days.scrollHeight - days.scrollTop > days.clientHeight + 2) days.scrollBy(0, days.clientHeight);
      else this._older();
      return;
    }
    if (ds.resetDates != null) {
      this._dates = this._window = null;
      return this._render();
    }
    if (ds.op) return this._themeRequest(ds.op, ds.id);
    if (ds.lock) return this._openLock(ds.lock);
    if (ds.close != null) return button.closest("dialog").close();
    if (ds.saveWeek != null) return this._saveWeek(this._calendarFor(button).entity);
    if (ds.revert != null) {
      this._pendingWeeks.delete(this._calendarFor(button).entity);
      return this._render();
    }
    if (this._skipWeekClick && ds.week != null) return;
    if (ds.week != null && !this.shadowRoot.querySelector("dialog").open) return this._editDay(this._calendarFor(button), Number(ds.week));
    if (ds.boost != null || ds.waterToggle != null) return this._waterAction(button);
    if (ds.add != null || ds.remove != null) {
      this._readDay();
      const draft = this._draft;
      if (ds.remove != null) draft.rows.splice(Number(ds.remove), 1);
      else {
        const last = draft.rows.at(-1);
        const from = last ? planner.minutes(last.off || last.time || "05:00") + 60 : 360;
        draft.rows.push(this._defaultRow(draft, from));
      }
      return this._dayForm();
    }

    if (button.dataset.device !== undefined) {
      event.stopPropagation();
      if (button.dataset.device) navigate(`/config/devices/device/${button.dataset.device}`);
      return;
    }
    if (button.dataset.step) {
      const id = button.dataset.climate;
      this._adjust(id, Number(button.dataset.step));
      return;
    }
    if (button.dataset.more) {
      this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: button.dataset.more } }));
      return;
    }
    if (button.dataset.menu !== undefined) {
      this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
      return;
    }
    if (button.dataset.rename !== undefined) {
      this._renaming = this._unit?.key;
      this._render();
      const input = this.shadowRoot.querySelector(".rename");
      input?.focus();
      input?.select();
      return;
    }
    if (button.dataset.mode) {
      const id = entityOf(this._hass, this._unit, "climate");
      const state = this._shown(id);
      const mode = button.dataset.mode;
      if (state?.attributes.hvac_modes?.includes(mode) && mode !== state.state) {
        this._command(id, "set_hvac_mode", { hvac_mode: mode });
      }
    } else if (button.dataset.plan) {
      this._plan = button.dataset.plan;
      this._go("schedules");
    } else if (button.dataset.day != null) {
      const id = entityOf(this._hass, this._unit, "climate");
      const { start, end } = this._charts[id].stats.days[Number(button.dataset.day)];
      this._window = { start, end };
      this._render();
    } else if (button.dataset.view) {
      this._comfort = button.dataset.view === "comfort";
      this._render();
    } else if (button.dataset.hours) {
      this._window = null;
      this._dates = null;
      if (this._tab === "boiler") this._boilerHours = Number(button.dataset.hours);
      else this._hours = Number(button.dataset.hours);
      this._render();
    } else if (button.dataset.tab) {
      if (button.dataset.tab === "schedules" && this._tab !== "schedules") this._plan = null;
      this._go(button.dataset.tab, button.dataset.unit);
    }
  }
}

customElements.get("unfr0zen-panel") || customElements.define("unfr0zen-panel", Unfr0zenPanel);
