"""Customers. Which user sees which one is decided in auth.py (`Caller.customers`, `own`)."""
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import audit
from .auth import Admin, Db, client_ip, problem
from .models import Customer, Host
from .reports import clean

router = APIRouter(prefix="/api/v1")


class NewName(BaseModel):
    name: str = Field(min_length=1, max_length=60)


def named(db: Session, name: str) -> int | None:
    """The customer with this name, made when it is new. No name: no customer."""
    if not name:
        return None
    db.execute(insert(Customer).values(name=name).on_conflict_do_nothing())
    return db.scalar(select(Customer.id).where(Customer.name == name))


def _customer(db: Session, number: int) -> Customer:
    c = db.get(Customer, number, with_for_update=True)
    if c is None:
        raise problem(404, "not_found", "This customer doesn't exist.")
    return c


@router.get("/customers")
def customers(s: Admin, db: Db) -> list[dict[str, Any]]:
    q = select(Customer, func.count(Host.id)).outerjoin(Host, Host.customer_id == Customer.id).group_by(Customer.id)
    return [{"id": c.id, "name": c.name, "servers": n} for c, n in db.execute(q.order_by(Customer.name))]


@router.patch("/customers/{number}", status_code=204)
def rename(number: int, body: NewName, s: Admin, request: Request, db: Db) -> None:
    c, name = _customer(db, number), clean(body.name)
    if not name:
        raise problem(422, "invalid", "Type a name.")
    if db.scalar(select(Customer.id).where(Customer.name == name, Customer.id != number)):
        raise problem(409, "name_taken", "Another customer has this name.")
    audit.write(db, s.user.username, client_ip(request), "customer.change", f"{c.name} -> {name}")
    c.name = name
    db.commit()


@router.delete("/customers/{number}", status_code=204)
def remove(number: int, s: Admin, request: Request, db: Db) -> None:
    c = _customer(db, number)
    if db.scalar(select(Host.id).where(Host.customer_id == number).limit(1)):
        raise problem(409, "in_use", "Give the servers of this customer to another one first.")
    db.delete(c)
    audit.write(db, s.user.username, client_ip(request), "customer.remove", c.name)
    db.commit()
