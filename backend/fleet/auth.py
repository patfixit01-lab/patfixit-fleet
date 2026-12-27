"""Sessions, rights and limits."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import ColumnElement, delete, func, select, true
from sqlalchemy.orm import Session

from .db import get_db
from .models import ApiToken, Attempt, Host, LoginSession, User
from .security import digest, new_token

COOKIE = "__Host-fleet"  # this prefix makes the browser insist on HTTPS and on this exact host
IDLE = timedelta(minutes=30)
LIFETIME = timedelta(hours=12)
PASSWORD_STAGE = timedelta(minutes=10)
WINDOW = timedelta(minutes=15)
ROLES = ("viewer", "operator", "admin")
TOKEN_PREFIX = "pfleet_"  # noqa: S105  (not a secret: it makes tokens easy to recognize)

Db = Annotated[Session, Depends(get_db)]


def now() -> datetime:
    return datetime.now(UTC)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def problem(status: int, code: str, text: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": text})


def start_session(db: Session, request: Request, response: Response, user: User, stage: str) -> LoginSession:
    """Always a new token, so one that was planted before the login is worthless after it."""
    token, at = new_token(), now()
    session = LoginSession(
        user_id=user.id, user=user, token_hash=digest(token), csrf=new_token(), stage=stage, ip=client_ip(request),
        user_agent=request.headers.get("user-agent", "")[:200], created_at=at, last_seen_at=at,
        expires_at=at + (LIFETIME if stage == "full" else PASSWORD_STAGE),
    )
    db.add(session)
    response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="strict", path="/")
    return session


def load_session(request: Request, db: Session) -> LoginSession:
    token = request.cookies.get(COOKIE)
    s = db.scalar(select(LoginSession).where(LoginSession.token_hash == digest(token))) if token else None
    at = now()
    if s is None or s.expires_at <= at or s.last_seen_at + IDLE <= at or s.user.status != "active":
        if s is not None:
            db.delete(s)
            db.commit()
        raise problem(401, "login_required", "Log in first.")
    if request.method not in ("GET", "HEAD") and request.headers.get("x-csrf-token") != s.csrf:
        raise problem(403, "csrf", "This page is out of date. Reload it and try again.")
    # The page refreshes by itself. That must not keep a forgotten session open.
    if at - s.last_seen_at > timedelta(minutes=1) and request.headers.get("x-background") != "1":
        s.last_seen_at = at
        db.commit()
    return s


def password_session(request: Request, db: Db) -> LoginSession:
    """The password was right, the one-time code is still missing."""
    s = load_session(request, db)
    if s.stage != "password":
        raise problem(409, "already_logged_in", "You are logged in already.")
    return s


def full_session(request: Request, db: Db) -> LoginSession:
    s = load_session(request, db)
    if s.stage != "full":
        raise problem(401, "code_required", "The one-time code is still missing.")
    return s


def require(role: str) -> Callable[..., LoginSession]:
    def check(s: Annotated[LoginSession, Depends(full_session)]) -> LoginSession:
        if ROLES.index(s.user.role) < ROLES.index(role):
            raise problem(403, "not_allowed", f"This needs the role {role}.")
        return s
    return check


@dataclass(frozen=True)
class Caller:
    """A person on the page, or a program with a token."""
    name: str
    role: str
    fresh: bool
    token: bool
    customers: frozenset[int] | None = frozenset()  # None: all of them, and what belongs to no customer


def customers_of(user: User) -> frozenset[int] | None:
    if user.role == "admin" or user.all_customers:
        return None
    return frozenset(m.customer_id for m in user.memberships)


def own(c: Caller, host_id: Any) -> ColumnElement[bool]:
    """Every query for a user goes through this. Pass the column that holds the number of the server.
    What has no server, like a device in the network, is only for people who see all customers."""
    if c.customers is None:
        return true()
    mine: ColumnElement[bool] = host_id.in_(select(Host.id).where(Host.customer_id.in_(c.customers)))
    return mine


def own_host(db: Session, c: Caller, host_id: int) -> Host:
    """Another customer's server gives the same answer as one that doesn't exist."""
    h = db.scalar(select(Host).where(Host.id == host_id, own(c, Host.id)))
    if h is None or (h.status == "waiting" and c.role != "admin"):
        raise problem(404, "not_found", "This server doesn't exist.")
    return h


def caller(request: Request, db: Db) -> Caller:
    header = request.headers.get("authorization", "")
    if not header:
        s = full_session(request, db)
        return Caller(s.user.username, s.user.role, s.fresh, False, customers_of(s.user))
    value = header.removeprefix("Bearer ").strip()
    t = None
    if value.startswith(TOKEN_PREFIX):
        t = db.scalar(select(ApiToken).where(ApiToken.token_hash == digest(value)))
    at = now()
    # A token ends together with the rights of the admin who made it.
    if t is None or t.expires_at <= at or t.user.status != "active" or t.user.role != "admin":
        raise problem(401, "bad_token", "This API token is wrong, too old or was deleted.")
    if t.used_at is None or at - t.used_at > timedelta(minutes=1):
        t.used_at = at
        db.commit()
    return Caller(f"token {t.name}", "operator" if t.scope == "control" else "viewer", False, True, None)


Reader = Annotated[Caller, Depends(caller)]
CurrentSession = Annotated[LoginSession, Depends(full_session)]
Admin = Annotated[LoginSession, Depends(require("admin"))]


def fresh_admin(s: Admin) -> LoginSession:
    """For changes that give out rights, connect servers or make Fleet blind: a stolen session is not enough."""
    if not s.fresh:
        raise problem(403, "code_needed", "Type a new code from your authenticator app.")
    return s


FreshAdmin = Annotated[LoginSession, Depends(fresh_admin)]


def end_sessions(db: Session, user_id: int, keep: int | None = None) -> None:
    q = delete(LoginSession).where(LoginSession.user_id == user_id)
    db.execute(q if keep is None else q.where(LoginSession.id != keep))


def check_limit(db: Session, kind: str, ip: str, username: str, per_pair: int = 5, per_ip: int = 20) -> None:
    """Counts by name and address together, so a stranger can't lock someone out from elsewhere."""
    since = now() - WINDOW
    recent = select(func.count()).select_from(Attempt).where(Attempt.kind == kind, Attempt.at > since, Attempt.ip == ip)
    total = db.scalar(recent) or 0
    pair = db.scalar(recent.where(Attempt.username == username)) or 0
    if pair >= per_pair or total >= per_ip:
        raise problem(429, "too_many", "Too many attempts. Wait 15 minutes and try again.")


def count_attempt(db: Session, kind: str, ip: str, username: str) -> None:
    db.execute(delete(Attempt).where(Attempt.at < now() - timedelta(days=1)))
    db.add(Attempt(kind=kind, ip=ip, username=username[:32], at=now()))


def clear_attempts(db: Session, kind: str, ip: str, username: str) -> None:
    db.execute(delete(Attempt).where(Attempt.kind == kind, Attempt.ip == ip, Attempt.username == username))
