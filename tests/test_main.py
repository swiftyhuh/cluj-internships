"""What `internships --scan` starts. Nothing is scanned or served."""
import contextlib
import importlib
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from jobscraper import __main__ as cli
from jobscraper import config, db, fetch, sources
from jobscraper.model import Job, Source


class Scan(unittest.TestCase):
    def started(self, *argv):
        with mock.patch("sys.argv", ["jobscraper", *argv]), mock.patch.object(cli.web, "serve") as serve, \
                mock.patch.object(cli.subprocess, "Popen") as popen:
            cli.main()
        serve.assert_called_once()
        return popen.call_args and popen.call_args[0][0][-2:]

    def test_hours(self):
        self.assertIsNone(self.started("web"))
        self.assertEqual(self.started("web", "--scan"), ["--hours", "24"])
        self.assertEqual(self.started("web", "--scan", "72"), ["--hours", "72"])

    def test_mistakes_are_refused(self):
        for argv in (["web", "--scan", "0"], ["linkedin", "--scan"], ["freehire", "--small"]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                self.started(*argv)

    def test_a_small_scan_leaves_the_sites_that_limit_us_to_the_main_one(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, config, "MAX_AGE_HOURS", None)
        with mock.patch.object(config, "ROOT", folder.name), mock.patch.object(config, "DB_PATH", Path(folder.name) / "jobs.db"), \
                mock.patch.object(cli, "read_sites", return_value=[]) as read, mock.patch.object(cli.links, "check") as links, \
                mock.patch("sys.argv", ["jobscraper", "--small"]), mock.patch("builtins.print"):
            cli.main()
        names = read.call_args[0][2]
        self.assertEqual(set(sources.SOURCES) - set(names), {"indeed"})  # LinkedIn and BestJobs are off
        self.assertEqual((config.MAX_AGE_HOURS, read.call_args[1]["whole"]), (24, False))
        links.assert_not_called()

    def test_linkedin_and_bestjobs_only_when_turned_on(self):
        self.addCleanup(importlib.reload, sources)
        for on in (False, True):
            with mock.patch.object(config, "LINKEDIN", on), mock.patch.object(config, "BESTJOBS", on):
                self.assertEqual({"linkedin", "bestjobs"} & importlib.reload(sources).SOURCES.keys(), {"linkedin", "bestjobs"} if on else set())

    def test_a_site_with_a_limit_is_not_read_again_too_soon(self):
        con, reads = db.connect(":memory:"), []
        self.addCleanup(con.close)
        source = Source(lambda *_: reads.append(1) or [], hours_apart=20)
        with mock.patch.dict(cli.SOURCES, {"a": source}), mock.patch("builtins.print"):
            for hours_ago, times in ((30, 1), (5, 2), (0, 2)):
                cli.scan(con, None, "a", (datetime.now() - timedelta(hours=hours_ago)).isoformat())
                self.assertEqual(len(reads), times)

    def scan_with(self, targets, fake_browser=True, **sites):
        """A whole scan of fake sites. Returns the runs it recorded: site -> (jobs saved, warning)."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "DB_PATH", Path(tmp) / "jobs.db"), \
                mock.patch.object(cli, "Browser") if fake_browser else contextlib.nullcontext(), mock.patch.object(cli.links, "check"), mock.patch.dict(cli.SOURCES, sites, clear=True), mock.patch("sys.stderr"), mock.patch("builtins.print"), \
                mock.patch("sys.argv", ["jobscraper", *targets]), mock.patch.object(cli.fcntl, "flock"):
            cli.main()
            con = db.connect(str(config.DB_PATH))
            self.addCleanup(con.close)
            return {r["source"]: (r["saved"], r["warning"]) for r in con.execute("SELECT * FROM runs")}

    def test_a_second_look_comes_last_and_belongs_to_the_same_site(self):
        calls = []

        def more(browser, found):
            calls.append([j.id for j in found])
            fetch.unread.pages += len(targets_warn)
            return [Job("a", "2", "u", "Web Intern", "Acme", "Cluj-Napoca")]
        a = Source(lambda *_: calls.append("a") or [Job("a", "1", "u", "Java Intern", "Acme", "Cluj-Napoca")], more=more)
        b = Source(lambda *_: calls.append("b") or [])
        targets_warn = []
        self.assertEqual(self.scan_with([], a=a, b=b)["a"], (2, ""))
        self.assertEqual(calls, ["a", "b", ["1"]])
        targets_warn = [1]
        self.assertEqual(self.scan_with([], a=a, b=b)["a"], (2, "a: 1 pages couldn't be read, some jobs may be missing until the next scan"))
        calls.clear()
        self.scan_with(["a"], a=a, b=b)  # alone there is nothing to wait for: two pages in a row is what brings the human check
        self.assertEqual(calls, ["a"])

    def test_sites_run_side_by_side_and_one_failure_stops_nothing(self):
        both = threading.Barrier(2, timeout=5)  # opens only if the plain one and the browser one run at the same time

        def plain(browser, have):
            both.wait()
            return [Job("remotive", "1", "u", "Java Intern", "Acme", mode="remote")]

        def paged(browser, have):
            both.wait()
            yield Job("ejobs", "1", "u", "Data Intern", "Beta", "Cluj-Napoca")
            raise RuntimeError("site changed")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "DB_PATH", Path(tmp) / "jobs.db"), mock.patch.object(cli, "Browser"), \
                mock.patch.dict(cli.SOURCES, {"remotive": Source(plain, via="http"), "ejobs": Source(paged)}), mock.patch("sys.stderr"), mock.patch("builtins.print"), \
                mock.patch("sys.argv", ["jobscraper", "remotive", "ejobs"]), mock.patch.object(cli.fcntl, "flock"):
            cli.main()
            con = db.connect(str(config.DB_PATH))
            self.addCleanup(con.close)
            self.assertEqual(sorted(j.key for j in db.scanned_jobs(con)), ["ejobs:1", "remotive:1"])
            self.assertEqual(db.scan_info(con)["warnings"], ["ejobs: failed, only 1 postings"])

    def test_company_sites_are_read_several_at_once_in_browsers_without_your_logins(self):
        together, browsers = threading.Barrier(2, timeout=5), set()  # opens only if two are read at the same time

        def page(browser, have):
            browsers.add(id(browser))
            together.wait()
            return []

        def mine(browser, have):
            browsers.discard(id(browser))
            return []
        with mock.patch.object(cli, "Browser", side_effect=lambda **kw: mock.MagicMock(**{"__enter__.return_value": mock.Mock(**kw)})) as opened:
            runs = self.scan_with([], fake_browser=False, a=Source(page, via="guest"), b=Source(page, via="guest"), c=Source(mine))
        self.assertEqual(runs, {"a": (0, ""), "b": (0, ""), "c": (0, "")})
        self.assertEqual(len(browsers), 2)
        self.assertEqual(sorted(c.kwargs.get("logins", True) for c in opened.call_args_list), [False, False, True])

    def test_waits_as_long_as_a_site_asks_but_not_after_the_last_try(self):
        busy = mock.Mock(ok=False, status_code=429, headers={"Retry-After": "45"})
        with mock.patch.object(fetch._http, "get", return_value=busy), mock.patch.object(fetch.time, "sleep") as sleep, mock.patch("builtins.print"):
            self.assertIsNone(fetch.get_json("https://x.y", delay=0))
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [45, 45])

    def test_we_say_that_we_are_a_program(self):
        for agent in (fetch.UA, fetch._http.headers["User-Agent"]):
            self.assertIn("jobscraper", agent)
            self.assertNotIn("Chrome", agent)

        def options(logins):
            with mock.patch.object(fetch, "sync_playwright") as pw:
                with fetch.Browser(logins=logins) as browser:
                    browser._context()
                return str(pw.mock_calls)
        self.assertFalse(any("user_agent" in options(logins) for logins in (True, False)))  # Chrome introduces itself

    def test_when_chrome_dies_or_a_page_never_stands_still_only_that_page_is_lost(self):
        def chrome(html):
            page = mock.MagicMock(url="https://x.y")
            page.goto.return_value.status = 200
            page.content.side_effect = html
            return mock.Mock(**{"new_page.return_value": page})
        error, dead = fetch.PlaywrightError("Target closed"), chrome([])
        with mock.patch.object(fetch, "sync_playwright") as pw, mock.patch("builtins.print"), fetch.Browser() as browser:
            launch = pw.return_value.start.return_value.chromium.launch_persistent_context
            launch.side_effect = [dead, chrome([error, "fine"]), error]
            browser._context()
            dead.new_page.side_effect = dead.close.side_effect = error  # it died
            fetch.unread.pages = 0
            self.assertIsNone(browser.html("https://x.y", delay=0, tries=1))  # read by a new Chrome, but the page was still moving
            self.assertEqual((fetch.unread.pages, browser.last_status), (1, 0))
            self.assertEqual(browser.html("https://x.y", delay=0, tries=1), "fine")
            browser._ctx = dead
            self.assertIsNone(browser.html("https://x.y", delay=0, tries=1))  # no new one can start
            self.assertEqual(fetch.unread.pages, 2)

    def test_letters_are_right_when_a_site_does_not_name_its_encoding(self):
        for sent, encoding in (("Florești", "utf-8"), ("Brünn", "iso-8859-1")):
            answer = fetch.requests.Response()
            answer.status_code, answer._content, answer.encoding = 200, sent.encode(encoding), "ISO-8859-1"  # what requests assumes for text/xml
            with mock.patch.object(fetch._http, "get", return_value=answer):
                self.assertEqual(fetch.get_text("https://x.y", delay=0), sent)

    def test_a_site_that_asks_programs_to_stay_out_is_not_read(self):
        def get(url, **_):
            asked.append(url)
            text = {"https://no.eu/robots.txt": "User-agent: *\nDisallow: /", "https://part.eu/robots.txt": "User-agent: *\nDisallow: /jobs.rss"}.get(url)
            if "down" in url:
                raise fetch.requests.ConnectionError
            return mock.Mock(ok=text is not None, text=text or "Not found")
        asked = []
        fetch._robots.cache_clear()
        self.addCleanup(fetch._robots.cache_clear)
        with mock.patch.object(fetch._http, "get", get), mock.patch("builtins.print"):
            got = {url: fetch.allowed(f"https://{url}") for url in ("no.eu/xml", "part.eu/jobs.rss?per_page=500", "part.eu/xml", "none.eu/xml", "down.eu/xml")}
        self.assertEqual(got, {"no.eu/xml": False, "part.eu/jobs.rss?per_page=500": False, "part.eu/xml": True, "none.eu/xml": True, "down.eu/xml": True})
        self.assertEqual(len(asked), 4)  # each site once

    def test_helpers_share_one_pace(self):  # freehire counts all our requests together
        starts, turn = [], threading.Lock()

        def get(*_, **__):
            starts.append(time.monotonic())
            time.sleep(0.05)
            return mock.Mock(ok=True)
        with mock.patch.object(fetch._http, "get", side_effect=get):
            list(fetch.side_by_side(lambda n: fetch.get_json("https://x.y", delay=0.02, turn=turn), range(8), 4))
        self.assertGreaterEqual(min(b - a for a, b in zip(starts, starts[1:], strict=False)), 0.019)

    def test_pages_missed_by_helpers_count_for_the_site(self):
        def work(n):
            fetch.unread.pages += n
            return n * 10
        fetch.unread.pages = 1
        self.assertEqual(list(fetch.side_by_side(work, [0, 1, 2, 0], 2)), [0, 10, 20, 0])
        self.assertEqual(fetch.unread.pages, 4)

    def test_a_site_that_shrank_is_believed_the_second_time_but_an_empty_one_never(self):
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        found = []
        with mock.patch.dict(cli.SOURCES, {"a": Source(lambda *_: [Job("a", str(i), "u", "Java Intern") for i in range(found[-1])])}), mock.patch("builtins.print"):
            for n, broken in ((40, False), (15, True), (15, False), (0, True), (0, True), (15, False)):
                found.append(n)
                warning = cli.scan(con, None, "a", f"2026-12-{len(found):02}")
                self.assertEqual("looks broken" in warning, broken, found)

    def test_a_site_nobody_could_read_says_so(self):
        def opened(logins=True, **_):
            if not logins:
                raise RuntimeError("no browser")  # each thread dies before its first site
            return mock.MagicMock()
        with mock.patch.object(cli, "Browser", side_effect=opened), mock.patch.object(threading, "excepthook"):
            runs = self.scan_with([], fake_browser=False, a=Source(lambda *_: [], via="guest"), b=Source(lambda *_: []))
        self.assertEqual(runs, {"a": (0, "a: failed, only 0 postings"), "b": (0, "")})

    def test_a_page_that_did_not_load_never_closes_jobs(self):
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        job = Job("remotive", "1", "u", "Java Intern", "Acme", mode="remote")
        for status, complete in ((404, 1), (403, 0)):  # no such page = the end of the list; refused = there may be more
            answer = mock.Mock(ok=False, status_code=status)

            def source(browser, have):
                fetch.get_json("https://x.y", delay=0)
                return [job]
            with mock.patch.dict(cli.SOURCES, {"remotive": Source(source)}), mock.patch.object(fetch._http, "get", return_value=answer), mock.patch("builtins.print"):
                warning = cli.scan(con, None, "remotive", f"2026-12-{status}")
            self.assertEqual((con.execute("SELECT complete FROM runs ORDER BY rowid DESC").fetchone()[0], bool(warning)), (complete, not complete))


if __name__ == "__main__":
    unittest.main()
