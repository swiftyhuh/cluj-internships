"""freehire.me: open-source tech-job search engine that indexes company careers pages (ATS) and boards.
Public API, no key needed for personal use: https://freehire.me/docs/api"""
import math

from .. import config
from ..classify import EU, UNPAID, drop_reason, eligibility, is_internship
from ..fetch import get_json
from ..model import Job
from .remote_boards import _day, _plain

API = "https://freehire.me/api/v1/jobs"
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


def _query(params: dict) -> list[dict]:
    rows, offset = [], 0
    while offset < 10_000:  # API refuses offset + limit > 10000
        data = get_json(f"{API}/search", {**params, "limit": 100, "offset": offset}, delay=0.3)
        if not data:
            break
        rows += data["data"]
        offset += 100
        if offset >= data["meta"]["total"]:
            break
    else:  # shortcut: the rest is lost; split the search (e.g. by region) if this ever prints
        print(f"    ! freehire {params}: over 10000 results, only the first 10000 read")
    return rows


def fetch(_browser, have) -> list[Job]:
    # by when freehire first saw a job: a third of the internships are over a day old by then, so the posting date would lose them
    age = {"open_within_days": math.ceil(config.MAX_AGE_HOURS / 24)} if config.MAX_AGE_HOURS else {}
    # Never exclude what freehire calls "stale": that includes jobs a month old and still open.
    # Everything in Cluj, tagged or not: freehire doesn't tag "Working Student" jobs as internships.
    # Then its two intern tags (seniority and employment type), for Romania and remote. Romania again, because freehire
    # leaves the city empty on many Romanian jobs; classify.py finds Cluj in the text and drops the rest.
    searches = [{"cities": "Cluj-Napoca", **age}]
    searches += [{**level, **where, "posted_within_days": 365, **age}
                for level in ({"seniority": "intern"}, {"employment_type": "internship"})
                for where in ({"countries": "RO"}, {"work_mode": "remote"})]
    # and by word, for jobs with neither a city nor a tag ('"working student"' in quotes, or it matches 7000 others)
    searches += [{"countries": "RO", "q": q, "posted_within_days": 365, **age}
                 for q in ("intern", "internship", "trainee", "academy", "stagiu", '"working student"')]
    # On-site in the EU only for well-known companies: all of them would be over 100,000.
    searches += [{"company_slug": ",".join(config.BIG_COMPANIES), "countries": ",".join(sorted(EU)), **level, "posted_within_days": 365, **age}
                 for level in ({"seniority": "intern"}, {"employment_type": "internship"})]
    # By word for remote too: some have no intern tag. Words match the whole text, so keep only internships.
    by_word = [{"work_mode": "remote", "q": q, "posted_within_days": 365, **age}
               for q in ("intern", "internship", "trainee", "academy", "apprentice", "praktikum", "werkstudent", "bootcamp",
                         '"working student"', '"co-op"')]
    jobs: dict[str, Job] = {}
    for params in searches + by_word:
        rows = _query(params)
        print(f"    freehire {str(params)[:120]}: {len(rows)}")
        for j in rows:
            e = j.get("enrichment") or {}
            job = Job(
                source="freehire", id=j["public_slug"],
                url=j.get("apply_url") or f"https://freehire.me/jobs/{j['public_slug']}",  # forwards to the real posting
                title=j["title"], company=j.get("company", ""), location=j.get("location", ""),
                mode=MODE.get(j.get("work_mode"), ""), time=_time(j),
                level="internship" if "intern" in (e.get("seniority"), j.get("experience_level"))
                or e.get("employment_type") == "internship" else "",
                region=_region(j),
                posted=_day(j.get("posted_at")), description=_plain(j.get("description")),
                deadline=_day(j.get("application_deadline")), copies=str((j.get("reality") or {}).get("mass_posting_count") or ""),
            )
            if params not in by_word or is_internship(job):
                jobs[job.id] = job
    # Search results cut the text at 1000 characters, often before hours and languages: get all of it for jobs you could take,
    # and once for new jobs labelled as another country, because the text may say anyone can apply.
    for job in jobs.values():
        if drop_reason(job) in ("", UNPAID) and (eligibility(job) != "restricted" or not have(job.key)):
            full = get_json(f"{API}/{job.id}", delay=0.15) or {}
            job.description = _plain(full.get("data", {}).get("description")) or job.description
    return list(jobs.values())
