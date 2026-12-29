"""Telling closed jobs from open ones. No network."""
import unittest
from unittest import mock

from jobscraper import db, links
from jobscraper.model import Job


class Links(unittest.TestCase):
    def test_what_closed_pages_say(self):
        for text in ("Sorry, This job posting is no longer available.", "This position is no longer active", "This job has expired",
                     "Sorry this job is no longer available.", "Hmm, we couldn't find this job", "Sorry, this job is not available in your region",
                     "This job is not allowed to be viewed", "Anunțul a expirat"):
            self.assertTrue(links.says_closed(text), text)
        for text in ("Java Intern", "Apply now. The position is open until filled.", "You find bugs before they are closed.",
                     "x " * 1500 + "This job has expired"):
            self.assertFalse(links.says_closed(text), text)

    def test_sent_away_from_the_job(self):
        self.assertTrue(links.lost("https://a.b/job/vulcury/intern-123", "https://a.b/company/vulcury"))
        self.assertTrue(links.lost("https://a.b/careers/214", "https://a.b/careers"))
        self.assertFalse(links.lost("https://a.b/job/123", "https://a.b/en/job/123-java-intern"))
        self.assertFalse(links.lost("https://a.b/job/123", "https://other.com/apply"))
        self.assertFalse(links.lost("https://a.b/jobs/search?gh_jid=809", "https://a.b/careers/listing/intern/809"))
        self.assertTrue(links.lost("https://a.b/jobs/search?gh_jid=809", "https://a.b/jobs"))

    def test_a_login_page_says_nothing_about_the_job(self):
        for login in ("login", "en/sign-in", "users/sign_in", "account/signin", "sso/auth"):
            self.assertFalse(links.lost("https://a.b/jobs/123", f"https://a.b/{login}"), login)
        self.assertTrue(links.lost("https://a.b/jobs/123", "https://a.b/authors"))

    def test_applications_are_closed(self):
        self.assertTrue(links.says_closed("Java Intern. Applications are now closed."))
        self.assertFalse(links.says_closed("You can apply until applications are closed."))

    def test_never_opens_linkedin_even_behind_a_forwarding_link(self):
        answer = mock.Mock(is_redirect=True, headers={"location": "https://www.linkedin.com/jobs/view/1"})
        con, browser = db.connect(":memory:"), mock.Mock()
        self.addCleanup(con.close)
        with mock.patch.object(links.requests, "get", return_value=answer) as get:
            links.check(con, browser, [{"key": "f:1", "url": "https://freehire.me/go/1", "title": "a", "company": "b", "location": "Cluj-Napoca", "mode": ""}])
        self.assertEqual([c.args[0] for c in get.call_args_list], ["https://freehire.me/go/1"])
        browser.html.assert_not_called()
        self.assertEqual(db.closed_links(con), set())  # can't tell = stays in the lists

    def test_linkedin_copy_goes_when_the_companys_own_page_is_closed(self):
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        rows = [{"key": k, "url": u, "title": t, "company": c, "location": "Cluj-Napoca", "mode": ""} for k, u, t, c in [
            ("f:1", "https://ibm.example/1", "Data Intern", "IBM"), ("li:1", "https://www.linkedin.com/jobs/view/1", "Data Intern", "IBM Romania"),
            ("f:2", "https://b.example/2", "Web Intern", "B"), ("f:3", "https://b.example/3", "Web Intern", "B"),
            ("li:2", "https://www.linkedin.com/jobs/view/2", "Web Intern", "B")]]
        answers = {"https://ibm.example/1": True, "https://b.example/2": True, "https://b.example/3": False}
        with mock.patch.object(links, "closed", lambda url: (answers.get(url), url, "Web Intern B No fixed duration Unpaid Remote" if url.endswith("3") else "")):
            links.check(con, mock.Mock(), rows)
        self.assertEqual(db.closed_links(con), {"f:1", "li:1", "f:2"})  # B has another copy that is open
        self.assertEqual(db.page_pay(con), {"f:3": "Unpaid"})
        db.record_link(con, "f:3", False, "2026-12-29")  # not readable this time
        self.assertEqual(db.page_pay(con), {"f:3": "Unpaid"})

    def test_a_page_that_cannot_be_read_keeps_its_last_answer(self):
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        rows = [{"key": k, "url": k, "title": t, "company": "B", "location": "Cluj-Napoca", "mode": ""}
                for k, t in (("s:closed", "Web Intern"), ("s:open", "Java Intern"), ("s:new", "Data Intern"), ("li:copy", "QA Intern"), ("s:copy", "QA Intern"))]
        for key, closed in (("s:closed", True), ("s:open", False), ("li:copy", True)):
            db.record_link(con, key, closed, "2026-12-01")  # long enough ago to be looked at again
        with mock.patch.object(links, "closed", lambda url: (False if url == "s:copy" else None, "https://www.linkedin.com/x", "")):
            links.check(con, mock.Mock(), rows)
        self.assertEqual(db.closed_links(con), {"s:closed"})  # the LinkedIn one has a copy that is open again

    def test_copy_goes_when_freehire_says_the_company_closed_it(self):
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        for i, (title, city) in enumerate((("Planning Student", "Cluj-Napoca, CJ, ro"), ("Case Intern", "Cluj"), ("Again Intern", "Romania"),
                                           ("Listed Intern", "Cluj-Napoca"), ("Listed Intern", "Cluj-Napoca"), ("Other City Intern", "Tampere"))):
            db.upsert(con, Job("freehire", str(i), "u", title, "Bosch Group", city), "2026-12-19")
        rows = [{"key": f"hipo:{i}", "url": "https://x.y", "title": t, "company": "Bosch Romania", "location": "Cluj Napoca", "mode": "unknown", "first_seen": seen} for i, (t, seen) in enumerate(
            [("Planning Student", "2026-12-19T21:00:00"), ("Case Intern", "2026-12-19T21:00:00"), ("Again Intern", "2026-12-25T10:00:00"),
             ("Listed Intern", "2026-12-19T21:00:00"), ("Unknown Intern", "2026-12-19T21:00:00"), ("Other City Intern", "2026-12-19T21:00:00")])]
        at = {"0": "2026-12-20T12:02:20Z", "1": None, "2": "2026-12-20T12:02:20Z", "3": "2026-12-20T12:02:20Z", "4": None, "5": "2026-12-20T12:02:20Z"}
        with mock.patch.object(links, "get_json", lambda url, **_: {"data": {"closed_at": at[url[-1]]}}), \
                mock.patch.object(links, "closed", lambda url: (False, url, "")):
            links.check(con, mock.Mock(), rows)
        self.assertEqual(db.closed_links(con), {"hipo:0"})  # 1 is open, 2 was posted again later, 3 has a second copy that is open, 5 closed in another city


if __name__ == "__main__":
    unittest.main()
