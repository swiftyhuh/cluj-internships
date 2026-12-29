# Job scraper

Finds computer science internships in Cluj-Napoca and remote, and tracks applications. Each person runs it on their own computer.

If `work/` exists, it holds the plans. Work on one session at a time, from its `BRIEF.md`, and read the `RESULT.md` of the sessions before it.

## Where things are
- `jobscraper/settings.py`: the user's settings, kept in `jobs.db`. The rules built from them are in `web.html` (`RULES`).
- `jobscraper/schedule.py`: automatic scans, as systemd user timers. Tests must never reach the real systemd.
- `jobscraper/config.py`: the rest of the settings.
- `jobscraper/sources/`: one reader per site. Each file ends with its `SOURCES`: the reader and what a scan must know about the site (`Source` in `model.py`).
  `sources/__init__.py` puts them together.
- `jobscraper/classify.py`: is it an internship, is it CS, who can apply, why it was left out. Pure functions, no network.
- `jobscraper/db.py`: SQLite. `jobscraper/links.py`: is a job's page still open.
- `jobscraper/web.py` and `web.html`: the local website, one file, no build step.

## Commands
- Tests: `uv run python -m unittest discover -s tests` (about 3 seconds, no network). One file: `uv run python -m unittest tests/test_web.py`
- Scan one site: `uv run python -m jobscraper jobicy`
- Website: `uv run python -m jobscraper web` (port 8766)

## Rules
- Scans save every job they read; `classify.py` decides at display time. Keep it that way: a wrong filter must never lose a job.
- Test on a temporary database, never on a `jobs.db` that someone uses.
- Never solve or click human checks. The person does that with `--show`.
- Always say that we are a program (`UA` in `fetch.py`), and never hide that Chrome is run by one. A site that refuses us isn't read.
- Keep the pauses between requests to one site. LinkedIn and BestJobs stay off by default. LinkedIn is read without an account and at most three pages a day; never sign in for it.
- Whatever is left out must be visible in "Left out" with a true reason, and what a posting doesn't state never removes it.
- A page that failed to load must not look like the end of a list (`unread` in `fetch.py`).
- No personal data in the repo: no `jobs.db`, no browser profile, no names, no applications.
- New logic gets one small test. `tests/test_web.py` cuts pieces of script out of `web.html` by their text, so renaming those parts breaks it.
