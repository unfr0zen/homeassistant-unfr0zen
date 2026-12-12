// The Nest stores Celsius setpoints and local wall times, repeated every week.
export const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const DAY = 1440;
const WEEK = 7 * DAY;

export function localTime(timeZone, date = new Date()) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone, weekday: "short", hourCycle: "h23", hour: "2-digit", minute: "2-digit",
  }).formatToParts(date);
  const part = (key) => parts.find((p) => p.type === key).value;
  return { day: DAYS.indexOf(part("weekday").toLowerCase()), minute: Number(part("hour")) * 60 + Number(part("minute")) };
}

export function minutes(time) {
  const [h, m] = time.split(":").map(Number);
  return h * 60 + m;
}

export function hhmm(value) {
  const minute = ((value % DAY) + DAY) % DAY;
  return [Math.floor(minute / 60), minute % 60].map((x) => String(x).padStart(2, "0")).join(":");
}

// Retain the originating row so a segment continued from yesterday edits its real start.
export function timeline(week, water, mode) {
  const changes = DAYS.flatMap((name, day) => (week?.[name] ?? []).map((row, index) => {
    const start = day * DAY + minutes(water ? row.on : row.time);
    const duration = water ? (minutes(row.off) - minutes(row.on) + DAY) % DAY : 0;
    return { row, day, index, start, duration };
  })).sort((a, b) => a.start - b.start);
  const levels = changes.map(({ row }) => row.temp ?? row.low);
  const min = Math.min(...levels), max = Math.max(...levels);
  const days = DAYS.map(() => []);
  changes.forEach((event, i) => {
    const end = water ? event.start + event.duration : changes[i + 1]?.start ?? changes[0].start + WEEK;
    const strength = mode === "cool" ? max - event.row.temp : event.row.temp - min;
    const level = water || min === max || mode === "range" ? 1 : strength / (max - min);
    for (let d = event.day; d * DAY < end; d++) {
      days[d % 7].push({ ...event, level, carry: d !== event.day,
        start: Math.max(0, event.start - d * DAY), end: Math.min(DAY, end - d * DAY) });
    }
  });
  for (const day of days) day.sort((a, b) => a.start - b.start);
  return { days, changes };
}

export function nextChange(changes, now, current) {
  const at = now.day * DAY + now.minute;
  const different = ({ row }) => !current || row.temp !== current.temp || row.low !== current.low || row.high !== current.high;
  return changes.find((change) => change.start > at && different(change)) ?? changes.find(different);
}

// A temperature block ends at the next setpoint. Moving it changes both
// boundaries, which may belong to different days. Hot water has its own end.
export function drag(week, water, block, edge, delta) {
  const { changes } = timeline(week, water);
  const i = changes.findIndex((c) => c.day === block.day && c.index === block.index);
  const event = changes[i];
  const n = changes.length;
  const at = (index) => changes[(index + n) % n].start + Math.floor(index / n) * WEEK;
  const start = event.start, end = water ? start + event.duration : at(i + 1);
  const left = edge !== "end", right = edge !== "start";
  const before = at(i - 1) + (water ? changes[(i + n - 1) % n].duration : 15);
  const after = water ? at(i + 1) : at(i + 2) - 15;
  const min = left ? Math.max(before, water && !right ? end - DAY + 15 : -Infinity) - start : start + 15 - end;
  const max = right ? Math.min(after, water && !left ? start + DAY - 15 : Infinity) - end : end - 15 - start;
  const shift = Math.min(Math.max(0, max), Math.max(Math.min(0, min), Math.round(delta / 15) * 15));
  const from = start + (left ? shift : 0);
  const to = end + (right ? shift : 0);
  const result = { ...week };
  const remove = (c) => {
    const key = DAYS[c.day];
    result[key] = result[key].filter((r) => r !== c.row);
  };
  const add = (time, row) => {
    const key = DAYS[(Math.floor(time / DAY) % 7 + 7) % 7];
    result[key] = [...(result[key] ?? []), row].sort((a, b) => (a.time ?? a.on).localeCompare(b.time ?? b.on));
  };
  if (shift && water) {
    remove(event);
    add(from, { on: hhmm(from), off: hhmm(to) });
  } else if (shift) {
    if (left) remove(event);
    const next = changes[(i + 1) % n];
    if (right && n > 1) remove(next);
    if (left) add(from, { ...event.row, time: hhmm(from) });
    if (right && n > 1) add(to, { ...next.row, time: hhmm(to) });
  }
  return { week: result, from, to };
}

// The service and the calendar use the same day keys. Never submit untouched days.
export function edits(week, day, rows, copies) {
  const sorted = [...rows].sort((a, b) => (a.on ?? a.time).localeCompare(b.on ?? b.time));
  return Object.fromEntries([day, ...copies].map((i) => DAYS[i])
    .filter((name) => JSON.stringify(week[name] ?? []) !== JSON.stringify(sorted)).map((name) => [name, sorted]));
}
