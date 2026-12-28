"""Indeed Romania (ro.indeed.com), through the real browser profile.

Indeed shows a "verify you are human" check to automated browsers. Run once with --show and tick it by hand;
the clearance is kept in the profile. Without --show the source skips itself when the check appears.
NOTE: card parsing written from Indeed's standard markup, not yet verified on a live page past the check."""
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .. import config
from ..model import Job
from .ro_boards import _ago, _mode, _text

SEARCH = "https://ro.indeed.com/jobs?"
REMOTE_FILTER = {"remotejob": "032b3046-06a3-4876-8dfd-474eb5e7ed11"}  # Indeed's "remote" filter
CLUJ_KEYWORDS = ["intern", "internship", "stagiu", "practica", "trainee", "student"]
REMOTE_KEYWORDS = ["intern", "internship", "trainee"]
MAX_PAGES = 3  # 15 jobs per page


def fetch(browser, _have):
    age = {"fromage": max(1, -(-config.MAX_AGE_HOURS // 24))} if config.MAX_AGE_HOURS else {}
    searches = [({"q": kw, "l": "Cluj-Napoca", **age}, "") for kw in CLUJ_KEYWORDS]
    searches += [({"q": kw, "l": "România", **REMOTE_FILTER, **age}, "remote") for kw in REMOTE_KEYWORDS]
    seen = set()
    for params, mode in searches:
        for page in range(MAX_PAGES):
            html = browser.html(SEARCH + urlencode({**params, "start": page * 10}), delay=5)
            if html is None and browser.last_status in (403, 429):
                print("    indeed: blocked or human check not solved; skipping Indeed this run")
                return
            cards = BeautifulSoup(html or "", "lxml").select("[data-jk]")
            new = 0
            for c in cards:
                jk = c["data-jk"]
                if jk in seen:
                    continue
                seen.add(jk)
                new += 1
                box = c.find_parent(class_="job_seen_beacon") or c.find_parent("td") or c.parent
                title = c.select_one("span[title]")
                where = _text(box.select_one("[data-testid=text-location]"))
                yield Job("indeed", jk, f"https://ro.indeed.com/viewjob?jk={jk}",
                          title["title"] if title else _text(c),
                          _text(box.select_one("[data-testid=company-name]")), where,
                          mode or _mode(where), posted=_ago(_text(box.select_one("[data-testid=myJobsStateDate]"))),
                          description=_text(box.select_one("[data-testid=jobsnippet_footer], .job-snippet")))
            if not new:
                break
