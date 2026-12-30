"""Tells you about problems by Telegram and ntfy: once when a problem stays, and once when it is over.

And pings a monitor such as Uptime Kuma, so that the monitor can tell you when Fleet itself is down.
"""
import asyncio
import base64
import http.client
import json
import logging
import re
import urllib.error
import urllib.request
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, backups, certificate
from .auth import Admin, Db, FreshAdmin, client_ip, now, problem
from .db import get_engine
from .models import Alert, Host, Setting
from .security import decrypt, encrypt
from .servers import problems, show

log = logging.getLogger("fleet.alerts")
router = APIRouter(prefix="/api/v1")
EVERY, STAYS = 30, timedelta(minutes=2)  # shorter problems, such as a restart, are not worth a message
CONTEXT = "alerts"
PING_EVERY, PING_TIMEOUT = 60, 10  # seconds
reading = {"problem": ""}  # why the bot can't read messages now, for the page
TELEGRAM, TELEGRAM_LIMIT = "https://api.telegram.org", 4000  # characters of one message
DELIVERY = "alerts_delivery"  # the setting with the channels that fail
OWN = 0  # a problem of Fleet itself belongs to no server
TOLD = {"backup": "backup_told", "certificate": "certificate_told"}  # which of those were told


class Channels(BaseModel):
    telegram_token: str = ""
    telegram_chat: str = ""
    telegram_commands: bool = False  # answers questions of that one person
    ntfy_url: str = ""
    ntfy_token: str = ""
    ping_url: str = ""  # holds the monitor's secret, so it is never sent to the page


class ChannelsChange(BaseModel):
    """What is missing stays as it is. An empty text removes it."""
    telegram_token: str | None = Field(default=None, max_length=100)
    telegram_chat: str | None = Field(default=None, max_length=40)
    telegram_commands: bool | None = None
    ntfy_url: str | None = Field(default=None, max_length=300)
    ntfy_token: str | None = Field(default=None, max_length=200)
    ping_url: str | None = Field(default=None, max_length=300)


def load(db: Session) -> Channels:
    row = db.get(Setting, "alerts")
    return Channels.model_validate_json(decrypt(base64.b64decode(row.value), CONTEXT)) if row else Channels()


def personal(c: Channels) -> bool:
    """A chat with one person. In a group, everyone there could ask."""
    return bool(c.telegram_token and re.fullmatch(r"[1-9]\d{0,19}", c.telegram_chat))


def telegram_address(token: str, method: str) -> str:
    return f"{TELEGRAM}/bot{token}/{method}"


# ----------------------------------------------------------------------- Sending
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: Any) -> None:
        return None


def post(url: str, data: bytes, headers: dict[str, str]) -> None:
    request = urllib.request.Request(url, data, headers, method="POST")  # noqa: S310  (only http and https, see change)
    with urllib.request.build_opener(NoRedirect).open(request, timeout=10) as r:
        r.read(1000)


def send(c: Channels, title: str, text: str, urgent: bool) -> list[str]:
    """Tries every channel. Returns what went wrong, without any secret in it."""
    bad = []
    ways = {}
    if c.telegram_token and c.telegram_chat:
        body = json.dumps({"chat_id": c.telegram_chat, "text": f"{title}\n{text}"[:TELEGRAM_LIMIT]}).encode()
        ways["Telegram"] = (telegram_address(c.telegram_token, "sendMessage"), body,
                            {"Content-Type": "application/json"})
    if c.ntfy_url:
        headers = {"Title": title.encode("ascii", "replace").decode(), "Priority": "high" if urgent else "default"}
        if c.ntfy_token:
            headers["Authorization"] = f"Bearer {c.ntfy_token}"
        ways["ntfy"] = (c.ntfy_url, text[:4000].encode(), headers)
    for name, (url, data, headers) in ways.items():
        try:
            post(url, data, headers)
        except urllib.error.HTTPError as e:
            bad.append(f"{name} answered with error {e.code}")
        except (OSError, ValueError) as e:
            bad.append(f"{name} can't be reached ({type(e).__name__})")
    return bad


# ------------------------------------------------------------- What did not arrive
def delivery_after(known: dict[str, dict[str, str]], tried: list[str], bad: list[str],
                   at: str) -> dict[str, dict[str, str]]:
    """The failing channels after one try, such as {"ntfy": {"problem": "...", "since": at}}.

    `known` is the same from before. `tried` are the channels of this try. Each text in `bad` starts with the
    name of its channel. A channel that was not tried stays as it was.
    """
    failed = {text.split()[0]: text for text in bad}
    state = {name: what for name, what in known.items() if name not in tried}
    for name in tried:
        if name in failed:
            state[name] = {"problem": failed[name], "since": known.get(name, {}).get("since", at)}
    return state


def delivery(db: Session) -> dict[str, dict[str, str]]:
    row = db.get(Setting, DELIVERY)
    return dict(row.value) if row else {}


def delivery_problems(db: Session) -> list[dict[str, str]]:
    return [{"channel": name} | what for name, what in sorted(delivery(db).items())]


def deliver(c: Channels, title: str, text: str, urgent: bool) -> list[str]:
    """Sends, and remembers which channel did not take it, so that the page can say so."""
    bad = send(c, title, text, urgent)
    tried = [name for name, on in (("Telegram", c.telegram_token and c.telegram_chat), ("ntfy", c.ntfy_url)) if on]
    with Session(get_engine()) as db:
        db.merge(Setting(key=DELIVERY, value=delivery_after(delivery(db), tried, bad, now().isoformat())))
        db.commit()
    return bad


# --------------------------------------------------------------------- The ping
def ping(url: str) -> str | None:
    """Calls the monitor. Returns what went wrong, without the address."""
    try:
        with urllib.request.build_opener(NoRedirect).open(url, timeout=PING_TIMEOUT) as r:
            r.read(1000)
    except urllib.error.HTTPError as e:
        return f"The monitor answered with error {e.code}"
    except (OSError, ValueError, http.client.HTTPException) as e:
        return f"The monitor can't be reached ({type(e).__name__})"
    return None


def beat() -> None:
    """Reads the address from the database first: without the database Fleet is down, and no ping goes out."""
    with Session(get_engine()) as db:
        url = load(db).ping_url
    if url and (bad := ping(url)):
        log.warning("ping not sent: %s", bad)


async def supervise_ping() -> None:
    """Apart from the alerts, so that a monitor that hangs doesn't delay them."""
    while True:
        try:
            await run_in_threadpool(beat)
        except Exception as e:
            log.error("pinging the monitor failed: %s", type(e).__name__)
        await asyncio.sleep(PING_EVERY)


# ---------------------------------------------------------------------- Watching
def check() -> tuple[Channels, list[tuple[str, str, bool, list[tuple[int, str]], bool]]]:
    """Compares the problems of now with the known ones. Returns the messages to send.

    The last part of a message says that it ends a problem. What is over stays known until that message arrived.
    """
    messages = []
    with Session(get_engine()) as db:
        channels, at = load(db), now()
        known: dict[int, dict[str, Alert]] = {}
        for one in db.scalars(select(Alert)):
            known.setdefault(one.host_id, {})[one.key] = one
        for h in db.scalars(select(Host).where(Host.status != "waiting")):
            found = {p["key"]: p for p in problems(h, show(h, False)["online"]) if p["level"] != "info"}
            old = known.get(h.id, {})
            # Offline hides everything else. Those problems are not over, nobody can see them now.
            hidden = "offline" in found or "blocked" in found
            begun, over = [], []
            for key, p in found.items():
                a = old.get(key)
                if not a:
                    db.add(Alert(host_id=h.id, key=key, level=p["level"], text=p["text"], since=at))
                    continue
                a.text, a.level = p["text"], p["level"]
                if a.sent_at is None and at - a.since >= STAYS:
                    begun.append(a)
            for key, gone in old.items():
                if key not in found and not hidden:
                    if gone.sent_at is None:
                        db.delete(gone)
                    else:
                        over.append(gone)
            name = f"{h.name} ({h.customer})" if h.customer else h.name
            if begun:
                messages.append((f"Problem: {name}", "\n".join(a.text for a in begun),
                                 any(a.level == "critical" for a in begun), [(h.id, a.key) for a in begun], False))
            if over:
                messages.append((f"OK again: {name}", "\n".join(f"Over: {a.text}" for a in over), False,
                                 [(h.id, a.key) for a in over], True))
        for key, title, found_now, ok in (
                ("backup", "Fleet's backup", backups.state(db)["problem"], "The last backup is good."),
                ("certificate", "Fleet's certificate", certificate.state()["problem"], "The certificate is good.")):
            told = db.get(Setting, TOLD[key]) is not None
            if found_now and not told:
                messages.append((f"Problem: {title}", found_now, True, [(OWN, key)], False))
            elif not found_now and told:
                messages.append((f"OK again: {title}", ok, False, [(OWN, key)], True))
        db.commit()
    return channels, messages


def mark_sent(keys: list[tuple[int, str]], over: bool) -> None:
    with Session(get_engine()) as db:
        for key in keys:
            if key[0] == OWN:
                if not over:
                    db.merge(Setting(key=TOLD[key[1]], value=True))
                elif told := db.get(Setting, TOLD[key[1]]):
                    db.delete(told)
                continue
            a = db.get(Alert, key)
            if a and over:
                db.delete(a)
            elif a:
                a.sent_at = now()
        db.commit()


def once() -> None:
    channels, messages = check()
    if not (channels.ntfy_url or (channels.telegram_token and channels.telegram_chat)):
        for *_, keys, over in messages:
            if over:  # nobody to tell. Don't keep it, or it would arrive when a channel is set up again
                mark_sent(keys, over)
        return
    for title, text, urgent, keys, over in messages:
        bad = deliver(channels, title, text, urgent)
        for b in bad:
            log.warning("alert not sent: %s", b)
        count = bool(channels.ntfy_url) + bool(channels.telegram_token and channels.telegram_chat)
        if len(bad) < count:  # otherwise it is tried again next time
            mark_sent(keys, over)


async def supervise() -> None:
    while True:
        await asyncio.sleep(EVERY)
        try:
            await run_in_threadpool(once)
        except Exception as e:
            log.error("checking for alerts failed: %s", type(e).__name__)


# --------------------------------------------------------------------------- API
@router.get("/alert-channels")
def channels(s: Admin, db: Db) -> dict[str, Any]:
    c = load(db)
    return {"telegram": bool(c.telegram_token), "telegram_chat": c.telegram_chat,
            "telegram_commands": c.telegram_commands,
            "telegram_problem": reading["problem"] if c.telegram_commands else "", "ntfy_url": c.ntfy_url,
            "ntfy_token": bool(c.ntfy_token), "ping": bool(c.ping_url), "delivery": delivery_problems(db)}


def web_address(url: str) -> bool:
    try:
        u = urlsplit(url)
        _ = u.port  # raises for a port that is no number
    except ValueError:
        return False
    return bool(u.scheme in ("http", "https") and u.hostname and not u.username
                and re.fullmatch(r"[\x21-\x7e]+", url))


@router.patch("/alert-channels")
def change(body: ChannelsChange, s: FreshAdmin, request: Request, db: Db) -> dict[str, Any]:
    given = body.model_dump(exclude_none=True)
    before = load(db)
    c = before.model_copy(update={k: v.strip() if isinstance(v, str) else v for k, v in given.items()})
    if c.telegram_token and not re.fullmatch(r"\d{5,20}:[A-Za-z0-9_-]{30,60}", c.telegram_token):
        raise problem(422, "bad_token", "This is not a Telegram bot token. It looks like 123456:ABC...")
    if c.telegram_chat and not re.fullmatch(r"-?\d{1,20}|@[A-Za-z0-9_]{5,32}", c.telegram_chat):
        raise problem(422, "bad_chat", "The chat is a number, or a channel name with @.")
    if c.telegram_commands and not personal(c):
        if body.telegram_commands:
            raise problem(422, "personal_chat", "Questions work only with a bot token and your own chat number, "
                                                "not with a group or a channel.")
        c.telegram_commands = False
    if c.ntfy_url:
        u = urlsplit(c.ntfy_url)
        good = u.scheme in ("http", "https") and u.hostname and not u.username and len(u.path) > 1
        if not good or not re.fullmatch(r"[\x21-\x7e]+", c.ntfy_url):
            raise problem(422, "bad_url", "Use the full address with the topic, such as https://ntfy.sh/my-topic")
    if c.ntfy_token and not re.fullmatch(r"[\x21-\x7e]+", c.ntfy_token):
        raise problem(422, "bad_token", "The ntfy token has characters that can't be right.")
    if c.ping_url and not web_address(c.ping_url):
        raise problem(422, "bad_url", "Use the full push address of your monitor, starting with http:// or https://")
    db.merge(Setting(key="alerts", value=base64.b64encode(encrypt(c.model_dump_json(), CONTEXT)).decode()))
    stale = {name for name, changed in (
        ("Telegram", (before.telegram_token, before.telegram_chat) != (c.telegram_token, c.telegram_chat)),
        ("ntfy", (before.ntfy_url, before.ntfy_token) != (c.ntfy_url, c.ntfy_token))) if changed}
    db.merge(Setting(key=DELIVERY, value={k: v for k, v in delivery(db).items() if k not in stale}))
    audit.write(db, s.user.username, client_ip(request), "alerts.change")
    db.commit()
    return channels(s, db)


@router.post("/alert-channels/test", status_code=204)
def test(s: Admin, db: Db) -> None:
    c = load(db)
    if not (c.ntfy_url or c.ping_url or (c.telegram_token and c.telegram_chat)):
        raise problem(409, "no_channel", "Set up Telegram, ntfy or the ping first.")
    db.rollback()
    bad = deliver(c, "PatFixIt Fleet", "This is a test. Alerts arrive here.", False)
    if c.ping_url and (failed := ping(c.ping_url)):
        bad.append(failed)
    if bad:
        raise problem(502, "not_sent", ". ".join(bad) + ".")
