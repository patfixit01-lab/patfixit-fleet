"""Reads all approved servers over SSH, at the same time, so that a slow one never delays the others."""
import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncssh
from cryptography.exceptions import InvalidTag
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, lazyload, load_only

from . import audit
from .db import get_engine
from .models import Host, Metric
from .reports import ContainerReport, HostReport, clean, summary
from .security import decrypt

log = logging.getLogger("fleet.poller")
HOST_EVERY, CONTAINERS_EVERY, METRIC_EVERY = 10, 30, 60
OFFLINE_AFTER = timedelta(seconds=45)
MAX_ANSWER = 1024 * 1024
ACCOUNT = "patfixit-fleet"
live: dict[int, tuple["Target", asyncssh.SSHClientConnection]] = {}  # open connections, shared with the actions
look_again: set[int] = set()  # servers where an action just ended: read their containers right away
try_now: set[int] = set()  # someone asked for new numbers, so don't wait, not even after failures
logging.getLogger("asyncssh").setLevel(logging.ERROR)


class Trouble(Exception):
    """A problem with a text for the dashboard."""


class KeyChanged(Trouble):
    pass


class Target(BaseModel):
    id: int
    name: str
    address: str
    port: int
    host_key: str
    private_key: str


def pace(platform: str) -> tuple[float, float]:
    """Seconds between two looks at a server, and at its containers. Each look starts a program there."""
    return (2 * HOST_EVERY, 2 * CONTAINERS_EVERY) if platform == "windows" else (HOST_EVERY, CONTAINERS_EVERY)


def key_context(host_id: int) -> str:
    return f"host:{host_id}"


def target_of(h: Host) -> Target:
    try:
        key = decrypt(h.private_key, key_context(h.id))
    except (InvalidTag, ValueError) as e:
        raise Trouble("Fleet can't read its key for this server. Was the master key replaced? Connect it again.") from e
    return Target(id=h.id, name=h.name, address=h.address, port=h.port, host_key=h.host_key, private_key=key)


def load_targets() -> dict[int, Target]:
    """A key that can't be read stops this one server only."""
    found = {}
    with Session(get_engine()) as db:
        for h in db.scalars(select(Host).where(Host.status == "active").options(
                load_only(Host.name, Host.address, Host.port, Host.host_key, Host.private_key, Host.error),
                lazyload(Host.integrations))):
            try:
                found[h.id] = target_of(h)
            except Trouble as e:
                if h.error != str(e):
                    h.error = str(e)
        db.commit()
    return found


async def connect(t: Target) -> asyncssh.SSHClientConnection:
    pinned = asyncssh.import_public_key(t.host_key)
    try:
        return await asyncio.wait_for(asyncssh.connect(
            t.address, t.port, username=ACCOUNT, client_keys=[asyncssh.import_private_key(t.private_key)],
            known_hosts=([pinned], [], []), server_host_key_algs=[pinned.get_algorithm()], agent_path=None, config=None,
            preferred_auth="publickey", keepalive_interval=15, keepalive_count_max=2,
        ), 10)
    except asyncssh.HostKeyNotVerifiable as e:
        raise KeyChanged("The SSH host key changed. Fleet stopped talking to this server.") from e
    except asyncssh.KeyExchangeFailed as e:
        raise KeyChanged("The server no longer offers the SSH host key that you approved.") from e
    except asyncssh.PermissionDenied as e:
        raise Trouble("The server refuses Fleet's key. Was Fleet removed there, or is AllowUsers set?") from e
    except (TimeoutError, OSError, asyncssh.Error) as e:
        log.warning("server %s: %s: %s", t.id, type(e).__name__, clean(str(e)))
        raise Trouble("No answer over SSH.") from e


async def ask(connection: asyncssh.SSHClientConnection, word: str, seconds: float, say: bytes = b"") -> bytes:
    """One fixed word, one answer, never more than 1 MB of it in memory."""
    async def read() -> bytes:
        process: Any  # bytes, although the library declares text
        async with connection.create_process(word, encoding=None, stderr=asyncssh.DEVNULL) as process:
            # Windows' SSH server doesn't tell a program which word was asked for, so it comes this way as well.
            try:
                process.stdin.write(say or word.encode() + b"\n")
                process.stdin.write_eof()
            except OSError:
                pass  # it answered already, without waiting for this. The answer is what counts
            data = b""
            while chunk := await process.stdout.read(65536):
                data += chunk
                if len(data) > MAX_ANSWER:
                    process.kill()
                    raise Trouble("The server sent far too much data.")
            return data
    try:
        return await asyncio.wait_for(read(), seconds)
    except TimeoutError as e:
        raise Trouble("The server is too slow to answer.") from e
    except (OSError, asyncssh.Error) as e:
        raise Trouble("The connection was lost.") from e


def parse[T: BaseModel](kind: type[T], data: bytes) -> T:
    try:
        return kind.model_validate_json(data)
    except ValidationError as e:
        raise Trouble("The server's answer makes no sense. Join it again to update its program.") from e


def save(host_id: int, values: dict[str, Any], metric: dict[str, Any] | None = None) -> None:
    with Session(get_engine()) as db:
        host = db.get(Host, host_id)
        if host is None or host.status != "active":
            return
        for k, v in values.items():
            setattr(host, k, v)
        if metric:
            at = datetime.now(UTC)
            db.add(Metric(host_id=host_id, at=at, **metric))
            db.execute(delete(Metric).where(Metric.host_id == host_id, Metric.at < at - timedelta(hours=24)))
        db.commit()


def block(host_id: int, text: str) -> None:
    with Session(get_engine()) as db:
        host = db.get(Host, host_id)
        if host is None or host.status != "active":
            return
        if db.scalar(select(Host.id).where(Host.address == host.address, Host.id != host.id).limit(1)):
            text = f"{text} Another customer's server has the same address, and Fleet's network leads to only one."
        host.status, host.error = "blocked", text[:300]
        audit.write(db, "fleet", "local", "host.blocked", f"{host.name} ({host.address}): SSH host key", "refused")
        db.commit()


async def watch(t: Target) -> None:
    """Runs as long as the server is approved. Keeps one connection open."""
    connection: asyncssh.SSHClientConnection | None = None
    old: HostReport | None = None
    old_at = next_containers = next_metric = 0.0
    failures = 0
    try:
        while True:
            started = time.monotonic()
            try_now.discard(t.id)
            try:
                if connection is None:
                    connection = await connect(t)
                    live[t.id] = (t, connection)
                report = parse(HostReport, await ask(connection, "host", 15))
                now = time.monotonic()
                data = summary(report, old, now - old_at)
                old, old_at, failures = report, now, 0
                metric = None
                if now >= next_metric and data["cpu"] is not None:
                    metric = {k: data[k] for k in ("cpu", "memory", "disk", "temperature")}
                    next_metric = now + METRIC_EVERY
                await run_in_threadpool(save, t.id, {"system": data, "seen_at": datetime.now(UTC), "error": ""}, metric)
                if now >= next_containers or t.id in look_again:
                    look_again.discard(t.id)
                    began = datetime.now(UTC)  # an action that ends during the look may be missing in it
                    found = parse(ContainerReport, await ask(connection, "containers", 45))
                    await run_in_threadpool(save, t.id, {"containers": found.model_dump(), "containers_at": began})
                    next_containers = now + pace(report.platform)[1]
            except KeyChanged as e:
                await run_in_threadpool(block, t.id, str(e))
                return
            except Trouble as e:
                failures += 1
                live.pop(t.id, None)
                if connection:
                    connection.abort()
                    connection = None
                await run_in_threadpool(save, t.id, {"error": str(e)})
            except Exception as e:  # never let one server end its own watch for good
                failures += 1
                log.error("server %s: %s", t.id, type(e).__name__)
            pause = pace(old.platform if old else "linux")[0] if not failures else min(60, HOST_EVERY * failures)
            # Early on, look twice quickly: CPU needs two reports.
            if old and next_metric == 0:
                await asyncio.sleep(2)
                continue
            while True:
                rest = started + pause - time.monotonic()
                await asyncio.sleep(min(1, max(0.1, rest)))
                if rest <= 1 or t.id in try_now or (t.id in look_again and not failures):
                    break
    finally:
        if connection:
            if live.get(t.id, (None, None))[1] is connection:
                del live[t.id]
            connection.abort()


main_loop: asyncio.AbstractEventLoop | None = None  # where the connections in `live` belong


async def supervise() -> None:
    """Starts and stops the watches, so that they follow the list of approved servers."""
    global main_loop
    main_loop = asyncio.get_running_loop()
    tasks: dict[int, tuple[Target, asyncio.Task[None]]] = {}
    try:
        while True:
            try:
                wanted = await run_in_threadpool(load_targets)
            except Exception as e:
                log.error("reading the server list failed: %s", type(e).__name__)
                await asyncio.sleep(5)
                continue
            for host_id, (target, task) in list(tasks.items()):
                if wanted.get(host_id) != target or task.done():
                    task.cancel()
                    del tasks[host_id]
            for host_id, target in wanted.items():
                if host_id not in tasks:
                    tasks[host_id] = (target, asyncio.create_task(watch(target)))
            await asyncio.sleep(2)
    finally:
        for _, task in tasks.values():
            task.cancel()
