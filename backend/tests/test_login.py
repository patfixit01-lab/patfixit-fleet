from sqlalchemy import text

from fleet import cli
from fleet.db import get_engine

from .conftest import BASE, PASSWORD


def test_setup_needs_the_code_from_the_server(browser, setup_code):
    b = browser()
    assert b.call("GET", "/state").json() == {"setup_needed": True, "signup": False}
    r = b.call("POST", "/setup", {"username": "boss", "password": PASSWORD, "setup_code": "AAAA-AAAA-AAAA-AAAA"})
    assert r.status_code == 403
    r = b.call("POST", "/setup", {"username": "boss", "password": PASSWORD, "setup_code": setup_code.lower()})
    assert r.status_code == 201
    r = b.call("POST", "/setup", {"username": "evil", "password": PASSWORD, "setup_code": setup_code})
    assert r.status_code == 409


def test_old_setup_code_is_refused(browser, setup_code):
    with get_engine().begin() as c:
        c.execute(text("""UPDATE settings SET value = jsonb_set(value, '{expires}', '"2020-01-01T00:00:00+00:00"')"""))
    r = browser().call("POST", "/setup", {"username": "boss", "password": PASSWORD, "setup_code": setup_code})
    assert r.status_code == 403


def test_no_setup_without_a_code(browser):
    r = browser().call("POST", "/setup", {"username": "boss", "password": PASSWORD, "setup_code": ""})
    assert r.status_code == 403


def test_setup_code_guessing_is_slowed_down(browser, setup_code):
    b = browser()
    for _ in range(5):
        b.call("POST", "/setup", {"username": "boss", "password": PASSWORD, "setup_code": "X"})
    r = b.call("POST", "/setup", {"username": "boss", "password": PASSWORD, "setup_code": setup_code})
    assert r.status_code == 429


def test_password_alone_opens_nothing(admin, browser):
    b = browser()
    assert b.password("boss").json()["stage"] == "password"
    for path in ("/overview", "/users", "/audit", "/auth/sessions", "/settings"):
        assert b.call("GET", path).status_code == 401, path
    assert b.call("POST", "/auth/totp/enroll").status_code == 409  # can't replace the authenticator


def test_login_with_code(admin, browser):
    b = browser(); b.secret = admin.secret
    b.password("boss")
    r = b.call("POST", "/auth/totp/verify", {"code": b.code()})
    assert r.json()["stage"] == "full" and r.json()["recovery_codes"] == []
    assert b.call("GET", "/overview").status_code == 200


def test_a_code_works_only_once(admin, browser):
    a, b = browser(), browser(); a.secret = b.secret = admin.secret
    a.password("boss"); b.password("boss")
    code = a.code()
    assert a.call("POST", "/auth/totp/verify", {"code": code}).status_code == 200
    assert b.call("POST", "/auth/totp/verify", {"code": code}).status_code == 401


def test_code_guessing_stops(admin, browser):
    b = browser(); b.secret = admin.secret
    b.password("boss")
    good = b.code()
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert b.call("POST", "/auth/totp/verify", {"code": bad}).status_code == 401
    assert b.call("POST", "/auth/totp/verify", {"code": good}).status_code == 429


def test_new_password_login_does_not_reset_the_code_limit(admin, browser):
    b = browser()
    for _ in range(5):
        b.password("boss")
        b.call("POST", "/auth/totp/verify", {"code": "000000"})
    b.password("boss")
    assert b.call("POST", "/auth/totp/verify", {"code": "000000"}).status_code == 429


def test_password_guessing_stops_but_only_there(admin, browser):
    b = browser()
    for _ in range(5):
        assert b.password("boss", "wrong password!").status_code == 401
    assert b.password("boss").status_code == 429
    assert browser("198.51.100.99").password("boss").status_code == 200


def test_unknown_user_looks_like_a_wrong_password(admin, browser):
    b = browser()
    known, unknown = b.password("boss", "wrong password!"), b.password("nobody", "wrong password!")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())


def test_recovery_code_works_once(admin, browser):
    code = admin.first["recovery_codes"][0]
    assert len(admin.first["recovery_codes"]) == 10
    b = browser(); b.password("boss")
    assert b.call("POST", "/auth/recovery", {"code": code.lower()}).json()["recovery_left"] == 9
    c = browser(); c.password("boss")
    assert c.call("POST", "/auth/recovery", {"code": code}).status_code == 401


def test_cookie_is_locked_down_and_new_after_the_code(admin, browser):
    b = browser(); b.secret = admin.secret
    r = b.password("boss")
    cookie = r.headers["set-cookie"].lower()
    assert all(x in cookie for x in ("__host-fleet=", "secure", "httponly", "samesite=strict", "path=/"))
    first = b.http.cookies["__Host-fleet"]
    b.call("POST", "/auth/totp/verify", {"code": b.code()})
    assert b.http.cookies["__Host-fleet"] != first
    b.http.cookies.set("__Host-fleet", first)
    assert b.call("GET", "/me").status_code == 401


def test_changes_need_the_csrf_token(admin):
    del admin.http.headers["x-csrf-token"]
    assert admin.call("PATCH", "/settings", {"signup": False}).status_code == 403


def test_other_websites_are_refused(browser, setup_code):
    b = browser()
    body = {"username": "boss", "password": PASSWORD, "setup_code": setup_code}
    assert b.call("POST", "/setup", body, headers={"origin": "https://evil.example"}).status_code == 403
    assert b.call("POST", "/setup", body, headers={"x-fleet": ""}).status_code == 403
    wrong = b.call("GET", "/state", headers={"host": "evil.example"})
    assert wrong.status_code == 421 and wrong.json()["code"] == "wrong_address"
    assert "install --hostname" in wrong.json()["message"] and "evil" not in wrong.text


def test_hostname_behind_a_proxy(browser, setup_code):
    b = browser()
    body = {"username": "boss", "password": PASSWORD, "setup_code": setup_code}
    name = {"host": "fleet.example.com"}
    assert b.call("GET", "/state", headers=name).status_code == 200
    assert b.call("POST", "/setup", body, headers=name | {"origin": "https://evil.example"}).status_code == 403
    assert b.call("POST", "/setup", body, headers=name | {"origin": "https://fleet.example.com"}).status_code == 201


def test_idle_and_old_sessions_end(admin):
    with get_engine().begin() as c:
        c.execute(text("UPDATE sessions SET last_seen_at = now() - interval '31 minutes'"))
    assert admin.call("GET", "/overview").status_code == 401


def test_session_ends_after_twelve_hours_even_when_used(admin):
    with get_engine().begin() as c:
        c.execute(text("UPDATE sessions SET expires_at = now()"))
    assert admin.call("GET", "/overview").status_code == 401


def test_logout(admin):
    token = admin.http.cookies["__Host-fleet"]
    assert admin.call("POST", "/auth/logout").status_code == 204
    admin.http.cookies.set("__Host-fleet", token)
    assert admin.call("GET", "/overview").status_code == 401


def test_password_change_ends_other_sessions(admin, browser):
    b = browser(); b.secret = admin.secret
    b.password("boss"); b.call("POST", "/auth/totp/verify", {"code": b.code()})
    new = "another long password"
    assert admin.call("POST", "/auth/password", {"current": "wrong", "new": new}).status_code == 403
    assert admin.call("POST", "/auth/password", {"current": PASSWORD, "new": new}).status_code == 204
    assert admin.call("GET", "/overview").status_code == 200
    assert b.call("GET", "/overview").status_code == 401
    assert browser().password("boss").status_code == 401


def test_errors_never_repeat_a_password(browser):
    r = browser().call("POST", "/register", {"username": "someone", "password": "short-pw"})
    assert r.status_code == 422 and "short-pw" not in r.text


def test_reset_on_the_server(admin, browser, db, capsys):
    assert cli.reset_user(db, "boss") == 0
    password = capsys.readouterr().out.strip()
    assert admin.call("GET", "/overview").status_code == 401
    b = browser()
    assert b.password("boss").status_code == 401
    assert len(b.login("boss", password)["recovery_codes"]) == 10


def test_setup_code_only_before_the_first_admin(admin, db):
    assert cli.setup_code(db) == 3


def test_headers(admin):
    r = admin.http.get("/healthz")
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"


def test_too_large(browser):
    r = browser().call("POST", "/register", {"username": "x" * 70000, "password": PASSWORD})
    assert r.status_code == 413


def test_ready_only_from_the_server_itself(browser):
    b = browser()
    assert b.http.get("/readyz", headers={"host": "127.0.0.1"}).json()["status"] == "ready"
    assert b.http.get("/api/v1/state", headers={"host": "127.0.0.1"}).status_code == 421
    assert b.http.get(f"{BASE}/api/v1/nothing").status_code == 404
