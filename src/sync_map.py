"""Downloads pins from the official HoYoLAB interactive map into data/.

No login needed: these endpoints are public. Run again after a game update.
"""
import json
import sys
import urllib.request
from pathlib import Path

import paths

API = "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc"
HEADERS = {"Referer": "https://act.hoyolab.com/", "User-Agent": "Mozilla/5.0"}
DATA_DIR = paths.DATA_DIR

MAP_IDS = [2, 7, 9, 34, 36, 37, 40]  # Teyvat, then the separate underground/special maps
FLOOR_MAP_ID = 2  # caves, ruins and Fontaine's lake bed are drawn as floors over Teyvat

CHEST_LABELS = {17, 44, 45, 46, 269}
OCULUS_LABELS = {5, 6, 194, 403, 508, 626, 694, 833, 141, 357}  # oculi, then Crimson Agate and Lumenspar, picked up the same way
PUZZLE_GROUP = "Puzzle Chest"
WAYPOINT_LABELS = {2, 3, 154}  # Statue of The Seven, Teleport Waypoint, Domain
EXTRA_KINDS = {
    "Waypoints": "waypoint", "Special Items": "special", "Local Specialties": "specialty",
    "Experience": "experience", "Enemies": "enemy", "Inventory / Materials": "material",
    "Fishing": "fishing", "Ores": "ore", "Animals": "animal", "Wood": "wood",
    "Landmarks": "landmark", "Investigation": "investigation", "Guide": "guide",
}


def write(path, text):
    """Whole files only: the running app may read them at any moment."""
    temp = path.with_suffix(".tmp")
    temp.write_text(text, encoding="utf8")
    temp.replace(path)


def get(path, map_id):
    url = f"{API}/{path}?map_id={map_id}&app_sn=ys_obc&lang=en-us"
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=90) as response:
        body = json.load(response)
    if body["retcode"] != 0:
        raise RuntimeError(f"{path} map {map_id}: {body['message']}")
    return body["data"]


def build_labels(tree):
    labels = {}
    for group in tree:
        for child in group.get("children") or []:
            if child["id"] in CHEST_LABELS:
                kind = "chest"
            elif child["id"] in OCULUS_LABELS:
                kind = "oculus"
            elif group["name"] == PUZZLE_GROUP:
                kind = "puzzle"
            else:
                continue
            labels[child["id"]] = {"name": child["name"].replace("\xa0", " "), "kind": kind, "icon": child["icon"]}
    return labels


def build_extra_labels(tree, tracked):
    """Everything outside the tracked chests: enemies, materials, waypoints and so on."""
    labels = {}
    for group in tree:
        kind = EXTRA_KINDS.get(group["name"])
        if not kind:
            continue
        for child in group.get("children") or []:
            if child["id"] not in tracked:
                labels[child["id"]] = {"name": child["name"].replace(" ", " "), "kind": kind, "icon": child["icon"]}
    return labels


def build_anchors(anchors, origin):
    return [
        {
            "name": a["name"].replace("\xa0", " "),
            "area": a["area_id"],
            "box": [a["l_x"] + origin[0], a["l_y"] + origin[1], a["r_x"] + origin[0], a["r_y"] + origin[1]],
        }
        for a in anchors
    ]


def box_gap(box, x, y):
    dx = max(box[0] - x, 0, x - box[2])
    dy = max(box[1] - y, 0, y - box[3])
    return (dx * dx + dy * dy) ** 0.5


def find_subarea(anchors, x, y, area):
    """Returns the index of the tightest box around a pin, or the nearest box in its region."""
    inside = [i for i, a in enumerate(anchors) if box_gap(a["box"], x, y) == 0]
    if inside:
        return min(inside, key=lambda i: (anchors[i]["box"][2] - anchors[i]["box"][0])
                   * (anchors[i]["box"][3] - anchors[i]["box"][1]))
    same_region = [i for i, a in enumerate(anchors) if a["area"] == area]
    if not same_region:
        return -1
    return min(same_region, key=lambda i: box_gap(anchors[i]["box"], x, y))


def sync_floors(map_id, origin):
    """The minimap shows these instead of the surface while the player is underground or under Fontaine's lake."""
    floors = []
    for group in get("v2/map/point_group", map_id)["list"]:
        for floor in group["floors"]:
            overlay = floor.get("overlay") or {}
            if not overlay.get("url"):
                continue
            box = [overlay["l_x"] + origin[0], overlay["l_y"] + origin[1], overlay["r_x"] + origin[0], overlay["r_y"] + origin[1]]
            floors.append({"id": floor["id"], "name": floor["floor_name"], "url": overlay["url"],
                           "box": [round(value, 1) for value in box], "points": floor["point_ids"]})
    write(DATA_DIR / f"floors_{map_id}.json", json.dumps(floors, ensure_ascii=False, separators=(",", ":")))
    print(f"{len(floors)} yeraltı katı")


def sync_map(map_id):
    info = get("v1/map/info", map_id)["info"]
    detail = info["detail_v2"]
    origin = detail["origin"]
    tree = get("v1/map/label/tree", map_id)["tree"]
    labels = build_labels(tree)
    extra_labels = build_extra_labels(tree, labels)
    anchors = build_anchors(get("v1/map/map_anchor/list", map_id)["list"], origin)
    all_points = get("v1/map/point/list", map_id)["point_list"]
    points = []
    extra_points = []
    for p in all_points:
        if p["display_state"] != 1:
            continue
        x, y = round(p["x_pos"] + origin[0], 1), round(p["y_pos"] + origin[1], 1)
        if p["label_id"] in labels:
            points.append([p["id"], p["label_id"], x, y, p["area_id"], find_subarea(anchors, x, y, p["area_id"])])
        elif p["label_id"] in extra_labels:
            extra_points.append([p["id"], p["label_id"], x, y, p["area_id"], -1])
    waypoints = [
        [round(p["x_pos"] + origin[0], 1), round(p["y_pos"] + origin[1], 1)]
        for p in all_points
        if p["label_id"] in WAYPOINT_LABELS and p["display_state"] == 1
    ]
    write(DATA_DIR / f"map_{map_id}.json", json.dumps(
        {"labels": labels, "points": points, "anchors": anchors, "waypoints": waypoints}, ensure_ascii=False, separators=(",", ":")))
    write(DATA_DIR / f"extra_{map_id}.json", json.dumps(
        {"labels": extra_labels, "points": extra_points}, ensure_ascii=False, separators=(",", ":")))
    print(f"{info['name']}: {len(points)} takip + {len(extra_points)} ek nokta")
    if map_id == FLOOR_MAP_ID:
        sync_floors(map_id, origin)
    return {
        "id": map_id,
        "name": info["name"],
        "version": detail["map_version"],
        "totalSize": detail["total_size"],
        "padding": detail["padding"],
        "originalSize": detail["original_map_size"],
        "minZoom": detail["min_zoom"],
        "maxZoom": detail["max_zoom"],
    }


def main():
    DATA_DIR.mkdir(exist_ok=True)
    maps = [sync_map(map_id) for map_id in MAP_IDS]
    write(DATA_DIR / "meta.json", json.dumps({"maps": maps}, ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    main()
