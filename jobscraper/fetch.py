"""Two ways to load a URL: plain HTTP for JSON APIs, a real Chrome for HTML sites."""
import contextlib
import random
import subprocess
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

UA = "Mozilla/5.0 (compatible; jobscraper; personal use)"  # we say that we're a program: a site may refuse us, and then we don't read it
PROFILE_DIR = Path(__file__).resolve().parent.parent / ".browser-profile"
RETRY_STATUS = {429, 500, 502, 503, 504}
GONE = (404, 410)  # an answer, not a failure: the page doesn't exist


class Unread(threading.local):
    """Pages the current source couldn't load. To the sources such a page looks like the end of a list, so scan() must
    know, or the jobs on it would count as closed."""
    pages = 0


unread = Unread()


def pages(most: int) -> Iterator[int]:
    """Page numbers, for a reader that breaks off where the list ends. One that uses them all up may have missed the rest."""
    yield from range(1, most + 1)
    unread.pages += 1


def side_by_side(work, items, at_once: int) -> Iterator:
    """Like map(), in threads. The pages they couldn't load count for the source that asked."""
    def one(item):
        unread.pages = 0
        return work(item), unread.pages
    with ThreadPoolExecutor(at_once) as pool:
        for result, missed in pool.map(one, items):
            unread.pages += missed
            yield result

_http = requests.Session()
_http.headers["User-Agent"] = UA


def _pause(delay: float) -> None:
    if delay:
        time.sleep(delay + random.random() * delay)


@lru_cache(maxsize=None)
def _robots(site: str) -> RobotFileParser:
    rules = RobotFileParser()
    try:
        answer = _http.get(f"{site}/robots.txt", timeout=15)
        rules.parse(answer.text.splitlines() if answer.ok else [])
    except requests.RequestException:
        rules.parse([])
    return rules


def allowed(url: str) -> bool:
    """Does the site's robots.txt let programs read this? For lists that nobody looked at before: new companies are found by themselves."""
    parts = urlsplit(url)
    if may := _robots(f"{parts.scheme}://{parts.netloc}").can_fetch(UA, url):
        return may
    print(f"    {parts.netloc} asks programs to stay out: not read")
    return False


def get_json(url: str, params: dict | None = None, delay: float = 0.5, tries: int = 3, turn=None, body: dict | None = None):
    """GET a JSON API, or POST to it when there is a body. Returns parsed JSON, or None after retries (the caller logs and skips).
    turn: shared by threads that ask the same site, so that the pause is between any two of their requests."""
    r = _get(url, params, delay, tries, turn, body)
    return r.json() if r else None


def get_text(url: str, params: dict | None = None, delay: float = 0.5, tries: int = 3) -> str | None:
    """GET a feed or page over plain HTTP (for public feeds; HTML sites go through Browser)."""
    r = _get(url, params, delay, tries)
    if not r:
        return None
    try:
        return r.content.decode()  # Personio doesn't say that it's UTF-8, and requests then takes it for something older
    except UnicodeDecodeError:
        return r.text


def _get(url: str, params: dict | None, delay: float, tries: int, turn=None, body: dict | None = None):
    for attempt in range(tries):
        with turn or contextlib.nullcontext():
            _pause(delay)
        asked = ""  # how many seconds the site wants us to wait
        try:
            r = _http.post(url, params=params, json=body, timeout=30) if body else _http.get(url, params=params, timeout=30)
        except requests.RequestException as e:
            print(f"    ! {url}: {e!r}")
        else:
            if r.ok:
                return r
            print(f"    ! {url}: HTTP {r.status_code}")
            if r.status_code in GONE:
                return None
            if r.status_code not in RETRY_STATUS:
                break
            asked = r.headers.get("Retry-After", "")
        if attempt + 1 < tries:
            time.sleep(max(10 * (attempt + 1), min(int(asked), 120) if asked.isdigit() else 0))
    unread.pages += 1
    return None


CF_TITLES = ("just a moment", "un moment", "attention required", "checking your browser", "security check")
CF_CLEARED = "() => !%s.some(t => document.title.toLowerCase().includes(t))" % list(CF_TITLES)


def _cloudflare_check(page) -> bool:
    return any(t in page.title().lower() for t in CF_TITLES)


class Browser:
    """Real Chrome via Playwright, on the profile in .browser-profile/ where you logged in, or without any logins."""

    def __init__(self, headless: bool = True, logins: bool = True):
        self.headless, self.logins = headless, logins
        self._pw = None
        self._ctx = None

    def __enter__(self):
        self._pw = sync_playwright().start()
        return self

    def __exit__(self, *exc):
        if self._ctx:
            with contextlib.suppress(PlaywrightError):  # it died
                self._ctx.close()
        self._pw.stop()

    def _context(self):
        if not self._ctx:  # not before a page needs it: freehire alone runs without Chrome
            how = {"channel": "chrome", "headless": self.headless}
            self._ctx = (self._pw.chromium.launch_persistent_context(str(PROFILE_DIR), locale="en-US", **how) if self.logins
                         else self._pw.chromium.launch(**how).new_context(locale="en-US"))
        return self._ctx

    def _new_page(self):
        with contextlib.suppress(PlaywrightError):
            return self._context().new_page()
        self._ctx = None  # Chrome died: start it again
        return self._context().new_page()

    def html(self, url: str, delay: float = 1.5, tries: int = 3, wait_for: str = "") -> str | None:
        """Load a page and return its HTML, or None after retries. wait_for: selector drawn later by the page's scripts.
        self.last_status = last HTTP status (0 = error), self.last_url = where we ended up."""
        page, self.last_status = None, 0
        try:
            page = self._new_page()
            for attempt in range(tries):
                _pause(delay)
                self.last_status, self.last_url = 0, url
                try:
                    resp = page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                except PlaywrightError as e:
                    print(f"    ! {url}: {str(e).splitlines()[0]}")
                else:
                    self.last_status = status = resp.status if resp else 0
                    if status in (403, 503) and _cloudflare_check(page):
                        # Cloudflare's "checking your browser" page clears itself in a real browser: wait like a
                        # person would. The clearance cookie stays in the profile for later visits.
                        # A "verify you are human" checkbox needs a person: with --show, wait for you to tick it.
                        # This code never clicks it itself.
                        if not self.headless:
                            print(f"    >>> human check on {url.split('/')[2]}: solve it in the browser window"
                                  " (waiting up to 3 minutes)")
                        try:
                            page.wait_for_function(CF_CLEARED, timeout=25_000 if self.headless else 180_000)
                            page.wait_for_load_state("domcontentloaded")
                            self.last_status = status = 200
                        except PlaywrightError:
                            print(f"    ! {url}: human check not cleared; run with --show and solve it once by hand")
                            break
                    if status and status < 400:
                        if wait_for:
                            try:
                                page.wait_for_selector(wait_for, state="attached", timeout=20_000)
                                page.wait_for_timeout(3_000)  # the rest of the list follows the first item
                            except PlaywrightError:
                                pass  # an empty result list is a valid page
                        self.last_url = page.url
                        return page.content()
                    print(f"    ! {url}: HTTP {status}")
                    if status in GONE:
                        return None
                    if status not in RETRY_STATUS:
                        break
                if attempt + 1 < tries:
                    time.sleep(15 * (attempt + 1))
            unread.pages += 1
            return None
        except PlaywrightError as e:  # Chrome can't start or died, or the page never stands still: only this page is lost
            print(f"    ! {url}: {str(e).splitlines()[0]}")
            self.last_status = 0
            unread.pages += 1
            return None
        finally:
            if page:
                page.close()


def login(urls: list[str]) -> None:
    """Open the scraper's profile in plain Chrome (no automation) so you can log in by hand.
    Returns when you close the window. Passwords are never seen by this code."""
    print("Log in on the open tabs, then close the Chrome window to save the session.")
    # password-store=basic: Playwright starts Chrome this way; with another store it couldn't read these cookies.
    subprocess.run(["google-chrome-stable", f"--user-data-dir={PROFILE_DIR}", "--password-store=basic",
                    "--no-first-run", *urls], check=True)
