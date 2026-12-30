from .. import config
from . import big_systems, companies, freehire, indeed, job_systems, linkedin, remote_boards, ro_boards, siemens, testdevjobs, ubb, utcn

SOURCES = {
    **indeed.SOURCES,  # first, so that its second look is as far from it as possible
    **remote_boards.SOURCES,
    **ro_boards.SOURCES,
    **testdevjobs.SOURCES,
    **freehire.SOURCES,
    **ubb.SOURCES,
    **utcn.SOURCES,
    **job_systems.SOURCES,
    **big_systems.SOURCES,
    **siemens.SOURCES,
    **companies.SOURCES,
    **linkedin.SOURCES,
}
for name, on in (("linkedin", config.LINKEDIN), ("bestjobs", config.BESTJOBS)):
    if not on:
        del SOURCES[name]
