from collections.abc import Callable, Iterable
from dataclasses import dataclass


@dataclass
class Job:
    """One posting, holding only what the source states. Classification happens later in classify.py."""
    source: str
    id: str                # unique within the source
    url: str
    title: str
    company: str = ""
    location: str = ""
    mode: str = ""         # remote | hybrid | on-site | "" (source didn't say)
    time: str = ""         # full-time | part-time | ""
    level: str = ""        # "internship" when the source itself labels it so
    region: str = ""       # who may apply remotely, as stated by the source ("USA", "Europe", "Worldwide"...)
    posted: str = ""       # YYYY-MM-DD
    description: str = ""
    deadline: str = ""     # YYYY-MM-DD, last day to apply
    copies: str = ""       # how many open postings of this same job the source folded into this one
    board: str = ""        # the company's own job system and list, "teamtailor:jobs.acme.ro"; not stored with the job, see db.boards

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"


@dataclass(frozen=True)
class Source:
    """One site we read, and what a scan must know about it. Each file in sources/ lists its own in SOURCES."""
    read: Callable[..., Iterable[Job]]  # (browser, have_details) -> its jobs, as a list or one by one
    via: str = "logins"    # Chrome with your logins, one page at a time; "guest": Chrome without them, several sites at once; "http": no browser
    partial: bool = False  # it doesn't list every open job, so one it no longer returns isn't necessarily closed
    hours_apart: int = 0   # never read it again sooner than this
    more: Callable[..., Iterable[Job]] | None = None  # (browser, jobs found) -> a second look, at the end of a whole scan
