"""Joining servers, and reading them: good, slow, dead, hostile and with a changed key."""
import asyncio
import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import asyncssh
import pytest
from sqlalchemy import select

from fleet import poller
from fleet.auth import now
from fleet.models import AuditEntry, Host, JoinCode, Metric
from fleet.poller import KeyChanged, Target, Trouble, ask, connect
from fleet.reports import ContainerReport, HostReport, summary

AGENT = Path(__file__).parents[1] / "fleet" / "agent"
KEY = asyncssh.generate_private_key("ssh-ed25519")
OTHER = asyncssh.generate_private_key("ssh-ed25519")


def public(key):
    return " ".join(key.export_public_key().decode().split()[:2])


def report(**change):
    return {"hostname": "pi", "os": "Debian", "kernel": "6.1", "arch": "aarch64", "uptime": 100, "cores": 4,
            "cpu_total": 1000, "cpu_idle": 900, "load": 0.5, "memory_total": 1000, "memory_used": 250,
            "v": 4, "disks": [{"mount": "/", "total": 1000, "used": 400, "free": 400}], "net_rx": 0, "net_tx": 0
            } | change


CONTAINERS = {"docker": "ok", "containers": [
    {"name": "web", "image": "nginx:1", "state": "running", "health": "healthy", "cpu": 1.5, "memory": 1000},
    {"name": "bad", "image": "x", "state": "running", "health": "unhealthy"}]}


@pytest.fixture
def join(admin, browser):
    def go(address="198.51.100.30", name="pi-1", key=KEY, port=22, **change):
        code = admin.call("POST", "/hosts/join-code").json()["code"]
        body = {"code": code, "hostname": name, "address": address, "port": port, "host_key": public(key)} | change
        return browser(address).call("POST", "/join", body)
    return go


# -------------------------------------------------------------------- Joining
def test_join_needs_approval_and_a_key_of_its_own(admin, join):
    a, b = join().json()["key"], join("198.51.100.31", "pi-2").json()["key"]
    assert a.startswith("ssh-ed25519 ") and a != b
    h = admin.call("GET", "/hosts").json()[0]
    assert (h["status"], h["online"], h["name"]) == ("waiting", False, "pi-1")
    assert h["fingerprint"] == KEY.get_fingerprint()
    assert admin.call("GET", "/overview").json()["servers"]["waiting"] == 2
    assert not poller.load_targets()
    assert admin.call("POST", f"/hosts/{h['id']}/approve").status_code == 204
    assert list(poller.load_targets()) == [h["id"]]
    assert admin.call("POST", f"/hosts/{h['id']}/approve").status_code == 409


def test_join_code_works_once_and_not_for_long(admin, browser, join, db):
    code = admin.call("POST", "/hosts/join-code").json()["code"]
    assert join(code=code).status_code == 201
    assert join(code=code).status_code == 403
    late = admin.call("POST", "/hosts/join-code").json()["code"]
    for c in db.scalars(select(JoinCode)):
        c.expires_at = now() - timedelta(seconds=1)
    db.commit()
    assert join(code=late).status_code == 403


def test_join_code_guessing_stops(admin, join):
    assert [join(code="WRONG").status_code for _ in range(6)] == [403] * 5 + [429]


@pytest.mark.parametrize("address", ["8.8.8.8", "127.0.0.1", "169.254.169.254", "0.0.0.0", "pi.local", "::1",
                                     "10.0.0.1/8"])
def test_only_private_addresses(join, address):
    assert join(address=address).status_code == 422


@pytest.mark.parametrize("key", ["", "ssh-rsa AAAA", "ssh-ed25519 AAAA", public(KEY) + "\nssh-ed25519 AAAA"])
def test_only_real_host_keys(join, key):
    assert join(host_key=key).status_code == 422


def test_strange_names_are_cleaned(admin, join):
    join(name="pi\x1b[31m\u202eevil\n")
    assert admin.call("GET", "/hosts").json()[0]["name"] == "pi [31m evil"


def test_joining_again_needs_a_new_approval(admin, join):
    join()
    admin.call("POST", "/hosts/1/approve")
    join(key=OTHER)
    h = admin.call("GET", "/hosts").json()
    assert len(h) == 1 and h[0]["status"] == "waiting" and h[0]["fingerprint"] == OTHER.get_fingerprint()
    assert not poller.load_targets()


def test_only_admins_connect_servers(admin, join, add_user):
    join()
    b = add_user("anna", "operator")
    assert b.call("GET", "/hosts").json() == []
    assert b.call("GET", "/hosts/1").status_code == 404
    for method, path in (("POST", "/hosts/join-code"), ("POST", "/hosts/1/approve"), ("DELETE", "/hosts/1")):
        assert b.call(method, path).status_code == 403
    admin.call("POST", "/hosts/1/approve")
    assert "fingerprint" not in b.call("GET", "/hosts").json()[0]


def test_nothing_without_login(browser):
    for path in ("/hosts", "/hosts/1", "/overview"):
        assert browser().call("GET", path).status_code == 401


def test_private_key_is_encrypted_and_never_sent(admin, join, db):
    join()
    assert b"PRIVATE" not in db.get(Host, 1).private_key
    assert "private" not in admin.call("GET", "/hosts/1").text.lower()


def test_remove(admin, join, db):
    join()
    assert admin.call("DELETE", "/hosts/1").status_code == 204
    assert admin.call("GET", "/hosts").json() == []
    assert {"host.code", "host.join", "host.remove"} <= {e.action for e in db.scalars(select(AuditEntry))}


def test_join_script_is_complete(browser):
    r = browser().http.get("/join.sh")
    assert "@ADDRESS@" not in r.text and "@PIN@" not in r.text and "@COLLECT@" not in r.text
    assert "192.0.2.10" in r.text and "sha256//" in r.text
    subprocess.run(["bash", "-n"], input=r.text.encode(), check=True)


def test_background_refresh_does_not_keep_a_session_open(admin):
    from sqlalchemy import text

    from fleet.db import get_engine
    with get_engine().begin() as c:
        c.execute(text("UPDATE sessions SET last_seen_at = now() - interval '29 minutes'"))
    admin.call("GET", "/hosts", headers={"x-background": "1"})
    with get_engine().begin() as c:
        c.execute(text("UPDATE sessions SET last_seen_at = last_seen_at - interval '2 minutes'"))
    assert admin.call("GET", "/hosts").status_code == 401


# -------------------------------------------------------------------- Reading
class Server(asyncssh.SSHServer):
    allowed = ""

    def begin_auth(self, username):
        return True

    def public_key_auth_supported(self):
        return True

    def validate_public_key(self, username, key):
        return username == "patfixit-fleet" and public(key) == self.allowed


async def serve(answer, client_key, host_key=KEY):
    class S(Server):
        allowed = public(client_key)
    return await asyncssh.listen("127.0.0.1", 0, server_factory=S, server_host_keys=[host_key], process_factory=answer,
                                 encoding=None)


def target(server, client_key, pinned=KEY, host_id=1):
    return Target(id=host_id, name="pi", address="127.0.0.1", port=server.get_port(), host_key=public(pinned),
                  private_key=client_key.export_private_key().decode())


def says(host, containers=CONTAINERS):
    async def answer(process):
        data = containers if process.command == "containers" else host
        process.stdout.write(data if isinstance(data, bytes) else json.dumps(data).encode())
        process.exit(0)
    return answer


def test_changed_host_key_gets_nothing():
    async def go():
        client = asyncssh.generate_private_key("ssh-ed25519")
        server = await serve(says(report()), client, host_key=OTHER)
        with pytest.raises(KeyChanged):
            await connect(target(server, client, pinned=KEY))
        rsa = await serve(says(report()), client, host_key=asyncssh.generate_private_key("ssh-rsa"))
        with pytest.raises(KeyChanged):
            await connect(target(rsa, client, pinned=KEY))
    asyncio.run(go())


def test_refused_key_and_dead_server():
    async def go():
        client = asyncssh.generate_private_key("ssh-ed25519")
        server = await serve(says(report()), OTHER)
        t = target(server, client)
        with pytest.raises(Trouble, match="refuses"):
            await connect(t)
        server.close()
        await server.wait_closed()
        with pytest.raises(Trouble, match="No answer"):
            await connect(t)
    asyncio.run(go())


def test_slow_and_endless_answers_are_cut_off():
    async def slow(process):
        await asyncio.sleep(30)

    async def endless(process):
        while True:
            process.stdout.write(b"x" * 65536)
            await process.stdout.drain()

    async def go():
        client = asyncssh.generate_private_key("ssh-ed25519")
        c = await connect(target(await serve(slow, client), client))
        with pytest.raises(Trouble, match="slow"):
            await ask(c, "host", 0.5)
        c = await connect(target(await serve(endless, client), client))
        with pytest.raises(Trouble, match="too much"):
            await ask(c, "host", 10)
    asyncio.run(go())


def test_an_answer_before_the_question_is_complete_still_counts():
    """Programs on Linux never read their input. Many of them are done before Fleet has written it."""
    async def quick(process):
        process.stdout.write(b"{}")
        process.exit(0)

    async def go():
        client = asyncssh.generate_private_key("ssh-ed25519")
        c = await connect(target(await serve(quick, client), client))
        real = c.create_process

        def late(*a, **kw):
            manager = real(*a, **kw)

            class Slow:
                async def __aenter__(self):
                    process = await manager.__aenter__()
                    await process.wait_closed()
                    return process

                async def __aexit__(self, *e):
                    return await manager.__aexit__(*e)
            return Slow()
        c.create_process = late
        assert await ask(c, "host", 5) == b"{}"
    asyncio.run(go())


@pytest.mark.parametrize("answer", [b"", b"hello", b"[]", b"{}", json.dumps(report(cores=0)).encode(),
                                    json.dumps(report(load="NaN")).encode(),
                                    json.dumps(report(memory_total=-1)).encode(),
                                    json.dumps(report(disks=[{}])).encode(), json.dumps(report(uptime=1e400)).encode()])
def test_nonsense_is_refused(answer):
    with pytest.raises(Trouble):
        poller.parse(HostReport, answer)


def test_text_from_a_server_is_only_text():
    r = poller.parse(HostReport, json.dumps(report(hostname="a\x1b]0;x\x07\nb", os="<b>" + "x" * 900)).encode())
    assert "\x1b" not in r.hostname and "\n" not in r.hostname and len(r.os) == 200
    with pytest.raises(Trouble):
        many = [{"name": "a", "image": "a", "state": "a"}] * 301
        poller.parse(ContainerReport, json.dumps({"docker": "ok", "containers": many}).encode())


def test_numbers():
    old, new = HostReport(**report()), HostReport(**report(cpu_total=2000, cpu_idle=1650, net_rx=5000, uptime=110))
    s = summary(new, old, 10)
    assert (s["cpu"], s["memory"], s["disk"], s["rx"]) == (25.0, 25.0, 50.0, 500)
    assert summary(new, None, 0)["cpu"] is None
    assert summary(HostReport(**report(uptime=1)), new, 10)["cpu"] is None  # restarted in between


def test_watching_good_dead_and_changed_servers_together(admin, join, db, monkeypatch):
    monkeypatch.setattr(poller, "HOST_EVERY", 0.2)
    clients = [asyncssh.generate_private_key("ssh-ed25519") for _ in range(3)]
    for i in range(3):
        join(f"198.51.100.{40 + i}", f"pi-{i}")
        admin.call("POST", f"/hosts/{i + 1}/approve")
    total = iter(range(1000, 10**6, 100))

    async def good(process):
        if process.command == "containers":
            return await says(None)(process)
        t = next(total)
        await says(report(cpu_total=t, cpu_idle=t // 2, failed_services=["nginx.service"]))(process)

    async def go():
        a = await serve(good, clients[0])
        dead = await serve(good, clients[1])
        c = await serve(good, clients[2], host_key=OTHER)
        targets = [target(s, k, host_id=i + 1) for i, (s, k) in enumerate(zip((a, dead, c), clients, strict=True))]
        dead.close()
        await dead.wait_closed()
        tasks = [asyncio.create_task(poller.watch(t)) for t in targets]
        await asyncio.sleep(4)
        for t in tasks:
            t.cancel()
    asyncio.run(go())
    ok, dead, changed = admin.call("GET", "/hosts").json()
    assert ok["online"] and ok["system"]["cpu"] == 50.0
    assert [p["text"] for p in ok["problems"]] == ["Container bad is unhealthy", "Failed: nginx.service"]
    assert (ok["containers_running"], ok["containers_total"]) == (2, 2)
    assert not dead["online"] and "No answer" in dead["problems"][0]["text"]
    assert changed["status"] == "blocked" and "host key changed" in changed["problems"][0]["text"]
    assert set(poller.load_targets()) == {1, 2}
    o = admin.call("GET", "/overview").json()["servers"]
    assert (o["total"], o["online"], o["containers_total"], o["problems"]) == (3, 1, 2, 4)
    assert db.scalar(select(Metric.cpu)) == 50.0
    assert len(admin.call("GET", "/hosts/1").json()["history"]) >= 1


def test_old_data_is_shown_as_offline(admin, join, db):
    join()
    h = db.get(Host, 1)
    h.status, h.seen_at, h.system = "active", now() - timedelta(minutes=2), {"disks": []}
    db.commit()
    shown = admin.call("GET", "/hosts").json()[0]
    assert not shown["online"] and shown["problems"][0]["level"] == "critical"


def test_no_docker_means_not_known_instead_of_zero(admin, join, db):
    join()
    h = db.get(Host, 1)
    h.status, h.seen_at, h.system = "active", now(), {"disks": []}
    h.containers = {"docker": "no answer", "containers": []}
    db.commit()
    assert admin.call("GET", "/overview").json()["servers"]["containers_total"] is None


def test_collector_runs_here():
    def run(word):
        return subprocess.run([sys.executable, str(AGENT / "collect.py"), word], capture_output=True, check=True).stdout
    assert poller.parse(HostReport, run("host")).memory_total > 0
    poller.parse(ContainerReport, run("containers"))
