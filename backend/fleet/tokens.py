"""API tokens, for scripts and other programs. Only a hash is kept, so a token is shown once."""
from datetime import timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import audit
from .auth import TOKEN_PREFIX, Admin, Db, client_ip, now, problem
from .models import ApiToken
from .reports import clean
from .security import digest, new_token

router = APIRouter(prefix="/api/v1")
MAX_TOKENS = 50


class NewToken(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    scope: Literal["read", "control"]
    days: Annotated[int, Field(ge=1, le=365)] = 90


@router.get("/tokens")
def tokens(s: Admin, db: Db) -> list[dict[str, Any]]:
    rows = db.scalars(select(ApiToken).order_by(ApiToken.id))
    return [{"id": t.id, "name": t.name, "scope": t.scope, "by": t.user.username, "created_at": t.created_at,
             "expires_at": t.expires_at, "used_at": t.used_at} for t in rows]


@router.post("/tokens", status_code=201)
def make(body: NewToken, s: Admin, request: Request, db: Db) -> dict[str, Any]:
    if not s.fresh:
        raise problem(403, "code_needed", "Type a new code from your authenticator app.")
    if (db.scalar(select(func.count()).select_from(ApiToken)) or 0) >= MAX_TOKENS:
        raise problem(409, "too_many", "Delete a token first.")
    token, name = TOKEN_PREFIX + new_token(), clean(body.name) or "unnamed"
    row = ApiToken(name=name, scope=body.scope, token_hash=digest(token), user_id=s.user_id, created_at=now(),
                   expires_at=now() + timedelta(days=body.days))
    db.add(row)
    audit.write(db, s.user.username, client_ip(request), "token.create", f"{name} ({body.scope}, {body.days} days)")
    db.commit()
    return {"id": row.id, "token": token, "expires_at": row.expires_at}


@router.delete("/tokens/{token_id}", status_code=204)
def end(token_id: int, s: Admin, request: Request, db: Db) -> None:
    row = db.get(ApiToken, token_id)
    if row is None:
        raise problem(404, "not_found", "This token doesn't exist.")
    db.delete(row)
    audit.write(db, s.user.username, client_ip(request), "token.delete", row.name)
    db.commit()
