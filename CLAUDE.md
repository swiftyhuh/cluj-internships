# Cluj internships

Finds computer science internships in Cluj-Napoca and remote, and tracks applications. Each person runs it on their own computer.

## Where things are
- `jobscraper/settings.py`: the user's settings, kept in `jobs.db`. The rules built from them are in `rules.js` (`RULES`).
- `jobscraper/schedule.py`: automatic scans, as systemd user timers. Tests must never reach the real systemd.
- `jobscraper/config.py`: the rest of the settings.
- `jobscraper/sources/`: one reader per site. Each file ends with its `SOURCES`: the reader and what a scan must know about the site (`Source` in `model.py`).
  `sources/__init__.py` puts them together. What several readers need is in `sources/parse.py`.
- `jobscraper/sources/job_systems.py`: companies' own job lists, one request each. Which companies: every one that ever had a job in Cluj on freehire (table `boards`), and those added by hand (`BY_HAND`).
  A full scan ends with the internships in Cluj that only freehire has.
- `jobscraper/sources/big_systems.py`: the same for big companies (Oracle, Phenom, SuccessFactors): only Romania is asked for, and only new internships are opened for their text.
- `jobscraper/classify.py`: is it an internship, is it CS, who can apply, why it was left out. Pure functions, no network.
- `jobscraper/db.py`: SQLite. `jobscraper/links.py`: is a job's page still open.
- `jobscraper/listing.py`: which stored jobs are shown, why the others are left out, and one row for copies of a job.
- `jobscraper/web.py`, `web.html`, `page.js` and `rules.js`: the local website, no build step. `rules.js` is what the page decides about a job.
  `page.js` is the list, the open job and the keys; its first lines say what `web.html` has to give it. The web app of the same project uses both files too:
  what is only for this app goes into `web.html`.

## Commands
- Tests: `uv run python -m unittest discover -s tests` (about 20 seconds, no network). One file: `uv run python -m unittest tests/test_web.py`
- Scan one site: `uv run python -m jobscraper jobicy`
- Small scan, between two main ones: `uv run python -m jobscraper --small` (without LinkedIn, Indeed and BestJobs)
- Website: `uv run python -m jobscraper web` (port 8766)

## Rules
- Scans save every job they read; `classify.py` decides at display time. Keep it that way: a wrong filter must never lose a job.
  One exception: `read_boards` in `job_systems.py` skips what the app can't show under any setting, because some lists have thousands of jobs worldwide.
- Test on a temporary database, never on a `jobs.db` that someone uses.
- Never solve or click human checks. The person does that with `--show`.
- Always say that we are a program (`UA` in `fetch.py`), and never hide that Chrome is run by one. A list that refuses us isn't read. Only the check whether a job is still open tries once more, in Chrome.
- A list that a site's robots.txt closes to programs isn't read. The companies' lists grow by themselves, so `allowed` in `fetch.py` asks before each. SmartRecruiters and Workday are closed or refuse us: their jobs come only through freehire.
- Keep the pauses between requests to one site. LinkedIn and BestJobs stay off by default. LinkedIn is read without an account and at most three pages a day; never sign in for it.
- Whatever is left out must be visible in "Left out" with a true reason, and what a posting doesn't state never removes it.
- A page that failed to load must not look like the end of a list (`unread` in `fetch.py`), nor may reaching our own page limit (`pages`).
- No personal data in the repo: no `jobs.db`, no browser profile, no names, no applications.
- New logic gets one small test. `CONTRIBUTING.md` says how to add a site.
