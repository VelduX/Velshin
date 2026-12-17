"""The interface language. Turkish is written in the code; other languages look the Turkish text up.

Texts with values are templates: say("{0}: {1} nokta", name, count). A text missing from a table
stays Turkish, so a forgotten line shows up instead of breaking anything.
"""
import json
from pathlib import Path

import paths

LANG_DIR = paths.ASSET_DIR / "lang"
LANGUAGES = ("tr", "en")
tables = {}
language = lambda: "en"  # the server and the overlay each point this at their own setting


def table(code):
    if code not in tables:
        path = LANG_DIR / f"{code}.json"
        tables[code] = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    return tables[code]


def tr(text):
    code = language()
    return text if code == "tr" else table(code).get(text, text)


def say(template, *values):
    """A template filled in, starting with a capital: English often puts a value first."""
    text = tr(template).format(*values)
    return text[:1].upper() + text[1:]
