"""Answers questions by Telegram: how are the servers, what is wrong, which containers run.

It only reads what Fleet knows already. Nothing here can start an action, and only the person whose chat number an
admin saved gets an answer. Fleet asks Telegram for new messages, so it needs no open port.
"""
import asyncio
import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from .alerts import TELEGRAM_LIMIT, NoRedirect, personal, reading, telegram_address
from .alerts import load as load_channels
from .db import get_engine
from .models import Host
from .servers import show

log = logging.getLogger("fleet.bot")
WAIT = 5  # seconds that Telegram holds a question open. Longer would hold up a restart of Fleet
WHEN_OFF, AFTER_TROUBLE = 5, 30
TOO_OLD = 120  # seconds: what was asked while Fleet was off is not answered later
MOST = 5_000_000  # bytes of one answer from Telegram
ORDER = {"critical": 0, "warning": 1}
HELP = ("I can tell you:\n/status - all servers\n/problems - what is wrong now\n"
        "/containers NAME - the containers of a server\n/help - this list\n\nI can't change anything.")


@dataclass
class State:
    token: str = ""
    offset: int = 0  # the first message that was not read yet


state = State()


# ---------------------------------------------------------------------- Answers
def fit(lines: list[str]) -> str:
    """Telegram refuses a longer message."""
    text = "\n".join(lines)
    if len(text) <= TELEGRAM_LIMIT:
        return text
    kept, size = 0, 0
    while size + len(lines[kept]) + 1 <= TELEGRAM_LIMIT - 40:
        size += len(lines[kept]) + 1
        kept += 1
    return "\n".join([*lines[:kept], f"… and {len(lines) - kept} more lines"])


def title(h: dict[str, Any]) -> str:
    return f"{h['name']} ({h['customer']})" if h["customer"] else str(h["name"])


def status(hosts: list[dict[str, Any]]) -> list[str]:
    lines = [f"{sum(h['online'] for h in hosts)} of {len(hosts)} servers online", ""]
    for h in hosts:
        if not h["online"]:
            lines.append(f"{title(h)}: OFFLINE")
            continue
        system, parts = h["system"] or {}, ["online"]
        for key, name in (("cpu", "CPU"), ("memory", "memory")):
            if system.get(key) is not None:
                parts.append(f"{name} {system[key]:.0f}%")
        if h["containers_total"]:
            parts.append(f"{h['containers_running']} of {h['containers_total']} containers running")
        lines.append(f"{title(h)}: {', '.join(parts)}")
    return lines


def troubles(hosts: list[dict[str, Any]]) -> list[str]:
    found = [(ORDER[p["level"]], f"{title(h)}: {p['text']}")
             for h in hosts for p in h["problems"] if p["level"] in ORDER]
    return [text for _, text in sorted(found, key=lambda x: x[0])] or ["No problems right now."]


def containers(hosts: list[dict[str, Any]], name: str) -> list[str]:
    name = name.casefold()
    exact = [h for h in hosts if h["name"].casefold() == name]
    fitting = exact or [h for h in hosts if name and name in h["name"].casefold()]
    if len(fitting) != 1:
        return ["Which server? Write /containers and one of these names:", *(title(h) for h in hosts)]
    h, = fitting
    lines = [title(h) + ("" if h["online"] else " is OFFLINE. This is what Fleet saw last:"), ""]
    for c in sorted(h["containers"], key=lambda c: (c["state"] == "running", c["name"])):
        more = f", {c['health']}" if c.get("health") else ""
        if c["state"] == "exited" and c.get("exit_code") not in (None, 0, 137, 143):  # 137 and 143: stopped by someone
            more += f", error {c['exit_code']}"
        lines.append(f"{c['name']}: {c['state']}{more}")
    return lines if h["containers"] else [*lines, "Fleet knows no containers there."]


def answer(db: Session, text: str) -> str:
    """Words without a slash work as well, with a full stop at the end, as dictation writes them."""
    first, _, rest = text.strip().partition(" ")
    command = first.partition("@")[0].strip("/.,!?").lower()
    if command not in ("status", "problems", "containers"):
        return HELP
    found = db.scalars(select(Host).where(Host.status != "waiting").order_by(Host.name, Host.id))
    hosts = [show(h, False, True) for h in found]
    if not hosts:
        return "No servers are connected yet."
    if command == "status":
        return fit(status(hosts))
    if command == "problems":
        return fit(troubles(hosts))
    return fit(containers(hosts, rest.strip(" .,!?")))


# --------------------------------------------------------------------- Telegram
def call(token: str, method: str, body: dict[str, Any]) -> Any:
    request = urllib.request.Request(telegram_address(token, method), json.dumps(body).encode(),  # noqa: S310
                                     {"Content-Type": "application/json"}, method="POST")
    with urllib.request.build_opener(NoRedirect).open(request, timeout=WAIT + 10) as r:
        return json.loads(r.read(MOST))["result"]


def explain(e: Exception) -> str:
    """What went wrong, without the token: the address in some errors holds it."""
    if isinstance(e, urllib.error.HTTPError):
        return {401: "Telegram refuses the bot token.", 404: "Telegram refuses the bot token.",
                409: "Telegram says that another program reads this bot's messages. Give Fleet a bot of its own."
                }.get(e.code, f"Telegram answered with error {e.code}.")
    return f"Telegram can't be reached ({type(e).__name__})."


def question(update: dict[str, Any], owner: int) -> str | None:
    """The text, when the owner wrote it just now in the private chat with the bot. Otherwise nothing."""
    m = update.get("message") or {}
    chat, sender = m.get("chat") or {}, m.get("from") or {}
    if chat.get("type") != "private" or chat.get("id") != owner or sender.get("id") != owner:
        return None
    return str(m.get("text") or "") if time.time() - m.get("date", 0) <= TOO_OLD else None


TROUBLE = (OSError, ValueError, KeyError, http.client.HTTPException)


def turn() -> float:
    """Reads and answers new messages once. Returns how many seconds to wait before the next time."""
    with Session(get_engine()) as db:
        c = load_channels(db)
    if not (c.telegram_commands and personal(c)):
        reading["problem"] = ""
        return WHEN_OFF
    if state.token != c.telegram_token:
        state.token, state.offset = c.telegram_token, 0
    try:
        updates = call(c.telegram_token, "getUpdates", {
            "offset": state.offset, "timeout": WAIT, "limit": 20, "allowed_updates": ["message"]})
    except TROUBLE as e:
        if reading["problem"] != explain(e):
            log.warning("messages not read: %s", explain(e))
        reading["problem"] = explain(e)
        return AFTER_TROUBLE
    reading["problem"] = ""
    for update in updates:
        state.offset = update["update_id"] + 1  # first, so that one that fails is not read forever
        try:
            text = question(update, int(c.telegram_chat))
            if text is None:
                continue
            with Session(get_engine()) as db:
                reply = answer(db, text)
        except Exception as e:
            log.error("a message was not understood: %s", type(e).__name__)
            continue
        try:
            call(c.telegram_token, "sendMessage", {"chat_id": int(c.telegram_chat), "text": reply})
        except TROUBLE as e:
            log.warning("answer not sent: %s", explain(e))
    return 1


async def supervise() -> None:
    while True:
        wait: float = AFTER_TROUBLE
        try:
            wait = await run_in_threadpool(turn)
        except Exception as e:
            log.error("reading messages failed: %s", type(e).__name__)
        await asyncio.sleep(wait)
