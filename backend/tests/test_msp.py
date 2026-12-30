"""Customers, one action on many servers, and alerts."""
import json
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import select

from fleet import alerts, operations
from fleet.auth import now
from fleet.models import Alert, AuditEntry, Host, Setting

from .test_control import end_all, stale
from .test_servers import join  # noqa: F401  (a fixture)


@pytest.fixture
def three(admin, join):  # noqa: F811
    for i in range(3):
        join(f"198.51.100.{60 + i}", f"pi-{i}", control=i < 2)
        admin.call("POST", f"/hosts/{i + 1}/approve")


def test_customers(admin, three, add_user, db):
    assert admin.call("PATCH", "/hosts/1", {"customer": "Bakery\x1b[1m Smith", "name": "till"}).status_code == 204
    h = admin.call("GET", "/hosts/1").json()
    assert (h["name"], h["customer"]) == ("till", "Bakery [1m Smith")
    assert admin.call("PATCH", "/hosts/1", {"customer": ""}).status_code == 204
    assert admin.call("GET", "/hosts/1").json()["name"] == "till"
    assert add_user("otto", "operator").call("PATCH", "/hosts/1", {"customer": "x"}).status_code == 403
    assert "host.change" in {e.action for e in db.scalars(select(AuditEntry))}


def several(b, action, ids=(1, 2, 3)):
    return b.call("POST", "/operations", {"action": action, "host_ids": list(ids)})


def test_one_action_on_many_servers(admin, three):
    a = several(admin, "apps.check").json()
    assert [x.get("status") for x in a] == ["queued", "queued", None] and "only look" in a[2]["error"]
    assert len(operations.open_operations()) == 2  # both at once
    assert "Waits" in several(admin, "apps.backup", [1]).json()[0]["note"]
    assert len(admin.call("GET", f"/operations?batch={a[0]['batch']}").json()) == 2


def test_dangerous_ones_stay_single_and_need_a_code(admin, three, add_user):
    for action in ("host.reboot", "host.poweroff", "app.remove", "container.stop", "nonsense"):
        assert several(admin, action).status_code == 422
    assert several(add_user("vic"), "apps.check").status_code == 403
    stale("boss")
    assert several(admin, "apps.update").json()["code"] == "code_needed"
    assert several(admin, "apps.check").status_code == 202


def test_updates_go_one_by_one_and_stop_at_a_failure(admin, three):
    ops = several(admin, "apps.update", [1, 2]).json()
    assert operations.open_operations() == [ops[0]["id"]]
    operations.change(ops[0]["id"], status="succeeded")
    assert operations.open_operations() == [ops[1]["id"]]
    end_all()
    ops = several(admin, "apps.update", [1, 2]).json()
    operations.change(ops[0]["id"], status="failed")
    assert operations.open_operations() == []
    second = admin.call("GET", f"/operations/{ops[1]['id']}").json()
    assert second["status"] == "failed" and "Not started" in second["note"]


# ----------------------------------------------------------------------- Alerts
@pytest.fixture
def inbox():
    got = []

    class H(BaseHTTPRequestHandler):
        status = 200

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            got.append((self.path, dict(self.headers), body))
            self.send_response(H.status)
            self.end_headers()

        def log_message(self, *_):
            pass
    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    got_url = f"http://127.0.0.1:{server.server_port}/fleet"
    yield got, got_url, H
    server.shutdown()


def state(db, minutes=0, **system):
    h = db.get(Host, 1)
    h.seen_at, h.system = now() - timedelta(minutes=minutes), {"disks": []} | system
    db.commit()


def older(db):
    for a in db.scalars(select(Alert)):
        a.since -= timedelta(minutes=3)
    db.commit()


def test_alert_once_when_it_stays_and_once_when_it_is_over(admin, three, inbox, db):
    got, url, _ = inbox
    admin.call("PATCH", "/hosts/1", {"customer": "Bäckerei"})
    assert admin.call("PATCH", "/alert-channels", {"ntfy_url": url, "ntfy_token": "tk_1"}).status_code == 200
    state(db, memory=93)
    alerts.once()
    assert got == []  # may be over in a moment
    older(db)
    state(db, memory=95)
    alerts.once()
    alerts.once()
    assert len(got) == 1 and got[0][2] == "Memory is 95% full" and got[0][1]["Title"] == "Problem: pi-0 (B?ckerei)"
    assert got[0][1]["Authorization"] == "Bearer tk_1"
    state(db, minutes=5)  # offline hides the memory problem, it is not over
    alerts.once()
    older(db)
    alerts.once()
    assert len(got) == 2 and "Offline" in got[1][2] and got[1][1]["Priority"] == "high"
    state(db)
    alerts.once()
    assert len(got) == 3 and got[2][1]["Title"].startswith("OK again") and got[2][2].count("Over:") == 2
    assert not list(db.scalars(select(Alert)))


def test_short_problems_send_nothing(admin, three, inbox, db):
    got, url, _ = inbox
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})
    state(db, memory=93)
    alerts.once()
    state(db)
    alerts.once()
    assert got == [] and not list(db.scalars(select(Alert)))


def test_failed_sending_is_tried_again(admin, three, inbox, db):
    got, url, h = inbox
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})
    state(db, memory=93)
    alerts.once()
    older(db)
    h.status = 500
    alerts.once()
    h.status = 200
    alerts.once()
    alerts.once()
    assert len(got) == 2


def told_about_memory(admin, url, db):
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})
    state(db, memory=93)
    alerts.once()
    older(db)
    alerts.once()


def test_failed_ok_again_is_tried_again(admin, three, inbox, db):
    got, url, h = inbox
    told_about_memory(admin, url, db)
    state(db)
    h.status = 500
    alerts.once()
    h.status = 200
    alerts.once()
    alerts.once()
    assert [g[1]["Title"].split(":")[0] for g in got] == ["Problem", "OK again", "OK again"]
    db.expire_all()
    assert not list(db.scalars(select(Alert)))


def test_problem_that_returns_before_ok_again_arrived(admin, three, inbox, db):
    got, url, h = inbox
    told_about_memory(admin, url, db)
    state(db)
    h.status = 500
    alerts.once()
    h.status = 200
    state(db, memory=93)  # back again: the last message that arrived still says so
    alerts.once()
    older(db)
    alerts.once()
    assert len(got) == 2
    state(db)
    alerts.once()
    assert len(got) == 3 and got[2][1]["Title"].startswith("OK again")


def test_failed_ok_again_for_the_backup_is_tried_again(admin, inbox, db, monkeypatch):
    got, url, h = inbox
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})
    backup = {"problem": "The last backup failed."}
    monkeypatch.setattr(alerts.backups, "state", lambda db: backup)
    alerts.once()
    backup["problem"] = ""
    h.status = 500
    alerts.once()
    h.status = 200
    alerts.once()
    alerts.once()
    assert [g[1]["Title"].split(":")[0] for g in got] == ["Problem", "OK again", "OK again"]


def test_no_late_ok_again_without_a_channel(admin, three, inbox, db):
    got, url, _ = inbox
    told_about_memory(admin, url, db)
    admin.call("PATCH", "/alert-channels", {"ntfy_url": ""})
    state(db)
    alerts.once()
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})
    alerts.once()
    db.expire_all()
    assert len(got) == 1 and not list(db.scalars(select(Alert)))


def test_channel_secrets_stay_secret(admin, three, add_user, db, monkeypatch):
    token = "123456789:" + "A" * 35
    r = admin.call("PATCH", "/alert-channels", {"telegram_token": token, "telegram_chat": "-100123"})
    nothing_else = {"telegram_commands": False, "telegram_problem": "",
                    "ntfy_url": "", "ntfy_token": False, "ping": False, "delivery": []}
    assert r.json() == {"telegram": True, "telegram_chat": "-100123"} | nothing_else
    db.expire_all()
    assert token not in json.dumps(db.get(Setting, "alerts").value)
    sent = []
    monkeypatch.setattr(alerts, "post", lambda *a: sent.append(a))
    assert admin.call("POST", "/alert-channels/test").status_code == 204
    assert sent[0][0] == f"https://api.telegram.org/bot{token}/sendMessage"

    def broken(*_):
        raise OSError(token)
    monkeypatch.setattr(alerts, "post", broken)
    r = admin.call("POST", "/alert-channels/test")
    assert r.status_code == 502 and token not in r.text
    assert add_user("otto", "operator").call("GET", "/alert-channels").status_code == 403
    admin.call("PATCH", "/alert-channels", {"telegram_token": ""})
    assert admin.call("POST", "/alert-channels/test").status_code == 409


@pytest.mark.parametrize("bad", [{"ntfy_url": "file:///etc/passwd"}, {"ntfy_url": "https://ntfy.sh"},
                                 {"ntfy_url": "https://u:p@ntfy.sh/x"}, {"telegram_token": "../x"},
                                 {"telegram_chat": "a b"}, {"ntfy_token": "a\nb"}])
def test_bad_channels(admin, bad):
    assert admin.call("PATCH", "/alert-channels", bad).status_code == 422


# -------------------------------------------------------------- Alerts that don't arrive
def undelivered(admin) -> list:
    shown = admin.call("GET", "/alert-channels").json()["delivery"]
    assert admin.call("GET", "/overview").json()["delivery"] == shown
    return shown


def test_a_refused_alert_shows_until_one_arrives(admin, three, inbox, db):
    _, url, server = inbox
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})
    server.status = 403
    state(db, memory=93)
    alerts.once()
    older(db)
    alerts.once()
    first = undelivered(admin)
    assert [(x["channel"], x["problem"]) for x in first] == [("ntfy", "ntfy answered with error 403")]
    alerts.once()  # tried again, and refused again
    assert undelivered(admin) == first  # still since the first time
    server.status = 200
    alerts.once()
    assert undelivered(admin) == []


def test_a_refused_test_message_shows_until_the_channel_changes(admin, inbox):
    _, url, server = inbox
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})
    server.status = 403
    assert admin.call("POST", "/alert-channels/test").status_code == 502
    assert [x["channel"] for x in undelivered(admin)] == ["ntfy"]
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})  # saved again without a change
    assert len(undelivered(admin)) == 1
    admin.call("PATCH", "/alert-channels", {"ntfy_url": ""})
    assert undelivered(admin) == []
