# Job scraper

Finds computer science internships in Cluj-Napoca (on-site, hybrid or remote) and remote ones anywhere, and keeps track of
your applications. Everything runs on your own computer: the scan, the website and your data.

- Reads job sites (freehire, eJobs, Hipo, juniors.ro, Himalayas and others), the announcements of UBB's Faculty of
  Mathematics and Computer Science, and the careers pages of Cluj software companies.
- Removes duplicates, checks that jobs are still open, and says who can apply, the hours, the pay and the languages.
- Shows what it left out and why, so you can check.
- Tracks what you saved and applied to, and when to follow up.

## Install

You need Linux, [uv](https://docs.astral.sh/uv/) and Google Chrome (`google-chrome-stable`).

    uv sync

## Use

    uv run python -m jobscraper             # scan every site; the first time takes the longest
    uv run python -m jobscraper web         # open the website
    uv run python -m jobscraper --hours 24  # only what is new in the last 24 hours
    uv run python -m jobscraper login       # sign in to job sites by hand (juniors.ro shows only 6 jobs without it)
    uv run python -m jobscraper --help      # the rest

`./internships` also opens the website, and `./internships --scan` scans at the same time. To run it from any folder:
`ln -s "$PWD/internships" ~/.local/bin/`.

Indeed sometimes asks you to prove you're human. The website then shows a warning: run `uv run python -m jobscraper --show indeed`
and tick the box yourself.

## Settings

On the website's Settings tab (it opens by itself the first time):

- Where, which fields, which languages, which hours, paid or not. What doesn't fit moves to "Left out", with the reason.
- Your skills: jobs you can apply to that ask for at least two of them come first. Start your note on a job with ★
  to give it a star.
- Junior and graduate jobs too, if you want them. Off at first.
- Animations, on or off.
- Companies you never want to see. These are the only jobs hidden without a trace.
- Automatic scans: when the main one starts, and how many times a day to look for new jobs on freehire. They need systemd,
  and also run while the website is closed. Log: `journalctl --user -u internships-scan -u internships-quick`.
  Turn them off there before you delete this folder.

New and For me count only recent jobs you can clearly apply to. Company pages, jobs that don't say who can apply and old ones wait
behind "more to check first" (key M).

Nearly the same job posted several times by one company takes one row: "and 3 more like it" (key X) shows the others.

"Scan now", at the bottom of the list, reads every site: about 6 minutes, and you can go on using the page.

Filters are the underlined words above the list. To keep some for later, press "Save these filters": they get a name and a key (7, 8, 9, 0).
Press `?` on the website for all keys.

In `jobscraper/config.py`:

- `LINKEDIN`: off. On, it reads the newest jobs in Cluj from the pages LinkedIn shows without an account, three a day. LinkedIn forbids that too,
  so turning it on is at your own risk.
- `BESTJOBS`: off. Its terms forbid reading it with a program, so this is at your own risk too.

## Being fair to the sites

The scan tells every site that it is a program, pauses between pages, and keeps to the limits a site states. It never gets around a
login or a human check. Every job links to where it was posted.

## Your data

Jobs and applications are in `jobs.db`, and your signed-in browser sessions in `.browser-profile/`. Git ignores both. Never share them.

## Tests

    uv run python -m unittest discover -s tests

The tests of the page's script need Node.js and are skipped without it.
