"""What the Settings tab may save, and the timers it installs. Never touches the real systemd."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobscraper import db, schedule, settings, web


class Settings(unittest.TestCase):
    def setUp(self):
        self.con = db.connect(":memory:")
        self.addCleanup(self.con.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.units = Path(tmp.name) / "units"
        self.systemctl = mock.Mock()
        for p in (mock.patch.object(schedule, "UNITS", self.units), mock.patch.object(schedule, "_systemctl", self.systemctl)):
            p.start()
            self.addCleanup(p.stop)

    def test_kept_and_merged(self):
        self.assertFalse(settings.load(self.con)["asked"])
        web.change_settings(self.con, {"tabs": []})
        web.change_settings(self.con, {"tabs": []})
        self.assertFalse(settings.load(self.con)["asked"])  # tabs were changed, the questions weren't answered
        web.change_settings(self.con, {"places": ["hybrid"], "hidden": [" ACME  Corp, ", "", "."]})
        now = settings.load(self.con)
        self.assertEqual((now["places"], now["hidden"], now["tabs"], now["quick"], now["asked"]), (["hybrid"], ["acme corp"], [], 1, True))

    def test_mistakes_are_refused(self):
        tab = {"name": "Mine", "filters": {"mode": "remote"}}
        for bad in ({"places": []}, {"places": ["mars"]}, {"areas": "all"}, {"hours": "night"}, {"unpaid": 1}, {"quick": 24}, {"quick": True},
                    {"scan_at": "25:00"}, {"scan_at": "9:00"}, {"hidden": "x"}, {"asked": True}, {"tabs": [tab, tab]}, {"tabs": [{**tab, "name": "Saved"}]},
                    {"tabs": [{**tab, "name": " "}]}, {"tabs": [{**tab, "filters": {"notes": "x"}}]}, {"tabs": ["x"]}):
            with self.assertRaises(ValueError, msg=bad):
                web.change_settings(self.con, bad)
        self.systemctl.assert_not_called()

    def test_timers(self):
        web.change_settings(self.con, {"unpaid": True})
        self.systemctl.assert_not_called()  # nothing is installed until it's asked for
        web.change_settings(self.con, {"scan_at": "13:30", "quick": 4})
        self.assertIn("OnCalendar=*-*-* 13:30:00", (self.units / "internships-scan.timer").read_text())
        self.assertIn("OnCalendar=*-*-* 01,07,19:30:00", (self.units / "internships-quick.timer").read_text())
        self.assertIn("-m jobscraper --small", (self.units / "internships-quick.service").read_text())
        self.systemctl.assert_called_with("restart", *schedule.TIMERS)
        web.change_settings(self.con, {"scan_at": "13:00", "quick": 3})  # in the afternoon and the evening, not at 5 in the morning
        self.assertIn("OnCalendar=*-*-* 01,19:00:00", (self.units / "internships-quick.timer").read_text())
        web.change_settings(self.con, {"quick": 1})
        self.assertEqual(sorted(f.name for f in self.units.iterdir()), ["internships-scan.service", "internships-scan.timer"])
        web.change_settings(self.con, {"scan_at": ""})
        self.assertEqual(list(self.units.iterdir()), [])

    def test_nothing_is_saved_when_systemd_refuses(self):
        self.systemctl.side_effect = ValueError("no systemd")
        with self.assertRaises(ValueError):
            web.change_settings(self.con, {"scan_at": "13:00"})
        self.assertEqual(settings.load(self.con)["scan_at"], "")


if __name__ == "__main__":
    unittest.main()
