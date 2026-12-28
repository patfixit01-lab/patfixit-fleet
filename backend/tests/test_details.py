"""The page of one container, the fix buttons, the maintenance commands, and one connection for all questions."""
import asyncio
import json
import threading

import asyncssh
import pytest

from fleet import console, operations, poller, servers
from fleet.auth import now
from fleet.models import AuditEntry, Host

from .test_control import act, pi  # noqa: F401  (fixtures)
from .test_discovery import box, put
from .test_servers import join, serve, target  # noqa: F401

ID = "ab12" * 16
STATE = {"Status": "running", "Error": "", "ExitCode": 0, "OOMKilled": False, "StartedAt": "2026-12-27T10:00:00Z",
         "FinishedAt": "0001-01-01T00:00:00Z", "Health": {"Status": "unhealthy", "FailingStreak": 4, "Log": [
             {"Start": f"t{i}", "ExitCode": 1, "Output": f"try {i}"} for i in range(8)]}}
DOCKER = """#!/bin/bash
case "$1 $*" in
  *SECRET*) exit 9 ;;
  inspect*com.docker.compose.project*) printf '/web\\t\\n' ;;
  inspect*) printf '%s\\n' 'RAW' ;;
  logs*) echo "2026-12-27T10:00:01Z hello"; echo "to stderr" >&2 ;;
  events*) echo "1767000000 die exit code 137" ;;
  top*) echo "PID USER COMMAND"; echo "1 root nginx" ;;
esac
"""
SYSTEMCTL = f"""#!/bin/bash
echo ActiveState=active
[ "$2" = docker-{ID}.scope ] && printf 'MemoryCurrent=1048576\\nMemoryPeak=[not set]\\n'
"""
JOURNAL = f"""#!/bin/bash
echo "t1 host dockerd: container={ID} health check failed"; echo "t2 host dockerd: container=ffff other"
"""


@pytest.fixture
def report(act):  # noqa: F811
    raw = "\t".join(json.dumps(x) for x in (STATE, ID, "nginx:1", "2026-12-26T00:00:00Z", 3, "unless-stopped", 2**31,
                                            {"80/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}], "443/tcp": None}))
    for name, text in (("docker", DOCKER.replace("RAW", raw)), ("systemctl", SYSTEMCTL), ("journalctl", JOURNAL)):
        (act.path / "bin" / name).write_text(text)
        (act.path / "bin" / name).chmod(0o755)
    return act(do="container", target="web", lines=50)


def test_everything_about_one_container(report):
    r = operations.Report.model_validate(report)
    assert (r.state, r.health, r.failing, r.restarts, r.policy, r.memory_limit) == (
        "running", "unhealthy", 4, 3, "unless-stopped", 2**31)
    assert [c.text for c in r.checks] == [f"try {i}" for i in range(3, 8)]
    assert r.ports == ["0.0.0.0:8080 -> 80/tcp"] and r.unit == f"docker-{ID}.scope"
    assert r.scope == {"ActiveState": "active", "MemoryCurrent": "1048576"} and r.engine["ActiveState"] == "active"
    assert "health check failed" in r.journal and "other" not in r.journal  # only what is about this container
    assert "hello" in r.logs and "to stderr" in r.logs and "exit code 137" in r.events and "nginx" in r.processes


def test_the_report_is_not_taken_for_a_refusal(report, monkeypatch):
    """All the way over SSH, because "error" is the word with which a server says no."""
    async def answer(process):
        await process.stdin.read()
        process.stdout.write(json.dumps(report).encode())
        process.exit(0)

    async def go():
        client = asyncssh.generate_private_key("ssh-ed25519")
        server = await serve(answer, client)
        t = target(server, client)
        return await asyncio.to_thread(operations.ask_once, t, do="container", target="web", lines=5)
    assert operations.Report.model_validate(asyncio.run(go())).state == "running"


@pytest.mark.parametrize("body", [{"target": "../x", "lines": 5}, {"target": "web", "lines": 0}, {"target": "web"},
                                  {"target": "web", "lines": True}, {"target": ["web"], "lines": 5}])
def test_the_report_takes_nothing_else(act, body):  # noqa: F811
    assert "error" in act(do="container", **body)


def ready(db, agent=servers.AGENT_VERSION, **more):
    h = db.get(Host, 1)
    h.system, h.seen_at = {"disks": [], "agent": agent} | more, now()
    db.commit()


def test_the_report_over_the_api(admin, pi, db, report, monkeypatch, add_user):  # noqa: F811
    asked = []
    monkeypatch.setattr(operations, "ask_once", lambda t, seconds=45, **b: asked.append(b) or
                        report | {"logs": "\x1b[31mred\x1b[0m\n"})
    path = "/hosts/1/containers/web/report"
    ready(db, agent=4)
    assert admin.call("GET", path).json()["code"] == "old_program"
    ready(db)
    r = admin.call("GET", path + "?lines=30").json()
    assert r["logs"] == "red\n" and asked == [{"do": "container", "target": "web", "lines": 30}]
    admin.call("GET", path, headers={"x-background": "1"})  # looking again by itself is not written down again
    assert [e.target for e in db.query(AuditEntry) if e.action == "logs.read"] == ["pi-1: web"]
    assert add_user("vic").call("GET", path).status_code == 403
    monkeypatch.setattr(operations, "ask_once", lambda t, seconds=45, **b: {"state": 5})
    assert admin.call("GET", path).status_code == 502


# ------------------------------------------------------------------------- Fix
def test_problems_come_with_the_action_that_can_solve_them(admin, pi, db):  # noqa: F811
    put(db, containers=[box("web", "nginx") | {"state": "exited", "exit_code": 1},
                        box("patfixit-fleet-db-1", "postgres", project="patfixit-fleet") | {"health": "unhealthy"}])
    ready(db, disks=[{"mount": "/", "percent": 96, "total": 1, "used": 1, "free": 0}], memory=95,
          failed_services=["nginx.service"], reboot_required=True)
    fixes = {p["key"]: (p.get("action"), p.get("target")) for p in admin.call("GET", "/hosts/1").json()["problems"]}
    assert fixes == {
        "disk /": ("host.cleanup", ""), "container web": ("container.restart", "web"),
        "container patfixit-fleet-db-1": (None, None),  # Fleet can't restart itself from here
        "memory": (None, None), "service nginx.service": ("service.restart", "nginx.service"),
        "reboot": ("host.reboot", "")}
    assert {a for a, _ in fixes.values() if a} <= set(operations.ACTIONS)
    db.get(Host, 1).control = False
    db.commit()
    assert not [p for p in admin.call("GET", "/hosts/1").json()["problems"] if "action" in p]


# ---------------------------------------------------------------- Command line
def test_maintenance_commands(admin, pi, db, monkeypatch):  # noqa: F811
    assert console.read("journalctl -p err -n 50") == console.View("log.errors", "", 50)
    assert console.read("ss -tulpn").name == "listening" and console.read("sudo df -i").name == "df.inodes"
    assert console.read("apt upgrade") == console.Change("system.update")
    for bad in ("apt install x", "journalctl --vacuum-size=1M", "lsblk -f", "ps aux e", "ip addr add"):
        with pytest.raises(console.NotOnTheList):
            console.read(bad)
    monkeypatch.setattr(console, "ask_once", lambda t, **b: {"text": "x", "exit": 0})
    ready(db, agent=4)
    assert admin.call("POST", "/hosts/1/console", {"line": "lsblk"}).json()["code"] == "old_program"
    assert admin.call("POST", "/hosts/1/console", {"line": "uptime"}).status_code == 200


# -------------------------------------------------------------- One connection
def test_questions_use_the_connection_that_is_open(monkeypatch):
    """And a new one when that is lost."""
    async def answer(process):
        process.stdout.write(b'{"v": 1, "text": "hi"}')
        process.exit(0)
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()

    def there(work):
        return asyncio.run_coroutine_threadsafe(work, loop).result(15)
    client = asyncssh.generate_private_key("ssh-ed25519")
    server = there(serve(answer, client))
    t, opened, real = target(server, client), [], poller.connect
    shared = there(real(t))

    async def counted(x):
        opened.append(1)
        return await real(x)
    monkeypatch.setattr(poller, "connect", counted)
    monkeypatch.setattr(poller, "main_loop", loop)
    monkeypatch.setattr(poller, "live", {t.id: (t, shared)})
    assert operations.ask_once(t, do="x")["text"] == "hi" and opened == []
    shared.abort()
    assert operations.ask_once(t, do="x")["text"] == "hi" and opened == [1]
    loop.call_soon_threadsafe(loop.stop)


def test_large_lists_are_compressed_and_the_login_is_not(admin, pi, db):  # noqa: F811
    put(db, containers=[box(f"app{i}", "nginx") for i in range(60)])
    assert admin.call("GET", "/running").headers.get("content-encoding") == "gzip"
    for path in ("/me", "/settings", "/actions"):
        assert "content-encoding" not in admin.call("GET", path).headers
