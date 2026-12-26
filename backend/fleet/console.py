"""The command line of the dashboard. It is not a shell.

A typed line is compared with a short list and turned into the name of a view or an action. The text itself is never
sent to a server. Views only look, and run at once. For an action the page asks first and then starts it like a button
does, so that rights, one-time codes and the activity list are the same everywhere.
"""
import re
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, ValidationError

from . import audit, poller
from .auth import ROLES, Db, Reader, client_ip, problem
from .operations import ACTIONS, KEEP_OUTPUT, ask_once, controlled, newest, plain, suits
from .reports import Strict, Text
from .servers import platform_of

router = APIRouter(prefix="/api/v1")
LINES, MOST_LINES = 100, 2000
# Whether the view needs a name. The same list as in agent/act.py.
VIEWS = {"hostname": "", "uptime": "", "df": "", "free": "", "docker.ps": "", "docker.stats": "",
         "docker.logs": "container", "docker.inspect": "container", "service.list": "", "service.failed": "",
         "service.status": "service", "service.logs": "service"}
NAME = r"[A-Za-z0-9][A-Za-z0-9@:_.-]{0,127}"
FIXED = {
    "hostname": "hostname", "uptime": "uptime", "df": "df", "df -h": "df", "free": "free", "free -h": "free",
    "docker ps": "docker.ps", "docker ps -a": "docker.ps", "docker stats": "docker.stats",
    "docker stats --no-stream": "docker.stats", "systemctl": "service.list", "systemctl list-units": "service.list",
    "systemctl --failed": "service.failed",
    "reboot": "host.reboot", "systemctl reboot": "host.reboot", "poweroff": "host.poweroff",
    "systemctl poweroff": "host.poweroff", "patfixit diagnose": "host.diagnose", "patfixit cleanup": "host.cleanup",
    "patfixit backup": "apps.backup", "patfixit update": "apps.update", "patfixit update --check": "apps.check",
}
NAMED = {
    "docker start": "container.start", "docker stop": "container.stop", "docker restart": "container.restart",
    "docker inspect": "docker.inspect", "docker logs": "docker.logs", "systemctl status": "service.status",
    "systemctl start": "service.start", "systemctl stop": "service.stop", "systemctl restart": "service.restart",
    "journalctl -u": "service.logs", "patfixit deploy": "app.deploy", "patfixit update": "app.update",
    "patfixit remove": "app.remove",
}
WINDOWS_NAME = r"[A-Za-z0-9][A-Za-z0-9_.$ -]{0,99}"  # such as MSSQL$SQLEXPRESS
# PowerShell doesn't care about capital letters.
WINDOWS_FIXED = {"get-service": "service.list", "restart-computer": "host.reboot", "stop-computer": "host.poweroff"}
WINDOWS_NAMED = {"get-service": "service.status", "start-service": "service.start", "stop-service": "service.stop",
                 "restart-service": "service.restart"}
HELP = [
    ("docker ps", "All containers"), ("docker stats", "CPU and memory of containers"),
    ("docker logs --tail 100 NAME", "Messages of a container"), ("docker inspect NAME", "Ports, networks and folders"),
    ("docker restart NAME", "Also start and stop"), ("systemctl list-units", "Running services"),
    ("systemctl --failed", "Services with an error"), ("systemctl status NAME", "State of a service"),
    ("systemctl restart NAME", "Also start and stop"), ("journalctl -u NAME -n 100", "Messages of a service"),
    ("df -h", "Disks"), ("free -h", "Memory"), ("uptime", "Load and running time"), ("hostname", "Name of the server"),
    ("patfixit update --check", "Look for new versions of apps"), ("patfixit update NAME", "Also deploy and remove"),
    ("patfixit backup", "Back up apps"), ("patfixit diagnose", "Check-up"), ("reboot", "Also poweroff"),
    ("Get-Service NAME", "Windows: also Start-, Stop- and Restart-Service"),
    ("Restart-Computer", "Windows: also Stop-Computer"),
]


class NotOnTheList(Exception):
    pass


@dataclass(frozen=True)
class View:
    name: str
    target: str = ""
    lines: int = LINES


@dataclass(frozen=True)
class Change:
    action: str
    target: str = ""


def read(line: str, windows: bool = False) -> View | Change:
    """What a line means, or NotOnTheList."""
    if not re.fullmatch(r"[A-Za-z0-9@:_.$ -]+" if windows else r"[A-Za-z0-9@:_. -]+", line):
        raise NotOnTheList
    words = line.split()
    if words[:1] == ["sudo"]:
        words = words[1:]
    lines = LINES
    if words[:2] in (["docker", "logs"], ["journalctl", "-u"]):
        for option in ("--tail", "-n"):
            if option in words[2:]:
                i = words.index(option, 2)
                number = words[i + 1] if i + 1 < len(words) else ""
                if not re.fullmatch(r"[0-9]{1,6}", number) or int(number) < 1:
                    raise NotOnTheList
                lines = min(int(number), MOST_LINES)
                words = words[:i] + words[i + 2:]
                break
    name, target = FIXED.get(" ".join(words), ""), ""
    if not name and len(words) == 3 and re.fullmatch(NAME, words[2]):
        name, target = NAMED.get(" ".join(words[:2]), ""), words[2]
    if windows:
        rest = 1 if words and words[0].lower() in WINDOWS_NAMED else 2
        first = " ".join(words[:rest])
        named = WINDOWS_NAMED.get(first.lower(), "") if rest == 1 else NAMED.get(first, "")
        name = name or (WINDOWS_FIXED.get(words[0].lower(), "") if len(words) == 1 else "")
        if named.startswith("service.") and re.fullmatch(WINDOWS_NAME, " ".join(words[rest:])):
            name, target = named, " ".join(words[rest:])
    if not name:
        raise NotOnTheList
    if not windows and target and name.startswith("service.") and not target.endswith(".service"):
        target += ".service"
    return View(name, target, lines) if name in VIEWS else Change(name, target)


class Line(BaseModel):
    line: str = Field(max_length=300)


class Unit(Strict):
    name: Text
    description: Text = ""
    active: Text
    sub: Text
    safe: bool  # false: the server or Fleet needs it, so it can't be stopped


class Units(Strict):
    services: list[Unit] = Field(max_length=500)


@router.get("/console")
def commands(c: Reader) -> list[dict[str, str]]:
    return [{"command": command, "what": what} for command, what in HELP]


@router.post("/hosts/{host_id}/console")
def run(host_id: int, body: Line, c: Reader, request: Request, db: Db) -> dict[str, Any]:
    h = controlled(db, host_id, c)
    try:
        found = read(body.line, platform_of(h) == "windows")
    except NotOnTheList:
        # Not what was typed: that can be a password in the wrong window.
        audit.write(db, c.name, client_ip(request), "command.run", f"{h.name}: not on the list", "refused")
        db.commit()
        raise problem(422, "not_on_the_list", "Fleet doesn't run this command. Open the list to see what it knows."
                      ) from None
    if isinstance(found, Change):
        suits(h, found.action)
        a = ACTIONS[found.action]
        if ROLES.index(c.role) < ROLES.index(a.role):
            raise problem(403, "not_allowed", f"This needs the role {a.role}.")
        return {"kind": "action", "action": found.action, "target": found.target, "label": a.label}
    newest(h)
    t = poller.target_of(h)
    audit.write(db, c.name, client_ip(request), "command.run", f"{h.name}: {found.name} {found.target}".strip())
    db.commit()  # written down before it runs, and the database stays free while the server thinks
    answer = ask_once(t, do="view", name=found.name, target=found.target, lines=found.lines)
    code = answer.get("exit")
    return {"kind": "output", "text": plain(str(answer.get("text", "")))[-KEEP_OUTPUT:],
            "exit": code if isinstance(code, int) else None}


@router.get("/hosts/{host_id}/services")
def services(host_id: int, c: Reader, db: Db) -> list[dict[str, Any]]:
    h = controlled(db, host_id, c)
    newest(h)
    t = poller.target_of(h)
    db.rollback()
    try:
        found = Units.model_validate(ask_once(t, do="services"))
    except ValidationError:
        raise problem(502, "server_says", "The server's answer makes no sense.") from None
    return [u.model_dump() for u in found.services]
