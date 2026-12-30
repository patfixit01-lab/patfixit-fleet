"""The waiting line of each server, the same action for several apps on several servers, and release notes."""
import fcntl
import re
import threading
import time

from fastapi.testclient import TestClient
from sqlalchemy import text

from fleet import audit, catalog, operations
from fleet.db import get_engine
from fleet.main import app
from fleet.models import AuditEntry

from .conftest import BASE
from .test_control import act, end_all, go, pi, play, stale  # noqa: F401  (fixtures)
from .test_discovery import box, put
from .test_msp import three  # noqa: F401
from .test_servers import join  # noqa: F401


def listed(b, action, *items):
    return b.call("POST", "/operations/list",
                  {"action": action, "items": [{"host_id": h, "target": t} for h, t in items]})


# --------------------------------------------------------------- Waiting in line
def test_a_second_action_waits_for_the_first(admin, pi):  # noqa: F811
    first = go(admin, "container.restart", "web").json()
    second, third = go(admin, "container.start", "db").json(), go(admin, "apps.check").json()
    assert first["note"] == "" and "Waits" in second["note"] and second["status"] == "queued"
    assert operations.open_operations() == [first["id"]]
    operations.change(first["id"], status="running")
    assert operations.open_operations() == [first["id"]]
    operations.change(first["id"], status="failed")  # one that fails doesn't stop the others
    assert operations.open_operations() == [second["id"]]
    operations.change(second["id"], status="succeeded")
    assert operations.open_operations() == [third["id"]]


def test_servers_do_not_wait_for_each_other(admin, three):  # noqa: F811
    a, b = go(admin, "container.restart", "web", host=1).json(), go(admin, "container.restart", "web", host=2).json()
    assert operations.open_operations() == [a["id"], b["id"]]


def test_the_same_action_waits_only_once(admin, pi):  # noqa: F811
    go(admin, "apps.check")
    assert go(admin, "container.restart", "web").status_code == 202
    assert go(admin, "container.restart", "web").json()["code"] == "waits_already"
    assert go(admin, "container.restart", "db").status_code == 202


def test_restarting_and_switching_off_a_server_never_wait(admin, pi):  # noqa: F811
    """Nobody expects that an hour later."""
    go(admin, "apps.check")
    assert go(admin, "host.reboot").json()["code"] == "busy" == go(admin, "host.poweroff").json()["code"]
    end_all()
    assert go(admin, "host.reboot").status_code == 202


def test_the_line_has_an_end(admin, pi, monkeypatch):  # noqa: F811
    monkeypatch.setattr(operations, "MOST_WAITING", 2)
    assert [go(admin, "container.restart", n).status_code for n in ("a", "b", "c")] == [202, 202, 409]


def test_what_waits_too_long_is_not_started(admin, pi):  # noqa: F811
    first, second = go(admin, "apps.check").json(), go(admin, "container.stop", "web").json()
    operations.change(first["id"], status="running")
    with get_engine().begin() as c:
        c.execute(text("UPDATE operations SET created_at = now() - interval '7 hours'"))
    assert operations.open_operations() == [first["id"]]  # what runs is still followed
    last = admin.call("GET", f"/operations/{second['id']}").json()
    assert last["status"] == "failed" and "too long" in last["note"]


def test_who_waits_can_be_cancelled(admin, pi, add_user):  # noqa: F811
    first, second = go(admin, "apps.check").json(), go(admin, "container.stop", "web").json()
    assert add_user("vic").call("DELETE", f"/operations/{second['id']}").status_code == 403
    assert admin.call("DELETE", f"/operations/{second['id']}").status_code == 204
    operations.change(first["id"], status="running")
    assert admin.call("DELETE", f"/operations/{first['id']}").json()["code"] == "too_late"


def test_updates_of_many_servers_still_stop_at_a_failure(admin, three):  # noqa: F811
    other = go(admin, "container.restart", "web", host=1).json()
    ops = admin.call("POST", "/operations", {"action": "apps.update", "host_ids": [1, 2]}).json()
    assert operations.open_operations() == [other["id"]]  # server 2 waits for server 1
    operations.change(other["id"], status="succeeded")
    assert operations.open_operations() == [ops[0]["id"]]
    operations.change(ops[0]["id"], status="failed")
    assert operations.open_operations() == []
    assert "before this one" in admin.call("GET", f"/operations/{ops[1]['id']}").json()["note"]


def lock_file(act):  # noqa: F811
    """The lock that patfixit.sh in a terminal holds, in the folder of the test."""
    return open(act.path / "change.lock", "w")


def test_a_terminal_that_works_makes_it_wait(play, act, monkeypatch, admin):  # noqa: F811
    monkeypatch.setattr(operations, "ASK_AGAIN", 0)
    with lock_file(act) as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        op, _ = play("app.deploy", "ntfy")
        assert op["status"] == "queued" and "terminal" in op["note"] and not list((act.path / "ops").glob("*/output"))
        assert operations.open_operations() == [op["id"]]  # it is tried again
        end_all()
        assert play("container.restart", "web")[0]["status"] == "succeeded"  # this needs no patfixit.sh
    end_all()
    op, _ = play("app.deploy", "ntfy")
    assert op["status"] == "succeeded" and op["note"] == "Done"


# --------------------------------------------- Several apps, on several servers
def test_one_action_for_several_apps(admin, three, db):  # noqa: F811
    a = listed(admin, "container.restart", (2, "db"), (1, "web"), (1, "db"), (1, "web"), (3, "web"), (9, "web")).json()
    assert [(x["host_id"], x["target"], x.get("status")) for x in a] == [
        (1, "web", "queued"), (1, "db", "queued"), (2, "db", "queued"), (3, "web", None), (9, "web", None)]
    assert "only look" in a[3]["error"] and "doesn't exist" in a[4]["error"]
    assert operations.open_operations() == [a[0]["id"], a[2]["id"]]  # one on each server
    assert len({x["batch"] for x in a[:3]}) == 1
    assert sum(e.action == "action.start" for e in db.query(AuditEntry)) == 3


def test_install_on_several_servers(admin, three):  # noqa: F811
    a = listed(admin, "app.deploy", (1, "ntfy"), (1, "jellyfin"), (2, "ntfy")).json()
    assert operations.open_operations() == [a[0]["id"], a[2]["id"]]
    assert len(admin.call("GET", f"/operations?batch={a[0]['batch']}").json()) == 3


def test_a_list_keeps_all_rules(admin, pi, add_user):  # noqa: F811
    otto = add_user("otto", "operator")
    assert listed(otto, "app.deploy", (1, "ntfy")).status_code == 403
    assert listed(add_user("vic", "viewer", "198.51.100.77"), "container.restart", (1, "web")).status_code == 403
    for action in ("app.remove", "app.share", "host.reboot", "host.poweroff", "service.stop", "system.update",
                   "rm -rf"):
        assert listed(admin, action, (1, "web")).status_code == 422
    for bad in ([], [(1, "")], [(1, "x" * 129)], [(1, "a")] * 201):
        assert listed(admin, "container.restart", *bad).status_code == 422
    assert "not valid" in listed(admin, "app.deploy", (1, "../x")).json()[0]["error"]
    stale("boss")
    assert listed(admin, "container.stop", (1, "web")).json()["code"] == "code_needed"
    assert listed(admin, "container.restart", (1, "web")).status_code == 202


def test_a_list_shows_no_servers_of_other_customers(admin, three, add_user):  # noqa: F811
    otto = add_user("otto", "operator")
    with get_engine().begin() as c:
        c.execute(text("UPDATE users SET all_customers = false WHERE username = 'otto'"))
    assert "doesn't exist" in listed(otto, "container.restart", (1, "web")).json()[0]["error"]
    assert operations.open_operations() == []


# --------------------------------------------------------------- Release notes
def test_every_app_of_the_catalog_has_release_notes():
    assert set(catalog.HINTS) - {"it-tools", "ntfy", "redis"} <= set(catalog.RELEASES)
    assert {"it-tools", "ntfy", "redis"} <= set(catalog.RELEASES) and len(catalog.RELEASES) == 36
    for link in catalog.RELEASES.values():
        assert re.fullmatch(r"https://[a-z0-9.-]+/[A-Za-z0-9._/-]*", link)


def test_release_notes_are_in_the_lists(admin, pi, db, monkeypatch):  # noqa: F811
    put(db, containers=[box("patfixit_jellyfin", "jellyfin/jellyfin"), box("other", "x/y")])
    rows = {r["name"]: r["notes"] for r in admin.call("GET", "/running").json() if r["kind"] == "container"}
    assert rows == {"patfixit_jellyfin": "https://github.com/jellyfin/jellyfin/releases", "other": ""}
    monkeypatch.setattr(operations, "ask_once", lambda t, seconds=45, **body: {"engine": "x", "apps": [
        {"name": n, "category": "c", "description": "d", "deployed": False} for n in ("jellyfin", "mine")]})
    apps = admin.call("GET", "/hosts/1/apps").json()["apps"]
    assert [a["notes"] for a in apps] == ["https://github.com/jellyfin/jellyfin/releases", ""]


def test_two_requests_at_once_do_not_block_each_other(admin, three, monkeypatch):  # noqa: F811
    """One for servers 1 and 2, one for server 2 alone. Each held what the other needed, so one of them failed."""
    began, write, answers = threading.Event(), audit.write, {}

    def slow(db, actor, ip, action, target="", result="ok"):
        write(db, actor, ip, action, target, result)
        if target.endswith("apps.check") and not began.is_set():
            began.set()  # server 1 is done. Now the other request comes in, before this one gets to server 2
            time.sleep(0.5)
    monkeypatch.setattr(operations.audit, "write", slow)

    def ask(name, path, body):
        b = TestClient(app, base_url=BASE, raise_server_exceptions=False, headers=dict(admin.http.headers),
                       cookies=dict(admin.http.cookies))
        answers[name] = b.post(f"/api/v1{path}", json=body)
    several = threading.Thread(target=ask, args=(
        "several", "/operations", {"action": "apps.check", "host_ids": [1, 2]}))
    one = threading.Thread(target=ask, args=("one", "/hosts/2/operations", {"action": "apps.backup"}))
    several.start()
    assert began.wait(5)
    one.start()
    several.join(20)
    one.join(20)
    assert [answers["several"].status_code, answers["one"].status_code] == [202, 202]
    assert not [x for x in answers["several"].json() if "error" in x]
