"""The nightly job writes its result into the database. Fleet shows it, and says when a backup is late or failed."""
from datetime import timedelta

import pytest

from fleet import alerts
from fleet.api import put_setting
from fleet.auth import now


def result(db, *, ok=True, hours=1, copied=True, text=""):
    put_setting(db, "backup", {"ok": ok, "at": now().isoformat(), "text": text, "copied": copied,
                               "good_at": (now() - timedelta(hours=hours)).isoformat()})
    db.commit()


@pytest.fixture
def sent(admin, monkeypatch):
    got = []
    monkeypatch.setattr(alerts, "send", lambda c, title, text, urgent: got.append((title, text, urgent)) or [])
    assert admin.call("PATCH", "/alert-channels", {"ntfy_url": "https://ntfy.sh/x"}).status_code < 300
    return got


def test_only_admins_see_the_backup(admin, add_user, db):
    off = admin.call("GET", "/overview").json()["backup"]
    assert off == {"on": False, "problem": None, "good_at": None, "copied": False}
    result(db)
    seen = admin.call("GET", "/overview").json()["backup"]
    assert (seen["on"], seen["problem"], seen["copied"]) == (True, None, True) and seen["good_at"]
    assert add_user("anna").call("GET", "/overview").json()["backup"] is None


@pytest.mark.parametrize(("state", "said"), [({"hours": 49}, None), ({"hours": 51}, "2 days"),
                                             ({"ok": False, "text": "The copy to nas failed"}, "copy to nas")])
def test_a_late_or_failed_backup_is_a_problem(admin, db, state, said):
    result(db, **state)
    problem = admin.call("GET", "/overview").json()["backup"]["problem"]
    assert (said in problem) if said else problem is None


def test_it_is_told_once_and_again_when_it_is_over(sent, db):
    alerts.once()
    assert sent == []  # no schedule: nothing to be late
    result(db, ok=False, text="The restore test failed")
    alerts.once()
    alerts.once()
    assert [(t, u) for t, _, u in sent] == [("Problem: Fleet's backup", True)] and "restore test" in sent[0][1]
    result(db)
    alerts.once()
    alerts.once()
    assert [t for t, _, _ in sent] == ["Problem: Fleet's backup", "OK again: Fleet's backup"]


def test_a_message_that_did_not_arrive_is_tried_again(sent, db, monkeypatch):
    result(db, ok=False, text="x")
    monkeypatch.setattr(alerts, "send", lambda *a: ["ntfy can't be reached"])
    alerts.once()
    monkeypatch.setattr(alerts, "send", lambda c, title, text, urgent: sent.append((title, text, urgent)) or [])
    alerts.once()
    assert len(sent) == 1


def test_a_strange_value_breaks_nothing(admin, db):
    for value in ("x", {"ok": True}, {"ok": True, "good_at": "yesterday"}):
        put_setting(db, "backup", value)
        db.commit()
        assert admin.call("GET", "/overview").json()["backup"]["problem"]
