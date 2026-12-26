import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from fleet import audit, cli
from fleet.db import get_engine
from fleet.models import User

from .conftest import PASSWORD


def test_new_account_waits_for_an_admin(admin, browser):
    b = browser("198.51.100.20")
    b.call("POST", "/register", {"username": "Anna", "password": PASSWORD})
    assert b.password("anna").json()["code"] == "pending"
    assert admin.call("GET", "/overview").json()["accounts_waiting"] == 1
    uid = next(u["id"] for u in admin.call("GET", "/users").json() if u["username"] == "anna")
    admin.call("PATCH", f"/users/{uid}", {"role": "operator", "status": "active"})
    assert b.login("anna")["role"] == "operator"


def test_pending_is_only_told_with_the_right_password(admin, browser):
    b = browser("198.51.100.20")
    b.call("POST", "/register", {"username": "anna", "password": PASSWORD})
    assert b.password("anna", "wrong password!").json()["code"] == "bad_login"


def test_register_does_not_tell_or_touch_existing_names(admin, browser):
    b = browser("198.51.100.20")
    free = b.call("POST", "/register", {"username": "anna", "password": PASSWORD})
    taken = b.call("POST", "/register", {"username": "boss", "password": "a different password"})
    assert (free.status_code, free.json()) == (taken.status_code, taken.json())
    assert browser().password("boss").status_code == 200


def test_register_can_not_pick_a_role(admin, browser):
    browser("198.51.100.20").call("POST", "/register", {"username": "anna", "password": PASSWORD, "role": "admin",
                                                       "status": "active"})
    u = next(u for u in admin.call("GET", "/users").json() if u["username"] == "anna")
    assert (u["role"], u["status"]) == ("viewer", "pending")


def test_register_is_limited_and_can_be_switched_off(admin, browser):
    b = browser("198.51.100.20")
    codes = [b.call("POST", "/register", {"username": f"user{i}", "password": PASSWORD}).status_code for i in range(6)]
    assert codes == [202] * 5 + [429]
    admin.call("PATCH", "/settings", {"signup": False})
    r = browser("198.51.100.21").call("POST", "/register", {"username": "late", "password": PASSWORD})
    assert r.json()["code"] == "signup_off"


@pytest.mark.parametrize("role", ["viewer", "operator"])
def test_only_admins_manage(add_user, role):
    b = add_user("anna", role)
    for method, path, body in (("GET", "/users", None), ("PATCH", "/users/1", {"role": "viewer"}),
                               ("GET", "/audit", None),
                               ("DELETE", "/users/1", None), ("PATCH", "/settings", {"signup": True}),
                               ("GET", "/settings", None)):
        assert b.call(method, path, body).status_code == 403, path
    assert b.call("GET", "/overview").json()["accounts_waiting"] is None


def test_switching_off_ends_the_session(admin, add_user):
    b = add_user("anna")
    assert b.call("GET", "/overview").status_code == 200
    admin.call("PATCH", f"/users/{b.id}", {"status": "disabled"})
    assert b.call("GET", "/overview").status_code == 401
    assert b.password("anna").json()["code"] == "disabled"


def test_admin_can_not_lock_himself_out(admin):
    assert admin.call("PATCH", "/users/1", {"status": "disabled"}).status_code == 409


def test_sessions_of_others_are_out_of_reach(admin, add_user):
    b = add_user("anna")
    own = admin.call("GET", "/auth/sessions").json()[0]["id"]
    assert b.call("DELETE", f"/auth/sessions/{own}").status_code == 404
    assert admin.call("GET", "/overview").status_code == 200


def test_overview_invents_nothing(admin):
    o = admin.call("GET", "/overview").json()
    assert o["servers"] == {"connected": False, "total": None, "online": None}
    assert o["containers"] is None and o["alerts"] is None


def test_audit_log_has_logins_and_no_secrets(admin, browser):
    browser().password("boss", "my secret guess")
    entries = admin.call("GET", "/audit").json()["entries"]
    assert {"setup", "login", "totp.setup", "setup.code"} <= {e["action"] for e in entries}
    assert any(e["action"] == "login" and e["result"] == "refused" for e in entries)
    assert "secret" not in str(entries)


def test_audit_log_can_not_be_changed(admin, db):
    for sql in ("UPDATE audit_log SET actor = 'x'", "DELETE FROM audit_log", "TRUNCATE audit_log"):
        with pytest.raises(DBAPIError), get_engine().begin() as c:
            c.execute(text(sql))
    assert cli.check_audit(db) == 0


def test_changed_audit_entry_is_found(admin, db):
    with get_engine().begin() as c:
        c.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
        c.execute(text("UPDATE audit_log SET actor = 'nobody' WHERE id = 2"))
        c.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
    assert audit.verify(db) == 2


def test_secrets_are_not_readable_in_the_database(admin, db):
    u = db.get(User, 1)
    assert admin.secret.encode() not in u.totp_secret
    assert u.password_hash.startswith("$argon2id$")


def test_database_can_go_back_and_forward(tables):
    from alembic import command
    command.downgrade(tables, "base")
    command.upgrade(tables, "head")
    command.check(tables)
