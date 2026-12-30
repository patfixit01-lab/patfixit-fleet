#!/usr/bin/env python3
"""Talk to PatFixIt Fleet from the command line, with an API token. See docs/API.md."""
import argparse
import http.client
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT = Path.home() / ".config" / "patfixit" / "fleet.env"


class FleetError(Exception):
    """Something to tell the person, in one sentence."""


@dataclass
class Config:
    url: str
    token: str = field(repr=False)  # never in a traceback or a log
    ca: Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any) -> None:  # a redirect would carry the token along
        return None


def load_config(path: Path) -> Config:
    if not path.is_file():
        raise FleetError(f"Make {path} with the lines FLEET_URL= and FLEET_TOKEN=, then: chmod 600 {path}")
    if path.stat().st_mode & 0o077:
        raise FleetError(f"Others can read {path}. Fix it with: chmod 600 {path}")
    values = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
    url, token = values.get("FLEET_URL", "").strip().rstrip("/"), values.get("FLEET_TOKEN", "").strip()
    if not url.startswith("https://"):
        raise FleetError(f"FLEET_URL in {path} must start with https://")
    if not token:
        raise FleetError(f"FLEET_TOKEN is missing in {path}")
    ca = path.parent / "fleet-ca.crt"
    if not ca.is_file():
        raise FleetError(f"Copy Fleet's certificate to {ca}")
    return Config(url, token, ca)


def request(cfg: Config, method: str, path: str, body: dict | None = None) -> Any:
    try:
        context = ssl.create_default_context(cafile=str(cfg.ca))
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context), NoRedirect())
        req = urllib.request.Request(
            f"{cfg.url}/api/v1{path}", method=method, data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {cfg.token}", "Content-Type": "application/json"})
        with opener.open(req, timeout=20) as answer:
            data = answer.read()
        return json.loads(data) if data else None
    except urllib.error.HTTPError as e:
        try:
            message = json.loads(e.read())["message"]
        except (ValueError, KeyError, TypeError):
            message = f"Fleet answered {e.code}."
        raise FleetError(message) from None
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ssl.SSLError):
            raise FleetError(f"Fleet's certificate was refused, nothing was sent: {reason}") from None
        if method == "POST" and not isinstance(e, urllib.error.URLError):  # it was sent, only the answer is missing
            raise FleetError("Fleet didn't answer. The action may have started: look in Fleet before you try again."
                             ) from None
        raise FleetError(f"I can't reach Fleet at {cfg.url}: {reason}") from None
    except http.client.HTTPException:
        raise FleetError("The answer broke off. Look in Fleet before you try an action again.") from None
    except ValueError:
        raise FleetError("Fleet's answer or your settings make no sense.") from None


def resolve(rows: list[dict], name: str, server: str | None) -> dict:
    """The one container that was meant. An exact name wins over patfixit_NAME."""
    there = [r for r in rows if r.get("kind") == "container" and (server is None or r["host"] == server)]
    found = [r for r in there if r["name"] == name] or [r for r in there if r["name"] == f"patfixit_{name}"]
    if not found:
        raise FleetError(f"No container called {name}. Try: fleet apps")
    if len(found) > 1:
        raise FleetError(f"{name} is on several servers ({', '.join(r['host'] for r in found)}). Add --server NAME.")
    return found[0]


def status(cfg: Config, args: argparse.Namespace) -> int:
    for h in request(cfg, "GET", "/hosts"):
        state = "online" if h["online"] else "OFFLINE"
        running = "containers not read yet" if h["containers_total"] is None else (
            f"{h['containers_running']}/{h['containers_total']} containers running")
        print(f"{h['name']}: {state}, {running}, {len(h['problems'])} problems")
    return 0


def apps(cfg: Config, args: argparse.Namespace) -> int:
    for r in request(cfg, "GET", "/running"):
        print(f"{r['host']}: {r['name']}  {r['state']} {r['health']}".rstrip())
    return 0


def problems(cfg: Config, args: argparse.Namespace) -> int:
    order = {"critical": 0, "warning": 1, "info": 2}
    found = [(h["name"], p) for h in request(cfg, "GET", "/hosts") for p in h["problems"]]
    for host, p in sorted(found, key=lambda x: order.get(x[1]["level"], 0)):
        print(f"{host}: {p['level']}: {p['text']}")
        if p.get("action") in ("container.start", "container.restart"):  # what a token can do
            print(f"  Fleet suggests: fleet {p['action'].split('.')[1]} {p['target']}")
        elif p.get("action"):
            print("  Fleet can fix this from the Fleet page.")
    if not found:
        print("Nothing needs you.")
    return 0


def logs(cfg: Config, args: argparse.Namespace) -> int:
    r = resolve(request(cfg, "GET", "/running"), args.name, args.server)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", r["name"]):
        raise FleetError("That container has a name I won't put in an address.")
    print(request(cfg, "GET", f"/hosts/{r['host_id']}/containers/{r['name']}/logs?lines={args.lines}")["text"])
    return 0


def wait(cfg: Config, op_id: str, timeout: float = 180) -> dict:
    """Ask until the action is over. Fleet runs it once, also when this gives up."""
    if not re.fullmatch(r"[A-Za-z0-9]+", op_id):
        raise FleetError("Fleet's answer makes no sense.")
    until = time.monotonic() + timeout
    while True:
        try:
            op = request(cfg, "GET", f"/operations/{op_id}")
        except FleetError as e:
            raise FleetError(f"The action was started, but I lost sight of it. Look in Fleet before you try again. {e}"
                             ) from None
        if op["status"] in ("succeeded", "failed", "unknown"):
            return op
        if time.monotonic() > until:
            raise FleetError("Still running. Look in Fleet before you try again.")
        time.sleep(1)


def report(what: str, op: dict) -> int:
    print(f"{what}: {op['status']}. {op.get('note', '')}".rstrip())
    if op["status"] == "unknown":
        print("The connection was lost. Look at the server before you try again.")
    return 0 if op["status"] == "succeeded" else 1


def act(cfg: Config, args: argparse.Namespace) -> int:
    r = resolve(request(cfg, "GET", "/running"), args.name, args.server)
    op = request(cfg, "POST", f"/hosts/{r['host_id']}/operations",
                 {"action": f"container.{args.command}", "target": r["name"]})
    return report(f"{args.command} {r['name']} on {r['host']}", wait(cfg, op["id"]))


def backup(cfg: Config, args: argparse.Namespace) -> int:
    ids = [h["id"] for h in request(cfg, "GET", "/hosts") if h["control"] and h["status"] == "active"]
    if not ids:
        raise FleetError("No server allows actions. Connect it again with control.")
    worst = 0
    for op in request(cfg, "POST", "/operations", {"action": "apps.backup", "host_ids": ids}):
        if "error" in op:
            print(f"server {op['host_id']}: not started. {op['error']}")
            worst = 1
        else:
            worst |= report(f"backup on {op['host']}", wait(cfg, op["id"], timeout=1800))
    return worst


def install(cfg: Config, args: argparse.Namespace) -> int:
    print(f"A token can't install apps. Open {cfg.url}, go to Install apps, choose {args.name} "
          "and type a new code from your authenticator app.")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fleet", description="PatFixIt Fleet from the command line.")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="all servers").set_defaults(run=status)
    commands.add_parser("apps", help="all containers").set_defaults(run=apps)
    commands.add_parser("problems", help="what needs a look").set_defaults(run=problems)
    one = commands.add_parser("logs", help="last lines of one container")
    one.add_argument("name")
    one.add_argument("--lines", type=int, default=100)
    one.add_argument("--server")
    one.set_defaults(run=logs)
    for verb in ("start", "restart"):
        c = commands.add_parser(verb, help=f"{verb} one container")
        c.add_argument("name")
        c.add_argument("--server")
        c.set_defaults(run=act)
    commands.add_parser("backup", help="back up the apps on all servers").set_defaults(run=backup)
    c = commands.add_parser("install", help="where to approve a new app")
    c.add_argument("name")
    c.set_defaults(run=install)
    return p


def main(argv: list[str], config: Path = DEFAULT) -> int:
    args = parser().parse_args(argv)
    try:
        return args.run(load_config(config), args)
    except FleetError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
