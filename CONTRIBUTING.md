# Contributing

## Report a wrong job

Open an issue with the link of the posting, the list it was in, and the list it belongs in. Leave out your notes and applications.

## Add a company's careers page

Add one line to `WATCHED` in `jobscraper/sources/companies.py`:

```python
"acme": ("Acme", "https://acme.example/careers"),
```

The scan then shows the page when it mentions internships, and again when that text changes. Check first that
[freehire](https://freehire.me) doesn't have the company already.

## Add a job site

Look for an API or a feed before you read the site's pages, and read its terms and `robots.txt`. Then add a file in `jobscraper/sources/`:

```python
"""example.com: remote internships, from its public API."""
from ..fetch import get_json, pages
from ..model import Job, Source
from .parse import day_of, plain


def fetch(_browser, _have_details) -> list[Job]:
    jobs = []
    for page in pages(20):  # using up all 20 marks the scan as incomplete
        found = (get_json("https://example.com/api/jobs", {"page": page}) or {}).get("jobs", [])
        if not found:
            break
        jobs += [Job("example", str(j["id"]), j["url"], j["title"], j["company"], j["city"],
                     posted=day_of(j["date"]), description=plain(j["text"])) for j in found]
    return jobs


SOURCES = {"example": Source(fetch, via="http")}
```

Add it to `sources/__init__.py`, and try it with `uv run python -m jobscraper example`. `Source` in `model.py` explains the other options,
such as `partial=True` for a site that doesn't list all its open jobs.

A few rules:

- Save every job the site returns. `classify.py` decides later what to show, so a wrong rule never loses a job.
- Leave a field empty when the site doesn't state it.
- Use the helpers in `fetch.py`. They say that we're a program, pause between requests, and notice pages that didn't load.
- Don't get around logins, human checks or blocks.

## Tests

```sh
uv run python -m unittest discover -s tests       # all, about 20 seconds
uv run python -m unittest tests/test_readers.py   # one file
```

They use made-up jobs, a temporary database and no job site. The ones for the website need Chrome and Node.js, and are skipped without them.
New logic needs one small test. For a new site, that's a short sample of its answer with invented companies, as in `tests/test_readers.py`.
