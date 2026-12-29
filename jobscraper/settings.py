"""The user's settings: changed on the website's Settings tab, kept in jobs.db. The rules decide what is shown, never what is scanned."""
import json
import re
import sqlite3

from .classify import LANGS, TECH, TITLE_AREAS, words

CHOICES = {
    "places": ["on-site", "hybrid", "remote", "anywhere"],  # the first three are in Cluj; anywhere = remote and open to Romania
    "areas": list(TITLE_AREAS),   # none picked = all
    "langs": list(LANGS),         # besides English and Romanian
    "skills": list(TECH),         # jobs you can take that ask for two of them come first
    "hours": ["", "part-time", "full-time"],
    "unpaid": [False, True],
    "junior": [False, True],      # junior and graduate jobs besides internships
    "motion": [True, False],      # slides, blur and fades on the website
    "quick": [1, 2, 4, 8],        # freehire scans a day, the main one included; it needs about 2 hours to see a new job itself
}
DEFAULTS = {
    "places": CHOICES["places"], "areas": [], "langs": [], "hours": "", "unpaid": False, "junior": False, "skills": [],
    "hidden": [],                 # companies never shown: words in their names
    "scan_at": "", "quick": 1,    # "13:00"; "" = no automatic scans
    "motion": True,
    "tabs": [{"name": "Cluj", "filters": {"place": "Cluj-Napoca"}}, {"name": "Remote", "filters": {"mode": "remote"}},
             {"name": "Part-time", "filters": {"time": "part-time"}}],
}
FILTERS = {"areas", "tech", "time", "mode", "place", "langs", "sources", "posted"}
FIXED_TABS = {"new", "for me", "everything", "saved", "applications", "left out", "deleted", "settings", "add"}


def _stored(con: sqlite3.Connection) -> dict:
    row = con.execute("SELECT data FROM settings").fetchone()
    return json.loads(row[0]) if row else {}


def load(con: sqlite3.Connection) -> dict:
    stored = _stored(con)
    return {**DEFAULTS, **stored, "asked": "places" in stored}  # asked: the user has answered at least once


def check(changes: dict) -> dict:
    """The same settings, tidied. Raises ValueError on anything unexpected."""
    out = {}
    for key, value in changes.items():
        if key in ("places", "areas", "langs", "skills"):
            if not isinstance(value, list) or any(v not in CHOICES[key] for v in value):
                raise ValueError(f"bad {key}")
            if key == "places" and not value:
                raise ValueError("pick at least one place")
        elif key in CHOICES:
            if not any(type(value) is type(c) and value == c for c in CHOICES[key]):  # in Python, True == 1
                raise ValueError(f"bad {key}")
        elif key == "hidden":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError("bad companies")
            value = [n for v in value if (n := words(v))]
        elif key == "scan_at":
            if not isinstance(value, str) or not re.fullmatch(r"(([01]\d|2[0-3]):[0-5]\d)?", value):
                raise ValueError("bad time")
        elif key == "tabs":
            value = _tabs(value)
        else:
            raise ValueError(f"unknown setting {key}")
        out[key] = value
    return out


def _tabs(tabs) -> list[dict]:
    if not isinstance(tabs, list):
        raise ValueError("bad tabs")
    out, taken = [], set(FIXED_TABS)
    for t in tabs:
        name, filters = (t.get("name"), t.get("filters")) if isinstance(t, dict) else (None, None)
        if not isinstance(name, str) or not 0 < len(name := name.strip()) <= 24:
            raise ValueError("it needs a name of at most 24 letters")
        if name.lower() in taken:
            raise ValueError(f"there is already one called {name}")
        if not isinstance(filters, dict) or not filters.keys() <= FILTERS or not all(isinstance(v, str) for v in filters.values()):
            raise ValueError("bad filters")
        taken.add(name.lower())
        out.append({"name": name, "filters": filters})
    return out


def store(con: sqlite3.Connection, changes: dict) -> None:
    con.execute("INSERT OR REPLACE INTO settings (id, data) VALUES (1, ?)", (json.dumps({**_stored(con), **changes}, ensure_ascii=False),))
    con.commit()
