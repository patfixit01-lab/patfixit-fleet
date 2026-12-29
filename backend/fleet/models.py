"""Tables. Changes need a migration in migrations/versions."""
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, LargeBinary, String, Text, UniqueConstraint, false, func, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Time = TIMESTAMP(timezone=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16), default="viewer")
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending, active, disabled
    totp_secret: Mapped[bytes | None] = mapped_column(LargeBinary)  # encrypted
    totp_confirmed: Mapped[bool] = mapped_column(default=False)
    totp_last_step: Mapped[int] = mapped_column(BigInteger, default=0)  # a code works only once
    created_at: Mapped[datetime] = mapped_column(Time, server_default=func.now())
    all_customers: Mapped[bool] = mapped_column(default=False, server_default=false())  # an admin always sees all
    memberships: Mapped[list["Membership"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)


class Membership(Base):
    """This user sees this customer."""
    __tablename__ = "memberships"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True)


class RecoveryCode(Base):
    __tablename__ = "recovery_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))


class LoginSession(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf: Mapped[str] = mapped_column(String(64))
    stage: Mapped[str] = mapped_column(String(16))  # password: one-time code still missing. full: logged in
    ip: Mapped[str] = mapped_column(String(64))
    user_agent: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(Time)
    last_seen_at: Mapped[datetime] = mapped_column(Time)
    expires_at: Mapped[datetime] = mapped_column(Time)
    code_at: Mapped[datetime | None] = mapped_column(Time)  # last one-time code
    user: Mapped[User] = relationship(lazy="joined")

    @property
    def fresh(self) -> bool:
        """A one-time code was typed in the last 5 minutes. Risky actions need that."""
        return self.code_at is not None and datetime.now(UTC) - self.code_at < timedelta(minutes=5)


class Attempt(Base):
    """Failed logins and sign-ups, to slow down guessing."""
    __tablename__ = "attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    ip: Mapped[str] = mapped_column(String(64))
    username: Mapped[str] = mapped_column(String(32))
    at: Mapped[datetime] = mapped_column(Time, index=True)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)


class AuditEntry(Base):
    """Add only: a database trigger refuses changes. Each entry holds the hash of the one before it."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(Time)
    actor: Mapped[str] = mapped_column(String(32))
    ip: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(200))
    result: Mapped[str] = mapped_column(String(16))  # ok, refused
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class JoinCode(Base):
    __tablename__ = "join_codes"
    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_by: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[datetime] = mapped_column(Time)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))


class Host(Base):
    __tablename__ = "hosts"
    # One address for each customer. Servers without a customer count as one of them.
    __table_args__ = (
        UniqueConstraint("customer_id", "address", name="uq_host_place"),
        Index("uq_host_place_loose", "address", unique=True, postgresql_where=text("customer_id IS NULL")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    address: Mapped[str] = mapped_column(String(45))
    port: Mapped[int]
    host_key: Mapped[str] = mapped_column(Text)  # pinned: another key blocks the server
    private_key: Mapped[bytes] = mapped_column(LargeBinary)  # Fleet's own key for this server, encrypted
    status: Mapped[str] = mapped_column(String(16), default="waiting")  # waiting, active, blocked
    created_at: Mapped[datetime] = mapped_column(Time)
    seen_at: Mapped[datetime | None] = mapped_column(Time)
    error: Mapped[str] = mapped_column(String(300), default="")
    system: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    containers: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    containers_at: Mapped[datetime | None] = mapped_column(Time)
    control: Mapped[bool] = mapped_column(default=False)  # chosen on the server, when it joined
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), index=True)
    owner: Mapped[Customer | None] = relationship(lazy="selectin", viewonly=True)
    integrations: Mapped[list["Integration"]] = relationship(lazy="selectin", viewonly=True)

    @property
    def customer(self) -> str:
        return self.owner.name if self.owner else ""


class Item(Base):
    """Something that exists on a server, or a device in the network (without a server). Stays for a while when gone."""
    __tablename__ = "inventory"
    __table_args__ = (
        Index("uq_inventory", "host_id", "kind", "name", unique=True),
        # A device has no server, and the index above takes each empty one for another.
        Index("uq_inventory_devices", "kind", "name", unique=True, postgresql_where=text("host_id IS NULL")))
    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int | None] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))  # server, container, project, service, unit, interface, guest, device
    name: Mapped[str] = mapped_column(String(200))
    data: Mapped[Any] = mapped_column(JSONB)
    first_seen: Mapped[datetime] = mapped_column(Time)
    last_seen: Mapped[datetime] = mapped_column(Time)
    gone_at: Mapped[datetime | None] = mapped_column(Time)
    ignored: Mapped[bool] = mapped_column(default=False)  # someone said no to checking it


class Change(Base):
    __tablename__ = "discovery_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(Time, index=True)
    host_id: Mapped[int | None] = mapped_column(ForeignKey("hosts.id", ondelete="SET NULL"))
    host_name: Mapped[str] = mapped_column(String(64))
    change: Mapped[str] = mapped_column(String(16))  # baseline, new, back, gone, changed
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str] = mapped_column(String(300), default="")
    reviewed_by: Mapped[str] = mapped_column(String(64), default="")


class Integration(Base):
    """An app or a device that an admin allowed Fleet to check. It holds no password."""
    __tablename__ = "integrations"
    __table_args__ = (
        UniqueConstraint("host_id", "address", "port", name="uq_integration_place"),
        Index("uq_integration_place_device", "address", "port", unique=True, postgresql_where=text("host_id IS NULL")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("inventory.id", ondelete="CASCADE"), unique=True)
    host_id: Mapped[int | None] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str] = mapped_column(String(45))
    port: Mapped[int]
    way: Mapped[str] = mapped_column(String(8))  # http, https, tcp
    path: Mapped[str] = mapped_column(String(100))
    approved_by: Mapped[str] = mapped_column(String(64))
    approved_at: Mapped[datetime] = mapped_column(Time)
    health: Mapped[str] = mapped_column(String(8), default="new")  # new, ok, bad, gone
    note: Mapped[str] = mapped_column(String(200), default="")
    checked_at: Mapped[datetime | None] = mapped_column(Time)
    failures: Mapped[int] = mapped_column(default=0)


class Operation(Base):
    """One action on a server. The random ID makes sure that it never runs twice."""
    __tablename__ = "operations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"), index=True)
    host_name: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(128))
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(Time, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(Time)
    status: Mapped[str] = mapped_column(String(16))  # queued, running, succeeded, failed, unknown
    note: Mapped[str] = mapped_column(String(300))
    exit_code: Mapped[int | None]
    output: Mapped[str] = mapped_column(Text)
    offset: Mapped[int] = mapped_column(BigInteger)  # how much of the output Fleet has
    batch: Mapped[str] = mapped_column(String(32), default="", index=True)  # started together on several servers
    place: Mapped[int] = mapped_column(default=0)


class Alert(Base):
    """A problem that exists right now, and whether someone was told."""
    __tablename__ = "alerts"
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(240), primary_key=True)
    level: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(String(400))
    since: Mapped[datetime] = mapped_column(Time)
    sent_at: Mapped[datetime | None] = mapped_column(Time)


class ApiToken(Base):
    __tablename__ = "api_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    scope: Mapped[str] = mapped_column(String(16))  # read, control
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(Time)
    expires_at: Mapped[datetime] = mapped_column(Time)
    used_at: Mapped[datetime | None] = mapped_column(Time)
    user: Mapped[User] = relationship()


class Metric(Base):
    """One row each minute, kept for 24 hours."""
    __tablename__ = "host_metrics"
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"), primary_key=True)
    at: Mapped[datetime] = mapped_column(Time, primary_key=True)
    cpu: Mapped[float | None]
    memory: Mapped[float | None]
    disk: Mapped[float | None]
    temperature: Mapped[float | None]
