"""The readers, each against a hand-made sample with the site's markup (Dec 2026) and invented companies. No network."""
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from unittest import mock

from jobscraper import __main__ as cli
from jobscraper import db, fetch, listing
from jobscraper.model import Job
from jobscraper.sources import indeed, parse, remote_boards, ro_boards, testdevjobs, ubb


class FakeBrowser:
    """page: address -> HTML. sent_to: where every page ends up, e.g. a sign-in."""
    last_status = 200

    def __init__(self, page, sent_to=""):
        self.page, self.requests, self.sent_to = page, 0, sent_to

    def html(self, url, **_):
        self.requests += 1
        self.last_url = self.sent_to or url
        if self.requests > 300:
            raise AssertionError("the reader never stops asking for pages")
        return self.page(url)


def fields(jobs, *names):
    return sorted(tuple(getattr(j, n) for n in names) for j in jobs)


def days_ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


def seen(n):
    """The time of a scan n days ago, as the database keeps it."""
    return (datetime.now() - timedelta(days=n)).isoformat(timespec="seconds")


def opened(con):
    return [j for j in map(db.job, db.each_open_row(con, seen(30)))]


# ---------- eJobs ----------
EJOBS_CARD = """<li class="job-card-wrapper"><div class="job-card"><div class="job-card-content">
  <div class="job-card-content-top"><div class="job-card-content-top__date">27 Dec. 2026</div></div>
  <div class="job-card-content-middle">
    <h2 class="job-card-content-middle__title"><a href="/user/locuri-de-munca/java-intern/101"><span>Java Intern</span></a></h2>
    <h3 class="job-card-content-middle__info job-card-content-middle__info--darker"><a href="/company/acme/1">Acme</a></h3>
    <div class="job-card-content-middle__info">Cluj-Napoca <!-- --></div>
  </div></div></div></li>"""
# eJobs draws most cards only when you scroll to them; until then a card is just this
EJOBS_PLACEHOLDER = """<li class="job-card-wrapper"><div class="job-card-wrapper__temp">
  <a href="/user/locuri-de-munca/data-intern/102" tabindex="-1"><strong>Data Intern</strong></a><br/><strong>Globex</strong></div></li>"""


class Ejobs(unittest.TestCase):
    def read(self, page):
        with mock.patch.object(ro_boards, "get_text", lambda url, **_: page if isinstance(page, str) else page(url)):
            return ro_boards.ejobs(None, lambda key: True)  # True: don't open the job pages

    def test_stays_within_the_pages_ejobs_allows_programs(self):
        asked = []

        def page(url):
            asked.append(url)
            return EJOBS_CARD.replace("/101", f"/{len(asked)}")  # a new job on every page: the list never ends
        fetch.unread.pages = 0
        self.read(page)
        self.assertEqual(len(asked), 20)  # two searches of ten pages, see its robots.txt
        self.assertEqual(fetch.unread.pages, 2)  # there may be more: this scan mustn't close any job

    def test_reads_a_card_and_stops_when_the_site_repeats_its_last_page(self):
        jobs = self.read(EJOBS_CARD)  # every page number answers with the same card
        self.assertEqual(fields(jobs, "title", "company", "url", "location", "posted"),
                         [("Java Intern", "Acme", "https://www.ejobs.ro/user/locuri-de-munca/java-intern/101", "Cluj-Napoca", "2026-12-27")])

    def test_a_card_not_yet_drawn_keeps_its_company(self):
        jobs = self.read(EJOBS_PLACEHOLDER)
        self.assertEqual(fields(jobs, "title", "company"), [("Data Intern", "Globex")])


# ---------- BestJobs ----------
def bestjobs_card(slug, title, company='<span class="truncate text-sm font-semibold">Acme</span>',
                  place='<a href="/ro/locuri-de-munca-in-cluj-napoca">Cluj-Napoca</a><span>+2</span><span>·</span>', mode="Hibrid"):
    return (f'<div class="flex relative rounded-2xl"><a aria-label="{title}" href="/loc-de-munca/{slug}"><span>{title}</span></a>'
            f"<div><div>{company}</div><h2>{title}</h2><div>{place}<span>{mode}</span></div></div></div>")


class Bestjobs(unittest.TestCase):
    def test_reads_cards_and_one_without_company_or_place_loses_nothing(self):
        page = bestjobs_card("java-intern", "Java Intern") + bestjobs_card("qa-intern", "QA Intern", company="", place="", mode="La sediu")
        jobs = ro_boards.bestjobs(FakeBrowser(lambda url: page), None)  # the same cards on every page of every search
        self.assertEqual(fields(jobs, "title", "company", "location", "mode", "time", "posted"),
                         [("Java Intern", "Acme", "Cluj-Napoca", "hybrid", "", ""), ("QA Intern", "", "", "on-site", "", "")])
        self.assertIn("https://www.bestjobs.eu/loc-de-munca/java-intern", [j.url for j in jobs])

    def test_a_search_is_read_to_its_end_although_it_starts_with_known_jobs(self):
        a, b = bestjobs_card("a", "Java Intern"), bestjobs_card("b", "Data Intern")
        pages = {"/intern?page=1": a, "/internship?page=1": a, "/internship?page=2": b}

        def page(url):
            return next((html for end, html in pages.items() if url.endswith(end)), "")
        jobs = ro_boards.bestjobs(FakeBrowser(page), None)
        self.assertEqual(fields(jobs, "title"), [("Data Intern",), ("Java Intern",)])


# ---------- juniors.ro ----------
def juniors_card(jid, title, where, company="Acme"):
    company = f"<li><strong>Companie:</strong> {company}</li><li><strong>Sursa:</strong> {company}</li>" if company else ""
    return f"""<li class="job"><div class="job_header">
      <div class="job_header_title"><h3>{title}
          </h3><strong>
          {where}</strong></div>
      <div class="job_header_buttons"><a href="https://juniors.ro/jobs/{jid}/link">Detalii</a></div></div>
      <div class="job_content"><ul>{company}</ul><ul><li><strong>Tip ofertă:</strong> Internship</li></ul></div></li>"""


class Juniors(unittest.TestCase):
    def read(self, html):
        return ro_boards.juniors(FakeBrowser(lambda url: html), None)

    def test_reads_cards_once_and_one_without_company_or_place_loses_nothing(self):
        page = juniors_card(1, "Java Intern", "Cluj-Napoca | 1 săptămână în urmă") + juniors_card(2, "QA Intern", "| 2 zile în urmă", company="")
        jobs = self.read(page)  # the same two under each of the five job types
        self.assertEqual(fields(jobs, "title", "company", "url", "location", "posted"), [
            ("Java Intern", "Acme", "https://juniors.ro/jobs/1/link", "Cluj-Napoca", days_ago(7)),
            ("QA Intern", "", "https://juniors.ro/jobs/2/link", "", days_ago(2))])

    def test_reads_the_date_when_romanian_adds_de(self):
        (job,) = self.read(juniors_card(1, "Java Intern", "Cluj-Napoca | 45 de minute în urmă"))
        self.assertEqual(job.posted, days_ago(0))

    def test_the_logged_out_preview_does_not_make_older_jobs_vanish(self):
        def preview(url):  # six jobs of each type and an invitation to sign up
            code = url.split("tip-job:")[1][:3]
            return "<p>Creează cont gratuit</p>" + "".join(juniors_card(f"{code}{i}", f"Intern {code} {i}", "Cluj-Napoca |") for i in range(6))
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        db.upsert(con, Job("juniors", "1", "https://juniors.ro/jobs/1/link", "Java Intern", "Beta", "Cluj-Napoca"), seen(3))
        db.record_run(con, "juniors", seen(3), 40, True)  # signed in, the last scan read 40
        with mock.patch.object(listing, "_open", (None, [])), mock.patch("builtins.print"):
            for day in (2, 1):
                cli.scan(con, FakeBrowser(preview), "juniors", seen(day))
            self.assertIn("juniors:1", [row["key"] for row in listing.all_rows(con)])


# ---------- testdevjobs ----------
TESTDEVJOBS = """
<div class="job-tile-wrapper"><article class="media">
  <div class="media-left"><a href="/job/acme-qa-intern-1/">A</a></div><div class="media-content"><p class="comptitle">Acme</p></div>
  <div class="media-right"><span class="job-listing__meta">December 28, 2026</span></div></article>
  <a href="/job/acme-qa-intern-1/"><p class="jobtitle">QA Intern</p></a>
  <div class="tags"><span class="tag">📍<!-- --><span> London <span>,</span></span><span> United Kingdom <!-- --></span></span>
    <span class="tag"><span>🌐 On-Site</span></span><span class="tag">⏰ <span>Full Time</span></span></div></div>
<div class="job-tile-wrapper"><a href="/job/test-intern-2/"><p class="jobtitle">Test Intern</p></a></div>"""


class Testdevjobs(unittest.TestCase):
    def test_reads_cards_and_stops_after_the_last_page(self):
        def page(url, **_):
            return TESTDEVJOBS if url.endswith("/software-testing-jobs/") else None  # there is no page 2
        with mock.patch.object(testdevjobs, "get_text", page):
            jobs = testdevjobs.fetch(None, None)
        self.assertEqual(fields(jobs, "title", "company", "location", "mode", "time", "posted"), [
            ("QA Intern", "Acme", "London, United Kingdom", "on-site", "full-time", "2026-12-28"),
            ("Test Intern", "", "", "", "", "")])
        self.assertIn("https://testdevjobs.com/job/acme-qa-intern-1/", [j.url for j in jobs])


class LongLists(unittest.TestCase):
    def test_a_list_longer_than_we_read_never_closes_jobs(self):
        """Every page brings a new job, so the reader stops before the end."""
        item = "<rss><channel><item><title>Intern</title><link>https://x.y/{}/</link><description>d</description></item></channel></rss>"
        for reader, card in ((ro_boards.hipo, '<div class="g-4"><a class="job-title" href="/locuri_de_munca/{}/x"><h5>Intern</h5></a></div>'),
                             (ro_boards.bestjobs, '<div class="rounded-2xl"><a href="/loc-de-munca/{}">Intern</a></div>'),
                             (ro_boards.juniors, '<div class="job"><div class="job_header_title"><h3>Intern</h3></div><a href="/jobs/{}/link">x</a></div>'),
                             (testdevjobs.fetch, '<div class="job-tile-wrapper"><a href="/job/{}/"></a></div>'), (ubb.fetch, item)):
            browser = FakeBrowser(lambda url: card.format(browser.requests))
            fetch.unread.pages = 0
            with mock.patch.multiple(ro_boards, get_text=browser.html), mock.patch.multiple(testdevjobs, get_text=browser.html), mock.patch.multiple(ubb, get_text=browser.html):
                self.assertTrue(reader(browser, lambda key: True))
            self.assertGreater(fetch.unread.pages, 0, reader)


# ---------- Indeed ----------
def indeed_card(jk, title, company="Acme", place="Cluj-Napoca"):
    company = f'<span data-testid="company-name">{company}</span>' if company else ""
    place = f'<div data-testid="text-location">{place}</div>' if place else ""
    # the start of the description sits beside the card's box, not inside it
    return f"""<li><div class="cardOutline"><div class="slider_item"><div class="job_seen_beacon"><table><tr><td class="resultContent">
      <h3 class="jobTitle"><a data-jk="{jk}" href="/rc/clk?jk={jk}"><span title="{title}">{title}</span></a></h3>
      <div>{company}{place}</div></td></tr></table></div></div>
      <div class="slider_sub_item"><div data-testid="belowJobSnippet"><ul><li>You will write Java.</li></ul></div></div></div></li>"""


def indeed_data(*posted):
    """(job id, days ago)... The date isn't on the card: the page carries it in a script."""
    results = []
    for jk, days in posted:
        then = datetime.combine(date.today() - timedelta(days=days), time(12), timezone.utc)
        results.append({"jobkey": jk, "pubDate": int(then.timestamp() * 1000), "formattedRelativeTime": f"acum {days} zile",
                        "snippet": '<ul style="margin:0">\n <li>You will write C++ &amp; Java.</li>\n</ul>'})
    data = {"metaData": {"mosaicProviderJobCardsModel": {"results": results}}}
    return f'<script>window.mosaic.providerData["mosaic-provider-jobcards"]={json.dumps(data)};</script>'


class Indeed(unittest.TestCase):
    def read(self, html):
        return list(indeed.fetch(FakeBrowser(lambda url: html), None))

    def test_reads_cards_once_and_one_without_company_or_place_loses_nothing(self):
        jobs = self.read(indeed_card("a1", "Java Intern") + indeed_card("b2", "QA Intern", company="", place=""))
        self.assertEqual(fields(jobs, "title", "company", "url", "location"), [
            ("Java Intern", "Acme", "https://ro.indeed.com/viewjob?jk=a1", "Cluj-Napoca"),
            ("QA Intern", "", "https://ro.indeed.com/viewjob?jk=b2", "")])

    def test_reads_the_description_on_the_list_page(self):
        (job,) = self.read(indeed_card("a1", "Java Intern"))
        self.assertIn("You will write Java.", job.description)

    def test_reads_the_description_before_the_cards_show_it(self):  # 44 jobs on 29 December 2026: dates, but no text
        (job,) = self.read(indeed_card("a1", "Java Intern").replace("belowJobSnippet", "") + indeed_data(("a1", 5)))
        self.assertEqual(job.description, "• You will write C++ & Java.")

    def test_reads_the_posting_date(self):
        (job,) = self.read(indeed_card("a1", "Java Intern") + indeed_data(("a1", 5)))
        self.assertEqual(job.posted, days_ago(5))

    def test_a_second_search_only_after_a_page_of_mostly_new_jobs(self):
        for new, opened in ((8, 1), (7, 0)):
            found = [Job("indeed", str(i), "u", "Java Intern", posted=days_ago(0 if i < new else 9)) for i in range(15)]
            browser = FakeBrowser(lambda url: indeed_card("z9", "Data Intern"))
            self.assertEqual((len(indeed.more(browser, found)), browser.requests), (opened, opened))

    def test_a_refused_page_or_a_sign_in_shows_a_warning(self):
        def refused(url):
            fetch.unread.pages += 1  # what Browser.html does when nobody ticks the box
        for browser in (FakeBrowser(refused), FakeBrowser(lambda url: "<h1>Sign in</h1>", sent_to="https://secure.indeed.com/auth")):
            con = db.connect(":memory:")
            self.addCleanup(con.close)
            with mock.patch("builtins.print"):
                self.assertIn("indeed: 1 pages couldn't be read", cli.scan(con, browser, "indeed", seen(0)))


class OnlyTheLastWeek(unittest.TestCase):
    def test_a_job_too_old_for_the_list_stays_open(self):
        for name in ("jobicy", "arbeitnow", "remoteok"):
            with tempfile.TemporaryDirectory() as tmp:
                con = db.connect(f"{tmp}/jobs.db")
                db.upsert(con, Job(name, "old", "u", "Java Intern", "Acme", mode="remote"), seen(9))
                for n in (9, 2, 1):  # an older version called these scans complete
                    db.record_run(con, name, seen(n), 1, True)
                con.close()
                con = db.connect(f"{tmp}/jobs.db")
                self.assertEqual([j.id for j in opened(con)], ["old"])  # at once, not after the next scan
                source = replace(cli.SOURCES[name], read=lambda *_: [Job(name, "new", "u", "QA Intern", "Acme", mode="remote")])
                for n in (0.2, 0.1, 0):
                    with mock.patch.dict(cli.SOURCES, {name: source}), mock.patch("builtins.print"):
                        self.assertEqual(cli.scan(con, None, name, seen(n)), "")
                self.assertEqual(sorted(j.id for j in opened(con)), ["new", "old"])
                con.close()


class Letters(unittest.TestCase):
    def test_remoteok_letters_are_mended(self):
        broken = "our mission hasn’t changed — café\xa0£5".encode().decode("latin-1")
        with mock.patch.object(remote_boards, "get_json", return_value=[{"id": 1, "url": "u", "position": broken, "description": broken},
                                                                        {"id": 2, "url": "u", "position": "café"}]):
            jobs = remote_boards.remoteok(None, None)
        self.assertEqual([jobs[0].title, jobs[0].description, jobs[1].title], ["our mission hasn’t changed — café\xa0£5", "our mission hasn’t changed — café £5", "café"])

    def test_html_written_as_text_is_still_html(self):
        self.assertEqual(parse.plain("&lt;p&gt;You know C++ &amp;amp; Java&lt;/p&gt;&lt;li&gt;x &amp;lt; y&lt;/li&gt;"), "You know C++ & Java\n\n• x < y")
        self.assertEqual(parse.plain("<p>if a &lt; b</p>"), "if a < b")


# ---------- The five JSON boards ----------
# name -> the address's answer for a list of postings
ANSWERS = {
    "remotive": lambda jobs: {"jobs": jobs},
    "remoteok": lambda jobs: [{"legal": "Terms"}, *jobs],
    "jobicy": lambda jobs: {"jobs": jobs},
    "arbeitnow": lambda jobs: {"data": jobs},
    "himalayas": lambda jobs: {"jobs": jobs},
}
# name -> (a posting with everything, a posting with the least, what the first one states: company, region, hours, posted)
POSTINGS = {
    "remotive": ({"id": 1, "url": "https://x.y/1", "title": "Java Intern", "company_name": "Acme", "job_type": "full_time",
                  "publication_date": "2026-12-17T08:53:56", "candidate_required_location": "Romania"},
                 {"id": 2, "url": "https://x.y/2", "title": "QA Intern"},
                 ("Acme", "Romania", "full-time", "2026-12-17")),
    "remoteok": ({"id": "1", "url": "https://x.y/1", "position": "Java Intern", "company": "Acme",
                  "date": "2026-12-27T00:00:09+00:00", "location": "Romania"},
                 {"id": "2", "url": "https://x.y/2", "position": "QA Intern"},
                 ("Acme", "Romania", "", "2026-12-27")),
    "jobicy": ({"id": 1, "url": "https://x.y/1", "jobTitle": "Java Intern", "companyName": "Acme", "jobType": ["Part-Time"],
                "pubDate": "2026-12-28T08:52:31+00:00", "jobGeo": "Europe"},
               {"id": 2, "url": "https://x.y/2", "jobTitle": "QA Intern"},
               ("Acme", "Europe", "part-time", "2026-12-28")),
    "arbeitnow": ({"slug": "1", "url": "https://x.y/1", "title": "Java Intern", "company_name": "Acme", "location": "Bonn",
                   "remote": True, "job_types": ["Full Time"], "created_at": 1798459200},
                  {"slug": "2", "url": "https://x.y/2", "title": "QA Intern", "remote": True},
                  ("Acme", "Bonn", "full-time", "2026-12-28")),
    "himalayas": ({"guid": "https://x.y/1", "applicationLink": "https://x.y/1", "title": "Java Intern", "companyName": "Acme",
                   "employmentType": "Intern", "locationRestrictions": ["Romania"], "pubDate": 1796558400},
                  {"guid": "https://x.y/2", "title": "QA Intern", "locationRestrictions": []},
                  ("Acme", "Romania", "", "2026-12-06")),
}


def remote_job(number, **more):
    return {"slug": number, "url": f"https://x.y/{number}", "title": f"Java Intern {number}", "remote": True, **more}


class RemoteBoards(unittest.TestCase):
    def read(self, name, get_json):
        with mock.patch.object(remote_boards, "get_json", get_json):
            return getattr(remote_boards, name)(None, None)

    def test_each_board_returns_what_it_states_once_and_leaves_the_rest_empty(self):
        for name, (full, bare, (company, region, hours, posted)) in POSTINGS.items():
            with self.subTest(name):
                def api(url, params=None, **_):  # every search finds the same two; arbeitnow has one page
                    return ANSWERS[name]([] if params and name == "arbeitnow" and params["page"] > 1 else [full, bare])
                jobs = self.read(name, api)
                self.assertEqual(fields(jobs, "title", "url", "company", "time", "posted", "mode"), [
                    ("Java Intern", "https://x.y/1", company, hours, posted, "remote"),
                    ("QA Intern", "https://x.y/2", "", "", "", "remote")])
                self.assertEqual([j.region for j in jobs if j.title == "Java Intern"], [region])

    def test_arbeitnow_never_returns_a_job_twice(self):
        pages = {1: [remote_job("a")], 2: [remote_job("a"), remote_job("b")]}
        jobs = self.read("arbeitnow", lambda url, params, **_: {"data": pages.get(params["page"], [])})
        self.assertEqual(len(jobs), 2)

    def test_jobicy_reads_past_the_first_hundred(self):
        def api(url, params=None, **_):
            if "abc" in url or "abc" in (params or {}).values():
                return {"jobs": [{"id": 2, "url": "https://x.y/2", "jobTitle": "QA Intern"}], "hasMore": False}
            return {"jobs": [{"id": 1, "url": "https://x.y/1", "jobTitle": "Java Intern"}], "hasMore": True, "nextCursor": "abc"}
        self.assertEqual(fields(self.read("jobicy", api), "title"), [("Java Intern",), ("QA Intern",)])

    def test_arbeitnow_job_beyond_the_tenth_page_does_not_vanish(self):
        def api(url, params, **_):  # twelve pages of ten jobs
            page = params["page"]
            return {"data": [remote_job(f"{page}-{i}", location="Romania") for i in range(10)] if page <= 12 else []}
        con = db.connect(":memory:")
        self.addCleanup(con.close)
        db.upsert(con, Job("arbeitnow", "12-0", "https://x.y/12-0", "Java Intern 12-0", location="Romania", mode="remote"), seen(3))
        db.record_run(con, "arbeitnow", seen(3), 100, True)  # read when it was still near the top
        with mock.patch.object(remote_boards, "get_json", api), mock.patch.object(listing, "_open", (None, [])), mock.patch("builtins.print"):
            for day in (2, 1):
                cli.scan(con, None, "arbeitnow", seen(day))
            self.assertIn("arbeitnow:12-0", [row["key"] for row in listing.all_rows(con)])


if __name__ == "__main__":
    unittest.main()
