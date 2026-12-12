import assert from "node:assert/strict";
import test from "node:test";
import { drag, edits, localTime, nextChange, timeline } from "../custom_components/unfr0zen/frontend/unfr0zen-week.js";

test("a sparse range week carries its last target across midnight and the week boundary", () => {
  const mon = { time: "06:00", low: 19, high: 24 };
  const sun = { time: "22:00", low: 17, high: 26 };
  const { days, changes } = timeline({ mon: [mon], sun: [sun] }, false, "range");
  assert.deepEqual(days[0].map((b) => [b.start, b.end, b.row]), [[0, 360, sun], [360, 1440, mon]]);
  assert.equal(days[0][0].carry, true);
  assert.equal(days[2][0].level, 1);
  assert.equal(nextChange(changes, { day: 6, minute: 1400 }, sun).row, mon);
  assert.equal(nextChange(changes, { day: 2, minute: 0 }, mon).row, sun);
});

test("cooling gives the colder setpoint the stronger colour", () => {
  const { days } = timeline({ mon: [{ time: "00:00", temp: 25 }, { time: "09:00", temp: 22 }] }, false, "cool");
  assert.deepEqual(days[0].map((b) => b.level), [0, 1]);
});

test("overnight hot water moves through the week boundary and is resizable on either day", () => {
  const week = { sun: [{ on: "23:15", off: "01:00" }] };
  const { days } = timeline(week, true);
  assert.deepEqual(days[0].map((b) => [b.start, b.end]), [[0, 60]]);
  assert.equal(days[6][0].duration, 105);
  assert.deepEqual(drag(week, true, days[0][0], "end", 29).week.sun, [{ on: "23:15", off: "01:30" }]);
  assert.deepEqual(drag(week, true, days[6][0], "start", -28).week.sun, [{ on: "22:45", off: "01:00" }]);
  assert.deepEqual(drag(week, true, days[6][0], "move", 60).week, { sun: [], mon: [{ on: "00:15", off: "02:00" }] });
  assert.deepEqual(week.sun, [{ on: "23:15", off: "01:00" }]);
});

test("a setpoint drag moves both times, edge drags move only one, and neighbours cannot be crossed", () => {
  const week = { mon: [
    { time: "05:00", temp: 16 }, { time: "06:30", temp: 21 }, { time: "08:30", temp: 18 }, { time: "10:00", temp: 19 },
  ] };
  const block = timeline(week, false).days[0].find((b) => b.start === 390);
  const times = (edge, shift) => drag(week, false, block, edge, shift).week.mon.map((r) => r.time);
  assert.deepEqual(times("move", 32), ["05:00", "07:00", "09:00", "10:00"]);
  assert.deepEqual(times("start", -240), ["05:00", "05:15", "08:30", "10:00"]);
  assert.deepEqual(times("end", 240), ["05:00", "06:30", "09:45", "10:00"]);
  assert.deepEqual(times("move", -240), ["05:00", "05:15", "07:15", "10:00"]);
});

test("a range spanning two days updates both boundaries and preserves its temperatures", () => {
  const week = { mon: [{ time: "20:00", low: 18, high: 24 }], tue: [{ time: "06:00", low: 19, high: 22 }] };
  const block = timeline(week, false, "range").days[1][0];
  const result = drag(week, false, block, "move", -30);
  assert.deepEqual(result.week.mon, [{ time: "19:30", low: 18, high: 24 }]);
  assert.deepEqual(result.week.tue, [{ time: "05:30", low: 19, high: 22 }]);
});

test("copies sort the day and submit only changed destinations, including empty days", () => {
  const am = { time: "06:00", temp: 20 };
  const pm = { time: "20:00", temp: 16 };
  const week = { mon: [am, pm], tue: [am] };
  assert.deepEqual(edits(week, 0, [pm, am], [1, 3]), { tue: [am, pm], thu: [am, pm] });
  assert.deepEqual(edits(week, 0, [], [1, 3]), { mon: [], tue: [] });
});

test("the schedule marker follows Home Assistant local time across a date change", () => {
  assert.deepEqual(localTime("America/New_York", new Date("2026-11-23T03:00:00Z")), { day: 6, minute: 1320 });
});
