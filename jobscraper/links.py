"""Is a job's page still up? freehire keeps closed jobs for days, so every scan ends by opening the ones the user could take.
Only a page that says so counts as closed. One that can't be checked stays in the lists: better a dead link than a missed job."""
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse

import requests

from . import db
from .classify import CLUJ, norm, pay_on_page
from .fetch import GONE, UA, get_json
from .sources.freehire import API
from .sources.parse import without_menus

# LinkedIn refuses after a few pages. The others limit us or show a human check to programs (jobgether: to Chrome run by a program, not to you).
SKIP = re.compile(r"(?:^|\.)(?:linkedin\.com|juniors\.ro|indeed\.com|himalayas\.app|devglobaljobs\.com|startup\.jobs|ubbcluj\.ro|jobgether\.com)$")
THING = r"\b(?:job|position|posting|vacancy|role|offer|opening|listing|anuntul|jobul|pozitia|postul)\b"
CLOSED = re.compile(
    rf"(?<!until the )(?<!until this )(?<!until ){THING}(?:(?!until\b)[^.!?]){{0,40}}\b(?:no longer (?:available|active|accepting|open|exists?|listed)|has (?:already )?(?:expired|been (?:filled|closed|removed))"
    r"|(?:is|was) (?:now )?(?:closed|expired|filled|not available(?! for\b)|unavailable|removed)|not found|a expirat|nu mai (?:este|e) )"
    r"|no longer accepting applications(?! from\b)|(?<!until )applications are (?:now )?closed|not allowed to be viewed|(?:couldn.?t|could not|can.?t) find (?:this|the|that) (?:job|page|position)"
    r"|page not found")


LOGIN = re.compile(r"/(?:log|sign)[-_]?in\b|/auth\b", re.I)


def says_closed(text: str) -> bool:
    return bool(CLOSED.search(norm(text)[:2500]))  # after the cookie notice; further down come other jobs


def lost(asked: str, got: str) -> bool:
    """Sent from the job's page to a general one on the same site: the job is gone. A login page doesn't tell."""
    a, g = urlparse(asked), urlparse(got)
    name = a.path.rstrip("/").rsplit("/", 1)[-1]
    ids = re.findall(r"\d{2,}", a.path) or re.findall(r"\d{2,}", a.query) or [name]  # Stripe: /jobs/search?gh_jid=809 leads to /careers/listing/intern/809
    return a.hostname == g.hostname and a.path.rstrip("/") != g.path.rstrip("/") and not LOGIN.search(g.path) and not any(i in got for i in ids)


def closed(url: str) -> tuple[bool | None, str, str]:
    """Closed or not (None if a plain request can't tell), where the link really leads, and the page's text."""
    first = None  # the job's real address, behind freehire's forwarding one
    try:
        for _ in range(8):
            host = urlparse(url).hostname or ""
            if SKIP.search(host):
                return None, url, ""
            if host != "freehire.me":
                first = first or url
            if job := re.fullmatch(r"(https://[\w-]+\.bamboohr\.com/careers/\d+)(?:[/?].*)?", url):
                url = job[1] + "/detail"  # the page itself is an empty shell, the same for closed jobs
            r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en"}, timeout=(5, 15), allow_redirects=False)
            if not r.is_redirect:
                break
            url = urljoin(url, r.headers["location"])
    except requests.RequestException:
        return None, url, ""
    if r.status_code in GONE or first and lost(first, url):
        return True, url, ""
    if r.status_code != 200:
        return None, url, ""
    if "json" in r.headers.get("content-type", ""):
        return False, url, ""
    text = without_menus(r.text).get_text(" ", strip=True)
    return says_closed(text) or (False if text else None), url, text


def closed_in_browser(browser, url: str) -> tuple[bool | None, str]:
    html = browser.html(url, delay=0.5, tries=1, wait_for="h1")
    if html is None:
        return True if browser.last_status in GONE else None, ""
    text = without_menus(html).get_text(" ", strip=True)
    return says_closed(text) or lost(url, browser.last_url), text


def _same(row: dict) -> tuple:
    """The same job in the same place: a company can close it in one city and keep it in another."""
    where = norm(row["location"])
    near = CLUJ.search(where) or where in ("romania", "ro")
    return (norm(row["title"]), norm(row["company"]).partition(" ")[0],  # "Bosch Romania" on LinkedIn is "Bosch Group" elsewhere
            "remote" if row["mode"] == "remote" else "cluj" if near else where)


def closed_on_freehire(row: dict, ids: list[str]) -> bool:
    """freehire reads the companies' own pages and says when a job left them. True only if it closed every copy it had,
    and after we found this one: a later one may be a new posting."""
    for job_id in ids:
        at = ((get_json(f"{API}/{job_id}", delay=0.15) or {}).get("data") or {}).get("closed_at")
        if not at or datetime.fromisoformat(at).astimezone().replace(tzinfo=None).isoformat() < row["first_seen"]:
            return False
    return True


def check(con, browser, rows: list[dict]) -> None:
    """Remember which of these jobs are closed, and what their pages say about pay. Those found closed are looked at again after 3 days, in case we were wrong."""
    now = datetime.now()
    known = db.closed_links(con, since=(now - timedelta(days=3)).isoformat())
    gone, still_open, unknown = {_same(r) for r in rows if r["key"] in known}, set(), []
    rows = [r for r in rows if r["key"] not in known]
    # other sites keep a job up after the company closed it: ask freehire about the ones it knows too
    on_freehire = defaultdict(list)
    for r in con.execute("SELECT id, title, company, location, mode FROM jobs WHERE source = 'freehire'"):
        on_freehire[_same(r)].append(r["id"])
    old = {r["key"] for r in rows if not r["key"].startswith("freehire:")
           and (ids := on_freehire.get(_same(r))) and closed_on_freehire(r, ids)}
    for key in old:
        db.record_link(con, key, True, now.isoformat(timespec="seconds"))
    rows = [r for r in rows if r["key"] not in old]
    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(lambda r: closed(r["url"]), rows))
    blocked, counts = set(), {True: 0, False: 0, None: 0}
    for row, (result, url, text) in zip(rows, results):
        host = urlparse(url).hostname or ""
        if result is None and not SKIP.search(host) and host not in blocked:  # never opens LinkedIn: url is past all forwarding
            result, text = closed_in_browser(browser, url)
            if result is None:
                blocked.add(host)
        if result is None:
            unknown.append(row)
        else:
            (gone if result else still_open).add(_same(row))
        counts[result] += 1
        db.record_link(con, row["key"], result, now.isoformat(timespec="seconds"), pay_on_page(row["title"], text))
    for row in unknown:  # a LinkedIn copy can't be opened, but it's closed if the company's own page is
        if (job := _same(row)) in gone | still_open:
            db.record_link(con, row["key"], job not in still_open, now.isoformat(timespec="seconds"))
    print(f"[links] {len(rows)} jobs opened: {counts[True]} closed, {counts[False]} open, {counts[None]} can't be checked; {len(old)} closed by the company")
