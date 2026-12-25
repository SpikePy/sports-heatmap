/* Sports Heatmap — OpenStreetMap + Canvas Thermal Heatmap + Section Inspector */

const SPORT_META = {
  biking:         { label: "Biking",         color: "#38bdf8" },
  running:        { label: "Running",        color: "#f97316" },
  hiking:         { label: "Hiking",         color: "#22c55e" },
  walking:        { label: "Walking",        color: "#a3e635" },
  mountaineering: { label: "Mountaineering", color: "#c084fc" },
  inline_skating: { label: "Inline Skating", color: "#f472b6" },
  swimming:       { label: "Swimming",       color: "#2dd4bf" },
  other:          { label: "Other",          color: "#94a3b8" },
};

const BASEMAPS = {
  dark: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 19,
    className: "osm-dark-tiles",
  }),
  osm: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 19,
  }),
  topo: L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
    attribution: 'Map data: &copy; OpenStreetMap, SRTM | Style: &copy; OpenTopoMap',
    maxZoom: 17,
  }),
  google: L.tileLayer("https://mt{s}.google.com/vt/lyrs=m&x={x}&y={y}&z={z}", {
    attribution: '&copy; Google Maps',
    subdomains: ["0", "1", "2", "3"],
    maxZoom: 20,
  }),
  google_sat: L.tileLayer("https://mt{s}.google.com/vt/lyrs=y&x={x}&y={y}&z={z}", {
    attribution: '&copy; Google Maps',
    subdomains: ["0", "1", "2", "3"],
    maxZoom: 20,
  }),
  google_terrain: L.tileLayer("https://mt{s}.google.com/vt/lyrs=p&x={x}&y={y}&z={z}", {
    attribution: '&copy; Google Maps',
    subdomains: ["0", "1", "2", "3"],
    maxZoom: 20,
  }),
};

// Build 256-entry thermal color lookup table (RGBA)
// Low density = cool blue/cyan -> medium = green/yellow -> high = orange/red/white-hot
function buildThermalLUT() {
  const stops = [
    [0.00, [0,   0,   0,   0]],
    [0.05, [29,  78,  216, 155]], // deep blue (seldom)
    [0.20, [6,   182, 212, 200]], // cyan
    [0.42, [34,  197, 94,  220]], // green
    [0.64, [250, 204, 21,  235]], // yellow
    [0.80, [249, 115, 22,  245]], // orange
    [0.92, [239, 68,  68,  252]], // red
    [1.00, [255, 255, 240, 255]], // white-hot (frequent)
  ];
  const lut = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let s0 = stops[0], s1 = stops[stops.length - 1];
    for (let j = 0; j < stops.length - 1; j++) {
      if (t >= stops[j][0] && t <= stops[j + 1][0]) {
        s0 = stops[j];
        s1 = stops[j + 1];
        break;
      }
    }
    const span = s1[0] - s0[0] || 1;
    const f = (t - s0[0]) / span;
    const idx = i * 4;
    lut[idx]     = Math.round(s0[1][0] + (s1[1][0] - s0[1][0]) * f);
    lut[idx + 1] = Math.round(s0[1][1] + (s1[1][1] - s0[1][1]) * f);
    lut[idx + 2] = Math.round(s0[1][2] + (s1[1][2] - s0[1][2]) * f);
    lut[idx + 3] = Math.round(s0[1][3] + (s1[1][3] - s0[1][3]) * f);
  }
  return lut;
}

const THERMAL_LUT = buildThermalLUT();

function getTrackSegments(track) {
  if (track.segments) return track.segments;
  return track.points && track.points.length >= 2 ? [track.points] : [];
}

// Custom Leaflet Canvas Layer that accumulates track density and applies thermal coloring
const TrackHeatmapLayer = L.Layer.extend({
  initialize() {
    this._tracks = [];
    this._intensity = 1.0;
  },

  setTracks(tracks) {
    this._tracks = tracks;
    this.redraw();
  },

  setIntensity(val) {
    this._intensity = val;
    this.redraw();
  },

  onAdd(map) {
    this._map = map;
    this._canvas = L.DomUtil.create("canvas", "leaflet-heatmap-layer");
    this._canvas.style.pointerEvents = "none";
    this._canvas.style.position = "absolute";
    this._canvas.style.top = "0";
    this._canvas.style.left = "0";

    const pane = map.getPanes().overlayPane;
    pane.appendChild(this._canvas);

    map.on("moveend zoomend viewreset resize", this._reset, this);
    this._reset();
  },

  onRemove(map) {
    L.DomUtil.remove(this._canvas);
    map.off("moveend zoomend viewreset resize", this._reset, this);
  },

  _reset() {
    if (!this._map) return;
    const topLeft = this._map.containerPointToLayerPoint([0, 0]);
    L.DomUtil.setPosition(this._canvas, topLeft);
    const size = this._map.getSize();
    if (this._canvas.width !== size.x || this._canvas.height !== size.y) {
      this._canvas.width = size.x;
      this._canvas.height = size.y;
    }
    this.redraw();
  },

  redraw() {
    if (!this._map || !this._canvas) return;
    const ctx = this._canvas.getContext("2d", { willReadFrequently: true });
    const w = this._canvas.width;
    const h = this._canvas.height;
    ctx.clearRect(0, 0, w, h);

    if (!this._tracks.length || w === 0 || h === 0) return;

    const bounds = this._map.getBounds();
    const s = bounds.getSouth(), n = bounds.getNorth();
    const west = bounds.getWest(), east = bounds.getEast();
    const zoom = this._map.getZoom();

    // Scale line width & per-track heat contribution with zoom
    // Lines get fatter when zoomed out (boost below zoom 10) so tracks stay visible
    const zoomOutBoost = Math.max(0, 10 - zoom) * 0.6;
    const baseWidth = Math.min(8.0, Math.max(2.0, Math.min(6.0, (zoom - 6) * 0.65)) + zoomOutBoost);
    const coreAlpha = Math.min(0.95, Math.max(0.02, 0.16 * this._intensity));
    const haloAlpha = Math.min(0.45, coreAlpha * 0.45);

    // Accumulate visit density in the alpha channel using source-over
    ctx.save();
    ctx.globalCompositeOperation = "source-over";
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    for (let t = 0; t < this._tracks.length; t++) {
      const track = this._tracks[t];
      const [minLat, minLon, maxLat, maxLon] = track.bbox;
      if (maxLat < s || minLat > n || maxLon < west || minLon > east) continue;

      const segments = getTrackSegments(track);
      if (!segments.length) continue;

      ctx.beginPath();
      for (let sIdx = 0; sIdx < segments.length; sIdx++) {
        const pts = segments[sIdx];
        if (pts.length < 2) continue;
        for (let i = 0; i < pts.length; i++) {
          const p = this._map.latLngToContainerPoint(pts[i]);
          if (i === 0) ctx.moveTo(p.x, p.y);
          else ctx.lineTo(p.x, p.y);
        }
      }

      // Soft outer halo
      ctx.lineWidth = baseWidth * 2.2;
      ctx.strokeStyle = `rgba(0,0,0,${haloAlpha})`;
      ctx.stroke();

      // Core line
      ctx.lineWidth = baseWidth;
      ctx.strokeStyle = `rgba(0,0,0,${coreAlpha})`;
      ctx.stroke();
    }
    ctx.restore();

    // Map accumulated alpha (0..255) through the thermal LUT
    const imgData = ctx.getImageData(0, 0, w, h);
    const data = imgData.data;
    for (let i = 0; i < data.length; i += 4) {
      const a = data[i + 3];
      if (a === 0) continue;
      const mapped = Math.min(255, Math.round(Math.pow(a / 255, 0.85) * 255));
      const lutIdx = mapped * 4;
      data[i]     = THERMAL_LUT[lutIdx];
      data[i + 1] = THERMAL_LUT[lutIdx + 1];
      data[i + 2] = THERMAL_LUT[lutIdx + 2];
      data[i + 3] = THERMAL_LUT[lutIdx + 3];
    }
    ctx.putImageData(imgData, 0, 0);
  },
});

// Distance squared from point (px, py) to segment (ax, ay)-(bx, by) in pixel space
function pointToSegmentDistSq(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  if (dx === 0 && dy === 0) {
    return (px - ax) * (px - ax) + (py - ay) * (py - ay);
  }
  let t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy);
  if (t < 0) t = 0;
  else if (t > 1) t = 1;
  const cx = ax + t * dx;
  const cy = ay + t * dy;
  return (px - cx) * (px - cx) + (py - cy) * (py - cy);
}

const SETTINGS_KEY = "sports-heatmap:settings:v1";
const INTENSITY_MIN = 0.1;
const INTENSITY_MAX = 1.0;

function loadSavedSettings() {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

function formatIntensity(val) {
  return val.toFixed(2).replace(/0$/, "");
}

function clampIntensity(val) {
  return Math.max(INTENSITY_MIN, Math.min(INTENSITY_MAX, val));
}

const savedSettings = loadSavedSettings();

// Application state
let allTracks = [];
let filteredTracks = [];
let activeSports = new Set();
let disabledSports = new Set(Array.isArray(savedSettings.disabledSports) ? savedSettings.disabledSports : []);
let minDay = 0;
let maxDay = 0;
let dateFromDay = 0;
let dateToDay = 0;
let filterRafId = null;
let currentBasemap =
  typeof savedSettings.basemap === "string" && BASEMAPS[savedSettings.basemap]
    ? savedSettings.basemap
    : "dark";
let clickMarker = null;
let highlightPolyline = null;
let selectedTrackId = null;

function saveSettings() {
  try {
    const payload = {
      basemap: currentBasemap,
      intensity: heatmapLayer._intensity,
      disabledSports: [...disabledSports],
      controlsCollapsed: document.getElementById("controls").classList.contains("collapsed"),
    };
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(payload));
  } catch {
    // Ignore storage quota / private-mode errors
  }
}

function parseDateDay(dateStr) {
  return Math.floor(Date.parse(`${dateStr}T00:00:00Z`) / 86400000);
}

function formatDateDay(day) {
  return new Date(day * 86400000).toISOString().slice(0, 10);
}

function getTodayDay() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return parseDateDay(`${y}-${m}-${d}`);
}

// Initialize Leaflet map
const map = L.map("map", {
  zoomControl: false,
  preferCanvas: true,
}).setView([48.1351, 11.582], 10);

L.control.zoom({ position: "bottomright" }).addTo(map);
BASEMAPS[currentBasemap].addTo(map);

const heatmapLayer = new TrackHeatmapLayer();
heatmapLayer.addTo(map);

// DOM elements
const statsLine = document.getElementById("stats-line");
const sportFiltersEl = document.getElementById("sport-filters");
const dateFromEl = document.getElementById("date-from");
const dateToEl = document.getElementById("date-to");
const dateFromInputEl = document.getElementById("date-from-input");
const dateToInputEl = document.getElementById("date-to-input");
const dateRangeFillEl = document.getElementById("date-range-fill");
const intensitySlider = document.getElementById("intensity-slider");
const intensityInput = document.getElementById("intensity-input");
const inspectorEl = document.getElementById("inspector");
const inspectorTitle = document.getElementById("inspector-title");
const inspectorSubtitle = document.getElementById("inspector-subtitle");
const inspectorList = document.getElementById("inspector-list");
const highlightBar = document.getElementById("highlight-bar");
const highlightLabel = document.getElementById("highlight-label");
const syncBtn = document.getElementById("sync-garmin");
const syncStatusEl = document.getElementById("sync-status");

// Apply restored non-date UI settings
document.querySelectorAll(".seg-btn").forEach((b) => {
  b.classList.toggle("active", b.dataset.basemap === currentBasemap);
});
if (typeof savedSettings.intensity === "number" && !Number.isNaN(savedSettings.intensity)) {
  const restored = clampIntensity(savedSettings.intensity);
  intensitySlider.value = restored;
  intensityInput.value = formatIntensity(restored);
  heatmapLayer.setIntensity(restored);
}
if (savedSettings.controlsCollapsed) {
  document.getElementById("controls").classList.add("collapsed");
  document.getElementById("toggle-controls").textContent = "▸";
}

function applyFilters() {
  filteredTracks = allTracks.filter((t) => {
    if (!activeSports.has(t.category)) return false;
    return t._day >= dateFromDay && t._day <= dateToDay;
  });

  const totalKm = filteredTracks.reduce((acc, t) => acc + (t.distance_km || 0), 0);
  statsLine.textContent = `${filteredTracks.length.toLocaleString()} tracks · ${Math.round(totalKm).toLocaleString()} km`;
  heatmapLayer.setTracks(filteredTracks);
}

function scheduleApplyFilters() {
  if (filterRafId !== null) return;
  filterRafId = requestAnimationFrame(() => {
    filterRafId = null;
    applyFilters();
  });
}

function fitToTracks(tracks) {
  if (!tracks.length) return;
  let minLat = 90, minLon = 180, maxLat = -90, maxLon = -180;
  for (const t of tracks) {
    if (t.bbox[0] < minLat) minLat = t.bbox[0];
    if (t.bbox[1] < minLon) minLon = t.bbox[1];
    if (t.bbox[2] > maxLat) maxLat = t.bbox[2];
    if (t.bbox[3] > maxLon) maxLon = t.bbox[3];
  }
  map.fitBounds([[minLat, minLon], [maxLat, maxLon]], { padding: [40, 40] });
}

function renderSportChips() {
  const counts = {};
  for (const t of allTracks) {
    counts[t.category] = (counts[t.category] || 0) + 1;
  }

  const ordered = Object.keys(counts).sort((a, b) => counts[b] - counts[a]);
  sportFiltersEl.innerHTML = "";
  for (const cat of ordered) {
    const meta = SPORT_META[cat] || { label: cat, color: "#94a3b8" };
    const chip = document.createElement("button");
    chip.className = "chip active";
    chip.dataset.sport = cat;
    chip.innerHTML = `
      <span class="chip-dot" style="background:${meta.color}"></span>
      <span>${meta.label}</span>
      <span class="chip-count">${counts[cat]}</span>
    `;
    chip.addEventListener("click", () => {
      if (activeSports.has(cat)) {
        activeSports.delete(cat);
        disabledSports.add(cat);
        chip.classList.remove("active");
      } else {
        activeSports.add(cat);
        disabledSports.delete(cat);
        chip.classList.add("active");
      }
      saveSettings();
      applyFilters();
    });
    sportFiltersEl.appendChild(chip);
  }
}

function updateDateSliderUI() {
  if (!allTracks.length) return;
  dateFromInputEl.value = formatDateDay(dateFromDay);
  dateToInputEl.value = formatDateDay(dateToDay);

  const span = maxDay - minDay;
  const leftPct = span > 0 ? ((dateFromDay - minDay) / span) * 100 : 0;
  const rightPct = span > 0 ? ((dateToDay - minDay) / span) * 100 : 100;
  dateRangeFillEl.style.left = `${leftPct}%`;
  dateRangeFillEl.style.width = `${Math.max(0, rightPct - leftPct)}%`;

  // Keep the start thumb grabbable when both thumbs meet at the right edge
  dateFromEl.style.zIndex = dateFromDay >= maxDay - 1 ? 5 : 3;
  dateToEl.style.zIndex = 4;
}

function populateDateRange() {
  if (!allTracks.length) return;
  minDay = Infinity;
  let maxTrackDay = -Infinity;
  for (const t of allTracks) {
    t._day = parseDateDay(t.date);
    if (Number.isNaN(t._day)) continue;
    if (t._day < minDay) minDay = t._day;
    if (t._day > maxTrackDay) maxTrackDay = t._day;
  }
  const todayDay = getTodayDay();
  if (!Number.isFinite(minDay)) minDay = todayDay;
  maxDay = Math.max(maxTrackDay, todayDay);
  dateFromDay = minDay;
  dateToDay = maxDay;

  const minStr = formatDateDay(minDay);
  const maxStr = formatDateDay(maxDay);

  dateFromEl.min = minDay;
  dateFromEl.max = maxDay;
  dateFromEl.value = dateFromDay;

  dateToEl.min = minDay;
  dateToEl.max = maxDay;
  dateToEl.value = dateToDay;

  dateFromInputEl.min = minStr;
  dateFromInputEl.max = maxStr;
  dateToInputEl.min = minStr;
  dateToInputEl.max = maxStr;

  updateDateSliderUI();
}

function clearHighlight() {
  if (highlightPolyline) {
    map.removeLayer(highlightPolyline);
    highlightPolyline = null;
  }
  selectedTrackId = null;
  highlightBar.classList.add("hidden");
  document.querySelectorAll(".track-card.selected").forEach((el) => el.classList.remove("selected"));
}

function highlightTrack(track) {
  clearHighlight();
  selectedTrackId = track.id;
  highlightPolyline = L.polyline(getTrackSegments(track), {
    color: "#38bdf8",
    weight: 4,
    opacity: 0.95,
  }).addTo(map);
  highlightLabel.textContent = `${track.date} · ${track.name}`;
  highlightBar.classList.remove("hidden");

  const card = inspectorList.querySelector(`[data-track-id="${track.id}"]`);
  if (card) card.classList.add("selected");
}

function inspectSection(latlng) {
  const clickPt = map.latLngToContainerPoint(latlng);
  const hitRadiusPx = 14;
  const hitRadiusSq = hitRadiusPx * hitRadiusPx;

  // Approximate degree padding for fast bbox prefilter
  const p2 = map.containerPointToLatLng([clickPt.x + hitRadiusPx, clickPt.y - hitRadiusPx]);
  const padLat = Math.abs(p2.lat - latlng.lat) * 1.5;
  const padLon = Math.abs(p2.lng - latlng.lng) * 1.5;

  const matches = [];
  for (let i = 0; i < filteredTracks.length; i++) {
    const track = filteredTracks[i];
    const [minLat, minLon, maxLat, maxLon] = track.bbox;
    if (
      latlng.lat < minLat - padLat ||
      latlng.lat > maxLat + padLat ||
      latlng.lng < minLon - padLon ||
      latlng.lng > maxLon + padLon
    ) {
      continue;
    }

    const segments = getTrackSegments(track);
    let hit = false;
    for (let sIdx = 0; sIdx < segments.length && !hit; sIdx++) {
      const pts = segments[sIdx];
      if (pts.length < 2) continue;
      let prev = map.latLngToContainerPoint(pts[0]);
      for (let j = 1; j < pts.length; j++) {
        const curr = map.latLngToContainerPoint(pts[j]);
        if (pointToSegmentDistSq(clickPt.x, clickPt.y, prev.x, prev.y, curr.x, curr.y) <= hitRadiusSq) {
          hit = true;
          break;
        }
        prev = curr;
      }
    }
    if (hit) matches.push(track);
  }

  // Place marker at clicked spot
  if (clickMarker) map.removeLayer(clickMarker);
  clickMarker = L.circleMarker(latlng, {
    radius: 7,
    color: "#ffffff",
    weight: 2,
    fillColor: "#38bdf8",
    fillOpacity: 0.85,
  }).addTo(map);

  // Sort newest first
  matches.sort((a, b) => (b.time || b.date).localeCompare(a.time || a.date));

  inspectorEl.classList.remove("hidden");
  inspectorTitle.textContent = `${matches.length} ${matches.length === 1 ? "visit" : "visits"} at this section`;
  inspectorSubtitle.textContent = `${latlng.lat.toFixed(5)}, ${latlng.lng.toFixed(5)}`;

  if (!matches.length) {
    inspectorList.innerHTML = `<div class="empty-state">No visible tracks passed through this spot.<br>Try clicking directly on a highlighted trail or zooming in.</div>`;
    return;
  }

  inspectorList.innerHTML = "";
  for (const track of matches) {
    const meta = SPORT_META[track.category] || { label: track.category, color: "#94a3b8" };
    const card = document.createElement("div");
    card.className = "track-card" + (track.id === selectedTrackId ? " selected" : "");
    card.dataset.trackId = track.id;
    const timeLabel = track.time && track.time.length >= 16 ? track.time.slice(11, 16) : "";
    card.innerHTML = `
      <div class="track-top">
        <span class="track-date">${track.date}${timeLabel ? " · " + timeLabel : ""}</span>
        <span class="sport-badge" style="background:${meta.color}">${meta.label}</span>
      </div>
      <div class="track-name">${escapeHtml(track.name)}</div>
      <div class="track-meta">${track.distance_km.toFixed(1)} km · ${track.subtype.replace(/_/g, " ")}</div>
    `;
    card.addEventListener("click", () => {
      if (selectedTrackId === track.id) {
        clearHighlight();
      } else {
        highlightTrack(track);
      }
    });
    inspectorList.appendChild(card);
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Event listeners
map.on("click", (e) => inspectSection(e.latlng));

document.getElementById("filter-all").addEventListener("click", () => {
  disabledSports.clear();
  document.querySelectorAll("#sport-filters .chip").forEach((c) => {
    activeSports.add(c.dataset.sport);
    c.classList.add("active");
  });
  saveSettings();
  applyFilters();
});

document.getElementById("filter-none").addEventListener("click", () => {
  activeSports.clear();
  document.querySelectorAll("#sport-filters .chip").forEach((c) => {
    disabledSports.add(c.dataset.sport);
    c.classList.remove("active");
  });
  saveSettings();
  applyFilters();
});

dateFromEl.addEventListener("input", () => {
  let val = parseInt(dateFromEl.value, 10);
  if (val > dateToDay) {
    val = dateToDay;
    dateFromEl.value = val;
  }
  dateFromDay = val;
  updateDateSliderUI();
  scheduleApplyFilters();
});

dateToEl.addEventListener("input", () => {
  let val = parseInt(dateToEl.value, 10);
  if (val < dateFromDay) {
    val = dateFromDay;
    dateToEl.value = val;
  }
  dateToDay = val;
  updateDateSliderUI();
  scheduleApplyFilters();
});

dateFromInputEl.addEventListener("change", () => {
  if (!allTracks.length) return;
  const parsed = parseDateDay(dateFromInputEl.value);
  if (Number.isNaN(parsed)) {
    updateDateSliderUI();
    return;
  }
  const clamped = Math.max(minDay, Math.min(maxDay, parsed));
  dateFromDay = clamped;
  if (dateFromDay > dateToDay) {
    dateToDay = dateFromDay;
    dateToEl.value = dateToDay;
  }
  dateFromEl.value = dateFromDay;
  updateDateSliderUI();
  applyFilters();
});

dateToInputEl.addEventListener("change", () => {
  if (!allTracks.length) return;
  const parsed = parseDateDay(dateToInputEl.value);
  if (Number.isNaN(parsed)) {
    updateDateSliderUI();
    return;
  }
  const clamped = Math.max(minDay, Math.min(maxDay, parsed));
  dateToDay = clamped;
  if (dateToDay < dateFromDay) {
    dateFromDay = dateToDay;
    dateFromEl.value = dateFromDay;
  }
  dateToEl.value = dateToDay;
  updateDateSliderUI();
  applyFilters();
});

document.getElementById("date-reset").addEventListener("click", () => {
  if (!allTracks.length) return;
  dateFromDay = minDay;
  dateToDay = maxDay;
  dateFromEl.value = dateFromDay;
  dateToEl.value = dateToDay;
  updateDateSliderUI();
  applyFilters();
});

intensitySlider.addEventListener("input", () => {
  const val = clampIntensity(parseFloat(intensitySlider.value));
  intensityInput.value = formatIntensity(val);
  heatmapLayer.setIntensity(val);
  saveSettings();
});

intensityInput.addEventListener("change", () => {
  const parsed = parseFloat(intensityInput.value.replace(",", "."));
  if (Number.isNaN(parsed)) {
    intensityInput.value = formatIntensity(heatmapLayer._intensity);
    return;
  }
  const clamped = clampIntensity(parsed);
  intensityInput.value = formatIntensity(clamped);
  intensitySlider.value = clamped;
  heatmapLayer.setIntensity(clamped);
  saveSettings();
});

document.querySelectorAll(".seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const key = btn.dataset.basemap;
    if (key === currentBasemap) return;
    map.removeLayer(BASEMAPS[currentBasemap]);
    BASEMAPS[key].addTo(map);
    currentBasemap = key;
    document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
    saveSettings();
  });
});

document.getElementById("fit-bounds").addEventListener("click", () => fitToTracks(filteredTracks));

document.getElementById("toggle-controls").addEventListener("click", (e) => {
  const panel = document.getElementById("controls");
  panel.classList.toggle("collapsed");
  e.target.textContent = panel.classList.contains("collapsed") ? "▸" : "▾";
  saveSettings();
});

document.getElementById("close-inspector").addEventListener("click", () => {
  inspectorEl.classList.add("hidden");
  clearHighlight();
  if (clickMarker) {
    map.removeLayer(clickMarker);
    clickMarker = null;
  }
});

document.getElementById("clear-highlight").addEventListener("click", clearHighlight);

function setSyncStatus(text, isError = false) {
  if (!text) {
    syncStatusEl.classList.add("hidden");
    syncStatusEl.textContent = "";
    syncStatusEl.classList.remove("error");
    return;
  }
  syncStatusEl.textContent = text;
  syncStatusEl.classList.toggle("error", isError);
  syncStatusEl.classList.remove("hidden");
}

function loadTracks({ recenter = false } = {}) {
  return fetch(`data/tracks.json?t=${Date.now()}`)
    .then((r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    })
    .then((data) => {
      const prevEmpty = allTracks.length === 0;
      const prevAtMax = dateToDay === maxDay;
      const prevAtMin = dateFromDay === minDay;

      allTracks = data.tracks || [];
      activeSports.clear();
      for (const t of allTracks) {
        if (!disabledSports.has(t.category)) {
          activeSports.add(t.category);
        }
      }
      renderSportChips();
      // Sync chip active state with restored/current activeSports
      document.querySelectorAll("#sport-filters .chip").forEach((c) => {
        c.classList.toggle("active", activeSports.has(c.dataset.sport));
      });

      const oldFrom = dateFromDay;
      const oldTo = dateToDay;
      populateDateRange();
      if (!prevEmpty) {
        if (!prevAtMin) dateFromDay = Math.max(minDay, Math.min(maxDay, oldFrom));
        if (!prevAtMax) dateToDay = Math.max(dateFromDay, Math.min(maxDay, oldTo));
        dateFromEl.value = dateFromDay;
        dateToEl.value = dateToDay;
        updateDateSliderUI();
      }
      applyFilters();

      if (recenter && allTracks.length) {
        const lats = allTracks.map((t) => (t.bbox[0] + t.bbox[2]) / 2).sort((a, b) => a - b);
        const lons = allTracks.map((t) => (t.bbox[1] + t.bbox[3]) / 2).sort((a, b) => a - b);
        const medLat = lats[Math.floor(lats.length / 2)];
        const medLon = lons[Math.floor(lons.length / 2)];
        map.setView([medLat, medLon], 11);
      }
    })
    .catch((err) => {
      statsLine.textContent = `Failed to load tracks: ${err.message}`;
      console.error(err);
    });
}

let syncPollTimer = null;

function pollSyncStatus() {
  fetch("/api/sync")
    .then((r) => r.json())
    .then((state) => {
      if (state.running) {
        syncBtn.disabled = true;
        syncBtn.textContent = state.phase === "building" ? "Rebuilding…" : "Syncing Garmin…";
        setSyncStatus(state.message || "Syncing…");
        syncPollTimer = setTimeout(pollSyncStatus, 1500);
        return;
      }
      syncBtn.disabled = false;
      syncBtn.textContent = "Sync Garmin";
      if (state.last_ok === true) {
        setSyncStatus(`${state.message} — reloading map…`);
        loadTracks({ recenter: false }).then(() => {
          setSyncStatus(state.message || "Sync complete");
        });
      } else if (state.last_ok === false) {
        setSyncStatus(state.message || "Sync failed", true);
      }
    })
    .catch((err) => {
      syncBtn.disabled = false;
      syncBtn.textContent = "Sync Garmin";
      setSyncStatus(`Sync check failed: ${err.message}`, true);
    });
}

syncBtn.addEventListener("click", () => {
  if (syncPollTimer) {
    clearTimeout(syncPollTimer);
    syncPollTimer = null;
  }
  syncBtn.disabled = true;
  syncBtn.textContent = "Syncing Garmin…";
  setSyncStatus("Starting Garmin sync…");

  fetch("/api/sync", { method: "POST" })
    .then(async (r) => {
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        throw new Error(data.message || `HTTP ${r.status}`);
      }
      setSyncStatus(data.message || "Syncing Garmin…");
      syncPollTimer = setTimeout(pollSyncStatus, 1500);
    })
    .catch((err) => {
      syncBtn.disabled = false;
      syncBtn.textContent = "Sync Garmin";
      setSyncStatus(err.message, true);
    });
});

// Load tracks data
loadTracks({ recenter: true });
