"""LinkedIn's newest jobs in Cluj, from the pages it shows to visitors: no account, no browser. Off unless LINKEDIN is True in config.py.

Without keywords, because its search by word finds almost no internships: classify.py picks them out. LinkedIn refused the fourth
page in a row (29 December 2026), and three hold the last week in Cluj, so that is all we ask for, once a day.
Remote jobs aren't read: signed in, 2,600 of them in a week held 7 internships that no other site had."""
from bs4 import BeautifulSoup

from ..fetch import get_text, unread
from ..model import Job, Source
from .parse import text_of

SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
CLUJ = {"location": "Cluj-Napoca, Cluj, Romania", "geoId": "90010081", "sortBy": "DD"}
PAGES, PAGE_SIZE = 3, 10


def fetch(_browser, _have) -> list[Job]:
    jobs: dict[str, Job] = {}
    for page in range(PAGES):
        html = get_text(SEARCH, {**CLUJ, "start": page * PAGE_SIZE}, delay=8, tries=1)
        cards = BeautifulSoup(html or "", "lxml").select("[data-entity-urn^='urn:li:jobPosting:']")
        for c in cards:
            jid = c["data-entity-urn"].rsplit(":", 1)[1]
            when = c.select_one("time[datetime]")
            jobs[jid] = Job("linkedin", jid, f"https://www.linkedin.com/jobs/view/{jid}", text_of(c.select_one(".base-search-card__title")),
                            text_of(c.select_one(".base-search-card__subtitle")), text_of(c.select_one(".job-search-card__location")),
                            posted=when["datetime"] if when else "")
        if html is not None and not jobs:  # Cluj always has some: the page changed, or it wants a login
            unread.pages += 1
        if not cards:
            break
    return list(jobs.values())


SOURCES = {"linkedin": Source(fetch, via="http", partial=True, hours_apart=20)}
