"""Indeed Romania (ro.indeed.com), through the real browser profile.

Indeed shows a "verify you are human" check to automated browsers. Run once with --show and tick it by hand;
the clearance is kept in the profile. Without --show the source skips itself when the check appears."""
import json
import re
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .. import config
from ..model import Job
from .remote_boards import _day
from .ro_boards import _mode, _text

SEARCH = "https://ro.indeed.com/jobs?"
REMOTE_FILTER = {"remotejob": "032b3046-06a3-4876-8dfd-474eb5e7ed11"}  # Indeed's "remote" filter
CLUJ_KEYWORDS = ["intern", "internship", "stagiu", "practica", "trainee", "student"]
REMOTE_KEYWORDS = ["intern", "internship", "trainee"]
MAX_PAGES = 3  # 15 jobs per page


def _dates(html: str) -> dict[str, str]:
    """Job id -> posting date. The cards don't show it; the page carries it in a script."""
    m = re.search(r'mosaic-provider-jobcards"\]\s*=\s*', html)
    if not m:
        return {}
    data, _ = json.JSONDecoder().raw_decode(html, m.end())
    return {j["jobkey"]: _day(j["pubDate"] // 1000) for j in data["metaData"]["mosaicProviderJobCardsModel"]["results"] if j.get("pubDate")}


def fetch(browser, _have):
    age = {"fromage": max(1, -(-config.MAX_AGE_HOURS // 24))} if config.MAX_AGE_HOURS else {}
    searches = [({"q": kw, "l": "Cluj-Napoca", **age}, "") for kw in CLUJ_KEYWORDS]
    searches += [({"q": kw, "l": "România", **REMOTE_FILTER, **age}, "remote") for kw in REMOTE_KEYWORDS]
    seen = set()
    for params, mode in searches:
        here = set()  # of this search only: its first page may hold only jobs another search already found
        for page in range(MAX_PAGES):
            html = browser.html(SEARCH + urlencode({**params, "start": page * 10}), delay=5)
            if html is None and browser.last_status in (403, 429):
                print("    indeed: blocked or human check not solved; skipping Indeed this run")
                return
            cards = BeautifulSoup(html or "", "lxml").select("[data-jk]")
            dates, before = _dates(html or ""), len(here)
            for c in cards:
                jk = c["data-jk"]
                here.add(jk)
                if jk in seen:
                    continue
                seen.add(jk)
                box = c.find_parent(class_="job_seen_beacon") or c.find_parent("td") or c.parent
                around = c.find_parent("li") or box  # the start of the text is beside the box
                title = c.select_one("span[title]")
                where = _text(box.select_one("[data-testid=text-location]"))
                yield Job("indeed", jk, f"https://ro.indeed.com/viewjob?jk={jk}",
                          title["title"] if title else _text(c),
                          _text(box.select_one("[data-testid=company-name]")), where,
                          mode or _mode(where), posted=dates.get(jk, ""),
                          description=_text(around.select_one("[data-testid=belowJobSnippet]")))
            if len(here) == before:
                break
