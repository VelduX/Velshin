const TILE_BASE = "https://act-webstatic.hoyoverse.com/map_manage/map";
const POLL_MS = 500;
const TARGET_ZOOM = -1;

const $ = (id) => document.getElementById(id);
const map = L.map("map", { crs: L.CRS.Simple, zoomControl: false, attributionControl: false, zoomSnap: 1 });
const overlay = L.layerGroup().addTo(map);
const toLatLng = (x, y) => L.latLng(-y, x);

const OfficialTiles = L.TileLayer.extend({
  getTileUrl(coords) {
    const res = coords.z === 0 ? "P0" : `N${-coords.z}`;
    return `${this.options.base}/${coords.x}_${coords.y}_${res}.webp`;
  },
});

let maps = {};
let tiles = null;
let shownMap = null;
let shownKey = null;
let currentTarget = null;
let currentDetail = "";
const labels = {};
const player = L.marker([0, 0], {
  interactive: false,
  zIndexOffset: 1000,
  icon: L.divIcon({ className: "player", iconSize: [14, 14] }),
});

async function loadLabels(mapId) {
  labels[mapId] ??= (await fetch(`/data/map_${mapId}.json`).then((r) => r.json())).labels;
  return labels[mapId];
}

function showDistance() {
  if (!currentTarget) return;
  const here = map.hasLayer(player) ? player.getLatLng() : null;
  const distance = here ? ` · ${Math.round(Math.hypot(here.lng - currentTarget.x, -here.lat - currentTarget.y))} m` : "";
  $("detail").textContent = currentDetail + distance;
}

async function showTargetDetails(route, target) {
  const label = Object.values(await loadLabels(route.mapId)).find((l) => l.name === target.name);
  $("icon").hidden = !label;
  if (label) $("icon").src = label.icon;
  const response = await fetch(`/api/point/${route.mapId}/${target.id}`);
  if (!response.ok || currentTarget !== target) return;
  const info = await response.json();
  $("photo").hidden = !info.img;
  if (info.img) $("photo").style.backgroundImage = `url("${info.img}")`;
  map.invalidateSize();
}

function showMap(mapId) {
  if (mapId === shownMap) return;
  shownMap = mapId;
  const meta = maps[mapId];
  if (tiles) tiles.remove();
  map.setMinZoom(meta.minZoom);
  map.setMaxZoom(2);
  tiles = new OfficialTiles("", {
    base: `${TILE_BASE}/${mapId}/${meta.version}`,
    bounds: L.latLngBounds(toLatLng(0, meta.totalSize[1]), toLatLng(meta.totalSize[0], 0)),
    minZoom: meta.minZoom,
    minNativeZoom: meta.minZoom,
    maxZoom: 2,
    maxNativeZoom: meta.maxZoom,
    noWrap: true,
  }).addTo(map);
}

function showRoute(route) {
  const key = route.active ? `${route.mapId}:${route.index}:${route.total}` : "none";
  if (key === shownKey) return;
  shownKey = key;
  overlay.clearLayers();
  if (route.keys) $("keys").textContent = route.keys;
  const target = route.active ? route.stops[0] : null;
  currentTarget = target;
  if (!target) {
    $("icon").hidden = true;
    $("photo").hidden = true;
    $("name").textContent = t(route.active ? "Rota bitti" : "Rota yok");
    $("detail").textContent = route.active ? t("{0} nokta", route.total) : t("Ana ekrandan bir bölge seç.");
    return;
  }

  showMap(route.mapId);
  const targetLatLng = toLatLng(target.x, target.y);
  $("name").textContent = target.name;
  currentDetail = `${route.index + 1} / ${route.total}${target.teleport ? ` · ${t("önce mavi noktaya ışınlan")}` : ""}`;
  showTargetDetails(route, target);

  route.stops.slice(1).forEach((stop) => {
    L.circleMarker(toLatLng(stop.x, stop.y), { radius: 4, color: "#10131a", weight: 1, fillColor: "#e8e6e0", fillOpacity: 0.8 }).addTo(overlay);
  });
  L.circleMarker(targetLatLng, { radius: 9, color: "#fff", weight: 3, fillColor: "#e0b96a", fillOpacity: 1 }).addTo(overlay);

  if (target.teleport) {
    const waypoint = toLatLng(target.teleport[0], target.teleport[1]);
    L.circleMarker(waypoint, { radius: 7, color: "#fff", weight: 2, fillColor: "#4fb6ff", fillOpacity: 1 }).addTo(overlay);
    map.fitBounds(L.latLngBounds([targetLatLng, waypoint]), { padding: [36, 36], maxZoom: TARGET_ZOOM });
  } else {
    map.setView(targetLatLng, TARGET_ZOOM);
  }
}

async function poll() {
  try {
    showRoute(await fetch("/api/route").then((r) => r.json()));
    const position = await fetch("/api/position").then((r) => r.json());
    if (position.status === "tracking" && shownMap === 2) {
      player.setLatLng(toLatLng(position.x, position.y));
      if (!map.hasLayer(player)) player.addTo(map);
    } else {
      player.remove();
    }
    showDistance();
  } catch {
    $("detail").textContent = t("Sunucuya ulaşılamıyor.");
  }
}

async function start() {
  const settings = await fetch("/api/settings").then((r) => r.json()).catch(() => ({}));
  await setLanguage(settings.language);
  const meta = await fetch("/data/meta.json").then((r) => r.json());
  maps = Object.fromEntries(meta.maps.map((m) => [m.id, m]));
  map.setView([0, 0], 0);
  setInterval(poll, POLL_MS);
  poll();
}

start();
