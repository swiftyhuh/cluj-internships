"""Indeed Romania (ro.indeed.com), through the real browser profile.

Since December 2026 a "verify you are human" check comes by the second page opened in a row, even in a normal browser. So a
scan starts with one page: all words in one search, newest first. Only when that page is mostly new jobs, so older ones may
have fallen off it, a narrower search is opened at the end of the scan. Remote jobs aren't searched: there were none. If the
check comes anyway the website shows a warning; run `--show indeed` and tick the box by hand."""
import json
import re
from datetime import date, timedelta
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .. import config
from ..fetch import unread
from ..model import Job, Source
from .parse import day_of, mode_of, plain, text_of

SEARCH = "https://ro.indeed.com/jobs?"
KEYWORDS = "(intern OR internship OR stagiu OR practica OR trainee OR student)"
MORE_KEYWORDS = "(intern OR internship)"
MOSTLY_NEW = 8  # jobs from today or yesterday, of the 15 on a page; on 29 December 2026 there was 1


def _details(html: str) -> dict[str, dict]:
    """Job id -> what a script in the page says about it: the posting date, which the cards don't show, and the start of the
    text, which they may only show later."""
    m = re.search(r'mosaic-provider-jobcards"\]\s*=\s*', html)
    if not m:
        return {}
    data, _ = json.JSONDecoder().raw_decode(html, m.end())
    return {j["jobkey"]: j for j in data["metaData"]["mosaicProviderJobCardsModel"]["results"]}


def _read(browser, keywords: str) -> list[Job]:
    age = {"fromage": max(1, -(-config.MAX_AGE_HOURS // 24))} if config.MAX_AGE_HOURS else {}
    html = browser.html(SEARCH + urlencode({"q": keywords, "l": "Cluj-Napoca", "sort": "date", **age}), delay=5, tries=1) or ""
    if html and "/jobs" not in browser.last_url:  # sent to its sign-in: a page, but not ours
        unread.pages += 1
    details, jobs = _details(html), {}
    for c in BeautifulSoup(html, "lxml").select("[data-jk]"):
        jk = c["data-jk"]
        if jk in jobs:
            continue
        box = c.find_parent(class_="job_seen_beacon") or c.find_parent("td") or c.parent
        around = c.find_parent("li") or box  # the start of the text is beside the box
        title, known = c.select_one("span[title]"), details.get(jk, {})
        where = text_of(box.select_one("[data-testid=text-location]"))
        jobs[jk] = Job("indeed", jk, f"https://ro.indeed.com/viewjob?jk={jk}",
                       title["title"] if title else text_of(c),
                       text_of(box.select_one("[data-testid=company-name]")), where,
                       mode_of(where), posted=day_of((known.get("pubDate") or 0) // 1000),
                       description=plain(known.get("snippet")) or text_of(around.select_one("[data-testid=belowJobSnippet]")))
    return list(jobs.values())


def fetch(browser, _have) -> list[Job]:
    return _read(browser, KEYWORDS)


def more(browser, found: list[Job]) -> list[Job]:
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    return _read(browser, MORE_KEYWORDS) if sum(j.posted >= yesterday for j in found) >= MOSTLY_NEW else []


SOURCES = {"indeed": Source(fetch, partial=True, more=more)}
