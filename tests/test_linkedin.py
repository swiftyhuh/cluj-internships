"""LinkedIn source against a fake browser: card parsing, page limit, stop at a login/security page. No network."""
import unittest
from unittest import mock

from bs4 import BeautifulSoup

from jobscraper import config
from jobscraper.sources import linkedin


def card(jid, *texts):
    inner = "".join(f"<p>{t}</p>" for t in texts)
    return f'<div componentkey="job-card-component-ref-{jid}">{inner}</div>' * 2  # LinkedIn renders each card twice


class FakeBrowser:
    """Every search page is full of new CS internships, every job page has a description."""

    def __init__(self, wall_at=None, where="Cluj-Napoca (Hybrid)"):
        self.urls, self.last_url, self.last_status, self.wall_at, self.where = [], "", 200, wall_at, where

    def show(self):
        pass

    def html(self, url, **_):
        self.urls.append(url)
        self.last_url = "https://www.linkedin.com/checkpoint/x" if len(self.urls) == self.wall_at else url
        if "/jobs/view/" in url:
            return '<p>Part-time</p><p>About the job</p><p>Full-time</p><p data-testid="expandable-text-box">Text</p>'
        n = len(self.urls) * 100
        return "".join(card(n + i, "Java Intern", "Acme", self.where) for i in range(25))


class LinkedIn(unittest.TestCase):
    def test_parse_cards(self):
        html = (card(1, "Selected, Java Intern (m/f) (Verified job)", "Java Intern (m/f)", "Acme", "Cluj-Napoca (Hybrid)",
                     "Posted 2 days ago", "2 days ago")
                + card(2, "QA Intern", "Beta", "Romania (Remote)") + card(3, "C++ Intern", "Gamma", "Cluj-Napoca"))
        jobs = linkedin.parse_cards(BeautifulSoup(html, "lxml"))
        self.assertEqual([(j.title, j.company, j.location, j.mode) for j in jobs],
                         [("Java Intern (m/f)", "Acme", "Cluj-Napoca", "hybrid"), ("QA Intern", "Beta", "Romania", "remote"),
                          ("C++ Intern", "Gamma", "Cluj-Napoca", "")])
        self.assertTrue(jobs[0].posted and not jobs[1].posted)

    def test_page_limit_keeps_room_for_job_pages(self):
        b = FakeBrowser()
        jobs = list(linkedin.fetch(b, lambda key: False))
        self.assertEqual(len(b.urls), config.LINKEDIN_MAX_REQUESTS)
        self.assertEqual(sum("/jobs/view/" in u for u in b.urls), config.LINKEDIN_JOB_PAGES)
        self.assertEqual((jobs[-1].description, jobs[-1].time), ("Text", "part-time"))

    def test_known_jobs_are_returned_again_but_not_reopened(self):
        b = FakeBrowser()
        self.assertTrue(list(linkedin.fetch(b, lambda key: True)))  # returned, so their last_seen is refreshed
        self.assertFalse(any("/jobs/view/" in u for u in b.urls))

    def test_opens_only_jobs_the_user_could_take(self):
        for where, opened in (("Berlin (Remote)", True), ("Berlin (Hybrid)", False), ("Berlin", False), ("Cluj-Napoca", True)):
            b = FakeBrowser(where=where)
            list(linkedin.fetch(b, lambda key: False))
            self.assertEqual(any("/jobs/view/" in u for u in b.urls), opened, where)

    def test_stops_at_security_check(self):
        b, got = FakeBrowser(wall_at=3), []
        with self.assertRaises(linkedin.Stop), mock.patch("builtins.print"):
            for j in linkedin.fetch(b, lambda key: False):
                got.append(j)
        self.assertEqual((len(b.urls), len(got)), (3, 50))  # no page after the wall; earlier jobs kept


if __name__ == "__main__":
    unittest.main()
