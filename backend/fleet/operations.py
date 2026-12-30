"""Actions on servers: who may do what, starting them, and following them until they end.

The browser and the API never send a command. They choose a name from ACTIONS. The server has the same list
(agent/act.py) and checks everything again. An action goes on when the connection is lost; Fleet finds it again by
its number, and nothing ever runs twice.
"""
import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from . import audit, poller, programs
from .auth import ROLES, Caller, Db, Reader, client_ip, now, own, own_host, problem
from .catalog import DATABASES, HINTS, RELEASES
from .db import get_engine
from .models import Host, Operation
from .poller import KeyChanged, Target, Trouble
from .reports import clean
from .servers import agent_of, platform_of

log = logging.getLogger("fleet.operations")
router = APIRouter(prefix="/api/v1")
KEEP_DAYS, KEEP_OUTPUT = 30, 200_000
GIVE_UP = timedelta(minutes=15)  # without any answer
GIVE_UP_OFF = timedelta(minutes=1)  # after switching a server off, silence is what we expect
WAITS_FOR = timedelta(hours=6)  # then nobody expects it any more
MOST_WAITING = 100  # on one server
ASK_AGAIN = 10.0  # seconds, when patfixit.sh is busy on the server
FOLLOW_EVERY = 1.0  # at the most. It starts quicker, because most actions take less than a second
# Colors and cursor movements first, then every other control character except newline and tab.
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[@-_]")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


@dataclass(frozen=True)
class Action:
    label: str
    target: Literal["", "container", "app", "service"]
    role: str
    code: bool  # needs a one-time code from the last minutes
    effect: str
    notes: tuple[tuple[int, str], ...] = ()  # exit codes that are an answer, not a failure


ACTIONS = {
    "container.start": Action("Start", "container", "operator", False, "Starts this container."),
    "container.restart": Action("Restart", "container", "operator", False, "It is away for a moment."),
    "container.stop": Action("Stop", "container", "operator", True, "It stays off until someone starts it."),
    "service.start": Action("Start service", "service", "operator", False, "Starts this service."),
    "service.stop": Action("Stop service", "service", "operator", True,
                           "It stays off until someone starts it, or until the server restarts."),
    "service.restart": Action("Restart service", "service", "operator", True, "The service is away for a moment."),
    "app.deploy": Action("Install", "app", "admin", True,
                         "PatFixIt downloads and starts this app. It installs Docker first if that is missing."),
    "app.update": Action("Update", "app", "operator", True,
                         "PatFixIt gets the new version, makes a backup first if the app has a database, and goes "
                         "back to the old version if the new one fails."),
    "app.remove": Action("Remove", "app", "admin", True, "Removes the containers of this app. Its data stays."),
    "app.share": Action("Open to the network", "app", "admin", True,
                        "Everyone in your network can then open it. Some of these apps can control the whole server, "
                        "and some have no password of their own. It restarts for a moment."),
    "app.unshare": Action("Only on the server", "app", "admin", True,
                          "The network can't open it any more. It restarts for a moment."),
    "apps.check": Action("Check for updates", "", "operator", False, "Only looks. Nothing changes.",
                         ((10, "Updates are available"),)),
    "apps.update": Action("Update all apps", "", "operator", True,
                          "One app after the other. An update that fails goes back to the old version."),
    "apps.backup": Action("Back up now", "", "operator", False,
                          "Some apps with a database are away for a moment, one after the other."),
    "apps.verify": Action("Test the last backup", "", "operator", False,
                          "Reads the newest backup from start to end. Nothing changes."),
    "system.check": Action("Check for system updates", "", "operator", False, "Only looks. Nothing is installed.",
                           ((10, "Updates are available"),)),
    "system.update": Action("Install system updates", "", "admin", True,
                            "Updates the packages of the system. When Docker is one of them, all apps restart. The "
                            "server itself doesn't restart."),
    "agent.update": Action("Update Fleet's program", "", "admin", True,
                           "Puts the newer program that the owner signed on the server. The server checks the "
                           "signature, one server after the other."),
    "host.diagnose": Action("Run a check-up", "", "operator", False, "Only looks. Nothing changes.",
                            ((1, "Found something, see the output"),)),
    "host.cleanup": Action("Clean up images", "", "admin", True,
                           "Deletes images that no container uses. Never volumes, containers or data."),
    "host.reboot": Action("Restart server", "", "admin", True, "Everything on this server is away for some minutes.",
                          ((0, "The restart began"),)),
    "host.poweroff": Action("Switch off server", "", "admin", True,
                            "Someone has to switch it on again by hand. Fleet can't tell when it is safe to unplug.",
                            ((0, "The server began to switch off. Fleet can't tell when it is safe to unplug."),)),
}
# The version of the program on the server that brought these. All others are there from the start.
NEEDS = {"service.start": 2, "service.stop": 2} | dict.fromkeys(
    ("app.share", "app.unshare", "apps.verify", "system.check", "system.update"), 4) | {"agent.update": 6}
# Windows servers have no patfixit.sh. The same list as in agent/act.ps1.
WINDOWS = ("container.start", "container.stop", "container.restart", "service.start", "service.stop",
           "service.restart", "host.reboot", "host.poweroff")
ENDED = ("succeeded", "failed", "unknown")
WAITS = "Waits until the actions before it are done"
# Good for many servers at once. Restarting or switching off all of them by mistake would be too easy.
SEVERAL = ("apps.check", "apps.backup", "apps.verify", "host.diagnose", "system.check", "apps.update", "system.update",
           "host.cleanup", "agent.update")
# One request for several apps on several servers. Removing and opening to the network stay single.
LIST = ("container.start", "container.stop", "container.restart", "app.deploy", "app.update")
NEVER_WAIT = ("host.reboot", "host.poweroff")  # later, they would come as a surprise
# One server after the other, and stop when one fails.
IN_TURN = ("apps.update", "system.update", "host.cleanup", "agent.update")


class NewOperation(BaseModel):
    action: str = Field(max_length=40)
    target: str = Field(default="", max_length=128)


class Several(BaseModel):
    action: str = Field(max_length=40)
    host_ids: list[int] = Field(min_length=1, max_length=200)


class Item(BaseModel):
    host_id: int
    target: str = Field(min_length=1, max_length=128)


class ListOf(BaseModel):
    action: str = Field(max_length=40)
    items: list[Item] = Field(min_length=1, max_length=200)


class Install(BaseModel):
    apps: list[Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]] = Field(min_length=1, max_length=50)


class Follow(BaseModel):
    state: Literal["running", "done", "interrupted", "missing"]
    exit: int | None = None
    text: str = Field(default="", max_length=200_000)
    offset: int = Field(default=0, ge=0)


class App(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    category: str = Field(max_length=100)
    description: str = Field(max_length=300)
    deployed: bool
    port: int | None = None


class Apps(BaseModel):
    engine: str = Field(max_length=100)
    apps: list[App] = Field(max_length=300)


def plain(value: str) -> str:
    """Output from a server is untrusted: only its readable text is kept."""
    return CONTROL.sub("", ANSI.sub("", value).replace("\r\n", "\n").replace("\r", "\n"))


# ----------------------------------------------------------- Talking to a server
async def request(connection: Any, seconds: float = 45, **body: Any) -> dict[str, Any]:
    raw = await poller.ask(connection, "act", seconds, json.dumps(body).encode())
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise Trouble("The server's answer makes no sense. Connect it again to update its program.")
    if "error" in answer:
        kind = Busy if answer.get("busy") is True else Refusal
        raise kind(clean(str(answer["error"])) or "The server refused, without saying why.")
    if answer.get("v") != 1:
        raise Trouble("The server has another version of Fleet's program. Connect it again.")
    return answer


class Refusal(Trouble):
    """The server understood, and said no."""


class Busy(Refusal):
    """Not now: someone else works there. Nothing was started."""


def ask_once(t: Target, seconds: float = 45, **body: Any) -> dict[str, Any]:
    """For questions with a quick answer. Called from a worker thread. They change nothing, so asking twice is fine."""
    known, shared = poller.live.get(t.id, (None, None))
    if known == t and shared and poller.main_loop and poller.main_loop.is_running():
        # The connection that reads this server is open already. A new one costs up to a second on a small server.
        began = now()
        waiting = asyncio.run_coroutine_threadsafe(request(shared, seconds, **body), poller.main_loop)
        try:
            return waiting.result()
        except Refusal as e:
            raise problem(409, "server_says", str(e)) from e
        except Trouble as e:
            if now() - began > timedelta(seconds=seconds / 2):
                raise problem(502, "server_says", str(e)) from e  # slow, and it would be slow again
    async def go() -> dict[str, Any]:
        connection = await poller.connect(t)
        try:
            return await request(connection, seconds, **body)
        finally:
            connection.abort()
    try:
        return asyncio.run(go())
    except Trouble as e:
        raise problem(409 if isinstance(e, Refusal) else 502, "server_says", str(e)) from e


# ----------------------------------------------------------------- Following one
def change(op_id: str, append: str = "", only: str = "", **values: Any) -> None:
    with Session(get_engine()) as db:
        op = db.get(Operation, op_id, with_for_update=True)
        if op is None or op.status in ENDED or (only and op.status != only):
            return
        for k, v in values.items():
            setattr(op, k, v)
        if append:
            whole = op.output + append
            op.output = whole if len(whole) <= KEEP_OUTPUT else "[The beginning is cut off]\n" + whole[-KEEP_OUTPUT:]
        if op.status in ENDED:
            op.finished_at = now()
            result = {"succeeded": "ok"}.get(op.status, op.status)
            audit.write(db, "fleet", "local", "action.end", f"{op.host_name}: {op.action} {op.target}".strip(), result)
        db.commit()
        if op.status in ENDED:
            poller.look_again.add(op.host_id)


def load(op_id: str) -> tuple[Operation, Target] | None:
    with Session(get_engine(), expire_on_commit=False) as db:
        op = db.get(Operation, op_id)
        host = db.get(Host, op.host_id) if op else None
        if op is None or host is None or op.status in ENDED:
            return None
        nobody = Target(id=host.id, name=host.name, address="", port=0, host_key="", private_key="")
        try:
            return op, poller.target_of(host) if host.status == "active" else nobody
        except Trouble:  # its key can't be read
            return op, nobody


def verdict(action: str, code: int) -> dict[str, Any]:
    notes = dict(ACTIONS[action].notes) if action in ACTIONS else {}
    note = notes.get(code, "Done" if code == 0 else "")
    if note:
        return {"status": "succeeded", "note": note, "exit_code": code}
    text_ = {124: "Took too long and was stopped", 125: "Could not start"}.get(code, f"Failed with error {code}")
    return {"status": "failed", "note": text_, "exit_code": code}


async def begin(connection: Any, op: Operation) -> None:
    if op.action == "agent.update":  # the server needs the files before it can start
        files = programs.bundle()
        if files is None:
            raise Refusal("This version of Fleet has no signed server programs.")
        await request(connection, do="stage", **files)
    await request(connection, do="start", op=op.id, action=op.action, target=op.target)


async def run(op_id: str) -> None:
    """From the start, or from where it was when Fleet itself was restarted."""
    loaded = await run_in_threadpool(load, op_id)
    if loaded is None:
        return
    op, t = loaded
    if not t.address:
        await run_in_threadpool(change, op_id, status="unknown" if op.status == "running" else "failed",
                                note="Fleet no longer talks to this server")
        return
    connection: Any = None
    offset, sent, last_answer, tries, pause = op.offset, op.status == "running", now(), 0, FOLLOW_EVERY / 8
    # The connection that reads this server is open already. If it fails, the action gets one of its own.
    known, shared = poller.live.get(t.id, (None, None))
    if known == t:
        connection = shared
    try:
        while True:
            try:
                if connection is None:
                    connection = await poller.connect(t)
                if not sent:
                    # Written down first: from here on nobody can be sure that nothing happened.
                    await run_in_threadpool(change, op_id, status="running", note="")
                    if await run_in_threadpool(load, op_id) is None:  # cancelled in the same moment
                        return
                    sent = True
                    await begin(connection, op)
                try:
                    f = Follow.model_validate(await request(connection, do="follow", op=op_id, offset=offset))
                except ValidationError as e:
                    raise Trouble("The server's answer makes no sense.") from e
                except Refusal as e:
                    # It was asked to start already, so this says nothing about how the action went.
                    raise Trouble(str(e)) from e
                if f.state == "missing":
                    # The connection was lost before the request arrived. The number makes a second try safe.
                    await begin(connection, op)
                    continue
                last_answer, offset = now(), f.offset
                values: dict[str, Any] = {"offset": offset, "note": ""}
                if f.state == "done":
                    values |= verdict(op.action, f.exit if f.exit is not None else 125)
                elif f.state == "interrupted":
                    values |= {"status": "succeeded", "note": "Restarted"} if op.action == "host.reboot" else \
                              {"status": "failed", "note": "Interrupted, for example because the server restarted"}
                await run_in_threadpool(change, op_id, plain(f.text), **values)
                if f.state != "running":
                    return
            except Busy as e:
                if op.action in NEVER_WAIT:
                    await run_in_threadpool(change, op_id, status="failed", note=str(e))
                    return
                await run_in_threadpool(change, op_id, status="queued", note=f"Waits: {e}"[:300])
                await asyncio.sleep(ASK_AGAIN)  # then the loop below takes it up again
                return
            except Refusal as e:
                await run_in_threadpool(change, op_id, status="failed", note=str(e))
                return
            except KeyChanged as e:
                await run_in_threadpool(change, op_id, status="unknown" if sent else "failed", note=str(e))
                await run_in_threadpool(poller.block, t.id, str(e))
                return
            except Trouble as e:
                if connection and connection is not shared:
                    connection.abort()
                connection = None
                tries += 1
                if not sent and tries >= 3:
                    await run_in_threadpool(change, op_id, status="failed", note=f"Nothing was started. {e}"[:300])
                    return
                off = op.action == "host.poweroff"
                if now() - last_answer > (GIVE_UP_OFF if off else GIVE_UP):
                    await run_in_threadpool(
                        change, op_id, status="unknown", note="The server no longer answers. Fleet can't tell if it is "
                        "safe to unplug." if off else "The server stopped answering. Look there before you try again.")
                    return
                if sent:
                    await run_in_threadpool(change, op_id, note="No connection right now. Still trying.")
            await asyncio.sleep(pause if connection else 3)
            pause = min(FOLLOW_EVERY, pause * 1.5)
    finally:
        if connection and connection is not shared:
            connection.abort()


def open_operations() -> list[str]:
    """What has to be followed or started now. Each server does one thing at a time, in the order of the requests."""
    ready, ended = [], []
    busy: set[int] = set()
    with Session(get_engine()) as db:
        found = list(db.scalars(select(Operation).where(Operation.status.in_(("queued", "running")))
                                .order_by(Operation.created_at, Operation.place)))
        running = {op.host_id for op in found if op.status == "running"}
        for op in found:
            if op.status == "running":
                ready.append(op.id)
                continue
            in_turn = bool(op.batch) and op.action in IN_TURN
            if in_turn:  # one server after the other, and none after one that failed
                earlier = set(db.scalars(select(Operation.status).where(Operation.batch == op.batch,
                                                                       Operation.place < op.place)))
                if earlier & {"failed", "unknown"}:
                    ended.append((op.id, "Not started, because it did not work on a server before this one"))
                    continue
            elif op.created_at < now() - WAITS_FOR:
                ended.append((op.id, "Not started, because it waited too long for its turn"))
                continue
            first = op.host_id not in busy | running
            busy.add(op.host_id)
            if first and not (in_turn and earlier & {"queued", "running"}):
                ready.append(op.id)
    for op_id, why in ended:
        change(op_id, only="queued", status="failed", note=why)
    return ready


class Bell:
    """Lets a request, which runs in another thread, wake the loop below at once."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.event = asyncio.Event()

    def ring(self) -> None:
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.event.set)

    async def wait(self, seconds: float) -> None:
        self.loop = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(self.event.wait(), seconds)
        except TimeoutError:
            pass
        self.event.clear()


bell = Bell()


async def supervise() -> None:
    """Follows every open operation, also those from before a restart of Fleet."""
    tasks: dict[str, asyncio.Task[None]] = {}
    try:
        while True:
            try:
                for op_id in await run_in_threadpool(open_operations):
                    if op_id not in tasks:
                        tasks[op_id] = asyncio.create_task(run(op_id))
            except Exception as e:
                log.error("reading the operations failed: %s", type(e).__name__)
            for op_id, task in list(tasks.items()):
                if task.done():
                    if not task.cancelled() and task.exception():
                        log.error("operation %s: %s", op_id, type(task.exception()).__name__)
                    del tasks[op_id]
            await bell.wait(1)
    finally:
        for task in tasks.values():
            task.cancel()


# --------------------------------------------------------------------------- API
def controlled(db: Session, host_id: int, caller: Caller) -> Host:
    if ROLES.index(caller.role) < ROLES.index("operator"):
        raise problem(403, "not_allowed", "This needs the role operator.")
    h = own_host(db, caller, host_id)
    if h.status == "waiting":
        raise problem(404, "not_found", "This server doesn't exist.")
    if h.status != "active":
        raise problem(409, "blocked", "Fleet stopped talking to this server.")
    if not h.control:
        raise problem(409, "look_only", "Fleet can only look at this server. Connect it again with control.")
    return h


def suits(h: Host, action: str) -> None:
    if platform_of(h) == "windows" and action not in WINDOWS:
        raise problem(409, "not_on_windows", "This works on Linux servers only, not on Windows.")
    if action == "agent.update" and programs.bundle() is None:
        raise problem(409, "no_signature", "This version of Fleet has no signed server programs.")


def newest(h: Host, version: int = 2) -> None:  # 2 brought services and the command line
    if agent_of(h) < version:
        raise problem(409, "old_program", f"Fleet's program on {h.name} is older and doesn't know this. Connect the "
                      "server again with \"Add server\".")


def show(op: Operation, output: bool = False) -> dict[str, Any]:
    data = {"id": op.id, "host_id": op.host_id, "host": op.host_name, "action": op.action,
            "label": ACTIONS[op.action].label if op.action in ACTIONS else op.action, "target": op.target,
            "by": op.created_by, "status": op.status, "note": op.note, "batch": op.batch, "created_at": op.created_at,
            "finished_at": op.finished_at}
    return data | {"output": op.output} if output else data


@router.get("/actions")
def actions(c: Reader) -> list[dict[str, Any]]:
    """What this caller may do."""
    return [{"action": k, "label": a.label, "target": a.target, "code": a.code, "effect": a.effect,
             "windows": k in WINDOWS, "since": NEEDS.get(k, 1)}
            for k, a in ACTIONS.items() if ROLES.index(c.role) >= ROLES.index(a.role) and not (c.token and a.code)]


def allowed(name: str, target: str, c: Caller) -> Action:
    a = ACTIONS.get(name)
    if a is None:
        raise problem(422, "no_such_action", "Fleet doesn't know this action.")
    if ROLES.index(c.role) < ROLES.index(a.role):
        raise problem(403, "not_allowed", f"This needs the role {a.role}.")
    if bool(target) != bool(a.target):
        raise problem(422, "bad_target", "Name what this is for." if a.target else "This action takes no target.")
    if a.code and c.token:
        raise problem(403, "page_only", "API tokens can't do this. Do it on the Fleet page.")
    if a.code and not c.fresh:
        raise problem(403, "code_needed", "Type a new code from your authenticator app.")
    return a


def lock_hosts(db: Session, host_ids: list[int]) -> None:
    """One request at a time for each server. Always in the same order, and all of them before the first entry in the
    audit log: that entry holds a lock too, so two requests could otherwise wait for each other until one fails."""
    for host_id in sorted(set(host_ids)):
        db.execute(text("SELECT pg_advisory_xact_lock(7777005, :h)"), {"h": host_id})


def create(db: Session, h: Host, c: Caller, ip: str, action: str, target: str = "", batch: str = "",
           place: int = 0) -> Operation:
    lock_hosts(db, [h.id])
    before = list(db.scalars(select(Operation).where(Operation.host_id == h.id,
                                                     Operation.status.in_(("queued", "running")))))
    if before and action in NEVER_WAIT:
        raise problem(409, "busy", "Another action is still running on this server.")
    if any(o.status == "queued" and (o.action, o.target) == (action, target) for o in before):
        raise problem(409, "waits_already", "This is waiting for its turn already.")
    if len(before) >= MOST_WAITING:
        raise problem(409, "too_many", "Too many actions are waiting on this server.")
    op = Operation(id=uuid.uuid4().hex, host_id=h.id, host_name=h.name, action=action, target=target,
                   created_by=c.name, created_at=now(), status="queued", note=WAITS if before else "", output="",
                   offset=0, batch=batch, place=place)
    db.add(op)
    db.flush()  # the next one in the same request has to see it
    audit.write(db, c.name, ip, "action.start", f"{h.name}: {action} {clean(target)}".strip())
    return op


@router.post("/hosts/{host_id}/operations", status_code=202)
def start(host_id: int, body: NewOperation, c: Reader, request: Request, db: Db) -> dict[str, Any]:
    # The server first, so that a look-only server says so instead of asking for a code.
    h = controlled(db, host_id, c)
    suits(h, body.action)
    allowed(body.action, body.target, c)
    newest(h, NEEDS.get(body.action, 1))
    db.execute(delete(Operation).where(Operation.created_at < now() - timedelta(days=KEEP_DAYS)))
    op = create(db, h, c, client_ip(request), body.action, body.target)
    db.commit()
    bell.ring()
    return show(op)


@router.post("/operations", status_code=202)
def start_on_several(body: Several, c: Reader, request: Request, db: Db) -> list[dict[str, Any]]:
    """One answer for each server: the action, or why it was not started there."""
    if body.action not in SEVERAL:
        raise problem(422, "one_by_one", "This action can only be started on one server at a time.")
    allowed(body.action, "", c)
    batch, answers = uuid.uuid4().hex, []
    lock_hosts(db, body.host_ids)
    for place, host_id in enumerate(sorted(set(body.host_ids))):
        try:
            h = controlled(db, host_id, c)
            suits(h, body.action)
            newest(h, NEEDS.get(body.action, 1))
            answers.append(show(create(db, h, c, client_ip(request), body.action, batch=batch, place=place)))
        except HTTPException as e:
            detail: Any = e.detail
            answers.append({"host_id": host_id, "error": detail["message"]})
    db.commit()
    bell.ring()
    return answers


@router.post("/operations/list", status_code=202)
def start_a_list(body: ListOf, c: Reader, request: Request, db: Db) -> list[dict[str, Any]]:
    """The same action for several apps, also on several servers. One answer for each: the action, or why not."""
    if body.action not in LIST:
        raise problem(422, "one_by_one", "This action can only be started for one app at a time.")
    a = allowed(body.action, body.items[0].target, c)
    batch, answers = uuid.uuid4().hex, []
    lock_hosts(db, [i.host_id for i in body.items])
    wanted = sorted(dict.fromkeys((i.host_id, i.target) for i in body.items), key=lambda i: i[0])
    for place, (host_id, target) in enumerate(wanted):
        try:
            if a.target == "app" and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", target):
                raise problem(422, "bad_target", "This name is not valid.")
            h = controlled(db, host_id, c)
            suits(h, body.action)
            newest(h, NEEDS.get(body.action, 1))
            answers.append(show(create(db, h, c, client_ip(request), body.action, target, batch, place)))
        except HTTPException as e:
            detail: Any = e.detail
            answers.append({"host_id": host_id, "target": target, "error": detail["message"]})
    db.commit()
    bell.ring()
    return answers


@router.post("/hosts/{host_id}/install", status_code=202)
def install(host_id: int, body: Install, c: Reader, request: Request, db: Db) -> list[dict[str, Any]]:
    """Several apps, one after the other. The server itself checks again that each one is in the catalog."""
    h = controlled(db, host_id, c)
    suits(h, "app.deploy")
    allowed("app.deploy", body.apps[0], c)
    batch = uuid.uuid4().hex
    ops = [create(db, h, c, client_ip(request), "app.deploy", name, batch, place)
           for place, name in enumerate(dict.fromkeys(body.apps))]
    db.commit()
    bell.ring()
    return [show(o) for o in ops]


@router.delete("/operations/{op_id}", status_code=204)
def cancel(op_id: str, c: Reader, db: Db) -> None:
    """Only what has not begun. An installation that was broken off in the middle would leave half an app."""
    op = db.scalar(select(Operation).where(Operation.id == op_id, own(c, Operation.host_id)).with_for_update())
    if op is None:
        raise problem(404, "not_found", "This action doesn't exist.")
    if ROLES.index(c.role) < ROLES.index(ACTIONS[op.action].role if op.action in ACTIONS else "admin"):
        raise problem(403, "not_allowed", "Your role can't cancel this.")
    if op.status != "queued":
        raise problem(409, "too_late", "This has begun already.")
    db.rollback()
    change(op_id, only="queued", status="failed", note=f"Cancelled by {c.name}")


@router.get("/operations")
def operations(c: Reader, db: Db, host_id: int | None = None, batch: str = "") -> list[dict[str, Any]]:
    q = select(Operation).where(own(c, Operation.host_id)).order_by(Operation.created_at.desc())
    q = q.limit(200 if batch else 50)
    if batch:
        q = q.where(Operation.batch == batch)
    return [show(o) for o in db.scalars(q if host_id is None else q.where(Operation.host_id == host_id))]


@router.get("/operations/{op_id}")
def operation(op_id: str, c: Reader, db: Db) -> dict[str, Any]:
    op = db.scalar(select(Operation).where(Operation.id == op_id, own(c, Operation.host_id)))
    if op is None:
        raise problem(404, "not_found", "This action doesn't exist.")
    # Output can hold addresses and names of files. Looking at servers doesn't need it.
    return show(op, output=c.role != "viewer")


@router.get("/hosts/{host_id}/apps")
def apps(host_id: int, c: Reader, db: Db) -> dict[str, Any]:
    h = controlled(db, host_id, c)
    suits(h, "app.deploy")
    t = poller.target_of(h)
    db.rollback()  # don't keep the database busy while the server thinks
    try:
        found = Apps.model_validate(ask_once(t, do="apps"))
    except ValidationError:
        raise problem(502, "server_says", "The server's answer makes no sense.") from None
    for a in found.apps:
        a.category, a.description = clean(a.category), clean(a.description)
    return {"engine": clean(found.engine), "apps": [
        a.model_dump() | {"hint": HINTS.get(a.name, ""), "database": a.name in DATABASES,
                          "notes": RELEASES.get(a.name, "")} for a in found.apps]}


class Check(BaseModel):
    at: str = Field(max_length=64)
    exit: int
    text: str = Field(max_length=2000)


class Report(BaseModel):
    state: str = Field(max_length=40)
    fault: str = Field(max_length=2000)  # not "error": with that word a server refuses
    exit_code: int
    oom: bool
    started_at: str = Field(max_length=64)
    finished_at: str = Field(max_length=64)
    created_at: str = Field(max_length=64)
    image: str = Field(max_length=300)
    restarts: int
    policy: str = Field(max_length=40)
    memory_limit: int
    health: str = Field(max_length=40)
    failing: int
    checks: list[Check] = Field(max_length=5)
    ports: list[Annotated[str, Field(max_length=100)]] = Field(max_length=200)
    unit: str = Field(max_length=100)
    scope: dict[str, Annotated[str, Field(max_length=200)]] = Field(max_length=20)
    engine: dict[str, Annotated[str, Field(max_length=200)]] = Field(max_length=20)
    journal: str = Field(max_length=40_000)
    events: str = Field(max_length=20_000)
    processes: str = Field(max_length=20_000)
    logs: str = Field(max_length=200_000)


@router.get("/hosts/{host_id}/containers/{name}/report")
def container_report(host_id: int, name: str, c: Reader, request: Request, db: Db,
                     lines: Annotated[int, Query(ge=1, le=2000)] = 200) -> dict[str, Any]:
    """Everything about one container in one question: health, logs, what systemd and Docker say about it."""
    h = controlled(db, host_id, c)
    suits(h, "container.report")
    newest(h, 5)
    t = poller.target_of(h)
    if not request.headers.get("x-background"):
        audit.write(db, c.name, client_ip(request), "logs.read", f"{h.name}: {clean(name)}")
    db.commit()
    try:
        r = Report.model_validate(ask_once(t, do="container", target=name, lines=lines))
    except ValidationError:
        raise problem(502, "server_says", "The server's answer makes no sense.") from None

    def readable(v: Any) -> Any:
        return plain(v) if isinstance(v, str) else [readable(x) for x in v] if isinstance(v, list) else \
            {k: readable(x) for k, x in v.items()} if isinstance(v, dict) else v
    return {k: readable(v) for k, v in r.model_dump().items()}


@router.get("/hosts/{host_id}/containers/{name}/logs")
def container_logs(host_id: int, name: str, c: Reader, request: Request, db: Db,
                   lines: Annotated[int | None, Query(ge=1, le=2000)] = None) -> dict[str, str]:
    h = controlled(db, host_id, c)
    if lines:
        newest(h)
    t = poller.target_of(h)
    if not request.headers.get("x-background"):  # logs can hold private things, so it is written down who looked
        audit.write(db, c.name, client_ip(request), "logs.read", f"{h.name}: {clean(name)}")
    db.commit()
    body: dict[str, Any] = {"do": "view", "name": "docker.logs", "target": name, "lines": lines} if lines else \
                           {"do": "logs", "target": name}
    return {"text": plain(str(ask_once(t, **body).get("text", "")))[-KEEP_OUTPUT:]}
