"""testdevjobs.com: software-testing (QA) jobs worldwide, newest first."""
from datetime import datetime, timedelta

from bs4 import BeautifulSoup

from .. import config
from ..fetch import get_text, pages
from ..model import Job, Source
from .parse import hours_of, mode_of, text_of


def fetch(_browser, _have) -> list[Job]:
    cutoff = ((datetime.now() - timedelta(hours=config.MAX_AGE_HOURS)).strftime("%Y-%m-%d")
              if config.MAX_AGE_HOURS else "")
    jobs: dict[str, Job] = {}
    for page in pages(99):
        url = "https://testdevjobs.com/software-testing-jobs/" + (f"{page}/" if page > 1 else "")
        cards = BeautifulSoup(get_text(url, delay=1.5) or "", "lxml").select("div.job-tile-wrapper")
        dates = []
        for c in cards:
            link = c.select_one("a[href^='/job/']")
            if not link:
                continue
            slug = link["href"].strip("/").rsplit("/", 1)[-1]
            try:
                posted = datetime.strptime(text_of(c.select_one(".job-listing__meta")), "%B %d, %Y").strftime("%Y-%m-%d")
            except ValueError:
                posted = ""
            dates.append(posted)
            tags = [text_of(t) for t in c.select("span.tag")]
            where = next((t.replace("📍", "").replace(" ,", ",").strip() for t in tags if "📍" in t), "")
            jobs[slug] = Job(
                "testdevjobs", slug, "https://testdevjobs.com" + link["href"], text_of(c.select_one(".jobtitle")),
                text_of(c.select_one(".comptitle")), where, mode_of(" ".join(tags)), hours_of(" ".join(tags)), posted=posted)
        if not cards or (cutoff and dates and max(dates) < cutoff):  # newest first: the rest is older still
            break
    return list(jobs.values())


SOURCES = {"testdevjobs": Source(fetch, via="http")}
