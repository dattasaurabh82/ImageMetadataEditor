"use strict";

// Icons are named here only. Swap the set by changing these class names.
const ICONS = {
  open: "fa-regular fa-folder-open",
  search: "fa-solid fa-magnifying-glass",
  noLocation: "fa-solid fa-location-pin-lock",
  strip: "fa-solid fa-eraser",
  reset: "fa-solid fa-rotate-left",
  download: "fa-solid fa-download",
  sponsor: "fa-solid fa-heart",
};

// Each field row on screen and the fields it carries.
const ROWS = {
  "row-taken": ["taken", "offset"],
  "row-latlong": ["latitude", "longitude"],
  "row-altitude": ["altitude"],
  "row-title": ["title"],
  "row-description": ["description"],
  "row-keywords": ["keywords"],
  "row-author": ["author"],
  "row-copyright": ["copyright"],
  "row-make": ["make"],
  "row-model": ["model"],
  "row-lens": ["lens"],
};
const LOCATION_ROWS = ["row-latlong", "row-altitude"];
const LOCATION_FIELDS = ["latitude", "longitude", "altitude"];
const FIELD_KEYS = Object.values(ROWS).flat();

// Rows of the more-info window: key in the upload answer, label on screen.
const INFO_ROWS = [
  ["exposure", "exposure"],
  ["focal_length", "focal length"],
  ["color_profile", "color profile"],
  ["software", "software"],
];

// Every UTC offset in use, from utc-12:00 to utc+14:00.
const OFFSETS = [
  "-12:00", "-11:00", "-10:00", "-09:30", "-09:00", "-08:00", "-07:00", "-06:00", "-05:00", "-04:00",
  "-03:30", "-03:00", "-02:30", "-02:00", "-01:00", "+00:00", "+01:00", "+02:00", "+03:00", "+03:30",
  "+04:00", "+04:30", "+05:00", "+05:30", "+05:45", "+06:00", "+06:30", "+07:00", "+08:00", "+08:45",
  "+09:00", "+09:30", "+10:00", "+10:30", "+11:00", "+12:00", "+12:45", "+13:00", "+13:45", "+14:00",
];

const EMPTY_FORM = {
  taken: "", offset: "", latitude: "", longitude: "", altitude: "", title: "", description: "",
  keywords: [], author: "", copyright: "", make: "", model: "", lens: "",
};

const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const WORLD_VIEW = { center: [20, 0], zoom: 1 };
const PLACE_ZOOM = 12;
const PLACE_LOOKUP_DELAY_MS = 500;
const SUGGEST_DELAY_MS = 350;
const SUGGEST_MIN_LETTERS = 3;
const GENERIC_ERROR = "something went wrong, try again";
const READING_TEXT = "reading image";
const WRITING_TEXT = "writing the copy";
const WAITING_TEXT = "waiting in line, others are ahead";
const BUSY_URL = "/api/busy";
const BUSY_POLL_MS = 1500;

const $ = (id) => document.getElementById(id);

const el = {
  workspace: $("workspace"),
  side: $("side"),
  empty: $("empty"),
  dropzone: $("dropzone"),
  photo: $("photo"),
  noPreview: $("no-preview"),
  fileName: $("file-name"),
  file: $("file"),
  open: $("open"),
  reset: $("reset"),
  download: $("download"),
  dot: $("dot"),
  statusbar: $("statusbar"),
  modifiedRow: $("row-modified"),
  modified: $("v-modified"),
  place: $("place"),
  query: $("q"),
  search: $("search"),
  results: $("results"),
  chips: $("chips"),
  keyword: $("f-keyword"),
  infoWindow: $("win-info"),
  infoBody: $("info-body"),
  infoCount: $("info-count"),
  stripLocation: $("strip-location"),
  stripAll: $("strip-all"),
  stripAllLabel: $("strip-all-label"),
};

// The form controls, by field name. Keywords live in state.keywords.
const inputs = {
  taken: $("f-taken"),
  offset: $("f-offset"),
  latitude: $("f-lat"),
  longitude: $("f-lng"),
  altitude: $("f-altitude"),
  title: $("f-title"),
  description: $("f-description"),
  author: $("f-author"),
  copyright: $("f-copyright"),
  make: $("f-make"),
  model: $("f-model"),
  lens: $("f-lens"),
};

const state = {
  savedKey: null,
  image: null, // the upload answer
  initial: null, // the form as the server filled it
  keywords: [],
  strip: null, // null, "location" or "all"
  stash: null, // the form as it stood before "remove all metadata"
  message: null, // { text, warn } shown in the status line
  busy: false,
};

let map = null;
let pin = null;
let placeTimer = 0;
let statusKey = "";

// ===== Server calls =====

function tidySentence(text) {
  return text.trim().toLowerCase().replace(/\.$/, "");
}

async function errorSentence(response) {
  try {
    const data = await response.json();
    if (data && typeof data.error === "string" && data.error.trim()) return tidySentence(data.error);
  } catch {
    return GENERIC_ERROR;
  }
  return GENERIC_ERROR;
}

async function request(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error("the server did not answer");
  }
  if (!response.ok) throw new Error(await errorSentence(response));
  return response;
}

async function requestJson(url, options) {
  const response = await request(url, options);
  try {
    return await response.json();
  } catch {
    throw new Error(GENERIC_ERROR);
  }
}

// ===== Formatting =====

function asText(value) {
  return value === null || value === undefined ? "" : String(value);
}

function formatCoordinate(value) {
  return typeof value === "number" ? value.toFixed(5) : "";
}

function formatAltitude(value) {
  return typeof value === "number" ? String(Math.round(value * 10) / 10) : "";
}

function formatSize(bytes) {
  if (typeof bytes !== "number") return "";
  return bytes < 1e6 ? (bytes / 1e3).toFixed(1) + " KB" : (bytes / 1e6).toFixed(1) + " MB";
}

function formatDimensions(info) {
  return info.width && info.height ? info.width + " x " + info.height : "";
}

function formatModified(value) {
  return asText(value).replace("T", " ").slice(0, 16);
}

function changeWords(count, saved) {
  if (count === 0) return "no changes";
  const words = count === 1 ? "1 change" : count + " changes";
  return saved ? words : words + ", not downloaded";
}

// Key of the pending changes, to know if this exact set was already downloaded.
function pendingKey() {
  try {
    return state.image.id + JSON.stringify(buildPayload());
  } catch {
    return "";
  }
}

// ===== Form: fill, read, compare =====

function serverToForm(fields) {
  const form = { ...EMPTY_FORM };
  for (const key of FIELD_KEYS) form[key] = asText(fields[key]);
  form.taken = form.taken.slice(0, 19);
  form.latitude = formatCoordinate(fields.latitude);
  form.longitude = formatCoordinate(fields.longitude);
  form.altitude = formatAltitude(fields.altitude);
  form.keywords = Array.isArray(fields.keywords) ? fields.keywords.map(String) : [];
  return form;
}

function fillOffsets() {
  inputs.offset.append(new Option("none", ""));
  for (const offset of OFFSETS) inputs.offset.append(new Option("utc" + offset, offset));
}

function ensureOffsetOption(offset) {
  const known = Array.from(inputs.offset.options).some((option) => option.value === offset);
  if (!known) inputs.offset.append(new Option("utc" + offset, offset));
}

function writeForm(form) {
  ensureOffsetOption(form.offset);
  for (const key of Object.keys(inputs)) inputs[key].value = form[key];
  state.keywords = [...form.keywords];
  renderChips();
  showLocation();
}

function readForm() {
  const form = { keywords: [...state.keywords] };
  for (const key of Object.keys(inputs)) form[key] = inputs[key].value;
  return form;
}

function isChanged(key, form) {
  if (key === "keywords") return form.keywords.join("\n") !== state.initial.keywords.join("\n");
  return form[key] !== state.initial[key];
}

function changedKeys() {
  if (!state.initial || state.strip === "all") return [];
  const form = readForm();
  return FIELD_KEYS.filter((key) => isChanged(key, form));
}

function changedRows(keys) {
  return Object.keys(ROWS).filter((row) => ROWS[row].some((key) => keys.includes(key)));
}

// A pending strip counts once. The rows that "remove location" emptied are not counted again.
function pendingCount(rows) {
  const counted = state.strip === "location" ? rows.filter((row) => !LOCATION_ROWS.includes(row)) : rows;
  return counted.length + (state.strip ? 1 : 0);
}

function isEditable() {
  return Boolean(state.image) && state.image.writable && state.strip !== "all";
}

// ===== Screen state: marks, buttons, status line =====

function imageFacts(image) {
  const info = image.info || {};
  return [asText(image.format), formatSize(info.size_bytes), formatDimensions(info)]
    .filter(Boolean)
    .map((text) => ({ text, warn: false }));
}

function statusItems(words) {
  const items = state.image ? imageFacts(state.image) : [];
  if (state.message) items.push(state.message);
  items.push({ text: words, warn: false });
  if (state.image && !state.image.writable) {
    items.push({ text: "this file type can be read but not changed", warn: false });
  }
  return items;
}

function statusPart(item, index) {
  const parts = [];
  if (index > 0) {
    const pipe = document.createElement("span");
    pipe.className = "can-pipe";
    pipe.setAttribute("aria-hidden", "true");
    parts.push(pipe);
  }
  const span = document.createElement("span");
  span.textContent = item.text;
  if (item.warn) span.className = "status-warn";
  parts.push(span);
  return parts;
}

function renderStatus(items) {
  const key = JSON.stringify(items);
  if (key === statusKey) return;
  statusKey = key;
  el.statusbar.replaceChildren(...items.flatMap(statusPart));
}

function applyAvailability() {
  const image = state.image;
  const editable = isEditable();
  document.querySelectorAll("[data-control]").forEach((control) => {
    control.disabled = !editable;
  });
  el.chips.classList.toggle("is-disabled", !editable);
  if (pin && editable) pin.dragging.enable();
  if (pin && !editable) pin.dragging.disable();

  el.stripLocation.disabled = !editable;
  el.stripLocation.setAttribute("aria-pressed", String(state.strip === "location"));
  el.stripAll.disabled = !image || !image.writable || !image.can_strip_all;
  el.stripAllLabel.textContent = state.strip === "all" ? "keep metadata" : "remove all metadata";
  if (image && image.writable && !image.can_strip_all) el.stripAll.title = "Not available for RAW files";
  else el.stripAll.removeAttribute("title");
}

function refresh() {
  const rows = changedRows(changedKeys());
  for (const row of Object.keys(ROWS)) $(row).classList.toggle("is-changed", rows.includes(row));

  const count = pendingCount(rows);
  const saved = count > 0 && state.savedKey !== null && state.savedKey === pendingKey();
  const words = changeWords(count, saved);
  el.dot.classList.toggle("is-warn", count > 0 && !saved);
  el.dot.setAttribute("aria-label", words);
  el.download.disabled = !state.image || count === 0 || state.busy;
  el.reset.disabled = !state.image || state.busy;
  renderStatus(statusItems(words));
}

function syncScreen() {
  applyAvailability();
  refresh();
}

function say(text, warn = false) {
  state.message = { text, warn };
  refresh();
}

function edited() {
  state.message = null;
  syncScreen();
}

// ===== Waiting in line: asks the server while an upload or a download is pending =====

let queueTimer = 0;
let queueTurn = 0;

// How many jobs wait in line. Any failure counts as nobody waiting.
async function waitingCount() {
  try {
    const data = await requestJson(BUSY_URL);
    return data && typeof data.waiting === "number" ? data.waiting : 0;
  } catch {
    return 0;
  }
}

async function askQueue(normalText, turn) {
  const waiting = await waitingCount();
  if (turn !== queueTurn) return;
  say(waiting > 0 ? WAITING_TEXT : normalText);
  queueTimer = setTimeout(() => askQueue(normalText, turn), BUSY_POLL_MS);
}

function watchQueue(normalText) {
  stopWatchingQueue();
  const turn = queueTurn;
  queueTimer = setTimeout(() => askQueue(normalText, turn), BUSY_POLL_MS);
}

// An answer that comes back after this is dropped, it belongs to an older turn.
function stopWatchingQueue() {
  clearTimeout(queueTimer);
  queueTurn += 1;
}

// ===== Upload and first fill =====

async function openFile(file) {
  if (!file || state.busy) return;
  state.busy = true;
  say(READING_TEXT);
  watchQueue(READING_TEXT);
  const body = new FormData();
  body.append("file", file);
  body.append("last_modified", String(file.lastModified));
  let image = null;
  let failure = null;
  try {
    image = await requestJson("/api/upload", { method: "POST", body });
  } catch (error) {
    failure = error;
  }
  stopWatchingQueue();
  state.busy = false;
  if (failure) say(failure.message, true);
  else showImage(image);
}

function showImage(image) {
  state.image = image;
  state.strip = null;
  state.stash = null;
  state.message = null;

  el.workspace.classList.remove("is-empty");
  el.empty.hidden = true;
  el.side.hidden = false;
  el.fileName.textContent = "~/" + image.filename;
  el.query.value = "";
  closeResults();

  showPreview(image);
  showInfo(image.info || {});
  createMap();
  writeForm(serverToForm(image.fields || {}));
  state.initial = readForm();
  syncScreen();
}

function showPreview(image) {
  el.photo.hidden = true;
  el.noPreview.hidden = true;
  el.photo.alt = "Preview of " + image.filename;
  el.photo.src = "/api/preview/" + encodeURIComponent(image.id);
}

function infoRow(label, value) {
  const row = document.createElement("div");
  row.className = "field-row";
  const name = document.createElement("span");
  name.className = "can-label";
  name.textContent = label;
  const text = document.createElement("span");
  text.className = "value";
  text.textContent = asText(value);
  row.append(name, text);
  return row;
}

function showInfo(info) {
  const modified = formatModified(info.file_modified);
  el.modified.textContent = modified;
  el.modifiedRow.hidden = !modified;

  const rows = INFO_ROWS.filter(([key]) => asText(info[key]).trim()).map(([key, label]) => infoRow(label, info[key]));
  el.infoBody.replaceChildren(...rows);
  el.infoCount.textContent = String(rows.length);
  el.infoWindow.hidden = rows.length === 0;
}

// ===== Map and pin =====

function createMap() {
  if (map) {
    map.invalidateSize();
    return;
  }
  if (typeof L === "undefined") return;
  map = L.map("map", { worldCopyJump: true }).setView(WORLD_VIEW.center, WORLD_VIEW.zoom);
  L.tileLayer(TILE_URL, { maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
  map.on("click", (event) => {
    if (isEditable()) movePoint(event.latlng.wrap(), false);
  });
}

function pinIcon() {
  return L.divIcon({ className: "", html: '<div class="pin"></div>', iconSize: [12, 12], iconAnchor: [6, 6] });
}

function placePin(point) {
  if (!map) return;
  if (pin) {
    pin.setLatLng([point.lat, point.lng]);
    return;
  }
  pin = L.marker([point.lat, point.lng], { draggable: isEditable(), icon: pinIcon(), keyboard: false }).addTo(map);
  pin.on("dragend", () => movePoint(pin.getLatLng().wrap(), false));
}

function removePin() {
  if (!pin) return;
  pin.remove();
  pin = null;
}

function parseBounded(text, limit) {
  const trimmed = text.trim();
  if (trimmed === "") return null;
  const number = Number(trimmed);
  return Number.isFinite(number) && Math.abs(number) <= limit ? number : NaN;
}

// The point typed in the lat / long fields, or null while they do not hold a valid pair.
function readPoint() {
  const lat = parseBounded(inputs.latitude.value, 90);
  const lng = parseBounded(inputs.longitude.value, 180);
  return Number.isFinite(lat) && Number.isFinite(lng) ? { lat, lng } : null;
}

function centreOn(point) {
  if (map) map.setView([point.lat, point.lng], Math.max(map.getZoom(), PLACE_ZOOM));
}

// Puts pin, map view and place name in step with the lat / long fields.
function showLocation() {
  const point = readPoint();
  if (point) {
    placePin(point);
    centreOn(point);
  } else {
    removePin();
    if (map) map.setView(WORLD_VIEW.center, WORLD_VIEW.zoom);
  }
  updatePlace();
}

// The user set the place on the map or picked a search result.
function movePoint(point, recentre) {
  inputs.latitude.value = point.lat.toFixed(5);
  inputs.longitude.value = point.lng.toFixed(5);
  placePin(point);
  if (recentre) centreOn(point);
  locationEdited();
}

// The user typed in the lat / long fields.
function coordinatesTyped() {
  const point = readPoint();
  const cleared = !inputs.latitude.value.trim() && !inputs.longitude.value.trim();
  if (point) {
    placePin(point);
    if (map) map.panTo([point.lat, point.lng]);
  } else if (cleared) {
    removePin();
  }
  locationEdited();
}

// Any new location value takes back a pending "remove location".
function locationEdited() {
  if (state.strip === "location") state.strip = null;
  updatePlace();
  edited();
}

// ===== Place name in the window bar =====

function pointKey(point) {
  return point ? point.lat.toFixed(5) + "," + point.lng.toFixed(5) : "";
}

function fileHasLocation() {
  return typeof (state.image.fields || {}).latitude === "number";
}

function updatePlace() {
  clearTimeout(placeTimer);
  const point = readPoint();
  if (!point) {
    el.place.textContent = fileHasLocation() ? "" : "no location in this file";
    return;
  }
  el.place.textContent = "";
  placeTimer = setTimeout(() => lookUpPlace(point), PLACE_LOOKUP_DELAY_MS);
}

async function lookUpPlace(point) {
  let name = "";
  try {
    const data = await requestJson("/api/reverse?lat=" + point.lat + "&lon=" + point.lng);
    name = asText(data && data.name).toLowerCase();
  } catch {
    name = "";
  }
  if (pointKey(point) === pointKey(readPoint())) el.place.textContent = name;
}

// ===== Place search: suggestions while typing, full search on Enter or the search button =====

let suggestTimer = 0;
let suggestTurn = 0;

function suggestSoon() {
  clearTimeout(suggestTimer);
  suggestTurn += 1;
  const turn = suggestTurn;
  const query = el.query.value.trim();
  if (query.length < SUGGEST_MIN_LETTERS || !isEditable()) {
    closeResults();
    return;
  }
  suggestTimer = setTimeout(() => suggestPlaces(query, turn), SUGGEST_DELAY_MS);
}

// Shows suggestions only if the user has not typed on since this request left.
async function suggestPlaces(query, turn) {
  let places = [];
  try {
    places = await requestJson("/api/suggest?q=" + encodeURIComponent(query));
  } catch {
    places = [];
  }
  if (turn !== suggestTurn) return;
  if (Array.isArray(places) && places.length) showResults(places.slice(0, 5));
  else closeResults();
}

async function searchPlace() {
  clearTimeout(suggestTimer);
  suggestTurn += 1;
  const query = el.query.value.trim();
  if (!query || !isEditable()) return;
  try {
    const places = await requestJson("/api/geocode?q=" + encodeURIComponent(query));
    showResults(Array.isArray(places) ? places.slice(0, 5) : []);
  } catch (error) {
    closeResults();
    say(error.message, true);
  }
}

function resultRow(place) {
  const row = document.createElement("button");
  row.type = "button";
  row.className = "can-row result";
  const label = document.createElement("span");
  label.className = "can-row-label";
  const caret = document.createElement("span");
  caret.className = "can-caret";
  label.append(caret, asText(place.name));
  row.append(label);
  row.addEventListener("click", () => choosePlace(place));
  return row;
}

function noResultLine() {
  const line = document.createElement("div");
  line.className = "can-empty";
  line.textContent = "no place found";
  return line;
}

function showResults(places) {
  const rows = places.length ? places.map(resultRow) : [noResultLine()];
  el.results.replaceChildren(...rows);
  el.results.hidden = false;
}

function closeResults() {
  el.results.hidden = true;
  el.results.replaceChildren();
}

function choosePlace(place) {
  closeResults();
  movePoint({ lat: Number(place.latitude), lng: Number(place.longitude) }, true);
  inputs.latitude.focus();
}

// ===== Keywords =====

function chip(word) {
  const item = document.createElement("span");
  item.className = "chip";
  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "×";
  remove.title = "Remove";
  remove.setAttribute("aria-label", "Remove " + word);
  remove.setAttribute("data-control", "");
  remove.disabled = !isEditable();
  remove.addEventListener("click", () => removeKeyword(word));
  item.append(word, remove);
  return item;
}

function renderChips() {
  el.chips.querySelectorAll(".chip").forEach((item) => item.remove());
  el.keyword.before(...state.keywords.map(chip));
}

function addKeywords(text) {
  const words = text.split(",").map((word) => word.trim()).filter(Boolean);
  for (const word of words) {
    if (!state.keywords.includes(word)) state.keywords.push(word);
  }
  el.keyword.value = "";
  renderChips();
  edited();
}

function removeKeyword(word) {
  state.keywords = state.keywords.filter((kept) => kept !== word);
  renderChips();
  el.keyword.focus();
  edited();
}

// ===== Remove and reset =====

function removeLocation() {
  state.strip = "location";
  writeForm({ ...readForm(), latitude: "", longitude: "", altitude: "" });
  edited();
}

function toggleStripAll() {
  if (state.strip === "all") {
    state.strip = state.stash.strip;
    writeForm(state.stash.form);
    state.stash = null;
  } else {
    state.stash = { form: readForm(), strip: state.strip };
    state.strip = "all";
    writeForm(EMPTY_FORM);
  }
  closeResults();
  edited();
}

function resetAll() {
  state.strip = null;
  state.stash = null;
  writeForm(serverToForm(state.image.fields || {}));
  closeResults();
  edited();
}

// ===== Download =====

function coordinateProblem() {
  const lat = parseBounded(inputs.latitude.value, 90);
  const lng = parseBounded(inputs.longitude.value, 180);
  if (Number.isNaN(lat)) return "latitude must be a number from -90 to 90";
  if (Number.isNaN(lng)) return "longitude must be a number from -180 to 180";
  if ((lat === null) !== (lng === null)) return "enter both latitude and longitude";
  return "";
}

// The value of one field as the server expects it. An emptied field is null.
function fieldValue(key, form) {
  if (key === "keywords") return form.keywords.length ? form.keywords : null;
  const text = form[key].trim();
  if (text === "") return null;
  if (LOCATION_FIELDS.includes(key)) return Number(text);
  if (key === "taken") return text.length === 16 ? text + ":00" : text.slice(0, 19);
  return text;
}

function buildPayload() {
  if (state.strip === "all") return { fields: {}, strip: "all" };
  const form = readForm();
  const keys = new Set(changedKeys());
  if (keys.has("latitude") || keys.has("longitude")) keys.add("latitude").add("longitude");
  if (state.strip === "location") LOCATION_FIELDS.forEach((key) => keys.delete(key));
  const fields = {};
  for (const key of keys) fields[key] = fieldValue(key, form);
  return { fields, strip: state.strip };
}

function fallbackName() {
  const name = state.image.filename;
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(0, dot) + "_edited" + name.slice(dot) : name + "_edited";
}

function downloadName(response) {
  const header = response.headers.get("Content-Disposition") || "";
  const encoded = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1].trim());
    } catch {
      return fallbackName();
    }
  }
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(header);
  return plain ? plain[1].trim() : fallbackName();
}

function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

async function downloadCopy() {
  if (state.busy) return;
  const problem = coordinateProblem();
  if (problem) {
    say(problem, true);
    return;
  }
  state.busy = true;
  say(WRITING_TEXT);
  watchQueue(WRITING_TEXT);
  let name = "";
  let failure = null;
  try {
    const response = await request("/api/apply/" + encodeURIComponent(state.image.id), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildPayload()),
    });
    name = downloadName(response);
    saveBlob(await response.blob(), name);
  } catch (error) {
    failure = error;
  }
  stopWatchingQueue();
  state.busy = false;
  if (failure) say(failure.message || GENERIC_ERROR, true);
  else {
    state.savedKey = pendingKey();
    // The one moment we ask: right after the tool did its job.
    document.body.classList.add("has-downloaded");
    say("downloaded " + name);
  }
}

// ===== Windows =====

function toggleWindow(button) {
  const win = button.closest(".can-window");
  const minimised = win.classList.toggle("is-minimised");
  button.setAttribute("aria-expanded", String(!minimised));
  button.textContent = minimised ? "+" : "−";
  if (!minimised && map && win.contains(map.getContainer())) map.invalidateSize();
}

// ===== Wiring =====

function paintIcons() {
  document.querySelectorAll("[data-icon]").forEach((icon) => {
    icon.className = ICONS[icon.dataset.icon];
  });
}

function hasFiles(event) {
  return Boolean(event.dataTransfer) && Array.from(event.dataTransfer.types).includes("Files");
}

function bindDrop() {
  let depth = 0;
  const setDragging = (on) => document.body.classList.toggle("is-dragging", on);
  document.addEventListener("dragenter", (event) => {
    if (!hasFiles(event)) return;
    depth += 1;
    setDragging(true);
  });
  document.addEventListener("dragleave", (event) => {
    if (!hasFiles(event)) return;
    depth = Math.max(0, depth - 1);
    setDragging(depth > 0);
  });
  document.addEventListener("dragover", (event) => {
    if (hasFiles(event)) event.preventDefault();
  });
  document.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    depth = 0;
    setDragging(false);
    openFile(event.dataTransfer.files[0]);
  });
}

function bindOpen() {
  const choose = () => el.file.click();
  el.open.addEventListener("click", choose);
  el.dropzone.addEventListener("click", choose);
  el.file.addEventListener("change", () => {
    openFile(el.file.files[0]);
    el.file.value = "";
  });
  el.photo.addEventListener("load", () => {
    el.photo.hidden = false;
  });
  el.photo.addEventListener("error", () => {
    el.noPreview.hidden = false;
  });
}

function bindFields() {
  for (const key of Object.keys(inputs)) {
    let handler = edited;
    if (key === "latitude" || key === "longitude") handler = coordinatesTyped;
    if (key === "altitude") handler = locationEdited;
    inputs[key].addEventListener("input", handler);
    inputs[key].addEventListener("change", handler);
  }
}

function bindKeywords() {
  el.keyword.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    addKeywords(el.keyword.value);
  });
  el.keyword.addEventListener("input", () => {
    if (el.keyword.value.includes(",")) addKeywords(el.keyword.value);
  });
  el.keyword.addEventListener("change", () => {
    if (el.keyword.value.trim()) addKeywords(el.keyword.value);
  });
}

function bindSearch() {
  el.search.addEventListener("click", searchPlace);
  el.query.addEventListener("input", suggestSoon);
  el.query.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      searchPlace();
    }
    if (event.key === "Escape") closeResults();
  });
}

function bindActions() {
  el.reset.addEventListener("click", resetAll);
  el.download.addEventListener("click", downloadCopy);
  el.stripLocation.addEventListener("click", removeLocation);
  el.stripAll.addEventListener("click", toggleStripAll);
  document.querySelectorAll("[data-min]").forEach((button) => {
    button.addEventListener("click", () => toggleWindow(button));
  });
}

function bindLimits() {
  const dialog = document.getElementById("limits");
  document.getElementById("limits-open").addEventListener("click", () => dialog.showModal());
  document.getElementById("limits-close").addEventListener("click", () => dialog.close());
  // A click on the dark area around the window closes it too.
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
}

function start() {
  paintIcons();
  fillOffsets();
  bindDrop();
  bindOpen();
  bindFields();
  bindKeywords();
  bindSearch();
  bindActions();
  bindLimits();
  syncScreen();
}

start();
