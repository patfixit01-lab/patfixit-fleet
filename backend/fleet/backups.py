"""The state of the nightly backup. The job on the server (deploy/backup.sh) writes it, Fleet only reads it."""
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from .auth import now
from .models import Setting

LATE = timedelta(hours=50)  # one night may be missed, for example when the server was off


def state(db: Session) -> dict[str, Any]:
    row = db.get(Setting, "backup")
    if row is None:  # no schedule
        return {"on": False, "problem": None, "good_at": None, "copied": False}
    v: dict[str, Any] = row.value if isinstance(row.value, dict) else {}
    good: datetime | None = None
    age: timedelta | None = None
    try:
        good = datetime.fromisoformat(v["good_at"])
        age = now() - good
    except (KeyError, TypeError, ValueError):
        good = None
    problem = None
    if v.get("ok") is not True:
        problem = str(v.get("text") or "The last backup failed")[:300]
    elif age is None:
        problem = "Nobody knows when the last good backup was made"
    elif age > LATE:
        problem = f"The last good backup is {age.days} days old"
    return {"on": True, "problem": problem, "good_at": good, "copied": v.get("copied") is True}
