#!/usr/bin/env python3
"""Ask PatFixIt Fleet from Telegram. Read-only: it can show things, never change them.

~/.config/patfixit/telegram.env (chmod 600) holds TELEGRAM_BOT_TOKEN= and TELEGRAM_CHAT_ID=.
Fleet is reached with fleet.env, as by the fleet command. Use a read-only API token there.
"""
import contextlib
import http.client
import importlib.util
import io
import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

spec = importlib.util.spec_from_file_location("fleet_cli", Path(__file__).with_name("fleet.py"))
fleet = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fleet  # its dataclass looks itself up there
spec.loader.exec_module(fleet)

DEFAULT = fleet.DEFAULT.with_name("telegram.env")
COMMANDS = {"/status": fleet.status, "/problems": fleet.problems, "/apps": fleet.apps}  # reading only
HELP = "/status  all servers\n/problems  what needs a look\n/apps  all containers"
LIMIT = 4096  # Telegram refuses a longer message


def load_config(path: Path) -> tuple[str, int]:
    if not path.is_file():
        raise fleet.FleetError(f"Make {path} with TELEGRAM_BOT_TOKEN= and TELEGRAM_CHAT_ID=, then: chmod 600 {path}")
    if path.stat().st_mode & 0o077:
        raise fleet.FleetError(f"Others can read {path}. Fix it with: chmod 600 {path}")
    values = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
    token, chat = values.get("TELEGRAM_BOT_TOKEN", "").strip(), values.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat.isdigit():  # a group has a negative number: only your own chat
        raise fleet.FleetError(f"{path} needs TELEGRAM_BOT_TOKEN and your own TELEGRAM_CHAT_ID (a number)")
    return token, int(chat)


def telegram(token: str, method: str, body: dict) -> Any:
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=70) as answer:
            return json.load(answer)["result"]
    except (OSError, http.client.HTTPException, ValueError, KeyError) as e:
        # Never the address or the message of the error: the token is part of the address
        raise fleet.FleetError(f"Telegram {method} failed ({type(e).__name__})") from None


def answer(text: str, config: Path) -> str:
    words = text.split()
    command = COMMANDS.get(words[0].split("@")[0].lower()) if words else None
    if command is None:
        return HELP
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            command(fleet.load_config(config), None)
    except fleet.FleetError as e:
        return str(e)
    return out.getvalue().strip() or "Nothing to show."


def pieces(text: str) -> list[str]:
    """The reply as the messages to send, each at most LIMIT characters."""
    parts = [""]
    for line in text.splitlines(keepends=True):
        if len(parts[-1]) + len(line) > LIMIT:
            parts.append("")
        while len(line) > LIMIT:  # one line that no message can hold
            parts[-1], line = line[:LIMIT], line[LIMIT:]
            parts.append("")
        parts[-1] += line
    return [p for p in parts if p.strip()]


def handle(update: dict, token: str, owner: int, config: Path) -> None:
    message = update.get("message") or {}
    if (message.get("chat") or {}).get("id") != owner:
        return  # strangers get no answer at all
    for piece in pieces(answer(message.get("text", ""), config)):
        telegram(token, "sendMessage", {"chat_id": owner, "text": piece})


def main(config: Path = DEFAULT, fleet_config: Path = fleet.DEFAULT) -> int:
    try:
        token, owner = load_config(config)
    except fleet.FleetError as e:
        print(e, file=sys.stderr)
        return 1
    offset = 0
    while True:
        try:
            for update in telegram(token, "getUpdates", {"offset": offset, "timeout": 50}):
                offset = update["update_id"] + 1
                handle(update, token, owner, fleet_config)
        except fleet.FleetError as e:
            print(e, file=sys.stderr)
            time.sleep(10)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    sys.exit(main())
