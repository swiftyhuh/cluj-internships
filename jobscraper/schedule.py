"""Automatic scans, as systemd timers of the user: the website is only open now and then, so it can't start them itself.
Nothing is installed until the user turns them on in Settings. Log: journalctl --user -u internships-scan -u internships-quick"""
import subprocess
import sys
from pathlib import Path

from .config import ROOT

UNITS = Path.home() / ".config/systemd/user"
TIMERS = ["internships-scan.timer", "internships-quick.timer"]

SERVICE = """[Unit]
Description=Internships: {what}

[Service]
Type=oneshot
WorkingDirectory={root}
# offline, every site would fail: wait for the internet, but after an hour try anyway
ExecStartPre=-timeout 1h /bin/sh -c 'until getent hosts freehire.me >/dev/null; do sleep 30; done'
ExecStart="{python}" -u -m jobscraper {args}
"""
# Persistent: a time missed because the computer was off is made up for at the next login
TIMER = """[Unit]
Description=Internships: {what}

[Timer]
OnCalendar=*-*-* {hours}:{minute}:00
RandomizedDelaySec=5min
Persistent=true

[Install]
WantedBy=timers.target
"""


def units(scan_at: str, quick: int) -> dict[str, str]:
    """File name -> text. quick: scans a day; the main scan is one of them, the others are small and spread evenly after it, but three
    are 6 hours apart: 13:00, 19:00 and 01:00, with the night free."""
    if not scan_at:
        return {}
    hour, minute = scan_at.split(":")
    apart = 6 if quick == 3 else 24 // quick
    place = {"root": str(ROOT).replace("%", "%%"), "python": sys.executable.replace("%", "%%")}
    main = {"what": "the main scan of the day", "args": "--wait", "hours": hour, "minute": minute}
    small = {"what": "a small scan between two main ones", "args": "--small", "minute": minute,
             "hours": ",".join(sorted(f"{(int(hour) + i * apart) % 24:02d}" for i in range(1, quick)))}
    return {f"{name}.{kind}": text.format(**place, **values)
            for name, values in (("internships-scan", main), ("internships-quick", small)) if values["hours"]
            for kind, text in (("service", SERVICE), ("timer", TIMER))}


def _systemctl(*args: str) -> None:
    try:
        r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError("automatic scans need systemd, which didn't answer") from e
    if r.returncode:
        raise ValueError(f"systemd refused: {r.stderr.strip()[:200]}")


def apply(scan_at: str, quick: int) -> None:
    """Make the timers match the settings. Raises ValueError if systemd can't."""
    wanted = units(scan_at, quick)
    old = [t for t in TIMERS if (UNITS / t).exists()]
    if not wanted and not old:
        return
    if gone := [t for t in old if t not in wanted]:
        _systemctl("disable", "--now", *gone)
    for name in [n for t in TIMERS for n in (t, t.replace(".timer", ".service"))]:
        if name in wanted:
            UNITS.mkdir(parents=True, exist_ok=True)
            (UNITS / name).write_text(wanted[name])
        else:
            (UNITS / name).unlink(missing_ok=True)
    _systemctl("daemon-reload")
    if on := [t for t in TIMERS if t in wanted]:
        _systemctl("enable", *on)
        _systemctl("restart", *on)  # a timer already running keeps its old time otherwise
