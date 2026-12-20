"""Unified 3-source artifact & weapon inventory pool + fast 1-click Team-Buff Build Optimizer.

Sources merged & deduplicated locally in data/inventory.json (100% passive, zero injection):
1. Enka.Network / Akasha.cv showcase characters
2. HoYoLAB Battle Chronicle (all owned characters + equipped artifacts & weapons via genshin.py)
3. GOOD JSON import (Inventory Kamera / Artiscan / Genshin Optimizer)
4. Passive Fast Bag Scan (async click-through capture inside Genshin's Bag)
"""
import hashlib
import json
import re
import threading
import time
from pathlib import Path

import numpy as np

import akasha
import paths

INVENTORY_FILE = paths.DATA_DIR / "inventory.json"
_inv_lock = threading.Lock()
_inv_mem = None

# Team buff definitions applied symmetrically to both Current and Candidate builds
TEAM_BUFFS = {
    "bennett": {"label": "Bennett (Burst + NO)", "flat_atk": 1000.0, "atk_pct": 20.0},
    "furina": {"label": "Furina (Fanfare)", "dmg": 75.0},
    "kazuha": {"label": "Kazuha (VV + DMG%)", "dmg": 36.0, "res_mult": 1.278},
    "xilonen": {"label": "Xilonen (Scroll + Shred)", "dmg": 40.0, "res_mult": 1.25},
    "zhongli": {"label": "Zhongli (Shield Shred)", "res_mult": 1.167},
    "pyro_res": {"label": "Pyro Resonance", "atk_pct": 25.0},
    "hydro_res": {"label": "Hydro Resonance", "hp_pct": 25.0},
    "cryo_res": {"label": "Cryo Resonance", "cr": 15.0},
    "chevreuse": {"label": "Chevreuse (Overload)", "atk_pct": 40.0, "res_mult": 1.278},
    "nahida_em": {"label": "Nahida (+250 EM)", "em": 250.0},
}

# 2pc & 4pc artifact set bonuses (normalized lowercase keywords -> (2pc_dict, 4pc_dict))
SET_BONUSES = {
    "marechaussee hunter": ({"dmg": 15.0}, {"cr": 36.0}),
    "obsidian codex": ({"dmg": 15.0}, {"cr": 40.0}),
    "emblem of severed fate": ({"er": 20.0}, {"er_to_dmg": 0.25}),
    "crimson witch of flames": ({"dmg": 15.0}, {"dmg": 15.0, "react_bonus": 0.15}),
    "golden troupe": ({"dmg": 20.0}, {"dmg": 45.0}),
    "gilded dreams": ({"em": 80.0}, {"em": 100.0, "atk_pct": 14.0}),
    "fragment of harmonic whimsy": ({"atk_pct": 18.0}, {"dmg": 54.0}),
    "unfinished reverie": ({"atk_pct": 18.0}, {"dmg": 50.0}),
    "shimenawa's reminiscence": ({"atk_pct": 18.0}, {"dmg": 35.0}),
    "gladiator's finale": ({"atk_pct": 18.0}, {"dmg": 25.0}),
    "wanderer's troupe": ({"em": 80.0}, {"dmg": 30.0}),
    "blizzard strayer": ({"dmg": 15.0}, {"cr": 25.0}),
    "heart of depth": ({"dmg": 15.0}, {"dmg": 25.0}),
    "nymph's dream": ({"dmg": 15.0}, {"atk_pct": 25.0, "dmg": 15.0}),
    "deepwood memories": ({"dmg": 15.0}, {"res_mult": 1.22}),
    "nighttime whispers in the echoing woods": ({"atk_pct": 18.0}, {"dmg": 40.0}),
    "husk of opulent dreams": ({"def_pct": 30.0}, {"def_pct": 24.0, "dmg": 24.0}),
    "vermillion hereafter": ({"atk_pct": 18.0}, {"atk_pct": 48.0}),
    "desert pavilion chronicle": ({"dmg": 15.0}, {"dmg": 35.0}),
    "thundering fury": ({"dmg": 15.0}, {"dmg": 15.0}),
    "viridescent venerer": ({"dmg": 15.0}, {"res_mult": 1.278}),
    "noblesse oblige": ({"dmg": 15.0}, {"atk_pct": 20.0}),
    "tenacity of the millelith": ({"hp_pct": 20.0}, {"atk_pct": 20.0}),
    "vourukasha's glow": ({"hp_pct": 20.0}, {"dmg": 30.0}),
    "scroll of the hero of cinder city": ({"er": 10.0}, {"dmg": 40.0}),
    "long night's oath": ({"dmg": 25.0}, {"dmg": 50.0}),
    "finale of the deep galleries": ({"dmg": 15.0}, {"dmg": 45.0}),
    "pale flame": ({"dmg": 25.0}, {"atk_pct": 18.0, "dmg": 25.0}),
    "bloodstained chivalry": ({"dmg": 25.0}, {"dmg": 20.0}),
    "echoes of an offering": ({"atk_pct": 18.0}, {"dmg": 25.0}),
    "retracing bolide": ({"dmg": 0.0}, {"dmg": 40.0}),
    "archaic petra": ({"dmg": 15.0}, {"dmg": 35.0}),
    "crimson witch": ({"dmg": 15.0}, {"dmg": 15.0, "react_bonus": 0.15}),
    "night of the sky's unveiling": ({"em": 80.0}, {"cr": 30.0, "dmg": 10.0}),
    "silken moon's serenade": ({"er": 20.0}, {"em": 120.0}),
}

# Enka UI_RelicIcon_<setId>_ -> canonical English set name (backfills missing hashes in Enka loc.json)
RELIC_ICON_SET_MAP = {
    "14001": "Blizzard Strayer",
    "14002": "Thundersoother",
    "14003": "Lavawalker",
    "14004": "Maiden Beloved",
    "15001": "Gladiator's Finale",
    "15002": "Viridescent Venerer",
    "15003": "Wanderer's Troupe",
    "15005": "Thundering Fury",
    "15006": "Crimson Witch of Flames",
    "15007": "Noblesse Oblige",
    "15008": "Bloodstained Chivalry",
    "15014": "Archaic Petra",
    "15015": "Retracing Bolide",
    "15016": "Heart of Depth",
    "15017": "Tenacity of the Millelith",
    "15018": "Pale Flame",
    "15019": "Shimenawa's Reminiscence",
    "15020": "Emblem of Severed Fate",
    "15021": "Husk of Opulent Dreams",
    "15022": "Ocean-Hued Clam",
    "15023": "Vermillion Hereafter",
    "15024": "Echoes of an Offering",
    "15025": "Deepwood Memories",
    "15026": "Gilded Dreams",
    "15027": "Desert Pavilion Chronicle",
    "15028": "Flower of Paradise Lost",
    "15029": "Nymph's Dream",
    "15030": "Vourukasha's Glow",
    "15031": "Marechaussee Hunter",
    "15032": "Golden Troupe",
    "15033": "Song of Days Past",
    "15034": "Nighttime Whispers in the Echoing Woods",
    "15035": "Fragment of Harmonic Whimsy",
    "15036": "Unfinished Reverie",
    "15037": "Scroll of the Hero of Cinder City",
    "15038": "Obsidian Codex",
    "15039": "Long Night's Oath",
    "15040": "Finale of the Deep Galleries",
    "15041": "Night of the Sky's Unveiling",
    "15042": "Silken Moon's Serenade",
}

# Turkish (ASCII-folded lowercase) artifact set names -> canonical English set name
TR_SET_TO_EN = {
    "parcalanan kader amblemi": "Emblem of Severed Fate",
    "yankili ormanda gece fisiltisi": "Nighttime Whispers in the Echoing Woods",
    "gokyuzu duvaginin acildigi gece": "Night of the Sky's Unveiling",
    "altin kumpanya": "Golden Troupe",
    "asil minnettarlik": "Noblesse Oblige",
    "tasordu'nun azmi": "Tenacity of the Millelith",
    "tasordunun azmi": "Tenacity of the Millelith",
    "kizil alev cadisi": "Crimson Witch of Flames",
    "derinligin kalbi": "Heart of Depth",
    "geri donen goktasi": "Retracing Bolide",
    "vourukasha'nin pariltisi": "Vourukasha's Glow",
    "vourukashanin pariltisi": "Vourukasha's Glow",
    "gladyatorun sonu": "Gladiator's Finale",
    "gok kubbe golgesi": "Viridescent Venerer",
    "yesil golge": "Viridescent Venerer",
    "gezginin kumpanyasi": "Wanderer's Troupe",
    "yildirim ofkesi": "Thundering Fury",
    "kanli sovalye": "Bloodstained Chivalry",
    "arkaik kaya": "Archaic Petra",
    "solgun alev": "Pale Flame",
    "shimenawa'nin hatirasi": "Shimenawa's Reminiscence",
    "shimenawanin hatirasi": "Shimenawa's Reminiscence",
    "gorkemli ruyalarin kabugu": "Husk of Opulent Dreams",
    "okyanus renkli istiridye": "Ocean-Hued Clam",
    "kizil otesi": "Vermillion Hereafter",
    "sunu yankilari": "Echoes of an Offering",
    "derin orman hatiralari": "Deepwood Memories",
    "yaldizli ruyalar": "Gilded Dreams",
    "col kosku guncesi": "Desert Pavilion Chronicle",
    "kayip cennet cicegi": "Flower of Paradise Lost",
    "perinin ruyasi": "Nymph's Dream",
    "marechaussee avcisi": "Marechaussee Hunter",
    "gecmis gunlerin sarkisi": "Song of Days Past",
    "uyumlu heves parcasi": "Fragment of Harmonic Whimsy",
    "bitmemis hayal": "Unfinished Reverie",
    "koz sehrin kahramani parsomeni": "Scroll of the Hero of Cinder City",
    "obsidyen kodeks": "Obsidian Codex",
    "uzun gecenin yemini": "Long Night's Oath",
    "derin galerilerin finali": "Finale of the Deep Galleries",
    "buz kiran": "Blizzard Strayer",
    "kar firtinasi gezgini": "Blizzard Strayer",
    "sevgili hanimefendi": "Maiden Beloved",
}


def _fold_tr(text):
    return (
        (text or "")
        .replace("\u0130", "I").replace("\u0131", "i").replace("\u0307", "")
        .replace("ş", "s").replace("Ş", "S").replace("ğ", "g").replace("Ğ", "G")
        .replace("ç", "c").replace("Ç", "C").replace("ö", "o").replace("Ö", "O")
        .replace("ü", "u").replace("Ü", "U")
    )


def canonical_set_name(set_name="", icon=""):
    """Resolves Turkish or English set name or Enka UI_RelicIcon_<id>_ into canonical English set name."""
    if icon:
        m = re.search(r"UI_RelicIcon_(\d+)_", str(icon))
        if m and m.group(1) in RELIC_ICON_SET_MAP:
            return RELIC_ICON_SET_MAP[m.group(1)]
    raw = (set_name or "").strip()
    if not raw:
        return ""
    folded = re.sub(r"[^a-z0-9' ]+", " ", _fold_tr(raw).lower()).strip()
    if folded in TR_SET_TO_EN:
        return TR_SET_TO_EN[folded]
    for tk, en in TR_SET_TO_EN.items():
        if len(folded) >= 8 and (tk in folded or folded in tk):
            return en
    for ek in SET_BONUSES:
        if ek == folded or (len(folded) >= 8 and (ek in folded or folded in ek)):
            return _camel_to_title(ek) if " " not in ek else " ".join(w if w in ("of", "the", "in", "to", "and") else w.capitalize() for w in ek.split())
    return raw

# GOOD (Genshin Open Object Description) stat key mapping -> Enka FIGHT_PROP_*
GOOD_STAT_MAP = {
    "hp": "FIGHT_PROP_HP",
    "hp_": "FIGHT_PROP_HP_PERCENT",
    "atk": "FIGHT_PROP_ATTACK",
    "atk_": "FIGHT_PROP_ATTACK_PERCENT",
    "def": "FIGHT_PROP_DEFENSE",
    "def_": "FIGHT_PROP_DEFENSE_PERCENT",
    "eleMas": "FIGHT_PROP_ELEMENT_MASTERY",
    "enerRech_": "FIGHT_PROP_CHARGE_EFFICIENCY",
    "heal_": "FIGHT_PROP_HEAL_ADD",
    "critRate_": "FIGHT_PROP_CRITICAL",
    "critDMG_": "FIGHT_PROP_CRITICAL_HURT",
    "physical_dmg_": "FIGHT_PROP_PHYSICAL_ADD_HURT",
    "anemo_dmg_": "FIGHT_PROP_WIND_ADD_HURT",
    "geo_dmg_": "FIGHT_PROP_ROCK_ADD_HURT",
    "electro_dmg_": "FIGHT_PROP_ELEC_ADD_HURT",
    "hydro_dmg_": "FIGHT_PROP_WATER_ADD_HURT",
    "pyro_dmg_": "FIGHT_PROP_FIRE_ADD_HURT",
    "cryo_dmg_": "FIGHT_PROP_ICE_ADD_HURT",
    "dendro_dmg_": "FIGHT_PROP_GRASS_ADD_HURT",
}

GOOD_SLOT_MAP = {
    "flower": "flower",
    "plume": "plume",
    "sands": "sands",
    "goblet": "goblet",
    "circlet": "circlet",
}

# HoYoLAB reliquary pos (1..5) -> slot
HOYO_POS_SLOT = {1: "flower", 2: "plume", 3: "sands", 4: "goblet", 5: "circlet"}
HOYO_STAT_ID = {
    2: "FIGHT_PROP_HP", 3: "FIGHT_PROP_HP_PERCENT",
    5: "FIGHT_PROP_ATTACK", 6: "FIGHT_PROP_ATTACK_PERCENT",
    8: "FIGHT_PROP_DEFENSE", 9: "FIGHT_PROP_DEFENSE_PERCENT",
    20: "FIGHT_PROP_CRITICAL", 22: "FIGHT_PROP_CRITICAL_HURT",
    23: "FIGHT_PROP_CHARGE_EFFICIENCY", 26: "FIGHT_PROP_HEAL_ADD",
    28: "FIGHT_PROP_ELEMENT_MASTERY", 30: "FIGHT_PROP_PHYSICAL_ADD_HURT",
    40: "FIGHT_PROP_FIRE_ADD_HURT", 41: "FIGHT_PROP_ELEC_ADD_HURT",
    42: "FIGHT_PROP_WATER_ADD_HURT", 43: "FIGHT_PROP_GRASS_ADD_HURT",
    44: "FIGHT_PROP_WIND_ADD_HURT", 45: "FIGHT_PROP_ROCK_ADD_HURT",
    46: "FIGHT_PROP_ICE_ADD_HURT",
}

# Approximate main stat value by rarity/level when GOOD JSON omits mainVal
_MAIN_L0_L20 = {
    "FIGHT_PROP_HP": (717.0, 4780.0),
    "FIGHT_PROP_ATTACK": (47.0, 311.0),
    "FIGHT_PROP_ATTACK_PERCENT": (7.0, 46.6),
    "FIGHT_PROP_HP_PERCENT": (7.0, 46.6),
    "FIGHT_PROP_DEFENSE_PERCENT": (8.7, 58.3),
    "FIGHT_PROP_ELEMENT_MASTERY": (28.0, 186.5),
    "FIGHT_PROP_CHARGE_EFFICIENCY": (7.8, 51.8),
    "FIGHT_PROP_CRITICAL": (4.7, 31.1),
    "FIGHT_PROP_CRITICAL_HURT": (9.3, 62.2),
    "FIGHT_PROP_HEAL_ADD": (5.4, 35.9),
    "FIGHT_PROP_PHYSICAL_ADD_HURT": (8.7, 58.3),
}


def estimate_main_val(prop, rarity=5, level=20):
    lo, hi = _MAIN_L0_L20.get(prop, (7.0, 46.6))
    if rarity < 5:
        lo, hi = lo * 0.8, hi * 0.78
    max_lvl = 20 if rarity >= 5 else 16
    t = min(max(level / max(max_lvl, 1), 0.0), 1.0)
    return round(lo + (hi - lo) * t, 1)


def _camel_to_title(key):
    """Converts GOOD PascalCase keys like 'MarechausseeHunter' -> 'Marechaussee Hunter'."""
    if not key:
        return ""
    if " " in key:
        return key.strip()
    spaced = re.sub(r"(?<!^)(?=[A-Z])", " ", key)
    return spaced.replace(" Of ", " of ").replace(" The ", " the ").replace(" In ", " in ").replace(" To ", " to ").replace(" And ", " and ").strip()


def _norm_set(name):
    return re.sub(r"[^a-z0-9']+", " ", (name or "").lower()).strip()


def artifact_fingerprint(slot, set_name, level, main_prop, substats):
    # Set-language independent fingerprint so Enka (EN), HoYoLAB, GOOD, and Turkish Fast Scan always merge into 1 entry
    subs_norm = tuple(sorted((p, round(float(v), 1)) for p, v in substats))
    raw = f"{slot}|{int(level)}|{main_prop}|{subs_norm}"
    return hashlib.sha1(raw.encode("utf8")).hexdigest()[:14]


def _empty_inv():
    return {"artifacts": {}, "weapons": {}, "updatedAt": 0.0}


def load_inventory():
    global _inv_mem
    with _inv_lock:
        if _inv_mem is not None:
            return _inv_mem
        if INVENTORY_FILE.exists():
            try:
                data = json.loads(INVENTORY_FILE.read_text(encoding="utf8"))
                if isinstance(data, dict) and isinstance(data.get("artifacts"), dict):
                    _inv_mem = data
                    return _inv_mem
            except (OSError, ValueError):
                pass
        _inv_mem = _empty_inv()
        return _inv_mem


def save_inventory():
    with _inv_lock:
        inv = _inv_mem if _inv_mem is not None else _empty_inv()
        inv["updatedAt"] = time.time()
        paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = INVENTORY_FILE.with_suffix(".tmp.json")
        tmp.write_text(json.dumps(inv, ensure_ascii=False), encoding="utf8")
        tmp.replace(INVENTORY_FILE)


def inventory_summary():
    inv = load_inventory()
    arts = list(inv["artifacts"].values())
    by_slot = {s: 0 for s in akasha.SLOT_ORDER}
    by_source = {}
    sets = {}
    for a in arts:
        s = a.get("slot", "")
        if s in by_slot:
            by_slot[s] += 1
        src = a.get("source", "other")
        by_source[src] = by_source.get(src, 0) + 1
        sn = a.get("setName", "")
        if sn:
            sets[sn] = sets.get(sn, 0) + 1
    top_sets = [name for name, cnt in sorted(sets.items(), key=lambda kv: kv[1], reverse=True) if cnt >= 2][:24]
    return {
        "totalArtifacts": len(arts),
        "totalWeapons": len(inv["weapons"]),
        "bySlot": by_slot,
        "bySource": by_source,
        "sets": top_sets,
        "updatedAt": inv.get("updatedAt", 0.0),
    }


def upsert_artifact(slot, set_name, rarity, level, main_prop, main_val, substats, owner="", source="scan", icon=""):
    if slot not in akasha.SLOT_ORDER or not substats:
        return None, False
    inv = load_inventory()
    canon_set = canonical_set_name(set_name, icon)
    clean_subs = [(p, round(float(v), 1)) for p, v in substats]
    aid = artifact_fingerprint(slot, canon_set, level, main_prop, clean_subs)

    # Smart subset / fuzzy match: prevent partial-OCR scan duplicates of an existing richer artifact
    sub_set = set(clean_subs)
    with _inv_lock:
        if aid not in inv["artifacts"] and source == "scan":
            for existing_id, ex in list(inv["artifacts"].items()):
                if ex.get("slot") != slot or int(ex.get("level", -1)) != int(level):
                    continue
                ex_subs = {(p, round(float(v), 1)) for p, v in (ex.get("substats") or [])}
                overlap = len(sub_set & ex_subs)
                if (len(sub_set) <= len(ex_subs) and sub_set.issubset(ex_subs)) or overlap >= 3:
                    if canon_set and not ex.get("setName"):
                        ex["setName"] = canon_set
                    return ex, False
                if len(sub_set) > len(ex_subs) and ex_subs.issubset(sub_set) and ex.get("source") == "scan":
                    del inv["artifacts"][existing_id]
                    break
        is_new = aid not in inv["artifacts"]
        prev = inv["artifacts"].get(aid) or {}
        merged_owner = owner if owner else prev.get("owner", "")
        merged_set = canon_set if canon_set else prev.get("setName", "")
        merged_icon = icon if icon else prev.get("icon", "")
        entry = {
            "id": aid,
            "slot": slot,
            "setName": merged_set,
            "rarity": int(rarity),
            "level": int(level),
            "mainProp": main_prop,
            "mainVal": round(float(main_val), 1),
            "substats": [[p, v] for p, v in clean_subs],
            "owner": merged_owner,
            "source": source if is_new else (source if source in ("good", "hoyolab", "enka") else prev.get("source", source)),
            "icon": merged_icon,
        }
        inv["artifacts"][aid] = entry
    return entry, is_new


def cleanup_inventory():
    """Backfills canonical English set names from Enka icons and removes duplicate/partial OCR scan artifacts."""
    inv = load_inventory()
    changed = False
    with _inv_lock:
        raw_items = list(inv["artifacts"].values())
        # Process authoritative sources first so scan subsets collapse cleanly into them
        prio = {"good": 0, "hoyolab": 1, "enka": 2, "scan": 3}
        raw_items.sort(key=lambda a: (prio.get(a.get("source", "scan"), 4), -len(a.get("substats") or [])))
        rebuilt = {}
        for a in raw_items:
            slot = a.get("slot", "")
            if slot not in akasha.SLOT_ORDER:
                changed = True
                continue
            subs = [(p, round(float(v), 1)) for p, v in (a.get("substats") or [])]
            if not subs:
                changed = True
                continue
            src = a.get("source", "scan")
            lvl = int(a.get("level", 20))
            mval = round(float(a.get("mainVal", 0.0)), 1)
            # Drop obviously corrupted old Turkish-OCR scan records (4.780->4.8, 46,6->466, 62,2->622, <3 subs at +20)
            if src == "scan" and (mval in (4.8, 466.0, 622.0) or (lvl >= 16 and len(subs) < 3)):
                changed = True
                continue
            cset = canonical_set_name(a.get("setName", ""), a.get("icon", ""))
            if cset != a.get("setName", ""):
                changed = True
            mprop = a.get("mainProp", "")
            aid = artifact_fingerprint(slot, cset, lvl, mprop, subs)
            if aid in rebuilt:
                ex = rebuilt[aid]
                if cset and not ex.get("setName"):
                    ex["setName"] = cset
                changed = True
                continue
            sub_set = set(subs)
            dup = False
            if src == "scan":
                for ex in rebuilt.values():
                    if ex.get("slot") != slot or int(ex.get("level", -1)) != lvl:
                        continue
                    ex_subs = {(p, round(float(v), 1)) for p, v in (ex.get("substats") or [])}
                    if sub_set.issubset(ex_subs) or len(sub_set & ex_subs) >= 3:
                        if cset and not ex.get("setName"):
                            ex["setName"] = cset
                        dup = True
                        changed = True
                        break
            if dup:
                continue
            if aid != a.get("id"):
                changed = True
            rebuilt[aid] = {**a, "id": aid, "setName": cset, "substats": [[p, v] for p, v in subs]}
        if changed or len(rebuilt) != len(inv["artifacts"]):
            inv["artifacts"] = rebuilt
            changed = True
    if changed:
        save_inventory()
    return inventory_summary()


def suggest_best_owner(slot, main_prop, substats, rarity=5, level=20):
    """Finds the best-matching owned character for a live-scanned artifact and compares RV% against their equipped piece."""
    inv = load_inventory()
    by_owner = {}
    for a in inv["artifacts"].values():
        ow = a.get("owner")
        if ow:
            by_owner.setdefault(ow, []).append(a)
    if not by_owner:
        return None
    # Map character name -> useful substats from akasha.CHAR_PROFILES
    name_to_useful = {}
    try:
        store = akasha._load_store()
        chars_meta = store.get("characters") or {}
        loc = store.get("loc") or {}
        for cid_str, meta in chars_meta.items():
            cid = int(cid_str) if cid_str.isdigit() else 0
            if cid in akasha.CHAR_PROFILES:
                cname = loc.get(str(meta.get("NameTextMapHash", ""))) or ""
                if cname:
                    name_to_useful[cname] = akasha.CHAR_PROFILES[cid][1]
    except Exception:
        pass
    best = None
    default_useful = ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_ELEMENT_MASTERY")
    for owner_name, eq_list in by_owner.items():
        useful = name_to_useful.get(owner_name, default_useful)
        cand_score = akasha.score_artifact(substats, useful_props=useful, rarity=rarity, level=level, main_prop=main_prop)
        cand_rv = int(cand_score["rvUseful"])
        # Main stat sanity check for sands/goblet/circlet
        if slot in ("sands", "goblet", "circlet") and main_prop:
            # Penalize completely mismatched DEF%/HP% main stat for non-scaling characters
            if main_prop == "FIGHT_PROP_DEFENSE_PERCENT" and "FIGHT_PROP_DEFENSE_PERCENT" not in useful:
                continue
            if main_prop == "FIGHT_PROP_HP_PERCENT" and "FIGHT_PROP_HP_PERCENT" not in useful:
                continue
        eq_rv = None
        if slot:
            for ea in eq_list:
                if ea.get("slot") == slot:
                    eq_s = akasha.score_artifact([(p, v) for p, v in (ea.get("substats") or [])],
                                                 useful_props=useful, rarity=ea.get("rarity", 5), level=ea.get("level", 20),
                                                 main_prop=ea.get("mainProp", ""))
                    eq_rv = int(eq_s["rvUseful"])
                    break
        delta = (cand_rv - eq_rv) if eq_rv is not None else 0
        rank_key = (delta if eq_rv is not None and delta > 0 else -999, cand_rv)
        if best is None or rank_key > best[0]:
            best = (rank_key, {
                "character": owner_name,
                "rv": cand_rv,
                "equippedRv": eq_rv,
                "deltaRv": delta,
            })
    return best[1] if best and best[1]["rv"] >= 280 else None


def upsert_weapon(name, weapon_type="", rarity=4, level=90, refinement=1, owner="", source="enka"):
    if not name:
        return None
    inv = load_inventory()
    wid = hashlib.sha1(f"{name.lower()}|{int(level)}|{int(refinement)}|{owner.lower()}".encode("utf8")).hexdigest()[:12]
    with _inv_lock:
        inv["weapons"][wid] = {
            "id": wid,
            "name": name,
            "weaponType": weapon_type,
            "rarity": int(rarity),
            "level": int(level),
            "refinement": int(refinement),
            "owner": owner,
            "source": source,
        }
    return wid


def clear_inventory(source=None):
    inv = load_inventory()
    with _inv_lock:
        if source:
            inv["artifacts"] = {k: v for k, v in inv["artifacts"].items() if v.get("source") != source}
            inv["weapons"] = {k: v for k, v in inv["weapons"].items() if v.get("source") != source}
        else:
            inv["artifacts"].clear()
            inv["weapons"].clear()
    save_inventory()
    return inventory_summary()


def import_from_enka(akasha_data):
    """Automatically ingests every showcase character's 5 artifacts + weapon from Enka/Akasha data."""
    added = 0
    for ch in (akasha_data or {}).get("characters") or []:
        cname = ch.get("name", "")
        w = ch.get("weapon") or {}
        if w.get("name"):
            upsert_weapon(w["name"], ch.get("weaponType", ""), w.get("rarity", 4), w.get("level", 90), w.get("refinement", 1), owner=cname, source="enka")
        for a in ch.get("artifacts") or []:
            subs = [(s["prop"], s["value"]) for s in (a.get("substats") or [])]
            _, is_new = upsert_artifact(
                a["slot"], a.get("setName", ""), a.get("rarity", 5), a.get("level", 20),
                a.get("mainProp", ""), a.get("mainVal", 0.0), subs,
                owner=cname, source="enka", icon=a.get("icon", ""),
            )
            if is_new:
                added += 1
    save_inventory()
    return added


def import_from_good(good_data):
    """Imports standard GOOD v1/v2 JSON (artifacts + weapons) into the unified pool."""
    if not isinstance(good_data, dict):
        raise ValueError("Invalid GOOD JSON file.")
    arts_in = good_data.get("artifacts") or []
    weps_in = good_data.get("weapons") or []
    added_a = updated_a = added_w = 0
    for a in arts_in:
        slot = GOOD_SLOT_MAP.get(str(a.get("slotKey", "")).lower())
        main_prop = GOOD_STAT_MAP.get(a.get("mainStatKey", ""))
        if not slot or not main_prop:
            continue
        rarity = int(a.get("rarity", 5))
        level = int(a.get("level", 0))
        if rarity < 4:
            continue
        subs = []
        for s in a.get("substats") or []:
            sp = GOOD_STAT_MAP.get(s.get("key", ""))
            sv = s.get("value")
            if sp and sv is not None and float(sv) > 0:
                subs.append((sp, float(sv)))
        if not subs:
            continue
        set_name = _camel_to_title(str(a.get("setKey", "")))
        owner = _camel_to_title(str(a.get("location", "")))
        main_val = estimate_main_val(main_prop, rarity=rarity, level=level)
        _, is_new = upsert_artifact(slot, set_name, rarity, level, main_prop, main_val, subs, owner=owner, source="good")
        if is_new:
            added_a += 1
        else:
            updated_a += 1
    for w in weps_in:
        wname = _camel_to_title(str(w.get("key", "")))
        if not wname:
            continue
        upsert_weapon(wname, "", int(w.get("rarity", 4)), int(w.get("level", 1)), int(w.get("refinement", 1)),
                      owner=_camel_to_title(str(w.get("location", ""))), source="good")
        added_w += 1
    save_inventory()
    return {"addedArtifacts": added_a, "updatedArtifacts": updated_a, "weapons": added_w, "summary": inventory_summary()}


async def import_from_hoyolab_async(hoyolab_file):
    """Pulls ALL owned characters + their equipped artifacts & weapons from HoYoLAB Battle Chronicle."""
    import genshin

    config = json.loads(Path(hoyolab_file).read_text(encoding="utf-8-sig"))
    cookies = {k: config[k] for k in ("ltuid_v2", "ltmid_v2", "ltoken_v2")}
    client = genshin.Client(cookies, game=genshin.Game.GENSHIN)
    chars = await client.get_genshin_characters(int(config["uid"]))
    added = total = weapons = 0
    for ch in chars:
        cname = getattr(ch, "name", "") or ""
        w = getattr(ch, "weapon", None)
        if w and getattr(w, "name", ""):
            upsert_weapon(w.name, "", getattr(w, "rarity", 4), getattr(w, "level", 90), getattr(w, "refinement", 1), owner=cname, source="hoyolab")
            weapons += 1
        for rel in getattr(ch, "artifacts", None) or []:
            slot = HOYO_POS_SLOT.get(getattr(rel, "pos", 0))
            if not slot:
                continue
            set_obj = getattr(rel, "set", None)
            set_name = getattr(set_obj, "name", "") if set_obj else ""
            rarity = int(getattr(rel, "rarity", 5) or 5)
            level = int(getattr(rel, "level", 0) or 0)
            icon = getattr(rel, "icon", "") or ""
            # HoYoLAB detailed endpoint exposes main_stat & substats when logged in with own cookies
            main_obj = getattr(rel, "main_stat", None)
            subs_obj = getattr(rel, "substats", None) or []
            if not main_obj or not subs_obj:
                continue
            main_prop = HOYO_STAT_ID.get(getattr(main_obj, "info", None) and getattr(main_obj.info, "id", 0))
            if not main_prop:
                continue
            try:
                main_val = float(str(getattr(main_obj, "value", "0")).replace("%", "").strip())
            except ValueError:
                main_val = estimate_main_val(main_prop, rarity, level)
            subs = []
            for st in subs_obj:
                sp = HOYO_STAT_ID.get(getattr(st, "info", None) and getattr(st.info, "id", 0))
                if not sp:
                    continue
                try:
                    sv = float(str(getattr(st, "value", "0")).replace("%", "").strip())
                except ValueError:
                    continue
                if sv > 0:
                    subs.append((sp, sv))
            if not subs:
                continue
            total += 1
            _, is_new = upsert_artifact(slot, set_name, rarity, level, main_prop, main_val, subs, owner=cname, source="hoyolab", icon=icon)
            if is_new:
                added += 1
    save_inventory()
    return {"characters": len(chars), "scannedArtifacts": total, "addedArtifacts": added, "weapons": weapons, "summary": inventory_summary()}


def _apply_stat(st, prop, val, char_elem_prop):
    if prop == "FIGHT_PROP_CRITICAL":
        st["cr"] += val
    elif prop == "FIGHT_PROP_CRITICAL_HURT":
        st["cd"] += val
    elif prop == "FIGHT_PROP_ATTACK_PERCENT":
        st["atk_pct"] += val
    elif prop == "FIGHT_PROP_ATTACK":
        st["flat_atk"] += val
    elif prop == "FIGHT_PROP_HP_PERCENT":
        st["hp_pct"] += val
    elif prop == "FIGHT_PROP_HP":
        st["flat_hp"] += val
    elif prop == "FIGHT_PROP_DEFENSE_PERCENT":
        st["def_pct"] += val
    elif prop == "FIGHT_PROP_DEFENSE":
        st["flat_def"] += val
    elif prop == "FIGHT_PROP_CHARGE_EFFICIENCY":
        st["er"] += val
    elif prop == "FIGHT_PROP_ELEMENT_MASTERY":
        st["em"] += val
    elif prop == char_elem_prop:
        st["dmg"] += val


def _apply_set_bonuses(st, set_counts):
    res_mult = 1.0
    react_bonus = 0.0
    er_to_dmg = 0.0
    for sname, cnt in set_counts.items():
        key = _norm_set(sname)
        entry = SET_BONUSES.get(key)
        if not entry:
            continue
        b2, b4 = entry
        for active, bonus in ((cnt >= 2, b2), (cnt >= 4, b4)):
            if not active:
                continue
            for k, v in bonus.items():
                if k == "res_mult":
                    res_mult *= v
                elif k == "react_bonus":
                    react_bonus += v
                elif k == "er_to_dmg":
                    er_to_dmg += v
                elif k in st:
                    st[k] += v
    return res_mult, react_bonus, er_to_dmg


def _eval_combo(base_no_art, char_base_hp, char_base_atk, char_base_def, scaling, react_weight, char_elem_prop,
                buff_list, combo_arts):
    st = dict(base_no_art)
    set_counts = {}
    for a in combo_arts:
        sn = a.get("setName", "")
        if sn:
            k = _norm_set(sn)
            set_counts[k] = set_counts.get(k, 0) + 1
        _apply_stat(st, a["mainProp"], a["mainVal"], char_elem_prop)
        for sp, sv in a["substats"]:
            _apply_stat(st, sp, sv, char_elem_prop)

    res_mult, react_bonus, er_to_dmg = _apply_set_bonuses(st, set_counts)
    # Team buffs
    for bid in buff_list:
        bf = TEAM_BUFFS.get(bid)
        if not bf:
            continue
        for k, v in bf.items():
            if k == "label":
                continue
            if k == "res_mult":
                res_mult *= v
            elif k in st:
                st[k] += v

    tot_hp = char_base_hp * (1.0 + st["hp_pct"] / 100.0) + st["flat_hp"]
    tot_atk = char_base_atk * (1.0 + st["atk_pct"] / 100.0) + st["flat_atk"]
    tot_def = char_base_def * (1.0 + st["def_pct"] / 100.0) + st["flat_def"]
    eff_dmg = st["dmg"] + min(max(st["er"], 100.0) * er_to_dmg, 75.0)
    if scaling == "HP":
        sc_val = tot_hp
    elif scaling == "DEF":
        sc_val = tot_def
    elif scaling == "EM":
        sc_val = tot_atk * 0.45 + max(st["em"], 0.0) * 3.0
    else:
        sc_val = tot_atk
    cr = min(max(st["cr"] / 100.0, 0.0), 1.0)
    cd = max(st["cd"] / 100.0, 0.0)
    em = max(st["em"], 0.0)
    em_bonus = (2.78 * em) / (em + 1400.0) + react_bonus
    react_mult = (1.0 - react_weight) + react_weight * 1.5 * (1.0 + em_bonus)
    score = sc_val * (1.0 + max(eff_dmg, 0.0) / 100.0) * (1.0 + cr * cd) * react_mult * res_mult
    return score, {
        "hp": round(tot_hp),
        "atk": round(tot_atk),
        "def": round(tot_def),
        "cr": round(st["cr"], 1),
        "cd": round(st["cd"], 1),
        "er": round(st["er"], 1),
        "em": round(em),
        "elemDmg": round(eff_dmg, 1),
    }, set_counts


def optimize_character(character, set_mode="any", min_er=100.0, allow_equipped=True, buffs=None):
    """Finds the highest-damage 5-artifact build for `character` from the unified inventory pool (<150 ms)."""
    buff_list = list(buffs or [])
    inv = load_inventory()
    cid = int(character.get("id", 0))
    cname = character.get("name", "")
    element = character.get("element", "None")
    prof = akasha.CHAR_PROFILES.get(cid)
    if prof:
        scaling, useful_props, _, react_weight = prof
    else:
        scaling = character.get("scaling", "ATK")
        useful_props = ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_ELEMENT_MASTERY")
        react_weight = 0.0

    _, char_elem_prop, _ = akasha.ELEMENT_DMG_PROP.get(element, ("30", "FIGHT_PROP_PHYSICAL_ADD_HURT", "Physical"))
    st_cur = character["stats"]
    if st_cur.get("elemLabel") == "Physical":
        char_elem_prop = "FIGHT_PROP_PHYSICAL_ADD_HURT"

    base_hp = float(st_cur["baseHp"])
    base_atk = float(st_cur["baseAtk"])
    base_def = float(st_cur["baseDef"])

    # Convert character's currently equipped artifacts into normalized pool entries
    cur_arts = []
    cur_art_ids = set()
    for a in character.get("artifacts") or []:
        subs = [[s["prop"], float(s["value"])] for s in (a.get("substats") or [])]
        aid = artifact_fingerprint(a["slot"], a.get("setName", ""), a.get("level", 20), a["mainProp"], subs)
        cur_art_ids.add(aid)
        cur_arts.append({
            "id": aid,
            "slot": a["slot"],
            "setName": a.get("setName", ""),
            "rarity": a.get("rarity", 5),
            "level": a.get("level", 20),
            "mainProp": a["mainProp"],
            "mainVal": float(a["mainVal"]),
            "substats": subs,
            "owner": cname,
            "source": "equipped",
            "icon": a.get("icon", ""),
        })

    # Strip currently equipped artifacts + their set bonuses from character's total stats to isolate character + weapon base
    art_st = {"hp_pct": 0.0, "flat_hp": 0.0, "atk_pct": 0.0, "flat_atk": 0.0, "def_pct": 0.0, "flat_def": 0.0, "cr": 0.0, "cd": 0.0, "er": 0.0, "em": 0.0, "dmg": 0.0}
    cur_sets = {}
    for a in cur_arts:
        if a["setName"]:
            k = _norm_set(a["setName"])
            cur_sets[k] = cur_sets.get(k, 0) + 1
        _apply_stat(art_st, a["mainProp"], a["mainVal"], char_elem_prop)
        for sp, sv in a["substats"]:
            _apply_stat(art_st, sp, sv, char_elem_prop)
    # Note: Enka fightPropMap ALREADY includes active 2pc stats (like +15% DMG, +18% ATK, +20% ER, +80 EM), NOT conditional 4pc combat buffs
    for sname, cnt in cur_sets.items():
        entry = SET_BONUSES.get(sname)
        if entry and cnt >= 2:
            for k, v in entry[0].items():
                if k in art_st:
                    art_st[k] += v

    cur_atk_pct_tot = ((st_cur["atk"] - art_st["flat_atk"]) / max(base_atk, 1.0) - 1.0) * 100.0
    cur_hp_pct_tot = ((st_cur["hp"] - art_st["flat_hp"]) / max(base_hp, 1.0) - 1.0) * 100.0
    cur_def_pct_tot = ((st_cur["def"] - art_st["flat_def"]) / max(base_def, 1.0) - 1.0) * 100.0
    base_no_art = {
        "hp_pct": cur_hp_pct_tot - art_st["hp_pct"],
        "flat_hp": 0.0,
        "atk_pct": cur_atk_pct_tot - art_st["atk_pct"],
        "flat_atk": 0.0,
        "def_pct": cur_def_pct_tot - art_st["def_pct"],
        "flat_def": 0.0,
        "cr": st_cur["cr"] - art_st["cr"],
        "cd": st_cur["cd"] - art_st["cd"],
        "er": st_cur["er"] - art_st["er"],
        "em": st_cur["em"] - art_st["em"],
        "dmg": st_cur["elemDmg"] - art_st["dmg"],
    }

    baseline_score, baseline_stats, _ = _eval_combo(
        base_no_art, base_hp, base_atk, base_def, scaling, react_weight, char_elem_prop, buff_list, cur_arts
    )
    baseline_score = max(baseline_score, 1.0)

    # Gather eligible pool per slot
    required_set = None
    if set_mode and set_mode.startswith("4pc:"):
        required_set = _norm_set(set_mode[4:])
    elif set_mode == "4pc_current":
        top_s = sorted(cur_sets.items(), key=lambda kv: kv[1], reverse=True)
        if top_s:
            required_set = top_s[0][0]

    by_slot = {s: [] for s in akasha.SLOT_ORDER}
    seen_slot_ids = set()
    # Always include currently equipped pieces first
    for a in cur_arts:
        by_slot[a["slot"]].append(a)
        seen_slot_ids.add(a["id"])
    for a in inv["artifacts"].values():
        if a["id"] in seen_slot_ids or a["slot"] not in by_slot:
            continue
        if a.get("rarity", 5) < 5 and a.get("level", 0) < 12:
            continue
        owner = a.get("owner", "")
        if not allow_equipped and owner and owner.lower() != cname.lower():
            continue
        by_slot[a["slot"]].append(a)
        seen_slot_ids.add(a["id"])

    # Fast per-slot heuristic pruning so 1,500+ artifact pools solve in <80 ms
    useful_set = set(useful_props)

    def piece_heuristic(a):
        sc = 0.0
        mp = a["mainProp"]
        if mp == char_elem_prop:
            sc += 55.0
        elif mp in ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT"):
            sc += 50.0
        elif (scaling == "HP" and mp == "FIGHT_PROP_HP_PERCENT") or (scaling == "DEF" and mp == "FIGHT_PROP_DEFENSE_PERCENT") or (scaling == "ATK" and mp == "FIGHT_PROP_ATTACK_PERCENT"):
            sc += 42.0
        elif mp == "FIGHT_PROP_ELEMENT_MASTERY" and (scaling == "EM" or react_weight > 0):
            sc += 40.0
        elif mp == "FIGHT_PROP_CHARGE_EFFICIENCY" and min_er > 130:
            sc += 34.0
        for sp, sv in a["substats"]:
            if sp == "FIGHT_PROP_CRITICAL":
                sc += sv * 3.0
            elif sp == "FIGHT_PROP_CRITICAL_HURT":
                sc += sv * 1.5
            elif sp in useful_set:
                sc += (sv / max(akasha.MAX_ROLL_5.get(sp, 1.0), 1.0)) * 5.0
        if required_set and _norm_set(a.get("setName", "")) == required_set:
            sc += 24.0
        return sc

    pruned = {}
    cap = 11 if not required_set else 14
    for slot in akasha.SLOT_ORDER:
        pool = by_slot[slot]
        if not pool:
            pruned[slot] = []
            continue
        ranked = sorted(pool, key=piece_heuristic, reverse=True)
        picked = []
        picked_ids = set()
        # Keep currently equipped + top overall + top required_set + top ER pieces (when min_er > 110)
        for a in pool:
            if a["id"] in cur_art_ids:
                picked.append(a); picked_ids.add(a["id"])
        for a in ranked:
            if a["id"] not in picked_ids:
                picked.append(a); picked_ids.add(a["id"])
            if len(picked) >= cap:
                break
        if required_set:
            for a in ranked:
                if _norm_set(a.get("setName", "")) == required_set and a["id"] not in picked_ids:
                    picked.append(a); picked_ids.add(a["id"])
                    if len(picked) >= cap + 5:
                        break
        if min_er > 110:
            er_ranked = sorted(pool, key=lambda x: (x["mainVal"] if x["mainProp"] == "FIGHT_PROP_CHARGE_EFFICIENCY" else 0.0) + sum(sv for sp, sv in x["substats"] if sp == "FIGHT_PROP_CHARGE_EFFICIENCY"), reverse=True)
            for a in er_ranked[:3]:
                if a["id"] not in picked_ids:
                    picked.append(a); picked_ids.add(a["id"])
        pruned[slot] = picked

    if any(not pruned[s] for s in akasha.SLOT_ORDER):
        return {
            "baselineStats": baseline_stats,
            "best": None,
            "message": "Need at least 1 artifact per slot in your pool to optimize.",
            "evaluated": 0,
            "poolSize": sum(len(v) for v in by_slot.values()),
        }

    # Fast vectorized NumPy search across pruned combinations (~30-80 ms for 100k+ combos!)
    t0 = time.time()
    fls, pls, snds, gobs, cirs = (pruned[s] for s in akasha.SLOT_ORDER)

    # Map set names -> compact integer IDs + precomputed 2pc/4pc bonus tables
    set_id_map = {"": 0}
    set_list = [""]
    for pool in (fls, pls, snds, gobs, cirs):
        for a in pool:
            k = _norm_set(a.get("setName", ""))
            if k not in set_id_map:
                set_id_map[k] = len(set_list)
                set_list.append(k)
    n_sets = len(set_list)
    b2_vec = np.zeros((n_sets, 11), np.float32)
    b4_vec = np.zeros((n_sets, 11), np.float32)
    b2_res = np.ones(n_sets, np.float32)
    b4_res = np.ones(n_sets, np.float32)
    b4_react = np.zeros(n_sets, np.float32)
    b4_er_dmg = np.zeros(n_sets, np.float32)
    _idx = {"hp_pct": 0, "flat_hp": 1, "atk_pct": 2, "flat_atk": 3, "def_pct": 4, "flat_def": 5, "cr": 6, "cd": 7, "er": 8, "em": 9, "dmg": 10}
    for sid, sname in enumerate(set_list):
        entry = SET_BONUSES.get(sname)
        if not entry:
            continue
        for k, v in entry[0].items():
            if k == "res_mult":
                b2_res[sid] *= v
            elif k in _idx:
                b2_vec[sid, _idx[k]] += v
        for k, v in entry[1].items():
            if k == "res_mult":
                b4_res[sid] *= v
            elif k == "react_bonus":
                b4_react[sid] += v
            elif k == "er_to_dmg":
                b4_er_dmg[sid] += v
            elif k in _idx:
                b4_vec[sid, _idx[k]] += v

    def encode_pool(pool):
        vecs = np.zeros((len(pool), 11), np.float32)
        sids = np.zeros(len(pool), np.int32)
        for i, a in enumerate(pool):
            st = {k: 0.0 for k in _idx}
            _apply_stat(st, a["mainProp"], a["mainVal"], char_elem_prop)
            for sp, sv in a["substats"]:
                _apply_stat(st, sp, sv, char_elem_prop)
            for k, col in _idx.items():
                vecs[i, col] = st[k]
            sids[i] = set_id_map[_norm_set(a.get("setName", ""))]
        return vecs, sids

    vf, sf = encode_pool(fls)
    vp, sp_ = encode_pool(pls)
    vs, ss = encode_pool(snds)
    vg, sg = encode_pool(gobs)
    vc, sc_ = encode_pool(cirs)

    # Pre-bake base_no_art + team buffs into a single 11-float vector + scalar res multiplier
    base_vec = np.array([base_no_art[k] for k in _idx], dtype=np.float32)
    buff_res = 1.0
    for bid in buff_list:
        bf = TEAM_BUFFS.get(bid)
        if not bf:
            continue
        for k, v in bf.items():
            if k == "res_mult":
                buff_res *= v
            elif k in _idx:
                base_vec[_idx[k]] += v

    # Vectorize all (goblet x circlet) pairs upfront -> shape (G*C, 11)
    ng, nc = len(gobs), len(cirs)
    gc_n = ng * nc
    vgc = (vg[:, None, :] + vc[None, :, :]).reshape(gc_n, 11)
    sg_flat = np.repeat(sg, nc)
    sc_flat = np.tile(sc_, ng)
    req_sid = set_id_map.get(required_set, -1) if required_set else -1
    req_gc = ((sg_flat == req_sid).astype(np.int32) + (sc_flat == req_sid).astype(np.int32)) if req_sid > 0 else None
    max_er_gc = float(vgc[:, 8].max()) + 20.0
    max_er_s = float(vs[:, 8].max()) + max_er_gc
    max_er_p = float(vp[:, 8].max()) + max_er_s

    best_score = -1.0
    best_idx = None
    evaluated = 0
    for i_f in range(len(fls)):
        v1 = base_vec + vf[i_f]
        if v1[8] + max_er_p < min_er:
            continue
        s1 = int(sf[i_f])
        r1 = 1 if (req_sid > 0 and s1 == req_sid) else 0
        for i_p in range(len(pls)):
            v2 = v1 + vp[i_p]
            if v2[8] + max_er_s < min_er:
                continue
            s2 = int(sp_[i_p])
            r2 = r1 + (1 if (req_sid > 0 and s2 == req_sid) else 0)
            if req_sid > 0 and r2 + 3 < 4:
                continue
            for i_s in range(len(snds)):
                v3 = v2 + vs[i_s]
                if v3[8] + max_er_gc < min_er:
                    continue
                s3 = int(ss[i_s])
                r3 = r2 + (1 if (req_sid > 0 and s3 == req_sid) else 0)
                if req_sid > 0 and r3 + 2 < 4:
                    continue
                if req_sid > 0:
                    valid_mask = (r3 + req_gc) >= 4
                    if not valid_mask.any():
                        continue
                    idx_valid = np.nonzero(valid_mask)[0]
                    tot = v3 + vgc[idx_valid]
                    s4_arr = sg_flat[idx_valid]
                    s5_arr = sc_flat[idx_valid]
                else:
                    idx_valid = None
                    tot = v3 + vgc
                    s4_arr = sg_flat
                    s5_arr = sc_flat
                n_cur = len(tot)
                evaluated += n_cur

                # Vectorized set-bonus count across the 5 slots (only non-zero set IDs present among s1,s2,s3,s4,s5)
                res_m = np.full(n_cur, buff_res, dtype=np.float32)
                react_b = np.zeros(n_cur, dtype=np.float32)
                er_dmg = np.zeros(n_cur, dtype=np.float32)
                # Candidate sets that can possibly reach >= 2 pieces:
                cand_sets = {s for s in (s1, s2, s3) if s > 0}
                for sid in cand_sets:
                    c_fixed = (1 if s1 == sid else 0) + (1 if s2 == sid else 0) + (1 if s3 == sid else 0)
                    cnt = c_fixed + (s4_arr == sid).astype(np.int32) + (s5_arr == sid).astype(np.int32)
                    m2 = cnt >= 2
                    if m2.any():
                        tot[m2] += b2_vec[sid]
                        if b2_res[sid] != 1.0:
                            res_m[m2] *= b2_res[sid]
                        m4 = cnt >= 4
                        if m4.any():
                            tot[m4] += b4_vec[sid]
                            if b4_res[sid] != 1.0:
                                res_m[m4] *= b4_res[sid]
                            if b4_react[sid] != 0.0:
                                react_b[m4] += b4_react[sid]
                            if b4_er_dmg[sid] != 0.0:
                                er_dmg[m4] += b4_er_dmg[sid]
                # Also handle a 2pc formed solely by goblet + circlet (s4 == s5 > 0 and not in cand_sets)
                same45 = (s4_arr > 0) & (s4_arr == s5_arr)
                if same45.any():
                    for sid in np.unique(s4_arr[same45]):
                        sid_i = int(sid)
                        if sid_i not in cand_sets:
                            m2 = same45 & (s4_arr == sid_i)
                            tot[m2] += b2_vec[sid_i]
                            if b2_res[sid_i] != 1.0:
                                res_m[m2] *= b2_res[sid_i]

                er_ok = tot[:, 8] + 0.05 >= min_er
                if not er_ok.any():
                    continue
                tot_hp = base_hp * (1.0 + tot[:, 0] * 0.01) + tot[:, 1]
                tot_atk = base_atk * (1.0 + tot[:, 2] * 0.01) + tot[:, 3]
                tot_def = base_def * (1.0 + tot[:, 4] * 0.01) + tot[:, 5]
                eff_dmg = tot[:, 10] + np.minimum(np.maximum(tot[:, 8], 100.0) * er_dmg, 75.0)
                if scaling == "HP":
                    sc_val = tot_hp
                elif scaling == "DEF":
                    sc_val = tot_def
                elif scaling == "EM":
                    sc_val = tot_atk * 0.45 + np.maximum(tot[:, 9], 0.0) * 3.0
                else:
                    sc_val = tot_atk
                cr = np.clip(tot[:, 6] * 0.01, 0.0, 1.0)
                cd = np.maximum(tot[:, 7] * 0.01, 0.0)
                em = np.maximum(tot[:, 9], 0.0)
                em_bonus = (2.78 * em) / (em + 1400.0) + react_b
                react_m = (1.0 - react_weight) + react_weight * 1.5 * (1.0 + em_bonus)
                scores = sc_val * (1.0 + np.maximum(eff_dmg, 0.0) * 0.01) * (1.0 + cr * cd) * react_m * res_m
                scores = np.where(er_ok, scores, -1.0)
                loc_best = int(np.argmax(scores))
                loc_sc = float(scores[loc_best])
                if loc_sc > best_score:
                    best_score = loc_sc
                    gc_i = int(idx_valid[loc_best]) if idx_valid is not None else loc_best
                    best_idx = (i_f, i_p, i_s, gc_i // nc, gc_i % nc)

    elapsed_ms = round((time.time() - t0) * 1000.0, 1)
    if best_idx is None:
        return {
            "baselineStats": baseline_stats,
            "best": None,
            "message": f"No combination reached {min_er:.0f}% ER with the selected set filter. Try lowering Min ER% or enabling 'Borrow from other characters'.",
            "evaluated": evaluated,
            "elapsedMs": elapsed_ms,
            "poolSize": sum(len(v) for v in by_slot.values()),
        }

    combo = (fls[best_idx[0]], pls[best_idx[1]], snds[best_idx[2]], gobs[best_idx[3]], cirs[best_idx[4]])
    best_score, stats_out, sets_out = _eval_combo(
        base_no_art, base_hp, base_atk, base_def, scaling, react_weight, char_elem_prop, buff_list, combo
    )
    delta_pct = round(((best_score / baseline_score) - 1.0) * 100.0, 1)
    # Format output artifacts with CV, RV%, and exact transfer instruction
    out_arts = []
    swaps_needed = 0
    for a in combo:
        scored = akasha.score_artifact(a["substats"], rarity=a.get("rarity", 5), level=a.get("level", 20), useful_props=useful_props, main_prop=a["mainProp"])
        same_piece = a["id"] in cur_art_ids
        if not same_piece:
            swaps_needed += 1
        owner = a.get("owner", "")
        if same_piece:
            from_label = "Takılı"
        elif owner and owner.lower() != cname.lower():
            from_label = f"{owner}'den al"
        else:
            from_label = "Çantadan"
        out_arts.append({
            "slot": a["slot"],
            "slotLabel": next((lbl for sid, lbl in akasha.SLOT_NAMES.values() if sid == a["slot"]), a["slot"].title()),
            "setName": a.get("setName", ""),
            "level": a.get("level", 20),
            "rarity": a.get("rarity", 5),
            "mainLabel": akasha.STAT_SHORT.get(a["mainProp"], a["mainProp"]),
            "mainVal": a["mainVal"],
            "mainPct": a["mainProp"] in akasha.PCT_STATS,
            "same": same_piece,
            "fromLabel": from_label,
            "owner": owner,
            **scored,
        })

    active_sets = [f"{cnt}pc {name.title()}" for name, cnt in sorted(sets_out.items(), key=lambda kv: kv[1], reverse=True) if cnt >= 2]
    return {
        "baselineStats": baseline_stats,
        "best": {
            "deltaPct": delta_pct,
            "swapsNeeded": swaps_needed,
            "stats": stats_out,
            "sets": active_sets,
            "totalCv": round(sum(a["cv"] for a in out_arts), 1),
            "totalRv": int(sum(a["rvUseful"] for a in out_arts)),
            "artifacts": out_arts,
        },
        "evaluated": evaluated,
        "elapsedMs": elapsed_ms,
        "poolSize": sum(len(v) for v in by_slot.values()),
    }
