"""LinkedIn's pages for visitors, against made-up ones: card reading, the page limit, a refusal. No network."""
import unittest
from unittest import mock

from jobscraper import __main__ as cli
from jobscraper import db, fetch
from jobscraper.sources import linkedin


def card(jid, title="Java Intern", company="Acme", place="Cluj-Napoca, Cluj, Romania", posted="2026-12-28"):
    return f"""<li><div class="base-card" data-entity-urn="urn:li:jobPosting:{jid}">
      <a class="base-card__full-link" href="https://ro.linkedin.com/jobs/view/x-{jid}?trk=1"></a>
      <h3 class="base-search-card__title"> {title} </h3><h4 class="base-search-card__subtitle"><a>{company}</a></h4>
      <span class="job-search-card__location">{place}</span><time datetime="{posted}">1 day ago</time></div></li>"""


class LinkedIn(unittest.TestCase):
    def scan(self, *pages):
        """One scan where LinkedIn answers with these pages, one after another; a number is an HTTP error."""
        asked, answers = [], iter(pages)

        def get(url, params, **_):
            asked.append((url, params))
            page = next(answers)
            return mock.Mock(ok=isinstance(page, str), content=str(page).encode(), status_code=200 if isinstance(page, str) else page)
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        with mock.patch.dict(cli.SOURCES, linkedin.SOURCES), mock.patch.object(fetch._http, "get", get), mock.patch.object(fetch.time, "sleep"), \
                mock.patch("builtins.print"), mock.patch("sys.stderr"):
            warning = cli.scan(con, None, "linkedin", "2026-12-29T13:00:00")
        return db.found(con, "linkedin", "2026-12-29T13:00:00"), warning, asked

    def test_reads_every_new_job_in_cluj_whatever_its_title(self):
        jobs, warning, asked = self.scan(card(11) + card(12, "Cook", place="Florești, Cluj, Romania"), card(12, "Cook") + card(13), card(14))
        self.assertEqual(sorted(j.id for j in jobs), ["11", "12", "13", "14"])
        self.assertEqual((jobs[0].title, jobs[0].company, jobs[0].location, jobs[0].posted, jobs[0].url),
                         ("Java Intern", "Acme", "Cluj-Napoca, Cluj, Romania", "2026-12-28", "https://www.linkedin.com/jobs/view/11"))
        self.assertEqual((warning, [p["start"] for _, p in asked]), ("", [0, 10, 20]))
        self.assertFalse(any("keywords" in p for _, p in asked))  # its search by word finds almost no internships

    def test_stops_at_the_first_refusal_and_keeps_what_it_has(self):
        jobs, warning, asked = self.scan(card(11), 429, card(12))
        self.assertEqual(([j.id for j in jobs], len(asked)), (["11"], 2))
        self.assertIn("1 pages couldn't be read", warning)

    def test_a_page_without_jobs_at_first_means_the_site_changed(self):
        self.assertIn("1 pages couldn't be read", self.scan("<h1>Join LinkedIn</h1>")[1])
        self.assertEqual(self.scan(card(11), "")[1], "")  # later it is just the end of the list


if __name__ == "__main__":
    unittest.main()
