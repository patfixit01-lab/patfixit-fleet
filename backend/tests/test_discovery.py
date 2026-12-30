"""Discovery: the baseline, changes, what things are, approving checks, and trouble that must not spread."""

import asyncio
import importlib.util
import json
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from fleet import alerts, catalog, discovery, poller
from fleet.auth import now
from fleet.models import AuditEntry, Host, Integration, Item
from fleet.reports import ContainerReport

from .test_msp import inbox  # noqa: F401
from .test_servers import join  # noqa: F401

MAC, NAS = "aa:bb:cc:00:00:01", "aa:bb:cc:00:00:99"


def box(name, image, ports="", **more):
    return {"name": name, "image": image, "state": "running", "ports": ports} | more


BASE = {
    "docker": "ok",
    "containers": [
        box(
            "jellyfin",
            "jellyfin/jellyfin:10.11.0",
            "0.0.0.0:8096->8096/tcp",
            project="media",
            source="https://github.com/jellyfin/jellyfin",
            depends=["db"],
        ),
        box("db", "postgres:17", "", project="media"),
        box("mystery", "me/own:latest", "127.0.0.1:99->99/tcp"),
    ],
    "services": [{"name": "nginx.service", "description": "web", "ports": [80]}],
    "units": ["cron.service"],
    "interfaces": [{"name": "eth0", "mac": MAC, "addresses": ["198.51.100.30"]}],
    "neighbors": [{"ip": "192.168.7.9", "mac": NAS}],
    "guests": None,
}


def put(db, number=1, platform="linux", age=0, **change):
    h = db.get(Host, number)
    h.containers = ContainerReport.model_validate(BASE | change).model_dump()
    h.system = {"disks": [], "os": "Debian 13", "kernel": "6.12", "agent": 6, "platform": platform}
    h.seen_at = now() - timedelta(minutes=age)
    db.commit()


@pytest.fixture
def one(admin, join, db):  # noqa: F811
    join(control=True)
    admin.call("POST", "/hosts/1/approve")
    put(db)
    admin.call("PATCH", "/discovery", {"onboarding": "ask"})
    assert discovery.due()
    discovery.scan()
    return 1


def test_known_apps_are_checked_without_a_click(admin, join, db):  # noqa: F811
    join(control=True)
    admin.call("POST", "/hosts/1/approve")
    put(db)
    discovery.scan()
    assert [(i["name"], i["state"]) for i in admin.call("GET", "/integrations").json() if i["state"] == "installed"] \
        == [("jellyfin", "installed"), ("nginx.service", "installed")]


def changes(admin):
    return [
        (c["change"], c["kind"], c["name"])
        for c in admin.call("GET", "/discovery/changes").json()
        if c["change"] != "baseline"
    ]


# -------------------------------------------------------------- What it finds
def test_the_first_look_is_the_baseline(admin, one):
    all_ = admin.call("GET", "/discovery/changes").json()
    assert [(c["change"], c["host"]) for c in all_] == [("baseline", "pi-1")]
    kinds = {(i["kind"], i["name"]) for i in admin.call("GET", "/inventory").json()}
    assert {
        ("container", "jellyfin"),
        ("project", "media"),
        ("service", "nginx.service"),
        ("unit", "cron.service"),
        ("interface", "eth0"),
        ("server", "pi-1"),
        ("device", NAS),
    } <= kinds
    assert not discovery.due()


@pytest.mark.parametrize("platform", ["linux", "windows"])
def test_changes_are_found(admin, one, db, platform):
    put(db, platform=platform)
    discovery.scan()
    c = [
        box("jellyfin", "jellyfin/jellyfin:10.12.0", "0.0.0.0:8097->8096/tcp", project="media", depends=["db"]),
        box("ntfy", "binwiederhier/ntfy", "0.0.0.0:80->80/tcp"),
        box("mystery", "me/own:latest", "127.0.0.1:99->99/tcp"),
    ]
    put(
        db,
        platform=platform,
        containers=c,
        units=["cron.service", "new.service"],
        services=[{"name": "nginx.service", "description": "web", "ports": [80, 443]}],
        interfaces=[{"name": "eth0", "mac": MAC, "addresses": ["198.51.100.31"]}],
        neighbors=[{"ip": "192.168.7.10", "mac": NAS}, {"ip": "192.168.7.11", "mac": "aa:bb:cc:00:00:98"}],
    )
    discovery.scan()
    assert sorted(changes(admin)) == sorted(
        [
            ("new", "container", "ntfy"),
            ("gone", "container", "db"),
            ("changed", "container", "jellyfin"),
            ("changed", "service", "nginx.service"),
            ("new", "unit", "new.service"),
            ("changed", "interface", "eth0"),
            ("changed", "device", NAS),
            ("new", "device", "aa:bb:cc:00:00:98"),
        ]
    )
    said = {c["name"]: c["detail"] for c in admin.call("GET", "/discovery/changes").json()}
    assert "10.11.0 -> jellyfin/jellyfin:10.12.0" in said["jellyfin"] and "8097" in said["jellyfin"]
    assert "new port 443" in said["nginx.service"] and "198.51.100.31" in said["eth0"]
    put(db, platform=platform, containers=[*c, BASE["containers"][1]])
    discovery.scan()
    assert ("back", "container", "db") in changes(admin)


def test_nothing_new_writes_nothing(admin, one, db):
    before = len(list(db.scalars(select(AuditEntry))))
    discovery.scan()
    assert changes(admin) == [] and len(list(db.scalars(select(AuditEntry)))) == before


def test_what_cannot_be_read_is_not_gone(admin, one, db):
    put(db, docker="no answer", containers=[], units=None, interfaces=None, neighbors=None)
    discovery.scan()
    assert changes(admin) == []
    put(db, age=10, containers=[])
    discovery.scan()
    assert changes(admin) == [] and "Offline" in admin.call("GET", "/discovery").json()["errors"]["pi-1"]


def test_a_newer_program_on_the_server_is_not_a_change(admin, join, db):  # noqa: F811
    join()
    admin.call("POST", "/hosts/1/approve")
    put(db, units=None, interfaces=None, neighbors=None)
    discovery.scan()
    put(db)
    discovery.scan()
    assert changes(admin) == []


def test_one_bad_server_does_not_stop_the_others(admin, join, db, monkeypatch):  # noqa: F811
    for i in (1, 2):
        join(f"198.51.100.{60 + i}", f"pi-{i}")
        admin.call("POST", f"/hosts/{i}/approve")
        put(db, i)
    real = discovery.read

    def read(h):
        if h.id == 1:
            raise RuntimeError("broken")
        return real(h)

    monkeypatch.setattr(discovery, "read", read)
    discovery.scan()
    assert {i["host"] for i in admin.call("GET", "/inventory?kind=container").json()} == {"pi-2"}
    assert list(admin.call("GET", "/discovery").json()["errors"]) == ["pi-1"]
    assert admin.call("GET", "/hosts/1").json()["online"]


def test_a_server_that_moved_to_another_address_is_noticed(admin, one, join, db):  # noqa: F811
    join("198.51.100.62", "pi-2")
    admin.call("POST", "/hosts/2/approve")
    put(db, age=10)
    put(db, 2, containers=[], interfaces=[], neighbors=[{"ip": "192.168.1.43", "mac": MAC}])
    discovery.scan()
    discovery.scan()
    moved = [c for c in admin.call("GET", "/discovery/changes").json() if "192.168.1.43" in c["detail"]]
    assert len(moved) == 1 and moved[0]["name"] == "pi-1"


def test_a_device_exists_only_once(one, db):
    db.add(Item(host_id=None, kind="device", name=NAS, data={}, first_seen=now(), last_seen=now()))
    with pytest.raises(IntegrityError):
        db.flush()


def test_exceptions_and_interval(admin, one, db, add_user):
    assert admin.call("PATCH", "/discovery", {"minutes": 0}).status_code == 422
    assert admin.call("PATCH", "/discovery", {"minutes": 60, "exclude": ["NTFY", " "]}).json()["exclude"] == ["NTFY"]
    put(db, containers=[*BASE["containers"], box("ntfy", "binwiederhier/ntfy", "0.0.0.0:81->80/tcp")])
    discovery.scan()
    assert changes(admin) == []
    assert "ntfy" not in {x["name"] for x in admin.call("GET", "/integrations").json()}
    otto = add_user("otto", "operator")
    assert otto.call("PATCH", "/discovery", {"minutes": 5}).status_code == 403
    assert otto.call("POST", "/discovery/scan").status_code == 202 and discovery.Asked.wanted
    discovery.Asked.wanted = False
    assert add_user("vic", "viewer", "198.51.100.21").call("POST", "/discovery/scan").status_code == 403


def test_reviewing(admin, one, db):
    put(db, containers=[])
    discovery.scan()
    n = admin.call("GET", "/discovery").json()["unreviewed"]
    newest = admin.call("GET", "/discovery/changes?open_only=true").json()[0]["id"]
    assert n >= 3 and admin.call("POST", "/discovery/changes/reviewed", {"up_to": newest}).status_code == 204
    assert admin.call("GET", "/discovery").json()["unreviewed"] == 0
    assert {"discovery.change", "discovery.reviewed"} <= {e.action for e in db.scalars(select(AuditEntry))}


def test_changes_are_told_but_not_the_noise(admin, one, db, inbox):  # noqa: F811
    got, url, _ = inbox
    admin.call("PATCH", "/alert-channels", {"ntfy_url": url})
    put(
        db,
        units=["cron.service", "more.service"],
        neighbors=[{"ip": "192.168.7.12", "mac": "aa:bb:cc:00:00:97"}],
        containers=[*BASE["containers"], box("ntfy", "binwiederhier/ntfy")],
    )
    discovery.scan()
    assert len(got) == 1 and "ntfy" in got[0][2] and "more.service" not in got[0][2] and "192.168.7.12" not in got[0][2]
    admin.call("PATCH", "/discovery", {"notify": False})
    put(db)
    discovery.scan()
    assert len(got) == 1


# ------------------------------------------------------------------ What it is
@pytest.mark.parametrize(
    ("kind", "name", "image", "key"),
    [
        ("container", "x", "ghcr.io/wazuh/wazuh-dashboard:4.9.0", "wazuh"),
        ("container", "x", "postgres@sha256:abc", "postgres"),
        ("container", "x", "registry.local:5000/library/redis:7", "redis"),
        ("container", "x", "me/own", None),
        ("container", "x", "jc21/nginx-proxy-manager:latest", "npm"),
        ("container", "jellyfin", "me/own", None),
        ("service", "pveproxy.service", "", "proxmox"),
        ("service", "MSSQL$EXPRESS", "", "mssql"),
        ("service", "W3SVC", "", "iis"),
        ("service", "postgresql@16-main.service", "", "postgres"),
        ("service", "VeeamBackupSvc", "", "veeam"),
        ("unit", "nginx.service", "", None),
    ],
)
def test_products(kind, name, image, key):
    p = catalog.product_of(kind, name, image)
    assert (p.key if p else None) == key


def test_the_catalog_is_sound():
    assert len(catalog.BY_KEY) == len(catalog.PRODUCTS)
    for p in catalog.PRODUCTS:
        assert p.modules and set(p.modules) <= set(catalog.MODULES), p.key
        assert (p.images or p.services) and p.path.startswith("/") and p.way in ("http", "https", "tcp"), p.key


def test_ports_and_versions():
    assert discovery.ports_of("0.0.0.0:80-81->80-81/tcp, 127.0.0.1:5432->5432/tcp, 9000/tcp") == {
        "80/tcp": (80, True),
        "5432/tcp": (5432, False),
    }
    assert catalog.split_image("jellyfin/jellyfin:10.11.0")[1] == "10.11.0"
    assert catalog.split_image("localhost:5000/app")[1] == "" and catalog.split_image("a:latest")[1] == ""


def test_the_integrations_center(admin, one):
    x = {i["name"]: i for i in admin.call("GET", "/integrations").json()}
    j = x["jellyfin"]
    assert (j["product"], j["version"], j["state"], j["depends"]) == ("Jellyfin", "10.11.0", "available", ["db"])
    assert "Application Management" in j["modules"] and "Mobile Operations" in j["modules"]
    assert "http://198.51.100.30:8096/health" in j["access"] and "API key" in j["api"] and "github.com" in j["source"]
    assert (
        x["db"]["state"] == "unsupported" and x["mystery"]["state"] == "unsupported"
    )  # no port, or only on the server
    assert x["nginx.service"]["state"] == "available"
    only = admin.call("GET", "/inventory?module=Network Operations").json()
    assert {"interface", "device", "service"} == {i["kind"] for i in only}


def test_the_same_product_twice_on_a_server_is_marked(admin, one, db):
    put(db, containers=[*BASE["containers"], box("jellyfin2", "linuxserver/jellyfin", "0.0.0.0:8099->8096/tcp")])
    discovery.scan()
    x = {i["name"]: i["twice"] for i in admin.call("GET", "/integrations").json()}
    assert x["jellyfin"] and x["jellyfin2"] and not x["db"]


# ------------------------------------------------------------------- Approving
class Page(BaseHTTPRequestHandler):
    status = 200
    seen: list = []

    def do_GET(self):
        Page.seen.append((self.path, dict(self.headers)))
        self.send_response(Page.status)
        self.end_headers()

    def log_message(self, *_):
        pass


@pytest.fixture
def page(db, one, monkeypatch):
    """Jellyfin really answers, on this machine."""
    server = HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Page.status, Page.seen = 200, []
    h = db.get(Host, 1)
    h.address = "127.0.0.1"
    put(db, containers=[box("jellyfin", "jellyfin/jellyfin", f"0.0.0.0:{server.server_port}->8096/tcp")], services=[])
    discovery.scan()
    yield server
    server.shutdown()


def item(admin, name):
    return next(i for i in admin.call("GET", "/inventory").json() if i["name"] == name)["id"]


def test_approve_check_break_and_recover(admin, page, db, add_user):
    number = item(admin, "jellyfin")
    assert add_user("otto", "operator").call("POST", "/integrations", {"item_id": number}).status_code == 403
    r = admin.call("POST", "/integrations", {"item_id": number})
    assert r.status_code == 201 and r.json()["health"] == "ok"
    assert Page.seen[0][0] == "/health" and not {"authorization", "cookie"} & {k.lower() for k in Page.seen[0][1]}
    assert admin.call("POST", "/integrations", {"item_id": number}).json()["code"] == "duplicate"
    e = [e for e in db.scalars(select(AuditEntry)) if e.action == "integration.approve"]
    assert len(e) == 1 and e[0].actor == "boss" and "jellyfin" in e[0].target
    Page.status = 503
    asyncio.run(discovery.check_all())
    assert not admin.call("GET", "/hosts/1").json()["problems"]  # once is not a problem yet
    asyncio.run(discovery.check_all())
    assert any("jellyfin doesn't answer" in p["text"] for p in admin.call("GET", "/hosts/1").json()["problems"])
    alerts.check()
    Page.status = 401  # asks for a password: it is alive
    asyncio.run(discovery.check_all())
    x = next(i for i in admin.call("GET", "/integrations").json() if i["name"] == "jellyfin")
    assert (x["state"], x["health"]) == ("installed", "ok") and x["advice"][0]["on"]


def test_two_things_on_one_port_are_one_check(admin, page, db):
    first = item(admin, "jellyfin")
    admin.call("POST", "/integrations", {"item_id": first})
    put(
        db,
        containers=[
            box("jellyfin", "jellyfin/jellyfin", f"0.0.0.0:{page.server_port}->8096/tcp"),
            box("copy", "jellyfin/jellyfin", f"0.0.0.0:{page.server_port}->8096/tcp"),
        ],
    )
    discovery.scan()
    assert admin.call("POST", "/integrations", {"item_id": item(admin, "copy")}).json()["code"] == "duplicate"


def test_what_is_removed_is_no_alarm_and_comes_back(admin, page, db):
    admin.call("POST", "/integrations", {"item_id": item(admin, "jellyfin")})
    port = page.server_port
    put(db, containers=[], services=[])
    discovery.scan()
    db.expire_all()
    assert db.scalar(select(Integration.health)) == "gone" and discovery.to_check() == []
    assert not admin.call("GET", "/hosts/1").json()["problems"]
    put(db, containers=[box("jellyfin", "jellyfin/jellyfin", f"0.0.0.0:{port}->8096/tcp")], services=[])
    discovery.scan()
    asyncio.run(discovery.check_all())
    db.expire_all()
    assert db.scalar(select(Integration.health)) == "ok"


def test_an_app_that_became_local_only_is_no_alarm_and_comes_back(admin, page, db):
    admin.call("POST", "/integrations", {"item_id": item(admin, "jellyfin")})
    port = page.server_port
    put(db, containers=[box("jellyfin", "jellyfin/jellyfin", "127.0.0.1:8097->8096/tcp")], services=[])
    discovery.scan()
    db.expire_all()
    assert db.scalar(select(Integration.health)) == "gone" and discovery.to_check() == []
    assert "server itself" in db.scalar(select(Integration.note))
    assert not admin.call("GET", "/hosts/1").json()["problems"]
    put(db, containers=[box("jellyfin", "jellyfin/jellyfin", f"0.0.0.0:{port}->8096/tcp")], services=[])
    discovery.scan()
    asyncio.run(discovery.check_all())
    db.expire_all()
    assert db.scalar(select(Integration.health)) == "ok"


def test_an_app_that_stopped_is_still_checked(admin, page, db):
    admin.call("POST", "/integrations", {"item_id": item(admin, "jellyfin")})
    put(db, containers=[box("jellyfin", "jellyfin/jellyfin", "", state="exited")], services=[])
    discovery.scan()
    assert len(discovery.to_check()) == 1


def test_a_followed_service_keeps_being_followed(admin, page, db):
    """A service lists its ports as numbers, a container as text."""
    port = page.server_port

    def nginx(at):
        put(db, containers=[], services=[{"name": "nginx.service", "description": "web", "ports": [at]}])
        discovery.scan()

    nginx(9)
    assert admin.call("POST", "/integrations", {"item_id": item(admin, "nginx.service")}).status_code < 300
    nginx(port)
    db.expire_all()
    assert db.scalar(select(Integration.port)) == port
    asyncio.run(discovery.check_all())
    db.expire_all()
    assert db.scalar(select(Integration.health)) == "ok"


def test_policy_auto_takes_known_products_only_and_respects_a_no(admin, page, db):
    port = page.server_port
    put(
        db,
        containers=[
            box("jellyfin", "jellyfin/jellyfin", f"0.0.0.0:{port}->8096/tcp"),
            box("mystery", "me/own", "0.0.0.0:5555->99/tcp"),
        ],
        services=[],
    )
    discovery.scan()
    assert not list(db.scalars(select(Integration)))  # the policy 'ask' adds nothing
    admin.call("PATCH", "/discovery", {"onboarding": "auto"})
    discovery.scan()
    rows = list(db.scalars(select(Integration)))
    assert [(i.name, i.approved_by) for i in rows] == [("jellyfin", "policy auto")]
    assert admin.call("DELETE", f"/integrations/{rows[0].id}").status_code == 204
    discovery.scan()
    db.expire_all()
    assert not list(db.scalars(select(Integration)))


def test_any_other_device_by_port(admin, one, db, monkeypatch):
    number = item(admin, NAS)
    assert admin.call("POST", "/integrations", {"item_id": number}).json()["code"] == "port_needed"
    answers = iter(["", "No answer", "No answer"])

    async def alive(*at, **_):
        assert at == ("192.168.7.9", 443, "https", "/")
        return next(answers)

    monkeypatch.setattr(discovery, "alive", alive)
    sent = []
    monkeypatch.setattr(alerts, "send", lambda c, title, *a: sent.append(title) or [])
    assert admin.call("POST", "/integrations", {"item_id": number, "port": 443}).json()["health"] == "ok"
    asyncio.run(discovery.check_all())
    asyncio.run(discovery.check_all())
    assert sent == ["Problem: 192.168.7.9"]
    row = next(i for i in admin.call("GET", "/inventory?kind=device").json())
    assert row["health"] == "bad" and row["port"] == 443


def test_only_apps_and_devices_can_be_checked(admin, one):
    assert admin.call("POST", "/integrations", {"item_id": item(admin, "eth0")}).status_code == 404
    assert admin.call("POST", "/integrations", {"item_id": 9999}).status_code == 404
    assert admin.call("POST", "/integrations", {"item_id": item(admin, "db")}).json()["code"] == "unsupported"


def test_nothing_answers():
    assert "Nothing answers" in asyncio.run(discovery.alive("127.0.0.1", 1, "http", "/"))

    async def silent():
        async def nothing(reader, writer):
            await asyncio.sleep(2)
            writer.close()

        server = await asyncio.start_server(nothing, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        return await discovery.alive("127.0.0.1", port, "http", "/", 0.3), await discovery.alive(
            "127.0.0.1", port, "tcp", "/"
        )

    assert asyncio.run(silent()) == ("No answer", "")


def test_removing_a_server_removes_its_things_but_not_the_history(admin, one, db):
    admin.call("DELETE", "/hosts/1")
    assert not [i for i in db.scalars(select(Item)) if i.kind != "device"]
    assert admin.call("GET", "/discovery/changes").json()[0]["host"] == "pi-1"


# --------------------------------------------------------- The program on Linux
def collector():
    spec = importlib.util.spec_from_file_location(
        "collect", Path(__file__).parents[1] / "fleet" / "agent" / "collect.py"
    )
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_network_of_a_linux_server(monkeypatch):
    m = collector()
    cards = [
        {"ifname": "eth0", "address": MAC, "addr_info": [{"local": "192.168.1.5", "scope": "global"}]},
        {"ifname": "docker0", "address": "02:42:00:00:00:01"},
        {"ifname": "veth12ab"},
        {"ifname": "br-0123456789ab"},
    ]
    near = [
        {"dst": "192.168.1.9", "dev": "eth0", "lladdr": NAS.upper(), "state": ["STALE"]},
        {"dst": "192.168.1.8", "dev": "eth0", "state": ["FAILED"]},
        {"dst": "172.17.0.2", "dev": "docker0", "lladdr": "02:42:ac:11:00:02", "state": ["REACHABLE"]},
    ]
    monkeypatch.setattr(m, "run", lambda *c, timeout=0: json.dumps(near if "neigh" in c else cards))
    assert m.network() == (
        [{"name": "eth0", "mac": MAC, "addresses": ["192.168.1.5"]}],
        [{"ip": "192.168.1.9", "mac": NAS}],
    )
    monkeypatch.setattr(m, "run", lambda *c, timeout=0: None)
    assert m.network() == (None, None)


def test_proxmox_machines_come_without_their_secrets(monkeypatch, tmp_path):
    m = collector()
    (tmp_path / "qemu-server").mkdir()
    (tmp_path / "qemu-server" / "100.conf").write_text("cipassword: secret\nname: web\n\n[before]\nname: old\n")
    real, real_dir = m.glob.glob, m.os.path.isdir
    monkeypatch.setattr(m.glob, "glob", lambda p: real(p.replace("/etc/pve", str(tmp_path))))
    monkeypatch.setattr(m.os.path, "isdir", lambda p: p == "/etc/pve" or real_dir(p))
    assert m.guests() == [{"id": "100", "type": "vm", "name": "web"}]


def test_scan_now_reads_the_servers_first(admin, one):
    poller.look_again.clear()
    discovery.look_everywhere()
    assert poller.look_again == {1}
    poller.look_again.clear()
    poller.try_now.clear()
