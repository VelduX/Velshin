"""Stitches the official Teyvat tiles into grayscale mosaics for minimap matching.

Underground floors and the separate maps go to data/layers, tried when the surface does not match.
"""
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

import paths
import tracker

TILE_BASE = "https://act-webstatic.hoyoverse.com/map_manage/map"
TILE_SIZE = 256
MAP_ID = 2
LEVELS = (  # tile level, map units per pixel, file
    ("N2", tracker.COARSE_SCALE, "mosaic_2.png"),
    ("N1", tracker.FINE_SCALE, "mosaic_fine_2.png"),
)
DATA_DIR = paths.DATA_DIR
LAYER_DIR = DATA_DIR / "layers"
LAYER_LEVEL = "N1"  # 2 map units per pixel, tracker.LAYER_SCALE
# Maps whose official art looks nothing like the minimap take AppSample's tiles, cut from the game's own map:
# the Frost Moon's official art is a sketch on a square grid and matched nowhere (2026-11-05). Tiles are numbered
# from the middle, y up, in web map degrees: at zoom 13 one degree (an AppSample unit, appsample.TRANSFORMS) is
# 2^13 * 256 / 360 pixels, measured on Teyvat with SIFT against the official art (5825.6).
SITE_TILES = {
    40: {"url": "https://game-cdn.appsample.com/gim/map-moon/rc3/13/tile-{x}_{y}.jpg", "x": (-16, 15), "y": (-9, 8),
         "zooms": [1.74]},  # the moon's official units are smaller than Teyvat's, so its minimap shows closer:
    # 1.7396 and 1.7423 on two frames with SIFT, both placed on the waypoint the player had just reached
}
SITE_PIXELS_PER_UNIT = 2 ** 13 * 256 / 360


def download(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
        return r.read()


def to_gray(raw):
    """Transparent parts turn black, which is also how the minimap shows what lies outside a floor."""
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None:
        return None
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[:, :, 3:] / 255
        image = (image[:, :, :3] * alpha).astype(np.uint8)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def fetch_tile(version, level, x, y, map_id=MAP_ID):
    return x, y, to_gray(download(f"{TILE_BASE}/{map_id}/{version}/{x}_{y}_{level}.webp"))


def stitch(entry, level, scale):
    cols = entry["totalSize"][0] // (TILE_SIZE * scale)
    rows = entry["totalSize"][1] // (TILE_SIZE * scale)
    mosaic = np.zeros((rows * TILE_SIZE, cols * TILE_SIZE), np.uint8)
    cells = [(x, y) for y in range(rows) for x in range(cols)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for x, y, tile in pool.map(lambda c: fetch_tile(entry["version"], level, *c, map_id=entry["id"]), cells):
            if tile is not None and tile.shape == (TILE_SIZE, TILE_SIZE):
                mosaic[y * TILE_SIZE:(y + 1) * TILE_SIZE, x * TILE_SIZE:(x + 1) * TILE_SIZE] = tile
    return mosaic


def build(teyvat, level, scale, name):
    mosaic = stitch(teyvat, level, scale)
    temp = DATA_DIR / f"{name}.tmp.png"
    cv2.imwrite(str(temp), mosaic)
    temp.replace(DATA_DIR / name)  # the tracker may be loading the old one
    print(f"Mozaik hazır: {mosaic.shape[1]}x{mosaic.shape[0]}")


def site_box(map_id):
    """(left, top) in map units and map units per pixel of a map stitched from AppSample's tiles."""
    import appsample

    x_scale, y_scale, x_offset, y_offset = appsample.TRANSFORMS[map_id]
    tiles = SITE_TILES[map_id]
    left = x_offset + tiles["x"][0] * TILE_SIZE / SITE_PIXELS_PER_UNIT * x_scale
    top = y_offset + (tiles["y"][1] + 1) * TILE_SIZE / SITE_PIXELS_PER_UNIT * y_scale
    return left, top, x_scale / SITE_PIXELS_PER_UNIT


def site_image(map_id):
    tiles = SITE_TILES[map_id]
    columns = range(tiles["x"][0], tiles["x"][1] + 1)
    rows = range(tiles["y"][1], tiles["y"][0] - 1, -1)  # the top row first
    mosaic = np.zeros((len(rows) * TILE_SIZE, len(columns) * TILE_SIZE), np.uint8)

    def fetch(cell):
        column, row = cell
        try:
            return cell, to_gray(download(tiles["url"].format(x=columns[column], y=rows[row])))
        except OSError:
            return cell, None
    cells = [(column, row) for row in range(len(rows)) for column in range(len(columns))]
    with ThreadPoolExecutor(max_workers=8) as pool:
        missing = 0
        for (column, row), tile in pool.map(fetch, cells):
            if tile is not None and tile.shape == (TILE_SIZE, TILE_SIZE):
                mosaic[row * TILE_SIZE:(row + 1) * TILE_SIZE, column * TILE_SIZE:(column + 1) * TILE_SIZE] = tile
            else:
                missing += 1
    if missing > len(cells) // 20:  # tried again on the next run
        raise OSError(f"{missing} tiles missing")
    scale = site_box(map_id)[2] / tracker.LAYER_SCALE
    return cv2.resize(mosaic, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def floor_image(floor):
    gray = to_gray(download(floor["url"]))
    left, top, right, bottom = floor["box"]
    size = (max(round((right - left) / tracker.LAYER_SCALE), 1), max(round((bottom - top) / tracker.LAYER_SCALE), 1))
    return cv2.resize(gray, size, interpolation=cv2.INTER_AREA)


def build_layers():
    """Only what is missing or changed is downloaded; a failed one is tried again next time."""
    meta = json.loads((DATA_DIR / "meta.json").read_text(encoding="utf8"))
    floors = json.loads((DATA_DIR / f"floors_{MAP_ID}.json").read_text(encoding="utf8"))
    wanted = [{"key": f"floor_{f['id']}", "map": MAP_ID, "floor": f["id"], "left": f["box"][0], "top": f["box"][1],
               "source": f["url"], "make": lambda f=f: floor_image(f)} for f in floors]
    wanted += [{"key": f"map_{m['id']}", "map": m["id"], "floor": None, "left": 0, "top": 0,
                "source": m["version"], "make": lambda m=m: stitch(m, LAYER_LEVEL, tracker.LAYER_SCALE)}
               for m in meta["maps"] if m["id"] != MAP_ID and m["id"] not in SITE_TILES]
    for map_id, tiles in SITE_TILES.items():
        left, top, _ = site_box(map_id)
        wanted.append({"key": f"map_{map_id}", "map": map_id, "floor": None, "left": round(left, 1), "top": round(top, 1),
                       "zooms": tiles["zooms"], "source": f"{tiles['url']} {SITE_PIXELS_PER_UNIT:.1f}", "make": lambda map_id=map_id: site_image(map_id)})
    LAYER_DIR.mkdir(exist_ok=True)
    manifest = LAYER_DIR / "layers.json"
    built = {e["key"]: e for e in json.loads(manifest.read_text(encoding="utf8"))} if manifest.exists() else {}
    todo = [e for e in wanted if built.get(e["key"], {}).get("source") != e["source"] or not (LAYER_DIR / f"{e['key']}.png").exists()]

    def make(entry):
        try:
            image = entry["make"]()
        except OSError:
            return None
        if image is None:
            return None
        cv2.imwrite(str(LAYER_DIR / f"{entry['key']}.png"), image)
        return entry["key"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        done = set(filter(None, pool.map(make, todo)))
    keep = [{key: value for key, value in e.items() if key != "make"} for e in wanted
            if e["key"] in done or (e["key"] in built and built[e["key"]]["source"] == e["source"])]
    names = {f"{e['key']}.png" for e in keep}
    for old in LAYER_DIR.glob("*.png"):
        if old.name not in names:
            old.unlink(missing_ok=True)
    temp = manifest.with_suffix(".tmp")
    temp.write_text(json.dumps(keep), encoding="utf8")
    temp.replace(manifest)
    if todo:
        print(f"Yeraltı katmanları: {len(done)}/{len(todo)} indirildi, toplam {len(keep)}")


def main(include_layers=True):
    """Builds what is missing, and the mosaics again when the official map changed: on 2026-11-10 HoYoLAB grew
    Teyvat northward and every pin moved 7492 units down, so a mosaic of the old map put the player that far off."""
    meta = json.loads((DATA_DIR / "meta.json").read_text(encoding="utf8"))
    teyvat = next(m for m in meta["maps"] if m["id"] == MAP_ID)
    stamp_file = DATA_DIR / f"mosaic_{MAP_ID}.json"
    stamp = {"version": teyvat["version"], "size": teyvat["totalSize"], "padding": teyvat["padding"]}
    built = json.loads(stamp_file.read_text(encoding="utf8")) if stamp_file.exists() else None
    for level, scale, name in LEVELS:
        if built != stamp or not (DATA_DIR / name).exists():
            build(teyvat, level, scale, name)
    stamp_file.write_text(json.dumps(stamp), encoding="utf8")
    if include_layers:
        build_layers()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    main()
