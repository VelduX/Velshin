"""Enka.Network + Akasha.cv build analyzer, artifact CV/RV% scorer, and weapon/main-stat damage comparator.

100% passive and public-UID only: zero login, zero cookies, zero game interaction.
"""
import json
import math
import time
import urllib.error
import urllib.request
from pathlib import Path

import paths

USER_AGENT = "Velshin/1.1 (https://github.com/VelduX/Velshin)"
ENKA_UID_URL = "https://enka.network/api/uid/{uid}"
AKASHA_CALC_URL = "https://akasha.cv/api/getCalculationsForUser/{uid}"
AKASHA_USER_URL = "https://akasha.cv/api/user/{uid}"
ENKA_CHARS_URL = "https://raw.githubusercontent.com/EnkaNetwork/API-docs/master/store/characters.json"
ENKA_LOC_URL = "https://raw.githubusercontent.com/EnkaNetwork/API-docs/master/store/loc.json"
STORE_TTL = 7 * 86400
UID_CACHE_TTL = 90

# Official Genshin 5-star and 4-star single max substat rolls (used for Akasha-style RV%)
MAX_ROLL_5 = {
    "FIGHT_PROP_CRITICAL": 3.89,
    "FIGHT_PROP_CRITICAL_HURT": 7.77,
    "FIGHT_PROP_ATTACK_PERCENT": 5.83,
    "FIGHT_PROP_HP_PERCENT": 5.83,
    "FIGHT_PROP_DEFENSE_PERCENT": 7.29,
    "FIGHT_PROP_CHARGE_EFFICIENCY": 6.48,
    "FIGHT_PROP_ELEMENT_MASTERY": 23.31,
    "FIGHT_PROP_ATTACK": 19.45,
    "FIGHT_PROP_HP": 298.75,
    "FIGHT_PROP_DEFENSE": 23.15,
}
MAX_ROLL_4 = {k: v * 0.8 for k, v in MAX_ROLL_5.items()}

STAT_SHORT = {
    "FIGHT_PROP_CRITICAL": "CRIT Rate",
    "FIGHT_PROP_CRITICAL_HURT": "CRIT DMG",
    "FIGHT_PROP_ATTACK_PERCENT": "ATK%",
    "FIGHT_PROP_HP_PERCENT": "HP%",
    "FIGHT_PROP_DEFENSE_PERCENT": "DEF%",
    "FIGHT_PROP_CHARGE_EFFICIENCY": "ER%",
    "FIGHT_PROP_ELEMENT_MASTERY": "EM",
    "FIGHT_PROP_ATTACK": "ATK",
    "FIGHT_PROP_HP": "HP",
    "FIGHT_PROP_DEFENSE": "DEF",
    "FIGHT_PROP_HEAL_ADD": "Healing%",
    "FIGHT_PROP_PHYSICAL_ADD_HURT": "Physical%",
    "FIGHT_PROP_FIRE_ADD_HURT": "Pyro%",
    "FIGHT_PROP_ELEC_ADD_HURT": "Electro%",
    "FIGHT_PROP_WATER_ADD_HURT": "Hydro%",
    "FIGHT_PROP_GRASS_ADD_HURT": "Dendro%",
    "FIGHT_PROP_WIND_ADD_HURT": "Anemo%",
    "FIGHT_PROP_ROCK_ADD_HURT": "Geo%",
    "FIGHT_PROP_ICE_ADD_HURT": "Cryo%",
}

PCT_STATS = {
    "FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT",
    "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_DEFENSE_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY",
    "FIGHT_PROP_HEAL_ADD", "FIGHT_PROP_PHYSICAL_ADD_HURT", "FIGHT_PROP_FIRE_ADD_HURT",
    "FIGHT_PROP_ELEC_ADD_HURT", "FIGHT_PROP_WATER_ADD_HURT", "FIGHT_PROP_GRASS_ADD_HURT",
    "FIGHT_PROP_WIND_ADD_HURT", "FIGHT_PROP_ROCK_ADD_HURT", "FIGHT_PROP_ICE_ADD_HURT",
}

SLOT_NAMES = {
    "EQUIP_BRACER": ("flower", "Flower"),
    "EQUIP_NECKLACE": ("plume", "Plume"),
    "EQUIP_SHOES": ("sands", "Sands"),
    "EQUIP_RING": ("goblet", "Goblet"),
    "EQUIP_DRESS": ("circlet", "Circlet"),
}
SLOT_ORDER = ("flower", "plume", "sands", "goblet", "circlet")

ELEMENT_DMG_PROP = {
    "Fire": ("40", "FIGHT_PROP_FIRE_ADD_HURT", "Pyro"),
    "Electric": ("41", "FIGHT_PROP_ELEC_ADD_HURT", "Electro"),
    "Water": ("42", "FIGHT_PROP_WATER_ADD_HURT", "Hydro"),
    "Grass": ("43", "FIGHT_PROP_GRASS_ADD_HURT", "Dendro"),
    "Wind": ("44", "FIGHT_PROP_WIND_ADD_HURT", "Anemo"),
    "Rock": ("45", "FIGHT_PROP_ROCK_ADD_HURT", "Geo"),
    "Ice": ("46", "FIGHT_PROP_ICE_ADD_HURT", "Cryo"),
}

# Character scaling & useful substat profiles (avatarId -> scaling, useful substats, rec ER%, reaction weight)
# Scaling: "ATK", "HP", "DEF", "EM"
CHAR_PROFILES = {
    # Hydro
    10000087: ("HP", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 120, 0.0),  # Neuvillette
    10000089: ("HP", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 160, 0.0),  # Furina
    10000060: ("HP", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 175, 0.0),  # Yelan
    10000102: ("HP", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.75),  # Mualani
    10000025: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 190, 0.0),  # Xingqiu
    10000033: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_CHARGE_EFFICIENCY"), 120, 0.35),  # Tartaglia
    10000070: ("HP", ("FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_HP", "FIGHT_PROP_CHARGE_EFFICIENCY"), 120, 0.0),  # Nilou
    10000054: ("HP", ("FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_HP", "FIGHT_PROP_ELEMENT_MASTERY"), 160, 0.0),  # Kokomi
    # Pyro
    10000096: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.40),  # Arlecchino
    10000106: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.65),  # Mavuika
    10000046: ("HP", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.75),  # Hu Tao
    10000023: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_CHARGE_EFFICIENCY"), 200, 0.65),  # Xiangling
    10000032: ("HP", ("FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT"), 210, 0.0),  # Bennett
    10000049: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.45),  # Yoimiya
    10000084: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 115, 0.0),  # Lyney
    # Electro
    10000052: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 220, 0.0),  # Raiden
    10000098: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.25),  # Clorinde
    10000031: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 120, 0.25),  # Fischl
    10000058: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_CHARGE_EFFICIENCY"), 130, 0.30),  # Yae Miko
    10000065: ("EM", ("FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_HP", "FIGHT_PROP_CHARGE_EFFICIENCY"), 110, 0.0),  # Kuki Shinobu
    10000111: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 120, 0.0),  # Varesa
    # Dendro
    10000073: ("EM", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 125, 0.35),  # Nahida
    10000078: ("EM", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 125, 0.45),  # Alhaitham
    10000101: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 115, 0.0),  # Kinich
    10000099: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 120, 0.0),  # Emilie
    # Cryo
    10000002: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 135, 0.0),  # Ayaka
    10000037: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.35),  # Ganyu
    10000086: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.35),  # Wriothesley
    10000107: ("EM", ("FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT"), 165, 0.0),  # Citlali
    10000112: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 140, 0.0),  # Escoffier
    10000114: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT"), 100, 0.0),  # Skirk
    # Anemo
    10000047: ("EM", ("FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_CRITICAL", "FIGHT_PROP_ATTACK_PERCENT"), 165, 0.0),  # Kazuha
    10000026: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 125, 0.0),  # Xiao
    10000075: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT"), 100, 0.0),  # Wanderer
    10000104: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"), 100, 0.45),  # Chasca
    # Geo
    10000091: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 125, 0.0),  # Navia
    10000057: ("DEF", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_DEFENSE_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 130, 0.0),  # Itto
    10000094: ("DEF", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_DEFENSE_PERCENT", "FIGHT_PROP_ATTACK_PERCENT"), 100, 0.0),  # Chiori
    10000103: ("DEF", ("FIGHT_PROP_DEFENSE_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_CRITICAL"), 165, 0.0),  # Xilonen
    10000030: ("HP", ("FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_HP"), 110, 0.0),  # Zhongli
    10000038: ("DEF", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_DEFENSE_PERCENT"), 100, 0.0),  # Albedo
    # Physical
    10000051: ("ATK", ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY"), 130, 0.0),  # Eula
}

# Curated Level-90 Weapon Benchmark Database by Enka WeaponType (R1 for 5*, R5 for 4*)
# Each entry: (name, rarity, refine, base_atk, sub_stat, sub_val, passive_bonuses_dict)
WEAPONS_DB = {
    "WEAPON_SWORD_ONE_HAND": [
        ("Mistsplitter Reforged", 5, 1, 674, "FIGHT_PROP_CRITICAL_HURT", 44.1, {"dmg": 28.0}),
        ("Primordial Jade Cutter", 5, 1, 542, "FIGHT_PROP_CRITICAL", 44.1, {"hp_pct": 20.0, "hp_to_atk": 0.012}),
        ("Splendor of Tranquil Waters", 5, 1, 542, "FIGHT_PROP_CRITICAL_HURT", 88.2, {"hp_pct": 28.0, "dmg": 24.0}),
        ("Light of Foliar Incision", 5, 1, 542, "FIGHT_PROP_CRITICAL_HURT", 88.2, {"cr": 4.0, "em_dmg": 0.14}),
        ("Haran Geppaku Futsu", 5, 1, 608, "FIGHT_PROP_CRITICAL", 33.1, {"dmg": 32.0}),
        ("Absolution", 5, 1, 674, "FIGHT_PROP_CRITICAL_HURT", 44.1, {"cd": 20.0, "dmg": 32.0}),
        ("Uraku Misugiri", 5, 1, 542, "FIGHT_PROP_CRITICAL_HURT", 88.2, {"def_pct": 20.0, "dmg": 32.0}),
        ("Wolf-Fang", 4, 5, 510, "FIGHT_PROP_CRITICAL", 27.6, {"dmg": 32.0, "cr": 8.0}),
        ("Harbinger of Dawn", 3, 5, 401, "FIGHT_PROP_CRITICAL_HURT", 46.9, {"cr": 28.0}),
        ("Finale of the Deep", 4, 5, 565, "FIGHT_PROP_ATTACK_PERCENT", 27.6, {"atk_pct": 24.0, "flat_atk": 250.0}),
        ("Fleuve Cendre Ferryman", 4, 5, 510, "FIGHT_PROP_CHARGE_EFFICIENCY", 45.9, {"cr": 16.0, "er": 32.0}),
        ("Sacrificial Sword", 4, 5, 454, "FIGHT_PROP_CHARGE_EFFICIENCY", 61.3, {}),
        ("Favonius Sword", 4, 5, 454, "FIGHT_PROP_CHARGE_EFFICIENCY", 61.3, {}),
        ("Aquila Favonia", 5, 1, 674, "FIGHT_PROP_PHYSICAL_ADD_HURT", 41.3, {"atk_pct": 20.0}),
        ("Skyward Blade", 5, 1, 608, "FIGHT_PROP_CHARGE_EFFICIENCY", 55.1, {"cr": 4.0}),
        ("Iron Sting", 4, 5, 510, "FIGHT_PROP_ELEMENT_MASTERY", 165.0, {"dmg": 24.0}),
    ],
    "WEAPON_CLAYMORE": [
        ("A Thousand Blazing Suns", 5, 1, 741, "FIGHT_PROP_CRITICAL", 11.0, {"cd": 20.0, "atk_pct": 28.0}),
        ("Verdict", 5, 1, 674, "FIGHT_PROP_CRITICAL", 22.1, {"atk_pct": 20.0, "dmg": 36.0}),
        ("Redhorn Stonethresher", 5, 1, 542, "FIGHT_PROP_CRITICAL_HURT", 88.2, {"def_pct": 28.0, "dmg": 18.0}),
        ("Beacon of the Reed Sea", 5, 1, 608, "FIGHT_PROP_CRITICAL", 33.1, {"atk_pct": 40.0, "hp_pct": 32.0}),
        ("Fang of the Mountain King", 5, 1, 741, "FIGHT_PROP_CRITICAL", 11.0, {"dmg": 45.0}),
        ("Wolf's Gravestone", 5, 1, 608, "FIGHT_PROP_ATTACK_PERCENT", 49.6, {"atk_pct": 35.0}),
        ("Serpent Spine", 4, 5, 510, "FIGHT_PROP_CRITICAL", 27.6, {"dmg": 50.0}),
        ("Tidal Shadow", 4, 5, 510, "FIGHT_PROP_ATTACK_PERCENT", 41.3, {"atk_pct": 48.0}),
        ("Earth Shaker", 4, 5, 565, "FIGHT_PROP_ATTACK_PERCENT", 27.6, {"dmg": 32.0}),
        ("Rainslasher", 4, 5, 510, "FIGHT_PROP_ELEMENT_MASTERY", 165.0, {"dmg": 36.0}),
        ("Whiteblind", 4, 5, 510, "FIGHT_PROP_DEFENSE_PERCENT", 51.7, {"def_pct": 48.0, "atk_pct": 48.0}),
    ],
    "WEAPON_POLE": [
        ("Staff of Homa", 5, 1, 608, "FIGHT_PROP_CRITICAL_HURT", 66.2, {"hp_pct": 20.0, "hp_to_atk": 0.012}),
        ("Crimson Moon's Semblance", 5, 1, 674, "FIGHT_PROP_CRITICAL", 22.1, {"dmg": 36.0}),
        ("Staff of the Scarlet Sands", 5, 1, 542, "FIGHT_PROP_CRITICAL", 44.1, {"em_to_atk": 0.90}),
        ("Engulfing Lightning", 5, 1, 608, "FIGHT_PROP_CHARGE_EFFICIENCY", 55.1, {"er": 30.0, "er_to_atk": 0.28}),
        ("Primordial Jade Winged-Spear", 5, 1, 674, "FIGHT_PROP_CRITICAL", 22.1, {"atk_pct": 22.4, "dmg": 12.0}),
        ("Lumidouce Elegy", 5, 1, 608, "FIGHT_PROP_CRITICAL", 33.1, {"atk_pct": 15.0, "dmg": 36.0}),
        ("Deathmatch", 4, 5, 454, "FIGHT_PROP_CRITICAL", 36.8, {"atk_pct": 36.0}),
        ("Ballad of the Fjords", 4, 5, 510, "FIGHT_PROP_CRITICAL", 27.6, {"em": 240.0}),
        ("The Catch", 4, 5, 510, "FIGHT_PROP_CHARGE_EFFICIENCY", 45.9, {"dmg": 32.0, "cr": 12.0}),
        ("Dragon's Bane", 4, 5, 454, "FIGHT_PROP_ELEMENT_MASTERY", 221.0, {"dmg": 36.0}),
        ("White Tassel", 3, 5, 401, "FIGHT_PROP_CRITICAL", 23.4, {"dmg": 36.0}),
    ],
    "WEAPON_BOW": [
        ("Aqua Simulacra", 5, 1, 542, "FIGHT_PROP_CRITICAL_HURT", 88.2, {"hp_pct": 16.0, "dmg": 20.0}),
        ("Polar Star", 5, 1, 608, "FIGHT_PROP_CRITICAL", 33.1, {"dmg": 12.0, "atk_pct": 30.0}),
        ("The First Great Magic", 5, 1, 608, "FIGHT_PROP_CRITICAL_HURT", 66.2, {"dmg": 16.0, "atk_pct": 32.0}),
        ("Astral Vulture's Crimson Plumage", 5, 1, 608, "FIGHT_PROP_CRITICAL_HURT", 66.2, {"atk_pct": 24.0, "dmg": 36.0}),
        ("Thundering Pulse", 5, 1, 608, "FIGHT_PROP_CRITICAL_HURT", 66.2, {"atk_pct": 20.0, "dmg": 32.0}),
        ("Hunter's Path", 5, 1, 542, "FIGHT_PROP_CRITICAL", 44.1, {"dmg": 12.0, "em_dmg": 0.16}),
        ("Skyward Harp", 5, 1, 674, "FIGHT_PROP_CRITICAL", 22.1, {"cd": 20.0}),
        ("Amos' Bow", 5, 1, 608, "FIGHT_PROP_ATTACK_PERCENT", 49.6, {"dmg": 36.0}),
        ("The Stringless", 4, 5, 510, "FIGHT_PROP_ELEMENT_MASTERY", 165.0, {"dmg": 48.0}),
        ("Chain Breaker", 4, 5, 565, "FIGHT_PROP_ATTACK_PERCENT", 27.6, {"atk_pct": 28.8, "em": 48.0}),
        ("Favonius Warbow", 4, 5, 454, "FIGHT_PROP_CHARGE_EFFICIENCY", 61.3, {}),
    ],
    "WEAPON_CATALYST": [
        ("Tome of the Eternal Flow", 5, 1, 542, "FIGHT_PROP_CRITICAL_HURT", 88.2, {"hp_pct": 16.0, "dmg": 42.0}),
        ("Surf's Up", 5, 1, 542, "FIGHT_PROP_CRITICAL_HURT", 88.2, {"hp_pct": 20.0, "dmg": 48.0}),
        ("A Thousand Floating Dreams", 5, 1, 542, "FIGHT_PROP_ELEMENT_MASTERY", 265.0, {"em": 64.0, "dmg": 20.0}),
        ("Cashflow Supervision", 5, 1, 674, "FIGHT_PROP_CRITICAL", 22.1, {"atk_pct": 16.0, "dmg": 36.0}),
        ("Kagura's Verity", 5, 1, 608, "FIGHT_PROP_CRITICAL_HURT", 66.2, {"dmg": 36.0}),
        ("Tulaytullah's Remembrance", 5, 1, 674, "FIGHT_PROP_CRITICAL_HURT", 44.1, {"dmg": 36.0}),
        ("Lost Prayer to the Sacred Winds", 5, 1, 608, "FIGHT_PROP_CRITICAL", 33.1, {"dmg": 24.0}),
        ("Sacrificial Jade", 4, 5, 454, "FIGHT_PROP_CRITICAL", 36.8, {"hp_pct": 64.0, "em": 80.0}),
        ("The Widsith", 4, 5, 510, "FIGHT_PROP_CRITICAL_HURT", 55.1, {"dmg": 32.0, "atk_pct": 30.0}),
        ("Prototype Amber", 4, 5, 510, "FIGHT_PROP_HP_PERCENT", 41.3, {}),
        ("Ring of Yaxche", 4, 5, 510, "FIGHT_PROP_HP_PERCENT", 41.3, {"dmg": 32.0}),
        ("Thrilling Tales of Dragon Slayers", 3, 5, 401, "FIGHT_PROP_HP_PERCENT", 35.2, {}),
    ],
}

# Level-20 5-star main stat values for main-stat swap simulator
MAINSTAT_L20 = {
    "FIGHT_PROP_ATTACK_PERCENT": 46.6,
    "FIGHT_PROP_HP_PERCENT": 46.6,
    "FIGHT_PROP_DEFENSE_PERCENT": 58.3,
    "FIGHT_PROP_ELEMENT_MASTERY": 186.5,
    "FIGHT_PROP_CHARGE_EFFICIENCY": 51.8,
    "FIGHT_PROP_CRITICAL": 31.1,
    "FIGHT_PROP_CRITICAL_HURT": 62.2,
    "ELEM_DMG": 46.6,
}

_store_cache = None
_uid_cache = {}


def _http_json(url, timeout=14):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def load_store():
    """Loads & caches Enka character metadata + English names (refreshed weekly)."""
    global _store_cache
    store_path = paths.DATA_DIR / "enka_store.json"
    if _store_cache is not None:
        return _store_cache
    if store_path.exists() and (time.time() - store_path.stat().st_mtime) < STORE_TTL:
        try:
            _store_cache = json.loads(store_path.read_text(encoding="utf8"))
            return _store_cache
        except (OSError, ValueError):
            pass
    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    chars = _http_json(ENKA_CHARS_URL, timeout=20)
    loc_all = _http_json(ENKA_LOC_URL, timeout=25)
    loc_en = loc_all.get("en", {})
    # Keep only English map entries referenced by characters/weapons/artifacts to stay lightweight
    data = {"chars": chars, "loc": loc_en}
    try:
        tmp = store_path.with_suffix(".tmp.json")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        tmp.replace(store_path)
    except OSError:
        pass
    _store_cache = data
    return data


def artifact_tier(rv_useful, useful_lines, total_lines, cv, level=20):
    """Akasha-style RV%-driven quality tier: God Roll is the pinnacle and requires high useful RV% across useful substats."""
    # Scale thresholds fairly for unmaxed (< +20) artifacts based on their current roll budget (4..9 rolls)
    cur_rolls = max(3, min(9, (3 if total_lines == 3 and level < 4 else 4) + (level // 4)))
    s = cur_rolls / 9.0
    all_useful = total_lines >= 4 and useful_lines >= 4
    if (all_useful and rv_useful >= 620.0 * s) or rv_useful >= 700.0 * s:
        return ("god", "God Roll")
    if rv_useful >= 500.0 * s or (cv >= 35.0 * s and rv_useful >= 430.0 * s):
        return ("great", "Çok İyi")
    if rv_useful >= 360.0 * s or cv >= 24.0 * s:
        return ("good", "İyi")
    if rv_useful >= 220.0 * s:
        return ("mid", "Orta")
    return ("low", "Zayıf")


def score_artifact(substats, rarity=5, level=20, useful_props=None, main_prop=None):
    """Computes exact CV, Akasha-style RV%, per-substat roll quality, and +20 potential for any artifact.

    substats: list of (prop_id, float_value)
    """
    useful = set(useful_props or ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_ELEMENT_MASTERY"))
    rolls_tbl = MAX_ROLL_5 if rarity >= 5 else MAX_ROLL_4
    cr = cd = 0.0
    rv_total = 0.0
    rv_useful = 0.0
    details = []
    for prop, val in substats:
        val = float(val)
        if prop == "FIGHT_PROP_CRITICAL":
            cr += val
        elif prop == "FIGHT_PROP_CRITICAL_HURT":
            cd += val
        max_r = rolls_tbl.get(prop, 1.0)
        rv = (val / max_r) * 100.0 if max_r > 0 else 0.0
        est_rolls = max(1, int(round(val / (max_r * 0.85)))) if val > 0 and max_r > 0 else 0
        is_useful = prop in useful
        rv_total += rv
        if is_useful:
            rv_useful += rv
        details.append({
            "prop": prop,
            "label": STAT_SHORT.get(prop, prop),
            "value": round(val, 1),
            "pct": prop in PCT_STATS,
            "rv": int(round(rv)),
            "rolls": est_rolls,
            "useful": is_useful,
        })
    cv = round(2.0 * cr + cd, 1)
    useful_lines = sum(1 for d in details if d["useful"])
    tier_id, tier_label = artifact_tier(rv_useful, useful_lines, len(details), cv, level=level)

    # +20 Upgrade Potential (for unmaxed 5-star pieces — also powers the live in-game scanner!)
    potential = None
    if rarity >= 5 and level < 20:
        milestones_left = sum(1 for m in (4, 8, 12, 16, 20) if level < m)
        is_3liner = len(substats) == 3
        has_cr = cr > 0
        has_cd = cd > 0
        crit_lines = int(has_cr) + int(has_cd)
        rolls_for_subs = max(0, milestones_left - (1 if is_3liner else 0))
        # Avg 5* crit roll adds 6.61 CV (0.85 * 7.77); max adds 7.77 CV
        # If 3-liner missing a crit stat, 4th line has ~10% chance per missing crit stat (unless main stat blocks it)
        prob_new_crit = 0.0
        if is_3liner:
            missing = (0 if (has_cr or main_prop == "FIGHT_PROP_CRITICAL") else 1) + (0 if (has_cd or main_prop == "FIGHT_PROP_CRITICAL_HURT") else 1)
            prob_new_crit = min(missing * 0.125, 0.30)
        eff_crit_lines = crit_lines + prob_new_crit
        avg_cv = round(cv + (prob_new_crit * 6.61) + rolls_for_subs * (eff_crit_lines / 4.0) * 6.61, 1)
        max_lines_possible = min(2, crit_lines + (1 if is_3liner and crit_lines < 2 else 0))
        max_cv = round(cv + ((7.77 if (is_3liner and max_lines_possible > crit_lines) else 0.0) + (rolls_for_subs * 7.77 if max_lines_possible > 0 else 0.0)), 1)
        useful_lines = sum(1 for d in details if d["useful"])
        if (crit_lines == 2) or (avg_cv >= 28.0) or (useful_lines >= 3 and crit_lines >= 1):
            verdict = ("must", "Must Roll")
        elif crit_lines >= 1 or (is_3liner and useful_lines >= 2):
            verdict = ("try", "Test +4/+8")
        elif useful_lines >= 3:
            verdict = ("support", "Support Piece")
        else:
            verdict = ("fodder", "Likely Fodder")
        potential = {
            "rollsLeft": milestones_left,
            "is3Liner": is_3liner,
            "avgCv": avg_cv,
            "maxCv": max_cv,
            "verdictId": verdict[0],
            "verdict": verdict[1],
        }

    return {
        "cv": cv,
        "tierId": tier_id,
        "tier": tier_label,
        "rvUseful": int(round(rv_useful)),
        "rvTotal": int(round(rv_total)),
        "substats": details,
        "potential": potential,
    }


def _damage_score(scaling_val, dmg_pct, cr_pct, cd_pct, em, react_weight):
    cr = min(max(cr_pct / 100.0, 0.0), 1.0)
    cd = max(cd_pct / 100.0, 0.0)
    crit_mult = 1.0 + cr * cd
    dmg_mult = 1.0 + max(dmg_pct, 0.0) / 100.0
    # Vaporize/Melt EM bonus (2.78 * EM / (EM + 1400)) weighted by reaction share
    em_bonus = (2.78 * max(em, 0.0)) / (max(em, 0.0) + 1400.0)
    react_mult = (1.0 - react_weight) + react_weight * 1.5 * (1.0 + em_bonus)
    return scaling_val * dmg_mult * crit_mult * react_mult


def _compute_comparisons(avatar_id, weapon_type, scaling, react_weight, stats, equipped_weapon, artifacts):
    """Simulates swapping weapons & Sands/Goblet/Circlet main stats using real Genshin damage formulas."""
    base_hp = stats["baseHp"]
    base_atk_total = stats["baseAtk"]
    base_def = stats["baseDef"]
    w_base = equipped_weapon.get("baseAtk", 0.0)
    char_base_atk = max(base_atk_total - w_base, 150.0)

    # Reverse-engineer non-weapon ATK%/flat ATK/HP%/DEF%/CR/CD/EM/ER
    w_sub_prop = equipped_weapon.get("subProp")
    w_sub_val = equipped_weapon.get("subVal", 0.0)
    # Approximate ATK% from current total
    cur_hp = stats["hp"]
    cur_atk = stats["atk"]
    cur_def = stats["def"]
    cur_cr = stats["cr"]
    cur_cd = stats["cd"]
    cur_er = stats["er"]
    cur_em = stats["em"]
    cur_dmg = stats["elemDmg"]

    # Estimate flat bonuses from artifacts so base-ATK changes scale ATK% properly
    art_flat_atk = sum(a["mainVal"] for a in artifacts if a["mainProp"] == "FIGHT_PROP_ATTACK") + sum(
        s["value"] for a in artifacts for s in a["substats"] if s["prop"] == "FIGHT_PROP_ATTACK"
    )
    art_flat_hp = sum(a["mainVal"] for a in artifacts if a["mainProp"] == "FIGHT_PROP_HP") + sum(
        s["value"] for a in artifacts for s in a["substats"] if s["prop"] == "FIGHT_PROP_HP"
    )
    art_flat_def = sum(a["mainVal"] for a in artifacts if a["mainProp"] == "FIGHT_PROP_DEFENSE") + sum(
        s["value"] for a in artifacts for s in a["substats"] if s["prop"] == "FIGHT_PROP_DEFENSE"
    )
    cur_atk_pct = ((cur_atk - art_flat_atk) / max(base_atk_total, 1.0) - 1.0) * 100.0
    cur_hp_pct = ((cur_hp - art_flat_hp) / max(base_hp, 1.0) - 1.0) * 100.0
    cur_def_pct = ((cur_def - art_flat_def) / max(base_def, 1.0) - 1.0) * 100.0

    # Strip equipped weapon's secondary stat & known passive (if present in WEAPONS_DB) for fair apple-to-apple compare
    eq_name = equipped_weapon.get("name", "")
    db_list = WEAPONS_DB.get(weapon_type, [])
    eq_passive = {}
    for w_entry in db_list:
        if w_entry[0].lower() == eq_name.lower():
            eq_passive = w_entry[6]
            break

    base_s = {
        "atk_pct": cur_atk_pct - (w_sub_val if w_sub_prop == "FIGHT_PROP_ATTACK_PERCENT" else 0.0) - eq_passive.get("atk_pct", 0.0),
        "hp_pct": cur_hp_pct - (w_sub_val if w_sub_prop == "FIGHT_PROP_HP_PERCENT" else 0.0) - eq_passive.get("hp_pct", 0.0),
        "def_pct": cur_def_pct - (w_sub_val if w_sub_prop == "FIGHT_PROP_DEFENSE_PERCENT" else 0.0) - eq_passive.get("def_pct", 0.0),
        "cr": cur_cr - (w_sub_val if w_sub_prop == "FIGHT_PROP_CRITICAL" else 0.0) - eq_passive.get("cr", 0.0),
        "cd": cur_cd - (w_sub_val if w_sub_prop == "FIGHT_PROP_CRITICAL_HURT" else 0.0) - eq_passive.get("cd", 0.0),
        "er": cur_er - (w_sub_val if w_sub_prop == "FIGHT_PROP_CHARGE_EFFICIENCY" else 0.0) - eq_passive.get("er", 0.0),
        "em": cur_em - (w_sub_val if w_sub_prop == "FIGHT_PROP_ELEMENT_MASTERY" else 0.0) - eq_passive.get("em", 0.0),
        "dmg": cur_dmg - eq_passive.get("dmg", 0.0),
    }

    def eval_build(w_base_atk, sub_p, sub_v, passive, extra_delta=None):
        st = dict(base_s)
        if sub_p == "FIGHT_PROP_ATTACK_PERCENT":
            st["atk_pct"] += sub_v
        elif sub_p == "FIGHT_PROP_HP_PERCENT":
            st["hp_pct"] += sub_v
        elif sub_p == "FIGHT_PROP_DEFENSE_PERCENT":
            st["def_pct"] += sub_v
        elif sub_p == "FIGHT_PROP_CRITICAL":
            st["cr"] += sub_v
        elif sub_p == "FIGHT_PROP_CRITICAL_HURT":
            st["cd"] += sub_v
        elif sub_p == "FIGHT_PROP_CHARGE_EFFICIENCY":
            st["er"] += sub_v
        elif sub_p == "FIGHT_PROP_ELEMENT_MASTERY":
            st["em"] += sub_v
        for k in ("atk_pct", "hp_pct", "def_pct", "cr", "cd", "er", "em", "dmg"):
            st[k] += passive.get(k, 0.0)
        if extra_delta:
            for k, v in extra_delta.items():
                st[k] = st.get(k, 0.0) + v
        tot_base_atk = char_base_atk + w_base_atk
        tot_hp = base_hp * (1.0 + st["hp_pct"] / 100.0) + art_flat_hp
        tot_def = base_def * (1.0 + st["def_pct"] / 100.0) + art_flat_def
        extra_atk = passive.get("flat_atk", 0.0)
        if passive.get("hp_to_atk"):
            extra_atk += tot_hp * passive["hp_to_atk"]
        if passive.get("em_to_atk"):
            extra_atk += max(st["em"], 0.0) * passive["em_to_atk"]
        if passive.get("er_to_atk"):
            extra_atk += tot_base_atk * min(max(st["er"] - 100.0, 0.0) * passive["er_to_atk"] / 100.0, 0.80)
        tot_atk = tot_base_atk * (1.0 + st["atk_pct"] / 100.0) + art_flat_atk + extra_atk
        eff_dmg = st["dmg"] + (max(st["em"], 0.0) * passive.get("em_dmg", 0.0))
        if scaling == "HP":
            sc_val = tot_hp
        elif scaling == "DEF":
            sc_val = tot_def
        elif scaling == "EM":
            sc_val = tot_atk * 0.45 + max(st["em"], 0.0) * 3.0
        else:
            sc_val = tot_atk
        score = _damage_score(sc_val, eff_dmg, st["cr"], st["cd"], st["em"], react_weight)
        return score, {"cr": round(st["cr"], 1), "cd": round(st["cd"], 1), "er": round(st["er"], 1), "em": round(st["em"]), "scalingVal": round(sc_val)}

    base_score, base_out = eval_build(w_base, w_sub_prop, w_sub_val, eq_passive)
    base_score = max(base_score, 1.0)

    # 1) Weapon Comparisons
    weapon_rows = []
    seen_eq = False
    for name, rarity, refine, wb, sp, sv, passive in db_list:
        is_eq = name.lower() == eq_name.lower()
        if is_eq:
            seen_eq = True
            sc, out = base_score, base_out
            refine_show = equipped_weapon.get("refinement", refine)
        else:
            sc, out = eval_build(wb, sp, sv, passive)
            refine_show = refine
        delta = ((sc / base_score) - 1.0) * 100.0
        weapon_rows.append({
            "name": name,
            "rarity": rarity,
            "refinement": refine_show,
            "baseAtk": wb,
            "sub": f"{STAT_SHORT.get(sp, sp)} {sv:.1f}{'%' if sp in PCT_STATS else ''}",
            "deltaPct": round(delta, 1),
            "equipped": is_eq,
            "stats": out,
        })
    if not seen_eq and eq_name:
        weapon_rows.append({
            "name": eq_name,
            "rarity": equipped_weapon.get("rarity", 4),
            "refinement": equipped_weapon.get("refinement", 1),
            "baseAtk": round(w_base),
            "sub": f"{STAT_SHORT.get(w_sub_prop, '')} {w_sub_val:.1f}" if w_sub_prop else "",
            "deltaPct": 0.0,
            "equipped": True,
            "stats": base_out,
        })
    weapon_rows.sort(key=lambda r: r["deltaPct"], reverse=True)

    # 2) Main-Stat Swap Simulator (Sands, Goblet, Circlet)
    slot_map = {a["slot"]: a for a in artifacts}
    main_swaps = {}
    slot_options = {
        "sands": ["FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_DEFENSE_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY", "FIGHT_PROP_CHARGE_EFFICIENCY"],
        "goblet": ["ELEM_DMG", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_DEFENSE_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"],
        "circlet": ["FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_HP_PERCENT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_ELEMENT_MASTERY"],
    }
    prop_to_key = {
        "FIGHT_PROP_ATTACK_PERCENT": "atk_pct",
        "FIGHT_PROP_HP_PERCENT": "hp_pct",
        "FIGHT_PROP_DEFENSE_PERCENT": "def_pct",
        "FIGHT_PROP_ELEMENT_MASTERY": "em",
        "FIGHT_PROP_CHARGE_EFFICIENCY": "er",
        "FIGHT_PROP_CRITICAL": "cr",
        "FIGHT_PROP_CRITICAL_HURT": "cd",
        "ELEM_DMG": "dmg",
    }
    for slot_id, opts in slot_options.items():
        art = slot_map.get(slot_id)
        if not art:
            continue
        cur_p = art["mainProp"]
        cur_v = art["mainVal"]
        cur_key = "dmg" if cur_p.endswith("_ADD_HURT") else prop_to_key.get(cur_p)
        if not cur_key:
            continue
        rows = []
        for opt in opts:
            # Skip irrelevant scaling stats to keep UI clean
            if opt == "FIGHT_PROP_DEFENSE_PERCENT" and scaling != "DEF" and cur_p != opt:
                continue
            if opt == "FIGHT_PROP_HP_PERCENT" and scaling not in ("HP",) and cur_p != opt:
                continue
            if opt == "FIGHT_PROP_ELEMENT_MASTERY" and scaling != "EM" and react_weight == 0 and cur_p != opt:
                continue
            opt_key = prop_to_key[opt]
            is_cur = (opt == "ELEM_DMG" and cur_p.endswith("_ADD_HURT")) or (opt == cur_p)
            if is_cur:
                delta = 0.0
            else:
                d_map = {cur_key: -cur_v}
                d_map[opt_key] = d_map.get(opt_key, 0.0) + MAINSTAT_L20[opt]
                sc, _ = eval_build(w_base, w_sub_prop, w_sub_val, eq_passive, extra_delta=d_map)
                delta = ((sc / base_score) - 1.0) * 100.0
            label = "Elemental DMG%" if opt == "ELEM_DMG" else STAT_SHORT.get(opt, opt)
            rows.append({"label": label, "deltaPct": round(delta, 1), "equipped": is_cur})
        rows.sort(key=lambda r: r["deltaPct"], reverse=True)
        main_swaps[slot_id] = rows
    return weapon_rows[:10], main_swaps


def fetch_uid(uid, force=False):
    """Fetches & analyzes all showcase characters for a Genshin UID from Enka.Network + Akasha.cv."""
    uid = "".join(ch for ch in str(uid or "").strip() if ch.isdigit())
    if len(uid) < 9 or len(uid) > 10:
        raise ValueError("Invalid Genshin UID (must be 9-10 digits).")
    now = time.time()
    cached = _uid_cache.get(uid)
    if cached and not force and (now - cached["fetchedAt"]) < UID_CACHE_TTL:
        return cached

    store = load_store()
    chars_db = store.get("chars", {})
    loc = store.get("loc", {})

    try:
        enka = _http_json(ENKA_UID_URL.format(uid=uid), timeout=15)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ValueError("UID not found on Enka.Network.") from exc
        if exc.code == 424:
            raise ValueError("Genshin Impact is currently under maintenance.") from exc
        if exc.code == 429:
            raise ValueError("Enka.Network rate limit reached. Try again in a minute.") from exc
        raise ValueError(f"Enka.Network error (HTTP {exc.code}).") from exc
    except OSError as exc:
        raise ValueError(f"Could not reach Enka.Network: {exc}") from exc

    # Akasha.cv leaderboard rankings + achievements (best-effort; never fail if Akasha is slow)
    akasha_calcs = {}
    akasha_achievements = []
    try:
        ak_c = _http_json(AKASHA_CALC_URL.format(uid=uid), timeout=10)
        for item in ak_c.get("data") or []:
            cid = item.get("characterId")
            if cid is not None:
                akasha_calcs[int(cid)] = item
    except (OSError, ValueError):
        pass
    try:
        ak_u = _http_json(AKASHA_USER_URL.format(uid=uid), timeout=8)
        akasha_achievements = ((ak_u.get("data") or {}).get("account") or {}).get("achievements") or []
    except (OSError, ValueError):
        pass

    pinfo = enka.get("playerInfo") or {}
    player = {
        "uid": uid,
        "nickname": pinfo.get("nickname", "Traveler"),
        "ar": pinfo.get("level", 0),
        "worldLevel": pinfo.get("worldLevel", 0),
        "signature": pinfo.get("signature", ""),
        "achievements": pinfo.get("finishAchievementNum", 0),
        "abyss": f"{pinfo.get('towerFloorIndex', 0)}-{pinfo.get('towerLevelIndex', 0)}" if pinfo.get("towerFloorIndex") else "",
        "akashaBadges": [{"name": a.get("name", ""), "desc": a.get("description", ""), "count": a.get("count", 0)} for a in akasha_achievements[:6]],
    }

    characters = []
    for av in enka.get("avatarInfoList") or []:
        cid = int(av.get("avatarId", 0))
        meta = chars_db.get(str(cid)) or {}
        ak = akasha_calcs.get(cid) or {}
        name_hash = str(meta.get("NameTextMapHash", ""))
        char_name = ak.get("name") or loc.get(name_hash) or f"Character {cid}"
        element = meta.get("Element", "None")
        weapon_type = meta.get("WeaponType", "WEAPON_SWORD_ONE_HAND")
        side_icon = meta.get("SideIconName", "")
        icon_name = side_icon.replace("_Side_", "_") if "_Side_" in side_icon else side_icon
        char_icon = ak.get("icon") or (f"https://enka.network/ui/{icon_name}.png" if icon_name else "")

        level = int(((av.get("propMap") or {}).get("4001") or {}).get("val", 90))
        constellation = len(av.get("talentIdList") or [])
        fp = av.get("fightPropMap") or {}

        prof = CHAR_PROFILES.get(cid)
        if prof:
            scaling, useful_props, rec_er, react_weight = prof
        else:
            scaling = "ATK"
            useful_props = ("FIGHT_PROP_CRITICAL", "FIGHT_PROP_CRITICAL_HURT", "FIGHT_PROP_ATTACK_PERCENT", "FIGHT_PROP_CHARGE_EFFICIENCY", "FIGHT_PROP_ELEMENT_MASTERY")
            rec_er, react_weight = 130, 0.0

        elem_fp_key, _, elem_label = ELEMENT_DMG_PROP.get(element, ("30", "FIGHT_PROP_PHYSICAL_ADD_HURT", "Physical"))
        phys_dmg = float(fp.get("30", 0.0)) * 100.0
        elem_dmg = float(fp.get(elem_fp_key, 0.0)) * 100.0
        if phys_dmg > elem_dmg + 20.0:
            elem_dmg, elem_label = phys_dmg, "Physical"

        stats = {
            "baseHp": round(float(fp.get("1", 10000.0)), 1),
            "baseAtk": round(float(fp.get("4", 700.0)), 1),
            "baseDef": round(float(fp.get("7", 600.0)), 1),
            "hp": round(float(fp.get("2000", 0.0))),
            "atk": round(float(fp.get("2001", 0.0))),
            "def": round(float(fp.get("2002", 0.0))),
            "em": round(float(fp.get("28", 0.0))),
            "er": round(float(fp.get("23", 1.0)) * 100.0, 1),
            "cr": round(float(fp.get("20", 0.05)) * 100.0, 1),
            "cd": round(float(fp.get("22", 0.50)) * 100.0, 1),
            "elemDmg": round(elem_dmg, 1),
            "elemLabel": elem_label,
        }

        weapon = {"name": "", "icon": "", "level": 90, "rarity": 4, "refinement": 1, "baseAtk": 0.0, "subProp": None, "subVal": 0.0}
        artifacts = []
        set_counts = {}

        for eq in av.get("equipList") or []:
            flat = eq.get("flat") or {}
            itype = flat.get("itemType")
            if itype == "ITEM_WEAPON":
                w_info = eq.get("weapon") or {}
                affix = w_info.get("affixMap") or {}
                ref = (next(iter(affix.values()), 0) + 1) if affix else 1
                wstats = flat.get("weaponStats") or []
                base_a = float(wstats[0].get("statValue", 0.0)) if wstats else 0.0
                sub_p = wstats[1].get("appendPropId") if len(wstats) > 1 else None
                sub_v = float(wstats[1].get("statValue", 0.0)) if len(wstats) > 1 else 0.0
                w_icon = flat.get("icon", "")
                fallback_wname = w_icon.replace("UI_EquipIcon_", "").replace("_", " ").strip() if w_icon else "Weapon"
                w_name = loc.get(str(flat.get("nameTextMapHash", ""))) or (ak.get("weapon") or {}).get("name") or fallback_wname
                weapon = {
                    "name": w_name,
                    "icon": f"https://enka.network/ui/{w_icon}.png" if w_icon else "",
                    "level": int(w_info.get("level", 90)),
                    "rarity": int(flat.get("rankLevel", 4)),
                    "refinement": int(ref),
                    "baseAtk": base_a,
                    "subProp": sub_p,
                    "subLabel": STAT_SHORT.get(sub_p, "") if sub_p else "",
                    "subVal": round(sub_v, 1),
                    "subPct": sub_p in PCT_STATS if sub_p else False,
                }
            elif itype == "ITEM_RELIQUARY":
                slot_id, slot_label = SLOT_NAMES.get(flat.get("equipType", ""), ("other", "Artifact"))
                a_icon = flat.get("icon", "")
                set_name = loc.get(str(flat.get("setNameTextMapHash", ""))) or ""
                if not set_name and a_icon:
                    try:
                        import optimizer as _opt
                        set_name = _opt.canonical_set_name("", a_icon)
                    except Exception:
                        pass
                if set_name:
                    set_counts[set_name] = set_counts.get(set_name, 0) + 1
                main = flat.get("reliquaryMainstat") or {}
                main_prop = main.get("mainPropId", "")
                main_val = float(main.get("statValue", 0.0))
                subs = [(s.get("appendPropId", ""), float(s.get("statValue", 0.0))) for s in (flat.get("reliquarySubstats") or [])]
                art_lvl = max(0, int(((eq.get("reliquary") or {}).get("level", 21)) - 1))
                art_rarity = int(flat.get("rankLevel", 5))
                scored = score_artifact(subs, rarity=art_rarity, level=art_lvl, useful_props=useful_props, main_prop=main_prop)
                artifacts.append({
                    "slot": slot_id,
                    "slotLabel": slot_label,
                    "setName": set_name,
                    "icon": f"https://enka.network/ui/{a_icon}.png" if a_icon else "",
                    "level": art_lvl,
                    "rarity": art_rarity,
                    "mainProp": main_prop,
                    "mainLabel": STAT_SHORT.get(main_prop, main_prop),
                    "mainVal": round(main_val, 1),
                    "mainPct": main_prop in PCT_STATS,
                    **scored,
                })

        artifacts.sort(key=lambda a: SLOT_ORDER.index(a["slot"]) if a["slot"] in SLOT_ORDER else 9)
        total_cv = round(sum(a["cv"] for a in artifacts), 1)
        total_rv = int(sum(a["rvUseful"] for a in artifacts))

        # Flag weakest piece (lowest useful RV%, tie-broken by CV)
        weakest_slot = None
        if artifacts:
            weakest = min(artifacts, key=lambda a: (a["rvUseful"], a["cv"]))
            weakest_slot = weakest["slot"]
            for a in artifacts:
                a["weakest"] = a["slot"] == weakest_slot

        # Akasha leaderboard info
        akasha_info = None
        fit = (ak.get("calculations") or {}).get("fit")
        if fit and fit.get("outOf"):
            rank = int(fit.get("ranking", 0))
            out_of = int(fit.get("outOf", 1))
            top_pct = max(0.01, round((rank / out_of) * 100.0, 2))
            akasha_info = {
                "rank": rank,
                "outOf": out_of,
                "topPct": top_pct,
                "name": fit.get("name", ""),
                "variant": (fit.get("variant") or {}).get("displayName", ""),
                "weapon": (fit.get("weapon") or {}).get("name", ""),
                "result": round(float(fit.get("result", 0.0))),
            }

        # Actionable build tips
        tips = []
        if stats["cr"] > 100.5:
            tips.append({"kind": "warn", "text": f"CRIT Rate overcapped ({stats['cr']}%) — trade extra CR for CRIT DMG or {scaling}%."})
        elif stats["cd"] > 80 and stats["cr"] < 95 and abs((stats["cr"] * 2.0) - stats["cd"]) > 35:
            if stats["cr"] * 2.0 < stats["cd"]:
                tips.append({"kind": "tip", "text": f"Crit ratio {stats['cr']:.0f}/{stats['cd']:.0f} is CD-heavy — adding CRIT Rate gives the biggest DPS jump."})
            else:
                tips.append({"kind": "tip", "text": f"Crit ratio {stats['cr']:.0f}/{stats['cd']:.0f} is CR-heavy — adding CRIT DMG gives the biggest DPS jump."})
        if stats["er"] < rec_er - 8:
            tips.append({"kind": "warn", "text": f"Energy Recharge is {stats['er']:.0f}% (typical target ~{rec_er}%) — consider an ER Sands or Favonius teammate."})
        if weakest_slot:
            w_art = next(a for a in artifacts if a["slot"] == weakest_slot)
            tips.append({"kind": "upgrade", "text": f"Weakest piece: {w_art['slotLabel']} ({w_art['rvUseful']}% RV, {w_art['cv']} CV) — best slot to upgrade or craft first."})

        weapon_cmp, main_swaps = _compute_comparisons(cid, weapon_type, scaling, react_weight, stats, weapon, artifacts)
        active_sets = [f"{cnt}pc {sname}" for sname, cnt in sorted(set_counts.items(), key=lambda kv: kv[1], reverse=True) if cnt >= 2]

        characters.append({
            "id": cid,
            "name": char_name,
            "element": element,
            "icon": char_icon,
            "level": level,
            "constellation": constellation,
            "scaling": scaling,
            "weaponType": weapon_type,
            "sets": active_sets,
            "stats": stats,
            "weapon": weapon,
            "artifacts": artifacts,
            "totalCv": total_cv,
            "totalRv": total_rv,
            "akasha": akasha_info,
            "tips": tips,
            "weaponCompare": weapon_cmp,
            "mainSwaps": main_swaps,
        })

    result = {
        "fetchedAt": now,
        "ttl": int(enka.get("ttl", 60)),
        "player": player,
        "characters": characters,
        "showcaseHidden": not bool(characters),
    }
    _uid_cache[uid] = result
    return result
