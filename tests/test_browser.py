"""The website in a real Chrome (headless), on a temporary database. Skipped when Chrome is missing."""
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from playwright.sync_api import Error, expect, sync_playwright

from jobscraper import config, db, listing, schedule, settings, web
from jobscraper.model import Job

chrome = None


def setUpModule():
    global chrome
    playwright = sync_playwright().start()
    unittest.addModuleCleanup(playwright.stop)
    try:
        chrome = playwright.chromium.launch(channel="chrome", headless=True)
    except Error as e:
        raise unittest.SkipTest(f"no Chrome: {str(e).splitlines()[0]}")
    unittest.addModuleCleanup(chrome.close)


class Site(unittest.TestCase):
    """A website of our own for each test: its own database, port and browser, and no systemd."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)  # 0 = any free port
        port = server.server_port
        for p in (mock.patch.object(config, "DB_PATH", Path(tmp.name) / "jobs.db"), mock.patch.object(listing, "_open", (None, [])),
                  mock.patch.object(web, "PORT", port), mock.patch.object(web, "HOSTS", {f"127.0.0.1:{port}"}),
                  mock.patch.object(schedule, "UNITS", Path(tmp.name) / "systemd"), mock.patch.object(schedule, "_systemctl")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.con = db.connect(str(config.DB_PATH))
        self.addCleanup(self.con.close)
        context = chrome.new_context(reduced_motion="reduce")
        self.addCleanup(context.close)
        context.set_default_timeout(5000)
        self.page = context.new_page()
        self.url = f"http://127.0.0.1:{port}/"

    def job(self, title, posted="", mode="on-site"):
        now = datetime.now().isoformat(timespec="seconds")
        db.upsert(self.con, Job("s", title, "https://x.y/1", title, "Acme", "Cluj-Napoca", mode, posted=posted), now)
        self.con.commit()

    def answered(self, *tabs):
        """The first visit's questions are already answered."""
        settings.store(self.con, {"places": settings.CHOICES["places"], "tabs": list(tabs)})

    def tab(self, name):
        return self.page.locator("header nav button", has_text=name)

    def filter(self, label):
        return self.page.locator(f"#filters select[aria-label='{label}']")

    def own(self, name):
        """One of the user's own filters, under the sentence."""
        return self.page.locator("#own button", has_text=name)

    def open(self, tab="", page=None, again=False):
        """Opens the website, or loads it again, and waits for the jobs: on a slow computer they come after the page."""
        page = page or self.page
        page.reload() if again else page.goto(self.url + tab)
        expect(page.locator("#scan")).to_be_attached()  # "Last scan", drawn with the jobs

    def open_for_me(self):
        self.open()
        self.tab("For me").click()
        self.page.click("#more")  # show every filter


class Settings(Site):
    def test_first_visit_asks_and_every_answer_survives_a_reload(self):
        page = self.page
        self.open()
        form = page.locator("#setup")
        expect(form).to_be_visible()

        form.locator("input[value=on-site]").uncheck()
        expect(form).to_contain_text("Everything stays on your computer.")
        expect(form.locator("input[value=Backend]")).to_be_hidden()  # only three questions at first
        form.locator("summary").click()
        form.locator("input[value=Backend]").check()
        form.locator("input[value=German]").check()
        form.locator("select[name=hours]").select_option("part-time")
        form.locator("input[name=unpaid]").check()
        form.locator("input[name=junior]").check()
        form.locator("input[value=Python]").check()
        form.locator("textarea[name=hidden]").fill("globex")
        form.get_by_label("Scan every day").check()
        form.locator("input[name=scan_at]").fill("07:30")
        form.locator("select[name=quick]").select_option("4")
        form.get_by_role("button", name="Save").click()
        expect(page.locator("#toast")).to_contain_text("Settings saved")

        self.open(again=True)
        expect(self.tab("For me")).to_be_visible()
        expect(form).to_be_hidden()  # it doesn't ask again
        page.click("#gear")
        expect(form.locator("input[value=Backend]")).to_be_visible()

        def ticked(name):
            return form.locator(f"input[name={name}]:checked").evaluate_all("boxes => boxes.map(b => b.value)")
        self.assertEqual(ticked("places"), ["hybrid", "remote", "anywhere"])
        self.assertEqual([ticked(n) for n in ("areas", "langs", "skills")], [["Backend"], ["German"], ["Python"]])
        expect(form.locator("select[name=hours]")).to_have_value("part-time")
        expect(form.locator("input[name=unpaid]")).to_be_checked()
        expect(form.locator("input[name=junior]")).to_be_checked()
        expect(form.locator("textarea[name=hidden]")).to_have_value("globex")
        expect(form.get_by_label("Scan every day")).to_be_checked()
        expect(form.locator("input[name=scan_at]")).to_have_value("07:30")
        expect(form.locator("select[name=quick]")).to_have_value("4")

    def test_settings_pressed_before_the_jobs_are_here_open_with_them(self):
        page, held = self.page, []
        self.answered()
        page.route("**/api/jobs", held.append)
        page.goto(self.url)
        page.click("#gear")
        page.wait_for_timeout(100)
        held[0].fallback()
        expect(page.locator("#setup h1")).to_have_text("Settings")


class Motion(Site):
    def test_animations_can_be_turned_off(self):
        self.job("Java Intern")
        self.answered()
        page = chrome.new_page(reduced_motion="no-preference")
        self.addCleanup(page.close)
        self.open(page=page)
        moves = "() => { go(1); go(2); return $('#list').getAnimations().length }"
        expect(page.locator(".job")).to_have_count(1)
        self.assertGreater(page.evaluate(moves), 0)
        page.keyboard.press(",")
        page.get_by_label("Show animations").uncheck()
        page.click("#setup button:text('Save')")
        expect(page.locator("#toast")).to_be_visible()
        self.assertEqual(page.evaluate(moves), 0)

    def test_lists_are_drawn_once_before_they_slide_in(self):
        """Without it the browser draws all the text again in every frame: 330 ms of work for four slides instead of 19."""
        self.job("Java Intern")
        self.answered()
        page = chrome.new_page(reduced_motion="no-preference")
        self.addCleanup(page.close)
        self.open(page=page)
        ready = "() => [$('#list'), $('main')].map(box => box.style.willChange)"
        page.evaluate("() => go(2)")
        page.wait_for_timeout(200)
        page.evaluate("() => go(1)")  # the next one starts before the first is over
        page.wait_for_timeout(200)
        self.assertEqual(page.evaluate(ready), ["transform, filter, opacity"] * 2)
        page.wait_for_function("() => !$('#list').getAnimations().length")
        page.wait_for_timeout(50)
        self.assertEqual(page.evaluate(ready), ["", ""])  # kept on, it would only take memory
        page.evaluate("() => { go(2); openSetup(); }")  # cut short
        page.wait_for_timeout(50)
        self.assertEqual(page.evaluate(ready), ["", ""])


class Keys(Site):
    def test_arrows_move_s_saves_a_applies_d_deletes_u_takes_back(self):
        for title, posted in (("Java Intern A", "2026-12-03"), ("Java Intern B", "2026-12-02"), ("Java Intern C", "2026-12-01")):
            self.job(title, posted)
        self.answered()
        page = self.page
        self.open()
        self.tab("For me").click()
        selected = page.locator("#list [aria-selected=true] b")

        def press(key):  # a key that changes a job: wait until the server has it
            with page.expect_response("**/api/save"):
                page.keyboard.press(key)

        def stored():
            return {r["title"]: "deleted" if r["deleted"] else r["status"] for r in db.tracked_rows(self.con)}

        expect(selected).to_have_text("Java Intern A")
        page.keyboard.press("ArrowDown")
        expect(selected).to_have_text("Java Intern B")
        page.keyboard.press("ArrowUp")
        expect(selected).to_have_text("Java Intern A")
        page.keyboard.press("ArrowRight")
        expect(page.locator("nav [aria-current]")).to_contain_text("Everything")
        page.keyboard.press("ArrowLeft")
        expect(page.locator("nav [aria-current]")).to_contain_text("For me")

        press("s")
        self.assertEqual(stored(), {"Java Intern A": "saved"})
        press("u")
        self.assertEqual(stored(), {})
        press("s")
        expect(selected).to_have_text("Java Intern B")  # on to the next one
        press("a")
        press("d")
        self.assertEqual(stored(), {"Java Intern A": "saved", "Java Intern B": "applied", "Java Intern C": "deleted"})
        press("u")
        self.assertEqual(stored(), {"Java Intern A": "saved", "Java Intern B": "applied"})
        expect(selected).to_have_text("Java Intern C")


    def test_half_screen_enter_opens_a_job_and_escape_goes_back(self):
        self.job("Java Intern A", "2026-12-03")
        self.answered()
        page = self.page
        page.set_viewport_size({"width": 800, "height": 800})
        self.open()
        self.tab("For me").click()
        page.keyboard.press("Enter")
        expect(page.locator("main h1")).to_be_visible()
        expect(page.locator("main")).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.locator("main h1")).to_be_hidden()
        expect(page.locator("#list")).to_be_focused()


class Rows(Site):
    def test_a_row_says_why_it_fits_and_a_company_page_is_named_after_the_company(self):
        now = datetime.now().isoformat(timespec="seconds")
        for id, title, company, text in (("1", "Web Intern", "Acme", "Paid."), ("2", "Backend Intern", "Globex", "You know Java and Python."),
                                         ("3", "Software internship page, check if it's open", "Initech", "Our internships.")):
            db.upsert(self.con, Job("s", id, f"https://x.y/{id}", title, company, "Cluj-Napoca", "on-site", description=text), now)
        self.answered()
        settings.store(self.con, {"skills": ["Java", "Python"]})
        self.open()
        self.tab("For me").click()
        self.page.keyboard.press("m")
        expect(self.page.locator("#list h2")).to_have_text(["Uses your skills1", "Hours not stated1", "Pages to check1"])
        expect(self.page.locator("#list .job b")).to_have_text(["Backend Intern", "Web Intern", "Initech"])
        expect(self.page.locator("#list .fits")).to_have_text(["Asks for Java and Python"])
        self.page.locator("#list .job", has_text="Initech").click()
        expect(self.page.locator("#company")).to_have_text("Internship page, check if it's open")


class Texts(Site):
    def test_a_text_comes_when_its_job_is_opened(self):
        now = datetime.now().isoformat(timespec="seconds")
        db.upsert(self.con, Job("s", "a&b", "https://x.y/1", "Java Intern", "Acme", "Paris", "remote", region="France", description="Pays 900 EUR per month."), now)
        self.con.commit()
        self.answered()
        self.open("#3")
        expect(self.page.locator("#text")).to_have_text("Pays 900 EUR per month.")
        expect(self.page.locator("main dl")).to_contain_text("900 EUR per month")
        self.assertIsNone(self.page.evaluate("async () => (await (await fetch('/api/jobs')).json()).jobs[0].description ?? null"))
        self.assertEqual(self.page.evaluate("async () => (await fetch('/api/text?key=nothing')).status"), 404)


class LongList(Site):
    def test_rows_come_as_you_scroll_or_walk_down(self):
        now = datetime.now().isoformat(timespec="seconds")
        for n in range(300):
            db.upsert(self.con, Job("s", str(n), f"https://x.y/{n}", "Java Intern", f"Acme {n:03}", "Cluj-Napoca", posted=now[:10]), now)
        self.answered()
        page, rows = self.page, self.page.locator("#list .job")
        self.open("#2")
        expect(page.locator("#count")).to_have_text("300 for me")
        self.assertLess(rows.count(), 60)
        for _ in range(70):
            page.keyboard.press("ArrowDown")
        expect(page.locator("#list [aria-selected=true]")).to_be_in_viewport()
        self.assertEqual(page.evaluate("shown.indexOf(current)"), 70)
        for _ in range(12):
            page.evaluate("$('#list').scrollTop = 1e6")
            page.wait_for_timeout(50)
        expect(rows).to_have_count(300)
        self.assertEqual(page.evaluate("[...document.querySelectorAll('#list .job')].every((row, i) => row === shown[i].row)"), True)
        page.set_viewport_size({"width": 1280, "height": 4000})
        page.keyboard.press("1")
        page.keyboard.press("3")
        self.assertGreater(page.evaluate("$('#list').scrollHeight - $('#list').clientHeight"), 0)  # something to scroll, even here
        page.set_viewport_size({"width": 1280, "height": 720})
        page.keyboard.press("2")  # back where you were
        expect(page.locator("#list [aria-selected=true]")).to_be_in_viewport()


class ForMe(Site):
    def test_only_sure_jobs_count_and_the_rest_is_one_key_away(self):
        now = datetime.now().isoformat(timespec="seconds")
        for id, title, posted, kw in (("1", "Java Intern", now[:10], {}), ("2", "Old Java Intern", "2020-01-01", {}), ("3", "Web Intern", now[:10], {"mode": "remote", "location": "Remote"})):
            db.upsert(self.con, Job("s", id, f"https://x.y/{id}", title, f"Acme {id}", **{"location": "Cluj-Napoca", **kw}, posted=posted), now)
        self.answered()
        page, rows = self.page, self.page.locator("#list .job b")
        self.open()
        expect(page.locator("#count")).to_have_text("1 for me")
        expect(rows).to_have_text(["Java Intern"])
        expect(page.locator("#rest")).to_contain_text("2 more to check first")
        page.keyboard.press("m")
        expect(rows).to_have_text(["Java Intern", "Web Intern", "Old Java Intern"])
        expect(page.locator("#list [aria-selected=true] b")).to_have_text("Web Intern")
        expect(page.locator("#count")).to_have_text("1 for me")
        page.keyboard.press("m")
        expect(rows).to_have_text(["Java Intern"])


class Alike(Site):
    def test_nearly_the_same_jobs_of_a_company_share_a_row(self):
        now = datetime.now().isoformat(timespec="seconds")
        for id, title, company in (("1", "Web Developer Intern / Trainee", "Acme"), ("2", "Full Stack Web Development Intern", "Acme"), ("3", "Web Developer Intern", "Globex"),
                                   ("4", "Data Engineering Intern (Python)", "Acme"), ("5", "Security Intern", "Acme"), ("6", "Security Testing Intern", "Acme")):
            db.upsert(self.con, Job("s", id, f"https://x.y/{id}", title, company, "Cluj-Napoca", posted=f"{now[:8]}01"), now)
        self.answered()
        page, rows = self.page, self.page.locator("#list .job b")
        self.open("#2")
        expect(page.locator("#count")).to_have_text("6 for me")
        expect(rows).to_have_count(5)  # one word in common isn't enough: Security, Security Testing
        like = page.locator("#list .like")
        expect(like).to_contain_text("and 1 more like it")
        like.click()
        expect(rows).to_have_count(6)
        page.keyboard.press("ArrowDown")  # on the other one, X folds them too
        page.keyboard.press("x")
        expect(rows).to_have_count(5)
        page.keyboard.press("d")
        expect(rows).to_have_count(5)  # the other one takes its place
        expect(page.locator("#count")).to_have_text("5 for me")


class ScanNow(Site):
    CODE = ("import sys,time\nfrom datetime import datetime\nfrom jobscraper import db\nfrom jobscraper.model import Job\n"
            "con = db.connect(sys.argv[1]); now = datetime.now().isoformat(timespec='seconds')\ntime.sleep(1)\n"
            "db.upsert(con, Job('s', '1', 'https://x.y/1', 'Java Intern', 'Acme', 'Cluj-Napoca'), now); db.record_run(con, 's', now, 1, True)\n")

    def scan(self, code=""):
        """The website, with a stand-in for the scan: it writes to this test's database, and nobody's real scan is looked at."""
        for p in (mock.patch.object(config, "ROOT", config.DB_PATH.parent), mock.patch.object(web, "_scan", (None, "")),
                  mock.patch.object(web, "SCAN", ["env", f"PYTHONPATH={Path(web.__file__).parent.parent}", sys.executable, "-c", self.CODE + code, str(config.DB_PATH)])):
            p.start()
            self.addCleanup(p.stop)
        self.answered()
        self.open()

    def ended(self):
        web._scan[0].wait(10)
        self.page.evaluate("watchScan()")  # now, not at the next look

    def test_the_button_scans_and_shows_what_was_found(self):
        self.scan()
        page = self.page
        page.locator("#first button").click()
        expect(page.locator("#first")).to_contain_text("Scanning")
        self.assertEqual(page.evaluate("async () => (await fetch('/api/scan', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'})).status"), 400)
        page.route("**/api/scan", lambda r: r.abort())  # the website is being restarted
        page.evaluate("watchScan()")
        page.unroute("**/api/scan")
        expect(page.locator("#toast")).to_be_hidden()  # no answer isn't the end of the scan
        self.ended()
        expect(page.locator("#toast")).to_contain_text("Scan done: 1 new for you")
        expect(page.locator("#list .job b")).to_have_text(["Java Intern"])

    def test_a_scan_that_breaks_still_shows_its_jobs_and_they_are_new_when_you_come_back(self):
        self.scan("sys.exit(1)")
        page = self.page
        page.locator("#first button").click()
        expect(page.locator("#first")).to_contain_text("Scanning")
        self.ended()
        expect(page.locator("#toast")).to_contain_text("stopped with an error")
        expect(page.locator("#toast")).to_contain_text("1 new for you")
        page.evaluate("() => { visit.last = Date.now() - 5 * HOUR; comeBack(); }")  # nobody was here since
        expect(page.locator("#count")).to_have_text("1 new")

    def test_a_scan_from_elsewhere_shows_by_itself_or_with_a_button_when_you_are_busy(self):
        self.job("Java Intern")
        self.answered()
        page, rows, now = self.page, self.page.locator("#list .job"), datetime.now().isoformat(timespec="seconds")

        def scan_elsewhere(title, posted):  # from the terminal or a timer
            db.upsert(self.con, Job("s", title, "https://x.y/" + title, title, "Globex", "Cluj-Napoca", posted=posted), now)
            db.record_run(self.con, "s" + title, now, 1, True)
            page.evaluate("watchScan()")  # now, not in a minute
        self.open("#2")
        page.wait_for_selector("#list .job")
        scan_elsewhere("Web Intern", "2020-01-01")
        expect(page.locator("#toast")).to_contain_text("Scan done: 0 new for you, 1 to check first")
        page.locator("#q").fill("intern")
        scan_elsewhere("Data Intern", now[:10])
        show = page.get_by_role("button", name="Show the new jobs")
        expect(show).to_be_visible()
        expect(rows).to_have_count(1)
        show.click()
        expect(rows).to_have_count(2)
        expect(show).to_be_hidden()
        expect(page.locator("#q")).to_have_value("intern")

    def test_what_you_do_during_the_reload_is_kept(self):
        self.job("Java Intern")
        self.answered()
        page = self.page
        self.open()
        page.wait_for_selector("#list .job")
        with page.expect_response("**/api/save"):
            self.assertFalse(page.evaluate("async () => { const done = reload(); mark('applied'); return await done; }"))
        self.assertTrue(page.evaluate("reload()"))
        expect(page.locator("#finds")).to_contain_text("Applications 1")


class Lists(Site):
    def test_any_company_name_can_be_listed(self):
        now = datetime.now().isoformat(timespec="seconds")
        for title, company in (("Java Intern", "Constructor"), ("Web Intern", "__proto__")):
            db.upsert(self.con, Job("s", title, f"https://x.y/{title}", title, company, "Cluj-Napoca", "on-site"), now)
        self.con.commit()
        self.answered()
        self.open_for_me()
        expect(self.page.locator("#list .job b")).to_have_count(2)

    def test_a_filter_without_jobs_reads_like_the_others(self):
        self.job("Java Intern")
        self.answered({"name": "Remote", "filters": {"mode": "remote"}})
        self.open_for_me()
        self.own("Remote").click()
        self.assertEqual(self.page.evaluate("document.querySelector('#say select.on').selectedOptions[0].textContent"), "remote")

    def test_back_closes_the_open_job_in_half_a_window_then_goes_to_the_list_before(self):
        page = self.page
        self.job("Java Intern")
        self.answered()
        page.set_viewport_size({"width": 800, "height": 800})
        self.open_for_me()
        self.tab("Everything").click()
        for close in (page.go_back, lambda: page.keyboard.press("Escape")):
            page.locator("#list .job").first.click()
            expect(page.locator("main h1")).to_be_visible()
            close()
            expect(page.locator("main h1")).to_be_hidden()
            expect(page.locator("#finds [aria-current]")).to_contain_text("Everything")
        page.go_back()
        expect(page.locator("#finds [aria-current]")).to_contain_text("For me")
        page.go_forward()
        expect(page.locator("#finds [aria-current]")).to_contain_text("Everything")

    def test_back_from_a_posting_the_next_day_a_new_visit_begins(self):
        page = self.page
        page.context.route("https://x.y/**", lambda r: r.fulfill(body="the posting"))
        page.clock.install()
        self.job("Java Intern")
        self.answered()
        self.open_for_me()
        page.keyboard.press("o")
        db.upsert(self.con, Job("s", "Web Intern", "https://x.y/2", "Web Intern", "Hooli", "Cluj-Napoca", "on-site"), datetime.now().isoformat(timespec="seconds"))
        self.con.execute("UPDATE jobs SET first_seen = ? WHERE title = 'Web Intern'", (f"{datetime.now() + timedelta(hours=1):%Y-%m-%dT%H:%M:%S}",))
        self.con.commit()
        page.clock.fast_forward("20:00:00")
        page.evaluate("dispatchEvent(new Event('focus'))")
        expect(page.locator("#ask")).to_contain_text("Did you apply to Acme?")
        expect(self.tab("New")).to_contain_text("1")

    def test_a_group_folds_away_when_you_press_its_heading(self):
        page, now = self.page, datetime.now().isoformat(timespec="seconds")
        for title, count, text in (("Java Intern", 30, "This internship is unpaid."), ("Marketing Intern", 3, "")):
            for n in range(count):
                db.upsert(self.con, Job("s", f"{title}{n}", f"https://x.y/{n}", title, f"{title} Company {n}", "Cluj-Napoca", "on-site", description=text), now)
        self.con.commit()
        self.answered()
        self.open("#6")
        rows, heads = page.locator("#list .job"), page.locator("#list h2")
        unpaid = heads.get_by_role("button", name="Unpaid")
        unpaid.click()
        expect(heads).to_have_text(["Unpaid30", "Doesn't look like computer science3"])  # its number stays
        expect(rows).to_have_count(3)
        expect(unpaid).to_have_attribute("aria-expanded", "false")
        expect(page.locator("main h1")).to_have_text("Marketing Intern")  # the open job was folded away: on to the next one
        expect(page.locator("#count")).to_have_text("33 left out")
        self.open(again=True)
        expect(rows).to_have_count(3)  # still folded on the next visit
        heads.get_by_role("button", name="Doesn't").click()  # everything folded
        expect(rows).to_have_count(0)
        expect(heads).to_have_count(2)
        page.keyboard.press("3")
        expect(rows.first).to_be_visible()  # "Everything" has its own groups
        page.keyboard.press("6")
        unpaid.click()
        expect(rows.first).to_contain_text("Java Intern")

    def test_the_jobs_to_check_open_even_when_their_headings_are_folded(self):
        page = self.page
        self.job("Java Intern")
        self.job("Web Intern", posted=f"{datetime.now() - timedelta(days=40):%Y-%m-%d}")
        self.answered()
        self.open_for_me()
        page.keyboard.press("m")
        page.locator("#list h2 button").last.click()
        page.keyboard.press("m")
        page.keyboard.press("m")
        expect(page.locator("#list h2 button").last).to_be_in_viewport()
        expect(page.locator("#panel")).to_be_visible()

    def test_a_star_is_not_part_of_the_title(self):
        self.job("Java Intern")
        db.track(self.con, "s:Java Intern", "saved", "★ apply", "")
        self.con.commit()
        self.answered()
        page, title = self.page, self.page.locator("#list .job b")
        self.open("#4")
        expect(title).to_have_class("can star")
        title.dblclick()
        page.keyboard.press("End")
        page.keyboard.type(" 2027")
        with page.expect_response("**/api/save"):
            page.keyboard.press("Enter")
        self.assertEqual(db.yours(db.tracked_rows(self.con)[0])["edits"]["title"], "Java Intern 2027")

    def test_a_job_added_by_hand_is_the_open_one_and_filters_do_not_hide_it(self):
        self.job("Java Intern", mode="remote")
        self.answered({"name": "Remote", "filters": {"mode": "remote"}})
        page = self.page
        self.open()
        self.page.wait_for_selector("#list .job")
        page.keyboard.press("2")
        with page.expect_response("**/api/save"):
            page.keyboard.press("s")
        for key in "27":  # one saved before, and a filter on where you look for jobs
            page.keyboard.press(key)
        page.keyboard.press("4")
        page.click("#add")
        page.fill("#adding input[name=company]", "Globex")
        page.fill("#adding input[name=title]", "Summer Intern")
        page.keyboard.press("Enter")
        expect(page.locator("main h1")).to_have_text("Summer Intern")
        expect(page.locator("#count")).to_have_text("2 saved")

    def test_after_a_pressed_button_the_keys_stay_on_the_list(self):
        self.job("Java Intern")
        self.answered()
        self.open()
        self.page.wait_for_selector("#list .job")
        self.page.keyboard.press("2")
        for button in (self.page.get_by_role("button", name="Save", exact=True), self.page.get_by_role("button", name="Undo", exact=True)):
            button.click()
            expect(self.page.locator("#list")).to_be_focused()

    def test_u_takes_back_one_step_after_another(self):
        for n in range(3):
            self.job(f"Java Intern {n}", f"2026-12-0{9 - n}")
        self.answered()
        page, count = self.page, self.page.locator("#count")
        self.open()
        self.page.wait_for_selector("#list .job")
        for key in "2dds":
            page.keyboard.press(key)
        expect(count).to_have_text("0 for me")
        for left in ("1 for me", "2 for me", "3 for me"):
            page.keyboard.press("u")
            expect(count).to_have_text(left)
        page.keyboard.press("u")
        expect(page.locator("#toast")).to_contain_text("Nothing more to take back")

    def test_nothing_is_new_on_the_first_visit(self):
        self.job("Java Intern")
        self.answered()
        self.open()
        expect(self.page.locator("#count")).to_have_text("1 for me")  # it opens For me
        self.page.keyboard.press("1")
        expect(self.page.locator("#list .empty")).to_contain_text("first visit")

    def test_each_list_keeps_its_place(self):
        for n, title in enumerate(("Java Intern", "Web Intern", "Data Intern", "QA Intern")):
            self.job(title, f"2026-12-0{9 - n}")
        self.answered()
        self.open()
        self.page.wait_for_selector("#list .job")
        for key in ("2", "ArrowDown", "ArrowDown", "4", "2"):
            self.page.keyboard.press(key)
        expect(self.page.locator("#list [aria-selected=true] b")).to_have_text("Data Intern")


class OwnFilters(Site):
    def setUp(self):
        super().setUp()
        self.job("Java Intern", mode="hybrid")
        self.job("Web Intern", mode="remote")
        self.rows = self.page.locator("#list .job b")

    def name_filter(self, button, name):
        self.page.get_by_role("button", name=button).click()
        self.page.fill("#naming input[name=name]", name)
        self.page.click("#naming button:text('Save')")
        expect(self.own(name)).to_be_visible()

    def test_save_change_rename_delete_and_take_back(self):
        self.answered()
        self.open_for_me()
        self.filter("Work mode").select_option("remote")
        expect(self.page.locator("#count")).to_have_text("1 of 2 for me")
        self.name_filter("Save these filters", "Mine")
        expect(self.own("Mine")).to_have_attribute("aria-pressed", "true")
        expect(self.rows).to_have_text(["Web Intern"])

        self.filter("Work mode").select_option("hybrid")
        with self.page.expect_response("**/api/settings"):
            self.page.get_by_role("button", name="Change Mine to these").click()
        self.name_filter("Rename Mine", "Office")
        expect(self.own("Mine")).to_have_count(0)
        self.own("Office").click()  # off
        expect(self.rows).to_have_count(2)
        self.own("Office").click()  # and on again
        expect(self.rows).to_have_text(["Java Intern"])

        self.page.get_by_role("button", name="Delete Office").click()
        expect(self.own("Office")).to_have_count(0)
        self.page.keyboard.press("u")
        expect(self.own("Office")).to_be_visible()
        self.assertEqual(settings.load(self.con)["tabs"], [{"name": "Office", "filters": {"mode": "hybrid"}}])

    def test_taking_back_keeps_a_filter_from_another_window(self):
        cluj, remote, java = {"name": "Cluj", "filters": {"place": "Cluj-Napoca"}}, {"name": "Remote", "filters": {"mode": "remote"}}, {"name": "Java", "filters": {"tech": "Java"}}
        self.answered(cluj, remote)
        self.open_for_me()
        self.own("Cluj").click()
        self.page.get_by_role("button", name="Delete Cluj").click()
        expect(self.own("Cluj")).to_have_count(0)
        settings.store(self.con, {"tabs": [remote, java]})  # the other window
        self.page.keyboard.press("u")
        expect(self.own("Cluj")).to_be_visible()
        self.assertEqual(settings.load(self.con)["tabs"], [cluj, remote, java])

    def test_number_keys_put_own_filters_on_and_off_in_any_list(self):
        self.answered({"name": "Remote", "filters": {"mode": "remote"}}, {"name": "Java", "filters": {"tech": "Java"}})
        self.open()
        self.page.wait_for_selector("#list .job")
        self.page.keyboard.press("2")
        expect(self.rows).to_have_count(2)
        self.page.keyboard.press("7")
        expect(self.rows).to_have_text(["Web Intern"])
        self.page.keyboard.press("3")  # the filter stays on in the next list
        expect(self.page.locator("#count")).to_have_text("1 of 2 in all")
        self.page.keyboard.press("8")
        expect(self.page.locator("#list .empty")).to_contain_text("Nothing matches")
        self.page.keyboard.press("7")
        expect(self.rows).to_have_text(["Java Intern"])

    def test_after_picking_with_the_mouse_the_keys_go_back_to_the_jobs(self):
        self.answered()
        self.open()
        self.page.wait_for_selector("#list .job")
        self.page.keyboard.press("2")
        self.filter("Hours").click()
        self.filter("Hours").locator("option", has_text="not stated").click()
        expect(self.filter("Hours")).to_have_value("unknown")
        expect(self.page.locator("#list")).to_be_focused()
        self.filter("Hours").click()
        self.page.keyboard.press("Escape")  # looked, picked nothing
        expect(self.page.locator("#list")).to_be_focused()
        self.filter("Hours").click()
        self.page.locator("#count").click()
        expect(self.page.locator("#list")).to_be_focused()

    def test_the_sentence_works_from_the_keyboard(self):
        self.answered()
        self.open()
        self.page.wait_for_selector("#list .job")
        self.page.keyboard.press("2")
        self.page.keyboard.press("f")
        expect(self.filter("Work mode")).to_be_focused()
        self.page.keyboard.press("Enter")
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("Enter")
        expect(self.rows).to_have_count(1)
        self.page.keyboard.press("ArrowRight")
        expect(self.filter("Location")).to_be_focused()
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#list")).to_be_focused()
        expect(self.filter("Technology")).to_be_hidden()


class Rough(Site):
    def setUp(self):
        super().setUp()
        self.job("Java Intern", mode="remote")

    def second_window(self):
        other = self.page.context.new_page()
        self.open(page=other)
        other.locator("header nav button", has_text="For me").click()
        return other

    def save_job(self):
        with self.page.expect_response("**/api/save"):
            self.page.keyboard.press("s")
        self.tab("Saved").click()

    def write_note(self, text):
        self.save_job()
        notes = self.page.get_by_label("Notes")
        notes.fill(text)
        with self.page.expect_response("**/api/save"):
            notes.press("Escape")

    def expect_mine(self, *rows):
        """What is saved in the end: the page doesn't wait for the answer."""
        for _ in range(60):
            if self.mine() == [*rows]:
                break
            self.page.wait_for_timeout(50)
        self.assertEqual(self.mine(), [*rows])

    def mine(self):
        return [(r["status"], r["notes"]) for r in db.tracked_rows(self.con)]

    def test_a_second_window_keeps_the_note(self):
        self.answered()
        self.open_for_me()
        other = self.second_window()
        self.write_note("call Ana")
        with other.expect_response("**/api/save"):
            other.keyboard.press("a")
        self.expect_mine(("applied", "call Ana"))

    def test_a_second_window_keeps_the_own_filter(self):
        self.answered()
        self.open_for_me()
        other = self.second_window()
        other.click("#more")
        for page, name in ((self.page, "First"), (other, "Second")):
            page.locator("#filters select[aria-label='Work mode']").select_option("remote")
            page.get_by_role("button", name="Save these filters").click()
            page.fill("#naming input[name=name]", name)
            page.click("#naming button:text('Save')")
            expect(page.locator("#own button", has_text=name)).to_be_visible()
        self.assertEqual([t["name"] for t in settings.load(self.con)["tabs"]], ["First", "Second"])

    def test_u_after_writing_a_note_keeps_the_note_or_the_job(self):
        self.answered()
        self.open_for_me()
        self.write_note("call Ana")
        with self.page.expect_response("**/api/save"):
            self.page.keyboard.press("u")
        self.assertTrue(any(status == "saved" or notes == "call Ana" for status, notes in self.mine()))

    def test_a_save_that_fails_takes_back_only_itself(self):
        page, held = self.page, []
        self.answered()
        self.open_for_me()
        self.save_job()
        page.route("**/api/save", lambda r: held.append(r) if not held else r.fallback())
        page.get_by_label("Applied on").fill("2026-12-05")
        with page.expect_response("**/api/save"):
            page.get_by_label("Notes").fill("call Ana")
            page.get_by_label("Notes").blur()
        held[0].fulfill(status=500, json={"error": "the disk is full"})
        expect(page.locator("#toast")).to_contain_text("Not saved: the disk is full")
        expect(page.get_by_label("Applied on")).to_have_value("")
        expect(page.get_by_label("Notes")).to_have_value("call Ana")
        self.expect_mine(("saved", "call Ana"))

    def test_a_note_that_is_not_saved_stays_in_its_box(self):
        page = self.page
        self.answered()
        self.open_for_me()
        self.save_job()
        page.route("**/api/save", lambda r: r.fulfill(status=500, json={"error": "the disk is full"}))
        page.get_by_label("Notes").fill("call Ana")
        page.get_by_label("Notes").blur()
        expect(page.locator("#toast")).to_contain_text("Not saved: the disk is full")
        expect(page.get_by_label("Notes")).to_have_value("call Ana")

    def test_applying_again_later_starts_from_a_new_date(self):
        self.answered()
        db.track(self.con, "s:Java Intern", "applied", "", "2026-12-01", None, "2026-12-03")
        self.open()
        self.tab("Applications").click()
        with self.page.expect_response("**/api/save"):
            self.page.get_by_label("Status").select_option("")
        self.tab("For me").click()
        with self.page.expect_response("**/api/save"):
            self.page.keyboard.press("a")
        self.assertEqual(tuple(self.con.execute("SELECT status, applied_on, contact_on FROM tracking").fetchone()), ("applied", f"{datetime.now():%Y-%m-%d}", ""))

    def test_a_note_still_being_typed_survives_a_reload(self):
        self.answered()
        self.open_for_me()
        self.save_job()
        self.page.get_by_label("Notes").fill("call Ana")
        self.open(again=True)
        expect(self.tab("For me")).to_be_visible()
        self.expect_mine(("saved", "call Ana"))

    def test_html_from_a_site_is_only_text_and_an_empty_tab_opens(self):
        bad = '<img src=x onerror="window.pwned=1">'
        now = datetime.now().isoformat(timespec="seconds")
        db.upsert(self.con, Job("s", "x", "javascript:window.pwned=1", f"{bad} Java Intern", "<script>window.pwned=1</script>",
                                "Cluj-Napoca", description=bad * 3, posted="2031-01-01"), now)
        db.upsert(self.con, Job("s", "y", "https://x.y/y", "Web Intern \u05de\u05ea\u05de\u05d7\u05d4", "B", "Cluj-Napoca", posted="12/27/2026"), now)
        self.con.commit()
        self.answered({"name": "Old", "filters": {"areas": "a field we renamed"}})
        errors = []
        self.page.on("pageerror", errors.append)
        self.open_for_me()
        rows = self.page.locator("#list .job")
        expect(rows).to_have_count(3)
        rows.filter(has_text="<script>").click()
        expect(self.page.locator("main h1")).to_have_text(f"{bad} Java Intern")
        expect(self.page.locator("main a")).to_have_count(0)  # no javascript: link
        self.own("Old").click()
        expect(self.page.locator("#list .empty")).to_be_visible()
        self.assertEqual((self.page.evaluate("window.pwned || 0"), errors), (0, []))


if __name__ == "__main__":
    unittest.main()
