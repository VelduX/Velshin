"""Converts marker ids from genshin-impact-map.appsample.com to official point ids.

Both maps draw from the same pins but number them differently, so a pin is matched by its
category and position. Teyvat needs extra shifts because AppSample moved some regions.
"""
import collections
import itertools
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

DATA_URL = "https://game-data.lemonapi.com/gim/markers_all.v5.compressed.json"
DATA_DIR = Path(__file__).parent / "data"
MATCH_DISTANCE = 1.5  # map units
FALLBACK_DISTANCE = 0.5
FALLBACK_BATCH = 200
MIN_SHIFT_VOTES = 12
TEYVAT_MAP_ID = 2
LINK_FILE = DATA_DIR / "appsample_links.json"
LINK_DAYS = 7  # the site renumbers now and then; matching takes about a minute
COMMENTS_URL = "https://cache-v2.lemonapi.com/comments/v2?app=gim&ttl=7000&collection={}&docId={}&sort=&page=1&pageSize=100"
PHOTO_URL = "https://game-cdn.appsample.com{}?height=600&quality=85"
ITEM_PHOTO_URL = "https://game-cdn.appsample.com/gim/item-imgs/{}.jpg"
PHOTO_LIMIT = 8  # the best voted
YOUTUBE = re.compile(r"(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/|embed/|live/))([\w-]{11})")
VIDEO_THUMB_URL = "https://i.ytimg.com/vi/{}/hqdefault.jpg"
VIDEO_CHECK_URL = "https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={}&format=json"
FILLER = re.compile(r"\(\s*(see image|img|image)\s*\)", re.I)

# map id: x scale, y scale, x offset, y offset
TRANSFORMS = {
    2: (11646.5, -11646.5, 18118.5, 18733.0),  # HoYoLAB moved Teyvat's pins 7492 down on 2026-11-10
    7: (2919.71, -2919.70, 2050.2, 2047.9),
    9: (1459.84, -1459.88, 1813.2, 1945.0),
    34: (2912.28, -2912.15, 2049.0, 2050.0),
    36: (1941.69, -1941.76, 2200.0, 1823.0),
    37: (2915.46, -2915.44, 1527.0, 1541.0),
    40: (6688.07, -6688.06, 4934.0, 4156.0),
}


def download():
    request = urllib.request.Request(DATA_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)["data"]


def load_site_markers(data):
    """Returns {map id: {label: [(site id, x, y)]}} in official map coordinates."""
    ids = itertools.accumulate(data["id"])
    markers = collections.defaultdict(lambda: collections.defaultdict(list))
    for site_id, kind, map_id, lng, lat in zip(ids, data["type"], data["mid"], data["lng"], data["lat"]):
        transform = TRANSFORMS.get(map_id)
        if not transform or not kind.startswith("o"):
            continue
        x_scale, y_scale, x_offset, y_offset = transform
        markers[map_id][int(kind[1:])].append((site_id, lng * x_scale + x_offset, lat * y_scale + y_offset))
    return markers


def load_official_points():
    """Returns {map id: {label: [(point id, x, y)]}}."""
    points = collections.defaultdict(lambda: collections.defaultdict(list))
    for map_id in TRANSFORMS:
        for prefix in ("map", "extra"):
            rows = json.loads((DATA_DIR / f"{prefix}_{map_id}.json").read_text(encoding="utf8"))["points"]
            for row in rows:
                points[map_id][row[1]].append((row[0], row[2], row[3]))
    return points


def nearest(site_group, official_group, shift):
    site_xy = np.array([(x + shift[0], y + shift[1]) for _, x, y in site_group])
    official_xy = np.array([(x, y) for _, x, y in official_group])
    distances = np.linalg.norm(site_xy[:, None, :] - official_xy[None, :, :], axis=2)
    return distances.argmin(axis=1), distances.min(axis=1)


def find_shifts(site, official):
    """Finds the offsets of moved regions by voting with the pins the base transform misses."""
    votes = collections.Counter()
    for label, group in site.items():
        if label not in official:
            continue
        _, distance = nearest(group, official[label], (0, 0))
        missed = np.array([(x, y) for (_, x, y), d in zip(group, distance) if d > MATCH_DISTANCE])
        if not len(missed):
            continue
        targets = np.array([(x, y) for _, x, y in official[label]])
        for dx, dy in np.round((targets[None, :, :] - missed[:, None, :]).reshape(-1, 2) * 2) / 2:
            votes[(float(dx), float(dy))] += 1
    return [shift for shift, count in votes.most_common(8) if count >= MIN_SHIFT_VOTES]


def match_group(group, candidates, shifts, limit):
    """Yields (site id, official id) for the pins within limit of a candidate."""
    best = np.full(len(group), np.inf)
    target = np.zeros(len(group), int)
    for shift in shifts:
        index, distance = nearest(group, candidates, shift)
        better = distance < best
        best[better] = distance[better]
        target[better] = index[better]
    for (site_id, _, _), distance, index in zip(group, best, target):
        if distance <= limit:
            yield str(site_id), candidates[index][0]


def build_mapping(data=None):
    site_markers = load_site_markers(data or download())
    official_points = load_official_points()
    mapping = {}
    for map_id, site in site_markers.items():
        official = official_points[map_id]
        shifts = [(0, 0)]
        if map_id == TEYVAT_MAP_ID:
            shifts += find_shifts(site, official)
        for label, group in site.items():
            if label in official:
                mapping.update(match_group(group, official[label], shifts, MATCH_DISTANCE))

        # AppSample merges some categories the official map splits by region, so what is
        # left is matched by position alone, with a stricter limit.
        everything = [point for rows in official.values() for point in rows]
        unmatched = [row for group in site.values() for row in group if str(row[0]) not in mapping]
        for start in range(0, len(unmatched), FALLBACK_BATCH):
            batch = unmatched[start:start + FALLBACK_BATCH]
            mapping.update(match_group(batch, everything, shifts, FALLBACK_DISTANCE))
    return mapping


def to_official(site_ids):
    """Returns (official ids, count of ids with no official pin)."""
    mapping = build_mapping()
    wanted = {str(site_id) for site_id in site_ids}
    found = {mapping[site_id] for site_id in wanted if site_id in mapping}
    return sorted(found), sum(1 for site_id in wanted if site_id not in mapping)


def build_links():
    """{official id: [site id, site type, has its own photo]}, written to disk."""
    data = download()
    kinds = {str(site_id): (kind, "i" in [part.split("=")[0] for part in meta.split(";")])
             for site_id, kind, meta in zip(itertools.accumulate(data["id"]), data["type"], data["meta"])}
    links = {}
    for site_id, official_id in build_mapping(data).items():
        links.setdefault(str(official_id), [int(site_id), *kinds[site_id]])
    LINK_FILE.write_text(json.dumps(links, separators=(",", ":")), encoding="utf8")
    return links


def links_stale():
    return not LINK_FILE.exists() or time.time() - LINK_FILE.stat().st_mtime > LINK_DAYS * 86400


def saved_links():
    return json.loads(LINK_FILE.read_text(encoding="utf8")) if LINK_FILE.exists() else None


def video_alive(video_id):
    """Old comments link videos that were taken down since; YouTube answers 403 or 404 for those."""
    try:
        urllib.request.urlopen(urllib.request.Request(VIDEO_CHECK_URL.format(video_id), headers={"User-Agent": "Mozilla/5.0"}), timeout=8).close()
        return True
    except urllib.error.HTTPError:
        return False
    except OSError:  # no answer: kept, a click shows what YouTube says
        return True


def point_story(link):
    """The site's summary of a pin and its players' photos and videos, best voted first:
    {"summary", "photos": [{"url", "note", "video": a YouTube id or absent}]}."""
    site_id, kind, own_photo = link
    request = urllib.request.Request(COMMENTS_URL.format(urllib.parse.quote(kind), site_id), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        data = json.load(response)["data"]
    photos = [{"url": ITEM_PHOTO_URL.format(site_id), "note": ""}] if own_photo else []
    seen_videos = set()
    for comment in sorted(data.get("comments", []), key=lambda comment: -(comment.get("vote") or 0)):
        if len(photos) >= PHOTO_LIMIT:
            break
        content = comment.get("content", "")
        video = next((found for found in YOUTUBE.findall(content) if found not in seen_videos and video_alive(found)), None)
        if not comment.get("image") and not video:
            continue
        note = " ".join(FILLER.sub("", re.sub(r"https?://\S+", "", content)).split())
        readable = len(note) > 3 and all(ord(letter) < 0x250 or not letter.isalpha() for letter in note)  # Latin letters only
        if comment.get("image"):
            photos.append({"url": PHOTO_URL.format(comment["image"]), "note": note if readable else ""})
        if video and len(photos) < PHOTO_LIMIT:  # a player's video: its YouTube picture, played on a click
            seen_videos.add(video)
            photos.append({"url": VIDEO_THUMB_URL.format(video), "note": note if readable else "", "video": video})
    return {"summary": (data.get("summary") or {}).get("content", ""), "photos": photos}


if __name__ == "__main__":  # the server runs the minute-long matching apart, so the tracker never waits for it
    build_links()
