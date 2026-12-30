"""Company career pages against a fake browser: which links count as jobs. No network."""
import unittest
from datetime import date
from unittest import mock

from jobscraper import db, fetch
from jobscraper.classify import classify
from jobscraper.sources import companies

YEAR = date.today().year
LIST = f"""<nav><a href="/career/internships">Internships at Yonder</a></nav>
<ul><li><a href="/job/java#apply"><h3>Java Internship</h3> Learn with us</a> Cluj-Napoca</li>
<li><a href="/job/php">Senior PHP Developer</a> Iasi</li>
<li><a href="/job/web">Web Internship</a></li>
<li><a href="/job/gone">Testing Internship</a> Cluj-Napoca</li>
<li><a href="/job/ai-{YEAR - 1}">AI Internship</a> Cluj-Napoca</li>
<li><a href="https://facebook.com/yonder">Follow us</a></li></ul>"""


REFUSED = object()


class FakeBrowser:
    def __init__(self, pages):
        self.pages, self.opened = pages, []

    def html(self, url, **_):
        self.opened.append(url.rsplit("/", 1)[-1])
        page = self.pages.get(self.opened[-1])
        if page == REFUSED:  # what Browser.html does then; a page that doesn't exist is no miss
            fetch.unread.pages += 1
        return None if page == REFUSED else page


class Companies(unittest.TestCase):
    def setUp(self):  # a plain request finds every page but the one that is gone
        answer = mock.patch("requests.get", lambda url, **_: mock.Mock(status_code=404 if url.endswith("/gone") else 200))
        answer.start()
        self.addCleanup(answer.stop)

    def test_takes_job_links_and_opens_only_internships(self):
        browser = FakeBrowser({"careers": LIST, "java": "<p>Write Java.</p>", "web": "<p>Our Cluj office.</p><footer>x</footer>"})
        jobs = {j.url.rsplit("/", 1)[-1]: j for j in companies.SOURCES["datavid"].read(browser, lambda key: False)}
        self.assertEqual(sorted(jobs), ["java", "php", "web"])  # not the menu, the dead link, last year's or Facebook
        self.assertEqual(browser.opened, ["careers", "java", "web"])
        self.assertEqual((jobs["java"].title, jobs["java"].company), ("Java Internship", "Datavid"))
        self.assertEqual([classify(jobs[k])["place"] for k in ("java", "web")], ["Cluj-Napoca"] * 2)

    def test_a_dead_link_that_shows_chrome_a_human_check_is_no_warning(self):  # Evozon's short link to a 2024 internship
        fetch.unread.pages = 0
        jobs = companies.SOURCES["datavid"].read(FakeBrowser({"careers": LIST, "java": "x", "web": "x", "gone": REFUSED}), lambda key: False)
        self.assertEqual((len(jobs), fetch.unread.pages), (3, 0))

    def test_a_job_page_that_refuses_us_keeps_its_job(self):
        pages = {"careers": LIST, "java": REFUSED}
        self.assertIn("Java Internship", [j.title for j in companies.SOURCES["datavid"].read(FakeBrowser(pages), lambda key: False)])

    def test_pages_complete_without_chrome_are_read_side_by_side(self):
        self.assertEqual({companies.SOURCES[n].via for n in companies.PLAIN}, {"http"})
        self.assertEqual(companies.SOURCES["bt"].via, "guest")  # its page is drawn by a script

    def test_sites_that_refuse_a_hidden_chrome_are_read_without_one(self):
        with mock.patch.object(companies, "get_text", return_value=LIST) as get:
            jobs = companies.SOURCES["yonder"].read(None, lambda key: True)
            companies.SOURCES["blankfactor"].read(None, lambda key: True)
        self.assertIn("Senior PHP Developer", [j.title for j in jobs])
        self.assertEqual((get.call_count, companies.SOURCES["yonder"].via, companies.SOURCES["zynk"].via), (2, "http", "guest"))

    def test_page_that_doesnt_open_is_an_error_not_zero_jobs(self):
        with self.assertRaises(RuntimeError):
            companies.SOURCES["datavid"].read(FakeBrowser({}), lambda key: False)

    def test_internship_already_on_a_page_is_shown_on_the_first_look(self):  # Zynk, Dec 2026
        look = lambda html: [j.title for j in companies.SOURCES["zynk"].read(FakeBrowser({"careers": html}), lambda key: False) if classify(j)]
        self.assertEqual(look("<p>Paid Internship (3 months)</p>"), ["Software internship page, check if it's open"])
        self.assertEqual(look("<p>I started here as an intern.</p>"), [])

    def test_watched_page_is_read_without_its_cookie_banner(self):
        html = ("<body class='cookies-on'><div class='cmplz-banner'><p>We use cookies</p><b>Accept</b></div><h1>Careers</h1><p class='sticky-box'>Mail us</p><p>Paid internship</p>"
                "<div id='cookie-wrap'>More about the internship</div></body>")
        text = companies.SOURCES["zynk"].read(FakeBrowser({"careers": html}), lambda key: False)[1].description
        self.assertEqual(text, "Careers\nMail us\nPaid internship\nMore about the internship")

    def test_watched_page_is_news_only_when_its_internship_text_changes(self):
        con = db.connect(":memory:")
        self.addCleanup(con.close)

        def scan(html):
            """Titles the website would show after this scan."""
            for job in companies.SOURCES["softech"].read(FakeBrowser({"": html}), lambda key: db.has_description(con, key)):
                db.upsert(con, job, "2026-12-23")
            return [j.title for j in map(db.job, db.each_open_row(con, "")) if classify(j)]
        first = "<h1>Software careers</h1><p>We love interns.</p><p>Scale-up stage</p>"
        self.assertEqual(scan(first), [])
        self.assertEqual(scan(first.replace("Scale-up stage", "Free coffee")), [])
        for _ in range(2):  # still there, once, on the next scan
            (title,) = scan(first + "<p>Internship 2027: apply now</p>")
            self.assertIn("internship page, new text on", title)


if __name__ == "__main__":
    unittest.main()
