"""freehire.me: open-source tech-job search engine that indexes company careers pages (ATS) and boards.
Public API, no key needed for personal use: https://freehire.me/docs/api"""
import math
import threading
from collections.abc import Iterator

from .. import config
from ..classify import CLUJ, EU, is_internship, norm
from ..fetch import get_json, side_by_side, unread
from ..model import Job, Source
from .parse import day_of, plain

API = "https://freehire.me/api/v1/jobs"
SEARCH = "https://freehire.me/api/v1/agent/jobs/search"  # as /jobs/search, with the whole text of each job
PAGE = 100
# each search leaves out what the ones before it asked for: that was almost half of all we read
UNTAGGED = {"seniority_exclude": "intern", "employment_type_exclude": "internship"}
LEVELS = ({"seniority": "intern"}, {"employment_type": "internship", "seniority_exclude": "intern"})
AT_ONCE = 4  # requests on their way
TURN = threading.Lock()
MODE = {"remote": "remote", "hybrid": "hybrid", "onsite": "on-site"}
TIME = {"full_time": "full-time", "part_time": "part-time"}
REGION = {"global": "Worldwide", "eu": "Europe", "uk": "UK", "north_america": "North America", "latam": "Latin America",
          "mena": "Middle East & North Africa", "africa": "Africa", "apac": "Asia-Pacific", "cis": "CIS"}


def _region(j: dict) -> str:
    countries = [c.upper() for c in j.get("countries") or []]
    if "RO" in countries:
        return "Romania"
    # Countries first: a job for France only is also tagged region "eu", which would read as open to all of Europe.
    return ", ".join(countries) or ", ".join(REGION.get(r, r) for r in j.get("regions") or [])


def _time(j: dict) -> str:
    least, most = j.get("hours_per_week_min"), j.get("hours_per_week_max")
    if least or most:
        part, full = (least or most) <= 30, (most or least) > 30
        return "full/part-time" if part and full else "part-time" if part else "full-time"
    return TIME.get((j.get("enrichment") or {}).get("employment_type"), "")


def _ask(url: str, params: dict):
    """freehire allows 300 requests a minute, but only 2 a second of those that skip results or name companies."""
    return get_json(url, params, delay=0.5 if "offset" in params or "company_slug" in params else 0.2, turn=TURN)


def _query(params: dict, splits: tuple = ("source", "category")) -> dict[str, dict]:
    """Every job of a search, by id. Past the first page freehire can repeat some jobs and skip others, whatever the order,
    so a longer search is split into parts of one page: by the site a job came from, then by category."""
    rows, offset, total = {}, 0, 1
    while offset < total:
        data = _ask(SEARCH, {**params, "limit": PAGE, **({"offset": offset} if offset else {})})
        if not data:
            return rows
        if ignored := data["meta"].get("ignored_params"):  # a filter was renamed: it would send all its 9 million jobs
            raise RuntimeError(f"freehire no longer knows {ignored}")
        total = data["meta"]["total"]
        if total > PAGE and splits:
            parts = [{**params, **part} for part in _parts(params, splits[0])]
            for found in side_by_side(lambda p: _query(p, splits[1:]), parts, AT_ONCE if len(splits) == 2 else 1):
                rows |= found
            return rows
        rows |= {j["public_slug"]: j for j in data["data"]}
        offset += PAGE
    if len(rows) < total - 5:  # a few may close while we read
        print(f"    ! freehire {params}: {len(rows)} of {total} jobs read")
        unread.pages += 1
    return rows


def _parts(params: dict, facet: str) -> list[dict]:
    """Filters that cut a search into parts: small values together while they fit on a page, and the jobs without a value."""
    found = _ask(f"{API}/facets", params)
    counts = found["data"]["facets"].get(facet, {}) if found else {}
    parts, room = [], 0
    for value, count in sorted(counts.items(), key=lambda c: c[1]):
        if count > room:
            parts.append([])
            room = PAGE
        parts[-1].append(value)
        room -= count
    return [{facet: ",".join(p)} for p in parts] + [{f"{facet}_exclude": ",".join(counts)}]


def fetch(_browser, _have) -> Iterator[Job]:
    # by when freehire first saw a job: a third of the internships are over a day old by then, so the posting date would lose them
    age = {"open_within_days": math.ceil(config.MAX_AGE_HOURS / 24)} if config.MAX_AGE_HOURS else {}
    # Never exclude what freehire calls "stale": that includes jobs a month old and still open.
    # Everything in Cluj, tagged or not: freehire doesn't tag "Working Student" jobs as internships.
    # Then its two intern tags (seniority and employment type), for Romania and remote. Romania again, because freehire
    # leaves the city empty on many Romanian jobs; classify.py finds Cluj in the text and drops the rest.
    searches = [{"cities": "Cluj-Napoca", **age}]
    searches += [{**level, **where, "posted_within_days": 365, **age}
                for level in LEVELS
                for where in ({"countries": "RO"}, {"work_mode": "remote"})]
    # and by word, for jobs with neither a city nor a tag ('"working student"' in quotes, or it matches 7000 others)
    searches += [{"countries": "RO", "q": q, "posted_within_days": 365, **UNTAGGED, **age}
                 for q in ("intern", "internship", "trainee", "academy", "stagiu", '"working student"')]
    # On-site in the EU only for well-known companies: all of them would be over 100,000.
    searches += [{"company_slug": ",".join(config.BIG_COMPANIES), "countries": ",".join(sorted(EU)), **level, "posted_within_days": 365, **age}
                 for level in LEVELS]
    # By word for remote too: some have no intern tag. Words also match parts of other words, so keep only internships.
    by_word = [{"work_mode": "remote", "q": q, "q_fields": "title", "posted_within_days": 365, **UNTAGGED, **age}
               for q in ("intern", "internship", "trainee", "academy", "apprentice", "praktikum", "werkstudent", "bootcamp",
                         '"working student"', '"co-op"')]
    seen = set()
    for params in searches + by_word:
        rows = _query(params)
        print(f"    freehire {str(params)[:120]}: {len(rows)}")
        for j in rows.values():
            if j["public_slug"] in seen:
                continue
            e, where, cities = j.get("enrichment") or {}, j.get("location", ""), j.get("cities")
            if "Cluj-Napoca" in (cities or []) and not CLUJ.search(norm(where)):  # one job stands for its copies in other cities
                where = f"{where}; Cluj-Napoca".removeprefix("; ")
            job = Job(
                source="freehire", id=j["public_slug"],
                url=j.get("apply_url") or f"https://freehire.me/jobs/{j['public_slug']}",  # forwards to the real posting
                title=j["title"], company=j.get("company", ""), location=where,
                mode=MODE.get(j.get("work_mode"), ""), time=_time(j),
                level="internship" if "intern" in (e.get("seniority"), j.get("experience_level"))
                or e.get("employment_type") == "internship" else "",
                region=_region(j),
                posted=day_of(j.get("posted_at")), description=plain(j.get("description")),
                deadline=day_of(j.get("application_deadline")), copies="1" if cities else str((j.get("reality") or {}).get("mass_posting_count") or ""),  # with its cities known, no need to guess
                board=f"{j['source']}:{board}" if (board := (j.get("external_id") or "").rpartition(":")[0]) else "",
            )
            if params not in by_word or is_internship(job):
                seen.add(job.id)
                yield job


SOURCES = {"freehire": Source(fetch, via="http")}
