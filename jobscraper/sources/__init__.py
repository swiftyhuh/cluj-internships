from .. import config
from . import companies, freehire, indeed, linkedin, remote_boards, ro_boards, testdevjobs, ubb

# name -> fetch(browser, have_details) -> list[Job]
SOURCES = {
    "remotive": remote_boards.remotive,
    "remoteok": remote_boards.remoteok,
    "jobicy": remote_boards.jobicy,
    "arbeitnow": remote_boards.arbeitnow,
    "himalayas": remote_boards.himalayas,
    "ejobs": ro_boards.ejobs,
    "hipo": ro_boards.hipo,
    "bestjobs": ro_boards.bestjobs,
    "juniors": ro_boards.juniors,
    "testdevjobs": testdevjobs.fetch,
    "freehire": freehire.fetch,
    "ubb": ubb.fetch,
    **companies.SOURCES,
    "indeed": indeed.fetch,
}
if config.LINKEDIN:
    SOURCES["linkedin"] = linkedin.fetch
# Read over plain HTTP: they run beside the ones that share the one browser window.
NO_BROWSER = {"remotive", "remoteok", "jobicy", "arbeitnow", "himalayas", "testdevjobs", "freehire", "ubb"}
# These only read the first pages of their results, so a job they no longer return isn't necessarily closed.
PARTIAL = {"himalayas", "indeed", "linkedin", "mhp"}
