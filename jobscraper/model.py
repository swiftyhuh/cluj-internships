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

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"
