"""When Fleet's certificate ends. install.sh renews it, but only when someone installs or updates."""
from datetime import timedelta
from typing import Any

from cryptography import x509

from .auth import now
from .config import get_settings

AHEAD = timedelta(days=60)  # the same as cert_fits in install.sh, so that "install" then makes a new one
RENEW = "Renew it on Fleet's server: sudo ./install.sh install"


def state() -> dict[str, Any]:
    try:  # read each time: an update puts a new file there
        ends = x509.load_pem_x509_certificate(get_settings().tls_cert.read_bytes()).not_valid_after_utc
    except (OSError, ValueError):
        return {"ends_at": None, "problem": f"Fleet can't read its certificate. {RENEW}"}
    left, problem = ends - now(), None
    if left <= timedelta():
        problem = f"Fleet's certificate has ended. {RENEW}"
    elif left < AHEAD:
        when = f"{left.days} day{'' if left.days == 1 else 's'}" if left.days else "less than a day"
        problem = f"Fleet's certificate ends in {when}. {RENEW}"
    return {"ends_at": ends, "problem": problem}
