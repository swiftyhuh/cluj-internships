"""Companies' own job lists, read from the job systems they use instead of through freehire. Each system has a public feed with all
of a company's open jobs. Which companies: every one that ever had a job in Cluj, noticed in what the other sites return (db.boards), and BY_HAND."""
import contextlib
import json
from collections.abc import Iterable, Iterator
from email.utils import parsedate_to_datetime
from functools import partial

from bs4 import BeautifulSoup

from .. import config, db
from ..classify import CLUJ, INTERN, is_junior, norm, worth_details
from ..fetch import allowed, get_text, unread
from ..model import Job, Source
from .parse import day_of, hours_of, mode_of, plain, text_of

# companies with an office in Cluj that freehire doesn't show there: board, as in the table, and name
BY_HAND = {
    "teamtailor:bearingpointromania.teamtailor.com": "BearingPoint",
    "personio:principal33": "Principal33",
    "personio:ailylabs": "Aily Labs",
    "recruitee:8westconsulting": "8 West",
}
MODES = {"fully": "remote", "remote": "remote", "hybrid": "hybrid", "onsite": "on-site"}


def _place(*parts) -> str:
    return ", ".join(filter(None, parts))


def _teamtailor(feed: str, _board: str) -> Iterator[dict]:
    for item in BeautifulSoup(feed, "xml").find("channel").find_all("item"):
        url = text_of(item.link)
        yield {"id": url.rsplit("/", 1)[1].partition("-")[0], "url": url, "title": text_of(item.title),
               "location": "; ".join(_place(text_of(p.city), text_of(p.country)) for p in item.find_all("location")),
               "mode": MODES.get(text_of(item.remoteStatus), ""), "posted": parsedate_to_datetime(text_of(item.pubDate)).strftime("%Y-%m-%d"),
               "description": text_of(item.description)}


def _workable(feed: str, _board: str) -> Iterator[dict]:
    for j in json.loads(feed)["jobs"]:
        yield {"id": j["shortcode"], "url": j["url"], "title": j["title"],
               "location": "; ".join(_place(p["city"], p["country"]) for p in j["locations"] or [j]), "mode": "remote" if j["telecommuting"] else "",
               "time": hours_of(j["employment_type"]), "level": "internship" if j["experience"] == "Internship" else "",
               "posted": j["published_on"], "description": j["description"]}


def _greenhouse(feed: str, _board: str) -> Iterator[dict]:
    for j in json.loads(feed)["jobs"]:
        yield {"id": str(j["id"]), "url": j["absolute_url"], "title": j["title"].strip(), "location": j["location"]["name"], "mode": mode_of(j["location"]["name"]),
               "posted": day_of(j["first_published"]), "deadline": day_of(j.get("application_deadline")), "description": j["content"]}


def _lever(feed: str, _board: str) -> Iterator[dict]:
    for j in json.loads(feed):
        about, kind = j["categories"], j["categories"].get("commitment") or ""
        text = "".join([j["description"], *(f"<h3>{part['text']}</h3>{part['content']}" for part in j["lists"]), j.get("additional") or ""])
        yield {"id": j["id"], "url": j["hostedUrl"], "title": j["text"], "location": "; ".join(about.get("allLocations") or [about.get("location") or ""]),
               "mode": MODES.get(j.get("workplaceType"), ""), "time": hours_of(kind), "level": "internship" if "intern" in kind.lower() else "",
               "posted": day_of(j["createdAt"] // 1000), "description": text}


def _recruitee(feed: str, _board: str) -> Iterator[dict]:
    for j in json.loads(feed)["offers"]:
        kind = j.get("employment_type_code") or ""
        yield {"id": str(j["id"]), "url": j["careers_url"], "title": j["title"],
               "location": "; ".join(_place(p["name"], p["country"]) for p in j.get("locations") or []) or j["location"],
               "mode": next((mode for flag, mode in (("remote", "remote"), ("hybrid", "hybrid"), ("on_site", "on-site")) if j.get(flag)), ""),
               "time": hours_of(kind), "level": "internship" if "intern" in kind else "", "posted": day_of(j["published_at"]), "deadline": day_of(j.get("close_at")),
               "description": f"{j['description'] or ''}{j.get('requirements') or ''}"}


def _personio(feed: str, board: str) -> Iterator[dict]:
    for p in BeautifulSoup(feed, "xml").find("workzag-jobs").find_all("position"):
        where = "; ".join(text_of(o) for o in p.find_all("office"))
        yield {"id": text_of(p.id), "url": f"https://{board}.jobs.personio.com/job/{text_of(p.id)}", "title": text_of(p.find("name", recursive=False)), "location": where,
               "mode": mode_of(where), "time": hours_of(text_of(p.schedule)), "level": "internship" if text_of(p.employmentType) in ("intern", "working_student") else "",
               "posted": day_of(text_of(p.createdAt)),
               "description": "".join(f"<h3>{text_of(d.find('name'))}</h3>{text_of(d.value)}" for d in p.find_all("jobDescription"))}


def _ashby(feed: str, _board: str) -> Iterator[dict]:
    for j in json.loads(feed)["jobs"]:
        if j["isListed"]:
            yield {"id": j["id"], "url": j["jobUrl"], "title": j["title"], "location": "; ".join([j["location"], *(p["location"] for p in j["secondaryLocations"])]),
                   "mode": MODES.get((j.get("workplaceType") or "").lower(), ""), "time": hours_of(j["employmentType"]),
                   "level": "internship" if j["employmentType"] == "Intern" else "", "posted": day_of(j["publishedAt"]), "description": j["descriptionHtml"]}


def _bamboohr(feed: str, board: str) -> Iterator[dict]:
    for j in json.loads(feed)["result"]:
        where, other = j["location"], j["atsLocation"]
        yield {"id": j["id"], "url": f"https://{board}.bamboohr.com/careers/{j['id']}", "title": j["jobOpeningName"],
               "location": _place(where["city"], where["state"]) or _place(other["city"], other["state"], other["country"]),
               "mode": {"0": "on-site", "1": "remote", "2": "hybrid"}.get(j["locationType"], ""), "time": hours_of(j["employmentStatusLabel"])}


def _bamboohr_text(job: Job) -> None:
    if page := get_text(f"{job.url}/detail", delay=1):
        job.description, job.posted = plain((opening := json.loads(page)["result"]["jobOpening"])["description"]), day_of(opening["datePosted"])


SYSTEMS = {  # name in freehire: (a company's list, what reads it)
    "teamtailor": ("https://{}/jobs.rss?per_page=500", _teamtailor),  # 100 unless asked for more
    "workable": ("https://apply.workable.com/api/v1/widget/accounts/{}?details=true", _workable),
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true", _greenhouse),
    "lever": ("https://api.lever.co/v0/postings/{}?mode=json", _lever),
    "recruitee": ("https://{}.recruitee.com/api/offers/", _recruitee),
    "personio": ("https://{}.jobs.personio.com/xml", _personio),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{}", _ashby),
    "bamboohr": ("https://{}.bamboohr.com/careers/list", _bamboohr),  # without texts
}
LEVER_EU = "https://api.eu.lever.co/v0/postings/{}?mode=json"


def read_boards(system: str, postings, have_details, open_text=None) -> Iterator[Job]:
    """The jobs of every company we know on this system. postings: board -> the fields of each of its jobs.
    open_text: for lists without texts, adds a job's text from its own page."""
    with contextlib.closing(db.connect(str(config.DB_PATH))) as con:
        boards = dict(db.boards(con, system))
    by_hand = {board.partition(":")[2]: company for board, company in BY_HAND.items() if board.startswith(f"{system}:")}
    for board, company in (by_hand | boards).items():
        try:
            for fields in postings(board):
                job = Job(system, company=company, board=f"{system}:{board}", **fields)
                if not (job.level or CLUJ.search(norm(job.location)) or INTERN.search(norm(job.title)) or is_junior(job)):
                    continue  # nothing the app can show, whatever the settings: some lists have thousands of jobs worldwide
                job.description = plain(job.description)
                if open_text and worth_details(job) and not have_details(job.key):
                    open_text(job)
                yield job
        except (ValueError, LookupError, TypeError, AttributeError) as e:  # not the list we know: only this company is missing
            print(f"    ! {system} {board}: {e!r}")
            unread.pages += 1


def rows_of(ask) -> Iterator[dict]:
    """Every row of a list that comes in pages. ask: how many we have -> (how many there are, the next ones), or None if there is no answer."""
    have, total = 0, 1
    while have < total:
        answer = ask(have)
        if answer is None:
            return
        total, rows = answer[0] or (total if have else 0), answer[1]
        if have < total and not rows:
            raise ValueError(f"the list ended at {have} of {total}")
        have += len(rows)
        yield from rows


def _read(system: str, _browser, have_details) -> Iterator[Job]:
    address, jobs = SYSTEMS[system]

    def postings(board: str) -> Iterable[dict]:
        if not allowed(address.format(board)):
            return ()
        feed = get_text(address.format(board), delay=1) or system == "lever" and get_text(LEVER_EU.format(board), delay=1)
        return jobs(feed, board) if feed else ()
    return read_boards(system, postings, have_details, _bamboohr_text if system == "bamboohr" else None)


SOURCES = {name: Source(partial(_read, name), via="http") for name in SYSTEMS}
