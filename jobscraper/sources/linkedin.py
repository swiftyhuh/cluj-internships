"""LinkedIn job search, logged in with your own account. Off unless LINKEDIN is True in config.py.

The account is what's at risk, so this stays small: a fixed number of pages per run with long random pauses, a visible
Chrome, read-only searches, a full stop at the first error, login page or security check, and at most once a day."""
import re
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .. import config
from ..classify import CLUJ, norm, worth_details
from ..model import Job, Source
from .ro_boards import _ago, _mode

CARD = "[componentkey^='job-card-component-ref-']"
DESCRIPTION = "[data-testid='expandable-text-box']"
PAGE_SIZE = 25


class Stop(Exception):
    """LinkedIn refused a page or wants a login/security check: end LinkedIn for this run."""


def _load(browser, url: str, wait_for: str) -> BeautifulSoup:
    html = browser.html(url, delay=config.LINKEDIN_DELAY, tries=1, wait_for=wait_for)
    if html is None or re.search(r"/(checkpoint|authwall|login|uas|challenge)\b", browser.last_url):
        raise Stop
    return BeautifulSoup(html, "lxml")


def searches() -> list[dict]:
    age = {"f_TPR": f"r{config.MAX_AGE_HOURS * 3600}"} if config.MAX_AGE_HOURS else {}
    cluj = {"keywords": config.LINKEDIN_INTERN, "geoId": config.LINKEDIN_CLUJ, "sortBy": "DD", **age}
    remote = [{"keywords": f"({config.LINKEDIN_INTERN}) AND ({area})", "geoId": geo, "f_WT": "2", "sortBy": "DD",
               "f_TPR": "r2592000", **age} for area in config.LINKEDIN_AREAS for geo in config.LINKEDIN_REMOTE]
    return [cluj, *remote]


def parse_cards(soup: BeautifulSoup) -> list[Job]:
    jobs: dict[str, Job] = {}
    for card in soup.select(CARD):  # every card is in the page twice
        jid = card["componentkey"].rsplit("-", 1)[1]
        first, *rest = list(card.stripped_strings) or [""]
        title = first.removeprefix("Selected, ").removesuffix(" (Verified job)")
        if rest and rest[0] == title:
            rest = rest[1:]
        if jid in jobs or len(rest) < 2:
            continue
        where = re.fullmatch(r"(.*?)(?: \(([^()]+)\))?", rest[1])  # "Cluj-Napoca (Hybrid)"
        jobs[jid] = Job("linkedin", jid, f"https://www.linkedin.com/jobs/view/{jid}", title, rest[0], where[1],
                        _mode(where[2] or ""), posted=_ago(next((s for s in rest if s.endswith(" ago")), "")))
    return list(jobs.values())


def add_details(job: Job, soup: BeautifulSoup) -> None:
    text = soup.select_one(DESCRIPTION)
    job.description = text.get_text("\n", strip=True) if text else ""
    for s in soup.stripped_strings:
        if s == "About the job":  # the job's own labels come before this
            break
        if s in ("Full-time", "Part-time"):
            job.time = s.lower()
        if s == "Internship":
            job.level = "internship"


def fetch(browser, have_details):
    """Generator: each job is saved as soon as it is found, so an interrupted run keeps its progress."""
    browser.show()
    found: dict[str, Job] = {}
    active, left = searches(), config.LINKEDIN_MAX_REQUESTS - config.LINKEDIN_JOB_PAGES
    try:
        for page in range(config.LINKEDIN_MAX_PAGES):  # page 1 of every search first, so the limit only cuts depth
            for params in active[:left]:
                left -= 1
                jobs = parse_cards(_load(browser, "https://www.linkedin.com/jobs/search/?"
                                         + urlencode({**params, "start": page * PAGE_SIZE}), CARD))
                for job in jobs:
                    if job.id not in found:
                        found[job.id] = job
                        yield job
                if len(jobs) < PAGE_SIZE:
                    active = [p for p in active if p is not params]
        waiting = [j for j in found.values() if worth_details(j) and not have_details(j.key)
                   and (j.mode == "remote" or CLUJ.search(norm(j.location)))]  # others are dropped anyway
        print(f"    linkedin: {len(found)} jobs found, opening {min(len(waiting), config.LINKEDIN_JOB_PAGES)}"
              f" of {len(waiting)} new job pages")
        for job in waiting[:config.LINKEDIN_JOB_PAGES]:  # Cluj comes first: it was searched first
            add_details(job, _load(browser, job.url, DESCRIPTION))
            yield job
    except Stop:
        print(f"    ! linkedin: stopped at {browser.last_url.split('?')[0]} (HTTP {browser.last_status}). Open LinkedIn"
              " yourself and check for a warning; if you're logged out, run `uv run python -m jobscraper login`.")
        raise


SOURCES = {"linkedin": Source(fetch, partial=True, hours_apart=20)}
