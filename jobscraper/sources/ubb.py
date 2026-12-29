"""UBB Faculty of Mathematics and Computer Science: practice (internship) offers companies post for its students.
Read from the faculty's public RSS feed: company offers, and the faculty's own posts (workshops, bootcamps) as announcements."""
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

from bs4 import BeautifulSoup

from ..classify import UBB_NOTICE, norm
from ..fetch import get_text
from ..model import Job, Source
from .remote_boards import _plain

FEED = "https://www.cs.ubbcluj.ro/anunturi/anunturi-studenti/anunturi-practica/feed/"
MAX_AGE_DAYS = 120  # offers are seasonal (posted Feb-Apr for the summer); older ones are closed


def fetch(_browser, _have) -> list[Job]:
    cutoff = (datetime.now() - timedelta(days=MAX_AGE_DAYS)).strftime("%Y-%m-%d")
    jobs = []
    # 10 posts a page: in March two pages are needed to reach MAX_AGE_DAYS
    for it in [i for page in (FEED, FEED + "?paged=2") for i in BeautifulSoup(get_text(page) or "", "xml").select("item")]:
        offer = "anunturi firme" in [norm(c.text) for c in it.select("category")]
        posted = parsedate_to_datetime(it.pubDate.text).strftime("%Y-%m-%d") if it.pubDate else ""
        if posted and posted < cutoff:
            continue
        # poster-only posts have their text in the summary, not the body: take both
        text = " ".join(_plain(e.text) for e in (it.find("encoded"), it.description) if e)
        jobs.append(Job("ubb", it.link.text.rstrip("/").rsplit("/", 1)[-1], it.link.text, it.title.text,
                        "" if offer else UBB_NOTICE,
                        location="Cluj-Napoca", level="internship", posted=posted, description=text))
    return jobs


SOURCES = {"ubb": Source(fetch, via="http")}
