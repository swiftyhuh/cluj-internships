"""The website in a real Chrome (headless), on a temporary database. Skipped when Chrome is missing."""
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from playwright.sync_api import Error, expect, sync_playwright

from jobscraper import config, db, schedule, settings, web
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
        for p in (mock.patch.object(config, "DB_PATH", Path(tmp.name) / "jobs.db"), mock.patch.object(web, "_open", (None, [])),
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

    def open_for_me(self):
        self.page.goto(self.url)
        self.tab("For me").click()
        self.page.click("summary")  # show the filters


class Settings(Site):
    def test_first_visit_asks_and_every_answer_survives_a_reload(self):
        page = self.page
        page.goto(self.url)
        form = page.locator("#setup")
        expect(form).to_be_visible()

        form.locator("input[value=on-site]").uncheck()
        form.locator("input[value=Backend]").check()
        form.locator("input[value=German]").check()
        form.locator("select[name=hours]").select_option("part-time")
        form.locator("input[name=unpaid]").check()
        form.locator("input[value=Python]").check()
        form.locator("textarea[name=hidden]").fill("globex")
        form.get_by_label("Scan every day").check()
        form.locator("input[name=scan_at]").fill("07:30")
        form.locator("select[name=quick]").select_option("4")
        form.get_by_role("button", name="Save").click()
        expect(page.locator("#toast")).to_contain_text("Settings saved")

        page.reload()
        expect(self.tab("For me")).to_be_visible()
        expect(form).to_be_hidden()  # it doesn't ask again
        page.click("#gear")

        def ticked(name):
            return form.locator(f"input[name={name}]:checked").evaluate_all("boxes => boxes.map(b => b.value)")
        self.assertEqual(ticked("places"), ["hybrid", "remote", "anywhere"])
        self.assertEqual([ticked(n) for n in ("areas", "langs", "skills")], [["Backend"], ["German"], ["Python"]])
        expect(form.locator("select[name=hours]")).to_have_value("part-time")
        expect(form.locator("input[name=unpaid]")).to_be_checked()
        expect(form.locator("textarea[name=hidden]")).to_have_value("globex")
        expect(form.get_by_label("Scan every day")).to_be_checked()
        expect(form.locator("input[name=scan_at]")).to_have_value("07:30")
        expect(form.locator("select[name=quick]")).to_have_value("4")


class Keys(Site):
    def test_arrows_move_s_saves_a_applies_d_deletes_u_takes_back(self):
        for title, posted in (("Java Intern A", "2026-12-03"), ("Java Intern B", "2026-12-02"), ("Java Intern C", "2026-12-01")):
            self.job(title, posted)
        self.answered()
        page = self.page
        page.goto(self.url)
        self.tab("For me").click()
        selected = page.locator("#list [aria-selected=true] b")

        def press(key):  # a key that changes a job: wait until the server has it
            with page.expect_response("**/api/save"):
                page.keyboard.press(key)

        def stored():
            return {job.title: "deleted" if t["deleted"] else t["status"] for job, _, t in db.tracked_jobs(self.con)}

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


class OwnTabs(Site):
    def setUp(self):
        super().setUp()
        self.job("Java Intern", mode="hybrid")
        self.job("Web Intern", mode="remote")

    def name_tab(self, button, name):
        self.page.get_by_role("button", name=button).click()
        self.page.fill("#naming input[name=name]", name)
        self.page.click("#naming button:text('Save')")
        expect(self.tab(name)).to_be_visible()

    def test_save_change_rename_delete_and_take_back(self):
        self.answered()
        self.open_for_me()
        self.filter("Work mode").select_option("remote")
        self.name_tab("Save as tab", "Mine")
        rows = self.page.locator("#list .job b")
        expect(rows).to_have_text(["Web Intern"])

        self.tab("For me").click()
        self.filter("Technology").select_option("Java")  # a filter of the fixed tabs: it must stay

        self.tab("Mine").click()
        self.filter("Work mode").select_option("hybrid")
        with self.page.expect_response("**/api/settings"):
            self.page.get_by_role("button", name="Save to this tab").click()
        self.name_tab("Rename tab", "Office")
        expect(self.tab("Mine")).to_have_count(0)
        self.tab("For me").click()
        expect(self.filter("Technology")).to_have_value("Java")
        expect(self.filter("Work mode")).to_have_value("remote")  # as it was when the tab was saved, not the tab's new "hybrid"

        self.tab("Office").click()
        self.page.get_by_role("button", name="Delete tab").click()
        expect(self.tab("Office")).to_have_count(0)
        expect(self.filter("Technology")).to_have_value("Java")
        self.page.keyboard.press("u")
        self.tab("Office").click()
        expect(self.filter("Work mode")).to_have_value("hybrid")
        expect(rows).to_have_text(["Java Intern"])

    def test_saving_a_new_tab_leaves_the_fixed_tabs_filters(self):
        self.answered()
        self.open_for_me()
        self.filter("Work mode").select_option("remote")
        self.name_tab("Save as tab", "Mine")
        self.tab("For me").click()
        self.assertEqual(self.filter("Work mode").input_value(), "remote")

    def test_taking_back_a_deleted_tab_leaves_the_fixed_tabs_filters(self):
        self.answered({"name": "Mine", "filters": {"mode": "remote"}})
        self.open_for_me()
        self.filter("Technology").select_option("Java")
        self.tab("Mine").click()
        self.page.get_by_role("button", name="Delete tab").click()
        expect(self.tab("Mine")).to_have_count(0)
        self.page.keyboard.press("u")
        expect(self.tab("Mine")).to_be_visible()
        self.tab("For me").click()
        self.assertEqual(self.filter("Technology").input_value(), "Java")


class Rough(Site):
    def setUp(self):
        super().setUp()
        self.job("Java Intern", mode="remote")

    def second_window(self):
        other = self.page.context.new_page()
        other.goto(self.url)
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

    def mine(self):
        return [(t["status"], t["notes"]) for _, _, t in db.tracked_jobs(self.con)]

    def test_a_second_window_keeps_the_note(self):
        self.answered()
        self.open_for_me()
        other = self.second_window()
        self.write_note("call Ana")
        with other.expect_response("**/api/save"):
            other.keyboard.press("a")
        self.assertEqual(self.mine(), [("applied", "call Ana")])

    def test_a_second_window_keeps_the_tab(self):
        self.answered()
        self.open_for_me()
        other = self.second_window()
        other.click("summary")
        for page, name in ((self.page, "First"), (other, "Second")):
            page.locator("#filters select[aria-label='Work mode']").select_option("remote")
            page.get_by_role("button", name="Save as tab").click()
            page.fill("#naming input[name=name]", name)
            page.click("#naming button:text('Save')")
            expect(page.locator("header nav button", has_text=name)).to_be_visible()
        self.assertEqual([t["name"] for t in settings.load(self.con)["tabs"]], ["First", "Second"])

    def test_u_after_writing_a_note_keeps_the_note_or_the_job(self):
        self.answered()
        self.open_for_me()
        self.write_note("call Ana")
        with self.page.expect_response("**/api/save"):
            self.page.keyboard.press("u")
        self.assertTrue(any(status == "saved" or notes == "call Ana" for status, notes in self.mine()))

    def test_a_note_still_being_typed_survives_a_reload(self):
        self.answered()
        self.open_for_me()
        self.save_job()
        self.page.get_by_label("Notes").fill("call Ana")
        self.page.reload()
        expect(self.tab("For me")).to_be_visible()
        self.assertEqual(self.mine(), [("saved", "call Ana")])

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
        self.tab("Old").click()
        expect(self.page.locator("#list .empty")).to_be_visible()
        self.assertEqual((self.page.evaluate("window.pwned || 0"), errors), (0, []))


if __name__ == "__main__":
    unittest.main()
