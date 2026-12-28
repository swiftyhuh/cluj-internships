"""What `internships --scan` starts. Nothing is scanned or served."""
import importlib
import unittest
from unittest import mock

from jobscraper import __main__ as cli
from jobscraper import config, sources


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


if __name__ == "__main__":
    unittest.main()
