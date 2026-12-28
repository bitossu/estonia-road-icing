// The website. It only shows what the database has already worked out: no rule is repeated here.
// Data files are described in export_site.py. Conditions are the numbers 0 to 5, in this order:
const CONDITIONS = [
  { css: "likely", name: "Icing conditions likely", why: "Rain or snow in the last 3 hours and a road that is probably frozen." },
  { css: "possible", name: "Icing conditions possible", why: "Rain or snow in the last 3 hours and a road close to 0\u00a0°C." },
  { css: "ice", name: "Old ice or snow possible", why: "Road probably below 0\u00a0°C, and rain or snow fell in the last 24 hours." },
  { css: "cold", name: "Cold and dry", why: "Road probably below 0\u00a0°C, but nothing fell for a day. Frost is possible." },
  { css: "none", name: "No sign of icing", why: "Road probably above 0\u00a0°C." },
  { css: "nodata", name: "No data", why: "No working rain gauge within 30 km." },
];
const EXAMPLE = "december-2026";    // the folder of an icy month that stays on the site. The folder "data" has the last 31 days
const HOUR = 3600e3;
const $ = (id) => document.getElementById(id);
const km = (value) => Math.round(value).toLocaleString("en-GB") + " km";
const local = (options) => new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Tallinn", ...options });
const longTime = local({ weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
const shortTime = local({ day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const dayMonth = local({ day: "numeric", month: "short" });
const isoDay = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Tallinn" });    // Swedish dates look like 2026-12-08

let folder, version = "";           // the folder of the period on the page, and its newest hour
let hours, cells, stations, roads, map;    // filled by start()
let current = -1;                   // the chosen hour, as a position in hours
let day = null;                     // everything about the chosen hour, or undefined if it did not load
let picked = null;                  // the road or station that the visitor points at
let playing = null;
const days = new Map();             // day files that are already loaded

// LOADING

async function load(path, progress) {
  const answer = await fetch(`${folder}/${path}${version}`);
  if (!answer.ok) throw new Error(`${path} did not load (${answer.status})`);
  if (!progress || !answer.body) return answer.json();
  const parts = [], reader = answer.body.getReader();
  let bytes = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return JSON.parse(await new Blob(parts).text());
    parts.push(value);
    progress(bytes += value.length);
  }
}

async function openPeriod(name) {
  folder = name;
  const records = await load("hours.json");
  version = "?" + records.at(-1)[0];    // new files come every hour, and the browser must not mix them with older ones
  hours = records.map(([time, ...road]) => ({ time: new Date(time), road }));
}

async function start() {
  try {
    // A link can ask for a period with ?now or ?december-2026. Without that the last 31 days open, unless they had no ice.
    const asked = (name) => new URLSearchParams(location.search).has(name);
    if (!asked(EXAMPLE)) await openPeriod("data").catch(() => {});
    const noIce = hours && !hours[worstHour()].road[0];
    if (!hours || (noIce && !asked("now"))) await openPeriod(EXAMPLE);
    const last = hours.length - 1, [likely, possible] = hours[last].road;
    $("period-" + folder).setAttribute("aria-current", "true");
    $("note").textContent = folder === "data" ? `The newest hour is ${shortTime.format(hours[last].time)}.`
      : asked(EXAMPLE) ? "" : `The last 31 days ${noIce ? "had no icing conditions" : "did not load"}, so this is an example month.`;
    $("hour").max = offset(last);
    // Open at the present hour if something is going on. Otherwise show the worst hour of the period.
    showHour(folder === "data" && (asked("now") || (isNow(hours[last]) && likely + possible > 0)) ? last : worstHour());
    const rule = load("rule.json").then(drawTemperatures);
    new ResizeObserver(drawTimeline).observe($("timeline"));
    let counties, towns;
    [counties, towns, stations, cells, roads] = await Promise.all([...["counties", "towns", "stations", "cells"].map((name) => load(name + ".json")),
      load("roads.json", (bytes) => { $("loading").textContent = `Loading the roads: ${(bytes / 1e6).toFixed(1)} MB`; })]);
    drawMap(counties, towns);
    showCounties();
    await rule;
  } catch (problem) {
    $("loading").textContent = `Something did not load: ${problem.message}. Reload the page to try again.`;
  }
}

// CHOOSING AN HOUR

const isNow = (hour) => Date.now() - hour.time < 4 * HOUR;    // the updates can be late, and GitHub sometimes leaves one out
const isUnknown = ({ road }) => road[5] > road[2] + road[3] + road[4];    // most roads have no data, so do not say that all is well
const worstHour = () => hours.reduce((best, hour, i) => (hour.road[0] > hours[best].road[0] ? i : best), 0);
const offset = (i) => (hours[i].time - hours[0].time) / HOUR;    // hours since the first one, because some can be missing
const nearest = (wanted) => hours.reduce((best, _, i) => (Math.abs(offset(i) - wanted) < Math.abs(offset(best) - wanted) ? i : best), 0);

async function showHour(i) {
  i = Math.max(0, Math.min(hours.length - 1, i));
  if (i === current) return;
  current = i;
  const { time, road } = hours[i], now = isNow(hours[i]), verb = now ? "are" : "were", place = "of Estonia’s main roads";
  $("headline").textContent = road[0] ? `Icing conditions ${verb} likely on ${km(road[0])} ${place}`
    : road[1] ? `Icing conditions ${verb} possible on ${km(road[1])} ${place}`
    : isUnknown(hours[i]) ? "Too little weather data for this hour"
    : road[2] ? `Old ice or snow ${now ? "is" : "was"} possible on ${km(road[2])} ${place}`
    : "No new rain or snow on frozen main roads";
  $("moment").textContent = longTime.format(time) + (road[0] && i === worstHour() ? `, the worst of ${hours.length} hours` : "");
  $("hour").value = offset(i);
  $("hour").setAttribute("aria-valuetext", longTime.format(time));
  $("back").disabled = i === 0;
  $("forward").disabled = i === hours.length - 1;
  CONDITIONS.forEach((condition, c) => { $("km-" + condition.css).textContent = km(road[c]); });
  moveMarker();

  const records = await openDay(time).catch(() => []);
  if (i !== current) return;    // the visitor has already moved on
  const record = records.find(([text]) => +new Date(text) === +time);
  day = record && { conditions: record[1], air: record[2], chance: record[3], stationAir: record[4], stationRain: record[5], stationFreezing: record[6] };
  colourRoads();
  showCounties();
  showPicked();
  if (hours[i + 6]) openDay(hours[i + 6].time);    // fetch the next day early, so that playing does not stop at midnight
}

function openDay(time) {
  const name = isoDay.format(time);
  if (!days.has(name)) {
    const file = load(`days/${name}.json`);
    file.catch(() => days.delete(name));    // so that the next visit to this day tries again
    days.set(name, file);
  }
  return days.get(name);
}

function play() {
  if (playing) { clearInterval(playing); playing = null; $("play").textContent = "Play"; return; }
  if (current === hours.length - 1) showHour(0);
  $("play").textContent = "Stop";
  playing = setInterval(() => { current < hours.length - 1 ? showHour(current + 1) : play(); }, 350);
}

// THE MAP

// A strictly sandboxed frame has no origin, and MapLibre then ignores the messages of its own worker.
// "file://" is an origin that it always accepts.
if (self.origin === "null") {
  const { postMessage, addEventListener } = Worker.prototype;
  Worker.prototype.postMessage = function (message, options) {
    postMessage.call(this, { ...message, origin: "file://" }, options);
  };
  Worker.prototype.addEventListener = function (type, listener, options) {
    addEventListener.call(this, type, (event) => listener(type === "message" ? { data: { ...event.data, origin: "file://" } } : event), options);
  };
}

const colour = (name) => { const probe = $("probe"); probe.style.color = `var(--${name})`; return getComputedStyle(probe).color; };
const state = ["coalesce", ["feature-state", "condition"], 5];

function width(factor) {
  const size = (trunk, primary, secondary, other) => ["*", factor, ["match", ["get", "kind"], "trunk", trunk, "primary", primary, "secondary", secondary, other]];
  return ["interpolate", ["linear"], ["zoom"], 6, size(2, 1.6, 1.2, 0.8), 9, size(4.5, 3.6, 2.8, 2), 12, size(9, 7.5, 6, 4.5)];
}

function drawMap(counties, towns) {
  const country = [[21.75, 57.5], [28.25, 59.72]], room = { padding: { top: 14, bottom: 14, left: 14, right: 26 } };
  const feature = (geometry, properties, id) => ({ type: "Feature", id, geometry, properties });
  const collection = (features) => ({ type: "geojson", data: { type: "FeatureCollection", features } });
  const line = (id, source, paint) => ({ id, type: "line", source, layout: { "line-cap": "round", "line-join": "round" }, paint });
  const only = (condition) => ["case", ["==", state, condition], 1, 0];
  try {
    map = new maplibregl.Map({
      container: "map", bounds: country, fitBoundsOptions: room, maxZoom: 12.5,
      maxBounds: [[18.5, 56.2], [31.5, 61]], dragRotate: false, pitchWithRotate: false, cooperativeGestures: true,
      attributionControl: { compact: false, customAttribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' },
      style: {
        version: 8,
        sources: {
          land: collection(counties.map(([name, shape]) => feature(shape, { name }))),
          // All roads in one hexagon share an id, so one call colours them all.
          roads: collection(roads.map(([cell, kind, , , shape], i) => feature(shape, { kind, i }, cell + 1))),
          stations: collection(stations.map(([, x, y], i) => feature({ type: "Point", coordinates: [x, y] }, { i }, i + 1))),
          picked: collection([]),
        },
        layers: [
          { id: "sea", type: "background" },
          { id: "land", type: "fill", source: "land" },
          { id: "border", type: "line", source: "land", paint: { "line-width": 1 } },
          line("picked", "picked", { "line-width": width(3) }),
          line("roads", "roads", { "line-width": width(["match", state, 2, 1, 3, 0.8, 4, 0.6, 0.5]), "line-opacity": ["case", ["<", state, 2], 0, 1] }),
          line("possible", "roads", { "line-width": width(1.2), "line-opacity": only(1) }),
          line("likely", "roads", { "line-width": width(1.5), "line-opacity": only(0) }),
          { id: "stations", type: "circle", source: "stations", layout: { visibility: "none" }, paint: { "circle-radius": ["case", ["==", ["feature-state", "rain"], null], 3, 6], "circle-stroke-width": 2 } },
        ],
      },
    });
  } catch {
    $("loading").textContent = "This browser cannot draw the map. The hours and the county table below still work.";
    return;
  }
  map.touchZoomRotate.disableRotation();
  // When the window changes or a phone is turned, show the whole country again, unless the visitor has moved the map.
  let moved = false;
  map.on("movestart", (event) => { moved ||= Boolean(event.originalEvent); });
  map.on("resize", () => { if (!moved && map.getContainer().clientHeight) map.fitBounds(country, { ...room, animate: false }); });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  paintMap();
  new MutationObserver(paintMap).observe(document.documentElement, { attributeFilter: ["data-theme"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paintMap);
  map.once("load", () => { $("loading").remove(); colourRoads(); showPicked(); });

  const labels = towns.map(([name, people, x, y]) => {
    const element = document.createElement("div");
    element.className = "town";
    element.textContent = name;
    new maplibregl.Marker({ element, anchor: "top" }).setLngLat([x, y]).addTo(map);
    return { element, people, place: [x, y] };
  });
  const arrange = () => {    // big towns first, and only names that do not cover each other
    const taken = [], smallest = map.getZoom() < 6.3 ? 9000 : map.getZoom() < 7.6 ? 3500 : 0;
    for (const { element, people, place } of labels) {
      const { x, y } = map.project(place), half = element.textContent.length * 4 + 8;
      const free = people > smallest && taken.every(([a, b, c]) => Math.abs(a - x) > half + c || Math.abs(b - y) > 24);
      element.style.visibility = free ? "visible" : "hidden";
      if (free) taken.push([x, y, half]);
    }
  };
  arrange();
  map.on("move", arrange);

  const pick = (event, reach) => {
    const { x, y } = event.point, box = [[x - reach, y - reach], [x + reach, y + reach]];
    const layers = $("show-stations").checked ? ["stations", "roads"] : ["roads"];
    const found = map.queryRenderedFeatures(box, { layers });
    picked = found.find((f) => f.layer.id === "stations") || found[0] || null;
    map.getCanvas().style.cursor = picked ? "pointer" : "";
    showPicked();
  };
  map.on("mousemove", (event) => pick(event, 4));
  map.on("click", (event) => pick(event, 12));
}

function paintMap() {
  const apply = () => {
    map.setPaintProperty("sea", "background-color", colour("sea"));
    map.setPaintProperty("land", "fill-color", colour("paper"));
    map.setPaintProperty("border", "line-color", colour("line"));
    map.setPaintProperty("picked", "line-color", colour("ink"));
    map.setPaintProperty("likely", "line-color", colour("likely"));
    map.setPaintProperty("possible", "line-color", colour("possible"));
    map.setPaintProperty("roads", "line-color", ["match", state, 2, colour("ice"), 3, colour("cold"), 4, colour("none"), colour("nodata")]);
    map.setPaintProperty("stations", "circle-color", ["case", [">", ["coalesce", ["feature-state", "rain"], 0], 0], colour("ink"), colour("paper")]);
    map.setPaintProperty("stations", "circle-stroke-color", colour("ink"));
  };
  map.getLayer("sea") ? apply() : map.once("styledata", apply);
}

function colourRoads() {
  if (!map || !map.getSource("roads")) return;
  for (let cell = 0; cell < cells.at(-1)[0] + 1; cell++) {
    map.setFeatureState({ source: "roads", id: cell + 1 }, { condition: day ? +day.conditions[cell] : 5 });
  }
  stations.forEach((_, i) => map.setFeatureState({ source: "stations", id: i + 1 }, { rain: day ? day.stationFreezing[i] || day.stationRain[i] : null }));
}

function showPicked() {
  if (!map) return;
  const box = $("info"), degrees = (tenths) => `${(tenths / 10).toFixed(1).replace("-", "−")}\u00a0°C`;
  const i = picked?.properties.i, isRoad = picked?.layer.id === "roads";
  const outline = isRoad ? [{ type: "Feature", geometry: roads[i][4], properties: { kind: roads[i][1] } }] : [];
  map.getSource("picked")?.setData({ type: "FeatureCollection", features: outline });
  const add = (tag, text) => box.appendChild(Object.assign(document.createElement(tag), { textContent: text }));
  box.hidden = Boolean($("loading"));
  box.className = "info";
  box.textContent = day === undefined ? "The details of this day did not load. Reload the page to try again."
    : picked && day ? "" : "Point at a road or tap it to see its details.";
  if (!picked || !day) return;
  if (!isRoad) {
    add("strong", `Weather station ${stations[i][0]}`);
    add("div", `Air ${day.stationAir[i] === null ? "not measured" : degrees(day.stationAir[i])}`);
    add("div", day.stationRain[i] === null ? "No rain gauge" : `${(day.stationRain[i] / 10).toFixed(1)} mm in the last 3 hours`);
    if (day.stationFreezing[i]) add("div", "Its weather sensor reported freezing rain.");
    return;
  }
  const [cell, , number, name] = roads[i], condition = CONDITIONS[day.conditions[cell]];
  add("strong", [number && `Road ${number}`, name].filter(Boolean).join(", ") || "Road without a name");
  box.className = `info ${condition.css}`;
  const verdict = add("div", condition.name);
  verdict.prepend(document.createElement("i"));
  if (day.air[cell] === null) return add("div", "Too few temperatures are known from the three days before.");
  add("div", condition.why);
  const chance = day.chance[cell] > 99 ? "over 99" : day.chance[cell] < 1 ? "under 1" : day.chance[cell];
  add("div", `Air about ${degrees(day.air[cell])}. Chance that the road is at or below 0\u00a0°C: ${chance}%.`);
}

// THE HOURS UNDER THE MAP

const EDGE = 12;    // half of the slider's handle, so that the handle stands exactly under its hour
const span = () => Math.max(1, offset(hours.length - 1));
const across = (i) => EDGE + (offset(i) / span()) * ($("timeline").clientWidth - 2 * EDGE);
const hourAt = (event) => {
  const box = $("timeline").getBoundingClientRect(), x = Math.floor(event.clientX);    // clicks have whole pixels, movements do not
  return nearest((x - box.left - EDGE) / (box.width - 2 * EDGE) * span());
};

function drawTimeline() {
  const svg = $("timeline"), top = 14, bottom = 100;
  const most = Math.max(1000, ...hours.map(({ road }) => road[0] + road[1]));
  const step = [500, 1000, 2000, 5000, 10000].find((s) => most / s <= 4) || 10000;
  const height = (value) => bottom - (value / most) * (bottom - top);
  const runs = [];    // hours without a break in between, so that missing hours stay empty in the chart
  hours.forEach((_, i) => (i && offset(i) - offset(i - 1) === 1 ? runs.at(-1).push(i) : runs.push([i])));
  const area = (low, high) => runs.map((run) => {
    const edge = (value) => (i) => `${across(i).toFixed(1)},${height(value(hours[i].road)).toFixed(1)}`;
    return `M${run.map(edge(high)).join("L")}L${run.map(edge(low)).reverse().join("L")}Z`;
  }).join("");
  let lines = "", labels = "";
  for (let value = step; value <= most; value += step) {
    lines += `<line x1="${EDGE}" x2="${svg.clientWidth - EDGE}" y1="${height(value)}" y2="${height(value)}" stroke="var(--line)"/>`;
    labels += `<text x="${EDGE + 5}" y="${height(value) - 4}">${value.toLocaleString("en-GB")} km</text>`;
  }
  const midnights = hours.map((_, i) => i).filter((i) => isoDay.format(hours[i].time) !== isoDay.format(new Date(hours[i].time - HOUR)));
  let free = 0;    // where the next date fits without touching the one before
  for (const i of midnights) {
    if (across(i) < free || across(i) > svg.clientWidth - 40) continue;
    free = across(i) + 58;
    labels += `<line x1="${across(i)}" x2="${across(i)}" y1="${bottom}" y2="${bottom + 5}" stroke="var(--quiet)"/>
               <text x="${across(i)}" y="${bottom + 20}">${dayMonth.format(hours[i].time)}</text>`;
  }
  svg.innerHTML = `${lines}
    <path d="${area((r) => r[0], (r) => r[0] + r[1])}" fill="var(--possible)"/>
    <path d="${area(() => 0, (r) => r[0])}" fill="var(--likely)"/>
    <line x1="${EDGE}" x2="${svg.clientWidth - EDGE}" y1="${bottom}" y2="${bottom}" stroke="var(--quiet)"/>
    ${labels}
    <line id="marker" y1="4" y2="${bottom}" stroke="var(--ink)" stroke-width="2"/>`;
  moveMarker();
}

function moveMarker() {
  const marker = $("marker");
  if (marker) for (const x of ["x1", "x2"]) marker.setAttribute(x, across(current));
}

function pointAt(event) {
  const i = hourAt(event), tip = $("tip"), { time, road } = hours[i];
  tip.hidden = false;
  tip.textContent = `${shortTime.format(time)}: likely ${km(road[0])}, possible ${km(road[1])}`;
  tip.style.left = Math.max(0, Math.min($("timeline").clientWidth - tip.offsetWidth, across(i) - tip.offsetWidth / 2)) + "px";
  if (event.buttons) showHour(i);
}

// COUNTIES

function showCounties() {
  if (!cells || !day) return;
  const table = new Map();
  for (const [cell, county, length] of cells) {
    if (!table.has(county)) table.set(county, CONDITIONS.map(() => 0));
    table.get(county)[+day.conditions[cell]] += length;
  }
  const rows = [...table].map(([name, road]) => ({ name: name.replace(" maakond", ""), road, total: road.reduce((a, b) => a + b) }));
  const share = ({ road, total }) => (road[0] + road[1] / 2) / total;
  rows.sort((a, b) => share(b) - share(a) || b.road[2] - a.road[2] || a.name.localeCompare(b.name, "et"));
  const worst = rows.filter((row) => row.road[0] + row.road[1] >= 1).slice(0, 3).map((row) => row.name);
  const half = rows.filter(({ road, total }) => road[0] + road[1] >= total / 2).length;
  $("counties-title").textContent = half > 3 ? `Icing conditions on most main roads in ${half < rows.length ? half + " of" : "all"} ${rows.length} counties`
    : worst.length ? `Most affected: ${worst.join(", ").replace(/, ([^,]*)$/, " and $1")}`
    : isUnknown(hours[current]) ? "Too little weather data to compare the counties"
    : "No county had new rain or snow on frozen roads";
  $("counties-time").textContent = longTime.format(hours[current].time);
  $("counties-rows").replaceChildren(...rows.map(({ name, road, total }) => {
    const row = document.createElement("tr"), bar = document.createElement("div");
    row.appendChild(Object.assign(document.createElement("th"), { scope: "row", textContent: name }));
    bar.className = "bar";
    bar.setAttribute("role", "img");
    bar.setAttribute("aria-label", road.map((length, c) => `${CONDITIONS[c].name} ${km(length)}`).join(", "));
    road.forEach((length, c) => {
      if (length < total / 200) return;
      const piece = bar.appendChild(document.createElement("span"));
      piece.className = CONDITIONS[c].css;
      piece.style.flex = length;
      piece.title = `${CONDITIONS[c].name}: ${km(length)}`;
    });
    row.appendChild(document.createElement("td")).appendChild(bar);
    for (const length of road.slice(0, 2)) row.appendChild(Object.assign(document.createElement("td"), { className: "number", textContent: km(length) }));
    return row;
  }));
}

// HOW RELIABLE IT IS

function drawTemperatures(rule) {
  const degrees = (value) => String(value).replace("-", "−");
  $("temps").replaceChildren(...rule.air_bands.map((band) => {
    const row = document.createElement("li"), bar = document.createElement("i"), percent = Math.round(100 * band.road_freezing);
    if (band.from >= -2 && band.to <= 2) row.className = "old";
    row.append(Object.assign(document.createElement("span"), { textContent: `${degrees(band.from)} to ${degrees(band.to)}\u00a0°C` }));
    bar.style.width = `max(2px, ${percent}%)`;
    row.appendChild(document.createElement("div")).append(bar);
    row.append(Object.assign(document.createElement("b"), { className: "number", textContent: `${percent}%` }));
    return row;
  }));
}

// BUTTONS

$("hour").addEventListener("input", (event) => showHour(nearest(+event.target.value)));
$("back").addEventListener("click", () => showHour(current - 1));
$("forward").addEventListener("click", () => showHour(current + 1));
$("worst").addEventListener("click", () => showHour(worstHour()));
$("latest").addEventListener("click", () => showHour(hours.length - 1));
$("play").addEventListener("click", play);
$("timeline").addEventListener("pointermove", pointAt);
$("timeline").addEventListener("click", (event) => showHour(hourAt(event)));
$("timeline").addEventListener("pointerleave", () => { $("tip").hidden = true; });
$("show-stations").addEventListener("change", (event) => {
  map?.setLayoutProperty("stations", "visibility", event.target.checked ? "visible" : "none");
});
start();
