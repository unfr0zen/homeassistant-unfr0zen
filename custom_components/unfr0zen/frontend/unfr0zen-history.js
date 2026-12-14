// Home Assistant's history/history_during_period response uses Unix seconds.
// Attribute-only updates change the reading, setpoint or action even in one mode.
export function intervals(rows, start, end) {
  const series = [];
  for (let i = 0; i < rows.length; i++) {
    const { lu, s, a } = rows[i];
    const from = Math.max(start, lu);
    const until = Math.min(end, rows[i + 1]?.lu ?? end);
    if (!(until > from)) continue;
    const attrs = !s || s === "unknown" || s === "unavailable" ? {} : a ?? {};
    const action = attrs.hvac_action;
    const target = s === "off" ? null : attrs.temperature ?? attrs.target_temp_low;
    series.push({
      start: from, end: until, sample: lu, mode: s,
      eco: attrs.preset_mode === "eco",
      humidity: Number.isFinite(attrs.current_humidity) ? attrs.current_humidity : null,
      temp: Number.isFinite(attrs.current_temperature) ? attrs.current_temperature : null,
      low: Number.isFinite(target) ? target : null,
      high: s !== "off" && Number.isFinite(attrs.target_temp_high) ? attrs.target_temp_high : null,
      action: action === "preheating" ? "heating" : action,
    });
  }
  return series;
}

// Temperature and burner measurements arrive independently. A missing stream stays unknown
// until its first sample, and an unavailable reading breaks only its own line.
export function measurementIntervals(readings, start, end) {
  const events = Object.entries(readings).flatMap(([key, rows]) =>
    rows.map(({ lu, s }) => ({ time: lu, key, value: s }))).sort((a, b) => a.time - b.time);
  const current = {};
  const series = [];
  for (let i = 0; i < events.length; i++) {
    const { time, key, value } = events[i];
    if (key === "fan") current.fan = value === "on" ? true : value === "off" ? false : null;
    else if (key === "action") current.action = value === "on" ? "heating" : value === "off" ? "idle" : null;
    else if (key === "modulation" && (+value < 0 || +value > 100)) current.modulation = null;
    else current[key] = value != null && value !== "" && Number.isFinite(+value) ? +value : null;
    const from = Math.max(time, start), until = Math.min(events[i + 1]?.time ?? end, end);
    if (until > from) series.push({ ...current, start: from, end: until });
  }
  return series;
}

// A burn crossing a gap or the edge of the chart contributes runtime, but has no known length.
export function boilerStats(series) {
  let recorded = 0, runtime = 0, starts = 0, cycles = 0, completed = 0;
  let weighted = 0, measured = 0, previous, ignition;
  for (const { start, end, action, modulation } of series) {
    const seconds = end - start;
    if (action === "heating") {
      if (previous === "idle") {
        ignition = start;
        starts++;
      }
      runtime += seconds;
      if (modulation != null) {
        weighted += modulation * seconds;
        measured += seconds;
      }
    } else {
      if (action === "idle" && ignition != null) {
        completed += start - ignition;
        cycles++;
      }
      ignition = null;
    }
    if (action === "heating" || action === "idle") recorded += seconds;
    previous = action;
  }
  return recorded ? { recorded, runtime, starts, cycles, average: cycles ? completed / cycles : null,
    modulation: measured ? weighted / measured : null } : null;
}

// The calendar uses Home Assistant's time zone, independent of the browser.
// Find the first instant on the requested day, including offset changes at midnight.
export function dateKey(seconds, timeZone) {
  return new Intl.DateTimeFormat("sv-SE", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(seconds * 1000);
}

export function midnight(date, timeZone, offset = 0) {
  const utc = Date.parse(date + "T00:00:00Z") / 1000 + offset * 86400;
  const day = new Date(utc * 1000).toISOString().slice(0, 10);
  let low = utc - 86400, high = utc + 86400;
  const fmt = new Intl.DateTimeFormat("sv-SE", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" });
  while (high - low > 1) {
    const middle = Math.floor((low + high) / 2);
    if (fmt.format(middle * 1000) < day) low = middle;
    else high = middle;
  }
  return high;
}

// Flat forecast slots are normal.
const HOUR = 3600;
export const PRICE_LOOKBACK = 7 * 24 * HOUR + HOUR; // Include the preceding level for the 15-minute hold.

export function priceThresholds(prices) {
  if (prices.length < 3) return null;
  const sorted = [...prices].sort((a, b) => a - b);
  const quantile = (q) => {
    const at = q * (sorted.length - 1), i = Math.floor(at);
    return sorted[i] + (sorted[Math.ceil(at)] - sorted[i]) * (at - i);
  };
  const low = quantile(1 / 3), high = quantile(2 / 3), middle = quantile(0.5);
  const gap = Math.abs(middle) * 0.1;
  if (high > low && high - low >= gap) return [low, high];

  // Short peak/off-peak periods can put both thirds on the same regular rate.
  if (!gap) return null;
  const groups = [], tolerance = Math.abs(middle) * 1e-6;
  for (const price of sorted) {
    if (!groups.length || price - groups.at(-1).first > tolerance) groups.push({ first: price, total: 0, count: 0 });
    const group = groups.at(-1);
    group.total += price;
    group.count++;
  }
  const minimum = Math.max(3, prices.length / 8);
  const levels = groups.filter((g) => g.count >= minimum);
  if (levels.length < 2 || levels.length > 3 || levels[0] !== groups[0] || levels.at(-1) !== groups.at(-1)) return null;
  const mean = (g) => g.total / g.count;
  const main = levels.find((g) => Math.abs(mean(g) - middle) <= tolerance);
  if (!main || main.count < prices.length / 3) return null;
  const edges = [levels[0], levels.at(-1)].filter((g) => Math.abs(mean(g) - mean(main)) >= gap);
  if (!edges.length || edges.reduce((n, g) => n + g.count, main.count) < 0.75 * prices.length) return null;
  return [edges[0], edges.at(-1)].map((g) => (mean(g) + mean(main)) / 2);
}

const forecastKeys = ["raw_today", "raw_tomorrow", "data", "prices", "prices_today", "prices_tomorrow", "forecast", "rates"];

// Unzoned tariff times belong to Home Assistant, even when the browser is elsewhere.
function forecastTime(timeZone) {
  const cache = new Map();
  let zone;
  return (value) => {
    if (Number.isFinite(value)) return value > 1e11 ? value / 1000 : value;
    if (typeof value !== "string") return null;
    if (cache.has(value)) return cache.get(value);
    const iso = value.replace(" ", "T");
    let time = Date.parse(iso);
    if (Number.isFinite(time) && /^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d+)?)?$/.test(iso)) {
      zone ??= new Intl.DateTimeFormat("en", { timeZone, timeZoneName: "longOffset" });
      time = Date.parse(iso + "Z");
      // The UTC offset can change between the initial estimate and the local hour.
      for (let i = 0; i < 2; i++) {
        const offset = zone.formatToParts(time).find((p) => p.type === "timeZoneName").value.slice(3);
        time = Date.parse(iso + (offset || "Z"));
      }
    }
    const seconds = Number.isFinite(time) ? time / 1000 : null;
    cache.set(value, seconds);
    return seconds;
  };
}

function priceNumber(value) {
  return (typeof value === "number" || typeof value === "string" && value.trim()) && Number.isFinite(+value) ? +value : null;
}

// Use the forecast available at each recorded update, never today's forecast for a past day.
function priceForecast(attrs, timestamp) {
  const slots = new Map();
  for (const key of forecastKeys) {
    if (!Array.isArray(attrs?.[key])) continue;
    for (const item of attrs[key]) {
      if (!item || typeof item !== "object") continue;
      const from = timestamp(item.start ?? item.start_time ?? item.startsAt ?? item.from ?? item.time ?? item.hour ?? item.valid_from);
      const rate = priceNumber(item.value ?? item.price ?? item.price_per_kwh ?? item.value_inc_vat ?? item.total ?? item.marketprice);
      if (from == null || rate == null) continue;
      const to = timestamp(item.end ?? item.end_time ?? item.till ?? item.to ?? item.valid_to);
      slots.set(from, { rate, to });
    }
  }
  if (!slots.size) return null;
  const starts = [...slots.keys()].sort((a, b) => a - b);
  const gaps = starts.slice(1).map((t, i) => t - starts[i]).sort((a, b) => a - b);
  const duration = gaps[Math.floor(gaps.length / 2)] ?? HOUR;
  const hours = new Map();
  for (const [i, from] of starts.entries()) {
    const { rate, to } = slots.get(from);
    const end = to > from ? to : starts[i + 1] ?? from + duration;
    if (end - from > 31 * 86400 || !Number.isFinite(new Date(from * 1000).getTime())) continue;
    for (let t = from; t < end;) {
      const hour = Math.floor(t / HOUR) * HOUR;
      const next = Math.min(hour + HOUR, end);
      const part = hours.get(hour) ?? { sum: 0, seconds: 0 };
      part.sum += (next - t) * rate;
      part.seconds += next - t;
      hours.set(hour, part);
      t = next;
    }
  }
  const rates = new Map([...hours].map(([h, v]) => [h, v.sum / v.seconds]));
  return { rates, thresholds: priceThresholds([...rates.values()]) };
}

function band(rate, thresholds) {
  if (!thresholds) return "normal";
  return rate <= thresholds[0] ? "low" : rate >= thresholds[1] ? "high" : "normal";
}

// Replay each tariff once before cropping. Rank only against observations available at that time.
export function priceIntervals(rows, start, end, timeZone) {
  const result = [], hours = new Map();
  const timestamp = forecastTime(timeZone);
  let held = null, pending, since;
  function add(from, until, temp, band) {
    if (until > start) result.push({ start: Math.max(start, from), end: until, temp, band });
  }
  for (const [i, row] of rows.entries()) {
    const from = Math.max(start - PRICE_LOOKBACK, row.lu);
    const until = Math.min(end, rows[i + 1]?.lu ?? end);
    if (from >= until) continue;
    const rate = priceNumber(row.s);
    const forecast = row.s === "unavailable" || row.s === "unknown" ? null : priceForecast(row.a, timestamp);
    for (let t = from; t < until;) {
      const hour = Math.floor(t / HOUR) * HOUR, next = Math.min(until, hour + HOUR);
      const slot = forecast?.rates.get(hour);
      if (forecast || rate == null) {
        held = pending = null;
        add(t, next, slot ?? rate, slot == null ? null : band(slot, forecast.thresholds));
      } else {
        for (const key of hours.keys()) {
          if (key > hour - 7 * 86400) break;
          hours.delete(key);
        }
        const sample = hours.get(hour) ?? { mean: rate, seconds: 0 };
        hours.set(hour, sample);
        const limits = hours.size >= 12 ? priceThresholds([...hours.values()].map((h) => h.mean)) : null;
        const level = limits && band(rate, limits);
        // A change in a non-forecast source has to persist for 15 minutes.
        if (held == null || level === held) {
          held = level;
          pending = undefined;
        } else {
          if (level !== pending) {
            since = t;
            pending = level;
          }
          if (since + 900 < next) {
            if (since + 900 > t) add(t, since + 900, rate, held);
            t = Math.max(t, since + 900);
            held = level;
            pending = undefined;
          }
        }
        add(t, next, rate, held);
        const seconds = next - Math.max(from, hour);
        sample.seconds += seconds;
        sample.mean += (rate - sample.mean) * seconds / sample.seconds;
      }
      t = next;
    }
  }
  return result;
}

// Recorder reports price and HVAC changes independently. Count only their shared time.
export function runPrices(series, price, action) {
  const totals = { low: 0, normal: 0, high: 0, total: 0 };
  let index = 0;
  for (const row of series) {
    if (row.action !== action) continue;
    while (index < price.series.length && price.series[index].end <= row.start) index++;
    for (let i = index; i < price.series.length && price.series[i].start < row.end; i++) {
      const { start, end, band } = price.series[i];
      if (!band) continue;
      const seconds = Math.min(end, row.end) - Math.max(start, row.start);
      totals[band] += seconds;
      totals.total += seconds;
    }
  }
  return totals.total ? totals : null;
}

// Step lines hold the last tariff or outdoor reading until the next report.
export function steps(series, start, end, price) {
  let min = Infinity, max = -Infinity, sum = 0, duration = 0;
  for (const { temp, start, end } of series) {
    if (temp == null) continue;
    min = Math.min(min, temp);
    max = Math.max(max, temp);
    sum += temp * (end - start);
    duration += end - start;
  }
  if (!duration) return null;
  const average = sum / duration;
  const margin = Math.max((max - min) / 8, price ? Math.abs(average) / 100 || 0.01 : 0.5);
  min -= margin;
  max += margin;
  const x = (v) => Math.round(10000 * (v - start) / (end - start)) / 10;
  const y = (v) => Math.round(1000 * (max - v) / (max - min)) / 10;
  const paths = { high: "", low: "", normal: "", unranked: "" };
  let previous = null;
  for (const row of series) {
    if (row.temp == null) {
      previous = null;
      continue;
    }
    const tone = price ? row.band ?? "unranked" : "normal";
    paths[tone] += `M${x(row.start)} ${y(previous ?? row.temp)}V${y(row.temp)}H${x(row.end)}`;
    previous = row.temp;
  }
  return { series, min, max, average, paths };
}

export function crop(series, start, end) {
  return series.filter((row) => row.end > start && row.start < end)
    .map((row) => ({ ...row, start: Math.max(row.start, start), end: Math.min(row.end, end) }));
}

export function analyse(series, timeZone, unit, fanSeries = []) {
  const clock = new Intl.DateTimeFormat("en-GB", { timeZone, day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const bucket = () => ({ recorded: 0, heating: 0, cooling: 0, targeted: 0, below: 0, above: 0 });
  const total = bucket();
  const days = new Map();
  const starts = { heating: 0, cooling: 0 };
  let temperature = 0, measured = 0, deviation = 0, previous;
  const tolerance = unit === "°F" ? 0.9 : 0.5;
  for (const { start, end, temp, low, high, action, fan } of [...series, ...fanSeries]) {
    if (temp != null) {
      temperature += temp * (end - start);
      measured += end - start;
      if (low != null) {
        const distance = Math.max(low - temp, temp - (high ?? low));
        if (distance > tolerance) deviation += distance * (end - start);
      }
    }
    const known = action && !["unknown", "unavailable"].includes(action);
    const running = action === "heating" || action === "cooling";
    if (running && previous && previous !== action) starts[action]++;
    previous = known ? action : null;
    // Split at local hour boundaries, merging both occurrences of a repeated hour.
    for (let cursor = start; cursor < end;) {
      const parts = Object.fromEntries(clock.formatToParts(cursor * 1000).map(({ type, value }) => [type, value]));
      const date = [parts.year, parts.month, parts.day].join("-");
      const hour = Number(parts.hour), minute = Number(parts.minute);
      const next = Math.min(end, Math.floor(cursor / 60) * 60 + (60 - minute) * 60);
      if (fan !== undefined) {
        const slot = days.get(date)?.hours[hour];
        if (slot && fan != null) slot.fan = (slot.fan ?? 0) + (fan ? next - cursor : 0);
        cursor = next;
        continue;
      }
      if (!days.has(date)) days.set(date, { start: cursor, hours: Array.from({ length: 24 }, bucket), total: bucket() });
      const day = days.get(date);
      day.end = next;
      const elapsed = next - cursor;
      for (const b of [total, day.total, day.hours[hour]]) {
        if (known) b.recorded += elapsed;
        if (running) b[action] += elapsed;
        if (temp != null && low != null) {
          b.targeted += elapsed;
          if (temp < low - tolerance) b.below += elapsed;
          if (temp > (high ?? low) + tolerance) b.above += elapsed;
        }
      }
      cursor = next;
    }
  }
  return {
    average: measured ? temperature / measured : null,
    deviation: total.below + total.above ? deviation / (total.below + total.above) : null,
    onTarget: coverage(total),
    below: total.targeted ? total.below / total.targeted : null,
    above: total.targeted ? total.above / total.targeted : null,
    heating: total.recorded ? total.heating : null,
    cooling: total.recorded ? total.cooling : null,
    starts, days: [...days.values()].reverse(),
  };
}

export function coverage(bucket) {
  return bucket.targeted ? (bucket.targeted - bucket.below - bucket.above) / bucket.targeted : null;
}

// Paths share a 1000 × 100 viewBox. Keep gaps in the trace when the device goes offline.
// A setpoint held for under 0.2% of the chart, such as a mode the ring passes through, would draw
// its band and target as a spike at one instant: it shows the setpoint before it instead.
function steady(series, start, end) {
  const brief = (end - start) / 500;
  const same = (a, b) => a.low === b.low && a.high === b.high && a.mode === b.mode;
  const rows = series.slice();
  let held = null;
  for (let i = 0; i < rows.length;) {
    let j = i;
    while (j + 1 < rows.length && same(rows[j + 1], rows[i])) j++;
    if (held && rows[j].end - rows[i].start < brief) {
      for (let k = i; k <= j; k++) rows[k] = { ...rows[k], low: held.low, high: held.high, mode: held.mode };
    } else held = rows[i];
    i = j + 1;
  }
  return rows;
}

export function plot(series, start, end) {
  series = steady(series, start, end);
  let min = Infinity, max = -Infinity, dry = 100, damp = 0;
  for (const { temp, returnTemp, low, high, humidity } of series) {
    if (humidity != null) {
      dry = Math.min(dry, humidity);
      damp = Math.max(damp, humidity);
    }
    for (const value of [temp, returnTemp, low, high]) {
      if (value == null) continue;
      min = Math.min(min, value);
      max = Math.max(max, value);
    }
  }
  if (!Number.isFinite(min)) return null;
  min = Math.floor(min - 0.25);
  max = Math.ceil(max + 0.25);
  const x = (time) => Math.round(10000 * (time - start) / (end - start)) / 10;
  const y = (value) => Math.round(1000 * (max - value) / (max - min)) / 10;
  dry = Math.floor((dry - 1) / 5) * 5;
  damp = Math.ceil((damp + 1) / 5) * 5;
  const paths = { range: "", eco: "", humidity: "", modulation: "", temp: "", returnTemp: "", low: "", high: "", fill: "", heating: "", cooling: "" };
  for (let i = 0; i < series.length; i++) {
    const row = series[i];
    const left = x(row.start), right = x(row.end);
    for (const key of ["temp", "returnTemp", "low", "high", "humidity", "modulation"]) {
      if (row[key] == null) continue;
      const first = series[i - 1]?.[key] == null;
      const last = series[i + 1]?.[key] == null;
      const height = key === "modulation" ? 100 - row[key]
        : key === "humidity" ? Math.round(1000 * (damp - row[key]) / (damp - dry)) / 10 : y(row[key]);
      const part = (first ? `M${left} ${height}`
        : key === "low" || key === "high" || key === "modulation" ? `H${left}V${height}` : `L${left} ${height}`) + (last ? `H${right}` : "");
      paths[key] += part;
      if (key === "temp") paths.fill += (first ? `M${left} 100L${part.slice(1)}` : part) + (last ? "V100Z" : "");
    }
    if (row.low != null && (row.high != null || row.mode === "heat" || row.mode === "cool")) {
      const edge = row.high != null ? y(row.high) : row.mode === "cool" ? 100 : 0;
      paths.range += `M${left} ${y(row.low)}V${edge}H${right}V${y(row.low)}Z`;
    }
    if (row.eco) paths.eco += `M${left} 2H${right}`;
    if (row.action === "heating" || row.action === "cooling") paths[row.action] += `M${left} 98H${right}`;
  }
  return { min, max, dry, damp, range: paths.range, eco: paths.eco, humidity: paths.humidity, line: paths.temp, returnLine: paths.returnTemp, target: paths.low + paths.high, fill: paths.fill,
    heating: paths.heating, cooling: paths.cooling, modulation: paths.modulation };
}

// Use one slope per sustained operating cycle. Ignore short cycles and long
// gaps between reports. A clipped interval boundary is not a new measurement.
export function thermalStats(series) {
  const rates = { heating: [], cooling: [], idle: [], after: [] };
  let run, samples = 0, measured = 0;
  const finish = () => {
    if (!run || run.last - run.first < 600) return;
    rates[run.action].push((run.endTemp - run.temp) * 3600 / (run.last - run.first));
    if (run.after && run.last - run.first >= 1800) rates.after.push(run.peak - run.temp);
  };
  for (const row of series) {
    const action = row.action === "off" ? "idle" : row.action;
    const valid = row.temp != null && ["heating", "cooling", "idle"].includes(action);
    if (valid) measured += row.end - row.start;
    if (row.temp != null && row.sample >= row.start) samples++;
    if (!valid || row.start - run?.last > 3600) {
      finish();
      run = null;
    }
    if (!valid || row.sample < row.start) continue;
    if (run) {
      run.endTemp = row.temp;
      run.last = row.start;
      if (row.start - run.first <= 1800) run.peak = Math.max(run.peak, row.temp);
    }
    if (run?.action !== action) {
      finish();
      const after = run?.action === "heating" && action === "idle";
      run = { action, first: row.start, last: row.start, temp: row.temp, endTemp: row.temp, peak: row.temp, after };
    }
  }
  finish();
  const median = (values) => {
    if (!values.length) return null;
    values.sort((a, b) => a - b);
    const mid = Math.floor(values.length / 2);
    return (values[mid] + values[Math.floor((values.length - 1) / 2)]) / 2;
  };
  return { measured, samples, heating: median(rates.heating), cooling: median(rates.cooling),
    idle: median(rates.idle), after: median(rates.after) };
}

export function fanRuns(series, start, end) {
  const x = (time) => Math.round((time - start) / (end - start) * 10000) / 10;
  let on = "", off = "", seconds = 0, starts = 0, previous;
  for (const row of series) {
    if (previous === false && row.fan) starts++;
    previous = row.fan;
    const bar = `M${x(row.start)} 50H${x(row.end)}`;
    if (row.fan === true) {
      seconds += row.end - row.start;
      on += bar;
    } else if (row.fan === false) off += bar;
  }
  return { series, on, off, starts, seconds: on || off ? seconds : null };
}
