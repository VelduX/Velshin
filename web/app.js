const TILE_BASE = "https://act-webstatic.hoyoverse.com/map_manage/map";
const AREA_NAMES = {
  1: "Mondstadt", 2: "Liyue", 3: "Inazuma", 4: "Sumeru",
  8: "Fontaine", 11: "Natlan", 13: "Nod-Krai", 16: "Snezhnaya",
};
const COLORS = {
  17: "#d8d8d8", 44: "#5aa7ff", 45: "#b67cff", 46: "#ffc83d", 269: "#ff6fae",
  5: "#5fe0c0", 6: "#e6b34a", 194: "#b98cff", 403: "#7ed957",
  508: "#4fb6ff", 626: "#ff6b4a", 694: "#d7dcff", 833: "#9fefff", 141: "#e5484d", 357: "#8ff0ff",
};
const PUZZLE_COLOR = "#f39a3d";
const KIND_TITLES = {
  chest: "Sandıklar", oculus: "Oculi", puzzle: "Bulmaca sandıkları",
  waypoint: "Işınlanma ve yapılar", enemy: "Moblar", specialty: "Yöresel ürünler",
  material: "Toplanabilir eşyalar", ore: "Madenler", wood: "Odunlar", fishing: "Balıkçılık",
  animal: "Hayvanlar", experience: "Deneyim ve Mora", special: "Özel eşyalar",
  landmark: "Önemli yerler", investigation: "Araştırma", guide: "Rehber",
};
const KIND_ORDER = Object.keys(KIND_TITLES);
const TRACKED_KINDS = new Set(["chest", "oculus", "puzzle"]);
const DEFAULT_EXTRA_ON = new Set([2, 3, 154]);  // statues, teleport waypoints, domains
const FILTER_STORAGE_KEY = "teyvat-disabled";
const CLUSTER_CELL = 64;  // screen pixels
const CLUSTER_SIZE = 19;
const MAX_ZOOM = 2;
const TEYVAT_MAP_ID = 2;
const POLL_MS = 1500;
const POSITION_POLL_MS = 500;
const FOLLOW_PAUSE_MS = 15000;
const PANEL_INSET = 404;
const NEARBY_RADIUS = 400;
const NEARBY_LIMIT = 8;
const REGION_TINTS = {
  1: "#2f6f6a", 2: "#7a5a23", 3: "#59387d", 4: "#2f6b3a",
  8: "#26547f", 11: "#8a3b24", 13: "#4e4a8a", 16: "#3f7f93",
};

const state = {
  maps: {},
  mapId: null,
  collected: new Set(),
  account: { oculi: {}, chests: {}, exploration: [] },
  rev: 0,
  pendingAdd: new Set(),
  pendingRemove: new Set(),
  disabled: new Set(),
  settings: {},
  mode: "pan",
  undo: [],
  stroke: null,
  lastPaint: null,
  position: null,
  followPausedUntil: 0,
  selected: null,
  filterText: "",
};

const $ = (id) => document.getElementById(id);
const map = L.map("map", { crs: L.CRS.Simple, zoomControl: false, attributionControl: false, zoomSnap: 1, zoomAnimation: false });
let tiles = null;
const iconImages = {};

// One canvas for every pin. Zoomed out, pins merge into clusters showing an icon and a count.
const PinLayer = L.Layer.extend({
  onAdd(target) {
    this.canvas = L.DomUtil.create("canvas", "pin-canvas", target.getContainer());
    this.ctx = this.canvas.getContext("2d");
    this.points = [];
    this.clusters = new Map();
    this.drawn = [];
    this.dirty = true;
    target.on("move zoom resize viewreset moveend zoomend", this.schedule, this);
    this.schedule();
  },

  schedule() {
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = null;
      this.draw();
    });
  },

  invalidate() {
    this.dirty = true;
    this.schedule();
  },

  rebuild() {
    const rank = (p) => (state.collected.has(p.id) ? 0 : 1);
    this.points = allPoints(state.maps[state.mapId]).filter(isVisible).sort((a, b) => rank(a) - rank(b));
    this.clusters.clear();
    this.dirty = false;
  },

  clustersFor(zoom) {
    if (this.clusters.has(zoom)) return this.clusters.get(zoom);
    const cell = CLUSTER_CELL / 2 ** zoom;
    const cells = new Map();
    this.points.forEach((point) => {
      const key = `${Math.floor(point.x / cell)}:${Math.floor(point.y / cell)}`;
      if (!cells.has(key)) cells.set(key, { x: 0, y: 0, total: 0, open: 0, labels: new Map(), points: [] });
      const group = cells.get(key);
      const open = isOpen(point.id);
      group.x += point.x;
      group.y += point.y;
      group.total += 1;
      group.points.push(point);
      if (open) group.open += 1;
      group.labels.set(point.labelId, (group.labels.get(point.labelId) ?? 0) + (open ? 1000 : 1));
    });
    const list = [...cells.values()].map((group) => ({
      ...group,
      x: group.x / group.total,
      y: group.y / group.total,
      labelId: [...group.labels].sort((a, b) => b[1] - a[1])[0][0],
    }));
    this.clusters.set(zoom, list);
    return list;
  },

  drawIcon(point, x, y, size, alpha, color) {
    const { ctx } = this;
    const image = iconImages[point.labelId];
    ctx.globalAlpha = alpha;
    ctx.beginPath();
    ctx.arc(x, y, size, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(13, 16, 22, .86)";
    ctx.fill();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = color;
    ctx.stroke();
    if (image?.complete && image.naturalWidth) {
      const side = size * 1.7;
      ctx.drawImage(image, x - side / 2, y - side / 2, side, side);
    }
    ctx.globalAlpha = 1;
  },

  drawPins(scale, origin, width, height) {
    const mapData = state.maps[state.mapId];
    this.points.forEach((point) => {
      const x = origin.x + point.x * scale;
      const y = origin.y + point.y * scale;
      if (x < -state.settings.pinSize || y < -state.settings.pinSize || x > width + state.settings.pinSize || y > height + state.settings.pinSize) return;
      const done = state.collected.has(point.id);
      const alpha = done ? 0.3 : 1;
      const size = done ? state.settings.pinSize - 3 : state.settings.pinSize;
      this.drawIcon(point, x, y, size, alpha, colorOf(mapData, point.labelId));
      this.drawn.push({ point, x, y, size: state.settings.pinSize });
    });
  },

  drawClusters(zoom, scale, origin, width, height) {
    const { ctx } = this;
    const mapData = state.maps[state.mapId];
    this.clustersFor(zoom).forEach((cluster) => {
      const x = origin.x + cluster.x * scale;
      const y = origin.y + cluster.y * scale;
      if (x < -CLUSTER_SIZE || y < -CLUSTER_SIZE || x > width + CLUSTER_SIZE || y > height + CLUSTER_SIZE) return;
      const color = colorOf(mapData, cluster.labelId);
      this.drawn.push({ cluster, x, y, size: CLUSTER_SIZE, point: cluster.total === 1 ? cluster.points[0] : null });
      if (cluster.total === 1) {
        const [point] = cluster.points;
        const done = state.collected.has(point.id);
        this.drawIcon(point, x, y, state.settings.pinSize, done ? 0.3 : 1, color);
        return;
      }
      this.drawIcon({ labelId: cluster.labelId }, x, y, CLUSTER_SIZE, cluster.open ? 1 : 0.4, color);
      const text = String(cluster.open || cluster.total);
      ctx.font = "600 11px Inter, Segoe UI, sans-serif";
      const badge = Math.max(ctx.measureText(text).width + 8, 17);
      ctx.fillStyle = cluster.open ? "#e8c67c" : "#59606e";
      ctx.beginPath();
      ctx.roundRect(x + 5, y - 22, badge, 16, 8);
      ctx.fill();
      ctx.fillStyle = cluster.open ? "#1b1407" : "#d7dbe3";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(text, x + 5 + badge / 2, y - 13.5);
    });
  },

  drawPlayer(scale, origin) {
    if (!state.position) return;
    const { ctx } = this;
    const x = origin.x + state.position.x * scale;
    const y = origin.y + state.position.y * scale;
    ctx.beginPath();
    ctx.arc(x, y, 15, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(73, 209, 125, .28)";
    ctx.fill();
    ctx.beginPath();
    ctx.arc(x, y, 8, 0, Math.PI * 2);
    ctx.fillStyle = "#49d17d";
    ctx.fill();
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#fff";
    ctx.stroke();
  },

  draw() {
    if (this.dirty) this.rebuild();
    const { x: width, y: height } = map.getSize();
    const ratio = window.devicePixelRatio || 1;
    if (this.canvas.width !== width * ratio || this.canvas.height !== height * ratio) {
      this.canvas.width = width * ratio;
      this.canvas.height = height * ratio;
      this.canvas.style.width = `${width}px`;
      this.canvas.style.height = `${height}px`;
    }
    const { ctx } = this;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const zoom = map.getZoom();
    const scale = 2 ** zoom;
    const origin = map.latLngToContainerPoint(toLatLng(0, 0));
    this.drawn = [];
    if (zoom <= state.settings.clusterZoom) this.drawClusters(zoom, scale, origin, width, height);
    else this.drawPins(scale, origin, width, height);
    this.drawPlayer(scale, origin);
  },

  hit(containerPoint) {
    for (let i = this.drawn.length - 1; i >= 0; i -= 1) {
      const item = this.drawn[i];
      if (Math.hypot(item.x - containerPoint.x, item.y - containerPoint.y) <= item.size) return item;
    }
    return null;
  },
});

const pins = new PinLayer();

const OfficialTiles = L.TileLayer.extend({
  getTileUrl(coords) {
    const res = coords.z === 0 ? "P0" : `N${-coords.z}`;
    return `${this.options.base}/${coords.x}_${coords.y}_${res}.webp`;
  },
});

const toLatLng = (x, y) => L.latLng(-y, x);
const labelOf = (mapData, labelId) => mapData.labels[labelId];
const colorOf = (mapData, labelId) => COLORS[labelId] ?? PUZZLE_COLOR;
const pointFields = ([id, labelId, x, y, area, sub]) => ({ id, labelId, x, y, area, sub });
const allPoints = (mapData) => mapData.points.concat(mapData.extra);

function isFiltered(labelId) {
  return state.disabled.has(labelId);
}

function isOpen(id) {
  return !state.collected.has(id);
}

function isVisible(point) {
  return !isFiltered(point.labelId) && !(state.settings.hideCollected && !isOpen(point.id));
}

function loadIcons(labels) {
  Object.entries(labels).forEach(([id, label]) => {
    if (iconImages[id] || !label.icon) return;
    const image = new Image();
    image.onload = () => pins.schedule();
    image.src = label.icon;
    iconImages[id] = image;
  });
}

function refreshMarker() {
  pins.invalidate();
}

function refreshAllMarkers() {
  pins.invalidate();
}

function saveFilters() {
  try {
    localStorage.setItem(FILTER_STORAGE_KEY, JSON.stringify([...state.disabled]));
  } catch {
    // the filter choice is only a convenience
  }
  sendOverlayExtra();
}

function sendOverlayExtra() {
  // the game already draws waypoints, statues and domains on its minimap
  const teyvat = state.maps[TEYVAT_MAP_ID];
  if (!teyvat) return;
  const ids = [...new Set(teyvat.extra.map((p) => p.labelId))]
    .filter((id) => !state.disabled.has(id) && teyvat.labels[id].kind !== "waypoint")
    .sort((a, b) => a - b);
  if (JSON.stringify(ids) === JSON.stringify(state.settings.overlayExtra ?? [])) return;
  saveSettings({ overlayExtra: ids });
}

function applyOverlayExtra() {
  // the overlay's filter panel can change these in game, so the saved setting decides, not this browser
  const teyvat = state.maps[TEYVAT_MAP_ID];
  if (!teyvat || !state.settings.overlayExtra) return;
  const on = new Set(state.settings.overlayExtra);
  new Set(teyvat.extra.map((p) => p.labelId)).forEach((id) => {
    if (teyvat.labels[id].kind === "waypoint") return;
    if (on.has(id)) state.disabled.delete(id);
    else state.disabled.add(id);
  });
}

function loadFilters() {
  try {
    const stored = JSON.parse(localStorage.getItem(FILTER_STORAGE_KEY));
    if (stored) state.disabled = new Set(stored);
    return Boolean(stored);
  } catch {
    return false;
  }
}

function setCollected(id, value) {
  if (state.collected.has(id) === value) return false;
  if (value) {
    state.collected.add(id);
    state.pendingAdd.add(id);
    state.pendingRemove.delete(id);
  } else {
    state.collected.delete(id);
    state.pendingRemove.add(id);
    state.pendingAdd.delete(id);
  }
  refreshMarker(id);
  return true;
}

function commit(changes) {
  if (changes.length) state.undo.push(changes);
  renderStats();
  scheduleSave();
}

function undo() {
  const changes = state.undo.pop();
  if (!changes) return;
  changes.forEach(({ id, value }) => setCollected(id, !value));
  renderStats();
  scheduleSave();
}

function trackRev(rev) {
  if (rev === state.rev + 1) state.rev = rev;
}

function showServerError(message) {
  $("serverError").textContent = message;
  $("serverError").hidden = !message;
}

let saveTimer = null;
function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveNow, 300);
}

async function saveNow() {
  clearTimeout(saveTimer);
  const add = [...state.pendingAdd];
  const remove = [...state.pendingRemove];
  if (!add.length && !remove.length) return;
  state.pendingAdd.clear();
  state.pendingRemove.clear();
  const body = JSON.stringify({ add, remove });
  try {
    const response = await fetch("/api/marks", { method: "POST", body, keepalive: body.length < 60000 });
    if (!response.ok) throw new Error(response.status);
    trackRev((await response.json()).rev);
    showServerError("");
  } catch {
    add.forEach((id) => state.pendingRemove.has(id) || state.pendingAdd.add(id));
    remove.forEach((id) => state.pendingAdd.has(id) || state.pendingRemove.add(id));
    showServerError(t("İşaretler kaydedilemedi. Sunucuyu start.bat ile yeniden aç."));
  }
}

async function saveAccount() {
  const response = await fetch("/api/account", { method: "PUT", body: JSON.stringify(state.account) });
  trackRev((await response.json()).rev);
}

function applyProgress(progress) {
  const changed = new Set([...state.collected, ...progress.collected]);
  state.collected = new Set(progress.collected);
  state.account = { ...state.account, ...progress.account };
  state.rev = progress.rev;
  changed.forEach(refreshMarker);
}

async function poll() {
  try {
    const route = await fetch("/api/route").then((r) => r.json());
    if (route.rev !== state.rev && !state.pendingAdd.size && !state.pendingRemove.size) {
      applyProgress(await fetch("/api/progress").then((r) => r.json()));
      renderStats();
    }
    renderRoute(route);
  } catch {
    showServerError(t("Sunucuya ulaşılamıyor."));
  }
}

function loadMap(mapId) {
  state.mapId = mapId;
  const mapData = state.maps[mapId];
  const { meta } = mapData;
  if (tiles) tiles.remove();

  const full = L.latLngBounds(toLatLng(0, meta.totalSize[1]), toLatLng(meta.totalSize[0], 0));
  const [padX, padY] = meta.padding;
  const [width, height] = meta.originalSize;
  const content = L.latLngBounds(toLatLng(padX, padY + height), toLatLng(padX + width, padY));

  const minZoom = meta.minZoom - 1;  // one step below the smallest tiles, so all of Teyvat fits
  map.setMinZoom(minZoom);
  map.setMaxZoom(MAX_ZOOM);
  tiles = new OfficialTiles("", {
    base: `${TILE_BASE}/${mapId}/${meta.version}`,
    bounds: full,
    minZoom,
    minNativeZoom: meta.minZoom,
    maxZoom: MAX_ZOOM,
    maxNativeZoom: meta.maxZoom,
    noWrap: true,
  }).addTo(map);
  map.fitBounds(content, { paddingTopLeft: [panelInset(), 0] });
  loadIcons(mapData.labels);
  closePoint();

  refreshAllMarkers();
  renderFilters();
  renderStats();
}

function stateLabel(id) {
  if (state.collected.has(id)) return t("Toplandı");
  return t("Açık");
}

function renderPointCard() {
  const point = state.selected;
  if (!point) return;
  $("pointState").textContent = stateLabel(point.id);
  $("pointToggle").textContent = state.collected.has(point.id) ? t("İşareti kaldır") : t("Topladım");
}

async function openPoint(point) {
  const label = labelOf(state.maps[state.mapId], point.labelId);
  state.selected = point;
  $("pointCard").hidden = false;
  $("pointIcon").src = label.icon ?? "";
  $("pointName").textContent = label.name;
  $("pointImage").style.backgroundImage = "";
  $("pointImage").hidden = false;
  $("pointText").textContent = "";
  renderPointCard();
  const response = await fetch(`/api/point/${state.mapId}/${point.id}`);
  if (state.selected !== point || !response.ok) return;
  const info = await response.json();
  $("pointText").textContent = info.content;
  $("pointImage").hidden = !info.img;
  if (info.img) $("pointImage").style.backgroundImage = `url("${info.img}")`;
}

function closePoint() {
  state.selected = null;
  $("pointCard").hidden = true;
}

function togglePoint() {
  const { id } = state.selected;
  const value = !state.collected.has(id);
  setCollected(id, value);
  commit([{ id, value }]);
}

const POSITION_TEXT = {
  off: "Konum kapalı",
  waiting: "Oyun bekleniyor",
  searching: "Konum aranıyor",
  hidden: "Oyun görünmüyor",
  menu: "Menü açık",
  "no-mosaic": "Harita eksik",
  "no-packages": "Paket eksik",
};

function renderPosition(position) {
  if (position.admin !== undefined) $("adminWarning").hidden = position.admin;
  if (position.stale !== undefined) $("updateNotice").hidden = !position.stale;
  if (position.version && $("versionLabel")) $("versionLabel").textContent = `${t("Sürüm")} v${position.version}`;
  const rel = position.release;
  if (rel && $("releaseNotice")) {
    $("releaseNotice").hidden = !rel.available;
    if (rel.available) $("releaseText").textContent = t("Yeni sürüm hazır: v{0}", rel.latest);
  }
  if (position.notice && position.notice !== renderPosition.notice) showToast(position.notice);
  renderPosition.notice = position.notice;
  if (position.overlay !== undefined && position.overlay !== state.settings.overlayOn) {
    state.settings.overlayOn = position.overlay;
    showSettings();
  }
  if (position.share !== undefined) $("shareToggle").checked = position.share;
  $("positionChip").dataset.status = position.status;
  $("positionText").textContent = t(position.status === "tracking" ? "Canlı konum" : POSITION_TEXT[position.status] ?? "");
  const onMap = position.map ?? TEYVAT_MAP_ID;  // the Chasm's mines and the other separate maps have their own
  if (position.status === "tracking" && state.settings.follow && onMap !== state.mapId && state.maps[onMap]) {
    $("mapSelect").value = onMap;
    loadMap(onMap);
  }
  if (position.x == null || state.mapId !== onMap) {
    if (state.position) pins.schedule();
    state.position = null;
    return renderNearby();
  }
  state.position = position;
  if (state.settings.follow && state.mode === "pan" && position.status === "tracking" && Date.now() > state.followPausedUntil) {
    map.panTo(toLatLng(position.x, position.y), { animate: true, duration: 0.3 });
  }
  pins.schedule();
  renderNearby();
}

function renderNearby() {
  const box = $("nearby");
  box.replaceChildren();
  if (!state.position) {
    $("nearbyHint").textContent = t("Oyun açık ve odaktayken burada listelenir.");
    return;
  }
  const mapData = state.maps[state.mapId];
  const { x, y } = state.position;
  const close = mapData.points
    .filter((p) => isOpen(p.id) && !isFiltered(p.labelId))
    .map((p) => ({ point: p, distance: Math.hypot(p.x - x, p.y - y) }))
    .filter((entry) => entry.distance <= NEARBY_RADIUS)
    .sort((a, b) => a.distance - b.distance)
    .slice(0, NEARBY_LIMIT);
  $("nearbyHint").textContent = close.length ? "" : t("Yakınında açık nokta yok.");
  close.forEach(({ point, distance }) => {
    const label = labelOf(mapData, point.labelId);
    const row = document.createElement("button");
    row.className = "nearby-item";
    const icon = document.createElement("img");
    icon.src = label.icon;
    icon.alt = "";
    const name = document.createElement("span");
    name.textContent = label.name;
    const meters = document.createElement("span");
    meters.textContent = `${Math.round(distance)} m`;
    row.append(icon, name, meters);
    row.addEventListener("click", () => openPoint(point));
    box.append(row);
  });
}

async function pollPosition() {
  try {
    renderPosition(await fetch("/api/position").then((r) => r.json()));
  } catch {
    renderPosition({ status: "off" });
  }
}

const panelInset = () => (state.settings.panelOpen ? PANEL_INSET : 0);

function showSettings() {
  document.querySelectorAll("[data-setting]").forEach((control) => {
    const value = state.settings[control.dataset.setting];
    if (control.type === "checkbox") control.checked = value;
    else control.value = value;
  });
  showKeys();
  if (state.settings.bubbleFace) $("bubbleFacePreview").src = faceUrl(state.settings.bubbleFace);
  $("followButton").classList.toggle("active", state.settings.follow);
  document.body.classList.toggle("panel-closed", !state.settings.panelOpen);
  $("panelToggle").textContent = state.settings.panelOpen ? "‹" : "›";
  $("panelToggle").title = t(state.settings.panelOpen ? "Paneli kapat (P)" : "Paneli aç (P)");
}

const KEY_ACTIONS = ["keyInteract", "keyDone", "keySkip", "keyBack", "keyOverlay", "keyCard", "keyMenu", "keyFollow"];
const RESTART_TIMEOUT = 30000;
const KEY_NAMES = {
  19: "Pause", 20: "Caps", 45: "Insert", 46: "Delete", 144: "Num Lock", 145: "Scroll Lock",
  186: ";", 187: "=", 188: ",", 189: "-", 190: ".", 191: "/", 192: "`", 219: "[", 220: "\\", 221: "]", 222: "'",
};

async function loadBackups() {
  const backups = await fetch("/api/backups").then((r) => r.json()).catch(() => []);
  const list = $("backupList");
  list.replaceChildren(...backups.map((backup) => {
    const option = document.createElement("option");
    option.value = backup.name;
    const when = new Date(backup.time * 1000).toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const before = backup.name.includes("geri-yuklemeden-once") ? ` (${t("geri yüklemeden önce")})` : "";
    option.textContent = t("{0} · {1} işaret", when, backup.collected) + before;
    return option;
  }));
  if (!backups.length) list.append(new Option(t("Henüz yedek yok"), ""));
  $("restoreBackup").disabled = !backups.length;
}

async function restoreBackup() {
  const name = $("backupList").value;
  if (!name || !confirm(t("İşaretlerin ve rotan bu yedekteki hâline dönsün mü? Şimdiki hâli de yedeklenir."))) return;
  const response = await fetch("/api/backups/restore", { method: "POST", body: JSON.stringify({ name }) });
  if (!response.ok) return showToast(t("Yedek bulunamadı."));
  applyProgress(await fetch("/api/progress").then((r) => r.json()));
  renderStats();
  loadBackups();
  showToast(t("Yedek geri yüklendi."));
}

async function restartApp() {
  const started = await fetch("/api/position").then((r) => r.json()).then((p) => p.started);
  showToast(t("Yeniden başlatılıyor…"));
  await fetch("/api/restart", { method: "POST" }).catch(() => {});
  const deadline = Date.now() + RESTART_TIMEOUT;
  while (Date.now() < deadline) {
    await new Promise((done) => setTimeout(done, 500));
    const position = await fetch("/api/position").then((r) => r.json()).catch(() => null);
    if (position && position.started !== started) return location.reload();
  }
  showToast(t("Yeniden başlatılamadı. Uygulamayı kapatıp aç."));
}

function keyName(code) {
  if (KEY_NAMES[code]) return KEY_NAMES[code];
  if (code >= 112 && code <= 135) return `F${code - 111}`;
  if (code >= 96 && code <= 105) return `Num ${code - 96}`;
  return String.fromCharCode(code);
}

function showKeys() {
  document.querySelectorAll("[data-key]").forEach((button) => {
    if (button !== capturingKey) button.textContent = keyName(state.settings[button.dataset.key]);
  });
}

let capturingKey = null;

function captureKey(button) {
  capturingKey = button;
  button.textContent = t("Tuşa bas...");
  button.classList.add("capturing");
}

function finishCapture(event) {
  const button = capturingKey;
  capturingKey = null;
  button.classList.remove("capturing");
  event.preventDefault();
  event.stopPropagation();
  const used = KEY_ACTIONS.find((key) => key !== button.dataset.key && state.settings[key] === event.keyCode);
  if (event.key === "Escape") return showKeys();
  if (used) showToast(t("Bu tuş başka bir işe atanmış."));
  else saveSettings({ [button.dataset.key]: event.keyCode });
  return showKeys();
}

function saveSettings(changes) {
  Object.assign(state.settings, changes);
  showSettings();
  pins.invalidate();
  return fetch("/api/settings", { method: "PUT", body: JSON.stringify(changes) });
}

function showToast(text) {
  const toast = $("toast");
  toast.textContent = text;
  toast.hidden = false;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => { toast.hidden = true; }, 2500);
}

function findPlayer() {
  if (!state.position) {
    showToast(t("Konum bu haritada bulunamadı. Oyunu görünür tut."));
    return false;
  }
  state.followPausedUntil = 0;
  map.setView(toLatLng(state.position.x, state.position.y), state.settings.followZoom);
  return true;
}

function toggleFollow() {
  const follow = !state.settings.follow;
  saveSettings({ follow });
  if (follow) findPlayer();
}

function setTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((tab) => { tab.hidden = tab.id !== `tab-${name}`; });
  const isBuilds = name === "builds";
  const stage = $("buildsStage");
  if (stage) stage.hidden = !isBuilds;
  const toolbar = document.querySelector(".toolbar");
  if (toolbar) toolbar.hidden = isBuilds;
  if (isBuilds && !state.settings.akashaUid) {
    fetch("/api/settings").then((r) => r.json()).then((s) => {
      if (s?.akashaUid) {
        state.settings.akashaUid = s.akashaUid;
        if ($("akashaUid")) $("akashaUid").value = s.akashaUid;
        if (!state.akasha) loadAkasha(false);
      }
    }).catch(() => {});
  }
  if (isBuilds && !state.akasha && state.settings.akashaUid) loadAkasha(false);
  else if (isBuilds) renderBuilds();
  if (isBuilds) loadInventory();
}

function setMode(mode) {
  state.mode = mode;
  const painting = mode !== "pan";
  document.querySelectorAll(".modes button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  $("map").classList.toggle("painting", painting);
  if (painting) map.dragging.disable();
  else map.dragging.enable();
  $("brushCursor").hidden = true;
  $("brushCursor").classList.toggle("erase", mode === "erase");
}

function paintAt(containerPoint) {
  const radius = Number($("brushSize").value);
  const value = state.mode === "brush";
  const scale = 2 ** map.getZoom();
  const origin = map.latLngToContainerPoint(toLatLng(0, 0));
  state.maps[state.mapId].points.forEach((point) => {
    if (!isVisible(point) || (value ? state.collected.has(point.id) : isOpen(point.id))) return;
    const distance = Math.hypot(origin.x + point.x * scale - containerPoint.x, origin.y + point.y * scale - containerPoint.y);
    if (distance > radius) return;
    setCollected(point.id, value);
    state.stroke.push({ id: point.id, value });
  });
}

// The browser merges fast mouse moves, so fill the gap between events.
function paintTo(containerPoint) {
  const from = state.lastPaint;
  const step = Number($("brushSize").value) / 2;
  const count = Math.max(Math.ceil(from.distanceTo(containerPoint) / step), 1);
  for (let i = 1; i <= count; i += 1) {
    const t = i / count;
    paintAt(L.point(from.x + (containerPoint.x - from.x) * t, from.y + (containerPoint.y - from.y) * t));
  }
  state.lastPaint = containerPoint;
}

function moveBrushCursor(event) {
  const cursor = $("brushCursor");
  const size = Number($("brushSize").value) * 2;
  cursor.hidden = false;
  cursor.style.width = cursor.style.height = `${size}px`;
  cursor.style.left = `${event.clientX}px`;
  cursor.style.top = `${event.clientY}px`;
}

map.on("mousedown", (e) => {
  if (state.mode === "pan" || e.originalEvent.button !== 0) return;
  state.stroke = [];
  state.lastPaint = e.containerPoint;
  paintAt(e.containerPoint);
});

map.on("mousemove", (e) => {
  if (state.mode === "pan") return;
  moveBrushCursor(e.originalEvent);
  if (state.stroke) paintTo(e.containerPoint);
});

map.on("mouseout", () => {
  $("brushCursor").hidden = true;
  $("hoverTip").hidden = true;
});

function hoverText(item) {
  const mapData = state.maps[state.mapId];
  if (item.point) return labelOf(mapData, item.point.labelId).name;
  const names = [...item.cluster.labels.keys()].slice(0, 3).map((id) => labelOf(mapData, id).name);
  const more = item.cluster.labels.size > 3 ? ` +${item.cluster.labels.size - 3}` : "";
  return t("{0} nokta: {1}", item.cluster.total, names.join(", ") + more);
}

map.on("mousemove", (e) => {
  const tip = $("hoverTip");
  const item = state.mode === "pan" ? pins.hit(e.containerPoint) : null;
  $("map").style.cursor = item ? "pointer" : "";
  tip.hidden = !item;
  if (!item) return;
  tip.textContent = hoverText(item);
  tip.style.left = `${e.originalEvent.clientX + 14}px`;
  tip.style.top = `${e.originalEvent.clientY + 14}px`;
});

map.on("click", (e) => {
  if (state.mode !== "pan") return;
  const item = pins.hit(e.containerPoint);
  if (!item) return;
  if (item.point) openPoint(item.point);
  else map.setView(toLatLng(item.cluster.x, item.cluster.y), Math.min(map.getZoom() + 1, state.settings.clusterZoom + 1));
});

document.addEventListener("mouseup", (e) => {
  if (!state.stroke) return;
  paintTo(map.mouseEventToContainerPoint(e));
  const stroke = state.stroke;
  state.stroke = null;
  commit(stroke);
});

function areaGroups(mapData) {
  const groups = new Map();
  mapData.points.forEach((point) => {
    if (isFiltered(point.labelId)) return;
    const key = AREA_NAMES[point.area] ? point.area : 0;
    if (!groups.has(key)) groups.set(key, { key, name: AREA_NAMES[key] ?? (mapData.meta.id === 2 ? t("Diğer") : mapData.meta.name), points: [] });
    groups.get(key).points.push(point);
  });
  return [...groups.values()].sort((a, b) => a.key - b.key);
}

function markArea(group) {
  const open = group.points.filter((p) => !state.collected.has(p.id));
  if (!open.length) return;
  if (!confirm(t("{0}: {1} işaretsiz nokta \"toplandı\" olarak işaretlensin mi?", group.name, open.length))) return;
  const changes = open.map((p) => {
    setCollected(p.id, true);
    return { id: p.id, value: true };
  });
  commit(changes);
}

async function startRoute(group) {
  const ids = group.points.filter((p) => isOpen(p.id)).map((p) => p.id);
  if (!ids.length) {
    $("routeStatus").textContent = t("{0}: rotaya girecek açık nokta yok.", group.name);
    return;
  }
  await saveNow();
  setTab("route");
  $("routeStatus").textContent = t("Rota hesaplanıyor...");
  const response = await fetch("/api/route", { method: "POST", body: JSON.stringify({ mapId: state.mapId, ids }) });
  renderRoute(await response.json());
  if (state.settings.overlayMini) fetch("/api/mini", { method: "POST" });
}

async function routeAction(path, body) {
  await fetch(path, { method: "POST", body: body && JSON.stringify(body) });
  poll();
}

function renderRoute(route) {
  $("routeButtons").hidden = !route.active;
  $("routeProgress").hidden = !route.active;
  if (!route.active) {
    if ($("routeStatus").textContent !== t("Rota hesaplanıyor...")) $("routeStatus").textContent = t("Keşif sekmesinde bir bölgenin Rota düğmesine bas.");
    return;
  }
  $("routeProgress").firstElementChild.style.width = `${(route.index / route.total) * 100}%`;
  const next = route.stops[0];
  $("routeStatus").textContent = next
    ? `${route.index + 1} / ${route.total}: ${next.name}`
    : t("Rota bitti ({0} nokta).", route.total);
}

function regionArt(name) {
  const entry = state.account.exploration.find((e) => e.name === name);
  return entry?.cover || entry?.background || null;
}

function renderSummary() {
  const { points } = state.maps[state.mapId];
  const done = points.filter((p) => state.collected.has(p.id)).length;
  $("sumDone").textContent = done;
  $("sumOpen").textContent = points.length - done;
}

function renderRegions() {
  const box = $("regions");
  box.replaceChildren();
  areaGroups(state.maps[state.mapId]).forEach((group) => {
    const done = group.points.filter((p) => state.collected.has(p.id)).length;
    const total = group.points.length;
    const row = document.createElement("div");
    row.className = "region";
    row.style.setProperty("--tint", REGION_TINTS[group.key] ?? "#27303f");

    const art = regionArt(group.name);
    if (art) {
      const image = document.createElement("img");
      image.className = "region-art";
      image.src = art;
      image.alt = "";
      row.append(image);
    }

    const content = document.createElement("div");
    content.className = "region-content";
    const head = document.createElement("div");
    head.className = "region-head";
    const name = document.createElement("button");
    name.className = "region-name";
    name.textContent = group.name;
    name.addEventListener("click", () => {
      map.fitBounds(L.latLngBounds(group.points.map((p) => toLatLng(p.x, p.y))), { paddingTopLeft: [panelInset(), 0] });
    });
    const count = document.createElement("span");
    count.className = "region-count";
    count.textContent = `${done} / ${total}`;
    head.append(name, count);

    const bar = document.createElement("div");
    bar.className = "bar";
    const fill = document.createElement("div");
    fill.style.width = `${total ? (done / total) * 100 : 0}%`;
    bar.append(fill);

    const links = document.createElement("div");
    links.className = "region-links";
    const routeLink = document.createElement("button");
    routeLink.textContent = t("Rota");
    routeLink.addEventListener("click", () => startRoute(group));
    const all = document.createElement("button");
    all.textContent = t("Tümünü topladım");
    all.addEventListener("click", () => markArea(group));
    links.append(routeLink, all);

    content.append(head, bar, links);
    row.append(content);
    box.append(row);
  });
}

function oculusTotals() {
  const totals = new Map();
  Object.values(state.maps).forEach((mapData) => {
    mapData.points.forEach((point) => {
      if (labelOf(mapData, point.labelId).kind !== "oculus") return;
      if (!totals.has(point.labelId)) {
        totals.set(point.labelId, { name: labelOf(mapData, point.labelId).name, total: 0, marked: 0 });
      }
      const row = totals.get(point.labelId);
      row.total += 1;
      if (state.collected.has(point.id)) row.marked += 1;
    });
  });
  return totals;
}

// Owning every oculus of an element proves all of its pins are collected.
function markCompleteOculi() {
  const totals = oculusTotals();
  const changes = [];
  Object.values(state.maps).forEach((mapData) => {
    mapData.points.forEach((point) => {
      if (labelOf(mapData, point.labelId).kind !== "oculus") return;
      if (!(state.account.oculi[point.labelId] >= totals.get(point.labelId).total)) return;
      if (setCollected(point.id, true)) changes.push({ id: point.id, value: true });
    });
  });
  commit(changes);
  return changes.length;
}

function renderOculi() {
  const table = $("oculi");
  const focused = document.activeElement?.dataset?.label;
  table.replaceChildren();
  const head = table.insertRow();
  ["", "Harita", "Sende", "Eksik", "İşaretsiz"].forEach((text) => {
    const th = document.createElement("th");
    th.textContent = text && t(text);
    head.append(th);
  });
  [...oculusTotals()].sort((a, b) => a[0] - b[0]).forEach(([labelId, row]) => {
    const owned = state.account.oculi[labelId];
    const tr = table.insertRow();
    const nameCell = tr.insertCell();
    nameCell.title = row.name;
    const icon = document.createElement("img");
    icon.src = Object.values(state.maps).find((m) => m.labels[labelId]).labels[labelId].icon;
    icon.alt = "";
    nameCell.append(icon, row.name.replace("culus", "."));
    tr.insertCell().textContent = row.total;

    const input = document.createElement("input");
    input.type = "number";
    input.min = 0;
    input.max = row.total;
    input.dataset.label = labelId;
    input.value = owned ?? "";
    input.addEventListener("change", () => {
      state.account.oculi[labelId] = input.value === "" ? undefined : Number(input.value);
      saveAccount();
      markCompleteOculi();
    });
    tr.insertCell().append(input);

    const missing = tr.insertCell();
    missing.className = "missing";
    missing.textContent = owned === undefined ? "–" : Math.max(row.total - owned, 0);
    tr.insertCell().textContent = row.total - row.marked;
    if (String(labelId) === focused) input.focus();
  });
}

function renderExploration() {
  const box = $("exploration");
  box.replaceChildren();
  state.account.exploration.forEach(({ name, explored }) => {
    const row = document.createElement("div");
    const label = document.createElement("span");
    label.textContent = name;
    const value = document.createElement("span");
    value.textContent = t("%{0}", explored);
    row.append(label, value);
    box.append(row);
  });
}

function renderStats() {
  renderSummary();
  renderRegions();
  renderOculi();
  renderPointCard();
}

function filterLabels(mapData) {
  const present = new Set(allPoints(mapData).map((p) => p.labelId));
  const counts = new Map();
  allPoints(mapData).forEach((p) => counts.set(p.labelId, (counts.get(p.labelId) ?? 0) + 1));
  return { present, counts };
}

function renderFilters() {
  const mapData = state.maps[state.mapId];
  const box = $("filters");
  const openGroups = new Set([...box.querySelectorAll("details[open]")].map((d) => d.dataset.kind));
  box.replaceChildren();
  const { present, counts } = filterLabels(mapData);
  const search = state.filterText.toLocaleLowerCase(locale());
  KIND_ORDER.forEach((kind) => {
    const ids = [...present].filter((id) => labelOf(mapData, id).kind === kind);
    const shown = ids.filter((id) => labelOf(mapData, id).name.toLocaleLowerCase(locale()).includes(search));
    if (!shown.length) return;
    const group = document.createElement("details");
    group.className = "filter-group";
    group.dataset.kind = kind;
    group.open = Boolean(search) || openGroups.has(kind) || (!box.dataset.ready && TRACKED_KINDS.has(kind));

    const summary = document.createElement("summary");
    const masterBox = document.createElement("input");
    masterBox.type = "checkbox";
    masterBox.checked = ids.some((id) => !state.disabled.has(id));
    masterBox.addEventListener("click", (e) => e.stopPropagation());
    masterBox.addEventListener("change", () => {
      ids.forEach((id) => (masterBox.checked ? state.disabled.delete(id) : state.disabled.add(id)));
      saveFilters();
      renderFilters();
      refreshAllMarkers();
      renderStats();
    });
    const title = document.createElement("span");
    title.textContent = t(KIND_TITLES[kind]);
    const total = document.createElement("span");
    total.className = "filter-count";
    total.textContent = ids.reduce((sum, id) => sum + counts.get(id), 0).toLocaleString(locale());
    summary.append(masterBox, title, total);

    const items = document.createElement("div");
    items.className = "filter-grid";
    shown.sort((a, b) => labelOf(mapData, a).name.localeCompare(labelOf(mapData, b).name)).forEach((id) => {
      const label = labelOf(mapData, id);
      const item = document.createElement("button");
      item.className = "filter-item";
      item.classList.toggle("off", state.disabled.has(id));
      item.title = `${label.name} (${counts.get(id)})`;
      const icon = document.createElement("img");
      icon.src = label.icon;
      icon.alt = "";
      icon.loading = "lazy";
      const name = document.createElement("span");
      name.textContent = label.name;
      item.append(icon, name);
      item.addEventListener("click", () => {
        if (state.disabled.has(id)) state.disabled.delete(id);
        else state.disabled.add(id);
        item.classList.toggle("off", state.disabled.has(id));
        masterBox.checked = ids.some((other) => !state.disabled.has(other));
        saveFilters();
        refreshAllMarkers();
        renderStats();
      });
      items.append(item);
    });
    group.append(summary, items);
    box.append(group);
  });
  box.dataset.ready = "1";
}

async function copyExportCode() {
  const code = await fetch("/appsample-export.js").then((r) => r.text());
  await navigator.clipboard.writeText(code);
  $("copyExport").textContent = t("Kopyalandı");
}

async function importAppsample(file) {
  $("appsampleStatus").textContent = t("Aktarılıyor, 30 saniye kadar sürebilir...");
  try {
    const { ids } = JSON.parse(await file.text());
    if (!Array.isArray(ids)) throw new Error(t("Bu dosya beklenen biçimde değil."));
    const response = await fetch("/api/appsample/import", { method: "POST", body: JSON.stringify({ ids }) });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error);
    $("appsampleStatus").textContent = t("{0} nokta toplandı olarak aktarıldı, {1} tanesi eşleşmedi.", body.count, body.unmatched);
    await poll();
  } catch (error) {
    $("appsampleStatus").textContent = error.message;
  }
}

async function importOfficial() {
  const button = $("importOfficial");
  button.disabled = true;
  $("importStatus").textContent = t("Okunuyor...");
  try {
    const response = await fetch("/api/official/import", { method: "POST" });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error);
    $("importStatus").textContent = body.count
      ? t("{0} işaret aktarıldı.", body.count)
      : t("Bu HoYoLAB hesabında işaret bulunamadı.");
    await poll();
  } catch (error) {
    $("importStatus").textContent = error.message;
  }
  button.disabled = false;
}

async function refreshAccount() {
  const button = $("refreshAccount");
  button.disabled = true;
  $("accountStatus").textContent = t("Çekiliyor...");
  try {
    const response = await fetch("/api/hoyolab", { method: "POST" });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error);
    state.account = body;
    $("accountStatus").textContent = t("Güncellendi.");
    markCompleteOculi();
    renderExploration();
  } catch (error) {
    $("accountStatus").textContent = error.message;
  }
  button.disabled = false;
}

function rankClass(topPct) {
  if (topPct <= 1.5) return "ak-rank-top1";
  if (topPct <= 6.0) return "ak-rank-top5";
  if (topPct <= 20.0) return "ak-rank-top20";
  return "ak-rank-other";
}

function fmtDelta(v, equipped) {
  if (equipped) return `<span class="delta-zero">${t("Takılı")} (0.0%)</span>`;
  if (v > 0.05) return `<span class="delta-pos">+${v.toFixed(1)}%</span>`;
  if (v < -0.05) return `<span class="delta-neg">${v.toFixed(1)}%</span>`;
  return `<span class="delta-zero">0.0%</span>`;
}

function escHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function loadAkasha(force = false) {
  const input = $("akashaUid");
  const uid = (input?.value || state.settings.akashaUid || "").replace(/\D/g, "");
  if (!uid) {
    $("akashaStatus").textContent = t("Başlamak için 9-10 haneli Genshin UID'ni gir.");
    renderBuilds();
    return;
  }
  if (input) input.value = uid;
  $("akashaFetch").disabled = true;
  $("akashaRefresh").disabled = true;
  $("akashaStatus").textContent = t("Enka & Akasha'dan çekiliyor...");
  try {
    const res = await fetch(`/api/akasha?uid=${encodeURIComponent(uid)}&force=${force ? 1 : 0}`);
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || "API error");
    state.akasha = body;
    state.settings.akashaUid = body.player?.uid || uid;
    if (!body.characters?.some((c) => c.id === state.akashaCharId)) {
      state.akashaCharId = body.characters?.[0]?.id ?? null;
    }
    $("akashaStatus").textContent = body.showcaseHidden
      ? t("Vitrin kapalı: Oyunda Profil > Karakter Vitrini > Detayları Göster aç.")
      : t("Güncellendi ({0} karakter).", body.characters.length);
    state.optResult = null;
    await loadInventory();
    renderBuilds();
  } catch (err) {
    $("akashaStatus").textContent = err.message;
  }
  $("akashaFetch").disabled = false;
  $("akashaRefresh").disabled = false;
}

state.inv = null;
state.optBuffs = new Set();
state.optSetMode = "any";
state.optMinEr = 100;
state.optAllowEq = true;
state.optResult = null;
let fastScanTimer = null;

async function loadInventory() {
  try {
    const inv = await fetch("/api/inventory").then((r) => r.json());
    state.inv = inv;
    renderInventorySidebar();
    if (inv.fastScan?.active && !fastScanTimer) {
      fastScanTimer = setInterval(loadInventory, 1200);
    } else if (!inv.fastScan?.active && fastScanTimer) {
      clearInterval(fastScanTimer);
      fastScanTimer = null;
    }
  } catch {}
}

function renderInventorySidebar() {
  const inv = state.inv;
  if (!inv) return;
  const srcParts = Object.entries(inv.bySource || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
  const statsEl = $("invStats");
  if (statsEl) statsEl.textContent = `${inv.totalArtifacts} Artifact · ${inv.totalWeapons} ${t("Silah")}` + (srcParts ? ` (${srcParts})` : "");
  const btn = $("invFastScan");
  if (btn) {
    const fs = inv.fastScan || {};
    btn.classList.toggle("scanning", !!fs.active);
    btn.textContent = fs.active
      ? t("Kaydı Durdur ({0} yakalandı · {1} yeni)", fs.captured || 0, fs.saved || 0)
      : t("15sn Hızlı Çanta Kaydı");
  }
}

async function toggleFastScan() {
  const active = !state.inv?.fastScan?.active;
  const res = await fetch("/api/inventory/fastscan", { method: "POST", body: JSON.stringify({ active }) }).then((r) => r.json()).catch(() => null);
  if (!res) return;
  await loadInventory();
  $("invStatus").textContent = active
    ? t("AÇIK: Oyunda Çanta (B) > Seviyeye Göre Sırala yapıp +20 parçalara hızlıca tıkla geç!")
    : t("Durduruldu: {0} yeni parça havuza eklendi.", res.fastScan?.saved || 0);
}

async function importHoyolabInv() {
  const btn = $("invHoyolab");
  btn.disabled = true;
  $("invStatus").textContent = t("HoYoLAB'dan tüm karakterler çekiliyor...");
  try {
    const res = await fetch("/api/inventory/hoyolab", { method: "POST" });
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || "Error");
    $("invStatus").textContent = t("{0} karakterden {1} yeni artifact havuza eklendi.", body.characters, body.addedArtifacts);
    await loadInventory();
    renderBuilds();
  } catch (err) {
    $("invStatus").textContent = err.message;
  }
  btn.disabled = false;
}

async function importGoodFile(file) {
  $("invStatus").textContent = t("GOOD JSON okunuyor...");
  try {
    const parsed = JSON.parse(await file.text());
    const res = await fetch("/api/inventory/good", { method: "POST", body: JSON.stringify(parsed) });
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || "Error");
    $("invStatus").textContent = t("{0} yeni artifact, {1} silah yüklendi.", body.addedArtifacts, body.weapons);
    await loadInventory();
    renderBuilds();
  } catch (err) {
    $("invStatus").textContent = err.message;
  }
}

async function runOptimize() {
  const ch = (state.akasha?.characters || []).find((c) => c.id === state.akashaCharId) || state.akasha?.characters?.[0];
  if (!ch) return;
  const btn = $("runOptBtn");
  if (btn) { btn.disabled = true; btn.textContent = t("Hesaplanıyor..."); }
  try {
    const res = await fetch("/api/optimize", {
      method: "POST",
      body: JSON.stringify({
        uid: state.akasha?.player?.uid || state.settings.akashaUid,
        characterId: ch.id,
        setMode: state.optSetMode,
        minEr: state.optMinEr,
        allowEquipped: state.optAllowEq,
        buffs: [...state.optBuffs],
      }),
    });
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || "Error");
    state.optResult = { charId: ch.id, ...body };
    renderBuilds();
  } catch (err) {
    showToast(err.message);
    if (btn) { btn.disabled = false; btn.textContent = t("En İyi Buildi Bul"); }
  }
}

function renderBuilds() {
  const data = state.akasha;
  const playerBox = $("akashaPlayer");
  const listEl = $("akashaCharList");
  const content = $("buildsContent");
  if (!content) return;
  if (!data || data.empty) {
    if (playerBox) playerBox.hidden = true;
    if (listEl) listEl.replaceChildren();
    content.innerHTML = `<div class="ak-empty"><h2>${t("Akasha & Build Analizi")}</h2><p>${t("Sol taraftan herkese açık Genshin UID'ni gir; Enka.Network + Akasha.cv üzerinden Top % sıralamanı, parça parça CV/RV% puanlarını, en zayıf artifact'ini ve hangi silah / main statın daha çok hasar verdiğini anında gör.")}</p></div>`;
    return;
  }
  const p = data.player || {};
  if (playerBox) {
    playerBox.hidden = false;
    playerBox.innerHTML = `<strong>${escHtml(p.nickname)}</strong><span class="ak-meta">AR ${p.ar}${p.abyss ? ` · Abyss ${escHtml(p.abyss)}` : ""}</span>`
      + (p.akashaBadges?.length ? `<span class="ak-tag">${escHtml(p.akashaBadges[0].desc)}: ${p.akashaBadges[0].count}</span>` : "");
  }
  const chars = data.characters || [];
  listEl.replaceChildren();
  chars.forEach((c) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ak-char-btn" + (c.id === state.akashaCharId ? " active" : "");
    const pill = c.akasha
      ? `<span class="ak-rank-pill ${rankClass(c.akasha.topPct)}">Top ${c.akasha.topPct}%</span>`
      : `<span class="ak-rank-pill ak-rank-other">${c.totalCv} CV</span>`;
    btn.innerHTML = `<img src="${escHtml(c.icon)}" alt=""><div class="ak-cinfo"><div class="ak-cname">${escHtml(c.name)}</div><div class="ak-csub">Lv.${c.level} · C${c.constellation} · ${c.totalCv} CV</div></div>${pill}`;
    btn.addEventListener("click", () => {
      state.akashaCharId = c.id;
      state.optResult = null;
      renderBuilds();
    });
    listEl.append(btn);
  });
  const ch = chars.find((c) => c.id === state.akashaCharId) || chars[0];
  if (!ch) {
    content.innerHTML = `<div class="ak-empty"><h2>${t("Karakter Vitrini Gizli")}</h2><p>${t("Oyunda Profil > Profili Düzenle > Karakter Detaylarını Göster seçeneğini açıp birkaç dakika sonra Yenile (↻) tuşuna bas.")}</p></div>`;
    return;
  }
  const ak = ch.akasha;
  const akPill = ak
    ? `<span class="ak-rank-pill ${rankClass(ak.topPct)}">Akasha Top ${ak.topPct}% (#${ak.rank.toLocaleString()} / ${ak.outOf.toLocaleString()})</span>`
    : `<span class="ak-rank-pill ak-rank-other">${t("Akasha sıralaması yok")}</span>`;
  const setsHtml = (ch.sets || []).map((s) => `<span class="ak-tag">${escHtml(s)}</span>`).join("");
  const akSub = ak ? `<span class="ak-tag">${escHtml(ak.name)}${ak.variant ? ` · ${escHtml(ak.variant)}` : ""}${ak.weapon ? ` · ${escHtml(ak.weapon)}` : ""}</span>` : "";

  const st = ch.stats;
  const statChips = [
    ["HP", st.hp.toLocaleString()],
    ["ATK", st.atk.toLocaleString()],
    ["DEF", st.def.toLocaleString()],
    ["CRIT Rate", `${st.cr}%`],
    ["CRIT DMG", `${st.cd}%`],
    ["ER%", `${st.er}%`],
    ["EM", st.em.toLocaleString()],
    [`${st.elemLabel} DMG`, `${st.elemDmg}%`],
  ].map(([k, v]) => `<div class="ak-stat-chip"><span>${escHtml(k)}</span><strong>${escHtml(v)}</strong></div>`).join("");

  const tipsHtml = (ch.tips || []).map((tp) => `<div class="ak-tip ${escHtml(tp.kind)}">${escHtml(tp.text)}</div>`).join("");

  const artsHtml = (ch.artifacts || []).map((a) => {
    const subs = (a.substats || []).map((s) => `<div class="ak-sub ${s.useful ? "useful" : ""}"><span>${escHtml(s.label)} +${s.value}${s.pct ? "%" : ""}</span><span class="sub-rv">${s.rv}%</span></div>`).join("");
    return `<div class="ak-art ${a.weakest ? "weakest" : ""}">
      <div class="ak-art-head">
        <img src="${escHtml(a.icon)}" alt="">
        <div class="ak-art-title">
          <div class="ak-art-slot">${escHtml(a.slotLabel)} · +${a.level}</div>
          <div class="ak-art-main">${escHtml(a.mainLabel)} ${a.mainVal}${a.mainPct ? "%" : ""}</div>
        </div>
      </div>
      <div class="ak-art-badges">
        <span class="cv-badge cv-${escHtml(a.tierId)}">${a.rvUseful}% RV · ${escHtml(t(a.tier))}</span>
        <span class="rv-badge">${a.cv} CV</span>
        ${a.weakest ? `<span class="weak-badge">${t("Önce değiştir")}</span>` : ""}
      </div>
      <div class="ak-subs">${subs}</div>
    </div>`;
  }).join("");

  const weaponRows = (ch.weaponCompare || []).map((w) => `<tr class="${w.equipped ? "equipped" : ""}">
    <td>${escHtml(w.name)} <span class="ak-meta">${w.rarity}★ R${w.refinement}</span></td>
    <td>${w.baseAtk}</td>
    <td>${escHtml(w.sub)}</td>
    <td>${w.stats.cr}/${w.stats.cd}</td>
    <td>${fmtDelta(w.deltaPct, w.equipped)}</td>
  </tr>`).join("");

  const slotTitles = { sands: "Sands", goblet: "Goblet", circlet: "Circlet" };
  const swapHtml = Object.entries(ch.mainSwaps || {}).map(([slot, rows]) => {
    const items = rows.map((r) => `<div class="ak-swap-row ${r.equipped ? "equipped" : ""}"><span>${escHtml(r.label)}</span>${fmtDelta(r.deltaPct, r.equipped)}</div>`).join("");
    return `<div class="ak-swap-slot"><h4>${slotTitles[slot] || slot}</h4>${items}</div>`;
  }).join("");

  // 1-Click Team-Buff Build Optimizer panel
  const buffsList = state.inv?.buffs || [
    { id: "bennett", label: "Bennett" }, { id: "furina", label: "Furina" },
    { id: "kazuha", label: "Kazuha" }, { id: "xilonen", label: "Xilonen" },
    { id: "zhongli", label: "Zhongli" }, { id: "pyro_res", label: "Pyro Res" },
    { id: "hydro_res", label: "Hydro Res" }, { id: "cryo_res", label: "Cryo Res" },
  ];
  const buffChips = buffsList.map((b) => `<button type="button" class="ak-buff-chip ${state.optBuffs.has(b.id) ? "active" : ""}" data-buff="${escHtml(b.id)}">${escHtml(b.label)}</button>`).join("");
  const poolSets = state.inv?.sets || [];
  const setOpts = [
    `<option value="any" ${state.optSetMode === "any" ? "selected" : ""}>${t("Set: Serbest (En Yüksek Hasar)")}</option>`,
    `<option value="4pc_current" ${state.optSetMode === "4pc_current" ? "selected" : ""}>${t("Set: Mevcut 4pc Koru")}</option>`,
    ...poolSets.map((sn) => `<option value="4pc:${escHtml(sn)}" ${state.optSetMode === `4pc:${sn}` ? "selected" : ""}>4pc ${escHtml(sn)}</option>`),
  ].join("");
  const erOpts = [100, 115, 130, 145, 160, 180, 200, 220].map((v) => `<option value="${v}" ${state.optMinEr === v ? "selected" : ""}>Min ER ≥ ${v}%</option>`).join("");

  let optResHtml = "";
  const opt = state.optResult && state.optResult.charId === ch.id ? state.optResult : null;
  if (opt) {
    if (!opt.best) {
      optResHtml = `<div class="ak-tip warn">${escHtml(opt.message || t("Uygun kombinasyon bulunamadı."))}</div>`;
    } else {
      const b = opt.best;
      const improved = b.deltaPct > 0.2;
      const bStats = b.stats;
      const optArts = (b.artifacts || []).map((a) => {
        const fCls = a.same ? "from-same" : (a.owner ? "from-char" : "from-bag");
        const subs = (a.substats || []).map((s) => `<div class="ak-sub ${s.useful ? "useful" : ""}"><span>${escHtml(s.label)} +${s.value}${s.pct ? "%" : ""}</span><span class="sub-rv">${s.rv}%</span></div>`).join("");
        return `<div class="ak-art">
          <div class="ak-art-head"><div class="ak-art-title">
            <div class="ak-art-slot">${escHtml(a.slotLabel)} · +${a.level} · ${escHtml(a.setName)}</div>
            <div class="ak-art-main">${escHtml(a.mainLabel)} ${a.mainVal}${a.mainPct ? "%" : ""}</div>
          </div></div>
          <div class="ak-art-badges">
            <span class="cv-badge cv-${escHtml(a.tierId)}">${a.rvUseful}% RV</span>
            <span class="rv-badge">${a.cv} CV</span>
            <span class="from-badge ${fCls}">${escHtml(a.fromLabel)}</span>
          </div>
          <div class="ak-subs">${subs}</div>
        </div>`;
      }).join("");
      optResHtml = `
        <div class="ak-opt-banner ${improved ? "" : "same"}">
          <span class="ak-opt-delta">${improved ? `+${b.deltaPct.toFixed(1)}% ${t("Hasar Artışı")}` : t("Mevcut buildin en iyisi (0.0%)")}</span>
          <span>CR ${bStats.cr}% / CD ${bStats.cd}% · ER ${bStats.er}% · EM ${bStats.em} · ${b.totalCv} CV</span>
          <span class="ak-tag">${(b.sets || []).map(escHtml).join(" + ") || "Rainbow"}</span>
          <span class="ak-meta">${opt.poolSize} ${t("parça")} · ${opt.elapsedMs} ms</span>
        </div>
        <div class="ak-arts-grid">${optArts}</div>`;
    }
  }

  content.innerHTML = `
    <div class="ak-hero">
      <img class="ak-hero-portrait" src="${escHtml(ch.icon)}" alt="">
      <div class="ak-hero-title">
        <h2>${escHtml(ch.name)} ${akPill}</h2>
        <div class="ak-hero-sub">
          <span class="ak-tag">Lv.${ch.level} · C${ch.constellation}</span>
          <span class="ak-tag">${escHtml(ch.weapon.name)} R${ch.weapon.refinement}</span>
          ${setsHtml}${akSub}
        </div>
      </div>
      <div class="ak-hero-scores">
        <div class="ak-score-box"><strong>${ch.totalCv}</strong><span>Total CV</span></div>
        <div class="ak-score-box"><strong>${ch.totalRv}%</strong><span>Useful RV</span></div>
      </div>
    </div>
    <div class="ak-stats-grid">${statChips}</div>
    ${tipsHtml ? `<div class="ak-tips">${tipsHtml}</div>` : ""}
    <div class="ak-opt-panel">
      <div class="ak-opt-head">
        <h3>${t("1-Tık Build Optimizer (Elindeki Tüm Parçalardan En İyisi)")}</h3>
        <span class="ak-meta">${state.inv ? `${state.inv.totalArtifacts} ${t("parça havuzda")}` : ""}</span>
      </div>
      <div class="ak-buffs">${buffChips}</div>
      <div class="ak-opt-controls">
        <select id="optSetMode">${setOpts}</select>
        <select id="optMinEr">${erOpts}</select>
        <label><input id="optAllowEq" type="checkbox" ${state.optAllowEq ? "checked" : ""}> ${t("Başka karakterlerden parça al")}</label>
        <button id="runOptBtn" class="primary" type="button">${t("En İyi Buildi Bul")}</button>
      </div>
      ${optResHtml}
    </div>
    <div class="ak-arts-grid">${artsHtml}</div>
    <div class="ak-opt-grid">
      <div class="ak-box">
        <h3>${t("Hangi Silah Daha İyi?")} (${escHtml(ch.scaling)} scaling · R1 5★ / R5 4★)</h3>
        <table class="ak-table">
          <thead><tr><th>${t("Silah")}</th><th>ATK</th><th>Substat</th><th>CR/CD</th><th>${t("Fark")}</th></tr></thead>
          <tbody>${weaponRows}</tbody>
        </table>
      </div>
      <div class="ak-box">
        <h3>${t("Main Stat Kıyaslayıcı")}</h3>
        ${swapHtml}
      </div>
    </div>`;

  content.querySelectorAll(".ak-buff-chip").forEach((b) => b.addEventListener("click", () => {
    const id = b.dataset.buff;
    if (state.optBuffs.has(id)) state.optBuffs.delete(id);
    else state.optBuffs.add(id);
    b.classList.toggle("active", state.optBuffs.has(id));
  }));
  $("optSetMode")?.addEventListener("change", (e) => { state.optSetMode = e.target.value; });
  $("optMinEr")?.addEventListener("change", (e) => { state.optMinEr = Number(e.target.value); });
  $("optAllowEq")?.addEventListener("change", (e) => { state.optAllowEq = e.target.checked; });
  $("runOptBtn")?.addEventListener("click", runOptimize);
}

const faceUrl = (icon) => `https://gi.yatta.moe/assets/UI/${icon}.png`;

async function loadFaces() {
  const faces = await fetch("/api/faces").then((r) => r.json()).catch(() => []);
  const select = $("bubbleFace");
  select.replaceChildren(...faces.map((face) => new Option(face.name, face.icon)));
  const current = state.settings.bubbleFace;
  if (current && !faces.some((face) => face.icon === current)) select.add(new Option(current, current));
}

async function start() {
  const [meta, progress, settings] = await Promise.all(["/data/meta.json", "/api/progress", "/api/settings"].map((u) => fetch(u).then((r) => r.json())));
  state.settings = settings;
  await setLanguage(settings.language);
  state.collected = new Set(progress.collected);
  state.account = { ...state.account, ...progress.account };
  state.rev = progress.rev;

  await Promise.all(meta.maps.map(async (mapMeta) => {
    const data = await fetch(`/data/map_${mapMeta.id}.json`).then((r) => r.json());
    const extra = await fetch(`/data/extra_${mapMeta.id}.json`).then((r) => r.json());
    state.maps[mapMeta.id] = {
      meta: mapMeta,
      labels: { ...data.labels, ...extra.labels },
      anchors: data.anchors,
      points: data.points.map(pointFields),
      extra: extra.points.map(pointFields),
    };
  }));
  if (!loadFilters()) {
    Object.values(state.maps).forEach((mapData) => {
      Object.keys(mapData.labels).forEach((id) => {
        if (!TRACKED_KINDS.has(mapData.labels[id].kind) && !DEFAULT_EXTRA_ON.has(Number(id))) state.disabled.add(Number(id));
      });
    });
  }
  await loadFaces();
  Object.assign(KEY_NAMES, await fetch("/api/keynames").then((r) => r.json()).catch(() => ({})));  // names on the user's layout
  showSettings();
  pins.addTo(map);
  applyOverlayExtra();  // set in game or on another page; changed here, saveFilters sends it back

  meta.maps.forEach((mapMeta) => $("mapSelect").add(new Option(mapMeta.name, mapMeta.id)));
  $("mapSelect").addEventListener("change", (e) => loadMap(Number(e.target.value)));
  document.querySelectorAll(".modes button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  $("undo").addEventListener("click", undo);
  $("akashaUid").value = state.settings.akashaUid || "";
  $("akashaFetch")?.addEventListener("click", () => loadAkasha(false));
  $("akashaRefresh")?.addEventListener("click", () => loadAkasha(true));
  $("akashaUid")?.addEventListener("keydown", (e) => { if (e.key === "Enter") loadAkasha(false); });
  $("invFastScan")?.addEventListener("click", toggleFastScan);
  $("invHoyolab")?.addEventListener("click", importHoyolabInv);
  $("invGoodFile")?.addEventListener("change", (e) => {
    if (e.target.files[0]) importGoodFile(e.target.files[0]);
    e.target.value = "";
  });
  $("invClear")?.addEventListener("click", async () => {
    await fetch("/api/inventory/clear", { method: "POST", body: "{}" });
    state.optResult = null;
    await loadInventory();
    renderBuilds();
  });
  $("refreshAccount").addEventListener("click", refreshAccount);
  $("importOfficial").addEventListener("click", importOfficial);
  $("copyExport").addEventListener("click", copyExportCode);
  $("appsampleFile").addEventListener("change", (e) => {
    if (e.target.files[0]) importAppsample(e.target.files[0]);
  });
  $("routeDone").addEventListener("click", () => routeAction("/api/route/step", { action: "done" }));
  $("routeSkip").addEventListener("click", () => routeAction("/api/route/step", { action: "skip" }));
  $("routeBack").addEventListener("click", () => routeAction("/api/route/step", { action: "back" }));
  $("routeStop").addEventListener("click", () => routeAction("/api/route/stop"));
  $("routeMini").addEventListener("click", () => fetch("/api/mini", { method: "POST" }));
  document.querySelectorAll(".restart").forEach((button) => button.addEventListener("click", restartApp));
  $("restoreBackup").addEventListener("click", restoreBackup);
  document.querySelector("[data-tab=settings]").addEventListener("click", loadBackups);
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
  $("pointClose").addEventListener("click", closePoint);
  $("pointToggle").addEventListener("click", togglePoint);
  document.querySelectorAll("[data-key]").forEach((button) => button.addEventListener("click", () => captureKey(button)));
  document.addEventListener("keydown", (e) => { if (capturingKey) finishCapture(e); }, true);
  $("followButton").addEventListener("click", toggleFollow);
  $("findButton").addEventListener("click", findPlayer);
  $("panelToggle").addEventListener("click", () => saveSettings({ panelOpen: !state.settings.panelOpen }));
  document.querySelectorAll("[data-setting]").forEach((control) => control.addEventListener("change", () => {
    const value = control.type === "checkbox" ? control.checked : control.dataset.text ? control.value : Number(control.value);
    const saved = saveSettings({ [control.dataset.setting]: value });
    if (control.dataset.setting === "language") saved.then((r) => r.ok && location.reload());
  }));
  $("shareToggle").addEventListener("change", () => fetch("/api/overlay/share", { method: "POST" }));
  $("toggleInGameMenu")?.addEventListener("click", () => fetch("/api/overlay/menu", { method: "POST" }));
  $("checkRelease")?.addEventListener("click", async () => {
    showToast(t("Güncelleme kontrol ediliyor…"));
    const info = await fetch("/api/update/check", { method: "POST" }).then((r) => r.json()).catch(() => null);
    if (!info) return showToast(t("Sunucuya ulaşılamıyor."));
    if (info.available) {
      $("releaseNotice").hidden = false;
      $("releaseText").textContent = t("Yeni sürüm hazır: v{0}", info.latest);
      showToast(t("Yeni sürüm hazır: v{0}", info.latest));
    } else {
      showToast(t("Zaten güncel (v{0}).", info.current));
    }
  });
  $("installRelease")?.addEventListener("click", async () => {
    const btn = $("installRelease");
    btn.disabled = true;
    showToast(t("Güncelleme indiriliyor, bitince yeniden açılacak…"));
    const res = await fetch("/api/update/install", { method: "POST" }).then((r) => r.json()).catch(() => ({ error: t("İndirme başarısız.") }));
    if (res.error) {
      showToast(res.error);
      btn.disabled = false;
    }
  });
  map.on("dragstart", () => { state.followPausedUntil = Date.now() + FOLLOW_PAUSE_MS; });
  $("filterSearch").addEventListener("input", (e) => {
    state.filterText = e.target.value;
    renderFilters();
  });
  document.addEventListener("keydown", (e) => {
    if (e.target.matches("input, select")) return;
    if (e.ctrlKey && e.key.toLowerCase() === "z") return undo();
    if (e.key.toLowerCase() === "p") return saveSettings({ panelOpen: !state.settings.panelOpen });
    if (e.key.toLowerCase() === "f") return findPlayer();
    const mode = { v: "pan", b: "brush", e: "erase" }[e.key.toLowerCase()];
    if (mode) setMode(mode);
  });
  window.addEventListener("beforeunload", saveNow);

  setMode("pan");
  renderExploration();
  loadMap(meta.maps[0].id);
  setInterval(poll, POLL_MS);
  setInterval(pollPosition, POSITION_POLL_MS);
  poll();
}

start();
