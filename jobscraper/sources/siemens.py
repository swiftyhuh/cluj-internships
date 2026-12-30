"""Siemens' own job search, all of Romania: a search for Cluj leaves out the jobs in several cities, whose list says only "Multiple Locations".
Their cities, and whether a job is for students, are on its own page: opened once for each new job that may be in Cluj."""
import re
from collections.abc import Iterator

from bs4 import BeautifulSoup

from ..classify import CLUJ, norm, worth_details
from ..fetch import get_text
from ..model import Job, Source
from .job_systems import rows_of
from .parse import date_of, hours_of, mode_of, plain, text_of

SEARCH = "https://jobs.siemens.com/en_US/externaljobs/SearchJobs/"


def _page(have: int):
    html = get_text(SEARCH, {"search": "Romania", "folderOffset": have}, delay=1)  # 6 jobs, whatever we ask for
    if not html:
        return None
    page = BeautifulSoup(html, "lxml")
    total = re.search(r"(\d+)\s+results", page.get_text())
    return int(total[1]) if total else 0, page.select("article.article--result")


def _open(job: Job) -> None:
    if not (html := get_text(job.url, delay=1)):
        return
    facts, text, *_ = BeautifulSoup(html, "lxml").select("article.article--details")
    fact = {text_of(f.select_one("[class$=label]")): f.select_one("[class$=value]") for f in facts.select(".article__content__view__field")}
    kind = text_of(fact.get("Job type"))
    where = fact.get("Location(s)") or fact.get("Any Siemens location in")
    places = [text_of(p) for p in where.select("li")] if where else []
    job.location = "; ".join([p for p in places if "Romania" in p] or places) or job.location
    job.mode, job.time = mode_of(text_of(fact.get("Work mode"))), "full/part-time" if "/" in kind else hours_of(kind)
    job.level = "internship" if "Student" in text_of(fact.get("Experience level")) else ""
    job.posted, job.description = date_of(text_of(fact.get("Posted since")).replace("-", " ")), plain(str(text))


def fetch(_browser, have_details) -> Iterator[Job]:
    for row in rows_of(_page):
        link, where = row.select_one("h3 a"), row.select_one(".list-item-location").get_text().strip()
        job = Job("siemens", link["href"].rsplit("/", 1)[1], link["href"], " ".join(text_of(link).split()), "Siemens", "" if where == "Multiple Locations" else where)
        if not have_details(job.key) and (worth_details(job) or not job.location or CLUJ.search(norm(job.location))):
            _open(job)
        yield job


SOURCES = {"siemens": Source(fetch, via="http")}
