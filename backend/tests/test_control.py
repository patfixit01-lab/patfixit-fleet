"""Actions: rights, codes, tokens, the program on the server, and lost connections."""
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

import asyncssh
import pytest
from sqlalchemy import select, text

from fleet import operations, poller
from fleet.auth import now
from fleet.db import get_engine
from fleet.models import ApiToken, AuditEntry, Host, Operation

from .test_servers import KEY, OTHER, join, public, serve, target  # noqa: F401  (join is a fixture)

ACT = Path(__file__).parents[1] / "fleet" / "agent" / "act.py"
FAKE_ENGINE = r"""#!/bin/bash
readonly VERSION="20.0.0"
case "$1" in
  list) printf 'APP CATEGORY PORT DESCRIPTION\njellyfin media 8096 Movies & TV\nntfy tools 8087 Push\n' ;;
  update) [[ $2 == --check ]] && { echo "jellyfin: new image"; exit 10; }; echo "updating ${2:-all}" ;;
  deploy) echo "user=$SUDO_USER home=$PATFIXIT_HOME ask=$NON_INTERACTIVE app=$2" ;;
  diagnose) printf '\033[31mdisk\033[0m nearly full\n'; exit 1 ;;
  backup) sleep 1.5; echo "backup ok" ;;
  cleanup) echo broken >&2; exit 7 ;;
esac
"""
FAKE_DOCKER = r"""#!/bin/bash
name=${@: -1}
case "$1 $name" in
  "inspect web") printf '/web\t\n' ;;
  "inspect fleet-app") printf '/fleet-app\tpatfixit-fleet\n' ;;
  "inspect abc123") printf '/web\t\n' ;;
  "logs web") echo "args $*"; echo "log line"; echo "to stderr" >&2 ;;
  "restart web"|"start web"|"stop web") echo web ;;
  *) echo "No such container" >&2; exit 1 ;;
esac
"""


@pytest.fixture
def act(tmp_path, monkeypatch):
    """The real program, with a fake patfixit.sh and docker."""
    spec = importlib.util.spec_from_file_location("act", ACT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    lib, bin_, home = tmp_path / "lib", tmp_path / "bin", tmp_path / "patfixit"
    for d in (lib, bin_, home / "config"):
        d.mkdir(parents=True)
    for f, content in ((lib / "patfixit.sh", FAKE_ENGINE), (bin_ / "docker", FAKE_DOCKER)):
        f.write_text(content)
        f.chmod(0o755)
    (lib / "engine.json").write_text(json.dumps({"user": "pat", "home": str(home)}))
    (home / "config" / "apps.map").write_text("jellyfin 8096\n")
    env = dict(m.ENV, PATH=f"{bin_}:{m.PATH}")
    runner = tmp_path / "act"
    source = ACT.read_text().replace('LIB = "/usr/local/lib/patfixit-fleet"', f"LIB = {str(lib)!r}")
    source = source.replace('OPS = "/var/lib/patfixit-fleet-ops"', f"OPS = {str(tmp_path / 'ops')!r}")
    source = source.replace(f'PATH = "{m.PATH}"', f"PATH = {env['PATH']!r}")
    source = source.replace("/run/patfixit.lock", str(tmp_path / "change.lock"))
    assert str(tmp_path / "ops") in source and str(bin_) in source and str(lib) in source
    runner.write_text(source)

    def go(raw=None, **body):
        data = raw if raw is not None else json.dumps(body).encode()
        r = subprocess.run([sys.executable, str(runner)], input=data, capture_output=True, timeout=30)
        assert r.returncode == 0 and not r.stderr, r.stderr
        return json.loads(r.stdout)
    go.path = tmp_path
    return go


def new_id():
    return uuid.uuid4().hex


def finish(act, op, seconds=10):
    offset, output, end = 0, "", time.time() + seconds
    while time.time() < end:
        f = act(do="follow", op=op, offset=offset)
        offset, output = f["offset"], output + f["text"]
        if f["state"] != "running":
            return f["state"], f["exit"], output
        time.sleep(0.1)
    raise AssertionError("did not end")


# ------------------------------------------------------- The program on a server
@pytest.mark.parametrize("body", [
    {"action": "shell", "target": "id"}, {"action": "container.restart", "target": "--help"},
    {"action": "container.restart", "target": "web; id"}, {"action": "container.restart", "target": "web\n"},
    {"action": "container.restart", "target": ""}, {"action": "container.restart", "target": None},
    {"action": "container.restart", "target": ["web"]}, {"action": "container.restart", "target": "abc123"},
    {"action": "container.stop", "target": "fleet-app"}, {"action": "app.deploy", "target": "../../etc"},
    {"action": "app.deploy", "target": "unknown-app"}, {"action": "app.remove", "target": "ntfy"},
    {"action": "app.update", "target": "--check"}, {"action": "host.reboot", "target": "now"},
    {"action": "service.restart", "target": "nothing-here.service"}, {"action": "service.restart", "target": "ssh"},
    {"action": ["host.reboot"], "target": ""}, {"action": {"a": 1}, "target": ""},
])
def test_only_listed_actions_with_real_names(act, body):
    assert "error" in act(do="start", op=new_id(), **body)
    assert not [d for d in (act.path / "ops").glob("*") if d.is_dir()]


@pytest.mark.parametrize("raw", [b"", b"[]", b"{}", b"nonsense", b'{"do": "shell"}', b'{"do": ["start"]}',
                                 b'{"do": "apps", "extra": 1}',
                                 b'{"do": "start", "op": "../x", "action": "a", "target": ""}',
                                 b'{"do": "follow", "op": "' + b"a" * 32 + b'", "offset": -1}', b"x" * 9000])
def test_strange_requests_are_refused(act, raw):
    assert "error" in act(raw)


def test_runs_with_the_right_data_and_never_twice(act):
    op = new_id()
    assert act(do="start", op=op, action="app.deploy", target="ntfy")["state"] == "started"
    assert finish(act, op) == ("done", 0, f"user=pat home={act.path}/patfixit ask=true app=ntfy\n")
    assert act(do="start", op=op, action="app.deploy", target="ntfy")["state"] == "known"
    assert finish(act, op)[2].count("app=ntfy") == 1


def test_one_at_a_time_and_it_goes_on_alone(act):
    first = new_id()
    act(do="start", op=first, action="apps.backup", target="")
    assert "still running" in act(do="start", op=new_id(), action="container.restart", target="web")["error"]
    assert act(do="follow", op=first, offset=0)["state"] == "running"
    assert finish(act, first) == ("done", 0, "backup ok\n")
    assert act(do="start", op=new_id(), action="container.restart", target="web")["state"] == "started"


def test_killed_work_is_interrupted_not_done(act):
    op = new_id()
    act(do="start", op=op, action="apps.backup", target="")
    subprocess.run(["pkill", "-KILL", "-f", str(act.path / "act")], check=True)
    assert finish(act, op)[0] == "interrupted"
    assert act(do="follow", op=new_id(), offset=0)["state"] == "missing"


def test_exit_code_apps_and_logs(act):
    op = new_id()
    act(do="start", op=op, action="host.cleanup", target="")
    assert finish(act, op) == ("done", 7, "broken\n")
    a = act(do="apps")
    assert a["engine"] == "PatFixIt 20.0.0"
    assert [(x["name"], x["deployed"], x["port"]) for x in a["apps"]] == [
        ("jellyfin", True, 8096), ("ntfy", False, None)]
    assert "log line" in act(do="logs", target="web")["text"]
    assert "error" in act(do="logs", target="-f")


def test_long_output_comes_in_pieces(act):
    op = new_id()
    act(do="start", op=op, action="container.restart", target="web")
    finish(act, op)
    (act.path / "ops" / op / "output").write_text("äöü line\n" * 30000)
    assert finish(act, op)[2] == "äöü line\n" * 30000


# ------------------------------------------------------------------- Rights
@pytest.fixture
def pi(admin, join, db):  # noqa: F811
    """A connected server with control. Returns its number."""
    join(control=True)
    assert admin.call("POST", "/hosts/1/approve").status_code == 204
    return 1


def stale(who):
    with get_engine().begin() as c:
        c.execute(text("UPDATE sessions SET code_at = now() - interval '6 minutes' WHERE user_id = "
                       "(SELECT id FROM users WHERE username = :u)"), {"u": who})


def end_all():
    with get_engine().begin() as c:
        c.execute(text("UPDATE operations SET status = 'succeeded'"))


def go(b, action, target="", host=1):
    return b.call("POST", f"/hosts/{host}/operations", {"action": action, "target": target})


def test_roles(admin, pi, add_user):
    viewer, operator = add_user("vic", "viewer", "198.51.100.21"), add_user("otto", "operator", "198.51.100.22")
    assert go(viewer, "container.restart", "web").status_code == 403
    assert viewer.call("GET", "/actions").json() == []
    assert viewer.call("GET", "/hosts/1/apps").status_code == 403
    assert viewer.call("GET", "/hosts/1/containers/web/logs").status_code == 403
    assert go(operator, "host.reboot").status_code == 403
    assert "host.reboot" not in [a["action"] for a in operator.call("GET", "/actions").json()]
    op = go(operator, "container.restart", "web")
    assert op.status_code == 202 and op.json()["status"] == "queued" and op.json()["by"] == "otto"
    assert "output" not in viewer.call("GET", f"/operations/{op.json()['id']}").json()
    assert "output" in operator.call("GET", f"/operations/{op.json()['id']}").json()
    assert "Waits" in go(admin, "container.start", "web").json()["note"]


def test_risky_actions_need_a_new_code(admin, pi, db):
    assert go(admin, "host.reboot").status_code == 202  # the login code was typed just now
    end_all()
    stale("boss")
    assert go(admin, "host.reboot").json()["code"] == "code_needed"
    assert go(admin, "container.restart", "web").status_code == 202
    end_all()
    assert admin.call("POST", "/auth/fresh-code", {"code": admin.code(-1)}).status_code == 401  # used for the login
    assert admin.call("POST", "/auth/fresh-code", {"code": admin.code(0)}).status_code == 204
    assert go(admin, "host.reboot").status_code == 202
    wrong = [admin.call("POST", "/auth/fresh-code", {"code": "000000"}).status_code for _ in range(6)]
    assert wrong == [401] * 5 + [429]
    assert {"action.start", "code.fresh"} <= {e.action for e in db.scalars(select(AuditEntry))}


def test_recovery_code_login_is_not_a_fresh_code(admin, pi):
    code = admin.first["recovery_codes"][0]
    admin.call("POST", "/auth/logout")
    admin.password("boss")
    assert admin.call("POST", "/auth/recovery", {"code": code}).status_code == 200
    assert go(admin, "host.reboot").json()["code"] == "code_needed"


def test_look_only_servers_cannot_be_controlled(admin, join):  # noqa: F811
    join()
    admin.call("POST", "/hosts/1/approve")
    assert admin.call("GET", "/hosts/1").json()["control"] is False
    assert go(admin, "container.restart", "web").json()["code"] == "look_only"
    assert admin.call("GET", "/hosts/1/apps").json()["code"] == "look_only"


def test_wrong_requests(admin, pi):
    assert go(admin, "rm -rf").status_code == 422
    assert go(admin, "container.restart").status_code == 422
    assert go(admin, "host.reboot", "x").status_code == 422
    assert go(admin, "container.restart", "web", host=9).status_code == 404


def test_the_lists_are_the_same(act):
    spec = importlib.util.spec_from_file_location("act2", ACT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert {k: v.target for k, v in operations.ACTIONS.items()} == {k: v[0] for k, v in m.ACTIONS.items()}


# ---------------------------------------------------------------------- Tokens
def test_tokens(admin, pi, browser, db, add_user):
    def with_token(token, method, path, body=None):
        b = browser("198.51.100.99")
        del b.http.headers["x-fleet"], b.http.headers["origin"]
        return b.call(method, path, body, headers={"Authorization": f"Bearer {token}"})
    read = admin.call("POST", "/tokens", {"name": "grafana", "scope": "read"}).json()["token"]
    control = admin.call("POST", "/tokens", {"name": "script", "scope": "control"}).json()["token"]
    assert not db.scalar(select(ApiToken).where(ApiToken.token_hash == read))
    assert read not in admin.call("GET", "/tokens").text
    assert with_token(read, "GET", "/hosts").json()[0]["name"] == "pi-1"
    assert "fingerprint" not in with_token(control, "GET", "/hosts").json()[0]
    assert with_token(read, "GET", "/overview").status_code == 200
    body = {"action": "container.restart", "target": "web"}
    assert with_token(read, "POST", "/hosts/1/operations", body).status_code == 403
    assert with_token(control, "POST", "/hosts/1/operations", body).json()["by"] == "token script"
    end_all()
    r = with_token(control, "POST", "/hosts/1/operations", {"action": "container.stop", "target": "web"})
    assert r.json()["code"] == "page_only"
    for path in ("/users", "/audit", "/tokens", "/settings", "/auth/sessions"):
        assert with_token(control, "GET", path).status_code == 401
    assert with_token(control, "POST", "/hosts/join-code").status_code == 401
    assert with_token("pfleet_wrong", "GET", "/hosts").status_code == 401
    assert browser().call("GET", "/hosts").status_code == 401
    admin.call("DELETE", "/tokens/1")
    assert with_token(read, "GET", "/hosts").status_code == 401
    db.scalar(select(ApiToken)).expires_at = now() - timedelta(seconds=1)
    db.commit()
    assert with_token(control, "GET", "/hosts").status_code == 401


def test_only_admins_make_tokens_and_they_end_with_them(admin, pi, add_user, browser):
    assert add_user("otto", "operator").call("POST", "/tokens", {"name": "x", "scope": "read"}).status_code == 403
    second = add_user("eve", "admin", "198.51.100.23")
    token = second.call("POST", "/tokens", {"name": "x", "scope": "read"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert browser().call("GET", "/hosts", headers=h).status_code == 200
    admin.call("PATCH", f"/users/{second.id}", {"role": "viewer"})
    assert browser().call("GET", "/hosts", headers=h).status_code == 401
    stale("boss")
    assert admin.call("POST", "/tokens", {"name": "x", "scope": "read"}).json()["code"] == "code_needed"


# ------------------------------------------------------------ From start to end
class Gate:
    """An SSH server that passes requests to the real program, and can be told to misbehave."""

    def __init__(self, act):
        self.act, self.drop, self.starts = act, set(), 0

    async def __call__(self, process):
        raw = await process.stdin.read()
        do = json.loads(raw)["do"]
        self.starts += do == "start"
        if f"{do} before" in self.drop:
            self.drop.discard(f"{do} before")
            return process.channel.get_connection().abort()
        answer = await asyncio.to_thread(self.act, raw)
        if do == "follow" and f"{do} unreadable" in self.drop:  # what act.py says when reading a file fails
            self.drop.discard(f"{do} unreadable")
            answer = {"error": "This did not work on the server (OSError).", "v": 1}
        if f"{do} after" in self.drop:
            self.drop.discard(f"{do} after")
            return process.channel.get_connection().abort()
        process.stdout.write(json.dumps(answer).encode())
        process.exit(0)


@pytest.fixture
def play(admin, pi, act, monkeypatch):
    monkeypatch.setattr(operations, "FOLLOW_EVERY", 0.05)

    def run(action, target_="", drop=(), host_key=KEY, dead=False):
        gate, client = Gate(act), asyncssh.generate_private_key("ssh-ed25519")
        gate.drop |= set(drop)
        op = go(admin, action, target_).json()["id"]

        async def main():
            server = await serve(gate, client, host_key=host_key)
            t = target(server, client)
            if dead:
                server.close()
                await server.wait_closed()
            monkeypatch.setattr(poller, "target_of", lambda h: t)
            await asyncio.wait_for(operations.run(op), 40)
        asyncio.run(main())
        return admin.call("GET", f"/operations/{op}").json(), gate
    return run


def test_from_the_page_to_the_server(play, db):
    op, _ = play("container.restart", "web")
    assert (op["status"], op["note"], op["output"]) == ("succeeded", "Done", "web\n")
    ends = [e for e in db.scalars(select(AuditEntry)) if e.action == "action.end"]
    assert [(e.target, e.result) for e in ends] == [("pi-1: container.restart web", "ok")]


def test_answers_that_are_not_failures(play):
    assert play("apps.check")[0]["note"] == "Updates are available"
    op, _ = play("host.diagnose")
    assert op["status"] == "succeeded" and op["output"] == "disk nearly full\n"  # colors are gone
    op, _ = play("host.cleanup")
    assert (op["status"], op["note"]) == ("failed", "Failed with error 7")


def test_what_the_server_refuses(play):
    op, _ = play("container.restart", "nothing")
    assert op["status"] == "failed" and "no container" in op["note"]


@pytest.mark.parametrize("drop", ["start before", "start after", "follow before", "follow after", "follow unreadable"])
def test_lost_connection_never_runs_it_twice(play, act, drop):
    op, gate = play("app.deploy", "ntfy", drop=[drop])
    assert op["status"] == "succeeded" and op["output"].count("app=ntfy") == 1
    assert len([d for d in (act.path / "ops").iterdir() if d.is_dir()]) == 1


def test_a_result_that_can_never_be_read_is_not_known(play, monkeypatch):
    """The action was started. That Fleet can't read how it went doesn't mean that it failed."""
    monkeypatch.setattr(operations, "GIVE_UP", timedelta(seconds=1))
    real = operations.request

    async def never_readable(connection, seconds=45, **body):
        if body["do"] == "follow":
            raise operations.Refusal("This did not work on the server (OSError).")
        return await real(connection, seconds, **body)

    monkeypatch.setattr(operations, "request", never_readable)
    op, gate = play("container.restart", "web")
    assert op["status"] == "unknown" and gate.starts == 1


def test_dead_server_and_changed_key(play, admin, db):
    op, _ = play("container.restart", "web", dead=True)
    assert op["status"] == "failed" and "Nothing was started" in op["note"]
    op, gate = play("container.restart", "web", host_key=OTHER)
    assert op["status"] == "failed" and gate.starts == 0
    assert db.get(Host, 1).status == "blocked"
    assert go(admin, "container.restart", "web").json()["code"] == "blocked"


def test_silence_is_unknown_not_success(play, monkeypatch, db):
    monkeypatch.setattr(operations, "GIVE_UP_OFF", timedelta(seconds=-1))
    real = operations.request

    async def gone(connection, seconds=45, **body):
        if body["do"] == "start":
            raise operations.Trouble("The connection was lost.")
        return await real(connection, seconds, **body)
    monkeypatch.setattr(operations, "request", gone)
    op, _ = play("host.poweroff")
    assert op["status"] == "unknown" and "safe to unplug" in op["note"]


def test_fleet_restarted_in_between(admin, pi, act, monkeypatch, db):
    """The action goes on without Fleet. Afterwards Fleet picks up only what it doesn't have yet."""
    monkeypatch.setattr(operations, "FOLLOW_EVERY", 0.05)
    op = go(admin, "app.deploy", "ntfy").json()["id"]
    act(do="start", op=op, action="app.deploy", target="ntfy")
    finish(act, op)
    row = db.get(Operation, op)
    row.status, row.output, row.offset = "running", "user", 4
    db.commit()
    gate, client = Gate(act), asyncssh.generate_private_key("ssh-ed25519")

    async def main():
        t = target(await serve(gate, client), client)
        monkeypatch.setattr(poller, "target_of", lambda h: t)
        assert operations.open_operations() == [op]
        await asyncio.wait_for(operations.run(op), 20)
    asyncio.run(main())
    shown = admin.call("GET", f"/operations/{op}").json()
    assert shown["status"] == "succeeded" and shown["output"].startswith("user=pat home=") and gate.starts == 0
    assert operations.open_operations() == []


def test_apps_and_logs_over_the_api(admin, pi, act, monkeypatch, db):
    answers = {"apps": act(do="apps"), "logs": {"v": 1, "text": "a\x1b[31mred\x1b[0m\x07\r\nb"}}
    monkeypatch.setattr(operations, "ask_once", lambda t, seconds=45, **body: answers[body["do"]])
    assert [a["name"] for a in admin.call("GET", "/hosts/1/apps").json()["apps"]] == ["jellyfin", "ntfy"]
    assert admin.call("GET", "/hosts/1/containers/web/logs").json()["text"] == "ared\nb"
    assert "logs.read" in {e.action for e in db.scalars(select(AuditEntry))}
    answers["apps"] = {"engine": "x", "apps": [{"name": "Bad Name"}]}
    assert admin.call("GET", "/hosts/1/apps").status_code == 502


def test_join_command_and_script_with_control(admin, browser):
    assert admin.call("POST", "/hosts/join-code", {"control": True}).json()["command"].endswith(" --control")
    assert "--control" not in admin.call("POST", "/hosts/join-code").json()["command"]
    script = browser().http.get("/join.sh").text
    for left in ("@ACT@", "@ENGINE_URL@", "@ENGINE_SHA@"):
        assert left not in script
    assert "host.poweroff" in script


def engine_home(tmp_path, saved):
    """Which folder join.sh takes when superz connects a server with PatFixIt data of superz and of root."""
    text = (Path(operations.__file__).parent / "agent" / "join.sh").read_text()
    function = text[text.index("find_engine_home() {") : text.index("\nmain() {")]
    lib, homes = tmp_path / "lib", {n: tmp_path / n for n in ("superz", "root")}
    lib.mkdir()
    for home in homes.values():
        (home / "patfixit/config").mkdir(parents=True)
        (home / "patfixit/config/apps.map").touch()
    if saved is not None:
        (lib / "engine.json").write_text(saved)
    stub = f'die() {{ echo "$*"; exit 1; }}; getent() {{ echo "$2:x:1:1::{tmp_path}/$2:/bin/sh"; }}\n'
    r = subprocess.run(["bash", "-c", stub + function + '\nfind_engine_home && echo "$OWNER $DATA_HOME"'], text=True,
                       capture_output=True, env={"PATH": os.environ["PATH"], "SUDO_USER": "superz", "LIB": str(lib)})
    return r.stdout.strip().replace(str(tmp_path), "")


def test_connecting_again_keeps_the_folder_of_patfixit(tmp_path):
    saved = json.dumps({"user": "root", "home": f"{tmp_path}/root/patfixit"})
    assert engine_home(tmp_path, saved) == "root /root/patfixit"


@pytest.mark.parametrize("saved", [None, "broken", '{"user": "root", "home": "/nowhere/patfixit"}'])
def test_first_connection_takes_the_folder_of_the_user(tmp_path, saved):
    assert engine_home(tmp_path, saved) == "superz /superz/patfixit"
