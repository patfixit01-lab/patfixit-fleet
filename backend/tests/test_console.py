"""The command line, everything that runs on all servers, services, and the small things around joining."""
import asyncio
import importlib.util
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select

from fleet import console, operations, poller, servers
from fleet.auth import now
from fleet.models import AuditEntry, Host
from fleet.reports import ContainerReport

from .test_control import act, end_all, go, new_id, pi  # noqa: F401  (act and pi are fixtures)
from .test_servers import CONTAINERS, join, report  # noqa: F401

AGENT = Path(__file__).parents[1] / "fleet" / "agent"


def load(name):
    spec = importlib.util.spec_from_file_location(name, AGENT / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------- The program on a server
def test_views_run_and_say_how_they_ended(act):  # noqa: F811
    a = act(do="view", name="uptime", target="", lines=100)
    assert a["exit"] == 0 and "load" in a["text"]
    assert "--tail 50 " in act(do="view", name="docker.logs", target="web", lines=50)["text"]


@pytest.mark.parametrize("body", [
    {"name": "shell", "target": "", "lines": 100}, {"name": ["uptime"], "target": "", "lines": 100},
    {"name": "uptime", "target": "x", "lines": 100}, {"name": "docker.logs", "target": "", "lines": 100},
    {"name": "docker.logs", "target": "-f", "lines": 100}, {"name": "docker.logs", "target": "abc123", "lines": 100},
    {"name": "docker.logs", "target": "web", "lines": 0}, {"name": "docker.logs", "target": "web", "lines": 2001},
    {"name": "docker.logs", "target": "web", "lines": True}, {"name": "docker.logs", "target": "web", "lines": "5"},
    {"name": "service.logs", "target": "nothing-here.service", "lines": 100},
    {"name": "service.status", "target": "../x.service", "lines": 100},
])
def test_views_take_nothing_else(act, body):  # noqa: F811
    assert "error" in act(do="view", **body)


@pytest.mark.parametrize("name", ["ssh.service", "sshd.service", "docker.service", "containerd.service",
                                  "systemd-networkd.service", "NetworkManager.service", "dbus.service",
                                  "networking.service", "user@1000.service", "tailscaled.service"])
def test_services_that_fleet_or_the_server_needs_are_never_stopped(act, name):  # noqa: F811
    assert "needs this service" in act(do="start", op=new_id(), action="service.stop", target=name)["error"]


def test_a_stopped_service_stays_on_the_list(act):  # noqa: F811
    """systemd forgets a stopped service that isn't enabled. It could never be started again from the page."""
    fake = act.path / "bin" / "systemctl"
    fake.write_text("""#!/bin/bash
case "$1" in
  list-units) echo "nginx.service loaded active running A web server"; echo "gone.service not-found inactive dead x" ;;
  list-unit-files) printf '%s\\n' "nginx.service enabled enabled" "mine.service disabled enabled" \\
      "getty@.service enabled enabled" "part.service static -" "off.service masked enabled" "dbus-x.service alias -" ;;
esac
""")
    fake.chmod(0o755)
    found = act(do="services")["services"]
    assert [(u["name"], u["active"]) for u in found] == [
        ("mine.service", "inactive"), ("nginx.service", "active"), ("part.service", "inactive")]


def test_no_view_shows_environment_variables():
    whole = json.dumps(load("act").VIEWS)
    assert "{{json .Config}}" not in whole and "Env" not in whole and ".Args" not in whole and "Labels" not in whole


def test_apps_outside_docker_are_found():
    c = load("collect")
    ss = ('LISTEN 0 4096 0.0.0.0:32400 0.0.0.0:* users:(("Plex",pid=10,fd=3))\n'
          'LISTEN 0 4096 [::]:32400 [::]:* users:(("Plex",pid=10,fd=4))\n'
          'LISTEN 0 4096 127.0.0.1:631 0.0.0.0:* users:(("cupsd",pid=11,fd=3))\n'
          'LISTEN 0 4096 *:80 *:* users:(("nginx",pid=12,fd=6),("nginx",pid=13,fd=6))\n'
          'LISTEN 0 4096 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=14,fd=3))\n'
          'LISTEN 0 4096 0.0.0.0:8080 0.0.0.0:* users:(("docker-proxy",pid=15,fd=3))\n'
          'LISTEN 0 4096 0.0.0.0:9000 0.0.0.0:* users:(("app",pid=16,fd=3))\n'
          'LISTEN 0 4096 0.0.0.0:9001 0.0.0.0:*\n')
    groups = {10: "0::/system.slice/plexmediaserver.service\n", 11: "0::/system.slice/cups.service\n",
              12: "0::/system.slice/nginx.service\n", 13: "0::/system.slice/nginx.service\n",
              14: "0::/system.slice/ssh.service\n", 15: "0::/system.slice/docker.service\n",
              16: "0::/system.slice/docker-abc.scope/system.slice/inner.service\n"}
    assert c.listening(ss, groups.get) == {"plexmediaserver.service": [32400], "nginx.service": [80]}


def test_a_report_from_an_older_program_still_counts():
    r = ContainerReport.model_validate({"docker": "ok", "containers": []})
    assert r.services == []


# -------------------------------------------------------------- Reading a line
@pytest.mark.parametrize(("line", "name", "target", "lines"), [
    ("hostname", "hostname", "", 100), ("uptime", "uptime", "", 100), ("df -h", "df", "", 100),
    ("free -h", "free", "", 100), ("docker ps", "docker.ps", "", 100), ("  docker   ps -a ", "docker.ps", "", 100),
    ("sudo docker stats --no-stream", "docker.stats", "", 100), ("docker logs web", "docker.logs", "web", 100),
    ("docker logs --tail 50 web", "docker.logs", "web", 50), ("docker logs -n 9999 web", "docker.logs", "web", 2000),
    ("docker inspect web", "docker.inspect", "web", 100),
    ("systemctl status nginx", "service.status", "nginx.service", 100),
    ("systemctl list-units", "service.list", "", 100), ("systemctl --failed", "service.failed", "", 100),
    ("journalctl -u nginx -n 20", "service.logs", "nginx.service", 20),
])
def test_commands_that_look(line, name, target, lines):
    assert console.read(line) == console.View(name, target, lines)


@pytest.mark.parametrize(("line", "action", "target"), [
    ("docker restart web", "container.restart", "web"), ("docker stop web", "container.stop", "web"),
    ("sudo systemctl restart nginx", "service.restart", "nginx.service"),
    ("systemctl stop nginx.service", "service.stop", "nginx.service"), ("reboot", "host.reboot", ""),
    ("poweroff", "host.poweroff", ""), ("patfixit update --check", "apps.check", ""),
    ("patfixit update", "apps.update", ""), ("patfixit update jellyfin", "app.update", "jellyfin"),
    ("patfixit deploy ntfy", "app.deploy", "ntfy"), ("patfixit backup", "apps.backup", ""),
])
def test_commands_that_change_something(line, action, target):
    assert console.read(line) == console.Change(action, target)


@pytest.mark.parametrize("line", [
    "", "bash", "docker", "docker rm web", "docker exec web sh", "docker run x", "docker system prune", "rm -rf /",
    "docker ps; id", "docker ps && id", "docker logs web | sh", "docker logs $(id)", "docker logs `id`",
    "docker logs -f web",
    "docker logs a b", "docker logs --tail x web", "docker logs --since 1h web",
    "docker inspect -f {{.Config.Env}} web",
    "docker -H tcp://x ps", "docker restart web\nid", "systemctl status -H x", "systemctl disable nginx",
    "systemctl status ../x",
    "journalctl", "journalctl -u nginx --vacuum-size 1", "uptime -x", "sudo", "sudo -u x uptime", "ufw disable",
    "docker volume rm x", "docker stop web db", "patfixit purge x", "UPTIME=1 uptime", "docker logs 'we b'",
    "docker logs 'web",
])
def test_everything_else_is_refused(line):
    with pytest.raises(console.NotOnTheList):
        console.read(line)


def test_lists_of_views_are_the_same():
    assert {v: bool(t) for v, t in console.VIEWS.items()} == {k: bool(v[0]) for k, v in load("act").VIEWS.items()}


# ------------------------------------------------------------------------- API
@pytest.fixture
def told(monkeypatch, pi, db):  # noqa: F811
    """What the server was asked. It runs the newest program."""
    asked = []

    def answer(t, seconds=45, **body):
        asked.append(body)
        return {"v": 1, "text": "a\x1b[31mred\x1b[0m\n", "exit": 0}
    monkeypatch.setattr(operations, "ask_once", answer)
    monkeypatch.setattr(console, "ask_once", answer)
    h = db.get(Host, 1)
    h.system, h.seen_at = {"disks": [], "agent": servers.AGENT_VERSION}, now()
    db.commit()
    return asked


def line(b, text, host=1):
    return b.call("POST", f"/hosts/{host}/console", {"line": text})


def test_looking_runs_at_once_and_is_written_down(admin, told, db):
    r = line(admin, "docker logs --tail 20 web").json()
    assert (r["kind"], r["text"], r["exit"]) == ("output", "ared\n", 0)
    assert told == [{"do": "view", "name": "docker.logs", "target": "web", "lines": 20}]
    e = [e for e in db.scalars(select(AuditEntry)) if e.action == "command.run"]
    assert [(x.actor, x.target) for x in e] == [("boss", "pi-1: docker.logs web")]


def test_changing_only_comes_back_as_a_question(admin, told):
    r = line(admin, "docker restart web").json()
    assert (r["kind"], r["action"], r["target"]) == ("action", "container.restart", "web")
    assert told == [] and admin.call("GET", "/operations").json() == []


def test_who_may_use_the_command_line(admin, told, add_user):
    viewer, operator = add_user("vic", "viewer", "198.51.100.21"), add_user("otto", "operator", "198.51.100.22")
    assert line(viewer, "uptime").status_code == 403
    assert line(operator, "uptime").status_code == 200
    assert line(operator, "reboot").json()["code"] == "not_allowed"
    assert line(admin, "reboot").json()["action"] == "host.reboot"


def test_unknown_commands_are_refused_without_keeping_what_was_typed(admin, told, db):
    r = line(admin, "hunter2-my-password")
    assert r.status_code == 422 and r.json()["code"] == "not_on_the_list" and told == []
    assert not [e for e in db.scalars(select(AuditEntry)) if "hunter2" in e.target]


def test_old_program_on_the_server_says_what_to_do(admin, told, db):
    h = db.get(Host, 1)
    h.system = {"disks": []}
    db.commit()
    r = line(admin, "uptime")
    assert r.json()["code"] == "old_program" and "Add server" in r.json()["message"] and told == []
    assert go(admin, "service.stop", "nginx.service").json()["code"] == "old_program"
    assert go(admin, "container.restart", "web").status_code == 202  # what it knows still works
    shown = admin.call("GET", "/hosts/1").json()
    assert shown["agent"] == 1 and [p for p in shown["problems"] if p["key"] == "program" and p["level"] == "info"]


def test_look_only_has_no_command_line(admin, join, monkeypatch):  # noqa: F811
    join()
    admin.call("POST", "/hosts/1/approve")
    assert line(admin, "uptime").json()["code"] == "look_only"


def test_everything_that_runs_on_all_servers(admin, join, db, add_user):  # noqa: F811
    for i in (1, 2, 3):
        join(f"198.51.100.{60 + i}", f"pi-{i}")
    for i in (1, 2):
        admin.call("POST", f"/hosts/{i}/approve")
        h = db.get(Host, i)
        h.seen_at, h.system = now() - timedelta(minutes=5 * (i - 1)), {"disks": []}
        h.containers = ContainerReport.model_validate({
            "docker": "ok", "containers": [{"name": f"web{i}", "image": "nginx", "state": "running"}],
            "services": [{"name": "plex.service", "description": "Plex", "ports": [32400]}]}).model_dump()
    db.commit()
    seen = add_user("vic", "viewer").call("GET", "/running").json()
    assert [(x["host"], x["name"], x["kind"], x["online"]) for x in seen] == [
        ("pi-1", "web1", "container", True), ("pi-1", "plex.service", "service", True),
        ("pi-2", "web2", "container", False), ("pi-2", "plex.service", "service", False)]
    assert seen[1]["ports"] == "32400" and seen[0]["address"] == "198.51.100.61"


def test_services_of_a_server(admin, told, monkeypatch, db):
    units = [{"name": "nginx.service", "description": "web\x1b[0m", "active": "active", "sub": "running", "safe": True}]
    monkeypatch.setattr(console, "ask_once", lambda t, seconds=45, **b: {"v": 1, "services": units})
    s = admin.call("GET", "/hosts/1/services").json()
    assert s[0]["name"] == "nginx.service" and "\x1b" not in s[0]["description"] and s[0]["safe"]
    monkeypatch.setattr(console, "ask_once", lambda t, seconds=45, **b: {"v": 1, "services": [{"name": 5}]})
    assert admin.call("GET", "/hosts/1/services").status_code == 502


def test_stopping_a_service_needs_a_new_code(admin, told):
    a = {x["action"]: x for x in admin.call("GET", "/actions").json()}
    assert a["service.stop"]["code"] and not a["service.start"]["code"]


def test_how_many_lines_of_a_log(admin, told):
    assert admin.call("GET", "/hosts/1/containers/web/logs?lines=50").status_code == 200
    assert told[-1] == {"do": "view", "name": "docker.logs", "target": "web", "lines": 50}
    admin.call("GET", "/hosts/1/containers/web/logs")
    assert told[-1] == {"do": "logs", "target": "web"}
    assert admin.call("GET", "/hosts/1/containers/web/logs?lines=99999").status_code == 422


def test_look_now(admin, told, add_user):
    poller.look_again.clear()
    assert add_user("vic", "viewer").call("POST", "/hosts/1/refresh").status_code == 403
    assert admin.call("POST", "/hosts/1/refresh").status_code == 204
    assert poller.look_again == {1}
    poller.look_again.clear()


def test_asking_for_new_numbers_does_not_wait_after_failures(monkeypatch):
    tries = []

    async def dead(t):
        tries.append(1)
        raise poller.Trouble("No answer over SSH.")
    monkeypatch.setattr(poller, "connect", dead)
    monkeypatch.setattr(poller, "save", lambda *a: None)

    async def main():
        t = poller.Target(id=7, name="x", address="", port=1, host_key="", private_key="")
        task = asyncio.create_task(poller.watch(t))
        await asyncio.sleep(0.5)
        assert len(tries) == 1
        poller.try_now.add(7)
        await asyncio.sleep(1.5)
        task.cancel()
    asyncio.run(main())
    assert len(tries) == 2


def test_containers_have_the_time_when_the_look_began(monkeypatch):
    """An action that ends while Fleet is reading is not in that answer, so the answer must not look newer."""
    asked, saved = [], []

    async def ask(connection, word, seconds, say=b""):
        if word == "host":
            return json.dumps(report()).encode()
        asked.append(datetime.now(UTC))
        await asyncio.sleep(0.3)
        return json.dumps(CONTAINERS).encode()

    async def connect(t):
        return MagicMock()
    monkeypatch.setattr(poller, "connect", connect)
    monkeypatch.setattr(poller, "ask", ask)
    monkeypatch.setattr(poller, "save", lambda i, values, metric=None: saved.append(values))

    async def main():
        task = asyncio.create_task(poller.watch(
            poller.Target(id=7, name="x", address="", port=1, host_key="", private_key="")))
        await asyncio.sleep(1)
        task.cancel()
    asyncio.run(main())
    looks = [v["containers_at"] for v in saved if "containers_at" in v]
    assert looks and looks[0] <= asked[0]


def test_every_command_in_the_help_works(admin, told):
    for x in admin.call("GET", "/console").json():
        console.read(x["command"].replace("NAME", "web"), windows="Windows" in x["what"])


def test_join_codes_can_be_cancelled(admin, join, db):  # noqa: F811
    code = admin.call("POST", "/hosts/join-code").json()["code"]
    assert admin.call("DELETE", "/hosts/join-code").status_code == 204
    assert join(code=code).status_code == 403
    assert "host.code.cancel" in {e.action for e in db.scalars(select(AuditEntry))}


def test_versions_of_the_programs_match():
    assert load("collect").VERSION == servers.AGENT_VERSION
    assert re.search(r"^VERSION = 1$", (AGENT / "act.py").read_text(), re.M)  # older Fleets still understand it
    end_all()
