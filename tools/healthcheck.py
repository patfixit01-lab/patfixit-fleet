#!/usr/bin/env python3
"""A report of this server: what works and what doesn't. It reads only and changes nothing."""
import hashlib
import http.client
import json
import os
import pwd
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# With sudo it is still the home of the person who asked.
HOME = Path(pwd.getpwnam(os.environ["SUDO_USER"]).pw_dir) if os.environ.get("SUDO_USER") else Path.home()
LOCAL = HOME / "patfixit" / "patfixit.sh"
FLEETS = Path("/usr/local/lib/patfixit-fleet/patfixit.sh")
# As in patfixit.sh: these keep nothing worth restoring.
NOTHING_TO_RESTORE = {"it-tools", "dozzle", "glances", "homepage", "cadvisor", "watchtower", "filerise", "kuku-relay"}


@dataclass
class Finding:
    level: str  # ok, warn or broken
    area: str
    text: str


def judge(kind: str, value: str) -> str:
    """How bad is it? Returns "ok", "warn" or "broken".

    kind "disk": value is the percent of / that is used, such as "3".
    kind "memory": value is the percent of memory that is still available, such as "60".
    kind "firewall": value is "yes" when UFW is on, otherwise "no".
    kind "backup": value is the age of the newest good backup in hours.
    """
    if kind == "disk":
        return "broken" if int(value) >= 90 else "warn" if int(value) >= 80 else "ok"
    if kind == "memory":
        return "broken" if int(value) < 5 else "warn" if int(value) < 10 else "ok"
    if kind == "backup":  # nightly with some slack, then up to a week
        return "ok" if int(value) <= 26 else "warn" if int(value) <= 168 else "broken"
    return "ok" if value == "yes" else "warn"  # firewall


def command(*args: str) -> list[str]:
    done = subprocess.run(args, capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise OSError(done.stderr.strip() or f"{args[0]} failed")
    return done.stdout.splitlines()


def containers(lines: list[str]) -> list[Finding]:
    found = []
    for c in map(json.loads, lines):
        bad = c["State"] != "running" or "(unhealthy)" in c["Status"]
        done = c["Status"].startswith("Exited (0)")  # a finished job, or an app that someone stopped
        level = "warn" if done else "broken" if bad else "warn" if "(health: starting)" in c["Status"] else "ok"
        found.append(Finding(level, "container", f"{c['Names']}: {c['Status']}"))
    return found or [Finding("warn", "container", "There are no containers.")]


def published(lines: list[str]) -> list[tuple[str, int]]:
    """Where to knock for every published TCP port."""
    found = set()
    for c in map(json.loads, lines):
        for address, first, last in re.findall(r"(\S+):(\d+)(?:-(\d+))?->[\d-]+/tcp", c["Ports"]):
            found |= {(address.strip("[]"), n) for n in range(int(first), int(last or first) + 1)}
    found -= {("::", n) for address, n in found if address == "0.0.0.0"}  # the same port, once is enough
    here = {"0.0.0.0": "127.0.0.1", "::": "::1"}
    return sorted({(here.get(address, address), n) for address, n in found}, key=lambda x: (x[1], x[0]))


def port(host: str, number: int, timeout: float = 4) -> Finding:
    where = f"{host}:{number}"
    try:
        socket.create_connection((host, number), timeout).close()
    except OSError as e:
        return Finding("broken", "port", f"{where} doesn't answer: {e}")
    web = http.client.HTTPConnection(host, number, timeout=timeout)
    try:
        web.request("GET", "/")
        status = web.getresponse().status
        return Finding("warn" if status >= 500 else "ok", "port", f"{where} answers (HTTP {status})")
    except (OSError, http.client.HTTPException):
        return Finding("ok", "port", f"{where} is open (not a plain web page)")
    finally:
        web.close()


def docker() -> list[Finding]:
    try:
        lines = command("docker", "ps", "-a", "--format", "{{json .}}")
    except (OSError, subprocess.SubprocessError) as e:
        return [Finding("broken", "container", f"I can't ask Docker: {e}")]
    return containers(lines) + [port(*where) for where in published(lines)]


def app_folders(projects: list[dict]) -> dict[str, Path]:
    """Which PatFixIt folder holds each app. There can be more than one folder."""
    found = {}
    for p in projects:
        compose = Path(p["ConfigFiles"].split(",")[0])
        if compose.parts[-4:-2] == ("patfixit", "data"):
            found[p["Name"]] = compose.parents[2]
    return found


def backup_age(folder: Path, names: list[str], app: str) -> int | None:
    """Hours since the newest archive whose manifest has a good copy of the app."""
    for name in names:
        try:
            lines = (folder / f"{name}.manifest").read_text().splitlines()
        except FileNotFoundError:
            continue
        failed = re.compile(rf"live={re.escape(app)}|dump_failed=patfixit_{re.escape(app)}(_.*)?")
        if f"data={app}" in lines and not any(failed.fullmatch(line) for line in lines):
            return int((time.time() - (folder / name).stat().st_mtime) / 3600)
    return None


def backups(apps: dict[str, Path]) -> list[Finding]:
    """Age only. Whether an archive restores is for patfixit.sh to verify."""
    found = []
    for base in sorted(set(apps.values())):
        mine = sorted(a for a, b in apps.items() if b == base and a not in NOTHING_TO_RESTORE)
        if not mine:
            continue
        folder = base / "backups"
        try:
            names = sorted((n for n in os.listdir(folder) if n.startswith("patfixit_") and n.endswith(".tar.gz")),
                           reverse=True)
            ages = {a: backup_age(folder, names, a) for a in mine}
        except FileNotFoundError:
            ages = dict.fromkeys(mine)
        except PermissionError:
            found.append(Finding("warn", "backup", f"{len(mine)} apps in {base} not checked: "
                                 "run sudo ~/.local/bin/healthcheck"))
            continue
        levels: dict[str, list[str]] = {}
        for app, hours in ages.items():
            level = "broken" if hours is None else judge("backup", str(hours))
            old = "" if level == "ok" else " (no backup)" if hours is None else f" ({hours // 24} days)"
            levels.setdefault(level, []).append(app + old)
        found += [Finding(level, "backup", f"{base}: {', '.join(some)}") for level, some in levels.items()]
    return found


def all_backups() -> list[Finding]:
    try:
        projects = json.loads("".join(command("docker", "compose", "ls", "-a", "--format", "json")))
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return [Finding("warn", "backup", f"not checked: {e}")]
    return backups(app_folders(projects))


def installer(local: Path, fleets: Path) -> Finding:
    try:
        same = len({hashlib.sha256(p.read_bytes()).hexdigest() for p in (local, fleets)}) == 1
    except OSError as e:
        return Finding("warn", "installer", f"not checked: {e}")
    return Finding("ok" if same else "warn", "installer",
                   "Fleet and this server use the same patfixit.sh" if same else
                   "Fleet installs from a different patfixit.sh than the one here")


def machine() -> list[Finding]:
    disk = shutil.disk_usage("/")
    used = round(100 * disk.used / disk.total)
    found = [Finding(judge("disk", str(used)), "disk", f"{used}% of / is used")]
    try:
        memory = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        free = round(100 * int(memory["MemAvailable"].split()[0]) / int(memory["MemTotal"].split()[0]))
        found.append(Finding(judge("memory", str(free)), "memory", f"{free}% of memory is available"))
        on = "yes" if "ENABLED=yes" in Path("/etc/ufw/ufw.conf").read_text() else "no"
        found.append(Finding(judge("firewall", on), "firewall", f"UFW enabled: {on}"))
    except (OSError, KeyError) as e:
        found.append(Finding("warn", "machine", f"not checked: {e}"))
    try:
        listening = [line.split()[3] for line in command("ss", "-tlnH")]
        everywhere = sorted({int(a.rsplit(":", 1)[1]) for a in listening
                             if a.rsplit(":", 1)[0] in ("0.0.0.0", "[::]", "*")})
        found.append(Finding("ok", "network", f"open on all addresses: {', '.join(map(str, everywhere))}"))
        if 3389 in everywhere:
            found.append(Finding("warn", "network", "remote desktop (3389) is open on all addresses"))
    except (OSError, subprocess.SubprocessError) as e:
        found.append(Finding("warn", "network", f"not checked: {e}"))
    return found


def run(findings: list[Finding]) -> int:
    for f in sorted(findings, key=lambda f: ("broken", "warn", "ok").index(f.level)):
        print(f"{f.level.upper():6} {f.area}: {f.text}")
    count = {level: sum(f.level == level for f in findings) for level in ("broken", "warn", "ok")}
    print(f"{count['broken']} broken, {count['warn']} warnings, {count['ok']} ok")
    return 1 if count["broken"] else 0


def main() -> int:
    return run(docker() + machine() + all_backups() + [installer(LOCAL, FLEETS)])


if __name__ == "__main__":
    sys.exit(main())
