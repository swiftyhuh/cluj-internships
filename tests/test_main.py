"""What `internships --scan` starts. Nothing is scanned or served."""
import importlib
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobscraper import __main__ as cli
from jobscraper import config, db, fetch, sources
from jobscraper.model import Job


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
        for argv in (["web", "--scan", "0"], ["linkedin", "--scan"]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                self.started(*argv)

    def test_linkedin_only_when_turned_on(self):
        self.assertNotIn("linkedin", sources.SOURCES)
        self.addCleanup(importlib.reload, sources)
        with mock.patch.object(config, "LINKEDIN", True):
            self.assertIn("linkedin", importlib.reload(sources).SOURCES)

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
                mock.patch.dict(cli.SOURCES, {"remotive": plain, "ejobs": paged}), mock.patch("sys.stderr"), mock.patch("builtins.print"), \
                mock.patch("sys.argv", ["jobscraper", "remotive", "ejobs"]), mock.patch.object(cli.fcntl, "flock"):
            cli.main()
            con = db.connect(str(config.DB_PATH))
            self.addCleanup(con.close)
            self.assertEqual(sorted(j.key for j in db.scanned_jobs(con)), ["ejobs:1", "remotive:1"])
            self.assertEqual(db.scan_info(con)["warnings"], ["ejobs: failed, only 1 postings"])

    def test_a_page_that_did_not_load_never_closes_jobs(self):
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        job = Job("remotive", "1", "u", "Java Intern", "Acme", mode="remote")
        for status, complete in ((404, 1), (403, 0)):  # no such page = the end of the list; refused = there may be more
            answer = mock.Mock(ok=False, status_code=status)

            def source(browser, have):
                fetch.get_json("https://x.y", delay=0)
                return [job]
            with mock.patch.dict(cli.SOURCES, {"remotive": source}), mock.patch.object(fetch._http, "get", return_value=answer), mock.patch("builtins.print"):
                warning = cli.scan(con, None, "remotive", f"2026-12-{status}")
            self.assertEqual((con.execute("SELECT complete FROM runs ORDER BY rowid DESC").fetchone()[0], bool(warning)), (complete, not complete))


if __name__ == "__main__":
    unittest.main()
