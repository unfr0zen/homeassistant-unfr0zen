import assert from "node:assert/strict";
import test from "node:test";
import { analyse, boilerStats, crop, fanRuns, intervals, measurementIntervals, midnight, plot, priceIntervals, priceThresholds, runPrices, steps, thermalStats } from "../custom_components/unfr0zen/frontend/unfr0zen-history.js";

const start = Date.parse("2026-11-01T05:00:00Z") / 1000;
const row = (offset, temp, action, target = 20) => ({
  lu: start + offset, s: "heat", a: { current_temperature: temp, temperature: target, hvac_action: action },
});

test("burner statistics count observed starts, time-weight firing levels and average only complete burns", () => {
  const series = measurementIntervals({
    action: [
      { lu: -10, s: "on" }, { lu: 10, s: "off" }, { lu: 20, s: "on" }, { lu: 60, s: "off" },
      { lu: 65, s: "on" }, { lu: 70, s: "unavailable" }, { lu: 80, s: "on" }, { lu: 90, s: "off" }, { lu: 95, s: "on" },
    ],
    modulation: [{ lu: 10, s: "100" }, { lu: 30, s: "0" }, { lu: 60, s: "unavailable" }],
  }, 0, 100);
  assert.deepEqual(boilerStats(series), { recorded: 90, runtime: 70, starts: 3, cycles: 1, average: 40, modulation: 25 });
  assert.deepEqual(boilerStats(crop(series, 25, 62)), {
    recorded: 37, runtime: 35, starts: 0, cycles: 0, average: null, modulation: 500 / 35,
  });
  assert.equal(boilerStats(crop(series, 70, 80)), null);
  assert.equal(boilerStats(crop(series, 90, 95)).runtime, 0);
  assert.equal(boilerStats(crop(series, 90, 95)).modulation, null);
});

test("modulation has its own zero to 100 scale and breaks at invalid readings", () => {
  const series = measurementIntervals({
    temp: [{ lu: 0, s: "50" }],
    modulation: [{ lu: 0, s: "100" }, { lu: 1, s: "255" }, { lu: 2, s: "0" }, { lu: 3, s: "-1" }],
  }, 0, 4);
  const graph = plot(series, 0, 4);
  assert.deepEqual([graph.min, graph.max], [49, 51]);
  assert.equal(graph.modulation, "M0 0H250M500 100H750");
  assert.equal(boilerStats(series), null);
});

test("attribute changes are weighted by elapsed time, gaps and missing actions are excluded", () => {
  const series = intervals([
    row(-15, 19, "heating"), row(900, 20.5, "idle"), { lu: start + 3600, s: "unavailable" },
    row(5400, 20, undefined), row(7200, 22, "cooling"),
  ], start, start + 7200);
  const stats = analyse(series, "UTC", "°C");
  assert.equal(stats.average, (19 + 3 * 20.5 + 2 * 20) / 6);
  assert.equal(stats.heating, 900);
  assert.equal(stats.cooling, 0);
  assert.equal(stats.onTarget, 5 / 6);
  assert.equal(stats.days[0].hours[5].recorded, 3600);
  assert.equal(stats.days[0].hours[6].recorded, 0);
  assert.equal(series[0].start, start);
  assert.equal(series.at(-1).end, start + 7200);
});

test("fall-back hour counts both occurrences and splits intervals at local hour boundaries", () => {
  const series = intervals([row(0, 18, "preheating"), row(5400, 21, "cooling")], start, start + 7500);
  const { hours } = analyse(series, "America/New_York", "°C").days[0];
  assert.equal(hours[1].recorded, 7200);
  assert.equal(hours[1].heating, 5400);
  assert.equal(hours[1].cooling, 1800);
  assert.equal(hours[2].cooling, 300);
  const india = analyse(series, "Asia/Kolkata", "°C").days[0].hours;
  assert.equal(india[10].recorded, 1800);
  assert.equal(india[11].recorded, 3600);
});

test("target band, Fahrenheit tolerance and disabled HVAC", () => {
  const range = { lu: start, s: "heat_cool", a: { current_temperature: 74, target_temp_low: 68, target_temp_high: 74 } };
  const series = intervals([range, row(60, 68.9, "idle", 68), { ...row(120, 60, "off", 68), s: "off" }], start, start + 180);
  const stats = analyse(series, "UTC", "°F");
  assert.equal(stats.onTarget, 1);
  assert.equal(stats.average, (74 + 68.9 + 60) / 3);
  assert.equal(stats.heating, 0);
});

test("missing history never supplies zero readings or an invented leading sample", () => {
  const series = intervals([{ lu: start + 400, s: "unknown" }, row(600, null, undefined, null)], start, start + 800);
  const stats = analyse(series, "UTC", "°C");
  assert.equal(stats.average, null);
  assert.equal(stats.onTarget, null);
  assert.equal(stats.heating, null);
  assert.equal(plot(series, start, start + 800), null);
  assert.equal(plot([], start, start + 800), null);
});

test("the plot breaks at unavailable states and handles a constant temperature", () => {
  const series = intervals([row(0, 20), { lu: start + 120, s: "unknown" }, row(240, 20)], start, start + 600);
  const graph = plot(series, start, start + 600);
  assert.equal(graph.line.match(/M/g).length, 2);
  assert.doesNotMatch(graph.line, /NaN|Infinity/);
  assert.ok(graph.min < 20 && graph.max > 20);
});

test("a setpoint held too briefly to see keeps the one before it, until the chart zooms in on it", () => {
  // Off, then Heat·Cool for a second on the way back to Heat, as when the ring passes through the modes.
  const state = (offset, s, a) => ({ lu: start + offset, s, a: { current_temperature: 21, ...a } });
  const rows = [
    state(0, "heat", { temperature: 19.5 }), state(7200, "off", {}),
    state(7203, "heat_cool", { target_temp_low: 20, target_temp_high: 24 }), state(7204, "heat", { temperature: 19.5 }),
  ];
  const day = plot(intervals(rows, start, start + 86400), start, start + 86400);
  assert.match(day.target, /^M0 ([\d.]+)(H[\d.]+V\1)*H1000$/);
  assert.doesNotMatch(day.range, /V(?!0H)[\d.-]+H/);
  assert.equal(day.max, 22);
  const zoom = plot(intervals(rows, start + 7190, start + 7220), start + 7190, start + 7220);
  assert.match(zoom.target, /M433\.3 16\.7H466\.7/);
});

test("a setpoint change shows when it happened, whatever the readings between", () => {
  // A reading every five minutes on a week's chart, where a row is narrower than the brief limit.
  const rows = Array.from({ length: 288 }, (_, i) => row(i * 300, 20 + (i % 2) / 10, "idle", i < 144 ? 20 : 22));
  const week = plot(intervals(rows, start, start + 7 * 86400), start, start + 7 * 86400);
  assert.match(week.target, /^M0 75(H[\d.]+V75)*H71\.4V25H/);
});

test("the daily heatmap separates dates and records heating starts and comfort", () => {
  const series = intervals([row(0, 19, "idle"), row(3600, 21, "heating")], start, start + 7200);
  const stats = analyse(series, "America/Denver", "°C");
  assert.equal(stats.days.length, 2);
  assert.equal(stats.days[1].hours[23].below, 3600);
  assert.equal(stats.days[0].hours[0].above, 3600);
  assert.equal(stats.starts.heating, 1);
  assert.equal(stats.below, 0.5);
});

test("independent OpenTherm readings share a timeline without bridging missing flow samples", () => {
  const series = measurementIntervals({
    temp: [{ lu: 0, s: "45.5" }, { lu: 60, s: "unknown" }, { lu: 90, s: "48" }],
    returnTemp: [{ lu: 40, s: "37" }],
    low: [{ lu: 0, s: "50" }],
    action: [{ lu: 30, s: "on" }, { lu: 80, s: "off" }],
  }, 20, 100);
  assert.deepEqual(series[0], { temp: 45.5, low: 50, start: 20, end: 30 });
  assert.equal(series[3].temp, null);
  assert.equal(series[3].returnTemp, 37);
  const graph = plot(series, 20, 100);
  assert.equal(graph.line.match(/M/g).length, 2);
  assert.equal(graph.returnLine.match(/M/g).length, 1);
  assert.match(graph.heating, /^M125 98H.*H750$/);
  assert.ok(graph.min < 37 && graph.max > 50);
});

test("inclusive daily ranges use local calendar days across the daylight saving changes", () => {
  const tz = "America/New_York";
  const duration = (date) => midnight(date, tz, 1) - midnight(date, tz);
  assert.equal(duration("2026-11-01"), 25 * 3600);
  assert.equal(duration("2026-03-08"), 23 * 3600);
  assert.equal(midnight("2026-01-01", "Asia/Kolkata"), Date.parse("2025-12-31T18:30Z") / 1000);
});

test("tariffs are time weighted, preserve negative and flat rates, and exclude gaps", () => {
  const rows = measurementIntervals({ temp: [{ lu: -1, s: "-0.025" }, { lu: 10 }, { lu: 30, s: "0.125" }] }, 0, 60);
  const rates = steps(rows, 0, 60, true);
  assert.equal(rates.average, 0.0875);
  assert.match(rates.paths.unranked, /^M0 .*M500 /);
  assert.equal(steps([], 0, 10, true), null);
  const flat = steps([{ temp: 0, start: 0, end: 60 }], 0, 60, true);
  assert.ok(flat.max > flat.min);
  assert.match(flat.paths.unranked, /H1000/);
});

test("runtime price bands count only overlap with known prices and the selected action", () => {
  const rates = measurementIntervals({ temp: [
    { lu: 0, s: "0.12" }, { lu: 20, s: "0.2" }, { lu: 40, s: "unavailable" }, { lu: 60, s: "0.28" },
  ] }, 0, 80);
  const price = steps(rates.map((row, i) => ({ ...row, band: ["low", "normal", null, "high"][i] })), 0, 80, true);
  const series = [
    { start: 10, end: 35, action: "heating" }, { start: 35, end: 45, action: "idle" },
    { start: 45, end: 65, action: "heating" }, { start: 65, end: 80, action: "cooling" },
  ];
  assert.deepEqual(runPrices(series, price, "heating"), { low: 10, normal: 15, high: 5, total: 30 });
  assert.deepEqual(runPrices(series, price, "cooling"), { low: 0, normal: 0, high: 15, total: 15 });
  assert.equal(runPrices(series.slice(1, 2), price, "heating"), null);
  const flat = steps([{ start: 0, end: 80, temp: -0.2 }], 0, 80, true);
  assert.equal(runPrices(series, flat, "heating"), null);
});

test("off-target deviation weights the distance to the nearest setpoint over time", () => {
  const stats = analyse([
    { start: 0, end: 60, low: 19, high: 22, temp: 23 },
    { start: 60, end: 240, low: 19, high: 22, temp: 17 },
    { start: 240, end: 300, low: 19, high: 22, temp: 22.4 },
  ], "UTC", "°C");
  assert.equal(stats.deviation, 1.75);
});

test("fan history can overlap heating, and missing states count as neither on nor off", () => {
  const end = start + 7200;
  const series = intervals([row(0, 21, "heating")], start, end);
  const fan = measurementIntervals({ fan: [
    { lu: start, s: "unknown" }, { lu: start + 1800, s: "on" }, { lu: start + 4200, s: "off" },
  ] }, start, end);
  const stats = analyse(series, "UTC", "°C", fan);
  assert.equal(stats.heating, 7200);
  assert.equal(stats.days[0].hours[5].fan, 1800);
  assert.equal(stats.days[0].hours[6].fan, 600);
  assert.equal(fanRuns(fan, start, end).seconds, 2400);
  assert.equal(fanRuns([], start, end).seconds, null);
});

test("smart status uses sustained cycles without inventing rates in gaps", () => {
  const series = intervals([
    row(0, 18, "heating"), row(900, 18.5, "heating"), row(1800, 19, "idle"), row(2700, 19.25, "idle"),
    row(3600, 19, "idle"), { lu: start + 3900, s: "unavailable" }, row(4800, 22, "cooling"),
  ], start, start + 5400);
  const stats = thermalStats(series);
  assert.equal(stats.heating, 2);
  assert.equal(stats.idle, 0);
  assert.equal(stats.after, 0.25);
  assert.equal(stats.cooling, null);
  assert.equal(stats.measured, 4500);
  assert.equal(stats.samples, 6);
});

test("price thirds tolerate negative prices and identify recurring short tariff levels", () => {
  const hours = (count, price) => Array(count).fill(price);
  assert.deepEqual(priceThresholds([-10, -5, 0, 1, 2, 3, 8]), [0, 2]);
  assert.deepEqual(priceThresholds([0, 3, 6, 9, 12]), [4, 8]);
  assert.deepEqual(priceThresholds([...hours(21, 20), ...hours(3, 30)]), [25, 25]);
  assert.deepEqual(priceThresholds([...hours(18, 20), ...hours(3, 12), ...hours(3, 30)]), [16, 25]);
  assert.equal(priceThresholds([...hours(22, 20), 30, 30]), null);
  assert.equal(priceThresholds([...hours(18, 20), ...hours(6, 21)]), null);
  assert.equal(priceThresholds([1, 2]), null);
});

const HOUR = 3600;
const tariff = (prices) => prices.map((s, i) => ({ lu: i * HOUR, s: String(s) }));

test("flat, bill-to-date and insufficient historical prices stay visible without a price split", () => {
  for (const rates of [Array(24).fill(0.23), Array.from({ length: 168 }, (_, i) => 0.237 + Math.floor(i / 24) * 0.0005),
    [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]]) {
    const end = rates.length * HOUR;
    const history = priceIntervals(tariff(rates), 0, end, "UTC");
    const plot = steps(history, 0, end, true);
    assert.ok(plot.paths.unranked);
    assert.equal(runPrices([{ start: 0, end, action: "heating" }], plot, "heating"), null);
  }
});

test("a flat forecast gives its published hours a normal price level", () => {
  const raw_today = [0, 1, 2].map((i) => ({ start: i * HOUR, value: 0.25 }));
  const rows = priceIntervals([{ lu: 0, s: "0.25", a: { raw_today } }], 0, 4 * HOUR, "UTC");
  assert.deepEqual(rows.map((row) => row.band), ["normal", "normal", "normal", null]);
});

test("numeric tariffs use trailing hours and hold changes for 15 minutes before counting them", () => {
  const rows = tariff([...Array(12).fill(1), ...Array(6).fill(2), ...Array(6).fill(3), 1]);
  const start = 24 * HOUR, end = start + HOUR;
  const prices = priceIntervals(rows, start, end, "UTC");
  const running = [{ start, end, action: "heating" }];
  assert.deepEqual(runPrices(running, steps(prices, start, end, true), "heating"),
    { low: 2700, normal: 0, high: 900, total: 3600 });
  const zoom = crop(priceIntervals(rows, 0, end, "UTC"), start + 1800, end);
  assert.deepEqual(zoom, crop(prices, start + 1800, end));
  assert.equal(zoom[0].band, "low");
  const later = tariff([...Array(48).fill(100), ...Array(180).fill(1)]);
  assert.equal(priceIntervals(later, 227 * HOUR, 228 * HOUR, "UTC").at(-1).band, null);
});

test("price forecasts use weighted clock-hour prices, recorded attributes and no future readings", () => {
  const at = Date.parse("2026-12-12T00:00:00Z") / 1000;
  const raw_today = [
    { start: at * 1000, end: at + 900, value: -1 }, { start: at + 900, value: 3 },
    { start: at + HOUR, value: 3 }, { start: at + HOUR * 2, end: at + HOUR * 3, value: 6 },
  ];
  const forecast = [{ lu: at, s: "-1", a: { raw_today } }, { lu: at + 2.5 * HOUR, s: "unavailable" }];
  const prices = priceIntervals(forecast, at, at + 3 * HOUR, "UTC");
  assert.deepEqual(prices.map(({ band, temp }) => [band, temp]), [["low", 2], ["normal", 3], ["high", 6], [null, null]]);
  const action = [{start: at, end: at + 3 * HOUR, action: "cooling"}];
  assert.deepEqual(runPrices(action, { series: prices }, "cooling"), { low: 3600, normal: 3600, high: 1800, total: 9000 });
});

test("local forecasts follow HA's time zone across the spring clock change", () => {
  const at = Date.parse("2026-03-08T06:00:00Z") / 1000;
  const rates = [
    { valid_from: "2026-03-08T01:00:00", value_inc_vat: 0.5 },
    { valid_from: "2026-03-08T03:00:00", value_inc_vat: 0.2 },
    { valid_from: "2026-03-08T04:00:00", value_inc_vat: 0.1 },
  ];
  const prices = priceIntervals([{ lu: at, s: "0.5", a: { rates } }], at, at + 3 * HOUR, "America/New_York");
  assert.deepEqual(prices.map((r) => r.band), ["high", "normal", "low"]);
});
