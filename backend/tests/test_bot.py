"""Questions by Telegram: Fleet answers its owner, tells nobody else anything, and never changes a server."""
import asyncio
import json
import logging
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import func, select

from fleet import alerts, bot, main
from fleet.auth import now
from fleet.models import Host, Operation

from .test_control import stale
from .test_servers import join  # noqa: F401  (a fixture)

TOKEN = "123456789:" + "A" * 35
ME = 4242
ON = {"telegram_token": TOKEN, "telegram_chat": str(ME), "telegram_commands": True}


@pytest.fixture
def telegram(monkeypatch):
    """Stands in for Telegram: hands out the waiting messages, forgets confirmed ones, and keeps the answers."""
    class H(BaseHTTPRequestHandler):
        waiting, sent, asked, status, send_status = [], [], [], 200, 200

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = self.path.rpartition("/")[2]
            assert self.path == f"/bot{TOKEN}/{method}"
            result, status = True, H.status
            if method == "getUpdates":
                H.asked.append(body)
                H.waiting = [u for u in H.waiting if u["update_id"] >= body.get("offset", 0)]
                result = H.waiting
            else:
                H.sent.append(body)
                status = H.send_status
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps({"ok": status == 200, "result": result}).encode())

        def log_message(self, *_):
            pass

    H.waiting, H.sent, H.asked = [], [], []
    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(alerts, "TELEGRAM", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(bot, "state", bot.State())
    monkeypatch.setitem(alerts.reading, "problem", "")
    yield H
    server.shutdown()


def write(telegram, text, sender=ME, chat=None, kind="private", age=0, **more):
    n = max((u["update_id"] for u in telegram.waiting), default=100) + 1
    message = {"message_id": n, "date": int(time.time()) - age, "from": {"id": sender},
               "chat": {"id": chat or sender, "type": kind}} | ({"text": text} if text is not None else {}) | more
    telegram.waiting.append({"update_id": n, "message": message})


def ask(telegram, text, **kw):
    write(telegram, text, **kw)
    before = len(telegram.sent)
    bot.turn()
    return [s["text"] for s in telegram.sent[before:]]


@pytest.fixture
def two(admin, join, db, telegram):  # noqa: F811
    for i, name in enumerate(("superz", "batman")):
        join(f"198.51.100.{60 + i}", name)
        admin.call("POST", f"/hosts/{i + 1}/approve")
    a, b = db.get(Host, 1), db.get(Host, 2)
    a.seen_at = now()
    a.system = {"disks": [{"mount": "/", "percent": 97.0}], "cpu": 12.4, "memory": 91.0}
    a.containers = {"docker": "ok", "containers": [
        {"name": "grafana", "state": "running", "health": "healthy", "exit_code": 0, "ports": "198.51.100.60:3000"},
        {"name": "nextcloud", "state": "exited", "health": "", "exit_code": 1, "ports": ""}]}
    b.seen_at, b.system = now() - timedelta(minutes=9), {"disks": []}
    db.commit()
    assert admin.call("PATCH", "/hosts/1", {"customer": "Home"}).status_code == 204
    assert admin.call("PATCH", "/alert-channels", ON).status_code == 200


# ---------------------------------------------------------------------- Answers
def test_status_shows_each_server(two, telegram):
    answer, = ask(telegram, "/status")
    assert "1 of 2 servers online" in answer
    assert "superz (Home): online, CPU 12%, memory 91%, 1 of 2 containers running" in answer
    assert "batman: OFFLINE" in answer
    assert telegram.sent[0]["chat_id"] == ME


def test_status_without_numbers_yet(two, telegram, db):
    db.get(Host, 1).system, db.get(Host, 1).containers = None, None
    db.commit()
    assert "superz (Home): online" in ask(telegram, "/status")[0].splitlines()


def test_a_server_that_waits_for_approval_is_not_shown(two, telegram, join):  # noqa: F811
    join("198.51.100.70", "stranger")
    assert "stranger" not in "".join(ask(telegram, "/status") + ask(telegram, "/containers"))


def test_problems_worst_first(two, telegram):
    answer, = ask(telegram, "/problems")
    lines = answer.splitlines()
    assert [x for x in lines if x.startswith("superz")] == [
        "superz (Home): Disk / is 97% full", "superz (Home): Memory is 91% full",
        "superz (Home): Container nextcloud stopped with error 1"]
    assert lines.index("batman: Offline.") < lines.index("superz (Home): Memory is 91% full")


def test_no_problems(two, telegram, db):
    for h in db.scalars(select(Host)):
        h.seen_at, h.system, h.containers = now(), {"disks": []}, None
    db.commit()
    assert ask(telegram, "/problems") == ["No problems right now."]


def test_containers_of_one_server(two, telegram):
    answer, = ask(telegram, "/containers SUPERZ")
    assert "grafana: running, healthy" in answer and "nextcloud: exited, error 1" in answer
    assert "198.51.100" not in answer
    assert ask(telegram, "/containers super") == [answer]  # a part of the name is enough


def test_a_container_that_someone_stopped_is_no_error(two, telegram, db):
    db.get(Host, 1).containers = {"docker": "ok", "containers": [
        {"name": "grafana", "state": "exited", "health": "", "exit_code": 137}]}
    db.commit()
    assert "grafana: exited" in ask(telegram, "/containers superz")[0].splitlines()


def test_containers_says_when_what_it_knows_is_old(two, telegram, db):
    db.get(Host, 1).seen_at = now() - timedelta(minutes=9)
    db.commit()
    assert "offline" in ask(telegram, "/containers superz")[0].lower()


@pytest.mark.parametrize("text", ["/containers", "/containers joker"])
def test_containers_without_one_clear_server_lists_the_names(two, telegram, text):
    answer, = ask(telegram, text)
    assert "superz" in answer and "batman" in answer and "grafana" not in answer


def test_containers_when_a_name_fits_several_servers(two, telegram, admin):
    assert admin.call("PATCH", "/hosts/2", {"name": "superz-2"}).status_code == 204
    assert "grafana" not in ask(telegram, "/containers super")[0]
    assert "grafana" in ask(telegram, "/containers superz")[0]  # the exact name wins


def test_containers_without_docker(two, telegram):
    assert "no containers" in ask(telegram, "/containers batman")[0].lower()


@pytest.mark.parametrize("text", ["/help", "/start", "/nonsense", "", None, "/", "restart grafana"])
def test_everything_else_gets_the_list(two, telegram, text):
    answer, = ask(telegram, text)
    assert all(c in answer for c in ("/status", "/problems", "/containers"))


@pytest.mark.parametrize("text", ["Status.", "status", "/STATUS", "/status@Superzfleet_bot", " /status\n"])
def test_dictated_words_work_too(two, telegram, text):
    assert "servers online" in ask(telegram, text)[0]


def test_a_dictated_server_name(two, telegram):
    assert "grafana" in ask(telegram, "Containers Superz.")[0]


def test_a_long_answer_fits_in_one_message(two, telegram, db):
    db.get(Host, 1).containers = {"docker": "ok", "containers": [
        {"name": f"app-{i}-" + "x" * 50, "state": "running", "health": "", "exit_code": 0} for i in range(200)]}
    db.commit()
    answer, = ask(telegram, "/containers superz")
    assert len(answer) <= 4000 and answer.splitlines()[-1].startswith("… and ")


# ------------------------------------------------------------------ Who may ask
@pytest.mark.parametrize("who", [
    {"sender": 666}, {"sender": 666, "chat": ME}, {"sender": ME, "chat": 666},
    {"sender": ME, "chat": -100, "kind": "group"}, {"sender": ME, "chat": ME, "kind": "group"}])
def test_nobody_else_gets_an_answer(two, telegram, who):
    assert ask(telegram, "/status", **who) == []


def test_a_message_without_a_sender(two, telegram):
    write(telegram, "/status")
    del telegram.waiting[0]["message"]["from"]
    telegram.waiting.append({"update_id": 500})
    bot.turn()
    assert telegram.sent == []


@pytest.mark.parametrize("text", ["/restart grafana", "/update nextcloud", "/reboot superz", "docker restart grafana"])
def test_nothing_can_be_changed(two, telegram, db, text):
    ask(telegram, text)
    assert db.scalar(select(func.count()).select_from(Operation)) == 0


# -------------------------------------------------------------------- Reading
def test_a_message_is_answered_once(two, telegram):
    assert len(ask(telegram, "/status")) == 1
    bot.turn()
    assert len(telegram.sent) == 1 and telegram.waiting == []
    assert telegram.asked[0]["allowed_updates"] == ["message"]


def test_old_messages_are_left_out(two, telegram):
    assert ask(telegram, "/status", age=600) == []
    assert len(ask(telegram, "/status")) == 1


def test_one_that_fails_does_not_block_the_next(two, telegram, monkeypatch, caplog):
    real = bot.answer

    def answer(db, text):
        if text == "/boom":
            raise ValueError(TOKEN)
        return real(db, text)
    monkeypatch.setattr(bot, "answer", answer)
    write(telegram, "/boom")
    with caplog.at_level(logging.ERROR):
        assert "servers online" in ask(telegram, "/status")[-1]
    assert TOKEN not in caplog.text


def test_an_answer_that_can_not_be_sent(two, telegram, caplog):
    telegram.send_status = 500
    with caplog.at_level(logging.WARNING):
        ask(telegram, "/status")
    assert "500" in caplog.text and TOKEN not in caplog.text


@pytest.mark.parametrize("status, words", [(409, "another program"), (401, "token"), (500, "500")])
def test_trouble_shows_on_the_page_until_it_is_over(admin, two, telegram, caplog, status, words):
    telegram.status = status
    with caplog.at_level(logging.WARNING):
        assert bot.turn() >= 30  # not again at once
    told = admin.call("GET", "/alert-channels").json()["telegram_problem"]
    assert words in told and TOKEN not in told + caplog.text
    telegram.status = 200
    bot.turn()
    assert admin.call("GET", "/alert-channels").json()["telegram_problem"] == ""


def test_telegram_is_not_there(admin, two, telegram, monkeypatch, caplog):
    monkeypatch.setattr(alerts, "TELEGRAM", "http://127.0.0.1:1")
    bot.turn()
    assert "can't be reached" in admin.call("GET", "/alert-channels").json()["telegram_problem"]
    assert TOKEN not in caplog.text


# ------------------------------------------------------------------- The switch
def test_off_until_an_admin_switches_it_on(admin, telegram):
    r = admin.call("PATCH", "/alert-channels", {k: v for k, v in ON.items() if k != "telegram_commands"})
    assert r.json()["telegram_commands"] is False
    write(telegram, "/status")
    bot.turn()
    assert telegram.asked == [] and telegram.sent == []


def test_switching_it_needs_an_admin_and_a_new_code(admin, two, add_user):
    assert add_user("otto", "operator").call("PATCH", "/alert-channels", ON).status_code == 403
    stale("boss")
    assert admin.call("PATCH", "/alert-channels", {"telegram_commands": False}).json()["code"] == "code_needed"


@pytest.mark.parametrize("chat", ["-100123", "@channel", "", "0"])
def test_only_for_a_chat_with_one_person(admin, chat):
    r = admin.call("PATCH", "/alert-channels", ON | {"telegram_chat": chat})
    assert r.status_code == 422 and r.json()["code"] == "personal_chat"


def test_removing_telegram_or_choosing_a_group_switches_it_off(admin, two, telegram):
    r = admin.call("PATCH", "/alert-channels", {"telegram_chat": "-100123"})
    assert r.status_code == 200 and r.json()["telegram_commands"] is False
    admin.call("PATCH", "/alert-channels", ON)
    r = admin.call("PATCH", "/alert-channels", {"telegram_token": "", "telegram_chat": ""})
    assert r.status_code == 200 and r.json()["telegram_commands"] is False


def test_switching_it_off_stops_reading_and_clears_the_trouble(admin, two, telegram):
    telegram.status = 409
    bot.turn()
    r = admin.call("PATCH", "/alert-channels", {"telegram_commands": False})
    assert r.json()["telegram_problem"] == ""
    n = len(telegram.asked)
    bot.turn()
    assert len(telegram.asked) == n


# --------------------------------------------------------------------- The loop
def test_the_loop_goes_on_after_a_failure(monkeypatch, caplog):
    calls = []

    def turn():
        calls.append(1)
        if len(calls) == 1:
            raise OSError(TOKEN)
        return 0.01

    async def run():
        task = asyncio.create_task(bot.supervise())
        while len(calls) < 3:
            await asyncio.sleep(0.01)
        task.cancel()

    monkeypatch.setattr(bot, "turn", turn)
    monkeypatch.setattr(bot, "AFTER_TROUBLE", 0.01)
    with caplog.at_level(logging.ERROR):
        asyncio.run(asyncio.wait_for(run(), 10))
    assert TOKEN not in caplog.text


def test_fleet_starts_the_loop(monkeypatch):
    started = []

    async def loop():
        started.append(1)

    async def nothing():
        pass

    for module in (main.poller, main.operations, main.alerts, main.discovery):
        monkeypatch.setattr(module, "supervise", nothing)
    monkeypatch.setattr(main.alerts, "supervise_ping", nothing)
    monkeypatch.setattr(main.discovery, "supervise_checks", nothing)
    monkeypatch.setattr(bot, "supervise", loop)
    monkeypatch.setattr(main, "get_settings", lambda: type("S", (), {"poll": True})())

    async def run():
        async with main.lifespan(main.app):
            await asyncio.sleep(0.01)

    asyncio.run(run())
    assert started == [1]
