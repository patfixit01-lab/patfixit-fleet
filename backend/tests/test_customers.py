"""A user sees the servers of their own customers and nothing of the others.
Another customer's server doesn't exist for them."""
from typing import get_args

import pytest
from alembic import command
from fastapi.routing import APIRoute
from sqlalchemy import select, text

from fleet import discovery, operations
from fleet.auth import Admin, caller
from fleet.db import get_engine
from fleet.main import app
from fleet.models import AuditEntry, Host, Item

from .test_discovery import box, put
from .test_servers import join  # noqa: F401  (a fixture)

SECRET = "zebra"  # only in the things of customer B. No answer to a user of customer A may hold it.

# Every route that a normal user can call. A new one fails the test below until someone has thought about customers.
WITH_SERVER = {"/hosts/{host_id}/history", "/hosts/{host_id}/containers/{name}/report",
               "/hosts/{host_id}", "/hosts/{host_id}/refresh", "/hosts/{host_id}/console", "/hosts/{host_id}/services",
               "/hosts/{host_id}/operations", "/hosts/{host_id}/apps",
               "/hosts/{host_id}/install", "/hosts/{host_id}/containers/{name}/logs"}
LISTS = {"/overview", "/hosts", "/running", "/operations", "/discovery", "/discovery/changes", "/inventory",
         "/integrations"}
OTHERS = {"/operations/{op_id}", "/operations/list", "/discovery/changes/reviewed", "/discovery/scan", "/actions",
          "/console"}
# About the login and the own account only, or before the login.
NO_SERVERS = {"/state", "/setup", "/register", "/me", "/auth/login", "/auth/totp/enroll", "/auth/totp/verify",
              "/auth/fresh-code", "/auth/recovery", "/auth/logout", "/auth/sessions", "/auth/sessions/{session_id}",
              "/auth/password", "/join"}


def api_routes(routes=None):
    """All routes, also those of included routers."""
    for r in app.routes if routes is None else routes:
        if isinstance(r, APIRoute):
            if r.path.startswith("/api/v1"):
                yield r
        elif hasattr(r, "original_router"):
            yield from api_routes(r.original_router.routes)


def uses(d, wanted):
    return d.call is wanted or any(uses(x, wanted) for x in d.dependencies)


def test_every_route_for_users_is_known_here():
    admin_only = get_args(Admin)[1].dependency
    routes = list(api_routes())
    assert len(routes) > 50
    found = {r.path.removeprefix("/api/v1") for r in routes if uses(r.dependant, caller)}
    assert found == WITH_SERVER | LISTS | OTHERS
    rest = {r.path.removeprefix("/api/v1") for r in routes
            if not uses(r.dependant, caller) and not uses(r.dependant, admin_only)}
    assert rest == NO_SERVERS


@pytest.fixture
def two(admin, join, db):  # noqa: F811
    """Server 1 belongs to Acme, 2 to Beta, 3 to nobody."""
    for i, name in enumerate(("pi-a", f"pi-{SECRET}", f"pi-{SECRET}-free")):
        join(f"198.51.100.{60 + i}", name, control=True)
        admin.call("POST", f"/hosts/{i + 1}/approve")
    put(db)
    for n in (2, 3):
        put(db, n, containers=[box(f"{SECRET}-app", "nginx:1", "0.0.0.0:8096->80/tcp")], services=[], units=[],
            interfaces=[{"name": SECRET, "mac": f"aa:bb:cc:00:00:0{n}", "addresses": []}],
            neighbors=[{"ip": "192.168.7.9", "mac": "aa:bb:cc:00:00:99"}])
    admin.call("PATCH", "/hosts/1", {"customer": "Acme"})
    admin.call("PATCH", "/hosts/2", {"customer": f"Beta {SECRET}"})
    admin.call("PATCH", "/discovery", {"onboarding": "ask"})
    discovery.scan()
    for n in (1, 2, 3):
        admin.call("POST", f"/hosts/{n}/operations", {"action": "apps.check"})
    return {c["name"].split()[0]: c["id"] for c in admin.call("GET", "/customers").json()}


@pytest.fixture
def otto(two, add_user):
    return add_user("otto", "operator", customers=[two["Acme"]], all_customers=False)


def test_lists_hold_only_the_own_customer(admin, otto):
    for path in LISTS:
        everything, own = admin.call("GET", path), otto.call("GET", path)
        assert own.status_code == 200 and SECRET not in own.text, path
        if path not in ("/overview", "/discovery"):
            assert own.json() and SECRET in everything.text, f"{path} proves nothing"
    assert [h["id"] for h in otto.call("GET", "/hosts").json()] == [1]
    assert otto.call("GET", "/overview").json()["servers"]["total"] == 1
    d, all_ = otto.call("GET", "/discovery").json(), admin.call("GET", "/discovery").json()
    assert d["counts"]["server"] == 1 and all_["counts"]["server"] == 3
    assert d["unreviewed"] < all_["unreviewed"] and d["available"] < all_["available"]
    assert "device" not in d["counts"] and all_["counts"]["device"]  # nobody knows whose device it is


def test_filters_dont_open_a_side_door(admin, otto):
    for path in ("/operations?host_id=2", "/inventory?host_id=2", "/inventory?kind=device"):
        assert otto.call("GET", path).json() == [] != admin.call("GET", path).json()


def test_another_customers_server_does_not_exist(admin, otto, db):
    body = {"/hosts/{host_id}/console": {"line": "uptime"}, "/hosts/{host_id}/operations": {"action": "apps.check"},
            "/hosts/{host_id}/install": {"apps": ["ntfy"]}}
    tried = set()
    for r in api_routes():
        path = r.path.removeprefix("/api/v1")
        if path not in WITH_SERVER or not uses(r.dependant, caller):
            continue
        tried.add(path)
        for method in r.methods:
            answers = [otto.call(method, path.format(host_id=n, name="x"), body.get(path)) for n in (2, 3, 999)]
            assert {a.status_code for a in answers} == {404}, path
            assert len({a.text for a in answers}) == 1, "the answer tells that the server exists"
    assert tried == WITH_SERVER
    theirs, own = (admin.call("GET", f"/operations?host_id={n}").json()[0]["id"] for n in (2, 1))
    assert otto.call("GET", f"/operations/{theirs}").status_code == 404
    assert otto.call("DELETE", f"/operations/{theirs}").status_code == 404
    assert otto.call("GET", f"/operations/{own}").status_code == 200


def test_a_list_of_apps_stays_with_the_own(otto):
    body = {"action": "container.restart", "items": [{"host_id": n, "target": "web"} for n in (1, 2, 999)]}
    own, theirs, nowhere = otto.call("POST", "/operations/list", body).json()
    assert own["host_id"] == 1 and "id" in own
    assert theirs["error"] == nowhere["error"] and SECRET not in str(theirs)


def test_one_action_on_many_servers_stays_with_the_own(otto, db):
    for o in operations.open_operations():
        operations.change(o, status="succeeded")
    r = otto.call("POST", "/operations", {"action": "apps.check", "host_ids": [1, 2, 3, 999]}).json()
    assert [x.get("status") for x in r] == ["queued", None, None, None]
    assert {x["error"] for x in r[1:]} == {"This server doesn't exist."}


def test_reviewing_leaves_the_others_changes_open(admin, otto):
    before = admin.call("GET", "/discovery").json()["unreviewed"]
    own = otto.call("GET", "/discovery").json()["unreviewed"]
    assert otto.call("POST", "/discovery/changes/reviewed", {"up_to": 10**6}).status_code == 204
    assert admin.call("GET", "/discovery").json()["unreviewed"] == before - own > 0


def test_names_that_shall_be_left_out_are_not_shown(admin, otto):
    admin.call("PATCH", "/discovery", {"exclude": [SECRET]})
    assert otto.call("GET", "/discovery").json()["policy"]["exclude"] == []


def test_a_new_account_sees_nothing_until_an_admin_says_so(admin, two, add_user):
    nora = add_user("nora", "operator", all_customers=False)
    assert nora.call("GET", "/hosts").json() == [] and nora.call("GET", "/hosts/1").status_code == 404
    assert nora.call("GET", "/me").json()["sees_nothing"] is True
    rights = {"customers": [two["Acme"], two["Beta"]]}
    assert admin.call("PATCH", f"/users/{nora.id}", rights).status_code == 200
    assert nora.call("GET", "/hosts").status_code == 401  # new rights start with a new login
    row = next(u for u in admin.call("GET", "/users").json() if u["username"] == "nora")
    assert row["customers"] == sorted(rights["customers"]) and row["all_customers"] is False
    assert admin.call("PATCH", f"/users/{nora.id}", {"customers": [999]}).status_code == 422


def test_rights_end_at_once_when_a_server_moves(admin, otto, two):
    assert otto.call("GET", "/hosts/1").status_code == 200
    admin.call("PATCH", "/hosts/1", {"customer": f"Beta {SECRET}"})
    assert otto.call("GET", "/hosts/1").status_code == 404


def test_customers_are_for_admins(admin, otto, two, db):
    for method, path, body in (("GET", "/customers", None), ("PATCH", "/customers/1", {"name": "x"}),
                               ("DELETE", "/customers/1", None)):
        assert otto.call(method, path, body).status_code == 403
    assert admin.call("PATCH", f"/customers/{two['Acme']}", {"name": "Acme Ltd"}).status_code == 204
    assert admin.call("GET", "/hosts/1").json()["customer"] == "Acme Ltd"
    assert otto.call("GET", "/hosts/1").status_code == 200  # a new name takes no right away
    assert admin.call("PATCH", f"/customers/{two['Acme']}", {"name": f"Beta {SECRET}"}).status_code == 409
    assert admin.call("DELETE", f"/customers/{two['Acme']}").json()["code"] == "in_use"
    admin.call("PATCH", "/hosts/1", {"customer": ""})
    assert admin.call("DELETE", f"/customers/{two['Acme']}").status_code == 204
    assert admin.call("DELETE", f"/customers/{two['Acme']}").status_code == 404
    assert {"customer.change", "customer.remove"} <= {e.action for e in db.scalars(select(AuditEntry))}


def test_moving_a_server_to_a_customer_needs_a_new_code(admin, two, db):
    db.execute(text("UPDATE sessions SET code_at = now() - interval '6 minutes'"))
    db.commit()
    assert admin.call("PATCH", "/hosts/1", {"customer": "Other"}).json()["code"] == "code_needed"
    assert admin.call("PATCH", "/hosts/1", {"name": "new-name", "customer": "Acme"}).status_code == 204


def test_tokens_of_admins_still_see_everything(admin, two, browser):
    token = admin.call("POST", "/tokens", {"name": "x", "scope": "read"}).json()["token"]
    assert len(browser().call("GET", "/hosts", headers={"authorization": f"Bearer {token}"}).json()) == 3


def test_update_keeps_names_and_rights_and_goes_back(admin, two, otto, tables, db):
    def names(column="(SELECT name FROM customers c WHERE c.id = customer_id)"):
        with get_engine().begin() as c:
            return [n or "" for n in c.scalars(text(f"SELECT {column} FROM hosts ORDER BY id"))]  # noqa: S608
    before = names()
    db.close()
    command.downgrade(tables, "0005")
    try:
        assert names("customer") == before == ["Acme", f"Beta {SECRET}", ""]
    finally:
        command.upgrade(tables, "head")
    assert names() == before
    with get_engine().begin() as c:  # who could see everything before can still do so
        assert set(c.scalars(text("SELECT all_customers FROM users"))) == {True}
    db.expire_all()
    assert db.scalars(select(Host)).all() and db.scalars(select(Item)).all()
