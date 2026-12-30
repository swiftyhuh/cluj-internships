<div align="center">

# Cluj internships

Computer science internships, in Cluj-Napoca and remote, in one list on your own computer.

[![Tests](https://github.com/swiftyhuh/cluj-internships/actions/workflows/tests.yml/badge.svg)](https://github.com/swiftyhuh/cluj-internships/actions/workflows/tests.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-bf8cff)](LICENSE)
![Linux](https://img.shields.io/badge/runs%20on-Linux-bf8cff)

<img src="docs/list.png" width="900" alt="The list of internships on the left. On the right an open one, with its place, hours, pay, deadline and skills.">

<sub>The jobs and companies in these pictures are made up.</sub>

</div>

One scan reads 13 job sites (freehire, eJobs, Hipo, juniors.ro, Indeed, Himalayas and others) and the careers pages of 114 companies in Cluj.
You get each job once, even when several sites have it, with the hours, the pay and who can apply, if the posting says so.
Then it opens the jobs you could take, and those that are closed leave the list.

## Start

You need Linux, [Google Chrome](https://www.google.com/chrome/) (Chromium and Brave don't work) and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
git clone https://github.com/swiftyhuh/cluj-internships.git
cd cluj-internships
./internships
```

The website opens in your browser. Answer three questions, press **Save**, then **Scan now**.

<div align="center">
<img src="docs/questions.png" width="760" alt="The first screen asks where you want to work, which hours, and what your skills are.">
</div>

The first scan takes about 7 minutes, and the first jobs show up after a minute or two. Keep the terminal open, because it runs the website.
Next time, `./internships` is all you need.

juniors.ro shows only 6 jobs to visitors. To get the rest, run `uv run python -m jobscraper login`, sign in, and close the Chrome window.

## Find a job

| List | What is in it |
|---|---|
| New | Jobs you can apply to, found since your last visit |
| For me | All the jobs that fit your answers. Those that ask for two of your skills come first |
| Everything | Also jobs that don't fit your answers, and those for people in other countries |
| Left out | What the app removed, and why |

Under New and For me, **more to check first** (key `M`) holds jobs that need a look from you: careers pages, postings over a month old,
and those that don't say who can apply.

The app can get a job wrong, so look in Left out now and then. If you save a job there, it goes to Saved.

<div align="center">
<img src="docs/left-out.png" width="820" alt="The Left out list, grouped by reason: unpaid, closed, not computer science, in another city.">
</div>

The underlined words above the list are filters. Everything also works from the keyboard:

| Key | |
|---|---|
| `↑` `↓` | previous and next job |
| `←` `→` | previous and next list |
| `O` | open the posting |
| `S` `A` `D` | save, applied, delete |
| `U` | undo |
| `?` | all the other keys |

## Keep track of your applications

<div align="center">
<img src="docs/applications.png" width="900" alt="The Applications list, with one that needs a follow-up and one with an interview and a note.">
</div>

Press `A` when you've applied. After 10 days without an answer the job moves to **Time to follow up**, and after 45 it's marked as probably ghosted.
You can add notes, change the status, and add jobs you found somewhere else.

## Settings

- **Places, hours, pay, fields and languages:** jobs that don't fit move to Left out. If a posting doesn't mention something, it stays in.
- **Junior and graduate jobs:** off at first.
- **Automatic scans:** once a day at the time you pick, and up to 8 times a day a smaller one without LinkedIn, Indeed and BestJobs. They run while the website is closed and need systemd.
- **Companies to hide:** the only jobs that disappear without a trace.

## Commands

```sh
./internships                                 # open the website
./internships --scan                          # and look for jobs from the last 24 hours
uv run python -m jobscraper                   # scan every site, without the website
uv run python -m jobscraper hipo ejobs        # scan only these
uv run python -m jobscraper --help            # the rest
```

## When something goes wrong

- **A red line names a site:** it couldn't be read this time. Its old jobs stay, and the next scan tries again.
- **Indeed is in that line:** it probably wants to know if you're human. Run `uv run python -m jobscraper --show indeed` and tick the box yourself.
- **You want to delete the app:** turn off automatic scans in Settings first, then delete the folder.

## The job sites

The app is for your own search. Hipo and juniors.ro, for example, allow only personal, non-commercial use.

Besides the job sites, it reads the job lists of companies that had a job in Cluj, straight from the systems they use (Teamtailor, Workable, Oracle and others).
That list grows with each scan. A company whose site asks programs to stay out is skipped.

It tells sites that it's a program and pauses between the pages of a list. It never signs in for you or ticks a human check.
To see if a job is still open, it asks for the job's page once, and a second time in Chrome if the site refused.

LinkedIn and BestJobs forbid programs, so both are off. You can turn them on in `jobscraper/config.py`, at your own risk.

## Your data

Everything stays in this folder: jobs and applications in `jobs.db`, your logins in `.browser-profile`. Git ignores both. Don't send them to anyone.

## Help out

Found a job in the wrong list, or know a site that's missing? Open an issue, or see [CONTRIBUTING.md](CONTRIBUTING.md) to add the site yourself.

MIT license. The font is [Onest](jobscraper/fonts/OFL.txt), under the SIL Open Font License.
