"""Audit log: who did what, from where, and the result. Never passwords, codes or tokens."""
import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .models import AuditEntry

LOCK = 7777001


def _hash(prev: str, at: datetime, *fields: str) -> str:
    return hashlib.sha256(json.dumps([prev, at.astimezone(UTC).isoformat(), *fields]).encode()).hexdigest()


def write(db: Session, actor: str, ip: str, action: str, target: str = "", result: str = "ok") -> None:
    """Part of the caller's transaction: if the entry can't be written, the action doesn't happen either."""
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK})
    prev = db.scalar(select(AuditEntry.hash).order_by(AuditEntry.id.desc()).limit(1)) or ""
    at = datetime.now(UTC)
    fields = (actor[:32], ip[:64], action, target[:200], result)
    db.add(AuditEntry(at=at, actor=fields[0], ip=fields[1], action=action, target=fields[3], result=result,
                      prev_hash=prev, hash=_hash(prev, at, *fields)))
    db.flush()


def verify(db: Session) -> int | None:
    """ID of the first entry that doesn't fit the chain, or None when all fit."""
    prev = ""
    for e in db.scalars(select(AuditEntry).order_by(AuditEntry.id).execution_options(yield_per=500)):
        if e.prev_hash != prev or e.hash != _hash(prev, e.at, e.actor, e.ip, e.action, e.target, e.result):
            return e.id
        prev = e.hash
    return None
