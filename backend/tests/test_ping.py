"""Fleet pings a monitor such as Uptime Kuma, so that someone is told when Fleet itself is down."""
import asyncio
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select

from fleet import alerts, main
from fleet.models import AuditEntry, Setting

from .test_control import stale

TOKEN = "Ze4rKt9secretPushToken"


@pytest.fixture
def monitor():
    got = []

    class H(BaseHTTPRequestHandler):
        status, wait = 200, 0.0

        def do_GET(self):
            got.append(self.path)
            time.sleep(H.wait)
            self.send_response(H.status)
            if H.status == 302:
                self.send_header("Location", "/elsewhere")
            self.end_headers()

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    H.got, H.url = got, f"http://127.0.0.1:{server.server_port}/api/push/{TOKEN}?status=up&msg=OK&ping="
    yield H
    server.shutdown()


def save(admin, url):
    return admin.call("PATCH", "/alert-channels", {"ping_url": url})


def test_the_address_is_kept_like_the_other_secrets(admin, db, monitor):
    r = save(admin, f"  {monitor.url}  ")
    assert r.status_code == 200 and r.json()["ping"] is True
    assert TOKEN not in r.text and TOKEN not in admin.call("GET", "/alert-channels").text
    assert TOKEN not in json.dumps(db.get(Setting, "alerts").value)
    entries = list(db.scalars(select(AuditEntry).where(AuditEntry.action == "alerts.change")))
    assert len(entries) == 1 and TOKEN not in entries[0].target
    # Saving something else leaves it, and an empty text removes it.
    assert admin.call("PATCH", "/alert-channels", {"telegram_chat": "5"}).json()["ping"] is True
    assert save(admin, "").json()["ping"] is False
    alerts.beat()
    assert monitor.got == []


def test_only_an_admin_with_a_new_code_changes_it(admin, add_user, monitor):
    assert save(add_user("otto", "operator"), monitor.url).status_code == 403
    stale("boss")
    assert save(admin, monitor.url).json()["code"] == "code_needed"
    assert admin.call("GET", "/alert-channels").json()["ping"] is False


@pytest.mark.parametrize("bad", [
    "file:///etc/passwd", "ftp://kuma.example/x", "kuma.example/api/push/x", "http://", "http://u:p@kuma.example/x",
    "http://kuma.example/a b", "http://kuma.example/a\nb", "http://kuma.example:abc/x", "http://[::1/x",
    "http://kuma.example/" + "x" * 300,
])
def test_a_wrong_address_is_refused(admin, bad):
    assert save(admin, bad).status_code == 422
    assert admin.call("GET", "/alert-channels").json()["ping"] is False


def test_a_beat_calls_the_address_as_it_is(admin, monitor):
    alerts.beat()  # nothing set up: nothing happens
    save(admin, monitor.url)
    alerts.beat()
    assert monitor.got == [f"/api/push/{TOKEN}?status=up&msg=OK&ping="]


@pytest.mark.parametrize("status", [302, 404, 500])
def test_a_monitor_that_refuses_is_noted_without_the_secret(admin, monitor, caplog, status):
    save(admin, monitor.url)
    monitor.status = status
    with caplog.at_level(logging.WARNING):
        alerts.beat()
    assert str(status) in caplog.text and TOKEN not in caplog.text
    assert len(monitor.got) == 1  # a redirect is not followed


@pytest.mark.parametrize("url", [f"http://127.0.0.1:1/{TOKEN}", f"http://no-such-name.invalid/{TOKEN}"])
def test_a_monitor_that_is_not_there(admin, caplog, url):
    save(admin, url)
    with caplog.at_level(logging.WARNING):
        alerts.beat()
    assert "can't be reached" in caplog.text and TOKEN not in caplog.text


def test_a_monitor_that_hangs_is_given_up(admin, monitor, monkeypatch, caplog):
    save(admin, monitor.url)
    monkeypatch.setattr(alerts, "PING_TIMEOUT", 0.3)
    monitor.wait = 3
    start = time.monotonic()
    with caplog.at_level(logging.WARNING):
        alerts.beat()
    assert time.monotonic() - start < 2
    assert "can't be reached" in caplog.text and TOKEN not in caplog.text


def test_send_a_test_tries_the_monitor_too(admin, monitor):
    assert admin.call("POST", "/alert-channels/test").status_code == 409
    save(admin, monitor.url)
    assert admin.call("POST", "/alert-channels/test").status_code == 204
    assert len(monitor.got) == 1
    monitor.status = 404
    r = admin.call("POST", "/alert-channels/test")
    assert r.status_code == 502 and "404" in r.text and TOKEN not in r.text


def test_the_loop_goes_on_after_a_failure(monkeypatch, caplog):
    calls = []

    def beat():
        calls.append(1)
        if len(calls) == 1:
            raise OSError(TOKEN)  # as when the database doesn't answer

    async def run():
        task = asyncio.create_task(alerts.supervise_ping())
        while len(calls) < 2:
            await asyncio.sleep(0.01)
        task.cancel()

    monkeypatch.setattr(alerts, "beat", beat)
    monkeypatch.setattr(alerts, "PING_EVERY", 0.01)
    with caplog.at_level(logging.ERROR):
        asyncio.run(asyncio.wait_for(run(), 10))
    assert TOKEN not in caplog.text


def test_fleet_starts_the_loop(monkeypatch):
    started = []

    def loop(name):
        async def run():
            started.append(name)
        return run

    for module, name in ((main.poller, "supervise"), (main.operations, "supervise"), (main.alerts, "supervise"),
                         (main.alerts, "supervise_ping"), (main.discovery, "supervise"),
                         (main.discovery, "supervise_checks")):
        monkeypatch.setattr(module, name, loop(f"{module.__name__}.{name}"))
    monkeypatch.setattr(main, "get_settings", lambda: type("S", (), {"poll": True})())

    async def run():
        async with main.lifespan(main.app):
            await asyncio.sleep(0.01)

    asyncio.run(run())
    assert "fleet.alerts.supervise_ping" in started
