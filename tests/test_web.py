"""The website: which jobs it shows, what it accepts, and that other websites can't use it."""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from jobscraper import classify, config, db, listing, web
from jobscraper.model import Job


OPEN = {"status": "", "eligible": "yes", "place": "Cluj-Napoca", "mode": "unknown", "time": "unknown", "areas": ["Backend"], "langs": [], "tech": [], "description": ""}
ANY = {"places": ["on-site", "hybrid", "remote", "anywhere"], "areas": [], "hours": "", "unpaid": False, "junior": False, "skills": [], "tabs": []}


def RULES(**answers):
    """The page's rules, without the page."""
    return f"let settings = {json.dumps({**ANY, **answers})};" + web.SCRIPTS["/rules.js"].read_text()


def node(code):
    return json.loads(subprocess.run(["node", "-e", f"{code};console.log(JSON.stringify(out))"], capture_output=True, text=True, check=True).stdout)


class Web(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(config, "DB_PATH", Path(tmp.name) / "jobs.db"), mock.patch.object(listing, "_open", (None, []))):
            p.start()
            self.addCleanup(p.stop)
        self.con = db.connect(str(config.DB_PATH))
        self.addCleanup(self.con.close)
        self.now = datetime.now().isoformat(timespec="seconds")

    def job(self, id, title="Java Intern", company="Acme", location="Cluj-Napoca", source="s", when=None, **kw):
        db.upsert(self.con, Job(source, id, "https://x.y/" + id, title, company, location, **kw), when or self.now)
        self.con.commit()

    def test_unpaid_on_its_page_moves_a_job_to_left_out(self):
        self.job("1"), self.job("2", title="Web Intern", company="B")
        db.record_link(self.con, "s:1", False, self.now, "Unpaid")
        db.record_link(self.con, "s:2", False, self.now, "$20 / hour")
        self.assertEqual({r["title"]: (r.get("left_out"), r["page_pay"]) for r in listing.all_rows(self.con)},
                         {"Java Intern": (classify.UNPAID, "Unpaid"), "Web Intern": (None, "$20 / hour")})

    def test_unpaid_only_when_open_to_you_and_junior_jobs_with_their_reason(self):
        remote = {"location": "Remote", "mode": "remote", "description": "This internship is unpaid."}
        self.job("1", company="A", region="US", **remote), self.job("2", company="B", region="Romania", **remote)
        self.job("3", title="Junior Java Developer", company="C"), self.job("4", title="Junior Accountant", company="D")
        self.assertEqual({r["company"]: r["left_out"] for r in listing.all_rows(self.con)}, {"B": classify.UNPAID, "C": classify.JUNIOR})

    def test_one_company_written_in_several_ways(self):
        for i, (title, company) in enumerate((("Java Intern", "Wurl, LLC"), ("Java Intern", "Wurl"), ("Java - Intern", "WURL Inc."), ("Java Intern", "Wurlitzer"),
                                              ("C++ Intern", "Wurl"), ("C# Intern", "Wurl"), ("Java Intern", "Group SA"), ("Java Intern", "Technologies SRL"))):
            self.job(str(i), title=title, company=company, source=f"s{i}")
        self.assertEqual(sorted(len(r["sources"]) for r in listing.all_rows(self.con)), [1, 1, 1, 1, 1, 3])

    def test_only_changed_jobs_are_sorted_again(self):
        self.job("1"), self.job("2", title="Finance Intern", location="Paris"), self.job("3", title="Web Intern", description="Unpaid.")

        def start(rules=listing.RULES):
            """What a freshly started website shows, and how many jobs it had to sort for it."""
            with mock.patch.object(listing, "_open", (None, [])), mock.patch.object(listing, "RULES", rules), mock.patch.object(listing, "sort_job", wraps=listing.sort_job) as sort:
                return listing.open_rows(self.con), sort.call_count
        first, n = start()
        self.assertEqual((len(first), n), (2, 3))
        self.assertEqual(start(), (first, 0))
        self.job("1", title="Java Trainee")
        rows, n = start()
        self.assertEqual(([r["title"] for r in rows], n), (["Java Trainee", "Web Intern"], 1))
        self.assertEqual(start(b"other rules"), (rows, 3))  # classify.py changed

    def test_same_job_on_two_sites_shows_once_with_the_useful_copy(self):
        self.job("1", location="Berlin", mode="remote")
        self.job("2", source="t", time="part-time")
        (row,) = listing.all_rows(self.con)
        self.assertEqual((row["place"], row["sources"], row["time"]), ("Cluj-Napoca", ["s", "t"], "part-time"))

    def test_application_stays_after_the_job_closes(self):
        self.job("1", when="2020-01-01")
        self.job("2", title="Accountant", when="2020-01-01")  # not CS, but the user applied
        self.assertEqual(listing.all_rows(self.con), [])
        for key in ("s:1", "s:2"):
            web.save(self.con, {"key": key, "status": "applied", "applied_on": "2026-12-01", "notes": "hi"})
        rows = listing.all_rows(self.con)
        self.assertEqual([(r["status"], r["notes"], r["closed"]) for r in rows], [("applied", "hi", True)] * 2)

    def test_status_covers_the_same_job_found_again_elsewhere(self):
        self.job("1")
        web.save(self.con, {"key": "s:1", "deleted": "2026-12-23T02:00:00"})
        self.job("9", source="t")
        self.assertEqual([(r["key"], r["deleted"]) for r in listing.all_rows(self.con)], [("s:1", "2026-12-23T02:00:00")])

    def test_deleting_keeps_everything_for_restoring(self):
        self.job("1")
        web.save(self.con, {"key": "s:1", "status": "applied", "applied_on": "2026-12-01", "notes": "hi"})
        mine = {"key": "s:1", "status": "applied", "applied_on": "2026-12-01", "notes": "hi"}
        for deleted in ("2026-12-23T02:00:00", ""):
            web.save(self.con, {**mine, "deleted": deleted})
            web.save(self.con, mine)  # a save that doesn't mention it leaves it where it is
            (row,) = listing.all_rows(self.con)
            self.assertEqual((row["deleted"], row["status"], row["notes"]), (deleted, "applied", "hi"))
        with self.assertRaises(ValueError):
            web.save(self.con, {**mine, "deleted": "yesterday"})

    def test_rewritten_texts_survive_scans_and_still_match_other_sites(self):
        self.job("1")
        web.save(self.con, {"key": "s:1", "status": "saved", "edits": {"title": "My title"}})
        self.job("1", title="Java Intern (new)")                          # the next scan brings the site's text again
        self.job("9", source="t", title="Java Intern (new)")              # and another site lists it too
        web.save(self.con, {"key": "s:1", "status": "applied"})           # a save without edits keeps them
        self.assertEqual([(r["key"], r["title"], r["edits"]) for r in listing.all_rows(self.con)],
                         [("s:1", "Java Intern (new)", {"title": "My title"})])
        for bad in ({"url": "x"}, {"title": 5}, ["title"]):
            with self.assertRaises(ValueError):
                web.save(self.con, {"key": "s:1", "status": "saved", "edits": bad})

    def test_last_contact_is_kept_by_saves_that_dont_mention_it(self):
        self.job("1")
        web.save(self.con, {"key": "s:1", "status": "applied", "applied_on": "2026-12-01", "contact_on": "2026-12-11"})
        web.save(self.con, {"key": "s:1", "status": "ghosted", "applied_on": "2026-12-01"})
        self.assertEqual([(r["status"], r["contact_on"]) for r in listing.all_rows(self.con)], [("ghosted", "2026-12-11")])
        with self.assertRaises(ValueError):
            web.save(self.con, {"key": "s:1", "status": "applied", "contact_on": "yesterday"})

    def test_two_applications_with_the_same_title_stay_separate(self):
        for i in "12":
            self.job(i)
            web.save(self.con, {"key": f"s:{i}", "status": "applied"})
        self.assertEqual(len(listing.all_rows(self.con)), 2)

    def test_add_by_hand(self):
        url = "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4503104701&x=1"
        web.add(self.con, {"title": "Intern", "company": "IBM", "url": url})
        self.assertEqual([r["key"] for r in listing.all_rows(self.con)], ["linkedin:4503104701"])
        for bad in ({"title": "Intern", "company": "IBM", "url": url}, {"title": "", "company": "x"},
                    {"title": "a", "company": "b", "url": "javascript:alert(1)"}):
            with self.assertRaises(ValueError):
                web.add(self.con, bad)

    def test_a_linkedin_job_is_closed_only_when_a_page_said_so(self):
        """No scan can tell: LinkedIn is off or only its newest jobs are read. The title alone may also leave the job out."""
        for i, title in enumerate(("Java Intern", "Software Engineer")):
            web.add(self.con, {"title": title, "company": "Acme", "url": f"https://www.linkedin.com/jobs/view/450310470{i}"})
        self.con.execute("UPDATE jobs SET last_seen = '2026-01-01T10:00:00'")
        self.con.commit()
        self.assertEqual([r["closed"] for r in listing.all_rows(self.con)], [False, False])
        db.record_link(self.con, "linkedin:4503104700", True, self.now)
        self.assertEqual({r["title"]: r["closed"] for r in listing.all_rows(self.con)}, {"Java Intern": True, "Software Engineer": False})

    def test_adding_a_deleted_job_brings_it_back(self):
        job = {"title": "Intern", "company": "IBM", "url": "https://www.linkedin.com/jobs/view/4503104701"}
        web.add(self.con, job)
        web.save(self.con, {"key": "linkedin:4503104701", "notes": "hi", "deleted": "2026-12-23T02:00:00"})
        web.add(self.con, job)
        self.assertEqual([(r["status"], r["notes"], r["deleted"]) for r in listing.all_rows(self.con)], [("saved", "hi", "")])

    def test_left_out_jobs_can_be_checked_but_never_hide_a_wanted_copy(self):
        self.job("1", title="Finance Intern")                                  # Cluj, called an internship: worth a look
        self.job("2", title="Finance Intern", company="B", location="Berlin")  # not here
        self.job("3", title="Intern Developer", company="C", location="Iasi")          # CS elsewhere in Romania
        self.job("4", title="Data Intern", company="IBM", location="Romania", mode="hybrid")
        self.job("5", title="Data Intern", company="IBM", source="t")
        rows = {r["key"]: r for r in listing.all_rows(self.con)}
        self.assertEqual(sorted(rows), ["s:1", "s:3", "t:5"])
        self.assertIn("CS", rows["s:1"]["left_out"])
        self.assertNotIn("left_out", rows["t:5"])

    def test_on_site_jobs_in_two_cities_stay_apart(self):
        for i, city in enumerate(("Bucharest", "Iasi")):
            self.job(str(i), title="Software Intern", company="Microsoft", location=city)
        self.assertEqual(len(listing.all_rows(self.con)), 2)

    def test_job_whose_page_is_closed_leaves_the_lists(self):
        self.job("1")
        self.job("2", company="B", location="Berlin", mode="remote")
        self.assertEqual(len(listing.all_rows(self.con)), 2)
        for key in ("s:1", "s:2"):
            db.record_link(self.con, key, True, self.now)
        self.assertEqual([(r["key"], r["left_out"]) for r in listing.all_rows(self.con)], [("s:1", listing.CLOSED), ("s:2", listing.CLOSED)])  # both can be checked
        web.save(self.con, {"key": "s:1", "status": "applied"})
        self.assertTrue(listing.all_rows(self.con)[0]["closed"])

    def test_a_job_whose_last_day_has_passed_is_left_out_with_that_reason(self):
        day = [(date.today() + timedelta(days=n)).isoformat() for n in (-1, 0)]
        self.job("1", company="A", description=f"Deadline: {day[0]}", posted="2026-01-01")
        self.job("2", company="B", description=f"Deadline: {day[1]}", posted="2026-01-01")  # today still counts
        self.job("3", company="C", deadline=day[0])
        self.job("4", company="A", source="t")  # the same job on another site, which doesn't say so: it stays
        self.assertEqual({r["key"]: r.get("left_out") for r in listing.all_rows(self.con)}, {"t:4": None, "s:2": None, "s:3": listing.PASSED})

    def test_an_application_stays_closed_when_its_copy_is_closed_too(self):
        self.job("1"), self.job("2", source="t")
        web.save(self.con, {"key": "s:1", "status": "applied"})
        for key, closed in (("s:1", False), ("t:2", True)):  # its own page is closed; then the copy's too
            db.record_link(self.con, key, True, self.now)
            self.assertEqual([r["closed"] for r in listing.all_rows(self.con)], [closed])

    def test_next_years_round_shows_although_you_deleted_this_one(self):
        self.job("1")
        web.save(self.con, {"key": "s:1", "deleted": "2026-01-10T02:00:00"})
        self.con.execute("UPDATE jobs SET first_seen = '2026-01-05T10:00:00'")
        self.job("2")
        self.job("3", source="t")
        self.assertEqual([(r["key"], r.get("deleted", "")) for r in listing.all_rows(self.con)], [("s:1", "2026-01-10T02:00:00"), ("s:2", "")])

    def test_missing_information_never_loses_a_job(self):
        self.job("1", location="")                                                              # neither where nor how
        self.job("2", title="Software Engineer", company="B", level="internship", description="This is unpaid.")  # only the site calls it one
        self.job("3", title="Web Intern", company="C", description="A longer text")
        self.job("4", title="Web Intern", company="C", source="t", deadline="2027-01-05")
        rows = {r["key"]: r for r in listing.all_rows(self.con)}
        self.assertEqual((rows["s:1"]["place"], rows["s:1"]["eligible"]), ("Not stated", "unclear"))
        self.assertNotIn("left_out", rows["s:1"])
        self.assertEqual(rows["s:2"]["left_out"], "it's unpaid")
        self.assertEqual(rows["s:3"]["deadline"], "2027-01-05")

    def test_page_and_server_use_the_same_reasons(self):
        html = web.PAGE.read_text() + "".join(script.read_text() for script in web.SCRIPTS.values())
        for reason in (classify.UNPAID, classify.FEE, classify.ELSEWHERE, listing.CLOSED, listing.PASSED):
            self.assertIn(json.dumps(reason), html)

    def test_added_job_says_whether_the_scan_had_it(self):
        db.record_run(self.con, "s", self.now, 3, True)
        self.job("1")
        self.job("2", title="Marketing Intern", company="Beta")
        self.job("3", title="Senior Developer", company="Gamma Romania")
        url = "https://www.linkedin.com/jobs/view/4503104701"
        later = datetime.now() + timedelta(minutes=1)  # added after the scan, not in the same second
        with mock.patch.object(web, "datetime", mock.Mock(now=lambda: later)):
            for title, company, link in (("Java Intern", "ACME", ""), ("Marketing Intern", "Beta", ""), ("Intern", "Gamma", ""),
                                         ("Intern", "Delta", url), ("Web Intern", "Delta", "")):
                web.add(self.con, {"title": title, "company": company, "url": link})
        notes = [r[0] for r in self.con.execute("SELECT scan_note FROM tracking ORDER BY rowid")]
        self.assertEqual(notes[0], web.HAD)
        for note, words in zip(notes[1:], ("left it out: it doesn't look like CS", "reads other jobs from Gamma",
                                           "no site we read lists Delta", "no site we read lists Delta")):
            self.assertIn(words, note)

    def test_http(self):
        self.job("1")
        server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        host = f"localhost:{web.PORT}"

        def call(method, path, body=None, **headers):
            c = HTTPConnection("127.0.0.1", server.server_port)
            c.request(method, path, body, {"Host": host, **headers})
            r = c.getresponse()
            data = r.read()
            c.close()
            return r.status, data
        good, js = json.dumps({"key": "s:1", "status": "saved"}), {"Content-Type": "application/json"}
        self.assertEqual(call("GET", "/")[0], 200)
        self.assertEqual(call("GET", "/api/jobs", Host="evil.example")[0], 403)
        self.assertEqual(call("POST", "/api/save", good, **{"Content-Type": "text/plain"})[0], 403)  # what other sites can send
        for bad in ("nope", "[]", '{"key":"s:404","status":"saved"}', '{"key":"s:1","status":"x"}', '{"key":"s:1","notes":5}'):
            self.assertEqual(call("POST", "/api/save", bad, **js)[0], 400, bad)
        self.assertEqual(call("POST", "/api/save", good, **js)[0], 200)
        self.assertEqual(json.loads(call("GET", "/api/jobs")[1])["jobs"][0]["status"], "saved")

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_pay(self):
        cases = {
            "Salary: 4000 EUR per month.": "4000 EUR per month",
            "The salary range is 134,000-164,000 RON + equity": "134,000-164,000 RON",
            "Learning budget of 500 EUR per year. Meal tickets worth 30 RON": "Not stated",
            "Learning budget of 500 EUR per year. Earn €900/month": "€900/month",
            "This internship is paid.": "Paid, amount not stated",
            "This is not a paid internship": "Not stated",
            "25 days of paid leave": "Not stated",
        }
        code = web.SCRIPTS["/rules.js"].read_text()
        code += f"console.log(JSON.stringify({json.dumps(list(cases))}.map(description => payOf({{description}}))))"
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
        self.assertEqual(dict(zip(cases, json.loads(out))), cases)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_best_match(self):
        good = {**OPEN, "tech": ["React", "SQL", "Java"], "description": "Student or graduate"}
        jobs = [good, {**good, "tech": ["React", "Java"]}, {**good, "eligible": "unclear"}, {**good, "langs": ["German"]},
                {**good, "status": "applied"}, {**good, "description": "Open to PhD students"}]
        code = RULES()
        code += 'settings.skills = ["Python", "React", "SQL"];'
        code += f"console.log(JSON.stringify({json.dumps(jobs)}.map(match)))"
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [["React", "SQL"], [], [], [], [], []])
        code += ";console.log(JSON.stringify([['★ Apply', ''], ['call them', ''], ['★ Apply', 'applied'], ['★ Apply', 'saved']].map(([notes, status]) => pick({..." + json.dumps(OPEN) + ", notes, status}))))"
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out.splitlines()[1]), [True, False, False, True])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_can_apply(self):
        cases = {
            "": True,
            "Currently enrolled in a Bachelor's degree program": True,
            "Based in Romania. Work with us in the US market": True,
            "Must be based in Germany, Poland or Romania": True,
            "Must be located in Europe, with offices in Spain": True,
            "You are enrolled at a German university": False,
            "For students currently enrolled in an engineering program in the United States": False,
            "Must reside in the US": False,
            "You have the right to work in the UK": False,
            "Final-year students only": True,
        }
        jobs = [{**OPEN, "description": d} for d in cases]
        others = [{**jobs[0], "ruled_out": True},  # the web app gets no texts: its export read them already
                  {**jobs[0], "eligible": "unclear"}, {**jobs[0], "eligible": "restricted"}, {**jobs[0], "langs": ["German"]}, {**jobs[0], "status": "applied"}]
        code = RULES()
        code += f"console.log(JSON.stringify({json.dumps(jobs + others)}.map(canApply)))"
        out = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(dict(zip(cases, out)), cases)
        self.assertEqual(out[len(cases):], [False] * 5)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_rules(self):
        cluj, remote = OPEN, {**OPEN, "place": "Anywhere", "mode": "remote"}
        unpaid, junior = ({**OPEN, "left_out": reason} for reason in (classify.UNPAID, classify.JUNIOR))
        cases = [
                ({}, cluj, ""), ({}, remote, ""), ({}, {**cluj, "langs": ["German"]}, "language"), ({}, unpaid, "unpaid"),
                ({"places": ["hybrid"]}, {**cluj, "mode": "on-site"}, "place"), ({"places": ["hybrid"]}, cluj, ""),  # mode not stated
                ({"places": ["hybrid"]}, remote, "place"), ({"places": ["anywhere"]}, {**cluj, "mode": "remote"}, ""),
                ({"places": ["anywhere"]}, cluj, "place"), ({"places": ["on-site"]}, {**remote, "place": "Craiova", "mode": "on-site", "many_cities": True}, ""),
                ({"places": ["hybrid"]}, {**cluj, "place": "Not stated"}, ""), ({}, {**cluj, "place": "Not stated", "mode": "hybrid"}, ""),
                ({"areas": ["Mobile"]}, cluj, "field"), ({"areas": ["Mobile", "Backend"]}, cluj, ""), ({"areas": ["Mobile"]}, {**cluj, "areas": ["Software (general)"]}, ""),
                ({"hours": "part-time"}, cluj, ""), ({"hours": "part-time"}, {**cluj, "time": "full/part-time"}, ""), ({"hours": "part-time"}, {**cluj, "time": "full-time"}, "hours"),
                ({"hours": "full-time"}, {**cluj, "time": "full/part-time"}, ""), ({"hours": "full-time"}, {**cluj, "time": "part-time"}, "hours"),
                ({"unpaid": True}, unpaid, ""), ({"unpaid": True}, {**unpaid, "areas": []}, "CS"), ({"unpaid": True}, {**unpaid, "place": "Bucharest", "mode": "on-site"}, "not in Cluj"),
                ({"unpaid": True}, {**cluj, "left_out": "it asks you to pay a fee"}, "fee"),
                ({}, junior, "junior"), ({"junior": True}, junior, ""), ({"junior": True, "hours": "part-time"}, {**junior, "time": "full-time"}, "hours")]
        out = node(RULES() + f"const out = {json.dumps([c[:2] for c in cases])}.map(([a, j]) => {{ settings = {{...{json.dumps(ANY)}, ...a}}; return [why(j), mine(j)]; }})")
        for (answers, job, reason), (why, mine) in zip(cases, out, strict=True):
            self.assertIn(reason, why, (answers, job))
            self.assertEqual((why == "", mine), (reason == "", reason == ""), (answers, job))

    def test_hidden_companies_and_fees_stay_away(self):
        self.job("1", company="ACME Center Ltd")
        self.job("2", company="Acmeology")
        self.job("3", company="Other", description="Unpaid. A training fee of 100 is payable by candidates.")
        db.record_link(self.con, "s:2", True, self.now)
        web.change_settings(self.con, {"hidden": ["acme"], "unpaid": True})
        self.assertEqual({r["key"]: r["left_out"] for r in listing.all_rows(self.con)}, {"s:2": listing.CLOSED, "s:3": "it asks you to pay a fee"})


if __name__ == "__main__":
    unittest.main()
