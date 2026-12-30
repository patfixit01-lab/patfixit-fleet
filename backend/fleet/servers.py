"""API for servers: joining, approving, removing and showing them."""
import base64
import hashlib
import ipaddress
import re
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import asyncssh
from cryptography import x509
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, delete, func, or_, select, text
from sqlalchemy.orm import Session, lazyload

from . import audit, programs
from .auth import (
    ROLES,
    Admin,
    Caller,
    Db,
    FreshAdmin,
    Reader,
    check_limit,
    client_ip,
    count_attempt,
    fresh_admin,
    now,
    own,
    own_host,
    problem,
)
from .catalog import DATABASES, HINTS, RELEASES, product_of
from .config import get_settings
from .customers import named
from .models import Host, JoinCode, Metric, Setting
from .poller import OFFLINE_AFTER, key_context, look_again, try_now
from .programs import ENGINE_SHA, ENGINE_URL
from .reports import AGENT_VERSION, clean
from .security import digest, encrypt, new_code, normalize_code

router = APIRouter(prefix="/api/v1")
public = APIRouter()
AGENT = Path(__file__).parent / "agent"
MAX_WAITING = 20


class Join(BaseModel):
    code: str = Field(max_length=64)
    hostname: str = Field(min_length=1, max_length=255)
    address: str = Field(max_length=45)
    port: Annotated[int, Field(ge=1, le=65535)]
    host_key: str = Field(max_length=1000)
    control: bool = False


class HostChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    customer: str | None = Field(default=None, max_length=60)


class NewCode(BaseModel):
    control: bool = False
    customer: str = Field(default="", max_length=60)  # whose server it will be
    platform: Literal["linux", "windows"] = "linux"


@lru_cache
def certificate_pin() -> str:
    cert = x509.load_pem_x509_certificate(get_settings().tls_cert.read_bytes())
    der = cert.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return "sha256//" + base64.b64encode(hashlib.sha256(der).digest()).decode()


def fingerprint(host_key: str) -> str:
    return asyncssh.import_public_key(host_key).get_fingerprint()


def valid_address(value: str) -> str:
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        raise problem(422, "bad_address", "This is not a valid IPv4 address.") from None
    vpn = ip in ipaddress.ip_network("100.64.0.0/10")
    if not (ip.is_private or vpn) or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
        raise problem(422, "bad_address", "Fleet only connects to servers in a private network or VPN.")
    return str(ip)


@public.get("/join.sh", include_in_schema=False)
def join_script() -> PlainTextResponse:
    """Holds no secret. It carries the pin of this server's certificate, so nobody can answer in Fleet's place."""
    script = (AGENT / "join.sh").read_text().replace("@ADDRESS@", get_settings().allowed_hosts[0])
    script = script.replace("@PIN@", certificate_pin()).replace("@ENGINE_URL@", ENGINE_URL)
    script = script.replace("@RELEASE_KEY@", programs.public_key()).replace("@PROGRAMS@", programs.manifest().rstrip())
    script = script.replace("@ENGINE_SHA@", ENGINE_SHA).replace("@ACT@", (AGENT / "act.py").read_text().rstrip())
    return PlainTextResponse(script.replace("@COLLECT@", (AGENT / "collect.py").read_text().rstrip()))


@lru_cache
def windows_script() -> str:
    cert = x509.load_pem_x509_certificate(get_settings().tls_cert.read_bytes())
    script = (AGENT / "join.ps1").read_text().replace("@ADDRESS@", get_settings().allowed_hosts[0])
    script = script.replace("@CERTIFICATE@", cert.fingerprint(SHA256()).hex().upper())
    for mark, name in (("@GATE@", "gate.ps1"), ("@ACT@", "act.ps1")):
        script = script.replace(mark, (AGENT / name).read_text().rstrip())
    return script


@public.get("/join.ps1", include_in_schema=False)
def join_script_windows() -> PlainTextResponse:
    """Holds no secret. The command that downloads it knows its hash, so nobody can answer in Fleet's place."""
    return PlainTextResponse(windows_script())


def windows_command(address: str, control: bool) -> str:
    wanted = hashlib.sha256(windows_script().encode()).hexdigest().upper()
    return (f"$f = \"$env:TEMP\\fleet-join.ps1\"; curl.exe -fsSk https://{address}:7777/join.ps1 -o $f; "
            f"if ((Get-FileHash $f).Hash -eq '{wanted}') {{ powershell.exe -NoProfile -ExecutionPolicy Bypass -File $f"
            f"{' -Control' if control else ''} }} else {{ 'This is not the file from Fleet. Nothing was run.' }}")


@router.post("/hosts/join-code", status_code=201)
def make_join_code(s: FreshAdmin, request: Request, db: Db, body: NewCode | None = None) -> dict[str, Any]:
    code, expires = new_code(), now() + timedelta(minutes=10)
    db.execute(delete(JoinCode).where(JoinCode.expires_at < now()))
    customer = clean(body.customer) if body else ""
    db.add(JoinCode(code_hash=digest(normalize_code(code)), created_by=s.user.username, expires_at=expires,
                    customer_id=named(db, customer)))
    audit.write(db, s.user.username, client_ip(request), "host.code", customer)
    db.commit()
    address = get_settings().allowed_hosts[0]
    command = (f"curl -fsSk --pinnedpubkey '{certificate_pin()}' https://{address}:7777/join.sh -o fleet-join.sh"
               " && sudo bash fleet-join.sh" + (" --control" if body and body.control else ""))
    if body and body.platform == "windows":
        command = windows_command(address, body.control)
    return {"code": code, "command": command, "expires_at": expires}


@router.delete("/hosts/join-code", status_code=204)
def cancel_join_codes(s: Admin, request: Request, db: Db) -> None:
    """All of them: only their hashes are known, so one can't be told from another."""
    db.execute(delete(JoinCode))
    audit.write(db, s.user.username, client_ip(request), "host.code.cancel")
    db.commit()


def joining(db: Session, address: str, host_key: str, customer_id: int | None) -> Host | None:
    """The server that joins again, or None for a new one.

    Several customers can have a server at this address. A join code only ever takes over a record of its own
    customer ("no customer" counts as one). The same SSH host key shows that it is the very same machine.
    """
    found = list(db.scalars(select(Host).where(Host.address == address).order_by(Host.id)))
    own = [h for h in found if h.customer_id == customer_id]
    same = [h for h in found if h.host_key == host_key]
    loose = [h for h in same if h.customer_id is None]  # at most one, as for any customer
    mine = own or loose if customer_id else loose or same or own
    if len(mine) > 1:  # the same key at several customers: copies of one machine
        raise problem(409, "address_taken", f"Several customers have a server at {address}. Make the join code "
                      "for its customer, on the Add server page.")
    return mine[0] if mine else None


@router.post("/join", status_code=201)
def join(body: Join, request: Request, db: Db) -> dict[str, str]:
    """Called by join.sh. The code allows one request to join, nothing more."""
    ip = client_ip(request)
    check_limit(db, "join", ip, "")
    code = db.execute(delete(JoinCode).where(JoinCode.code_hash == digest(normalize_code(body.code)))
                      .returning(JoinCode.created_by, JoinCode.expires_at, JoinCode.customer_id)).first()
    if code is None or code.expires_at < now():
        count_attempt(db, "join", ip, "")
        audit.write(db, "server", ip, "host.join", result="refused")
        db.commit()
        raise problem(403, "bad_code", "The join code is wrong, used or too old. Make a new one on the Fleet page.")
    address, name = valid_address(body.address), clean(body.hostname)[:64] or "unnamed"
    if not re.fullmatch(r"(ssh-ed25519|ecdsa-sha2-nistp(256|384|521)) [A-Za-z0-9+/=]+", body.host_key):
        raise problem(422, "bad_key", "Fleet needs an ed25519 or ecdsa SSH host key.")
    try:
        fingerprint(body.host_key)
    except asyncssh.KeyImportError:
        raise problem(422, "bad_key", "This SSH host key can't be read.") from None
    db.execute(text("SELECT pg_advisory_xact_lock(7777004)"))
    host = joining(db, address, body.host_key, code.customer_id)
    if host is None and count_waiting(db) >= MAX_WAITING:
        raise problem(409, "too_many", "Too many servers are waiting for approval.")
    if host is None:
        host = Host(address=address, created_at=now(), private_key=b"")
        db.add(host)
    elif host.status != "waiting" and address not in (ip, get_settings().allowed_hosts[0]):
        # Fleet's own server is the exception: it is seen with an address of Docker.
        raise problem(409, "address_taken", f"{address} belongs to another server that is connected already. Remove "
                      "that one in Fleet first. If it is another customer's, choose that customer on the Add server "
                      "page.")
    # Joining again always needs a new approval, also for a server that was approved before.
    key = asyncssh.generate_private_key("ssh-ed25519")
    host.name, host.port, host.host_key = name, body.port, body.host_key
    host.status, host.error, host.system, host.containers, host.seen_at = "waiting", "", None, None, None
    host.control = body.control
    if code.customer_id:
        host.customer_id = code.customer_id
    db.flush()
    host.private_key = encrypt(key.export_private_key().decode(), key_context(host.id))
    audit.write(db, "server", ip, "host.join",
                f"{name} ({address}), {'control' if body.control else 'look only'}, code from {code.created_by}")
    db.commit()
    return {"key": " ".join(key.export_public_key().decode().split()[:2])}


def count_waiting(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Host).where(Host.status == "waiting")) or 0


def agent_of(h: Host) -> int:
    return int((h.system or {}).get("agent", 1))


def platform_of(h: Host) -> str:
    return str((h.system or {}).get("platform", "linux"))


def is_online(h: Host) -> bool:
    return h.status == "active" and h.seen_at is not None and now() - h.seen_at < OFFLINE_AFTER


def health_of(c: dict[str, Any]) -> str:
    """The health of a container that still means something. Docker keeps the last result after a container ends."""
    return str(c.get("health", "")) if c.get("state") == "running" else ""


def containers_of(h: Host) -> list[dict[str, Any]]:
    """The containers of the last report."""
    return [c | {"health": health_of(c)} for c in (h.containers or {}).get("containers", [])]


def problems(h: Host, online: bool) -> list[dict[str, str]]:
    """What needs a look, worst first. The key stays the same while numbers in the text change."""
    if h.status == "blocked":
        return [{"level": "critical", "text": h.error, "key": "blocked"}]
    if h.status != "active":
        return []
    if not online:
        text_ = f"Offline. {h.error}".strip()
        return [{"level": "critical", "text": text_, "key": "offline"}] if h.seen_at or h.error else []
    s, found = h.system or {}, []
    for d in s.get("disks", []):
        full = d["percent"] or 0
        if full >= 85:
            found.append(("critical" if full >= 95 else "warning", f"Disk {d['mount']} is {full:.0f}% full",
                          f"disk {d['mount']}"))
    if (s.get("temperature") or 0) >= 75:
        found.append(("critical" if s["temperature"] >= 82 else "warning", f"{s['temperature']:.0f} °C", "hot"))
    if s.get("low_voltage"):
        found.append(("critical", "Low voltage: check the power supply", "voltage"))
    if (s.get("memory") or 0) >= 90:
        found.append(("warning", f"Memory is {s['memory']:.0f}% full", "memory"))
    for c in containers_of(h):
        key = f"container {c['name']}"
        if c["health"] == "unhealthy":
            found.append(("critical", f"Container {c['name']} is unhealthy", key))
        elif c["state"] == "restarting":
            found.append(("critical", f"Container {c['name']} keeps restarting", key))
        elif c["state"] == "exited" and c["exit_code"] == 137 and c.get("oom"):
            found.append(("critical", f"Container {c['name']} ran out of memory and stopped", key))
        elif c["state"] == "exited" and c["exit_code"] not in (0, 137, 143):  # 137 and 143: stopped by someone
            found.append(("warning", f"Container {c['name']} stopped with error {c['exit_code']}", key))
    if (h.containers or {}).get("docker") == "no answer":
        found.append(("warning", "Docker doesn't answer", "docker"))
    if s.get("failed_services"):
        found += [("warning", f"Service {x.removesuffix('.service')} failed", f"service {x}")
                  for x in s["failed_services"][:5]]
    for i in h.integrations:
        if i.health == "bad":
            found.append(("warning", f"{i.name} doesn't answer on port {i.port}", f"integration {i.id}"))
    if s.get("reboot_required"):
        found.append(("info", "Needs a restart to finish updates", "reboot"))
    if agent_of(h) < AGENT_VERSION:
        found.append(("info", "Fleet's program there is older and doesn't find everything. Connect this server again "
                      "with \"Add server\"", "program"))
    order = {"critical": 0, "warning": 1, "info": 2}
    listed_ = [{"level": level, "text": t, "key": key} | fix_for(h, key)
               for level, t, key in sorted(found, key=lambda x: order[x[0]])]
    for p in listed_:
        if p.get("action") == "agent.update":  # then "Add server" is not needed
            p["text"] = "Fleet's program there is older. A newer one, signed by the owner, is ready"
    return listed_


def fix_for(h: Host, key: str) -> dict[str, str]:
    """The one action from the fixed list that can solve this problem, if there is one."""
    if not h.control:
        return {}
    kind, _, name = key.partition(" ")
    windows = platform_of(h) == "windows"
    if kind == "program":  # from number 6 on a server can check a signed update
        can = not windows and agent_of(h) >= 6 and programs.bundle() is not None
        return {"action": "agent.update", "target": ""} if can else {}
    boxes = {c["name"]: c for c in (h.containers or {}).get("containers", [])}
    if kind == "integration":  # an app that doesn't answer: its container, when it has one here
        name = next((i.name for i in h.integrations if str(i.id) == name), "")
        kind = "container" if name in boxes else ""
    if kind == "container" and boxes.get(name, {}).get("project") != "patfixit-fleet":
        return {"action": "container.restart", "target": name}
    if kind == "service" and (windows or name.endswith(".service")):
        return {"action": "service.restart", "target": name}
    if kind == "docker" and not windows:
        return {"action": "service.restart", "target": "docker.service"}
    if kind == "disk" and not windows:
        return {"action": "host.cleanup", "target": ""}
    return {"action": "host.reboot", "target": ""} if kind == "reboot" else {}


def show(h: Host, admin: bool, details: bool = False) -> dict[str, Any]:
    online = is_online(h)
    listed = containers_of(h)
    data: dict[str, Any] = {
        "id": h.id, "name": h.name, "address": h.address, "status": h.status, "online": online, "seen_at": h.seen_at,
        "error": h.error, "control": h.control,
        "agent": agent_of(h) if h.system else None, "platform": platform_of(h),
        "customer": h.customer, "problems": problems(h, online),
        "system": h.system,
        "docker": (h.containers or {}).get("docker"), "containers_total": len(listed) if h.containers else None,
        "containers_running": sum(c["state"] == "running" for c in listed) if h.containers else None,
    }
    if admin:
        data |= {"fingerprint": fingerprint(h.host_key), "created_at": h.created_at}
    if details:
        data |= {"containers": listed, "services": (h.containers or {}).get("services", []),
                 "containers_at": h.containers_at}
    return data


def overview_numbers(db: Session, c: Caller) -> dict[str, Any]:
    shown = [show(h, False) for h in db.scalars(select(Host).where(Host.status != "waiting", own(c, Host.id)))]
    counted = [h for h in shown if h["docker"] == "ok" and h["online"]]
    return {
        "total": len(shown), "online": sum(h["online"] for h in shown),
        "containers_running": sum(h["containers_running"] for h in counted) if counted else None,
        "containers_total": sum(h["containers_total"] for h in counted) if counted else None,
        "problems": sum(p["level"] != "info" for h in shown for p in h["problems"]) if shown else None,
        "waiting": count_waiting(db),
    }


@router.get("/hosts")
def hosts(c: Reader, db: Db) -> list[dict[str, Any]]:
    admin = c.role == "admin"
    q = select(Host).where(own(c, Host.id)).order_by((Host.status == "waiting").desc(), Host.name)
    return [show(h, admin) for h in db.scalars(q if admin else q.where(Host.status != "waiting"))]


# What the list of all apps needs of a container. It can have thousands of rows, so nothing else goes along.
SHOWN = ("name", "image", "state", "health", "restarts", "exit_code", "project", "ports", "cpu", "memory")


@router.get("/running")
def running(c: Reader, db: Db) -> list[dict[str, Any]]:
    """Every container and every app outside Docker, on all servers. From the last report of each server."""
    found: list[dict[str, Any]] = []
    for h in db.scalars(select(Host).where(Host.status == "active", own(c, Host.id)).order_by(Host.name, Host.id)):
        of = {"host_id": h.id, "host": h.name, "address": h.address, "customer": h.customer, "control": h.control,
              "online": is_online(h), "agent": agent_of(h), "platform": platform_of(h)}
        known = h.containers or {}
        for x in containers_of(h):
            product = product_of("container", x["name"], x["image"])
            named = re.fullmatch(r"patfixit_([a-z0-9][a-z0-9-]*)", x["name"])  # not its helpers, such as immich_db
            app = named.group(1) if named else ""
            found.append(of | {k: x.get(k) for k in SHOWN} | {
                "kind": "container", "product": product.name if product else "", "app": app, "hint": HINTS.get(app, ""),
                "notes": RELEASES.get(app, ""), "database": app in DATABASES})
        found += [of | {"kind": "service", "name": x["name"], "image": x["description"], "state": "running",
                        "product": p.name if (p := product_of("service", x["name"])) else "", "app": "", "hint": "",
                        "notes": "",
                        "database": False,
                        "health": "", "restarts": 0, "exit_code": 0, "project": "", "cpu": None,
                        "memory": None, "ports": ", ".join(str(p) for p in x["ports"])}
                  for x in known.get("services", [])]
    return found


@router.post("/hosts/{host_id}/refresh", status_code=204)
def refresh(host_id: int, c: Reader, db: Db) -> None:
    if ROLES.index(c.role) < ROLES.index("operator"):
        raise problem(403, "not_allowed", "This needs the role operator.")
    h = own_host(db, c, host_id)
    if h.status != "active":
        raise problem(409, "not_active", "Fleet doesn't talk to this server.")
    look_again.add(h.id)
    try_now.add(h.id)


def _host(db: Session, host_id: int) -> Host:
    h = db.get(Host, host_id)
    if h is None:
        raise problem(404, "not_found", "This server doesn't exist.")
    return h


@router.get("/hosts/{host_id}")
def host(host_id: int, c: Reader, db: Db) -> dict[str, Any]:
    h = own_host(db, c, host_id)
    saved, found = db.get(Setting, "termix"), pages_of(db, c, "termix", "guacamole")
    return show(h, c.role == "admin", details=True) | {"ssh": {
        "termix": (saved.value if saved else "") or found["termix"], "port": h.port, "desktop": found["guacamole"]}}


@router.get("/hosts/{host_id}/history")
def history(host_id: int, c: Reader, db: Db) -> list[list[float | None]]:
    """One row a minute: time, processor, memory, disk, temperature."""
    h, day = own_host(db, c, host_id), now() - timedelta(hours=24)
    rows = db.execute(select(Metric.at, Metric.cpu, Metric.memory, Metric.disk, Metric.temperature)
                      .where(Metric.host_id == h.id, Metric.at > day).order_by(Metric.at))
    return [[int(at.timestamp()), *rest] for at, *rest in rows]


def pages_of(db: Session, c: Caller, *keys: str) -> dict[str, str]:
    """Addresses of apps that Fleet found on the servers this caller sees, when the network can open them. The database
    picks the few servers that can have one, so the reports of all others stay where they are."""
    pages = dict.fromkeys(keys, "")
    ways = or_(*(cast(Host.containers["containers"], Text).contains(k) for k in keys))
    q = select(Host).where(Host.status == "active", own(c, Host.id), ways).order_by(Host.id)
    for h in db.scalars(q.options(lazyload(Host.integrations), lazyload(Host.owner))):
        for x in h.containers["containers"] if is_online(h) and h.containers else []:
            product = product_of("container", x["name"], x["image"])
            if product and product.key in pages and not pages[product.key] and x["state"] == "running":
                port = re.search(rf"0\.0\.0\.0:(\d+)->{product.port}/tcp", x["ports"])
                if port:
                    pages[product.key] = f"http://{h.address}:{port.group(1)}"
    return pages


@router.post("/hosts/{host_id}/approve", status_code=204)
def approve(host_id: int, s: FreshAdmin, request: Request, db: Db) -> None:
    h = db.get(Host, host_id, with_for_update=True)
    if h is None or h.status != "waiting":
        raise problem(409, "not_waiting", "This server isn't waiting for approval.")
    h.status = "active"
    audit.write(db, s.user.username, client_ip(request), "host.approve",
                f"{h.name} ({h.address}) {'control' if h.control else 'look only'}, {fingerprint(h.host_key)}")
    db.commit()


@router.patch("/hosts/{host_id}", status_code=204)
def change(host_id: int, body: HostChange, s: Admin, request: Request, db: Db) -> None:
    h = _host(db, host_id)
    before = f"{h.name} [{h.customer}]"
    h.name = (clean(body.name) or h.name) if body.name is not None else h.name
    customer = h.customer if body.customer is None else clean(body.customer)
    if customer != h.customer:
        fresh_admin(s)  # this decides who sees the server
        db.execute(text("SELECT pg_advisory_xact_lock(7777004)"))  # as for joining
        number = named(db, customer)
        if db.scalar(select(Host.id).where(Host.address == h.address, Host.customer_id.is_not_distinct_from(number),
                                           Host.id != h.id)):
            raise problem(409, "address_taken",
                          f"{customer or 'No customer'} has another server at {h.address} already.")
        h.customer_id = number
    audit.write(db, s.user.username, client_ip(request), "host.change", f"{before} -> {h.name} [{customer}]")
    db.commit()


@router.delete("/hosts/{host_id}", status_code=204)
def remove(host_id: int, s: FreshAdmin, request: Request, db: Db) -> None:
    h = _host(db, host_id)
    db.delete(h)
    audit.write(db, s.user.username, client_ip(request), "host.remove", f"{h.name} ({h.address})")
    db.commit()
