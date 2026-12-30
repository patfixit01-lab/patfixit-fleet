"""The API under /api/v1."""
from datetime import datetime
from typing import Annotated, Any, Literal

import pyotp
import segno
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from . import __version__, alerts, audit, backups, certificate
from .auth import (
    COOKIE,
    Admin,
    CurrentSession,
    Db,
    FreshAdmin,
    Reader,
    check_limit,
    clear_attempts,
    client_ip,
    count_attempt,
    customers_of,
    end_sessions,
    load_session,
    now,
    password_session,
    problem,
    start_session,
)
from .models import AuditEntry, Customer, LoginSession, Membership, RecoveryCode, Setting, User
from .security import (
    USERNAME,
    check_password,
    decrypt,
    digest,
    encrypt,
    hash_password,
    new_code,
    normalize_code,
    totp_step,
)
from .servers import overview_numbers

router = APIRouter(prefix="/api/v1")
Role = Literal["viewer", "operator", "admin"]
Password = Annotated[str, Field(min_length=12, max_length=128)]
Pending = Annotated[LoginSession, Depends(password_session)]
MAX_PENDING = 20


class NewAccount(BaseModel):
    username: str = Field(max_length=32)
    password: Password


class FirstAdmin(NewAccount):
    setup_code: str = Field(max_length=64)


class Login(BaseModel):
    username: str = Field(max_length=32)
    password: str = Field(max_length=128)


class Code(BaseModel):
    code: str = Field(max_length=64)


class NewPassword(BaseModel):
    current: str = Field(max_length=128)
    new: Password


class UserChange(BaseModel):
    role: Role | None = None
    status: Literal["active", "disabled"] | None = None
    all_customers: bool | None = None
    customers: Annotated[list[int], Field(max_length=500)] | None = None


# No name or password in it, and nothing but http and https: the browser of everyone opens it.
WEB_ADDRESS = r"^\s*(https?://[A-Za-z0-9.-]+(:\d{1,5})?(/[A-Za-z0-9._~/-]*)?)?\s*$"


class SettingsChange(BaseModel):
    signup: bool | None = None
    termix: Annotated[str, Field(max_length=200, pattern=WEB_ADDRESS)] | None = None


def valid_username(name: str) -> str:
    name = name.strip().lower()
    if not USERNAME.match(name):
        raise problem(422, "bad_username", "Use 3 to 32 letters, digits, dots, dashes or underscores.")
    return name


def get_setting(db: Session, key: str, default: Any) -> Any:
    row = db.get(Setting, key)
    return default if row is None else row.value


def put_setting(db: Session, key: str, value: Any) -> None:
    db.merge(Setting(key=key, value=value))


def has_admin(db: Session) -> bool:
    return db.scalar(select(User.id).where(User.role == "admin").limit(1)) is not None


def me(s: LoginSession) -> dict[str, Any]:
    return {"username": s.user.username, "role": s.user.role, "stage": s.stage, "csrf": s.csrf,
            "code_ready": s.user.totp_confirmed, "sees_nothing": customers_of(s.user) == frozenset()}


# ---------------------------------------------------------------- Before login
@router.get("/state")
def state(db: Db) -> dict[str, Any]:
    ready = has_admin(db)
    return {"setup_needed": not ready, "signup": ready and bool(get_setting(db, "signup", True))}


@router.post("/setup", status_code=201)
def setup(body: FirstAdmin, request: Request, db: Db) -> dict[str, str]:
    """The first admin needs the code that the installer printed, so the first visitor can't take over."""
    ip, name = client_ip(request), valid_username(body.username)
    db.execute(text("SELECT pg_advisory_xact_lock(7777003)"))
    if has_admin(db):
        raise problem(409, "already_set_up", "Fleet has an admin already. Log in instead.")
    check_limit(db, "setup", ip, "")
    saved = get_setting(db, "setup_code", None)
    valid = saved and datetime.fromisoformat(saved["expires"]) > now()
    if not valid or saved["hash"] != digest(normalize_code(body.setup_code)):
        count_attempt(db, "setup", ip, "")
        audit.write(db, name, ip, "setup", result="refused")
        db.commit()
        raise problem(403, "bad_setup_code", "The setup code is wrong or too old. Make a new one on the server.")
    db.execute(delete(User).where(User.username == name))  # can only be a leftover: there is no admin yet
    db.add(User(username=name, password_hash=hash_password(body.password), role="admin", status="active"))
    db.execute(delete(Setting).where(Setting.key == "setup_code"))
    audit.write(db, name, ip, "setup")
    db.commit()
    return {"message": "Admin created. Log in now."}


@router.post("/register", status_code=202)
def register(body: NewAccount, request: Request, db: Db) -> dict[str, str]:
    """Always gives the same answer, so it doesn't tell which names exist."""
    ip, name = client_ip(request), valid_username(body.username)
    if not has_admin(db) or not get_setting(db, "signup", True):
        raise problem(403, "signup_off", "Sign-up is switched off.")
    check_limit(db, "register", ip, "", per_pair=5)
    count_attempt(db, "register", ip, "")
    hashed = hash_password(body.password)
    db.execute(text("SELECT pg_advisory_xact_lock(7777003)"))
    waiting = db.scalar(select(func.count()).select_from(User).where(User.status == "pending")) or 0
    if db.scalar(select(User.id).where(User.username == name)) is None and waiting < MAX_PENDING:
        db.add(User(username=name, password_hash=hashed, role="viewer", status="pending"))
        audit.write(db, name, ip, "account.request")
    db.commit()
    return {"message": "If this name is free, an admin can now approve your account."}


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, db: Db) -> dict[str, Any]:
    ip, name = client_ip(request), body.username.strip().lower()
    check_limit(db, "login", ip, name)
    user = db.scalar(select(User).where(User.username == name))
    if not check_password(user.password_hash if user else None, body.password) or user is None:
        count_attempt(db, "login", ip, name)
        audit.write(db, name if USERNAME.match(name) else "?", ip, "login", "password", "refused")
        db.commit()
        raise problem(401, "bad_login", "Wrong user name or password.")
    if user.status != "active":
        audit.write(db, name, ip, "login", user.status, "refused")
        db.commit()
        if user.status == "pending":
            raise problem(403, "pending", "An admin still has to approve this account.")
        raise problem(403, "disabled", "This account is switched off.")
    s = start_session(db, request, response, user, "password")
    db.commit()
    return me(s)


# --------------------------------------------------------------- One-time code
def _context(user: User) -> str:
    return f"totp:{user.id}"


def _lock_user(db: Session, user_id: int) -> User:
    """Locked, so that the same code can't be used twice at the same moment."""
    return db.execute(select(User).where(User.id == user_id).with_for_update().execution_options(
        populate_existing=True)).scalar_one()


def _refuse_code(db: Session, user: User, ip: str, what: str) -> None:
    count_attempt(db, "code", ip, user.username)
    audit.write(db, user.username, ip, "login", what, "refused")
    db.commit()
    raise problem(401, "bad_code", "This code is wrong or was used already.")


@router.post("/auth/totp/enroll")
def enroll(s: Pending, db: Db) -> dict[str, str]:
    user = _lock_user(db, s.user_id)
    if user.totp_confirmed:
        raise problem(409, "code_ready", "Your authenticator app is set up already.")
    secret = pyotp.random_base32()
    user.totp_secret = encrypt(secret, _context(user))
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(user.username, issuer_name="PatFixIt Fleet")
    return {"secret": secret, "uri": uri, "qr": segno.make(uri, error="m").svg_data_uri(scale=5, border=3)}


@router.post("/auth/totp/verify")
def verify_code(body: Code, s: Pending, request: Request, response: Response, db: Db) -> dict[str, Any]:
    ip = client_ip(request)
    user = _lock_user(db, s.user_id)
    check_limit(db, "code", ip, user.username)
    if user.totp_secret is None:
        raise problem(409, "code_missing", "Set up your authenticator app first.")
    step = totp_step(decrypt(user.totp_secret, _context(user)), body.code.strip().replace(" ", ""), user.totp_last_step)
    if step is None:
        _refuse_code(db, user, ip, "one-time code")
    assert step is not None  # noqa: S101  (for the type checker)
    user.totp_last_step = step
    codes: list[str] = []
    if not user.totp_confirmed:
        user.totp_confirmed = True
        codes = _new_recovery_codes(db, user)
        audit.write(db, user.username, ip, "totp.setup")
    return _finish_login(db, request, response, s, user, "one-time code") | {"recovery_codes": codes}


@router.post("/auth/fresh-code", status_code=204)
def fresh_code(body: Code, s: CurrentSession, request: Request, db: Db) -> None:
    """Risky actions need a new code, so that an unlocked phone or a stolen session is not enough."""
    ip, user = client_ip(request), _lock_user(db, s.user_id)
    check_limit(db, "code", ip, user.username)
    step = totp_step(decrypt(user.totp_secret, _context(user)), body.code.strip().replace(" ", ""),
                     user.totp_last_step) if user.totp_secret else None
    if step is None:
        count_attempt(db, "code", ip, user.username)
        audit.write(db, user.username, ip, "code.fresh", result="refused")
        db.commit()
        raise problem(401, "bad_code", "This code is wrong or was used already. Wait for the next one.")
    user.totp_last_step, s.code_at = step, now()
    clear_attempts(db, "code", ip, user.username)
    db.commit()


@router.post("/auth/recovery")
def recovery(body: Code, s: Pending, request: Request, response: Response, db: Db) -> dict[str, Any]:
    ip = client_ip(request)
    user = _lock_user(db, s.user_id)
    check_limit(db, "code", ip, user.username)
    used = db.execute(delete(RecoveryCode).where(
        RecoveryCode.user_id == user.id, RecoveryCode.code_hash == digest(normalize_code(body.code))
    ).returning(RecoveryCode.id)).first()
    if used is None:
        _refuse_code(db, user, ip, "recovery code")
    left = db.scalar(select(func.count()).select_from(RecoveryCode).where(RecoveryCode.user_id == user.id)) or 0
    return _finish_login(db, request, response, s, user, "recovery code") | {"recovery_left": left}


def _new_recovery_codes(db: Session, user: User) -> list[str]:
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    codes = [new_code() for _ in range(10)]
    db.add_all(RecoveryCode(user_id=user.id, code_hash=digest(normalize_code(c))) for c in codes)
    return codes


def _finish_login(db: Session, request: Request, response: Response, old: LoginSession, user: User,
                  how: str) -> dict[str, Any]:
    ip = client_ip(request)
    clear_attempts(db, "login", ip, user.username)
    clear_attempts(db, "code", ip, user.username)
    db.delete(old)
    db.execute(delete(LoginSession).where(LoginSession.expires_at < now()))
    s = start_session(db, request, response, user, "full")
    s.code_at = now() if how == "one-time code" else None
    audit.write(db, user.username, ip, "login", how)
    db.commit()
    return me(s)


# ----------------------------------------------------------------- Own account
@router.get("/me")
def get_me(request: Request, db: Db) -> dict[str, Any]:
    return me(load_session(request, db))


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Db) -> None:
    s = load_session(request, db)
    db.delete(s)
    if s.stage == "full":
        audit.write(db, s.user.username, client_ip(request), "logout")
    db.commit()
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")


@router.get("/auth/sessions")
def sessions(s: CurrentSession, db: Db) -> list[dict[str, Any]]:
    rows = db.scalars(select(LoginSession).where(
        LoginSession.user_id == s.user_id, LoginSession.stage == "full", LoginSession.expires_at > now()
    ).order_by(LoginSession.last_seen_at.desc()))
    return [{"id": r.id, "ip": r.ip, "user_agent": r.user_agent, "created_at": r.created_at,
             "last_seen_at": r.last_seen_at, "current": r.id == s.id} for r in rows]


@router.delete("/auth/sessions/{session_id}", status_code=204)
def end_session(session_id: int, s: CurrentSession, request: Request, db: Db) -> None:
    row = db.get(LoginSession, session_id)
    if row is None or row.user_id != s.user_id:
        raise problem(404, "not_found", "This session doesn't exist.")
    db.delete(row)
    audit.write(db, s.user.username, client_ip(request), "session.end")
    db.commit()


@router.post("/auth/password", status_code=204)
def change_password(body: NewPassword, s: CurrentSession, request: Request, db: Db) -> None:
    ip = client_ip(request)
    check_limit(db, "password", ip, s.user.username)
    if not check_password(s.user.password_hash, body.current):
        count_attempt(db, "password", ip, s.user.username)
        audit.write(db, s.user.username, ip, "password.change", result="refused")
        db.commit()
        raise problem(403, "bad_password", "Your current password is wrong.")
    s.user.password_hash = hash_password(body.new)
    end_sessions(db, s.user_id, keep=s.id)
    audit.write(db, s.user.username, ip, "password.change")
    db.commit()


# ------------------------------------------------------------------- Dashboard
@router.get("/overview")
def overview(c: Reader, db: Db) -> dict[str, Any]:
    """Only what Fleet really knows. A number is null when nothing can tell it, never zero."""
    waiting = None
    numbers = overview_numbers(db, c)
    if c.role == "admin":
        waiting = db.scalar(select(func.count()).select_from(User).where(User.status == "pending"))
    else:
        numbers["waiting"] = None
    return {"version": __version__, "servers": numbers, "accounts_waiting": waiting,
            "backup": backups.state(db) if c.role == "admin" else None,
            "certificate": certificate.state() if c.role == "admin" else None,
            "delivery": alerts.delivery_problems(db) if c.role == "admin" else None}


# --------------------------------------------------------------- Administration
@router.get("/users")
def users(s: Admin, db: Db) -> list[dict[str, Any]]:
    rows = db.scalars(select(User).order_by((User.status == "pending").desc(), User.username))
    return [{"id": u.id, "username": u.username, "role": u.role, "status": u.status,
             "code_ready": u.totp_confirmed, "created_at": u.created_at, "self": u.id == s.user_id,
             "all_customers": u.role == "admin" or u.all_customers,
             "customers": sorted(m.customer_id for m in u.memberships)} for u in rows]


def rights(db: Session, user: User) -> str:
    seen = "all"
    if (numbers := customers_of(user)) is not None:
        seen = ", ".join(db.scalars(select(Customer.name).where(Customer.id.in_(numbers)).order_by(Customer.name)))
    return f"{user.role}/{user.status}, sees {seen or 'nothing'}"


@router.patch("/users/{user_id}")
def change_user(user_id: int, body: UserChange, s: FreshAdmin, request: Request, db: Db) -> dict[str, str]:
    if user_id == s.user_id:
        raise problem(409, "own_account", "You can't change your own role or status.")
    db.execute(text("SELECT pg_advisory_xact_lock(7777003)"))
    user = db.get(User, user_id, with_for_update=True)
    if user is None:
        raise problem(404, "not_found", "This user doesn't exist.")
    before = rights(db, user)
    if body.customers is not None:
        wanted = set(body.customers)
        if len(db.scalars(select(Customer.id).where(Customer.id.in_(wanted))).all()) != len(wanted):
            raise problem(422, "no_such_customer", "One of these customers doesn't exist any more. Reload the page.")
        kept = [m for m in user.memberships if m.customer_id in wanted]
        user.memberships = kept + [Membership(customer_id=n) for n in wanted - {m.customer_id for m in kept}]
    if body.all_customers is not None:
        user.all_customers = body.all_customers
    user.role, user.status = body.role or user.role, body.status or user.status
    end_sessions(db, user.id)  # new rights start with a new login
    audit.write(db, s.user.username, client_ip(request), "user.change",
                f"{user.username}: {before} -> {rights(db, user)}"[:200])
    db.commit()
    return {"role": user.role, "status": user.status}


@router.delete("/users/{user_id}", status_code=204)
def refuse_user(user_id: int, s: Admin, request: Request, db: Db) -> None:
    """Only for requests that were never approved. Other accounts are switched off, so the audit log stays clear."""
    user = db.get(User, user_id, with_for_update=True)
    if user is None or user.status != "pending":
        raise problem(404, "not_found", "There is no waiting account with this number.")
    db.delete(user)
    audit.write(db, s.user.username, client_ip(request), "account.refuse", user.username)
    db.commit()


@router.get("/settings")
def read_settings(s: Admin, db: Db) -> dict[str, Any]:
    return {"signup": bool(get_setting(db, "signup", True)), "termix": str(get_setting(db, "termix", ""))}


@router.patch("/settings")
def change_settings(body: SettingsChange, s: FreshAdmin, request: Request, db: Db) -> dict[str, Any]:
    for key, value in body.model_dump(exclude_none=True).items():
        value = value.strip() if isinstance(value, str) else value
        put_setting(db, key, value)
        audit.write(db, s.user.username, client_ip(request), "settings.change", f"{key}={value}")
    db.commit()
    return read_settings(s, db)


@router.get("/audit")
def audit_log(s: Admin, db: Db, before: int | None = None,
              limit: Annotated[int, Query(ge=1, le=200)] = 50) -> dict[str, Any]:
    q = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(limit)
    rows = list(db.scalars(q if before is None else q.where(AuditEntry.id < before)))
    return {"entries": [{"id": e.id, "at": e.at, "actor": e.actor, "ip": e.ip, "action": e.action,
                         "target": e.target, "result": e.result} for e in rows],
            "next": rows[-1].id if len(rows) == limit else None}
