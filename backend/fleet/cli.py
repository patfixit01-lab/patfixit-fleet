"""Commands for the server's own terminal: python -m fleet.cli <command>"""
import argparse
import secrets
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import audit
from .api import has_admin, put_setting
from .auth import end_sessions
from .db import get_engine
from .models import Attempt, RecoveryCode, User
from .security import digest, hash_password, new_code, normalize_code


def setup_code(db: Session) -> int:
    if has_admin(db):
        print("Fleet has an admin already. Use reset-user when someone is locked out.", file=sys.stderr)
        return 3
    code = new_code()
    expires = datetime.now(UTC) + timedelta(hours=24)
    put_setting(db, "setup_code", {"hash": digest(normalize_code(code)), "expires": expires.isoformat()})
    db.execute(delete(Attempt).where(Attempt.kind == "setup"))
    audit.write(db, "server", "local", "setup.code")
    db.commit()
    print(code)
    return 0


def reset_user(db: Session, name: str) -> int:
    user = db.scalar(select(User).where(User.username == name.lower()))
    if user is None:
        print("This user doesn't exist.", file=sys.stderr)
        return 1
    password = secrets.token_urlsafe(18)
    user.password_hash, user.status = hash_password(password), "active"
    user.totp_secret, user.totp_confirmed, user.totp_last_step = None, False, 0
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    db.execute(delete(Attempt).where(Attempt.username == user.username))
    end_sessions(db, user.id)
    audit.write(db, "server", "local", "user.reset", user.username)
    db.commit()
    print(password)
    return 0


def check_audit(db: Session) -> int:
    bad = audit.verify(db)
    print("The audit log is complete." if bad is None else f"Entry {bad} was changed, or one before it is missing.")
    return 0 if bad is None else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="fleet")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup-code", help="new code for making the first admin, valid for 24 hours")
    sub.add_parser("reset-user", help="new password and authenticator setup").add_argument("username")
    sub.add_parser("check-audit", help="look for changed audit entries")
    args = parser.parse_args()
    with Session(get_engine(), expire_on_commit=False) as db:
        if args.command == "setup-code":
            return setup_code(db)
        if args.command == "reset-user":
            return reset_user(db, args.username)
        return check_audit(db)


if __name__ == "__main__":
    sys.exit(main())
