"""Two ways to load a URL: plain HTTP for JSON APIs, a real Chrome for HTML sites."""
import contextlib
import random
import subprocess
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PROFILE_DIR = Path(__file__).resolve().parent.parent / ".browser-profile"
RETRY_STATUS = {429, 500, 502, 503, 504}
GONE = (404, 410)  # an answer, not a failure: the page doesn't exist


class Unread(threading.local):
    """Pages the current source couldn't load. To the sources such a page looks like the end of a list, so scan() must
    know, or the jobs on it would count as closed."""
    pages = 0


unread = Unread()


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


def get_json(url: str, params: dict | None = None, delay: float = 0.5, tries: int = 3, turn=None):
    """GET a JSON API. Returns parsed JSON, or None after retries (the caller logs and skips).
    turn: shared by threads that ask the same site, so that the pause is between any two of their requests."""
    r = _get(url, params, delay, tries, turn)
    return r.json() if r else None


def get_text(url: str, params: dict | None = None, delay: float = 0.5, tries: int = 3) -> str | None:
    """GET a feed or page over plain HTTP (for public feeds; HTML sites go through Browser)."""
    r = _get(url, params, delay, tries)
    return r.text if r else None


def _get(url: str, params: dict | None, delay: float, tries: int, turn=None):
    for attempt in range(tries):
        with turn or contextlib.nullcontext():
            _pause(delay)
        try:
            r = _http.get(url, params=params, timeout=30)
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
        time.sleep(10 * (attempt + 1))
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
        self.ua = ""

    def __enter__(self):
        self._pw = sync_playwright().start()
        return self

    def __exit__(self, *exc):
        if self._ctx:
            self._ctx.close()
        self._pw.stop()

    def show(self) -> None:
        """Use a visible window from here on (one profile can only be open once, so restart it)."""
        if self.headless and self._ctx:
            self._ctx.close()
            self._ctx = None
        self.headless = False

    def _context(self):
        if not self._ctx:  # not before a page needs it: freehire alone runs without Chrome
            # Headless Chrome says "HeadlessChrome" in its user agent and some sites (eJobs) block that;
            # send the normal UA of the same Chrome version instead.
            if not self.logins:
                b = self._pw.chromium.launch(channel="chrome", headless=self.headless)
                self._ctx = b.new_context(locale="en-US", user_agent=UA.replace("131.0", b.version))
                return self._ctx
            if not self.ua:
                b = self._pw.chromium.launch(channel="chrome", headless=True)
                self.ua = UA.replace("131.0", b.version)
                b.close()
            self._ctx = self._pw.chromium.launch_persistent_context(
                str(PROFILE_DIR), channel="chrome", headless=self.headless, locale="en-US", user_agent=self.ua
            )
        return self._ctx

    def html(self, url: str, delay: float = 1.5, tries: int = 3, wait_for: str = "") -> str | None:
        """Load a page and return its HTML, or None after retries. wait_for: selector drawn later by the page's scripts.
        self.last_status = last HTTP status (0 = error), self.last_url = where we ended up."""
        page = self._context().new_page()
        try:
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
        finally:
            page.close()


def login(urls: list[str]) -> None:
    """Open the scraper's profile in plain Chrome (no automation) so you can log in by hand.
    Returns when you close the window. Passwords are never seen by this code."""
    print("Log in on the open tabs, then close the Chrome window to save the session.")
    # password-store=basic: Playwright starts Chrome this way; with another store it couldn't read these cookies.
    subprocess.run(["google-chrome-stable", f"--user-data-dir={PROFILE_DIR}", "--password-store=basic",
                    "--no-first-run", *urls], check=True)
