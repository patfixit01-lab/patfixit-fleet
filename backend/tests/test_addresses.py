"""Two customers can each have a server at the same private address. One never takes the other's place."""
import asyncssh
import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fleet import discovery, poller
from fleet.db import get_engine
from fleet.models import Host, Integration, Item, JoinCode

from .test_servers import public

AT = "192.168.1.10"
KEYS = [asyncssh.generate_private_key("ssh-ed25519") for _ in range(3)]


@pytest.fixture
def add(admin, browser):
    """Makes a join code, for a customer or not, and lets a server use it."""
    def go(customer="", key=0, address=AT, sender=None, name=""):
        made = admin.call("POST", "/hosts/join-code", {"control": True, "customer": customer})
        assert made.status_code == 201, made.text
        body = {"code": made.json()["code"], "hostname": name or f"pi-{key}", "address": address, "port": 22,
                "host_key": public(KEYS[key]), "control": True}
        return browser(sender or address).call("POST", "/join", body)
    return go


def rows(admin):
    return sorted((h["customer"], h["name"]) for h in admin.call("GET", "/hosts").json())


def approve_all(admin):
    for h in admin.call("GET", "/hosts").json():
        if h["status"] == "waiting":
            admin.call("POST", f"/hosts/{h['id']}/approve")


def test_each_customer_has_its_own(admin, add):
    assert add("Bakery", 0).status_code == 201
    approve_all(admin)
    assert add("Butcher", 1).status_code == 201
    approve_all(admin)
    assert rows(admin) == [("Bakery", "pi-0"), ("Butcher", "pi-1")]
    assert add("", 2, name="x", sender="198.51.100.9").status_code == 201  # unknown: an entry of its own
    assert rows(admin) == [("", "x"), ("Bakery", "pi-0"), ("Butcher", "pi-1")]


def test_without_customers_it_is_as_before(admin, add):
    assert add(key=0).status_code == 201
    assert add(key=1).status_code == 201  # still waiting: the new one takes its place
    assert rows(admin) == [("", "pi-1")]
    approve_all(admin)
    assert add(key=2, sender="198.51.100.9").json()["code"] == "address_taken"
    assert add(key=2).status_code == 201 and rows(admin) == [("", "pi-2")]  # installed again, same address


def test_one_without_a_customer_and_one_with(admin, add):
    add(key=0)
    approve_all(admin)
    assert add("Bakery", 1).status_code == 201
    assert rows(admin) == [("", "pi-0"), ("Bakery", "pi-1")]


def test_joining_again_finds_its_own_by_the_key(admin, add):
    add("Bakery", 0)
    add("Butcher", 1)
    approve_all(admin)
    # No customer chosen: the SSH key says which one it is.
    assert add("", 1, name="again").status_code == 201
    assert rows(admin) == [("Bakery", "pi-0"), ("Butcher", "again")]


def test_a_server_gets_a_customer_when_it_joins_again(admin, add):
    add("", 0)
    approve_all(admin)
    assert add("Bakery", 0).status_code == 201
    assert rows(admin) == [("Bakery", "pi-0")]


def test_a_customer_cannot_get_a_second_one_at_that_address(admin, add, db):
    add("Bakery", 0)
    approve_all(admin)
    assert add("Bakery", 1, sender="198.51.100.9").json()["code"] == "address_taken"


def test_moving_a_server_to_a_customer_that_has_that_address(admin, add):
    add("Bakery", 0)
    add("Butcher", 1)
    one = admin.call("GET", "/hosts").json()[0]
    other = "Butcher" if one["customer"] == "Bakery" else "Bakery"
    r = admin.call("PATCH", f"/hosts/{one['id']}", {"customer": other})
    assert r.status_code == 409 and AT in r.json()["message"]
    assert admin.call("PATCH", f"/hosts/{one['id']}", {"customer": ""}).status_code == 204
    assert admin.call("PATCH", f"/hosts/{one['id']}", {"customer": "Baker"}).status_code == 204


def test_the_database_refuses_it_too(admin, add, db):
    add(key=0)
    db.add(Host(name="y", address=AT, port=22, host_key="k", private_key=b"", status="waiting"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_a_code_goes_away_with_its_customer(admin, db):
    admin.call("POST", "/hosts/join-code", {"customer": "Bakery"})
    number = admin.call("GET", "/customers").json()[0]["id"]
    assert admin.call("DELETE", f"/customers/{number}").status_code == 204
    assert list(db.scalars(select(JoinCode))) == []


def test_each_can_have_its_app_checked_on_the_same_port(admin, add, db):
    add("Bakery", 0)
    add("Butcher", 1)
    approve_all(admin)
    for h in db.scalars(select(Host)).all():
        item = Item(host_id=h.id, kind="service", name="nginx", data={}, ignored=False)
        item.first_seen = item.last_seen = h.created_at
        db.add(item)
        db.flush()
        db.add(Integration(item_id=item.id, host_id=h.id, name="nginx", address=AT, port=80, way="http", path="/",
                           approved_by="boss", approved_at=h.created_at, health="new", note="", failures=0))
    db.commit()  # one for each
    a, b = db.scalars(select(Host).order_by(Host.id)).all()
    assert discovery.taken(db, a, AT, 80) and discovery.taken(db, a, AT, 81) is None
    db.execute(text("DELETE FROM integrations WHERE host_id = :h"), {"h": b.id})
    assert discovery.taken(db, b, AT, 80) is None


def test_a_device_at_the_address_of_another_customers_server_is_listed(admin, add, db):
    add("Bakery", 0)
    add("Butcher", 1, address="192.168.1.20")
    approve_all(admin)
    a, b = db.scalars(select(Host).order_by(Host.id)).all()
    db.add(Item(host_id=a.id, kind="interface", name="eth0", data={"mac": "aa:00:00:00:00:01", "addresses": [AT]},
                ignored=False, first_seen=a.created_at, last_seen=a.created_at))
    b.containers = {"neighbors": [{"mac": "bb:00:00:00:00:02", "ip": AT}]}
    db.flush()
    discovery.devices(db, [b], set())
    db.flush()
    assert db.scalar(select(Item.name).where(Item.kind == "device")) == "bb:00:00:00:00:02"


def test_a_wrong_key_says_that_another_has_this_address(admin, add, db):
    add("Bakery", 0)
    add("Butcher", 1)
    approve_all(admin)
    one = db.scalars(select(Host).order_by(Host.id)).first()
    poller.block(one.id, "The SSH host key changed.")
    db.expire_all()
    assert "same address" in db.get(Host, one.id).error


def test_the_step_back_refuses_to_lose_a_server(admin, add, tables, db):
    add("Bakery", 0)
    add("Butcher", 1)
    db.rollback()
    with pytest.raises(Exception, match="same address"):
        command.downgrade(tables, "0006")
    with Session(get_engine()) as fresh:
        assert len(list(fresh.scalars(select(Host)))) == 2


def test_the_step_back_and_forth(admin, add, tables, db):
    add("Bakery", 0)
    db.rollback()
    command.downgrade(tables, "0006")
    command.upgrade(tables, "head")
    assert rows(admin) == [("Bakery", "pi-0")]


def test_without_a_customer_a_code_never_takes_a_customers_server(admin, add):
    add("Bakery", 0)  # the only one at this address
    approve_all(admin)
    assert add("", 1).status_code == 201  # another machine, the key says so
    assert rows(admin) == [("", "pi-1"), ("Bakery", "pi-0")]


def test_two_without_a_customer_cannot_share_a_device_place(admin, add, db):
    add(key=0)
    h = db.scalars(select(Host)).one()
    for name in ("a", "b"):
        item = Item(host_id=None, kind="device", name=name, data={}, ignored=False, first_seen=h.created_at,
                    last_seen=h.created_at)
        db.add(item)
        db.flush()
        db.add(Integration(item_id=item.id, host_id=None, name=name, address=AT, port=80, way="tcp", path="/",
                           approved_by="boss", approved_at=h.created_at, health="new", note="", failures=0))
    with pytest.raises(IntegrityError):
        db.commit()
