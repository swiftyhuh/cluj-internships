from .. import config
from . import companies, freehire, indeed, linkedin, remote_boards, ro_boards, testdevjobs, ubb

SOURCES = {
    **indeed.SOURCES,  # first, so that its second look is as far from it as possible
    **remote_boards.SOURCES,
    **ro_boards.SOURCES,
    **testdevjobs.SOURCES,
    **freehire.SOURCES,
    **ubb.SOURCES,
    **companies.SOURCES,
    **linkedin.SOURCES,
}
for name, on in (("linkedin", config.LINKEDIN), ("bestjobs", config.BESTJOBS)):
    if not on:
        del SOURCES[name]
