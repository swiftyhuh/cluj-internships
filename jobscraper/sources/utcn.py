"""UTCN: internships that companies announce to the students of its two faculties for computers and electronics, between the other announcements
(exams, grants). All titles are kept, only those of internships are opened."""
from collections.abc import Iterator
from datetime import datetime, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..classify import worth_details
from ..fetch import get_text, pages
from ..model import Job, Source
from .parse import plain, text_of

FACULTIES = ("https://ac.utcluj.ro/anunturi.html", "https://etti.utcluj.ro/anunturi.html")
MAX_AGE_DAYS = 120  # as for UBB (ubb.py): offers are seasonal, older ones are closed


def _announcements(url: str) -> Iterator[Job]:
    cutoff = (datetime.now() - timedelta(days=MAX_AGE_DAYS)).strftime("%Y-%m-%d")
    for _ in pages(15):  # 20 on each, newest first: 120 days are about 6 pages
        page = BeautifulSoup(get_text(url, delay=1) or "", "lxml")
        for link in page.select("#titlu-la-anunt a"):
            posted = link.find_previous("time")["datetime"][:10]
            if posted < cutoff:
                return
            address = urljoin(url, link["href"])
            # both faculties often announce the same: the same name in the address, so it's one job
            yield Job("utcn", address.rsplit("/", 1)[1].removesuffix(".html"), address, text_of(link), location="Cluj-Napoca", posted=posted)
        following = page.find("a", string="Next")
        if not following:
            return
        url = urljoin(url, following["href"])


def fetch(_browser, have_details) -> Iterator[Job]:
    for faculty in FACULTIES:
        for job in _announcements(faculty):
            if worth_details(job) and not have_details(job.key):
                page = BeautifulSoup(get_text(job.url, delay=1) or "", "lxml")
                job.description = plain("".join(map(str, page.select("main [class^=ce_]"))))
            yield job


SOURCES = {"utcn": Source(fetch, via="http")}
