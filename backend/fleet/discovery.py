"""Finds out what exists on the connected servers and around them, what it is, and what changed.

It reads only what the servers have sent anyway, so it costs them nothing and sends nothing into the network.
Finding something never gives Fleet a right to it: an admin approves each check, and a check needs no password.
"""

import asyncio
import ipaddress
import logging
import re
import ssl
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import alerts, audit, poller
from .api import get_setting, put_setting
from .auth import ROLES, Admin, Caller, Db, FreshAdmin, Reader, client_ip, now, own, problem
from .catalog import APPS, MODULES, NETWORK, SERVER, VIRTUAL, Product, product_of, split_image
from .db import get_engine
from .models import Change, Host, Integration, Item
from .reports import ContainerReport, clean
from .servers import is_online

log = logging.getLogger("fleet.discovery")
router = APIRouter(prefix="/api/v1")
TICK, CHECK_EVERY = 30, 60
KEEP_GONE, KEEP_EVENTS = timedelta(days=30), timedelta(days=90)
FAILURES = 2  # one lost answer is not a problem yet
KIND_MODULES = {
    "server": (SERVER,),
    "container": (APPS,),
    "project": (APPS,),
    "service": (APPS,),
    "unit": (SERVER,),
    "interface": (NETWORK,),
    "guest": (VIRTUAL,),
    "device": (NETWORK,),
}
KIND_NAMES = {
    "server": "Server",
    "container": "Container",
    "project": "Compose project",
    "service": "App",
    "unit": "Service",
    "interface": "Network card",
    "guest": "Virtual machine",
    "device": "Device",
}
QUIET = ("unit", "device")  # written down, but not worth a message
TLS_PORTS = (443, 8443, 9443, 8006, 8007, 10443)
Found = dict[tuple[str, str], dict[str, Any]]


class Policy(BaseModel):
    enabled: bool = True
    minutes: Annotated[int, Field(ge=1, le=1440)] = 5
    onboarding: Literal["ask", "auto"] = "auto"  # auto: check known apps without asking. Never anything with a password
    notify: bool = True
    exclude: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default=[], max_length=200)


def policy(db: Session) -> Policy:
    return Policy.model_validate(get_setting(db, "discovery", {}))


# --------------------------------------------------------------- What is there
def ports_of(shown: str) -> dict[str, tuple[int, bool]]:
    """'0.0.0.0:8096->8096/tcp' as {'8096/tcp': (8096 outside, reachable)}. Ranges count with their first port."""
    found: dict[str, tuple[int, bool]] = {}
    for at, outside, inside, kind in re.findall(r"(?:(\S+):)?(\d+)(?:-\d+)?->(\d+)(?:-\d+)?/(tcp|udp)", shown):
        key, open_ = f"{inside}/{kind}", not at.startswith(("127.", "[::1]"))
        if key not in found or (open_ and not found[key][1]):
            found[key] = (int(outside), open_)
    return found


def read(h: Host) -> tuple[Found, set[str]]:
    """Everything on one server, and the kinds that could be read at all. What can't be read isn't gone."""
    s, r = h.system or {}, ContainerReport.model_validate(h.containers)
    found: Found = {
        ("server", h.name): {
            "os": s.get("os", ""),
            "kernel": s.get("kernel", ""),
            "arch": s.get("arch", ""),
            "platform": s.get("platform", "linux"),
        }
    }
    known = {"server", "service"}
    if r.docker != "no answer":
        known |= {"container", "project"}
        projects: dict[str, list[str]] = {}
        for c in r.containers:
            p = product_of("container", c.name, c.image)
            github = re.match(r"https://github\.com/[\w.-]+/[\w.-]+", c.source)
            found["container", c.name] = {
                "image": c.image,
                "version": split_image(c.image)[1],
                "ports": c.ports,
                "project": c.project,
                "depends": sorted(c.depends),
                "source": github.group(0) if github else "",
                "product": p.key if p else "",
            }
            if c.project:
                projects.setdefault(c.project, []).append(c.name)
        for name, parts in projects.items():
            found["project", name] = {"containers": sorted(parts)}
    for a in r.services:
        p = product_of("service", a.name)
        found["service", a.name] = {"description": a.description, "ports": a.ports, "product": p.key if p else ""}
    if r.units is not None:
        known.add("unit")
        found |= {("unit", u): {} for u in r.units}
    if r.interfaces is not None:
        known.add("interface")
        found |= {("interface", i.name): {"mac": i.mac.lower(), "addresses": sorted(i.addresses)} for i in r.interfaces}
    if r.guests is not None:
        known.add("guest")
        found |= {("guest", g.id): {"name": g.name, "type": g.type} for g in r.guests}
    return found, known


def difference(kind: str, old: dict[str, Any], new: dict[str, Any]) -> str:
    """What changed, in words. Empty when it doesn't matter."""
    said = []
    for key, name in (
        ("image", "image"),
        ("os", "system"),
        ("kernel", "kernel"),
        ("name", "name"),
        ("project", "project"),
    ):
        if key in new and old.get(key) != new[key]:
            said.append(f"{name}: {old.get(key) or 'none'} -> {new[key] or 'none'}")
    for key, name in (("ports", "port"), ("addresses", "address"), ("depends", "dependency")):
        if key not in new:
            continue
        a, b = (
            {f"{o} -> {i}" for i, (o, _) in ports_of(x).items()} if isinstance(x, str) else {str(y) for y in x or []}
            for x in (old.get(key), new[key])
        )
        if a != b:
            said.append(
                "; ".join(
                    f"{word} {name} {', '.join(sorted(some))}"
                    for word, some in (("new", b - a), ("closed" if key == "ports" else "no longer", a - b))
                    if some
                )
            )
    return "; ".join(said)[:300]


def compare(db: Session, h: Host, skip: set[str]) -> list[Change]:
    """Brings the inventory of one server up to date. The first time is the baseline, without a list of changes."""
    found, known = read(h)
    at, changes = now(), []
    rows = {(i.kind, i.name): i for i in db.scalars(select(Item).where(Item.host_id == h.id))}
    first = not rows
    had = {kind for kind, _ in rows}

    def say(change: str, kind: str, name: str, detail: str = "") -> None:
        if name.lower() not in skip:
            changes.append(
                Change(
                    at=at,
                    host_id=h.id,
                    host_name=h.name,
                    change=change,
                    kind=kind,
                    name=name,
                    detail=detail[:300],
                    reviewed_by="",
                )
            )

    for row in [r for (kind, _), r in rows.items() if kind == "server"]:  # renamed in Fleet: still the same server
        if row.name != h.name:
            del rows["server", row.name]
            row.name = h.name
            rows["server", h.name] = row
    for (kind, name), data in found.items():
        old = rows.get((kind, name))
        if old is None:
            db.add(Item(host_id=h.id, kind=kind, name=name, data=data, first_seen=at, last_seen=at, ignored=False))
            # A kind that this server never told about before comes with a newer program, not with a change.
            if not first and (kind in had or kind in ("container", "project", "service")):
                say("new", kind, name, str(data.get("image") or data.get("description") or data.get("name") or ""))
            continue
        if old.gone_at:
            old.gone_at = None
            if kind != "unit":
                say("back", kind, name)
        if "moved" in old.data and kind == "server":
            data = data | ({} if is_online(h) else {"moved": old.data["moved"]})
        if old.data != data:
            what = difference(kind, old.data, data)
            old.data = data
            if what:
                say("changed", kind, name, what)
        if at - old.last_seen > timedelta(hours=1):  # not a write each time
            old.last_seen = at
    for (kind, name), row in rows.items():
        if kind in known and (kind, name) not in found and row.gone_at is None:
            row.gone_at = row.last_seen = at
            if kind != "unit":
                say("gone", kind, name)
    if first:
        changes = []
        say("baseline", "server", h.name, f"{len(found)} things found")
    return changes


def devices(db: Session, hosts: Iterable[Host], skip: set[str]) -> list[Change]:
    """Other devices, as the servers see them. Also notices when a server has moved to another address."""
    at, changes = now(), []
    rows = {i.name: i for i in db.scalars(select(Item).where(Item.kind == "device"))}
    cards = db.execute(select(Item.data, Item.host_id).where(Item.kind == "interface")).all()
    own = {d["mac"]: host_id for d, host_id in cards if d.get("mac") and host_id is not None}
    by_id = {h.id: h for h in db.scalars(select(Host))}
    addresses = {(by_id[i].customer_id, a) for d, i in cards if i in by_id for a in d.get("addresses", [])}
    first = not rows
    seen: dict[str, tuple[str, str]] = {}
    where: dict[str, int | None] = {}  # the customer of the server that saw it
    for h in hosts:
        for n in (h.containers or {}).get("neighbors") or []:
            seen.setdefault(n["mac"], (n["ip"], h.name))
            where.setdefault(n["mac"], h.customer_id)
    for mac, (ip, by) in seen.items():
        if mac in own:
            h, row = by_id[own[mac]], None
            if not is_online(h) and ip != h.address:
                row = db.scalar(select(Item).where(Item.host_id == h.id, Item.kind == "server"))
            if row is not None and row.data.get("moved") != ip:
                row.data = row.data | {"moved": ip}
                changes.append(
                    Change(
                        at=at,
                        host_id=h.id,
                        host_name=h.name,
                        change="changed",
                        kind="server",
                        name=h.name,
                        detail=f"seems to be at {ip} now, not {h.address}. Connect it again, and give it a "
                        "fixed address",
                        reviewed_by="",
                    )
                )
            continue
        if (where[mac], ip) in addresses or mac.startswith("02:42:") or {mac, ip} & skip:
            continue
        old = rows.get(mac)
        if old is None:
            db.add(
                Item(
                    host_id=None,
                    kind="device",
                    name=mac,
                    data={"ip": ip, "seen_by": by},
                    first_seen=at,
                    last_seen=at,
                    ignored=False,
                )
            )
            if not first:
                changes.append(
                    Change(
                        at=at,
                        host_name="Network",
                        change="new",
                        kind="device",
                        name=mac,
                        detail=f"{ip}, seen by {by}",
                        reviewed_by="",
                    )
                )
            continue
        if old.data.get("ip") != ip:
            changes.append(
                Change(
                    at=at,
                    host_name="Network",
                    change="changed",
                    kind="device",
                    name=mac,
                    detail=f"address: {old.data.get('ip')} -> {ip}",
                    reviewed_by="",
                )
            )
            old.data = old.data | {"ip": ip, "seen_by": by}
        if at - old.last_seen > timedelta(hours=1):
            old.last_seen = at
    return changes


# ------------------------------------------------------------------ What it is
def place(item: Item, address: str, product: Product | None) -> tuple[int, str, str] | None:
    """Port, way and path for a check, or None when Fleet can't reach it."""
    if item.kind == "container":
        ports = {i: o for i, (o, open_) in ports_of(item.data.get("ports", "")).items() if open_ and i.endswith("/tcp")}
        port = ports.get(f"{product.port}/tcp") if product else None
        fits = port is not None
        port = port or next(iter(ports.values()), None)
    elif item.kind == "service":
        ports_ = item.data.get("ports", [])
        fits = bool(product and product.port in ports_)
        port = product.port if product and fits else next(iter(ports_), None)
    else:
        return None
    if not port or not address:
        return None
    if product and fits:
        return port, product.way, product.path
    return port, "https" if port in TLS_PORTS else "tcp", "/"


def modules_of(item: Item, product: Product | None) -> list[str]:
    return list(product.modules if product else KIND_MODULES[item.kind])


def advice(item: Item, product: Product | None, checked: bool, told: bool) -> list[dict[str, Any]]:
    """What would be good to have. Fleet switches none of it on by itself."""
    a = [{"what": "Health check", "on": checked, "text": "Fleet looks once a minute whether it answers."}]
    a.append({"what": "Alerts", "on": told, "text": "Under Settings, with Telegram or ntfy."})
    if product and product.data:
        mine = item.name.startswith("patfixit_")
        a.append(
            {
                "what": "Backup",
                "on": False,
                "text": '"Back up now" of its server covers it. Fleet has no schedule yet.'
                if mine
                else "It holds data. Fleet doesn't know of any backup for it.",
            }
        )
    if product and product.power and item.data.get("ports"):
        a.append(
            {
                "what": "Protection",
                "on": False,
                "text": "Whoever gets in here can control servers or read secrets. "
                "Keep it on your network or VPN, never open to the internet.",
            }
        )
    return a


def connections(db: Session, c: Caller) -> list[dict[str, Any]]:
    """The Integrations Center: every app, and what Fleet does or could do with it."""
    hosts = {h.id: h for h in db.scalars(select(Host).where(Host.status != "waiting", own(c, Host.id)))}
    active = {i.item_id: i for i in db.scalars(select(Integration))}
    channels, skip = alerts.load(db), {x.lower() for x in policy(db).exclude}
    told = bool(channels.ntfy_url or (channels.telegram_token and channels.telegram_chat))
    out: list[dict[str, Any]] = []
    count: dict[tuple[int, str], int] = {}
    whose = dict(db.execute(select(Host.id, Host.customer_id)).all())
    places = {(whose.get(i.host_id or 0), i.address, i.port): i.item_id for i in active.values()}
    q = select(Item).where(Item.kind.in_(("container", "service")), own(c, Item.host_id)).order_by(Item.name)
    for item in db.scalars(q):
        i, h = active.get(item.id), hosts.get(item.host_id or 0)
        if (
            h is None
            or (item.gone_at and not i)
            or (not i and {item.name.lower(), h.name.lower()} & skip)
            or item.data.get("project") == "patfixit-fleet"
        ):
            continue
        product = product_of(item.kind, item.name, item.data.get("image", ""))
        at = place(item, h.address, product)
        if product and not item.gone_at:
            count[h.id, product.key] = count.get((h.id, product.key), 0) + 1
        state = "installed" if i else "ignored" if item.ignored else "available" if at else "unsupported"
        same = places.get((h.customer_id, h.address, at[0])) if at else None
        out.append(
            {
                "item_id": item.id,
                "id": i.id if i else None,
                "host_id": h.id,
                "host": h.name,
                "name": item.name,
                "kind": item.kind,
                "product": product.name if product else "",
                "key": product.key if product else "",
                "version": item.data.get("version", ""),
                "modules": modules_of(item, product),
                "state": state,
                "gone": item.gone_at is not None,
                "health": i.health if i else "",
                "note": i.note if i else "",
                "checked_at": i.checked_at if i else None,
                "approved_by": i.approved_by if i else "",
                "approved_at": i.approved_at if i else None,
                "address": address(h.address, *at) if at else "",
                "already": bool(same and same != item.id),
                "access": f"Fleet's server opens {address(h.address, *at)} once a minute and looks whether it "
                "answers. No password, no change."
                if at
                else "It has no port that Fleet can reach, so there is nothing to check.",
                "api": f"Managing it through its API is not built yet. It would need {product.api}."
                if product and product.api
                else "",
                "depends": item.data.get("depends", []),
                "project": item.data.get("project", ""),
                "source": item.data.get("source", ""),
                "advice": advice(item, product, i is not None, told),
            }
        )
    for x in out:
        x["twice"] = bool(x["key"]) and count.get((x["host_id"], x["key"]), 0) > 1
    return out


def address(host: str, port: int, way: str, path: str) -> str:
    return f"{host}:{port}" if way == "tcp" else f"{way}://{host}:{port}{path}"


# ------------------------------------------------------------------- Approving
def taken(db: Session, host: Host | None, address: str, port: int) -> Integration | None:
    """What is checked at this place already. Two customers can each have the same private address."""
    q = select(Integration).where(Integration.address == address, Integration.port == port)
    if host is not None:  # a device belongs to no customer, so it counts for all of them
        q = q.outerjoin(Host, Host.id == Integration.host_id).where(
            Integration.host_id.is_(None) | Host.customer_id.is_not_distinct_from(host.customer_id))
    return db.scalar(q.limit(1))


def approve(db: Session, item: Item, host: Host | None, port: int | None, by: str, ip: str) -> Integration:
    if host is not None:
        product = product_of(item.kind, item.name, item.data.get("image", ""))
        at = place(item, host.address, product)
        if at is None:
            raise problem(409, "unsupported", "It has no port that Fleet can reach.")
        where, (port, way, path) = host.address, at
        name = item.name
    else:
        if port is None:
            raise problem(422, "port_needed", "Choose the port to check.")
        where, way, path = str(item.data.get("ip")), "https" if port in TLS_PORTS else "tcp", "/"
        if not ipaddress.ip_address(where).is_private:
            raise problem(409, "not_private", "Fleet only checks devices in your own network.")
        name = where
    there = db.scalar(select(Integration).where(Integration.item_id == item.id)) or taken(db, host, where, port)
    if there:
        raise problem(409, "duplicate", f"{there.name} is checked at this address already.")
    i = Integration(
        item_id=item.id,
        host_id=item.host_id,
        name=name,
        address=where,
        port=port,
        way=way,
        path=path,
        approved_by=by,
        approved_at=now(),
        health="new",
        note="",
        failures=0,
    )
    db.add(i)
    item.ignored = False
    audit.write(
        db,
        by,
        ip,
        "integration.approve",
        f"{host.name if host else 'Network'}: {name}, {address(where, port, way, path)}",
    )
    db.flush()
    return i


def follow(db: Session, h: Host) -> None:
    """After a look at a server: pause checks of what can't be reached, and follow an app to its new port."""
    for i, item in db.execute(
        select(Integration, Item).join(Item, Item.id == Integration.item_id).where(Integration.host_id == h.id)
    ).all():
        if item.gone_at:
            i.health, i.note, i.failures = "gone", "It isn't on the server any more", 0
            continue
        # Published, but only for the server itself. A stopped app publishes nothing and is still checked.
        # Only a container's ports are text. A service has a list of numbers.
        if item.kind == "container":
            published = [open_ for k, (_, open_) in ports_of(item.data.get("ports", "")).items() if k.endswith("/tcp")]
            if published and not any(published):
                i.health, i.note, i.failures = "gone", "Only reachable on the server itself now", 0
                continue
        if i.health == "gone":
            i.health, i.note = "new", ""
        at = place(item, h.address, product_of(item.kind, item.name, item.data.get("image", "")))
        if (
            at
            and (h.address, at[0]) != (i.address, i.port)
            and not taken(db, h, h.address, at[0])
        ):
            audit.write(db, "fleet", "local", "integration.move", f"{h.name}: {i.name}, port {i.port} -> {at[0]}")
            i.address, (i.port, i.way, i.path), i.health = h.address, at, "new"


def onboard(db: Session, h: Host, skip: set[str]) -> None:
    """Only with the policy 'auto', and only products that Fleet knows."""
    done = set(db.scalars(select(Integration.item_id)))
    for item in db.scalars(
        select(Item).where(
            Item.host_id == h.id,
            Item.kind.in_(("container", "service")),
            Item.gone_at.is_(None),
            Item.ignored.is_(False),
        )
    ):
        product = product_of(item.kind, item.name, item.data.get("image", ""))
        if item.id in done or not product or item.name.lower() in skip or item.data.get("project") == "patfixit-fleet":
            continue
        at = place(item, h.address, product)
        if at and not taken(db, h, h.address, at[0]):
            approve(db, item, h, None, "policy auto", "local")


# -------------------------------------------------------------------- Scanning
def scan() -> int:
    """One round over all servers. A server that makes trouble is written down, and the others go on."""
    errors: dict[str, str] = {}
    with Session(get_engine(), expire_on_commit=False) as db:
        db.execute(text("SELECT pg_advisory_xact_lock(7777006)"))
        p = policy(db)
        skip = {x.lower() for x in p.exclude}
        changes: list[Change] = []
        good = []
        for h in db.scalars(select(Host).where(Host.status == "active").order_by(Host.id)).all():
            if {h.name.lower(), h.address} & skip:
                continue
            if not is_online(h) or not h.containers:
                errors[h.name] = "Offline, so nothing could be read" if h.seen_at else "No report yet"
                continue
            try:
                with db.begin_nested():
                    some = compare(db, h, skip)
                    db.flush()
                    follow(db, h)
                    if p.onboarding == "auto":
                        onboard(db, h, skip)
                    if some:
                        db.add_all(some)
                        count = {
                            c: sum(x.change == c for x in some) for c in ("baseline", "new", "back", "changed", "gone")
                        }
                        audit.write(
                            db,
                            "fleet",
                            "local",
                            "discovery.change",
                            f"{h.name}: " + ", ".join(f"{n} {c}" for c, n in count.items() if n),
                        )
                changes += some
                good.append(h)
            except Exception as e:
                log.error("discovery on server %s failed: %s", h.id, type(e).__name__)
                errors[h.name] = "Its report could not be used. Fleet's log has the details"
        try:
            with db.begin_nested():
                some = devices(db, good, skip)
                db.add_all(some)
                changes += some
        except Exception as e:
            log.error("discovery of devices failed: %s", type(e).__name__)
            errors["Network"] = "The list of devices could not be used. Fleet's log has the details"
        at = now()
        db.execute(delete(Change).where(Change.at < at - KEEP_EVENTS))
        db.execute(delete(Item).where(Item.gone_at < at - KEEP_GONE, Item.id.not_in(select(Integration.item_id))))
        db.execute(
            delete(Item).where(
                Item.kind == "device", Item.last_seen < at - KEEP_GONE, Item.id.not_in(select(Integration.item_id))
            )
        )
        put_setting(db, "discovery_state", {"at": at.isoformat(), "errors": errors})
        channels = alerts.load(db)
        db.commit()
    if p.notify:
        tell(channels, [c for c in changes if c.kind not in QUIET and c.change != "baseline"])
    return len(changes)


def tell(channels: alerts.Channels, changes: list[Change]) -> None:
    by_host: dict[str, list[str]] = {}
    for c in changes:
        by_host.setdefault(c.host_name, []).append(
            f"{KIND_NAMES[c.kind]} {c.name}: {c.change}" + (f" ({c.detail})" if c.detail else "")
        )
    for host, lines in by_host.items():
        more = [f"and {len(lines) - 15} more"] if len(lines) > 15 else []
        for bad in alerts.send(channels, f"Changed: {host}", "\n".join(lines[:15] + more), False):
            log.warning("change not sent: %s", bad)


def due() -> bool:
    with Session(get_engine()) as db:
        p = policy(db)
        if not p.enabled:
            return False
        last = get_setting(db, "discovery_state", {}).get("at")
        if not last or now() - datetime.fromisoformat(last) >= timedelta(minutes=p.minutes):
            return True
        # A server that just joined doesn't wait for its turn.
        new = select(Host.id).where(
            Host.status == "active",
            Host.containers.is_not(None),
            Host.id.not_in(select(Item.host_id).where(Item.host_id.is_not(None))),
        )
        skip = {x.lower() for x in p.exclude}
        return any(
            not {h.name.lower(), h.address} & skip and is_online(h)
            for h in db.scalars(select(Host).where(Host.id.in_(new)))
        )


class Asked:
    """'Scan now' asks from another thread. Asking many times still gives one scan."""

    wanted = False


def look_everywhere() -> None:
    with Session(get_engine()) as db:
        ids = set(db.scalars(select(Host.id).where(Host.status == "active")))
    poller.look_again.update(ids)
    poller.try_now.update(ids)


async def supervise() -> None:
    waited = 0
    while True:
        await asyncio.sleep(1)
        waited += 1
        try:
            if Asked.wanted:
                await run_in_threadpool(look_everywhere)
                await asyncio.sleep(5)  # so that the servers can answer with new numbers
                Asked.wanted = False
                await run_in_threadpool(scan)
                waited = 0
            elif waited >= TICK:
                waited = 0
                if await run_in_threadpool(due):
                    await run_in_threadpool(scan)
        except Exception as e:
            log.error("discovery failed: %s", type(e).__name__)


# --------------------------------------------------------------------- Checking
async def alive(where: str, port: int, way: str, path: str, seconds: float = 5) -> str:
    """Empty when it answers, otherwise what is wrong. Sends no password, follows no redirect."""
    context = None
    if way == "https":  # apps at home mostly have certificates of their own. Nothing secret is sent
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE

    async def go() -> str:
        reader, writer = await asyncio.open_connection(where, port, ssl=context)
        try:
            if way == "tcp":
                return ""
            writer.write(
                f"GET {path} HTTP/1.1\r\nHost: {where}:{port}\r\nUser-Agent: PatFixIt-Fleet\r\nAccept: */*\r\n"
                "Connection: close\r\n\r\n".encode("ascii")
            )
            await writer.drain()
            status = re.match(rb"HTTP/1\.[01] (\d{3})", await reader.read(64))
            if not status:
                return "It answers, but not like a web page"
            return f"It answers with error {status.group(1).decode()}" if status.group(1) >= b"500" else ""
        finally:
            writer.close()

    try:
        return await asyncio.wait_for(go(), seconds)
    except TimeoutError:
        return "No answer"
    except ssl.SSLError:
        return "No secure connection possible"
    except OSError:
        return "Nothing answers on this port"


def save_health(results: dict[int, str]) -> None:
    messages = []
    with Session(get_engine()) as db:
        for i in db.scalars(select(Integration).where(Integration.id.in_(results))):
            bad, before, i.checked_at = results[i.id], i.health, now()
            if i.health == "gone":
                continue
            i.failures = i.failures + 1 if bad else 0
            i.note = bad
            if not bad:
                i.health = "ok"
            elif i.failures >= FAILURES:
                i.health = "bad"
            # A server's own page and its alerts show its apps. A device has only this.
            if i.host_id is None and {before, i.health} in ({"ok", "bad"}, {"new", "bad"}):
                messages.append(
                    (f"{'Problem' if bad else 'OK again'}: {i.name}", bad or "It answers again.", bool(bad))
                )
        channels = alerts.load(db)
        db.commit()
    for title, said, urgent in messages:
        alerts.send(channels, title, said, urgent)


def to_check() -> list[tuple[int, str, int, str, str]]:
    with Session(get_engine()) as db:
        online = {h.id for h in db.scalars(select(Host)) if is_online(h)}  # offline is a problem of its own
        return [
            (i.id, i.address, i.port, i.way, i.path)
            for i in db.scalars(select(Integration))
            if i.health != "gone" and (i.host_id is None or i.host_id in online)
        ]


async def check_all() -> None:
    few = asyncio.Semaphore(10)

    async def one(i: int, *at: Any) -> tuple[int, str]:
        async with few:
            return i, await alive(*at)

    results = dict(await asyncio.gather(*(one(*x) for x in await run_in_threadpool(to_check))))
    if results:
        await run_in_threadpool(save_health, results)


async def supervise_checks() -> None:
    while True:
        await asyncio.sleep(CHECK_EVERY)
        try:
            await check_all()
        except Exception as e:
            log.error("checking apps failed: %s", type(e).__name__)


# -------------------------------------------------------------------------- API
def operator(c: Caller) -> None:
    if ROLES.index(c.role) < ROLES.index("operator"):
        raise problem(403, "not_allowed", "This needs the role operator.")


@router.get("/discovery")
def state(c: Reader, db: Db) -> dict[str, Any]:
    last = get_setting(db, "discovery_state", {})
    q = select(Item.kind, func.count()).where(Item.gone_at.is_(None), own(c, Item.host_id)).group_by(Item.kind)
    counts = {kind: n for kind, n in db.execute(q)}
    p, everything = policy(db), c.customers is None  # both lists below hold names from all customers
    return {
        "policy": p if everything else p.model_copy(update={"exclude": []}),
        "at": last.get("at"),
        "errors": last.get("errors", {}) if everything else {},
        "scanning": Asked.wanted,
        "counts": counts,
        "modules": MODULES,
        "unreviewed": db.scalar(
            select(func.count()).select_from(Change).where(Change.reviewed_by == "", own(c, Change.host_id))
        )
        or 0,
        "available": sum(x["state"] == "available" and bool(x["key"]) for x in connections(db, c)),
        "unhealthy": db.scalar(
            select(func.count())
            .select_from(Integration)
            .where(Integration.health == "bad", own(c, Integration.host_id))
        )
        or 0,
    }


@router.patch("/discovery")
def set_policy(body: dict[str, Any], s: FreshAdmin, request: Request, db: Db) -> dict[str, Any]:
    try:
        p = Policy.model_validate(policy(db).model_dump() | {k: v for k, v in body.items() if k in Policy.model_fields})
    except ValueError:
        raise problem(422, "invalid", "Check the interval (1 to 1440 minutes) and the list of exceptions.") from None
    p.exclude = sorted({clean(x) for x in p.exclude if clean(x)})
    put_setting(db, "discovery", p.model_dump())
    audit.write(
        db,
        s.user.username,
        client_ip(request),
        "discovery.settings",
        f"every {p.minutes} min, {'on' if p.enabled else 'off'}, {p.onboarding}, {len(p.exclude)} exceptions",
    )
    db.commit()
    return p.model_dump()


@router.post("/discovery/scan", status_code=202)
def scan_now(c: Reader, request: Request, db: Db) -> dict[str, str]:
    operator(c)
    if not Asked.wanted:
        Asked.wanted = True
        audit.write(db, c.name, client_ip(request), "discovery.scan")
        db.commit()
    return {"status": "started"}


@router.get("/discovery/changes")
def changes(c: Reader, db: Db, before: int | None = None, open_only: bool = False) -> list[dict[str, Any]]:
    q = select(Change).where(own(c, Change.host_id)).order_by(Change.id.desc()).limit(100)
    if before:
        q = q.where(Change.id < before)
    if open_only:
        q = q.where(Change.reviewed_by == "")
    return [
        {
            "id": x.id,
            "at": x.at,
            "host_id": x.host_id,
            "host": x.host_name,
            "change": x.change,
            "kind": x.kind,
            "what": KIND_NAMES.get(x.kind, x.kind),
            "name": x.name,
            "detail": x.detail,
            "reviewed_by": x.reviewed_by,
        }
        for x in db.scalars(q)
    ]


class Reviewed(BaseModel):
    up_to: int = Field(ge=1)  # so that nothing is marked that nobody saw


@router.post("/discovery/changes/reviewed", status_code=204)
def reviewed(body: Reviewed, c: Reader, request: Request, db: Db) -> None:
    operator(c)
    ids = db.scalars(
        update(Change)
        .where(Change.id <= body.up_to, Change.reviewed_by == "", own(c, Change.host_id))
        .values(reviewed_by=c.name)
        .returning(Change.id)
    ).all()
    if ids:
        audit.write(db, c.name, client_ip(request), "discovery.reviewed", f"{len(ids)} changes")
    db.commit()


@router.get("/inventory")
def inventory(c: Reader, db: Db, kind: str = "", module: str = "", host_id: int | None = None) -> list[dict[str, Any]]:
    """For other modules and programs: everything that was found, by kind, module or server."""
    hosts = {h.id: h.name for h in db.scalars(select(Host).where(Host.status != "waiting", own(c, Host.id)))}
    checked = {i.item_id: i for i in db.scalars(select(Integration))}
    q = select(Item).where(own(c, Item.host_id)).order_by(Item.kind, Item.name)
    q = q.where(Item.kind == kind) if kind else q
    q = q.where(Item.host_id == host_id) if host_id is not None else q
    out = []
    for i in db.scalars(q):
        p = product_of(i.kind, i.name, i.data.get("image", ""))
        mods, check = modules_of(i, p), checked.get(i.id)
        if (module and module not in mods) or (i.host_id is not None and i.host_id not in hosts):
            continue
        out.append(
            {
                "id": i.id,
                "host_id": i.host_id,
                "host": hosts.get(i.host_id or 0, ""),
                "kind": i.kind,
                "what": KIND_NAMES[i.kind],
                "name": i.name,
                "product": p.name if p else "",
                "modules": mods,
                "data": i.data,
                "first_seen": i.first_seen,
                "last_seen": i.last_seen,
                "gone_at": i.gone_at,
                "ignored": i.ignored,
                "health": check.health if check else "",
                "integration_id": check.id if check else None,
                "note": check.note if check else "",
                "port": check.port if check else None,
            }
        )
    return out


@router.get("/integrations")
def integrations(c: Reader, db: Db, module: str = "") -> list[dict[str, Any]]:
    return [x for x in connections(db, c) if not module or module in x["modules"]]


class NewIntegration(BaseModel):
    item_id: int
    port: Annotated[int, Field(ge=1, le=65535)] | None = None  # for a device. An app's port is known


@router.post("/integrations", status_code=201)
def add(body: NewIntegration, s: Admin, request: Request, db: Db) -> dict[str, Any]:
    item = db.get(Item, body.item_id)
    host = db.get(Host, item.host_id) if item and item.host_id else None
    if (
        item is None
        or item.gone_at
        or item.kind not in ("container", "service", "device")
        or (host is not None and host.status != "active")
    ):
        raise problem(404, "not_found", "This isn't there any more. Scan again.")
    try:
        i = approve(db, item, host, body.port, s.user.username, client_ip(request))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise problem(409, "duplicate", "Something is checked at this address already.") from None
    at = (i.address, i.port, i.way, i.path)
    number = i.id
    db.rollback()  # the check can take some seconds
    save_health({number: asyncio.run(alive(*at))})
    db.expire_all()
    done = db.get(Integration, number)
    return {"id": number, "health": done.health if done else "new", "note": done.note if done else ""}


@router.delete("/integrations/{number}", status_code=204)
def end(number: int, s: Admin, request: Request, db: Db) -> None:
    i = db.get(Integration, number)
    if i is None:
        raise problem(404, "not_found", "This integration doesn't exist.")
    item = db.get(Item, i.item_id)
    if item:
        item.ignored = True  # so that the policy 'auto' doesn't add it again
    db.delete(i)
    audit.write(db, s.user.username, client_ip(request), "integration.remove", f"{i.name}, {i.address}:{i.port}")
    db.commit()


class Ignore(BaseModel):
    ignored: bool


@router.patch("/inventory/{number}", status_code=204)
def ignore(number: int, body: Ignore, s: Admin, request: Request, db: Db) -> None:
    item = db.get(Item, number)
    if item is None:
        raise problem(404, "not_found", "This isn't there any more.")
    item.ignored = body.ignored
    audit.write(
        db,
        s.user.username,
        client_ip(request),
        "inventory.ignore" if body.ignored else "inventory.offer",
        f"{item.kind} {item.name}",
    )
    db.commit()
